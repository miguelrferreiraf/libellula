"""Indicadores técnicos e envelope de risco do EUR/USD."""

import numpy as np
import pandas as pd
from scipy.stats import genpareto
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

# Primeiro timestamp de inferência dos artefatos históricos. O último alvo
# de calibração usa o fechamento desta barra e está disponível nesse momento.
FIRST_PREDICTION = pd.Timestamp("2024-07-18")


def technical_indicators(bars):
    data = bars.rename(columns={"Close": "Price"}).copy()
    price = data["Price"]
    data["short_mavg"] = price.rolling(10, min_periods=1).mean()
    data["long_mavg"] = price.rolling(60, min_periods=1).mean()
    data["signal"] = (data["short_mavg"] > data["long_mavg"]).astype(float)
    for period in (10, 30, 200):
        data[f"EMA{period}"] = price.ewm(span=period, min_periods=period).mean()
    for period in (10, 30):
        data[f"ROC{period}"] = price.diff(period - 1) / price.shift(period - 1) * 100
    for period in (10, 30):
        data[f"MOM{period}"] = price.diff(period)
    for period in (10, 30, 200):
        data[f"RSI{period}"] = relative_strength(price, period)
    for period in (10, 30, 200):
        low = data["Low"].rolling(period).min()
        high = data["High"].rolling(period).max()
        data[f"%K{period}"] = (price - low) / (high - low) * 100
        data[f"%D{period}"] = data[f"%K{period}"].rolling(3).mean()
    return data.replace([np.inf, -np.inf], np.nan)


def relative_strength(price, period):
    change = price.diff().dropna()
    if len(change) < period:
        return pd.Series(np.nan, index=price.index)
    gains = change.clip(lower=0)
    losses = -change.clip(upper=0)
    smoothed = []
    for values in (gains, losses):
        seeded = values.iloc[period - 1:].copy()
        seeded.iloc[0] = values.iloc[:period].mean()
        smoothed.append(seeded.ewm(com=period - 1, adjust=False).mean())
    return 100 - 100 / (1 + smoothed[0] / smoothed[1])


def expected_shortfall(values, quantile):
    threshold = np.quantile(values, quantile)
    return values[values <= threshold].mean()


def extreme_value_features(values):
    threshold = np.quantile(values, 0.95)
    excess = values[values > threshold] - threshold
    if len(excess) < 5:
        return (np.nan,) * 4
    shape, _, scale = genpareto.fit(excess)
    log_tail = -np.log(0.01)
    multiplier = np.expm1(shape * log_tail) / shape if shape else log_tail
    var = threshold + scale * multiplier
    cvar = (var + scale - shape * threshold) / (1 - shape) if shape != 1 else np.nan
    return shape, scale, var, cvar


QUANTILES = (0.05, 0.25, 0.50, 0.75, 0.95)
QUANTILE_COLUMNS = ("quantile_lower", "q25", "q50", "q75", "quantile_upper")


def risk_inputs(complete):
    # O setup histórico usa Change % como fração. O TFT usa pontos percentuais.
    inputs = complete.copy()
    inputs["Change %"] /= 100
    return inputs


def fit_risk(indicators):
    complete = indicators.dropna()
    inputs = risk_inputs(complete)
    training = inputs.loc[inputs.index < FIRST_PREDICTION]
    if training.empty or FIRST_PREDICTION not in complete.index:
        raise ValueError("O CSV precisa conter o período histórico de calibração.")
    targets = indicators.loc[:FIRST_PREDICTION, "Price"].pct_change(fill_method=None).shift(-1)
    y_train = targets.loc[training.index]
    scaler = StandardScaler().fit(training)
    train_values = scaler.transform(training)
    epf = LogisticRegression(max_iter=1000).fit(train_values, y_train > 0)
    quantile_models = [
        GradientBoostingRegressor(
            loss="quantile", alpha=quantile, n_estimators=300,
            learning_rate=0.05, max_depth=3, random_state=42,
        ).fit(train_values, y_train)
        for quantile in QUANTILES
    ]
    return scaler, epf, quantile_models


def risk_envelope(indicators, fitted=None):
    complete = indicators.dropna()
    live = complete.loc[FIRST_PREDICTION:]
    if live.empty:
        return pd.DataFrame(index=live.index)

    scaler, epf, quantile_models = fit_risk(indicators) if fitted is None else fitted
    live_values = scaler.transform(risk_inputs(live))
    probability = pd.Series(epf.predict_proba(live_values)[:, 1], index=live.index)
    score = probability.rolling(50, min_periods=1).mean()
    price = live["Price"]
    risk = pd.DataFrame(index=live.index)
    risk["epf_upper"] = price * (1 + score)
    risk["epf_lower"] = price * (1 - score)
    risk["epf_width"] = risk["epf_upper"] - risk["epf_lower"]
    midpoint = (risk["epf_upper"] + risk["epf_lower"]) / 2
    risk["epf_asymmetry"] = (price - midpoint) / risk["epf_width"]

    for column, model in zip(QUANTILE_COLUMNS, quantile_models, strict=True):
        risk[column] = model.predict(live_values)
    risk["quantile_width"] = risk["quantile_upper"] - risk["quantile_lower"]
    risk["quantile_skew"] = (risk["q75"] - risk["q50"]) - (risk["q50"] - risk["q25"])
    width = risk["quantile_width"].replace(0, np.nan)
    risk["asymmetry"] = ((risk["q50"] - risk["quantile_lower"]) / width).fillna(0.5)

    returns = complete["Price"].pct_change(fill_method=None).fillna(0)
    tail = returns.rolling(100, min_periods=20)
    risk["cvar_95"] = tail.apply(expected_shortfall, raw=True, args=(0.05,))
    risk["cvar_99"] = tail.apply(expected_shortfall, raw=True, args=(0.01,))
    risk["tail_loss_expectation"] = (risk["cvar_95"] + risk["cvar_99"]) / 2
    for threshold, suffix in ((0.005, "005"), (0.01, "01"), (0.02, "02"), (0.03, "03")):
        risk[f"pdfd_{suffix}"] = returns.le(-threshold).rolling(252, min_periods=30).mean()
    risk["pdf_skew"] = returns.rolling(252, min_periods=30).skew()
    risk["pdf_kurtosis"] = returns.rolling(252, min_periods=30).kurt()

    raw_returns = indicators["Price"].pct_change(fill_method=None)
    evt = {}
    for date, position in zip(live.index, indicators.index.get_indexer(live.index)):
        window = raw_returns.iloc[max(0, position - 100):position].dropna()
        if len(window) == 100:
            evt[date] = extreme_value_features(window.to_numpy())
    evt_columns = ["evt_shape", "evt_scale", "evt_var", "evt_cvar"]
    evt_frame = pd.DataFrame.from_dict(evt, orient="index").reindex(
        index=live.index, columns=range(len(evt_columns))
    )
    evt_frame.columns = evt_columns
    return risk.join(evt_frame).replace([np.inf, -np.inf], np.nan)

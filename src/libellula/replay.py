"""Replay diário de EUR/USD a partir de barras históricas."""

import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .rl_policy import (
    execute_trade,
    load_agent,
    predict_outputs,
    settle_trade,
    validate_bar,
    validate_features,
)

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CSV = ROOT / "data/raw/EUR_USD.csv"
DEFAULT_STATE = ROOT / "data/processed/rl_state/rl_state.parquet"
DEFAULT_CHECKPOINT = ROOT / "notebooks/modelo_RL_gestao_banca/resultados/agent_checkpoint.pt"
DEFAULT_TFT = ROOT / "notebooks/Predictive_TFT_model/tft_model.pth"


def load_bars(path, *, include_change=False):
    raw = pd.read_csv(path)
    dates = pd.to_datetime(raw["Date"], format="%m/%d/%Y", errors="raise")
    if raw.empty or dates.isna().any() or dates.duplicated().any():
        raise ValueError("O CSV precisa conter datas únicas e preenchidas.")
    bars = raw[["Open", "High", "Low", "Price"]].rename(columns={"Price": "Close"})
    bars = bars.astype(float)
    if include_change:
        bars = bars[["Close", "Open", "High", "Low"]]
        bars["Change %"] = pd.to_numeric(
            raw["Change %"].str.replace("%", "", regex=False).str.replace(",", ".", regex=False),
            errors="raise",
        )
    return bars.set_index(pd.DatetimeIndex(dates, name="date")).sort_index()


def replay(bars, features, agent, *, stages=None):
    if not features.empty:
        validate_features(features)
    if set(features.columns) != set(agent["feature_columns"]):
        raise ValueError("As colunas do estado divergem do checkpoint.")
    if not features.index.isin(bars.index).all():
        raise ValueError("O estado contém datas ausentes no CSV.")
    if not np.allclose(
        features["cotation(t)"], bars.loc[features.index, "Close"], rtol=1e-7, atol=1e-8
    ):
        raise ValueError("Os fechamentos do estado divergem do CSV.")

    capital = peak = float(agent["config"]["initial_capital"])
    pending = None
    for date, bar in bars.iterrows():
        date_label = date.date().isoformat()
        valid_bar = True
        try:
            validate_bar(bar)
        except ValueError:
            valid_bar = False

        settlement = None
        if pending is not None:
            decision_date, outputs = pending
            if valid_bar:
                execution = execute_trade(outputs, bar)
                result = settle_trade(capital, outputs, execution)
                capital = result["capital_after"]
                peak = max(peak, capital)
                settlement = {"decision_date": decision_date, **execution, **result}
            else:
                settlement = {"decision_date": decision_date, "reason": "invalid_execution_bar"}

        record = {
            "date": date_label,
            "instrument": "EUR/USD",
            "capital": capital,
            "peak": peak,
            "settlement": settlement,
            "sacred_outputs": None,
        }
        if stages is not None:
            record.update({
                name: {
                    column: float(value) if np.isfinite(value) else None
                    for column, value in frame.loc[date].items()
                } if date in frame.index else None
                for name, frame in stages.items()
            })
            record["rl_state"] = features.loc[date].to_dict() if date in features.index else None
        pending = None
        if not valid_bar:
            record["status"] = "invalid_ohlc"
        elif date not in features.index:
            record["status"] = "missing_rl_state"
        elif capital <= 0:
            record["status"] = "ruin"
        else:
            outputs = predict_outputs(agent, features.loc[date], capital=capital, peak=peak)
            direction, exposure, tp_distance, sl_distance = outputs
            record["status"] = "decision"
            record["sacred_outputs"] = {
                "direction": int(direction),
                "exposure": float(exposure),
                "tp_distance": float(tp_distance),
                "sl_distance": float(sl_distance),
            }
            pending = (date_label, outputs)
        yield record


def calculate_stages(bars, checkpoint, feature_columns, *, bundle=None):
    from .features import risk_envelope, technical_indicators
    from .tft import forecast

    indicators = technical_indicators(bars)
    risk = risk_envelope(indicators, fitted=bundle.fitted_risk if bundle else None)
    prediction = forecast(indicators, checkpoint, fitted=bundle.tft_preprocessing if bundle else None)
    features = risk.join(prediction, how="inner")
    if not features.empty and set(features.columns) != set(feature_columns):
        raise ValueError("As colunas calculadas para o estado divergem do checkpoint de RL.")
    features = features.reindex(columns=feature_columns).replace([np.inf, -np.inf], np.nan).dropna()
    return features, {"indicators": indicators, "risk_envelope": risk, "tft": prediction}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--state", type=Path, help="Usa um estado materializado para comparar replays.")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--tft", type=Path)
    parser.add_argument("--bundle", type=Path, help="Recarga pesos e pré-processamento de um pacote confiável.")
    args = parser.parse_args(argv)
    if args.bundle is not None and any(value is not None for value in (args.state, args.checkpoint, args.tft)):
        parser.error("--bundle é incompatível com --state, --checkpoint e --tft.")

    try:
        checkpoint = args.checkpoint or DEFAULT_CHECKPOINT
        tft_path = args.tft or DEFAULT_TFT
        bundle = None
        if args.bundle is not None:
            from .model_bundle import load_bundle

            bundle = load_bundle(args.bundle)
            checkpoint, tft_path = bundle.rl_checkpoint, bundle.tft_checkpoint
        bars = load_bars(args.csv, include_change=args.state is None)
        agent = load_agent(checkpoint)
        if bundle and bundle.feature_columns != agent["feature_columns"]:
            raise ValueError("As colunas de RL divergem do manifesto do pacote.")
        stages = None
        if args.state is not None:
            features = pd.read_parquet(args.state)
            features.index = pd.DatetimeIndex(pd.to_datetime(features.index, errors="raise"))
            validate_features(features)
        else:
            import torch

            torch.set_num_threads(min(4, torch.get_num_threads()))
            features, stages = calculate_stages(bars, tft_path, agent["feature_columns"], bundle=bundle)
        for record in replay(bars, features, agent, stages=stages):
            print(json.dumps(record, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.exit(1, f"Falha no replay: {error}\n")


if __name__ == "__main__":
    sys.exit(main())

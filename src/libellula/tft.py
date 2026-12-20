"""Reconstrói o pré-processamento e aplica os pesos históricos do TFT."""

from copy import deepcopy

import numpy as np
import pandas as pd
import torch
from pytorch_forecasting import TemporalFusionTransformer, TimeSeriesDataSet
from pytorch_forecasting.metrics import QuantileLoss

from .features import FIRST_PREDICTION

PREDICTION_COLUMNS = ["cotation(t)", "prediction(t+1)", "pred_return", "confidence"]
ENCODER_LENGTH = 64


def dataset_rows(indicators):
    data = indicators.dropna().copy()
    data["time_idx"] = np.arange(len(data))
    data["series"] = "asset_1"
    return data


def fit_tft(indicators):
    data = dataset_rows(indicators)
    training = data.loc[data.index < FIRST_PREDICTION].copy()
    if FIRST_PREDICTION not in data.index or len(training) < ENCODER_LENGTH:
        raise ValueError("Histórico de calibração do TFT ausente ou incompleto.")
    returns = indicators.loc[:FIRST_PREDICTION, "Price"].pct_change(fill_method=None)
    training["target"] = returns.shift(-1).loc[training.index]
    dataset = TimeSeriesDataSet(
        training.reset_index(drop=True),
        time_idx="time_idx",
        target="target",
        group_ids=["series"],
        max_encoder_length=ENCODER_LENGTH,
        max_prediction_length=1,
        time_varying_known_reals=["time_idx"],
        time_varying_unknown_reals=[*indicators.columns, "time_idx"],
    )
    model = TemporalFusionTransformer.from_dataset(
        dataset, hidden_size=32, attention_head_size=4, dropout=0.1,
        hidden_continuous_size=16, loss=QuantileLoss(),
    )
    return dataset.get_parameters(), model


def forecast(indicators, checkpoint, fitted=None):
    data = dataset_rows(indicators)
    first = int((data.index < FIRST_PREDICTION).sum())
    if len(data) == first:
        return pd.DataFrame(columns=PREDICTION_COLUMNS, index=data.index[:0], dtype=float)
    if first < ENCODER_LENGTH:
        raise ValueError("Histórico insuficiente para a janela do TFT.")

    if fitted is None:
        parameters, model = fit_tft(indicators)
    else:
        parameters, configuration = fitted
        model = TemporalFusionTransformer(**deepcopy(configuration))
    model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
    model.eval()

    # O decoder só recebe time_idx. O placeholder do target permite inferir
    # inclusive na última barra, sem conhecer seu próximo retorno.
    if list(model.hparams.time_varying_reals_decoder) != ["time_idx"]:
        raise ValueError("Variáveis do decoder do TFT incompatíveis com o replay.")
    data["target"] = 0.0
    inference = TimeSeriesDataSet.from_parameters(
        parameters, data.reset_index(drop=True), min_prediction_idx=first,
        stop_randomization=True,
    )
    # Para o EncoderNormalizer, o último alvo do encoder é o retorno realizado
    # no fechamento de t. Nenhum alvo da janela depende de barras após t.
    encoder_targets = indicators["Price"].pct_change(fill_method=None).shift(-1)
    encoder_targets = torch.as_tensor(
        encoder_targets.loc[data.index].to_numpy(), dtype=torch.float32
    )
    windows = encoder_targets.unfold(0, ENCODER_LENGTH, 1)
    normalizer = deepcopy(parameters["target_normalizer"])
    predictions = []
    timestamps = []
    with torch.inference_mode():
        for batch, _ in inference.to_dataloader(train=False, batch_size=64, num_workers=0):
            positions = batch["decoder_time_idx"][:, 0]
            normalizer.fit(windows[positions - ENCODER_LENGTH])
            batch["target_scale"] = normalizer.get_parameters()
            predictions.extend(model(batch)["prediction"].mean(dim=2)[:, 0].numpy())
            timestamps.extend(positions.numpy())
    dates = data.index.take(timestamps)
    prices = data.loc[dates, "Price"]
    forecast_price = prices * (1 + np.asarray(predictions, dtype=float))
    return pd.DataFrame({
        "cotation(t)": prices,
        "prediction(t+1)": forecast_price,
        "pred_return": (forecast_price - prices) / prices,
        "confidence": np.abs(predictions),
    }, index=dates).reindex(data.index[first:])

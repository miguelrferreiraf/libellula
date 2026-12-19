"""Inferência e simulação extraídas do notebook de gestão de banca."""

from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.distributions import Normal


def validate_features(frame):
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("O estado deve ser um DataFrame não vazio.")
    if frame.shape[1] != 29 or frame.columns.has_duplicates:
        raise ValueError("São necessárias 29 features com nomes únicos.")
    if not all(isinstance(name, str) for name in frame.columns):
        raise ValueError("Os nomes das features devem ser strings.")
    if not {"pred_return", "cotation(t)"}.issubset(frame.columns):
        raise ValueError("Faltam pred_return ou cotation(t).")
    if frame.index.has_duplicates or frame.index.hasnans:
        raise ValueError("Timestamps duplicados ou ausentes no estado.")
    if not all(pd.api.types.is_numeric_dtype(dtype) for dtype in frame.dtypes):
        raise ValueError("Todas as features devem ser numéricas.")
    if not np.isfinite(frame.to_numpy(dtype=float)).all():
        raise ValueError("As features contêm NaN ou infinito.")


def validate_bar(bar):
    values = np.asarray([bar[name] for name in ("Open", "High", "Low", "Close")], dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("OHLC deve conter quatro preços positivos e finitos.")
    opening, high, low, close = values
    if high < max(opening, close, low) or low > min(opening, close, high):
        raise ValueError("High e Low não contêm todos os preços da vela.")


def validate_config(config):
    numbers = [config[key] for key in ("initial_capital", "learning_rate", "gamma", "entropy_weight", "drawdown_penalty")]
    if not np.isfinite(np.asarray(numbers, dtype=float)).all():
        raise ValueError("Configuração contém valores não finitos.")
    if config["initial_capital"] <= 0 or config["learning_rate"] <= 0:
        raise ValueError("Capital inicial e taxa de aprendizado devem ser positivos.")
    if not isinstance(config["episodes"], int) or config["episodes"] < 1:
        raise ValueError("episodes deve ser inteiro positivo.")
    if not 0 <= config["gamma"] <= 1 or min(config["entropy_weight"], config["drawdown_penalty"]) < 0:
        raise ValueError("Desconto deve estar em [0, 1]; entropia e penalização não podem ser negativas.")


def new_bank(initial_capital, capital=None, peak=None):
    initial = float(initial_capital)
    current = initial if capital is None else float(capital)
    highest = max(initial, current) if peak is None else float(peak)
    if not np.isfinite([initial, current, highest]).all():
        raise ValueError("Os valores da banca devem ser finitos.")
    if initial <= 0 or current <= 0 or highest < max(initial, current):
        raise ValueError("Capital deve ser positivo e pico deve conter capital atual e inicial.")
    return {"initial_capital": initial, "capital": current, "peak": highest}


def build_observation(feature_values, mean, scale, bank):
    values = np.asarray(feature_values, dtype=float)
    mean = np.asarray(mean, dtype=float)
    scale = np.asarray(scale, dtype=float)
    if any(array.shape != (29,) for array in (values, mean, scale)):
        raise ValueError("Features, média e desvio devem ter dimensão (29,).")
    if not all(np.isfinite(array).all() for array in (values, mean, scale)) or (scale <= 0).any():
        raise ValueError("Normalização exige valores finitos e desvios positivos.")
    bank_values = [bank["capital"] / bank["initial_capital"],
                   1.0 - bank["capital"] / bank["peak"], 0.0, 0.0]
    observation = np.concatenate(((values - mean) / scale, bank_values)).astype(np.float32)
    if not np.isfinite(observation).all():
        raise ValueError("Observação fora da faixa numérica da rede.")
    return observation


class ActorCritic(nn.Module):
    def __init__(self, input_size=33, hidden_sizes=(64, 32), action_size=3):
        super().__init__()
        if input_size != 33 or tuple(hidden_sizes) != (64, 32) or action_size != 3:
            raise ValueError("Arquitetura incompatível com o contrato atual.")
        self.body = nn.Sequential(nn.Linear(input_size, 64), nn.Tanh(), nn.Linear(64, 32), nn.Tanh())
        self.policy = nn.Linear(32, action_size)
        self.log_std = nn.Parameter(torch.full((action_size,), -0.5))
        self.value = nn.Linear(32, 1)
        with torch.no_grad():
            self.policy.bias.copy_(torch.tensor([0.0, -5.0, -5.0]))

    def forward(self, observation):
        hidden = self.body(observation)
        return self.policy(hidden), self.value(hidden).squeeze(-1)

    def distribution(self, location):
        return Normal(location, self.log_std.exp())


def sacred_outputs(action, predicted_return):
    action = np.asarray(action, dtype=float)
    if action.shape != (3,) or not np.isfinite(action).all():
        raise ValueError('A ação deve conter três valores reais finitos.')
    direction = int(np.sign(predicted_return))
    if direction == 0:
        return np.zeros(4, dtype=float)
    bounded = np.exp(-np.logaddexp(0.0, -action))
    positive = np.logaddexp(0.0, action)
    # Proteção contra preço zero por arredondamento de ponto flutuante.
    below = np.clip(bounded, np.finfo(float).eps, 1.0 - np.finfo(float).eps)
    above = np.maximum(positive, np.finfo(float).eps)
    exposure = bounded[0]
    tp = above[1] if direction > 0 else below[1]
    sl = below[2] if direction > 0 else above[2]
    return np.array([direction, exposure, tp, sl], dtype=float)


def execute_trade(outputs, bar):
    outputs = np.asarray(outputs, dtype=float)
    if outputs.shape != (4,) or not np.isfinite(outputs).all():
        raise ValueError("Outputs devem conter quatro valores finitos.")
    direction, exposure, tp_distance, sl_distance = outputs
    if direction not in (-1, 0, 1) or not 0 <= exposure <= 1:
        raise ValueError("Direção ou exposição inválida.")
    validate_bar(bar)
    entry = float(bar["Open"])
    if direction == 0 or exposure == 0:
        return dict(entry=entry, exit=entry, tp=None, sl=None, reason="FORA")
    if min(tp_distance, sl_distance) <= 0:
        raise ValueError("Distâncias de saída devem ser positivas.")
    tp = entry * (1 + direction * tp_distance)
    sl = entry * (1 - direction * sl_distance)
    if not np.isfinite([tp, sl]).all() or min(tp, sl) <= 0:
        raise ValueError("Os níveis não resultam em preços positivos e finitos.")
    if direction * (tp - entry) <= 0 or direction * (sl - entry) >= 0:
        raise ValueError("Níveis devem estar em lados opostos da entrada.")
    tp_hit = bar["High"] >= tp if direction > 0 else bar["Low"] <= tp
    sl_hit = bar["Low"] <= sl if direction > 0 else bar["High"] >= sl
    if sl_hit:
        exit_price, reason = sl, "SL_AMBOS" if tp_hit else "SL"
    elif tp_hit:
        exit_price, reason = tp, "TP"
    else:
        exit_price, reason = float(bar["Close"]), "CLOSE"
    return dict(entry=entry, exit=float(exit_price), tp=float(tp), sl=float(sl), reason=reason)


def settle_trade(capital, outputs, execution):
    capital = float(capital)
    if not np.isfinite(capital) or capital <= 0:
        raise ValueError("Uma operação deve começar com capital positivo e finito.")
    direction, exposure, _, _ = outputs
    quantity = capital * exposure / execution["entry"] if direction else 0.0
    gross = direction * quantity * (execution["exit"] - execution["entry"])
    costs = 0.0
    net = float(gross - costs)
    capital_after = float(capital + net)
    if not np.isfinite([quantity, net, capital_after]).all():
        raise ValueError("Resultado financeiro não finito.")
    return dict(quantity=float(quantity), gross_pnl=float(gross), costs=costs,
                net_pnl=net, capital_after=capital_after)


def load_agent(path):
    payload = torch.load(Path(path), map_location="cpu", weights_only=True)
    if payload["format_version"] != 1 or payload["contract"] != "direction_exposure_relative_tp_sl_v1":
        raise ValueError("Versão ou contrato de checkpoint incompatível.")
    columns = payload["feature_columns"]
    if len(columns) != 29 or len(set(columns)) != 29 or not all(isinstance(c, str) for c in columns):
        raise ValueError("Esquema de features inválido no checkpoint.")
    if not {"pred_return", "cotation(t)"}.issubset(columns):
        raise ValueError("Checkpoint sem as features operacionais necessárias.")
    validate_config(payload["config"])
    mean, scale = payload["mean"].numpy(), payload["scale"].numpy()
    build_observation(np.zeros(29), mean, scale, new_bank(payload["config"]["initial_capital"]))
    model = ActorCritic(**payload["architecture"])
    model.load_state_dict(payload["state_dict"], strict=True)
    if not all(torch.isfinite(parameter).all() for parameter in model.parameters()):
        raise ValueError("Pesos não finitos no checkpoint.")
    model.eval()
    return dict(model=model, feature_columns=columns, mean=mean, scale=scale,
                config=payload["config"], best_episode=payload["best_episode"])


def predict_outputs(agent, observation, *, capital=None, peak=None, initial_capital=None):
    columns = agent["feature_columns"]
    if isinstance(observation, dict):
        observation = pd.Series(observation)
    if isinstance(observation, pd.Series):
        if observation.index.has_duplicates or set(observation.index) != set(columns):
            raise ValueError("A observação deve conter exatamente os 29 nomes do checkpoint.")
        values = observation.loc[columns].to_numpy(dtype=float)
    else:
        values = np.asarray(observation, dtype=float)
    initial = agent["config"]["initial_capital"] if initial_capital is None else initial_capital
    bank = new_bank(initial, capital, peak)
    if capital is not None and peak is None:
        raise ValueError("Informe o pico histórico ao fornecer capital corrente.")
    normalized = build_observation(values, agent["mean"], agent["scale"], bank)
    with torch.no_grad():
        location, _ = agent["model"](torch.as_tensor(normalized))
    predicted_return = values[columns.index("pred_return")]
    return sacred_outputs(location.numpy(), predicted_return)

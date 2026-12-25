"""Contrato de equivalência para os replays JSONL v1 em formato CRLF."""

from hashlib import sha256
import json
import math

WINDOWS = "1d22fa683c95b96f3570f7f9ad75ecea523ed221188cbff78ff6cefe2da9c8b6"
LINUX = "9c64b1fbb54af2fbdd126d3f9b13c1f5b48c00263fcf1272a1cb516a773a2e47"

# Limites absolutos nas unidades originais. Todo outro campo exige igualdade.
LIMITS = {
    "sacred_outputs.exposure": 1e-7,
    "sacred_outputs.tp_distance": 1e-8,
    "sacred_outputs.sl_distance": 1e-8,
    "capital": 1e-6,
    "peak": 1e-6,
    "settlement.capital_after": 1e-6,
    "settlement.gross_pnl": 1e-6,
    "settlement.net_pnl": 1e-6,
    "settlement.quantity": 1e-5,
    "settlement.tp": 1e-8,
    "settlement.sl": 1e-8,
    "settlement.exit": 1e-8,
}
for stage in ("tft", "rl_state"):
    for field in ("confidence", "pred_return", "prediction(t+1)"):
        LIMITS[f"{stage}.{field}"] = 2e-9
for stage in ("risk_envelope", "rl_state"):
    for field in ("evt_var", "evt_cvar", "epf_lower", "epf_upper", "epf_width", "epf_asymmetry"):
        LIMITS[f"{stage}.{field}"] = 1e-12


def compare(expected, actual, path=""):
    if type(expected) is not type(actual):
        raise ValueError(f"{path}: tipo divergente")
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            raise ValueError(f"{path}: campos divergentes {expected.keys() ^ actual.keys()}")
        for key, value in expected.items():
            compare(value, actual[key], f"{path}.{key}" if path else key)
        return
    if isinstance(expected, float):
        if not math.isfinite(expected) or not math.isfinite(actual):
            raise ValueError(f"{path}: valor não finito")
        if abs(expected - actual) <= LIMITS.get(path, 0):
            return
    if expected != actual:
        raise ValueError(f"{path}: {expected!r} != {actual!r}")


def verify_replay(reference, data, platform):
    if sha256(reference).hexdigest() != WINDOWS:
        raise ValueError("Referência Windows incorreta")
    lines = data.splitlines()
    decisions = 0
    for index, (left, right) in enumerate(zip(reference.splitlines(), lines, strict=True), 1):
        expected, actual = json.loads(left), json.loads(right)
        try:
            compare(expected, actual)
        except ValueError as error:
            raise ValueError(f"Linha {index}, {expected['date']}: {error}") from error
        decisions += actual["status"] == "decision"
    if (len(lines), decisions) != (1568, 409):
        raise ValueError("Contagem de barras ou decisões divergente")
    print("Equivalência numérica com Windows confirmada")
    expected_hash = {"linux": LINUX, "win32": WINDOWS}[platform]
    if sha256(data).hexdigest() != expected_hash:
        raise ValueError(f"SHA-256 divergente da referência {platform}")
    print(f"SHA-256 da referência {platform} confirmado")

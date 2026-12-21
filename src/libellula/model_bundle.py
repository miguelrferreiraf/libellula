"""Exportação e recarga dos artefatos de inferência do Libellula."""

import argparse
from dataclasses import dataclass
from hashlib import file_digest
from importlib.metadata import version
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import joblib

TFT_FILE = "tft_model.pth"
RL_FILE = "agent_checkpoint.pt"
PREPROCESSING_FILE = "preprocessing.joblib"
FILES = (TFT_FILE, RL_FILE, PREPROCESSING_FILE)
RUNTIME_PACKAGES = (
    "joblib", "lightning", "numpy", "pandas", "pytorch-forecasting",
    "scikit-learn", "scipy", "torch",
)


@dataclass(frozen=True)
class ModelBundle:
    tft_checkpoint: Path
    rl_checkpoint: Path
    feature_columns: list[str]
    tft_preprocessing: tuple
    fitted_risk: tuple


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def runtime_versions():
    return {package: version(package).split("+", 1)[0] for package in RUNTIME_PACKAGES}


def export_bundle(destination, csv_path, tft_path, rl_path):
    from .features import FIRST_PREDICTION, fit_risk, technical_indicators
    from .replay import load_bars
    from .rl_policy import load_agent
    from .tft import fit_tft

    if destination.exists():
        raise FileExistsError(f"O destino já existe: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    indicators = technical_indicators(load_bars(csv_path, include_change=True))
    parameters, model = fit_tft(indicators)
    risk = fit_risk(indicators)
    agent = load_agent(rl_path)

    with TemporaryDirectory(dir=destination.parent) as temporary:
        staging = Path(temporary) / "bundle"
        staging.mkdir()
        shutil.copyfile(tft_path, staging / TFT_FILE)
        shutil.copyfile(rl_path, staging / RL_FILE)
        joblib.dump({
            "tft": (parameters, dict(model.hparams)),
            "risk": risk,
        }, staging / PREPROCESSING_FILE, compress=3)
        sources = ("features.py", "tft.py", "rl_policy.py", "replay.py")
        manifest = {
            "format_version": 1,
            "instrument": "EUR/USD",
            "interval": "1day",
            "first_prediction": FIRST_PREDICTION.date().isoformat(),
            "reference_csv": {"name": csv_path.name, "sha256": digest(csv_path)},
            "technical_columns": indicators.columns.tolist(),
            "rl_feature_columns": agent["feature_columns"],
            "runtime_versions": runtime_versions(),
            "source_sha256": {name: digest(Path(__file__).with_name(name)) for name in sources},
            "files_sha256": {name: digest(staging / name) for name in FILES},
        }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        staging.rename(destination)


def load_bundle(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest["format_version"] != 1:
        raise ValueError("Formato de pacote de modelos incompatível.")
    if manifest["runtime_versions"] != runtime_versions():
        raise ValueError("Versões de dependências incompatíveis com o pacote de modelos.")
    for name in FILES:
        if digest(directory / name) != manifest["files_sha256"][name]:
            raise ValueError(f"Arquivo do pacote com SHA-256 divergente: {name}")
    # Joblib restaura objetos Python. A origem do pacote precisa ser confiável.
    fitted = joblib.load(directory / PREPROCESSING_FILE)
    return ModelBundle(
        directory / TFT_FILE, directory / RL_FILE, manifest["rl_feature_columns"],
        fitted["tft"], fitted["risk"],
    )


def main():
    from .replay import DEFAULT_CHECKPOINT, DEFAULT_CSV, DEFAULT_TFT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--tft", type=Path, default=DEFAULT_TFT)
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    args = parser.parse_args()
    export_bundle(args.destination, args.csv, args.tft, args.checkpoint)
    print(args.destination.resolve())


if __name__ == "__main__":
    main()

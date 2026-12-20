"""Recarga a versão v1 publicada do pacote de inferência."""

import os
from pathlib import Path

from .model_bundle import FILES, digest, load_bundle

REPOSITORY = "migbora2857/libellula-models"
REVISION = "371e4752b84d9619c6d5e1632c129c9f6d19d453"
MANIFEST_SHA256 = "9de6873694834ac71e217acf07a1fdc0fad08634fc05f21b5567bd565c7f2bbf"
TOKEN_ENV = "LIBELLULA_HF_READ_TOKEN"


def download_bundle(cache_dir):
    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        raise ValueError(f"Defina {TOKEN_ENV} com um token Read do Hugging Face.")

    from huggingface_hub import HfApi, snapshot_download

    try:
        identity = HfApi(token=token).whoami()
        role = (identity.get("auth") or {}).get("accessToken", {}).get("role")
    except Exception as error:
        raise RuntimeError("Falha ao validar a credencial do Hugging Face.") from error
    if role != "read":
        raise ValueError(f"{TOKEN_ENV} precisa ter o papel Read no Hugging Face.")

    try:
        snapshot = snapshot_download(
            repo_id=REPOSITORY, repo_type="model", revision=REVISION, token=token,
            allow_patterns=[f"v1/{name}" for name in (*FILES, "manifest.json")],
            cache_dir=cache_dir,
        )
    except Exception as error:
        raise RuntimeError("Falha ao baixar a revisão v1 do Hugging Face.") from error

    directory = Path(snapshot) / "v1"
    # O manifesto fixado autentica os hashes antes de carregar o Joblib.
    if digest(directory / "manifest.json") != MANIFEST_SHA256:
        raise ValueError("O manifesto baixado diverge da revisão v1 aprovada.")
    return load_bundle(directory)

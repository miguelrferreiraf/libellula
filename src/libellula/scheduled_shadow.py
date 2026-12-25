"""Executa uma coleta em sombra da Twelve Data a partir do agendador local."""

import argparse
import os
from pathlib import Path

from .run_history import record_run


def windows_user_key():
    if os.name != "nt":
        return ""

    import winreg

    # O processo do Codex pode ser anterior ao cadastro da variável de usuário.
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as environment:
            value, _ = winreg.QueryValueEx(environment, "TWELVEDATA_API_KEY")
    except FileNotFoundError:
        return ""
    return value.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manual", action="store_true")
    args = parser.parse_args()
    with record_run("Manual" if args.manual else "Agendada"):
        collect()


def collect():
    from .shadow import main as shadow_main

    user_key = windows_user_key()
    if user_key:
        os.environ["TWELVEDATA_API_KEY"] = user_key

    # Caminho absoluto para compartilhar o SQLite do worker iniciado na raiz.
    database = Path(__file__).resolve().parents[2] / ".libellula/twelvedata-shadow.sqlite3"
    shadow_main(["--provider", "twelvedata", "--once", "--db", str(database)])


if __name__ == "__main__":
    main()

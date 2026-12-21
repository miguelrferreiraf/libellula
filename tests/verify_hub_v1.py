"""Valida o worker com o Hub real e uma barra local, sem API de mercado."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.libellula import hub_bundle, shadow
from replay_equivalence import WINDOWS, verify_replay


def verify(reference, work):
    if sha256(reference).hexdigest() != WINDOWS:
        raise ValueError("Referência incorreta")
    bars = shadow.load_bars(shadow.DEFAULT_CSV, include_change=True)
    # A primeira linha de dados do CSV é a sessão mais recente.
    lines = shadow.DEFAULT_CSV.read_bytes().splitlines(keepends=True)
    history = work / "history.csv"
    history.write_bytes(lines[0] + b"".join(lines[2:]))

    class LocalFeed:
        name = source = close_alignment = "local"

        def __init__(self, token):
            pass

        def initial_cursor(self, first_day):
            return first_day

        def closed_candles(self, start, *, include_first):
            day = bars.index[-1].date().isoformat()
            prices = bars.iloc[-1].drop("Change %").to_dict()
            yield shadow.Candle(day + "T00:00:00Z", day + "T22:00:00Z", day, prices)

    replay = shadow.replay
    records = []

    def capture(actual, *args, **kwargs):
        if not actual.equals(bars):
            raise ValueError("Histórico reconstruído divergente")
        for record in replay(actual, *args, **kwargs):
            records.append(json.dumps(record, allow_nan=False).encode() + b"\r\n")
            yield record

    output = StringIO()
    with (
        patch.dict(shadow.PROVIDERS, {"local": (LocalFeed, "LOCAL_TEST", 60)}, clear=True),
        patch.dict(os.environ, LOCAL_TEST="local"),
        patch.object(shadow, "replay", capture),
        redirect_stdout(output),
    ):
        shadow.main([
            "--hub-v1", "--once", "--provider", "local",
            "--db", str(work / "test.sqlite3"), "--csv", str(history),
        ])

    result = json.loads(output.getvalue())
    if result["mode"] != "shadow" or result["model_revision"] != hub_bundle.REVISION:
        raise ValueError("Modo ou revisão divergente")
    data = b"".join(records)
    decisions = sum(json.loads(row)["status"] == "decision" for row in records)
    print(result["mode"], result["model_revision"], len(records), decisions, sha256(data).hexdigest())
    verify_replay(reference, data, sys.platform)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        verify(Path(sys.argv[1]).read_bytes(), Path(directory))

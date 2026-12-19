"""Dashboard local de leitura do worker em sombra."""

from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3
from time import monotonic
from urllib.request import Request, urlopen

from fastapi import FastAPI
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / ".libellula/twelvedata-shadow.sqlite3"
REPO = "miguelrferreiraf/libellula"
WORKFLOW = "shadow-ci.yml"
CI_LINK = f"https://github.com/{REPO}/actions/workflows/{WORKFLOW}"
CI_ENDPOINT = (
    f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW}"
    "/runs?branch=main&per_page=1"
)

app = FastAPI(title="Libellula em sombra", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.get("/")
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"), media_type="text/html")


@app.get("/api/shadow")
def shadow_snapshot():
    path = Path(os.environ.get("LIBELLULA_DASHBOARD_DB") or DEFAULT_DB)
    snapshot = {"state": "empty", "database": path.name, "candle": None, "decision": None}
    if not path.is_file():
        return {**snapshot, "state": "missing"}

    try:
        # mode=ro impede que a interface crie ou altere a base do worker.
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("BEGIN")
            candle = db.execute("SELECT candle FROM candles ORDER BY opened_at DESC LIMIT 1").fetchone()
            decision = db.execute("""
                SELECT shadow_record FROM candles
                WHERE json_type(shadow_record, '$.sacred_outputs') = 'object'
                ORDER BY opened_at DESC
                LIMIT 1
            """).fetchone()
            if candle:
                snapshot.update(state="ready", candle=json.loads(candle[0]))
            if decision:
                record = json.loads(decision[0])
                snapshot["decision"] = {
                    key: record[key] for key in ("date", "mode", "source", "sacred_outputs")
                }
    except (sqlite3.Error, ValueError, KeyError, TypeError):
        return {"state": "unavailable", "database": path.name, "candle": None, "decision": None}
    return snapshot


@lru_cache(maxsize=1)
def latest_ci(_minute):
    # No máximo uma leitura por minuto nas atualizações normais da interface.
    request = Request(CI_ENDPOINT, headers={"Accept": "application/vnd.github+json"})
    try:
        with urlopen(request, timeout=5) as response:
            runs = json.load(response)["workflow_runs"]
        if not runs:
            return {"state": "empty", "url": CI_LINK}
        run = runs[0]
        return {
            "state": "ready",
            "status": run["status"],
            "conclusion": run["conclusion"],
            "number": run["run_number"],
            "commit": run["head_sha"][:7],
            "updated_at": run["updated_at"],
            "url": f"https://github.com/{REPO}/actions/runs/{int(run['id'])}",
        }
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "unavailable", "url": CI_LINK}


@app.get("/api/ci")
def ci_snapshot():
    return latest_ci(int(monotonic() // 60))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)

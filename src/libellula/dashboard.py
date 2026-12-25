"""Dashboard local de leitura do worker em sombra."""

from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3
from time import monotonic
from urllib.request import Request, urlopen

import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import monitor
from threading import Lock
from .run_history import recent_runs

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / ".libellula/twelvedata-shadow.sqlite3"
REPO = "miguelrferreiraf/libellula"
WORKFLOW = "shadow-ci.yml"
CI_LINK = f"https://github.com/{REPO}/actions/workflows/{WORKFLOW}"
CI_ENDPOINT = (
    f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW}"
    "/runs?branch=main&per_page=1"
)

def shadow_snapshot():
    path = Path(os.environ.get("LIBELLULA_DASHBOARD_DB") or DEFAULT_DB)
    snapshot = {"state": "empty", "database": path.name, "candle": None, "decision": None}
    if not path.is_file():
        return {**snapshot, "state": "missing"}

    try:
        # mode=ro impede que a interface crie ou altere a base do worker.
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("BEGIN")
            rows = db.execute("""
                SELECT candle, json_extract(shadow_record, '$.sacred_outputs.direction'),
                       json_extract(shadow_record, '$.settlement')
                FROM candles ORDER BY opened_at DESC LIMIT 30
            """).fetchall()
            signals = dict(db.execute("""
                SELECT json_extract(shadow_record, '$.date'),
                       json_extract(shadow_record, '$.sacred_outputs.direction')
                FROM candles WHERE shadow_record IS NOT NULL
                ORDER BY opened_at DESC LIMIT 31
            """))
            history = []
            for raw, direction, result in rows:
                settlement = json.loads(result) if result else None
                if settlement:
                    settlement["direction"] = signals.get(settlement["decision_date"])
                history.append(dict(json.loads(raw), direction=direction, settlement=settlement))
            snapshot["history"] = history
            snapshot["total"] = db.execute("SELECT count(*) FROM candles").fetchone()[0]
            decision = db.execute("""
                SELECT shadow_record FROM candles
                WHERE json_type(shadow_record, '$.sacred_outputs') = 'object'
                ORDER BY opened_at DESC
                LIMIT 1
            """).fetchone()
            if rows:
                snapshot.update(state="ready", candle=json.loads(rows[0][0]))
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
    token = os.getenv("LIBELLULA_GITHUB_TOKEN", "").strip()
    if token:
        request.add_header("Authorization", "Bearer " + token)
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
            "sha": run["head_sha"],
            "updated_at": run["updated_at"],
            "url": f"https://github.com/{REPO}/actions/runs/{int(run['id'])}",
        }
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"state": "unavailable", "url": CI_LINK, "error": monitor.failure(error)}



ci_lock = Lock()


def github_period():
    return 60 if os.getenv("LIBELLULA_GITHUB_TOKEN") else 240


def ci_snapshot():
    with ci_lock:
        return latest_ci(int(monotonic() // github_period()))



def lines(*args):
    try:
        return subprocess.check_output(
            args, cwd=ROOT, timeout=5, stderr=subprocess.DEVNULL,
            encoding="utf8", errors="replace", stdin=subprocess.DEVNULL
        ).splitlines()
    except (OSError, subprocess.SubprocessError):
        return ["Consulta indisponível"]


@lru_cache(maxsize=1)
def operations(minute):
    return {
        "docker": [r["detail"] for r in docker_probe()],
        "commits": lines("git", "log", "-8", "--format=%cI · %h · %s"),
        "pushes": lines("git", "reflog", "show", "--all", "--grep-reflog=update by push",
                        "-8", "--date=iso", "--format=%gD · %h"),
    }


def probe(read, seconds):
    lock = Lock()
    cached = lru_cache(maxsize=1)(lambda bucket: read())

    def snapshot():
        with lock:
            return cached(int(monotonic() // seconds))

    return snapshot


def local_status():
    rows = monitor.local(shadow_snapshot()) + monitor.checkpoints()
    branch = lines("git", "rev-parse", "--abbrev-ref", "HEAD")
    commit = lines("git", "rev-parse", "--short", "HEAD")
    changes = lines("git", "status", "--porcelain")
    if "Consulta indisponível" in branch + commit + changes:
        rows.append(monitor.row("Código local", "Git", "unknown", "Confira o Git e a pasta do projeto."))
    else:
        rows.append(monitor.row("Código local", "Git", "warn" if changes else "ok",
                     f"{' '.join(branch)} · {' '.join(commit)} · {len(changes)} alterações locais"))
    return rows


def image_status():
    ci = ci_snapshot()
    if ci.get("sha"):
        return monitor.registry(REPO, ci["sha"], "Última CI")
    sha = lines("git", "rev-parse", "origin/main")
    return monitor.registry(REPO, "".join(sha), "Referência local origin/main")


docker_probe = probe(monitor.containers, 30)
model_probe = probe(monitor.models, 60)
github_probe = probe(lambda: monitor.github(REPO, ci_snapshot()), github_period())
image_probe = probe(image_status, 120)


routes = {"/api/shadow": shadow_snapshot, "/api/ci": ci_snapshot,
          "/api/runs": lambda: recent_runs(),
          "/api/operations": lambda: operations(int(monotonic() // 60)),
          "/api/hub": lambda: [r["name"] + " · " + r["detail"] for r in model_probe()],
          "/api/monitor/local": probe(local_status, 10),
          "/api/monitor/models": model_probe,
          "/api/monitor/docker": docker_probe,
          "/api/monitor/remote": probe(monitor.remote_worker, 30),
          "/api/monitor/github": github_probe,
          "/api/monitor/image": image_probe}
page = Path(__file__).with_name("dashboard.html")
hosts = ["127.0.0.1", "localhost"]

# Mantém a interface ASGI para quem instala requirements-dashboard.txt.
if __name__ != "__main__":
    try:
        from fastapi import FastAPI
        from fastapi.responses import FileResponse
        from starlette.middleware.trustedhost import TrustedHostMiddleware
    except ModuleNotFoundError as error:
        if error.name != "fastapi":
            raise
    else:
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
        app.get("/")(lambda: FileResponse(page))
        for path, handler in routes.items():
            app.get(path)(handler)


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host", "").split(":")[0] not in hosts:
            return self.send_error(400)
        if self.path == "/":
            content, mime = page.read_bytes(), "text/html"
        elif self.path in routes:
            content, mime = json.dumps(routes[self.path]()).encode(), "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    import argparse
    import webbrowser

    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true", help="Abrir o navegador")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", 8000), DashboardHandler) as server:
        url = "http://127.0.0.1:8000/"
        print(url, "· Ctrl+C para encerrar", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

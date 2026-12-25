"""Sondas de leitura para o painel local. Nunca retornar credenciais ou stderr."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen

from .bundle_info import FILES, REPOSITORY, REVISION, TOKEN_ENV
from .run_history import recent_runs

ROOT = Path(__file__).resolve().parents[2]
BR = timezone(timedelta(hours=-3))
# Valores files_sha256 do manifesto v1 aprovado em bundle_info.MANIFEST_SHA256.
EXPECTED = ("570c6b7d3b20d2c5fcafafc9e54130919152b0484678d5fa462ae86e403a483e",
            "6d63781c7f8edc6eb990e8860f3b035a796ada605b770c8ea6c86dd3d8fa2415",
            "6a88d998972f7dbee1ab5eb58542e3c6d748b320f6524fedf126416b6e67e31a")


def row(name, where, state, detail, url=""):
    return dict(name=name, where=where, state=state, detail=detail, url=url,
                at=datetime.now(timezone.utc).isoformat())


def failure(exc):
    if isinstance(exc, HTTPError):
        if exc.headers.get("X-RateLimit-Remaining") == "0":
            reset = exc.headers.get("X-RateLimit-Reset", "")
            when = datetime.fromtimestamp(int(reset), BR).strftime("%H:%M") if reset.isdigit() else "mais tarde"
            return f"Limite do GitHub atingido. Cota renovada a partir de {when} (SP)."
        return f"HTTP {exc.code} · " + {401: "verifique a credencial", 403: "acesso recusado",
            404: "versão ausente ou privada", 429: "limite de consultas"}.get(exc.code, "verifique o serviço")
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "Tempo esgotado. Confira a conexão."
    return "Consulta indisponível. Confira rede, permissões e configuração."


def fetch(url, token="", accept="application/json"):
    headers = {"Accept": accept}
    if token:
        headers["Authorization"] = "Bearer " + token
    with urlopen(Request(url, headers=headers), timeout=5) as response:
        return json.load(response)


def models():
    link = f"https://huggingface.co/{REPOSITORY}/tree/{REVISION}/v1"
    token = os.getenv(TOKEN_ENV, "").strip()
    issue = f"Defina {TOKEN_ENV} no servidor."
    files = None
    if token:
        try:
            data = fetch(f"https://huggingface.co/api/models/{REPOSITORY}/revision/{REVISION}?blobs=true", token)
            if data["sha"] == REVISION:
                files = {item["rfilename"]: item for item in data["siblings"]}
            else:
                issue = "Revisão divergente. Verifique a versão fixada."
        except (OSError, ValueError, KeyError, TypeError) as exc:
            issue = failure(exc)
    rows = []
    for label, filename, expected in zip(("TFT", "RL", "Pré-processamento"), FILES, EXPECTED):
        if files is None:
            state, detail = "unknown", issue
        else:
            item = files.get("v1/" + filename)
            digest = (item or {}).get("lfs", {}).get("sha256")
            if not item:
                state, detail = "bad", "Arquivo ausente · " + filename
            elif not digest:
                state, detail = "unknown", "Arquivo listado sem assinatura SHA-256."
            elif digest != expected:
                state, detail = "bad", "Arquivo divergente. Confira o manifesto aprovado."
            else:
                state, detail = "ok", f"v1 · {REVISION[:8]} · SHA-256 informado confere"
        rows.append(row(label, "Hugging Face", state, detail, link))
    if files is not None:
        present = "v1/manifest.json" in files
        rows.append(row("Manifesto", "Hugging Face", "ok" if present else "bad",
                        "Listado na revisão v1" if present else "Arquivo ausente", link))
    else:
        rows.append(row("Manifesto", "Hugging Face", "unknown", issue, link))
    return rows


def last_due(now):
    due = now.astimezone(BR).replace(hour=11, minute=30, second=0, microsecond=0)
    while due.weekday() >= 5 or due + timedelta(minutes=15) > now:
        due -= timedelta(days=1)
    return due


def local(snapshot):
    now = datetime.now(BR)
    due = last_due(now)
    runs = recent_runs()
    out = []
    for name, subset in (("Agendamento", [r for r in runs or [] if r["source"].startswith(("Agendada", "Automação"))]),
                         ("Última coleta", runs or [])):
        status, detail = "unknown", "Diário indisponível" if runs is None else "Sem registro"
        if subset:
            r = subset[0]
            start = datetime.fromisoformat(r["started"])
            status = {"Sucesso": "ok", "Falha": "bad", "Interrompida": "bad"}.get(r["status"], "wait")
            detail = f"{start.astimezone(BR):%d/%m %H:%M} · {r['source']} · {r['status']} {r['detail']}"
            if r["status"] == "Em execução" and now - start > timedelta(hours=1):
                status, detail = "bad", "Sem confirmação de término há mais de uma hora. Confira o processo."
        if name == "Agendamento" and runs is not None and (not subset or start < due - timedelta(minutes=5)):
            status, detail = "bad", f"Sem execução desde {due:%d/%m %H:%M}. Confira a automação no Codex."
        out.append(row(name, "Codex local" if name == "Agendamento" else "Twelve Data", status, detail))
    bar = snapshot.get("candle")
    if bar:
        fresh = bar["date"] >= due.date().isoformat()
        out.append(row("Cotações", "SQLite", "ok" if fresh else "warn",
                       f"{snapshot['total']} barras · {bar['date']}" + ("" if fresh else " · confira coleta ou feriado")))
        decision = snapshot.get("decision")
        stamp = decision["date"] if decision else "Sem decisão"
        out.append(row("Inferência", "Simulação", "ok" if decision and stamp >= due.date().isoformat() else "warn",
                       f"Última decisão · {stamp} · confira sessões úteis e dados"))
    else:
        out.append(row("Cotações", "SQLite", "bad", "Sem barras legíveis. Confira a base selecionada."))
    free = shutil.disk_usage(ROOT).free / 2**30
    out.append(row("Espaço livre", "Disco do projeto", "warn" if free < 5 else "ok", f"{free:.1f} GiB livres · alerta abaixo de 5 GiB"))
    return out


def checkpoints():
    out = []
    for label, relative, expected in zip(("TFT", "RL"), ("Predictive_TFT_model/tft_model.pth",
            "modelo_RL_gestao_banca/resultados/agent_checkpoint.pt"), EXPECTED):
        try:
            match = sha256((ROOT / "notebooks" / relative).read_bytes()).hexdigest() == expected
            detail = "Cópia local idêntica à v1" if match else "Arquivo diferente da v1. Confira a atualização."
        except OSError:
            match, detail = False, "Modelo local ausente ou ilegível."
        out.append(row(label, "Modelo local", "ok" if match else "bad", detail))
    return out


def github(repo, ci):
    base = f"https://github.com/{repo}"
    api = f"https://api.github.com/repos/{repo}"
    token = os.getenv("LIBELLULA_GITHUB_TOKEN", "").strip()
    rows = []
    try:
        head = fetch(api + "/commits/main", token)["sha"]
        rows.append(row("Código", "GitHub · main", "ok", "Versão publicada · " + head[:8], base + "/commits/main"))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        head = None
        rows.append(row("Código", "GitHub · main", "unknown", failure(exc), base))
    if ci["state"] != "ready":
        rows.append(row("Testes e publicação", "GitHub Actions", "unknown",
                        ci.get("error", "Nenhuma execução disponível"), ci["url"]))
        return rows
    run = ci["url"].rsplit("/", 1)[1]
    if ci.get("conclusion") in ("failure", "timed_out", "action_required"):
        rows.append(row("Resultado da CI", "GitHub Actions", "bad", f"Falha na execução #{ci['number']}. Abra o relatório.", ci["url"]))
    if head and not head.startswith(ci["commit"]):
        rows.append(row("Cobertura da versão", "GitHub Actions", "warn",
                        "A última CI ainda não corresponde à main atual.", ci["url"]))
    try:
        jobs = fetch(api + f"/actions/runs/{int(run)}/jobs", token)["jobs"]
        if not jobs:
            rows.append(row("Testes", "GitHub Actions", "wait", "Aguardando tarefas", ci["url"]))
        for job in jobs:
            name = job["name"]
            title = {"shadow": "Testes do coletor", "dashboard": "Testes do painel",
                     "Publish tested shadow image to GHCR": "Publicação da imagem"}.get(name, name)
            result = job.get("conclusion")
            state, label = {None: ("wait", "Em andamento"), "success": ("ok", "Aprovado"),
                            "skipped": ("warn", "Etapa ignorada"), "cancelled": ("warn", "Cancelada")}.get(
                                result, ("bad", "Falha"))
            step = next((s["name"] for s in job.get("steps", []) if s.get("conclusion") == "failure"), "")
            rows.append(row(title, "GitHub Actions", state, f"#{ci['number']} · {ci['commit']} · {label} {step}",
                            base + f"/actions/runs/{int(run)}/job/{int(job['id'])}"))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        rows.append(row("Etapas da CI", "GitHub Actions", "unknown", failure(exc), ci["url"]))
    return rows


def registry(repo, sha, origin):
    package = repo.lower() + "-shadow"
    link = f"https://github.com/users/{repo.split('/')[0]}/packages/container/package/libellula-shadow"
    if len(sha) != 40 or any(c not in "abcdef0123456789" for c in sha):
        return [row("Imagem publicada", "GHCR", "unknown", "Sem referência da main", link)]
    try:
        token = fetch(f"https://ghcr.io/token?service=ghcr.io&scope=repository:{package}:pull")["token"]
        manifest = fetch(f"https://ghcr.io/v2/{package}/manifests/sha-{sha}", token,
                         "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json")
        ok = manifest.get("schemaVersion") == 2 and bool(manifest.get("layers") or manifest.get("manifests"))
        state, detail = ("ok", "Manifesto acessível") if ok else ("bad", "Manifesto incompleto")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        state, detail = "unknown", failure(exc)
    return [row("Imagem publicada", "GHCR", state, f"{origin} · {sha[:8]} · {detail}", link)]


def containers():
    context = os.getenv("LIBELLULA_DOCKER_CONTEXT", "")
    docker = ["docker", "--context", context] if context else ["docker"]

    def command(*args):
        return subprocess.check_output([*docker, *args], text=True, encoding="utf8", errors="replace",
            stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=6).strip()

    name = context or "Docker ativo"
    out = []
    try:
        name = context or command("context", "show")
        remote = command("context", "inspect", name, "--format", "{{.Endpoints.docker.Host}}")
        if not context or remote.startswith(("npipe:", "unix:")):
            out.append(row("Docker remoto", "Nuvem", "off", "Sem contexto remoto selecionado. Configure LIBELLULA_DOCKER_CONTEXT."))
        else:
            out.append(row("Docker remoto", name, "wait", "Contexto selecionado. Verifique o motor Docker."))
        version = command("version", "--format", "{{.Server.Version}}")
        if out[-1]["state"] == "wait":
            out.pop()
        out.append(row("Motor Docker", name, "ok", "Servidor acessível · " + version))
        images = command("image", "ls", "--format", "{{.Repository}}:{{.Tag}} · {{.ID}} · {{.Size}}")
        matches = [i for i in images.splitlines() if "libellula" in i.lower()]
        out.append(row("Imagens disponíveis", name, "ok" if matches else "warn",
                       " / ".join(matches[:4]) or "Nenhuma imagem Libellula. Verifique download ou compilação."))
        items = command("ps", "-a", "--format", "{{.Names}} · {{.Image}} · {{.Status}}")
        for item in items.splitlines():
            if "libellula" not in item.lower():
                continue
            status = item.split(" · ")[-1].lower()
            state = "ok" if status.startswith(("up ", "exited (0)")) else "bad"
            if "unhealthy" in status:
                state = "bad"
            out.append(row("Contêiner", name, state, item))
        if not any(r["name"] == "Contêiner" for r in out):
            out.append(row("Contêiner", name, "off" if not context else "warn",
                           "Nenhum encontrado. Coletas locais usam Python. Confira o agendador no servidor."))
    except (OSError, subprocess.SubprocessError) as exc:
        if out and out[-1]["state"] == "wait":
            out.pop()
        detail = failure(exc)
        if isinstance(exc, FileNotFoundError):
            detail = "Docker não instalado ou fora do PATH."
        elif isinstance(exc, subprocess.CalledProcessError):
            detail = "Confira o contexto, o acesso e o serviço Docker. " + ("Abra o Docker Desktop." if name == "desktop-linux" else "")
        out.append(row("Consulta Docker", name, "bad", detail))
    return out


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def remote_worker():
    """Lê o painel do servidor somente através de um túnel local explícito."""
    port = os.getenv("LIBELLULA_REMOTE_PORT", "").strip()
    if not port:
        return [row("Coleta remota", "Nuvem", "off", "Sem túnel configurado. Veja LIBELLULA_REMOTE_PORT no README.")]
    if not port.isdecimal() or len(port) > 5 or not 1024 <= int(port) <= 65535 or int(port) == 8000:
        return [row("Coleta remota", "Nuvem", "bad", "Use uma porta local entre 1024 e 65535 diferente de 8000.")]
    try:
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(f"http://127.0.0.1:{int(port)}/api/monitor/local", timeout=5) as response:
            data = json.loads(response.read(65536))
        rows = []
        for item in data:
            if item["name"] not in {"Agendamento", "Última coleta", "Cotações", "Inferência", "Espaço livre", "TFT", "RL"}:
                continue
            if item["state"] not in {"ok", "wait", "bad", "unknown", "warn"}:
                raise ValueError
            age = datetime.now(timezone.utc) - datetime.fromisoformat(item["at"])
            if abs(age.total_seconds()) > 90:
                return [row("Coleta remota", "Nuvem", "warn", "Resposta antiga. Confira relógio e serviço remoto.")]
            rows.append(row(item["name"], "Nuvem", item["state"], str(item["detail"])[:320]))
        if not rows:
            raise ValueError
        return rows
    except (OSError, ValueError, TypeError, KeyError):
        return [row("Coleta remota", "Nuvem", "unknown", "Sem dados recentes. Confira servidor, túnel SSH e painel remoto.")]

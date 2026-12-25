"""Diário local independente do banco de cotações."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3

DATABASE = Path(__file__).resolve().parents[2] / ".libellula/scheduled-runs.sqlite3"


def now():
    return datetime.now(timezone.utc).isoformat()


def describe(error):
    # SystemExit do argparse preserva a exceção do worker como contexto.
    cause = error.__context__ if isinstance(error, SystemExit) else error
    message = str(cause)
    if re.fullmatch(r"Twelve Data (retornou erro|respondeu HTTP|retornou código) [0-9]{3}\.", message):
        return message
    if message.startswith("Defina TWELVEDATA_API_KEY"):
        return "Chave da Twelve Data ausente"
    if message.startswith("Falha de conexão com a Twelve Data"):
        return "Falha de conexão com a Twelve Data"
    if message.startswith("Os insumos mudaram"):
        return "Insumos incompatíveis com o banco"
    return type(cause).__name__ if cause else "Worker encerrado com erro"


def open_log(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.execute("""CREATE TABLE IF NOT EXISTS runs (
        started TEXT PRIMARY KEY, finished TEXT, source TEXT, status TEXT, detail TEXT
    )""")
    return db


_current = ContextVar("scheduled_run", default=None)


def stage(label):
    """Publica somente rótulos internos, sem mensagens ou dados do provedor."""
    context = _current.get()
    if context:
        db, start = context
        db.execute("UPDATE runs SET detail=? WHERE started=?", (label, start))


@contextmanager
def record_run(source, path=DATABASE):
    with closing(open_log(path)) as db:
        start = now()
        db.execute("INSERT INTO runs VALUES (?, NULL, ?, 'Em execução', '')", (start, source))
        token = _current.set((db, start))
        status, detail = "Sucesso", ""
        try:
            stage("Inicialização do coletor")
            yield
        except KeyboardInterrupt:
            status = "Interrompida"
            raise
        except BaseException as error:
            status, detail = "Falha", describe(error)
            raise
        finally:
            _current.reset(token)
            current = db.execute("SELECT detail FROM runs WHERE started=?", (start,)).fetchone()[0]
            if status != "Sucesso":
                detail = " · ".join(filter(None, (current, detail)))
            elif current.startswith("Gravadas") or current == "Nenhuma barra nova":
                detail = current
            db.execute("UPDATE runs SET finished=?, status=?, detail=? WHERE started=?",
                       (now(), status, detail, start))


def recent_runs(path=DATABASE):
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT * FROM runs ORDER BY started DESC LIMIT 50")]
    except sqlite3.Error:
        return None

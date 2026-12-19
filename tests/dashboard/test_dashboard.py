import io
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.libellula import dashboard


class DashboardTest(unittest.TestCase):
    def test_shows_latest_bar_and_separate_latest_decision_without_writing(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "shadow.sqlite3"
            db = sqlite3.connect(database)
            with db:
                db.execute("CREATE TABLE candles (opened_at TEXT, candle TEXT, shadow_record TEXT)")
                db.executemany(
                    "INSERT INTO candles VALUES (?, ?, ?)",
                    [
                        ("1", '{"date":"2026-12-18"}', json.dumps({
                            "date": "2026-12-18", "mode": "shadow", "source": "twelvedata",
                            "sacred_outputs": {"direction": -1, "exposure": 0.5},
                        })),
                        ("2", '{"date":"2026-12-19"}', None),
                    ],
                )
            db.close()
            original = database.read_bytes()
            with patch.dict(os.environ, {"LIBELLULA_DASHBOARD_DB": str(database)}):
                with patch.object(dashboard.sqlite3, "connect", wraps=sqlite3.connect) as connect:
                    result = dashboard.shadow_snapshot()
                    self.assertTrue(connect.call_args.args[0].endswith("?mode=ro"))
                    self.assertTrue(connect.call_args.kwargs["uri"])
            self.assertEqual(result["candle"]["date"], "2026-12-19")
            self.assertEqual(result["decision"]["date"], "2026-12-18")
            self.assertEqual(result["decision"]["mode"], "shadow")
            self.assertEqual(database.read_bytes(), original)

    def test_missing_database_is_not_created(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "missing.sqlite3"
            with patch.dict(os.environ, {"LIBELLULA_DASHBOARD_DB": str(database)}):
                self.assertEqual(dashboard.shadow_snapshot()["state"], "missing")
            self.assertFalse(database.exists())

    def test_ci_reports_success_and_network_failure(self):
        response = {"workflow_runs": [{
            "id": 42, "status": "completed", "conclusion": "success",
            "run_number": 8, "head_sha": "1234567890", "updated_at": "2026-12-18T12:00:00Z",
        }]}
        with patch.object(dashboard, "urlopen", return_value=io.BytesIO(json.dumps(response).encode())):
            result = dashboard.latest_ci(1)
        self.assertEqual(result["conclusion"], "success")
        self.assertEqual(result["commit"], "1234567")
        self.assertTrue(result["url"].endswith("/actions/runs/42"))
        with patch.object(dashboard, "urlopen", side_effect=OSError):
            self.assertEqual(dashboard.latest_ci(2)["state"], "unavailable")

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.libellula.run_history import recent_runs, record_run, stage


class HistoryTest(unittest.TestCase):
    def test_states_and_errors(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "runs.sqlite3"
            self.assertEqual(recent_runs(path), [])
            with record_run("Manual", path):
                self.assertEqual(recent_runs(path)[0]["status"], "Em execução")
            self.assertEqual(recent_runs(path)[0]["status"], "Sucesso")
            with self.assertRaises(SystemExit):
                with record_run("Agendada", path):
                    stage("Consulta de cotações")
                    self.assertEqual(recent_runs(path)[0]["detail"], "Consulta de cotações")
                    try:
                        raise ValueError("Twelve Data retornou erro 401.")
                    except ValueError:
                        raise SystemExit(1)
            failed = recent_runs(path)[0]
            self.assertEqual(failed["status"], "Falha")
            self.assertIn("401", failed["detail"])
            self.assertIn("Consulta de cotações", failed["detail"])
            self.assertTrue(failed["finished"])
            with self.assertRaises(RuntimeError):
                with record_run("Manual", path):
                    raise RuntimeError("segredo")
            self.assertNotIn("segredo", str(recent_runs(path)))

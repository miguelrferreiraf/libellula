from datetime import datetime, timedelta, timezone
import json
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
import io

from src.libellula import monitor as m


class MonitorTests(TestCase):
    def test_due_uses_weekdays_and_grace_period(self):
        monday = datetime(2026, 12, 28, 11, 44, tzinfo=m.BR)
        self.assertEqual(m.last_due(monday).day, 25)
        self.assertEqual(m.last_due(monday + timedelta(minutes=1)).day, 28)

    def test_manual_success_does_not_mask_missing_schedule(self):
        with patch.object(m, "recent_runs", return_value=[
            dict(source="Manual", status="Sucesso", started=datetime.now(m.BR).isoformat(), detail="")
        ]):
            rows = m.local({})
        self.assertEqual([r["state"] for r in rows[:3]], ["bad", "ok", "bad"])

    @patch.dict(m.os.environ, {m.TOKEN_ENV: "fake-private-value"})
    def test_independent_model_failures(self):
        siblings = [{"rfilename": "v1/" + m.FILES[0], "lfs": {"sha256": m.EXPECTED[0]}},
                    {"rfilename": "v1/" + m.FILES[1], "lfs": {"sha256": "wrong"}}]
        with patch.object(m, "fetch", return_value={"sha": m.REVISION, "siblings": siblings}):
            self.assertEqual([r["state"] for r in m.models()], ["ok", "bad", "bad", "bad"])
        with patch.object(m, "fetch", side_effect=HTTPError("", 401, "fake-private-value", {}, None)):
            result = m.models()
            self.assertNotIn("fake-private-value", str(result))
            self.assertEqual(result[0]["state"], "unknown")
            self.assertIn("401", result[0]["detail"])

    def test_actions_links_to_failed_step(self):
        ci = dict(state="ready", url="https://github.com/test/actions/runs/12", number=3, commit="abc")
        jobs = [{"name": "shadow", "id": 4, "conclusion": "failure",
                 "steps": [{"name": "Replay", "conclusion": "failure"}]}]
        with patch.object(m, "fetch", side_effect=[{"sha": "abcde"}, {"jobs": jobs}]):
            result = m.github("org/repo", ci)
        self.assertEqual(result[-1]["state"], "bad")
        self.assertIn("Replay", result[-1]["detail"])
        self.assertTrue(result[-1]["url"].endswith("/job/4"))

    def test_github_limit_is_not_failed_test(self):
        exc = HTTPError("", 403, "", {"X-RateLimit-Remaining": "0"}, None)
        self.assertIn("Limite", m.failure(exc))

    def test_ghcr_manifest(self):
        with patch.object(m, "fetch", side_effect=[{"token": "secret"}, {"schemaVersion": 2, "layers": [{}]}]):
            rows = m.registry("a/b", "a"*40, "CI")
        self.assertEqual(rows[0]["state"], "ok")
        self.assertNotIn("secret", str(rows))

    @patch.dict(m.os.environ, {"LIBELLULA_DOCKER_CONTEXT": "cloud"})
    def test_docker_unhealthy_and_quiet(self):
        commands = ["ssh://example", "29", "libellula-shadow:local", "libellula · Up 3 minutes (unhealthy)"]
        with patch.object(m.subprocess, "check_output", side_effect=commands):
            self.assertEqual(m.containers()[-1]["state"], "bad")
        with patch.object(m.subprocess, "check_output", side_effect=commands[:-1]+[""]):
            self.assertEqual(m.containers()[-1]["state"], "warn")

    def test_remote_discards_links_and_uses_only_loopback(self):
        data = [m.row("Última coleta", "Host", "bad", "Falha", "https://example.com/")]
        with patch.dict(m.os.environ, {"LIBELLULA_REMOTE_PORT": "18000"}), patch.object(m, "build_opener") as build:
            build.return_value.open.return_value = io.BytesIO(json.dumps(data).encode())
            result = m.remote_worker()[0]
            build.return_value.open.assert_called_once_with("http://127.0.0.1:18000/api/monitor/local", timeout=5)
            self.assertEqual(result["url"], "")
            self.assertEqual(result["state"], "bad")

    def test_remote_disabled_and_expired(self):
        with patch.dict(m.os.environ, {"LIBELLULA_REMOTE_PORT": ""}):
            self.assertEqual(m.remote_worker()[0]["state"], "off")
        stale = m.row("Agendamento", "Host", "ok", "Registro")
        stale["at"] = (datetime.now(timezone.utc)-timedelta(minutes=3)).isoformat()
        with patch.dict(m.os.environ, {"LIBELLULA_REMOTE_PORT": "18000"}), patch.object(m, "build_opener") as build:
            build.return_value.open.return_value = io.BytesIO(json.dumps([stale]).encode())
            self.assertEqual(m.remote_worker()[0]["state"], "warn")

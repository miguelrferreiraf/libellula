from pathlib import Path
import unittest

from replay_equivalence import LIMITS, compare, verify_replay


class ReplayEquivalenceTest(unittest.TestCase):
    def test_absolute_limits(self):
        for field, limit in LIMITS.items():
            with self.subTest(field=field):
                compare(0.0, limit, field)
                with self.assertRaises(ValueError):
                    compare(0.0, -limit * 1.01, field)
                with self.assertRaises(ValueError):
                    compare(100000.0, 100000.0 + 2 * limit + 1e-9, field)

    def test_decisions_and_structure_are_exact(self):
        for left, right in [
            ({"sacred_outputs": {"direction": 1}}, {"sacred_outputs": {"direction": -1}}),
            ({"settlement": {"reason": "TP"}}, {"settlement": {"reason": "SL"}}),
            ({"date": "2024-07-19"}, {"date": "2024-07-20"}),
            ({"status": "decision"}, {"status": "missing_rl_state"}),
            ({"indicators": {"Price": 1.0}}, {"indicators": {"Price": 1.000000000001}}),
            ({"capital": None}, {"capital": 0.0}),
            ({"peak": 1.0}, {}),
            ({"capital": 1.0}, {"capital": True}),
        ]:
            with self.subTest(left=left), self.assertRaises(ValueError):
                compare(left, right)

    def test_nonfinite(self):
        for number in (float("nan"), float("inf"), -float("inf")):
            with self.assertRaises(ValueError):
                compare(number, number, "capital")

    def test_reject_untrusted_reference(self):
        with self.assertRaisesRegex(ValueError, "Windows"):
            verify_replay(b"", b"", "linux")


class HistoricalReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / ".libellula"
        windows = root / "hub-download-v1/replay-huggingface-v1.jsonl"
        linux = root / "docker-validation/reference-linux-v1.jsonl"
        if not windows.exists() or not linux.exists():
            raise unittest.SkipTest("Referências privadas ausentes")
        cls.windows = windows.read_bytes()
        cls.linux = linux.read_bytes()

    def test_platforms(self):
        verify_replay(self.windows, self.windows, "win32")
        verify_replay(self.windows, self.linux, "linux")

    def test_truncated(self):
        with self.assertRaises(ValueError):
            verify_replay(self.windows, self.linux.splitlines(keepends=True)[0], "linux")

    def test_equivalence_does_not_replace_exact_hash(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            verify_replay(self.windows, self.linux.replace(b"\r\n", b"\n"), "linux")

"""The protocol must never hide a failure: a failing subTest used to vanish from it (it is reported through addSubTest only)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "test_protocol.py"
SAMPLE = '''import unittest
class T(unittest.TestCase):
    def test_bad(self):
        for i in range(2):
            with self.subTest(i=i):
                self.assertEqual(i, 0)
    def test_good(self):
        with self.subTest("fine"):
            pass
'''


class Recorder(unittest.TestCase):
    def test_failing_subtest_is_listed_as_fail_and_sets_the_exit_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_sample.py").write_text(SAMPLE)
            out = Path(tmp, "out.txt")
            done = subprocess.run([sys.executable, str(SCRIPT), str(out), "--tests", tmp], capture_output=True, text=True, timeout=60)
            lines = out.read_text().splitlines()
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertTrue(any(l.startswith("FAIL") and "test_sample.T.test_bad" in l for l in lines), lines)
        self.assertTrue(any(l.startswith("PASS") and "test_sample.T.test_good" in l for l in lines), lines)
        self.assertIn("1 PASS, 0 SKIP, 1 FAIL", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()

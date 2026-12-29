"""The Python reference on whatever host runs this file (Linux, macOS, Windows; Python 3.10+): hello, a probe with OS-independent output,
CRLF sources and non-ASCII paths.  No fixtures from other tests, no network.

Golden output (programs/portable_probe.expected) was produced by the reference on Linux/CPython 3.13; `@JOIN@` is replaced by
os.path.join("a", "b") because the reference's std.path.join is the host's (a documented platform difference).
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from _support import PROGRAMS, ROOT

sys.path.insert(0, str(ROOT))
from yumiscript_core.version import VERSION


def run(*args, cwd=None):
    env = dict(os.environ)
    env.pop("PYTHONIOENCODING", None)
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *args], capture_output=True, cwd=cwd, timeout=300, env=env)


def text(done):
    return done.stdout.decode("utf-8").replace("\r\n", "\n")


class PythonReference(unittest.TestCase):
    def test_version(self):
        self.assertEqual(text(run("version")).strip(), f"YumiScript {VERSION}")

    def test_hello(self):
        done = run("run", str(ROOT / "examples" / "hello.yus"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(text(done), "Hello, YumiScript!\nSum: 15\nFactorial: 120\nYumiScript\n")

    def test_probe_matches_golden_output(self):
        golden = (PROGRAMS / "portable_probe.expected").read_text(encoding="utf-8").replace("@JOIN@", os.path.join("a", "b"))
        with tempfile.TemporaryDirectory() as cwd:
            done = run("run", str(PROGRAMS / "portable_probe.yus"), cwd=cwd)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(text(done), golden)
            self.assertEqual(Path(cwd, "probe.txt").read_bytes().replace(b"\r\n", b"\n"), "line1\nline2 é\n".encode("utf-8"))

    def test_crlf_source_and_non_ascii_paths(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base) / "тест dir"
            folder.mkdir()
            source = folder / "ü file.yus"
            source.write_bytes('print("x")\r\nlet a = 1\r\nprint(a + 1, "é")\r\n'.encode("utf-8"))
            done = run("run", str(source), cwd=folder)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(text(done), "x\n2 é\n")

    def test_compile_to_bytecode_and_run_it(self):
        with tempfile.TemporaryDirectory() as base:
            out = Path(base) / "hello.ybc"
            self.assertEqual(run("compile", str(ROOT / "examples" / "hello.yus"), "-o", str(out)).returncode, 0)
            self.assertTrue(out.read_bytes().startswith(b"YUMISCBC"))
            done = run("run", str(out))
            self.assertEqual(text(done).splitlines()[0], "Hello, YumiScript!")


if __name__ == "__main__":
    unittest.main()

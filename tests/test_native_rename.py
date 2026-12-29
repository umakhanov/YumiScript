"""std.files.rename: the Python reference (os.replace) and the native profile (rename(2) in selfhost/native/rt/fs.yus) must agree on the
results, the error texts and the files left behind.

The probe is tests/g2_programs/rename_probe.yus; it runs in two identical directories (the reference in one, the native executable in the
other).  The compiler is built from this tree with the bootstrap seed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_rename
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
SOURCE = ROOT / "tests" / "g2_programs" / "rename_probe.yus"
_tmp = None
PROBE = None


def setUpModule():
    global _tmp, PROBE
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-rename-")
    work = Path(_tmp.name)
    for compiler, source, output in ((SEED, ROOT / "selfhost" / "yumic.yus", work / "stage"), (work / "stage", SOURCE, work / "probe")):
        r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))
    PROBE = str(work / "probe")


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def tree(base):
    out = {}
    for current, dirs, names in os.walk(base):
        for name in dirs + names:
            full = Path(current) / name
            out[str(full.relative_to(base))] = "dir" if full.is_dir() else full.read_bytes()
    return out


class Rename(unittest.TestCase):
    def prepare(self, name):
        d = Path(_tmp.name) / name
        (d / "d1").mkdir(parents=True)
        (d / "d3").mkdir()
        (d / "d4").mkdir()
        (d / "d1" / "inner.txt").write_text("I")
        (d / "d3" / "other.txt").write_text("O")
        return d

    def test_reference_and_native_agree(self):
        ref, nat = self.prepare("ref"), self.prepare("nat")
        a = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(SOURCE)], cwd=ref, capture_output=True, text=True)
        b = subprocess.run([PROBE], cwd=nat, capture_output=True, text=True, env={})
        self.assertEqual((a.returncode, a.stderr), (0, ""))
        self.assertEqual((b.returncode, b.stderr), (0, ""))
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(tree(ref), tree(nat))
        self.assertIn("file: ok", a.stdout)
        self.assertIn("[Errno 39] Directory not empty", a.stdout)
        self.assertIn("embedded null character in dst", a.stdout)


if __name__ == "__main__":
    unittest.main()

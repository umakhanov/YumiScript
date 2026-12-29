"""std.files.list: the Python reference (sorted names of Path.iterdir) and the native profile (the same call as list_dir with the reference's name in
its errors, selfhost/native/rt/fs.yus) must print the same lists and the same error texts; list_dir stays the native name.

Probe: tests/g2_programs/list_probe.yus, run in two identical trees.  Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_files_list
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
SOURCE = ROOT / "tests" / "g2_programs" / "list_probe.yus"
_tmp = None
PROBE = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, PROBE
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-list-")
    work = Path(_tmp.name)
    build(SEED, ROOT / "selfhost" / "yumic.yus", work / "stage")
    build(work / "stage", SOURCE, work / "probe")
    PROBE = str(work / "probe")


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def tree(name):
    d = Path(_tmp.name) / name
    (d / "d" / "sub").mkdir(parents=True)
    (d / "d" / "empty").mkdir()
    for n in ("b", "a", "Z", ".hidden", "é", "а", "10", "9"):
        (d / "d" / n).write_text("x")
    return d


class FilesList(unittest.TestCase):
    def test_reference_and_native_agree(self):
        ref, nat = tree("ref"), tree("nat")
        a = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(SOURCE)], cwd=ref, capture_output=True, text=True)
        b = subprocess.run([PROBE], cwd=nat, capture_output=True, text=True)
        self.assertEqual((b.returncode, b.stdout, b.stderr), (a.returncode, a.stdout, a.stderr))
        self.assertIn("error std.files.list: [Errno 2] No such file or directory: 'nothere'", a.stdout)
        self.assertIn("error std.files.list: [Errno 20] Not a directory: 'd/b'", a.stdout)

    def test_list_dir_is_still_there(self):
        probe = Path(_tmp.name) / "ld.yus"
        probe.write_text('import std.files as files\nprint(files.list_dir("."))\ntry { files.list_dir("nothere") } catch e { print(e) }\n')
        build(Path(_tmp.name) / "stage", probe, Path(_tmp.name) / "ld")
        d = tree("ldtree")
        r = subprocess.run([str(Path(_tmp.name) / "ld")], cwd=d / "d", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r)
        self.assertEqual(_strip(r.stdout).splitlines()[1], "std.files.list_dir: [Errno 2] No such file or directory: 'nothere'")


if __name__ == "__main__":
    unittest.main()

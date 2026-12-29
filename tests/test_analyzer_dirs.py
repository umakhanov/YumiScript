"""selfhost/analyzer_packages.yus is_dir / is_file against yumiscript_core.fsprobe (the oracle of ypm.py: os.stat with the CPython 3.13 error rule).

The probe tests/g2_programs/probe_dirs.yus prints "is_dir is_file" for every path given.  A tree with a file, directories, links to a file and to
directories elsewhere, `.`, dangling and looping links, a directory without any permission (the program then runs as `nobody` when the test runs as
root), names with spaces / non-ASCII / a leading dot / 300 characters and paths with trailing "/" and "/." is probed by the native ELF: every answer
must equal fsprobe's (a path fsprobe raises for must give an error).  The Python reference has no `files.list_dir`, so it takes the fallback probe
PATH/../NAME: it must agree on everything except links to directories elsewhere and directories that cannot be entered (known, documented).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_analyzer_dirs
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from yumiscript_core import fsprobe  # noqa: E402

SEED = ROOT / "bootstrap" / "yumic-seed"
PROBE = ROOT / "tests" / "g2_programs" / "probe_dirs.yus"
_tmp = None
EXE = None
TREE = None

RELATIVE = ["file", "dir", "flink", "dlink", "deeplink", "selfdir", "dangling", "loop1", "noperm", "with space", "été", ".hidden", "nothing",
            ".", "..", "dir/..", "dir/../dir", "sub/deep/", "file/", "file/.", "flink/", "dir/inner/", "dir/inner", "dlink/", "deeplink/", "selfdir/",
            "selfdir/dir", "noperm/x", "noperm/", "a" * 300, "dir//", "dir/.", "./dir"]
# the fallback probe of the Python reference is wrong for these (a link to a directory elsewhere; a directory that cannot be entered)
REFERENCE_GAPS = {"deeplink", "selfdir", "deeplink/", "selfdir/", "selfdir/dir", "noperm", "noperm/", "noperm/x"}


def setUpModule():
    global _tmp, EXE, TREE
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-dirs-")
    base = Path(_tmp.name)
    os.chmod(base, 0o755)
    compiler = base / "yumic"
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(compiler), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    EXE = base / "probe"
    r = subprocess.run([str(compiler), "build", str(PROBE), "-o", str(EXE), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    os.chmod(EXE, 0o755)
    TREE = base / "tree"
    TREE.mkdir(mode=0o755)

    def make(rel, kind, target=None):
        p = TREE / rel
        if kind == "dir":
            p.mkdir(parents=True, exist_ok=True)
        elif kind == "file":
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x")
        else:
            os.symlink(target, p)

    make("file", "file")
    make("dir", "dir")
    make("sub/deep", "dir")
    make("dir/inner", "file")
    make("flink", "link", "file")
    make("dlink", "link", "dir")
    make("deeplink", "link", "sub/deep")
    make("selfdir", "link", ".")
    make("dangling", "link", "nowhere")
    make("loop1", "link", "loop2")
    make("loop2", "link", "loop1")
    make("noperm", "dir")
    make("noperm/x", "file")
    os.chmod(TREE / "noperm", 0)
    make("with space", "dir")
    make("été", "dir")
    make(".hidden", "dir")
    for dirpath, dirs, names in os.walk(TREE):
        for name in dirs:
            if not (Path(dirpath) / name).is_symlink() and name != "noperm":
                os.chmod(Path(dirpath) / name, 0o755)


def tearDownModule():
    os.chmod(TREE / "noperm", 0o755)
    _tmp.cleanup()


def unprivileged():
    if os.getuid() == 0:
        os.setgid(65534)
        os.setuid(65534)


ORACLE = ("import sys\nsys.path.insert(0, %r)\nfrom yumiscript_core import fsprobe\nfor p in sys.argv[1:]:\n"
          "    try: print(str(fsprobe.is_dir(p)).lower(), str(fsprobe.is_file(p)).lower())\n    except Exception: print('ERR')\n") % str(ROOT)


def wanted(paths):
    r = subprocess.run([sys.executable, "-c", ORACLE] + paths, capture_output=True, text=True, preexec_fn=unprivileged)
    return r.stdout.splitlines()


class DirectoryProbeTests(unittest.TestCase):
    def paths(self, names):
        return [str(TREE) + "/" + n for n in names]

    def test_native_answers_equal_fsprobe(self):
        paths = self.paths(RELATIVE) + ["/", "/tmp/", "/nonexistent/"]
        want = wanted(paths)
        r = subprocess.run([str(EXE)] + paths, capture_output=True, text=True, preexec_fn=unprivileged, timeout=60)
        got = r.stdout.splitlines()
        self.assertEqual(len(got), len(paths), r.stderr)
        for path, g, w in zip(paths, got, want):
            with self.subTest(path.replace(str(TREE), "<T>")):
                if w == "ERR":
                    self.assertTrue(g.startswith("ERR"), g)
                else:
                    self.assertEqual(g, w)

    def test_the_reference_agrees_except_for_the_documented_gaps(self):
        names = [n for n in RELATIVE if n not in REFERENCE_GAPS and n != "a" * 300]
        paths = self.paths(names)
        want = wanted(paths)
        r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(PROBE), "--"] + paths, capture_output=True, text=True, timeout=300,
                           preexec_fn=unprivileged)
        got = r.stdout.splitlines()
        self.assertEqual(len(got), len(paths), r.stderr)
        for path, g, w in zip(paths, got, want):
            with self.subTest(path.replace(str(TREE), "<T>")):
                self.assertEqual(g, w)


if __name__ == "__main__":
    unittest.main()

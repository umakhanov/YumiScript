"""G.2: the table generators written in YumiScript (selfhost/build/gen_std_names.yus, std_coverage.yus) give the same bytes as the committed files
and fail on a stale one.  They are built here with the bootstrap seed; no Python and no Rust tool is needed to run them (the reference and the Rust
VM answers come from the recorded snapshot tests/manifests/std_reference.json).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_g2_ports
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
WORK = None


def setUpModule():
    global WORK
    if not SEED.exists():
        raise unittest.SkipTest("no bootstrap seed")
    WORK = Path(tempfile.mkdtemp(prefix="g2ports-"))
    for name in ("gen_std_names", "std_coverage", "gen_unicode"):
        r = subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / "build" / (name + ".yus")), "-o", str(WORK / name), "--profile=v3"],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError(name + ": " + r.stdout + r.stderr)


def tearDownModule():
    shutil.rmtree(WORK, ignore_errors=True)


def run(name, *args, timeout=900):
    return subprocess.run([str(WORK / name), "--root=" + str(ROOT), *args], capture_output=True, text=True, timeout=timeout, cwd=ROOT)


class NamesGenerator(unittest.TestCase):
    def test_the_written_table_is_the_committed_file_byte_for_byte(self):
        out = WORK / "analyzer_std.out"
        r = run("gen_std_names", "--out=" + str(out))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(out.read_bytes(), (ROOT / "selfhost" / "analyzer_std.yus").read_bytes())

    def test_check_passes_on_the_committed_table(self):
        r = run("gen_std_names", "--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_check_fails_on_a_stale_table(self):
        stale = WORK / "stale.yus"
        stale.write_bytes((ROOT / "selfhost" / "analyzer_std.yus").read_bytes().replace(b'"abs"', b'"abz"', 1))
        self.assertNotEqual(stale.read_bytes(), (ROOT / "selfhost" / "analyzer_std.yus").read_bytes())
        r = run("gen_std_names", "--check", "--out=" + str(stale))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_a_usage_error_is_exit_2(self):
        r = run("gen_std_names", "--no-such-option")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class CoverageGenerator(unittest.TestCase):
    def test_check_passes_on_the_committed_table(self):
        r = run("std_coverage", "--check", "--compiler=" + str(SEED), "--work=" + str(WORK / "cov"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_usage_error_is_exit_2(self):
        r = run("std_coverage", "--no-such-option")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class UnicodeGenerator(unittest.TestCase):
    """selfhost/build/gen_unicode.yus writes the four Unicode table files from the recorded CPython snapshot (tests/manifests/unicode_cpython.json)"""

    def test_check_passes_on_the_committed_files(self):
        r = run("gen_unicode", "--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_files_equal_what_the_three_python_scripts_write(self):
        # the scripts run in a copy of the tree (they write into their own root), on the same host CPython that recorded the snapshot
        import json
        import unicodedata
        recorded = json.loads((ROOT / "tests" / "manifests" / "unicode_cpython.json").read_text(encoding="utf-8"))
        if recorded["python"] != sys.version.split()[0] or recorded["unicode"] != unicodedata.unidata_version:
            self.skipTest("this CPython (%s, Unicode %s) is not the one that recorded the snapshot (%s, Unicode %s): the comparison needs the same host (a SKIP, not a pass)"
                          % (sys.version.split()[0], unicodedata.unidata_version, recorded["python"], recorded["unicode"]))
        tree = WORK / "pytree"
        for rel in ("scripts/gen_unicode.py", "selfhost/std/tools/gen_tables.py", "selfhost/native/tools/gen_uni.py"):
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, tree / rel)
        for rel in ("yumiscript_core", "native_runtime/src", "selfhost/native/rt"):
            (tree / rel).mkdir(parents=True, exist_ok=True)
        (tree / "yumiscript_core" / "__init__.py").write_text("")
        for rel in ("scripts/gen_unicode.py", "selfhost/std/tools/gen_tables.py", "selfhost/native/tools/gen_uni.py"):
            r = subprocess.run([sys.executable, str(tree / rel)], capture_output=True, text=True, cwd=tree)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for rel in ("yumiscript_core/unicode_data.py", "selfhost/std/_unicode_tables.yus", "selfhost/std/_unprintable.yus", "selfhost/native/rt/unitab.yus"):
            self.assertEqual((tree / rel).read_bytes(), (ROOT / rel).read_bytes(), rel)
        python_rust = (tree / "native_runtime/src/unicode_data.rs").read_bytes()
        committed = (ROOT / "native_runtime/src/unicode_data.rs").read_bytes()
        self.assertEqual(committed.split(b"\n\n", 1)[0], python_rust.rstrip(b"\n"))

    def test_a_changed_snapshot_makes_check_fail(self):
        data = (ROOT / "tests" / "manifests" / "unicode_cpython.json").read_text(encoding="utf-8")
        changed = WORK / "changed_unicode.json"
        changed.write_text(data.replace('"ALPHA":[65,', '"ALPHA":[66,', 1), encoding="utf-8")
        self.assertNotEqual(changed.read_text(encoding="utf-8"), data)
        r = run("gen_unicode", "--check", "--data=" + str(changed))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_a_usage_error_is_exit_2(self):
        r = run("gen_unicode", "--no-such-option")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

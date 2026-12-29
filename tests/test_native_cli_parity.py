"""G.2: docs/CLI_PARITY.md is generated and checked by a YumiScript program (selfhost/build/cli_parity.yus), not by Python.  The program replays every probe of the
recording tests/manifests/cli_oracle.json (the answers of the Python CLI, taken once by devtools/record_cli_oracle.py) on the native tools built here from this tree
with the bootstrap seed, and compares.  The tests: the committed table is what the tools do now; a changed answer of the oracle, a note without a review line and a
usage error are refused.  Takes a few minutes (six tools are built).  The probes run in /tmp/yumiscript-cli-parity: do not run two copies at once.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_cli_parity
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
WORK = None
TOOLS = {"yumiscript": "cli/yumiscript.yus", "yumiscript-ypm": "ypm/main.yus", "yumiscript-edit": "cli/edit.yus", "yumiscript-sim": "cli/sim.yus", "yumic": "yumic.yus",
         "yumiscript-vm": "vm/yumiscript_vm.yus"}


def build(source, out):
    r = subprocess.run([str(SEED), "build", str(source), "-o", str(out), "--profile=v3"], capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError(str(source) + ": " + r.stdout + r.stderr)


def setUpModule():
    global WORK
    if not SEED.exists():
        raise unittest.SkipTest("no bootstrap seed")
    WORK = Path(tempfile.mkdtemp(prefix="cliparity-"))
    (WORK / "tools").mkdir()
    for name, src in TOOLS.items():
        build(ROOT / "selfhost" / src, WORK / "tools" / name)
    build(ROOT / "selfhost" / "build" / "cli_parity.yus", WORK / "cli_parity")


def tearDownModule():
    shutil.rmtree(WORK, ignore_errors=True)


def run(*args, timeout=900):
    return subprocess.run([str(WORK / "cli_parity"), "--root=" + str(ROOT), "--tools=" + str(WORK / "tools"), *args], capture_output=True, text=True, timeout=timeout, cwd=ROOT)


class CliParity(unittest.TestCase):
    def test_the_committed_table_is_what_the_tools_do_now(self):
        r = run("--check")
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])

    def test_the_printed_table_is_the_committed_file_byte_for_byte(self):
        r = run()
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        self.assertEqual(r.stdout.encode("utf-8"), (ROOT / "docs" / "CLI_PARITY.md").read_bytes())

    def test_a_changed_oracle_answer_is_a_difference_that_must_be_documented(self):
        data = json.loads((ROOT / "tests" / "manifests" / "cli_oracle.json").read_text(encoding="utf-8"))
        data["probes"]["run"]["oracle"]["out"] = "something else\n"
        changed = WORK / "oracle_changed.json"
        changed.write_text(json.dumps(data), encoding="utf-8")
        r = run("--check", "--data=" + str(changed))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("differ without a documented reason", r.stderr)

    def test_a_note_without_a_review_line_is_refused(self):
        data = json.loads((ROOT / "tests" / "manifests" / "cli_oracle.json").read_text(encoding="utf-8"))
        del data["review"]["doctor"]
        changed = WORK / "no_review.json"
        changed.write_text(json.dumps(data), encoding="utf-8")
        r = run("--check", "--data=" + str(changed))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("list different keys", r.stderr)

    def test_a_stale_table_is_exit_1(self):
        # a recording that says a note-less probe differs is refused; a table that is not the committed one is reported: use a copy of the root with an altered table
        root = WORK / "root"
        (root / "docs").mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / "selfhost" / "ypm", root / "selfhost" / "ypm", dirs_exist_ok=True)
        shutil.copytree(ROOT / "yumiscript_core" / "templates", root / "yumiscript_core" / "templates", dirs_exist_ok=True)
        text = (ROOT / "docs" / "CLI_PARITY.md").read_text(encoding="utf-8").replace("| identical |", "| identicalX |", 1)
        (root / "docs" / "CLI_PARITY.md").write_text(text, encoding="utf-8")
        r = subprocess.run([str(WORK / "cli_parity"), "--root=" + str(root), "--tools=" + str(WORK / "tools"), "--check", "--data=" + str(ROOT / "tests" / "manifests" / "cli_oracle.json")],
                           capture_output=True, text=True, timeout=900)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("differs from what the tools do now", r.stdout)

    def test_a_usage_error_is_exit_2(self):
        r = run("--no-such-option")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

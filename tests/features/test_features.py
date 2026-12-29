"""The programs behind docs/FEATURES_VS_RU.md: NAME.yus shows what works, NAME_no.yus what does not (yet).  The first comment lines of a file say what must happen:

  // run            it runs and prints exactly the `//= ` lines
  // refused: TEXT  `yumiscript check` or the run ends with an error that contains TEXT
  // silent[: TEXT] `yumiscript check` says nothing at all; the run fails with TEXT, or prints the `//= ` lines
  // warned: TEXT   `yumiscript check` prints a warning that contains TEXT and ends with 0; the program runs and prints the `//= ` lines
  // wrong          it runs, but prints something that a reader would not expect (the `//= ` lines)
  // trace          it fails, and the message does not say who called the function that failed
  // by design      (before one of the others) left out on purpose

When a missing thing appears in the language its _no file turns red here: then the file and the row of the table change together.

Run:  cd tests/features && PYTHONPATH=../.. YUMI_TOOLS_DIR=DIRECTORY python3 -m unittest test_features      (YUMI_TOOLS_DIR: the tools, by default they are built from this tree)
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PAGE = ROOT / "docs" / "FEATURES_VS_RU.md"
WORK = None
BIN = None
TOOLS = {"yumiscript": "cli/yumiscript.yus", "yumic": "yumic.yus", "yumiscript-vm": "vm/yumiscript_vm.yus", "yumiscript-edit": "cli/edit.yus", "yumiscript-ypm": "ypm/main.yus"}


def setUpModule():
    global WORK, BIN
    WORK = Path(tempfile.mkdtemp(prefix="features-"))
    if os.environ.get("YUMI_TOOLS_DIR"):
        BIN = Path(os.environ["YUMI_TOOLS_DIR"])
        return
    BIN = WORK / "bin"
    BIN.mkdir()
    for name, source in TOOLS.items():
        subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / source), "-o", str(BIN / name), "--profile=v3"], check=True, capture_output=True, timeout=600)


def tearDownModule():
    shutil.rmtree(WORK, ignore_errors=True)


def yumiscript(*args):
    env = dict(os.environ, TMPDIR=str(WORK))
    for name in ("YUMI_HINTS", "YUMI_NATIVE_VM"):
        env.pop(name, None)
    return subprocess.run([str(BIN / "yumiscript"), *args], capture_output=True, text=True, timeout=120, cwd=WORK, env=env, stdin=subprocess.DEVNULL)


def programs():
    return sorted(HERE.glob("*.yus"))


def outcome(path):
    """(what must happen, its text, the lines that must be printed)"""
    lines = path.read_text(encoding="utf-8").split("\n")
    head = [l[3:] for l in lines[:2] if l.startswith("// ") and l != "// by design"][0]
    word, _, text = head.partition(": ")
    return word, text, "".join(l[4:] + "\n" for l in lines if l.startswith("//= "))


class Programs(unittest.TestCase):
    maxDiff = None

    def test_every_program_does_what_its_first_line_says(self):
        for path in programs():
            word, text, printed = outcome(path)
            with self.subTest(path.name):
                check, run = yumiscript("check", str(path)), yumiscript("run", str(path))
                said = check.stdout + check.stderr + run.stderr
                if word == "warned":
                    self.assertEqual((check.returncode, run.returncode, run.stdout), (0, 0, printed), run.stderr)
                    self.assertIn(text, check.stdout)
                    continue
                if word in ("run", "wrong", "silent"):
                    self.assertEqual((check.returncode, check.stdout + check.stderr), (0, ""))
                if word in ("run", "wrong") or (word == "silent" and not text):
                    self.assertEqual((run.returncode, run.stdout), (0, printed), run.stderr)
                elif word in ("refused", "silent"):
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(text, said)
                elif word == "trace":
                    self.assertNotEqual(run.returncode, 0)
                    self.assertRegex(run.stderr, r"\n  inner called at .*:2:21\n  outer called at .*:4:1\n$")
                else:
                    self.fail("unknown first line: " + word)

    def test_the_table_and_the_programs_say_the_same(self):
        rows, named, wrong = 0, set(), []
        for line in PAGE.read_text(encoding="utf-8").split("\n"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line)]
            if len(cells) != 9 or not cells[1].isdigit():
                continue
            rows += 1
            if int(cells[1]) != rows:
                wrong.append(f"row {cells[1]} stands at place {rows}")
            status = re.match(r"(намеренно нет|есть|частично|нет)\b", cells[4])
            proofs = re.findall(r"`([a-z_0-9A-Z./]+)`", cells[5])
            if status is None or not proofs:
                wrong.append(f"row {rows}: no status or no proof")
                continue
            here = []
            for name in proofs:
                if (HERE / (name + ".yus")).exists():
                    here.append(name)
                elif not (hasattr(Tools, name) or any(p.stem == name for p in (ROOT / "tests").rglob(name + ".*"))):
                    wrong.append(f"row {rows}: no such proof: {name}")
            named.update(here)
            lacking = [n for n in here if n.endswith("_no")]
            if status[1] == "есть" and lacking:
                wrong.append(f"row {rows}: 'есть', but {lacking}")
            if status[1] in ("нет", "намеренно нет") and len(lacking) != len(here):
                wrong.append(f"row {rows}: '{status[1]}', but a program of it works")
            if status[1] != "есть" and not cells[7]:
                wrong.append(f"row {rows}: is it needed for 1.0?")
        wrong += [f"{p.name} is in no row" for p in programs() if p.stem not in named]
        self.assertEqual(wrong, [])
        self.assertGreater(rows, 80)


class Tools(unittest.TestCase):
    """What the tools do in the small project of tests/features/project (rows of the table name these tests)."""

    def in_project(self, *args, text=""):
        folder = Path(tempfile.mkdtemp(dir=WORK)) / "project"
        shutil.copytree(HERE / "project", folder)
        env = dict(os.environ, TMPDIR=str(WORK))
        for name in ("YUMI_HINTS", "YUMI_NATIVE_VM"):
            env.pop(name, None)
        return subprocess.run([str(BIN / "yumiscript"), *args], capture_output=True, text=True, timeout=120, cwd=folder, env=env, input=text)

    def test_functions_of_a_test_file_are_run(self):
        r = self.in_project("test")
        self.assertEqual((r.returncode, "FAIL test_wrong" in r.stdout), (1, True), r.stdout + r.stderr)

    def test_check_goes_over_the_project(self):
        r = self.in_project("check")
        self.assertEqual((r.returncode, r.stdout), (0, "src/b.yus:1:1: W401 nobody uses the import a\n6 files: no errors, 1 warning\n"))

    def test_files_that_import_each_other_are_refused(self):
        r = self.in_project("run")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("circular import", r.stderr)

    def test_debugger(self):
        r = self.in_project("debug", "src/steps.yus", text="break 3\ncontinue\nprint twice\nbt\ncontinue\nlocals\nquit\n")
        said = r.stdout + r.stderr
        self.assertIn("return twice + 1", said)
        self.assertIn("#1 <main>", said)
        self.assertIn("twice = 2", said)

    def test_profiler_counts_steps_not_time(self):
        r = self.in_project("profile", "src/steps.yus")
        self.assertIn("VM steps", r.stderr)
        self.assertIn("steps.yus:work", r.stderr)
        self.assertNotIn("seconds", r.stderr)

    def test_repl_shows_only_what_is_printed(self):
        r = self.in_project("repl", text="let a = 20\na + 1\nprint(a + 2)\n")
        self.assertIn("22", r.stdout)
        self.assertNotIn("21", r.stdout)

    def test_no_iphone_and_no_coverage(self):
        for args in (["build", "src/main.yus", "--ios", "-o", "a.ipa"], ["test", "--coverage"]):
            r = self.in_project(*args)
            self.assertNotEqual(r.returncode, 0, args)

    def test_a_program_that_must_be_built(self):
        """the debugger builds it for itself, the profiler says that it cannot (before, the program just ran, without either and without a word)"""
        r = self.in_project("debug", "src/table.yus", text="next\nquit\n")
        self.assertEqual(r.returncode, 130, r.stderr)
        self.assertIn("table.yus:2  print(csv.records", r.stderr)
        self.assertNotIn("[", r.stdout)
        r = self.in_project("profile", "src/table.yus", text="quit\n")
        self.assertEqual((r.returncode, r.stdout), (3, ""), r.stderr)
        self.assertIn("yumiscript profile cannot run this program yet", r.stderr)

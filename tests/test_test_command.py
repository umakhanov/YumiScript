"""`yumiscript test`: functions named test_... that nobody calls are run and counted; std.testing.equal says what it got and what it expected, the same text in every executor.

Run:  cd tests && PYTHONPATH=.. YUMI_TOOLS_DIR=DIRECTORY python3 -m unittest test_test_command      (YUMI_TOOLS_DIR: the tools, by default they are built from this tree)"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
RUST = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
TOOLS = {"yumiscript": "cli/yumiscript.yus", "yumic": "yumic.yus", "yumiscript-vm": "vm/yumiscript_vm.yus", "yumiscript-edit": "cli/edit.yus", "yumiscript-ypm": "ypm/main.yus"}


class TestCommand(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="testcmd-"))
        cls.bin = Path(os.environ["YUMI_TOOLS_DIR"]) if os.environ.get("YUMI_TOOLS_DIR") else cls.dir / "bin"
        if not os.environ.get("YUMI_TOOLS_DIR"):
            cls.bin.mkdir()
            for name, source in TOOLS.items():
                subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / source), "-o", str(cls.bin / name), "--profile=v3"], check=True, capture_output=True, timeout=600)
        cls.env = {k: v for k, v in os.environ.items() if k not in ("YUMI_HINTS", "YUMI_NATIVE_VM")}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def run_file(self, text):
        folder = Path(tempfile.mkdtemp(dir=self.dir))
        (folder / "test_it.yus").write_text(text, encoding="utf-8")
        r = subprocess.run([str(self.bin / "yumiscript"), "test", "."], cwd=folder, capture_output=True, text=True, timeout=200, env=self.env)
        return r.returncode, r.stdout.replace(str(folder), "."), r.stderr.replace(str(folder), ".")

    def test_a_function_that_nobody_calls_is_run(self):
        body = "import std.testing as testing\n%sfn test_good() { testing.equal(1 + 1, 2) }\nfn test_bad() { testing.equal(1 + 1, 3) }\nfn test_last() { }\n"
        for more in ("", "import std.csv as csv\nprint(len(csv.records(\"a\\n1\\n\")))\n"):            # on the virtual machine, and built because of csv.records
            code, out, err = self.run_file(body % more)
            self.assertEqual(code, 1)
            self.assertIn("  ok   test_good\n", out)
            self.assertRegex(out, r"  FAIL test_bad: \S*test_it\.yus:\d+:17: std\.testing\.equal: values are not equal: got 2, expected 3\n  ok   test_last\n")
            self.assertIn("0/1 passed", out)
            self.assertEqual(err, "FAIL ./test_it.yus 1 of 3 test functions failed\n")

    def test_what_is_called_already_is_not_called_again(self):
        code, out, _ = self.run_file("fn test_a() { print(\"a\") }\nfn test_b(x) { print(x) }\nfn test_c() { print(\"c\") }\ntest_a()\nlet later = [test_b]\nlater[0](2)\n")
        self.assertEqual((code, out.split("PASS")[0]), (0, "a\n2\nc\n  ok   test_c\n"))

    def test_a_test_that_needs_an_argument_has_not_passed(self):
        code, out, _ = self.run_file("fn test_a(x) { print(x) }\nfn test_b(x = 2) { print(x) }\n")
        self.assertEqual(code, 1)
        self.assertIn("  ok   test_b\n  FAIL test_a: it needs an argument, so it was not run\n", out)

    def test_before_and_after(self):
        body = ("import std.testing as testing\n%svar log = [\"file\"]\nfn before_each() { log.add(\"before\") }\nfn after_each() { log.add(\"after\") }\nfn after_all() { print(log.join(\" \")) }\n"
                "fn test_a() { log.add(\"a\") }\nfn test_bad() { log.add(\"bad\") ; throw \"no\" }\nfn test_c() { log.add(\"c\") }\n")
        for more in ("", "import std.csv as csv\nprint(len(csv.records(\"a\\n1\\n\")))\n"):
            code, out, err = self.run_file(body % more)
            self.assertEqual((code, err), (1, "FAIL ./test_it.yus 1 of 3 test functions failed\n"))
            self.assertIn("  ok   test_a\n  FAIL test_bad: no\n  ok   test_c\nfile before a after before bad after before c after\n", out)

    def test_what_goes_wrong_before_and_after(self):
        code, out, err = self.run_file("var n = 0\nfn before_each() { n += 1 ; if n == 1 { throw \"no table\" } }\nfn after_each() { if n == 2 { throw \"still open\" } }\n"
                                       "fn test_a() { print(\"never\") }\nfn test_b() { print(\"b\") }\nfn test_c() { print(\"c\") }\n")
        self.assertEqual((code, out, err), (1, "  FAIL test_a: before_each: no table\nb\n  FAIL test_b: after_each: still open\nc\n  ok   test_c\n0/1 passed\n", "FAIL ./test_it.yus 2 of 3 test functions failed\n"))
        code, out, err = self.run_file("fn after_all() { throw \"left\" }\nfn test_a() { }\n")
        self.assertEqual((code, out, err), (1, "  ok   test_a\n  FAIL after_all: left\n0/1 passed\n", "FAIL ./test_it.yus after_all failed\n"))
        # called by the file itself, or without a test: nobody's setup
        self.assertEqual(self.run_file("fn before_each() { print(\"mine\") }\nbefore_each()\nfn test_a() { }\n")[:2], (0, "mine\n  ok   test_a\nPASS ./test_it.yus\n1/1 passed\n"))
        self.assertEqual(self.run_file("fn before_each() { print(\"mine\") }\n")[:2], (0, "PASS ./test_it.yus\n1/1 passed\n"))
        # names of tests that look like the places that are filled in
        self.assertEqual(self.run_file("fn test_before() { }\nfn test_lines() { }\n")[0], 0)

    def test_chosen_functions(self):
        folder = Path(tempfile.mkdtemp(dir=self.dir))
        (folder / "tests" / "deep").mkdir(parents=True)
        (folder / "yumiscript.toml").write_text('[package]\nentry = "a.yus"\nname = "a"\nversion = "0.1.0"\n')
        (folder / "tests" / "test_a.yus").write_text('fn after_each() { print("clean") }\nfn test_one() { print("a one") }\nfn test_two() { print("a two") }\nfn test_three() { throw "bad" }\n')
        (folder / "tests" / "deep" / "test_b.yus").write_text('print("b")\nfn test_one() { print("b one") }\n')
        (folder / "tests" / "test_c.yus").write_text('fn test_self() { print("self") }\ntest_self()\n')

        def ask(*args):
            r = subprocess.run([str(self.bin / "yumiscript"), "test", *args], cwd=folder, capture_output=True, text=True, timeout=200, env=self.env)
            return r.returncode, [x for x in r.stdout.replace(str(folder) + "/", "").splitlines()], r.stderr.replace(str(folder) + "/", "")
        self.assertEqual(ask("test_two"), (0, ["a two", "clean", "  ok   test_two", "PASS tests/test_a.yus", "1/1 passed"], ""))
        self.assertEqual(ask("test_one"), (0, ["b", "b one", "  ok   test_one", "PASS tests/deep/test_b.yus", "a one", "clean", "  ok   test_one", "PASS tests/test_a.yus", "2/2 passed"], ""))
        self.assertEqual(ask("tests/test_a.yus", "test_three", "test_two")[:2], (1, ["a two", "clean", "  ok   test_two", "  FAIL test_three: bad", "clean", "0/1 passed"]))
        self.assertEqual(ask("test_nine"), (1, [], "YumiScript error: no function test_nine in the test files under tests\n"))
        code, out, err = ask("test_self")
        self.assertEqual((code, out), (1, ["self", "0/1 passed"]))
        self.assertIn("the file names test_self itself, so it cannot be chosen: run the whole file", err)
        self.assertEqual(ask("a", "b")[0], 2)

    def test_a_file_that_is_not_in_utf8(self):
        """an editor on Windows that saves "ANSI": every command names the line and the column, not a place inside of YumiScript"""
        path = self.dir / "ansi_test.yus"
        path.write_bytes(b'print("a")\nlet \xd0\xb0 = "\xcf\xf0"\n')
        for command in ("run", "test", "check", "build"):
            with self.subTest(command=command):
                done = subprocess.run([str(self.bin / "yumiscript"), command, str(path)], capture_output=True, text=True, timeout=120, cwd=self.dir)
                self.assertEqual(done.returncode, 1)
                self.assertIn("%s:2:10: " % path, done.stdout + done.stderr)
                self.assertNotIn("yumiscript.yus", done.stdout + done.stderr)

    def test_a_file_without_such_functions_is_what_it_was(self):
        self.assertEqual(self.run_file("print(1)\n")[:2], (0, "1\nPASS ./test_it.yus\n1/1 passed\n"))
        code, out, err = self.run_file("import std.testing as t\nt.equal([\"4\"], [4])\n")
        self.assertEqual((code, out), (1, "0/1 passed\n"))
        self.assertIn("they look the same: [4]", err)

    def test_equal_says_the_same_everywhere(self):
        program = self.dir / "eq.yus"
        program.write_text('import std.testing as testing\nfn t(a, b) { try { testing.equal(a, b) ; print("equal") } catch e { print(e.split("std.")[-1]) } }\n'
                           't(4, 5)\nt("4", 4)\nt([1, 2, {"a": null}], range(3))\nt("ab" * 100, "x" * 400)\nt(1.5, true)\nt(1, 1.0)\nt("ü" * 30, "é" * 60)\n', encoding="utf-8")
        subprocess.run([str(self.bin / "yumic"), "build", str(program), "-o", str(self.dir / "eq"), "--profile=v3"], check=True, capture_output=True)
        said = {"native": [str(self.dir / "eq")], "virtual machine": [str(self.bin / "yumiscript"), "run", str(program)], "reference": [sys.executable, str(ROOT / "yumiscript.py"), "run", str(program)]}
        if RUST.exists():
            said["Rust"] = [str(RUST), "run", str(program)]
        answers = {who: subprocess.run(command, capture_output=True, text=True, env=self.env, timeout=100).stdout for who, command in said.items()}
        self.assertIn("testing.equal: values are not equal: got 4, expected 5\ntesting.equal: values are not equal: got \"4\", expected 4\n", answers["native"])
        for who, answer in answers.items():
            self.assertEqual(answer, answers["native"], who)


if __name__ == "__main__":
    unittest.main()

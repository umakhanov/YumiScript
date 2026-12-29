"""The compiler driver written in YumiScript (selfhost/yumic.yus), built to a program and run with an empty environment
(no Python): version/check/compile commands, exit codes, option handling, relative and absolute paths, and the bytecode it
writes must be byte-identical to the Python compiler's."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import nativebuild

from yumiscript_core import bytecode
from yumiscript_core.tooling import analyze

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")
ENV = {"PATH": "/nonexistent", "LANG": "C.UTF-8"}


def driver_source():
    for suffix in (".yus",):
        path = ROOT / "selfhost" / ("yumic" + suffix)
        if path.exists():
            return path
    raise FileNotFoundError("yumic")


@unittest.skipUnless(CARGO, "cargo is not installed")
class Yumic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        yumiscript = nativebuild.binaries()[1]
        cls.program = cls.root / "yumic"
        done = subprocess.run([str(yumiscript), "build", str(driver_source()), "-o", str(cls.program)], capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_driver(self, *args, cwd=None):
        return subprocess.run([str(self.program), *map(str, args)], capture_output=True, text=True, encoding="utf-8",
                              env=ENV, cwd=cwd or self.root, timeout=300)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
        return path

    def test_version(self):
        done = self.run_driver("version")
        self.assertEqual((done.returncode, done.stdout.split()[0]), (0, "yumic"))
        self.assertIn("written in YumiScript", done.stdout)

    def test_usage_errors_exit_2(self):
        for args in ([], ["bogus"], ["check"], ["compile"], ["compile", "a", "b"], ["compile", "x.yus", "-o"], ["check", "--nope", "x"]):
            with self.subTest(args):
                done = self.run_driver(*args)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)

    def test_build_makes_a_native_executable_that_runs_without_anything(self):
        source = "fn fib(n) {\n    if n < 2 { return n }\n    return fib(n - 1) + fib(n - 2)\n}\nprint(fib(20))\nprint(7 % 3, true)\n"
        path = self.write("fib.yus", source)
        for flags, name in (([], "fib"), (["--no-opt"], "fib_plain")):
            with self.subTest(flags):
                done = self.run_driver("build", path, "-o", self.root / name, *flags)
                self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)
                data = (self.root / name).read_bytes()
                self.assertEqual(data[:4], b"\x7fELF")
                ran = subprocess.run([str(self.root / name)], capture_output=True, text=True, env={}, cwd="/", timeout=60)
                self.assertEqual((ran.returncode, ran.stdout), (0, "6765\n1 true\n"), ran.stderr)

    def test_build_profile_v2_has_strings_lists_and_a_heap_limit(self):
        source = "let xs = [3, 4]\nlet s = 'a' + 'b'\nvar t = 0\nfor x in xs { t = t + x }\nprint(s, len(s), t)\n"
        path = self.write("v2.yus", source)
        refused = self.run_driver("build", path, "-o", self.root / "v2_default")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("native: unsupported", refused.stdout)
        done = self.run_driver("build", path, "-o", self.root / "v2bin", "--profile=v2")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        ran = subprocess.run([str(self.root / "v2bin")], capture_output=True, text=True, env={}, cwd="/", timeout=60)
        self.assertEqual((ran.returncode, ran.stdout), (0, "ab 2 7\n"), ran.stderr)
        self.assertEqual(self.run_driver("build", path, "--profile=v9").returncode, 2)
        self.run_driver("build", path, "-o", self.root / "tiny", "--profile=v2", "--heap-limit=16")
        oom = subprocess.run([str(self.root / "tiny")], capture_output=True, text=True, env={}, cwd="/", timeout=60)
        self.assertEqual((oom.returncode, oom.stderr), (1, "YumiScript error: out of memory\n"))

    def test_build_default_output_name_and_outside_the_profile(self):
        self.write("sq.yus", "print(6 * 7)\n")
        self.assertEqual(self.run_driver("build", "sq.yus").returncode, 0)
        self.assertTrue((self.root / "sq").exists())
        self.write("lst.yus", "let a = [1]\n")
        done = self.run_driver("build", "lst.yus", "-o", "lst")
        self.assertEqual(done.returncode, 1)
        self.assertIn("native: unsupported: list expression", done.stdout)
        self.assertFalse((self.root / "lst").exists())
        self.write("bad.yus", "let = 1\n")
        self.assertEqual(self.run_driver("build", "bad.yus").returncode, 1)
        self.assertEqual(self.run_driver("build", "missing.yus").returncode, 3)
        self.assertEqual(self.run_driver("build").returncode, 2)

    def test_check_clean_and_failing(self):
        clean = self.write("clean.yus", "let a = 1\nprint(a)\n")
        bad = self.write("bad.yus", "let a = 1\na = 2\nvar b: int = 'x'\n")
        self.assertEqual(self.run_driver("check", clean).returncode, 0)
        done = self.run_driver("check", bad)
        self.assertEqual(done.returncode, 1)
        want = "".join(f"{bad}:{i.line}:{i.col}: {i.code} {i.message}\n" for i in analyze(bad.read_text()).issues)
        self.assertEqual(done.stdout, want)

    def test_check_several_files_and_syntax_error(self):
        one = self.write("one.yus", "let a = 1\n")
        two = self.write("two.yus", "let = 1\n")
        done = self.run_driver("check", one, two)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"{two}:1:", done.stdout)
        self.assertIn("E001", done.stdout)
        self.assertNotIn(str(one), done.stdout)

    def test_missing_file_exits_3(self):
        for command in ("check", "compile", "build"):
            with self.subTest(command):
                self.assertEqual(self.run_driver(command, "missing.yus").returncode, 3)

    def test_compile_is_byte_identical_to_python(self):
        source = "fn f(n: int) -> int { return n * 2 }\nprint(f(21))\nprint('привет')\n"
        path = self.write("sub/a.yus", source)
        done = self.run_driver("compile", "sub/a.yus")  # relative path, default output next to the source
        self.assertEqual(done.returncode, 0, done.stderr)
        want = bytecode.dumps(bytecode.compile_source(source, "sub/a.yus"))
        self.assertEqual((self.root / "sub" / "a.ybc").read_bytes(), want)
        absolute = self.root / "abs.ybc"
        done = self.run_driver("compile", path, "-o", absolute, "--name=shown.yus")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(absolute.read_bytes(), bytecode.dumps(bytecode.compile_source(source, "shown.yus")))

    def test_legacy_suffix_names_the_output_the_same_way(self):
        self.write("old.yus", "print(1)\n")
        self.assertEqual(self.run_driver("compile", "old.yus").returncode, 0)
        self.assertTrue((self.root / "old.ybc").exists())

    def test_compile_error_exits_1_and_writes_nothing(self):
        self.write("broken.yus", "let = 1\n")
        done = self.run_driver("compile", "broken.yus")
        self.assertEqual(done.returncode, 1)
        self.assertIn("broken.yus:1:", done.stdout)
        self.assertFalse((self.root / "broken.ybc").exists())

    def test_unwritable_output_exits_3(self):
        self.write("ok.yus", "print(1)\n")
        done = self.run_driver("compile", "ok.yus", "-o", "no/such/dir/ok.ybc")
        self.assertEqual(done.returncode, 3)

    def test_compiled_program_runs(self):
        self.write("hello.yus", "print('hi ' + str(40 + 2))\n")
        self.assertEqual(self.run_driver("compile", "hello.yus").returncode, 0)
        yumiscript = nativebuild.binaries()[1]
        done = subprocess.run([str(yumiscript), "run", str(self.root / "hello.ybc")], capture_output=True, text=True, env=ENV, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (0, "hi 42\n"), done.stderr)


if __name__ == "__main__":
    unittest.main()

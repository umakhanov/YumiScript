"""Stage G, round 16: `yumiscript compile|build --web|--native` written in YumiScript against the Python CLI (yumiscript.py, the oracle).

--web: selfhost/cli/webtarget.yus is a port of the reference's checked integer / boolean JavaScript emitter and page (yumiscript_core/native.py, playground.py): for programs inside the
subset the HTML file must be equal byte for byte, for programs outside it the error text and the exit status must be equal, and nothing may be written.
--native: the reference compiles the same subset through a C compiler; the native tool builds the whole language into a static executable, so the executables are different
files: they are compared by what they print and by their exit status, and the output names (`NAME.bin`, `build/NAME.bin`) must be equal.

All tools are built from this tree by the bootstrap seed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_cli_web
"""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOLS = None

OK = {
    "loop": "var n = 1\nvar total = 0\nwhile n < 6 {\n    if n == 3 { n = n + 1\n        continue }\n    total = total + n * n\n    print(n * n)\n    n = n + 1\n}\nprint(total > 20 and not (total == 7))\n",
    "big": "let big = 9223372036854775807\nlet t: int = 5\nvar flag = true\nvar i = 0\nwhile i < 3 {\n    if i == 1 { print(-big) } else if i == 2 { print(big - 1) } else { print(flag or false) }\n    i = i + 1\n    if i > 100 { break }\n}\nprint(not flag or i >= t)\nprint(-(i - 5) * 3 + 2)\n",
    "empty": "",
    "scopes": "var a = 1\nif a == 1 {\n    let a = 2\n    print(a)\n} else {\n    print(0)\n}\nprint(a)\n",
    "compare_bool": "print(true == false)\nprint(true != false)\nprint(1 <= 2)\nprint(2 >= 3)\n",
}
BAD = {
    "string": 'var x = "s"\nprint(x)\n',
    "unknown": "var x = 1\ny = 2\n",
    "syntax": "var x = (\n",
    "twice": "let a = 1\nlet a = 2\n",
    "immutable": "let a = 1\na = 2\n",
    "two_args": "print(1, 2)\n",
    "function": "fn f() { return 1 }\n",
    "annotation": "let x: str = 1\n",
    "float": "let x = 1.5\n",
    "huge": "let x = 99999999999999999999\n",
    "retype": "var x = 1\nx = true\n",
    "shadow_print": "let print = 1\n",
    "bare_expression": "1 + 2\n",
    "unfinished": "let s = 1 +\n",
    "print_value": "let q = print\n",
    "mixed": "let x = 1 < true\n",
    "for": "for i in range(3) { print(i) }\n",
    "modulo": "var n = 1\nif n % 2 == 0 { print(n) }\n",
    "call": "print(len(1))\n",
}


def build(compiler, source, output):
    done = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-web-test-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    build(stage, ROOT / "selfhost" / "ypm" / "main.yus", TOOLS / "yumiscript-ypm")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")


def tearDownModule():
    _tmp.cleanup()


def native(args, cwd):
    return subprocess.run([str(TOOLS / "yumiscript"), *args], cwd=cwd, capture_output=True, text=True, timeout=300, env={"PATH": "/usr/bin:/bin"})


def reference(args, cwd):
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *args], cwd=cwd, capture_output=True, text=True, timeout=300)


class Case(unittest.TestCase):
    def setUp(self):
        self.ref = Path(tempfile.mkdtemp(prefix="ref-", dir=_tmp.name))
        self.nat = Path(tempfile.mkdtemp(prefix="nat-", dir=_tmp.name))

    def put(self, name, text):
        for d in (self.ref, self.nat):
            (d / name).write_text(text)

    def both(self, args):
        return reference(args, self.ref), native(args, self.nat)


class WebTests(Case):
    def test_pages_are_byte_for_byte_the_references(self):
        for name, text in OK.items():
            with self.subTest(name):
                self.put(name + ".yus", text)
                r, n = self.both(["compile", "--web", name + ".yus"])
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, name + ".html\n", ""), r.stderr)
                self.assertEqual((n.returncode, n.stdout, n.stderr), (0, name + ".html\n", ""), n.stderr)
                self.assertEqual((self.nat / (name + ".html")).read_bytes(), (self.ref / (name + ".html")).read_bytes())

    def test_programs_outside_the_subset_are_refused_with_the_references_text(self):
        for name, text in BAD.items():
            with self.subTest(name):
                self.put(name + ".yus", text)
                r, n = self.both(["compile", "--web", name + ".yus"])
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual((n.returncode, n.stdout, n.stderr), (r.returncode, r.stdout, r.stderr))
                self.assertFalse((self.nat / (name + ".html")).exists())
                self.assertFalse((self.ref / (name + ".html")).exists())

    def test_output_names_and_checks(self):
        self.put("p.yus", OK["loop"])
        for args in (["build", "--web", "p.yus"], ["build", "p.yus", "--web", "-o", "out/deep/page.html"], ["compile", "p.yus", "-o", "x.out", "--web"],
                     ["compile", "--web", "p.yus", "-o", "p.yus"], ["build", "--web", "-o", "p.yus", "p.yus"], ["compile", "--web", "missing.yus"],
                     ["build", "--native", "--web", "p.yus"], ["compile", "--web", "--native", "p.yus"]):
            with self.subTest(args):
                r, n = self.both(args)
                if "missing.yus" in args:
                    # the text of a missing file is the native tools' own (documented in docs/CLI_PARITY.md, run-missing); status and stream agree
                    self.assertEqual((n.returncode, bool(n.stdout), bool(n.stderr)), (r.returncode, bool(r.stdout), bool(r.stderr)))
                    continue
                # how a command is written is told in the words of help.yus (tests/test_cli_help.py)
                said = [re.sub(r"(?s)\Ausage: .*?\n(?=yumiscript \w+: error: )", "", x.stderr) for x in (n, r)]
                self.assertEqual((n.returncode, n.stdout, said[0]), (r.returncode, r.stdout, said[1]))
        for rel in ("build/p.html", "out/deep/page.html", "x.out"):
            self.assertEqual((self.nat / rel).read_bytes(), (self.ref / rel).read_bytes(), rel)

    def test_build_web_without_a_file_uses_the_project_entry(self):
        for d in (self.ref, self.nat):
            (d / "src").mkdir()
            (d / "yumiscript.toml").write_text('[package]\nentry = "src/main.yus"\nname = "w"\nversion = "0.1.0"\n')
            (d / "src" / "main.yus").write_text(OK["loop"])
        r, n = self.both(["build", "--web"])
        self.assertEqual((n.returncode, n.stdout, n.stderr), (r.returncode, r.stdout, r.stderr))
        self.assertEqual((self.nat / "build" / "main.html").read_bytes(), (self.ref / "build" / "main.html").read_bytes())


class NativeTests(Case):
    def test_executables_print_what_the_references_print(self):
        if shutil.which("gcc") is None and shutil.which("cc") is None and shutil.which("clang") is None:
            self.skipTest("the reference's --native needs a C compiler")
        for name, text in OK.items():
            with self.subTest(name):
                self.put(name + ".yus", text)
                r, n = self.both(["compile", "--native", name + ".yus"])
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, name + ".bin\n", ""), r.stderr)
                self.assertEqual((n.returncode, n.stdout, n.stderr), (0, name + ".bin\n", ""), n.stderr)
                a = subprocess.run([str(self.ref / (name + ".bin"))], capture_output=True, text=True, timeout=60)
                b = subprocess.run([str(self.nat / (name + ".bin"))], capture_output=True, text=True, timeout=60, env={})
                self.assertEqual((b.returncode, b.stdout, b.stderr), (a.returncode, a.stdout, a.stderr))
                self.assertNotEqual((self.nat / (name + ".bin")).read_bytes()[:4], b"#!/b")

    def test_build_native_names_and_overflow(self):
        if shutil.which("gcc") is None and shutil.which("cc") is None and shutil.which("clang") is None:
            self.skipTest("the reference's --native needs a C compiler")
        self.put("o.yus", "var x = 9223372036854775807\nprint(x)\nx = x + 1\nprint(x)\n")
        r, n = self.both(["build", "--native", "o.yus"])
        self.assertEqual((n.returncode, n.stdout, n.stderr), (r.returncode, r.stdout, r.stderr))
        self.assertEqual(n.stdout, "build/o.bin\n")
        a = subprocess.run([str(self.ref / "build" / "o.bin")], capture_output=True, text=True, timeout=60)
        b = subprocess.run([str(self.nat / "build" / "o.bin")], capture_output=True, text=True, timeout=60, env={})
        # by design: the reference's C subset traps at 64 bits; YumiScript integers have arbitrary precision (like the reference interpreter), and so does the native build
        self.assertEqual((a.returncode, a.stdout), (1, "9223372036854775807\n"))
        self.assertIn("integer overflow", a.stderr)
        self.assertEqual((b.returncode, b.stdout), (0, "9223372036854775807\n9223372036854775808\n"))

    def test_the_whole_language_builds_where_the_reference_refuses(self):
        # by design: the native build takes every program the native compiler takes (the reference's subset is integers and booleans only)
        self.put("s.yus", 'print("hello " + str(2 + 3))\n')
        r, n = self.both(["compile", "--native", "s.yus"])
        self.assertEqual(r.returncode, 1)
        self.assertEqual(n.returncode, 0, n.stderr)
        b = subprocess.run([str(self.nat / "s.bin")], capture_output=True, text=True, timeout=60, env={})
        self.assertEqual(b.stdout, "hello 5\n")

    def test_an_error_leaves_no_file(self):
        self.put("e.yus", "let x = (\n")
        n = native(["build", "--native", "e.yus"], self.nat)
        self.assertEqual(n.returncode, 1)
        self.assertIn("YumiScript error", n.stderr)
        self.assertFalse((self.nat / "build" / "e.bin").exists())


if __name__ == "__main__":
    unittest.main()

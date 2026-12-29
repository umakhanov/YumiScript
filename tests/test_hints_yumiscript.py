"""H9: the hint lines of the error messages (selfhost/hints.yus), the `yumiscript test` helper fix and the longer `yumiscript doctor`.

The tools are built from this tree (seed -> compiler -> yumic, yumiscript-vm, yumiscript-ypm, yumiscript-edit, yumiscript, the helpers), like tests/test_cli_yumiscript.py.
Rules checked here:
  * YUMI_HINTS=1 adds `Hint:` / `note:` lines and nothing else: the text without hints is the text with hints minus those lines;
  * a pipe (no YUMI_HINTS) gets the old text byte for byte; YUMI_HINTS=0 too (the recorded texts of the other tests are never changed);
  * on a real terminal (a pty) the hints appear without any setting;
  * every program of the table of beginner mistakes gets the hint that the table names.
Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_hints_yumiscript
"""
import os
import pty
import select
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
CLI = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, TOOLS, CLI
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-hints-")
    TOOLS = Path(_tmp.name) / "tools"
    (TOOLS / "helpers").mkdir(parents=True)
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    for name, source in (("yumiscript-vm", "vm/yumiscript_vm.yus"), ("yumiscript-ypm", "ypm/main.yus"), ("yumiscript-edit", "cli/edit.yus"), ("yumiscript-sim", "cli/sim.yus"), ("yumiscript", "cli/yumiscript.yus")):
        build(stage, ROOT / "selfhost" / source, TOOLS / name)
    for helper in ("yhp_sqlite", "yhp_tls", "yhp_tlsd"):
        build(stage, ROOT / "selfhost" / "helpers" / (helper + ".yus"), TOOLS / "helpers" / helper.replace("_", "-"))
    shutil.copytree(ROOT / "yumiscript_core" / "templates", TOOLS / "templates")
    CLI = TOOLS / "yumiscript"


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def run(args, cwd, env=None, timeout=300):
    environment = {"PATH": "/usr/bin:/bin"}
    environment.update(env or {})
    r = subprocess.run([str(CLI), *args], cwd=cwd, capture_output=True, timeout=timeout, env=environment)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="case-", dir=_tmp.name))
        self.tmp = Path(tempfile.mkdtemp(prefix="tmp-", dir=_tmp.name))

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def yumiscript(self, *args, hints=None, env=None):
        environment = {"TMPDIR": str(self.tmp)}
        if hints is not None:
            environment["YUMI_HINTS"] = hints
        environment.update(env or {})
        return run(args, self.dir, environment)


def added_lines(plain, hinted):
    """the lines of `hinted` that `plain` does not have (each plain line is used up once)"""
    rest = plain.split("\n")
    extra = []
    for line in hinted.split("\n"):
        if line in rest:
            rest.remove(line)
        else:
            extra.append(line)
    return extra, rest


# (name, program, command, text that the hint must contain)
MISTAKES = [
    ("brace_missing", 'fn f() {\n    print("a")\n\nf()\n', "run", None),
    ("assign_in_if", 'let x = 3\nif x = 3 {\n    print("three")\n}\n', "run", "`==` compares"),
    ("near_miss_name", 'let count = 1\nprint(cout)\n', "run", "did you mean `count`?"),
    ("near_miss_function", 'prnt("hello")\n', "run", "did you mean `print`?"),
    ("near_miss_in_check", 'let total = 1\nprint(totl)\n', "check", "did you mean `total`?"),
    # a standard module needs no import since YEP-0013, so its members are checked without one
    ("member_without_import", 'print(string.uper("abc"))\n', "run", "did you mean `upper`?"),
    ("member_without_import_check", 'print(math.sqr(4))\n', "check", "did you mean `sqrt`?"),
    ("use_before_declared", 'print(total)\nlet total = 5\n', "run", "declared later (line 2)"),
    ("foreign_none", 'let x = None\nprint(x)\n', "run", "spells it `null`"),
    ("foreign_true", 'let x = True\nprint(x)\n', "run", "spells it `true`"),
    ("unknown_member_check", 'import std.string as string\nprint(string.upperr("a"))\n', "check", "did you mean `upper`?"),
    ("unknown_member_run", 'import std.string as string\nprint(string.upperr("a"))\n', "run", "did you mean `upper`?"),
    ("function_keyword", 'function add(a, b) {\n    return a + b\n}\nprint(add(1, 2))\n', "run", "`fn`"),
    ("elif_keyword", 'let x = 2\nif x == 1 {\n    print("one")\n} elif x == 2 {\n    print("two")\n}\n', "run", "else if"),
    ("print_without_parens", 'print "hello"\n', "run", 'print("hello")'),
    ("assign_undeclared", 'x = 5\nprint(x)\n', "run", "was never declared"),
    ("assign_undeclared_check", 'x = 5\nprint(x)\n', "check", "was never declared"),
    ("duplicate_let", 'let x = 1\nlet x = 2\nprint(x)\n', "run", "pick another name"),
    ("increment", 'var i = 0\ni++\nprint(i)\n', "run", "no ++"),
    ("unterminated_string", 'print("abc)\nprint("d")\n', "run", "closed on the same line"),
    ("smart_quotes", 'print(\u201chello\u201d)\n', "run", "typographic quotes"),
    ("slice_with_a_step", 'let xs = [1, 2, 3]\nprint(xs[0:2:1])\n', "run", "there is no step"),
    ("missing_comma_in_a_map", 'let m = {\n    "a": 1\n    "b": 2\n}\nprint(m)\n', "run", "a comma is missing"),
    ("operator_before_semicolon", 'let x = 1 +;\nprint(x)\n', "run", "something is missing after the operator"),
    ("value_on_the_next_line", 'let x =\n    2\nprint(x)\n', "run", "on the line of the `=`"),
    ("slash_slash_in_error", 'print(7 // 2\n', "run", "`//` starts a comment"),
    ("method_on_null", 'fn find(n) {\n    return null\n}\nlet user = find(1)\nprint(user.name)\n', "run", "if user != null"),
    ("method_near_miss", 'let s = "abc"\nprint(s.uper())\n', "run", "did you mean `upper`?"),
    ("method_of_python", 'var xs = [1]\nxs.append(2)\n', "run", "write xs.add(x)"),
    ("method_of_javascript", 'let xs = [1]\nprint(xs.length)\n', "run", "write len(xs)"),
    ("join_of_python", 'let xs = ["a"]\nprint(", ".join(xs))\n', "run", "xs.join"),
    ("method_not_called", 'let xs = [1]\nlet f = xs.first\n', "run", "the brackets call a method"),
    ("add_to_a_let", 'let xs = [1]\nxs.add(2)\n', "run", "var xs = ..."),
    ("add_to_a_let_build", 'let xs = [1]\nxs.add(2)\n', "check", "var xs = ..."),
    ("value_in_braces", 'print(f"{total} pieces", total)\n', "run", "${total}"),
    ("index_out_of_range", 'let xs = [1, 2, 3]\nprint(xs[5])\n', "run", "xs[len(xs) - 1]"),
    ("text_plus_number", 'let n = 3\nprint("count: " + n)\n', "run", 'str(n)'),
    ("null_arithmetic", 'let a = null\nprint(a + 1)\n', "run", "one side is null"),
    ("for_over_int", 'for i in 10 {\n    print(i)\n}\n', "run", "range(N)"),
    ("missing_key", 'let m = {"a": 1}\nprint(m["b"])\n', "run", 'm.get("b", 0)'),
    ("misspelled_word", 'let xs = [1]\nfro x in xs { print(x) }\n', "run", "Did you mean `for`?"),
    ("missing_key_to_add_to", 'var m = {}\nm["a"] += 1\n', "run", 'm.add("a", 1)'),
    ("not_callable", 'let x = 5\nprint(x(2))\n', "run", "only a function can be called"),
    ("int_of_text", 'print(int("abc"))\n', "run", "not a number"),
    ("argument_count", 'fn add(a, b) {\n    return a + b\n}\nprint(add(1))\n', "run", "must match the `fn` line"),
    ("uncaught_throw", 'fn check(n) {\n    if n < 0 {\n        throw "negative"\n    }\n    return n\n}\nprint(check(-1))\n', "run", "`throw` was not caught"),
    ("wrong_type_std_call", 'import std.string as string\nprint(string.upper(5))\n', "run", "a standard function got a value of the wrong type"),
    ("build_unknown_name", 'let count = 1\nprint(cout)\n', "build", "did you mean `count`?"),
    ("build_member_without_import", 'print(string.uper("abc"))\n', "build", "did you mean `upper`?"),
]


GENERAL = "  Hint: check the matching opening and closing brackets."


class Mistakes(Case):
    def command(self, mode):
        if mode == "run":
            return ["run", "main.yus"]
        if mode == "check":
            return ["check", "main.yus"]
        return ["build", "main.yus", "-o", str(self.dir / "prog")]

    def test_every_mistake_gets_its_hint_and_only_added_lines(self):
        for name, source, mode, wanted in MISTAKES:
            with self.subTest(case=name):
                self.write("main.yus", source)
                argv = self.command(mode)
                plain = self.yumiscript(*argv, hints="0")
                piped = self.yumiscript(*argv)
                hinted = self.yumiscript(*argv, hints="1")
                self.assertEqual(plain, piped, "a pipe must get the text of before the hints")
                self.assertEqual(plain[0], hinted[0], "the hints change the exit status")
                self.assertEqual(plain[1].split("\n"), [l for l in hinted[1].split("\n") if not l.startswith("  Hint:")], "standard output")
                extra, missing = added_lines(plain[2], hinted[2])
                if any(x.startswith("  Hint: ") and x != GENERAL for x in hinted[2].splitlines()):
                    missing = [m for m in missing if m != GENERAL]      # the exact hint about a bracket stands alone; without one the general line stays
                self.assertEqual([m for m in missing if m != ""], [], "a line of the plain message is gone: %r" % (hinted[2],))
                for line in extra:
                    self.assertTrue(line.startswith("  Hint:") or line.startswith("        ") or "note:" in line, "an added line that is no hint: %r" % line)
                if wanted is None:
                    self.assertTrue(any(l.startswith("  Hint:") for l in hinted[2].split("\n")) or "brackets" in hinted[2], hinted[2])
                else:
                    self.assertIn(wanted, hinted[2], hinted[2])


class SlashSlash(Case):
    def test_a_comment_that_looks_like_division_is_named(self):
        self.write("main.yus", "let half = 7 // 2\nprint(half)\n")
        plain = self.yumiscript("run", "main.yus", hints="0")
        self.assertEqual(plain, (0, "7\n", ""))
        hinted = self.yumiscript("run", "main.yus", hints="1")
        self.assertEqual(hinted[:2], (0, "7\n"))
        self.assertIn("main.yus:1:14: note: `//` starts a comment in YumiScript, so `2` is ignored", hinted[2])
        self.assertIn("a div b", hinted[2])

    def test_ordinary_comments_are_not_reported(self):
        self.write("main.yus", 'let a = 1 // the first value\nlet b = a // see below\nlet url = "http://x.y/z" // see the page\nprint(a + b)\n// 7 // 2\n# a // 2\nprint(url)\n')
        hinted = self.yumiscript("run", "main.yus", hints="1")
        self.assertEqual(hinted[0], 0, hinted)
        self.assertNotIn("note:", hinted[2])

    def test_check_and_build_name_it_too(self):
        self.write("main.yus", "let n = 9\nlet half = n // 2\nprint(half)\n")
        for argv in (["check", "main.yus"], ["build", "main.yus", "-o", str(self.dir / "prog")]):
            hinted = self.yumiscript(*argv, hints="1")
            self.assertEqual(hinted[0], 0, hinted)
            self.assertIn("main.yus:2:14: note: `//` starts a comment in YumiScript, so `2` is ignored", hinted[2])


class Terminal(Case):
    def test_a_terminal_gets_the_hints_without_any_setting(self):
        self.write("main.yus", "let count = 1\nprint(cout)\n")
        master, slave = pty.openpty()
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": str(self.tmp)}
        p = subprocess.Popen([str(CLI), "run", "main.yus"], cwd=self.dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=slave, env=env)
        os.close(slave)
        out = b""
        while True:
            ready, _, _ = select.select([master], [], [], 30)
            if not ready:
                break
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        p.wait(timeout=30)
        os.close(master)
        self.assertEqual(p.returncode, 1)
        text = out.decode("utf-8", "replace")
        self.assertIn("unknown name: cout", text)
        self.assertIn("Hint: did you mean `count`?", text)

    def test_hints_can_be_turned_off_on_a_terminal(self):
        self.write("main.yus", "let count = 1\nprint(cout)\n")
        master, slave = pty.openpty()
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": str(self.tmp), "YUMI_HINTS": "0"}
        p = subprocess.Popen([str(CLI), "run", "main.yus"], cwd=self.dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=slave, env=env)
        os.close(slave)
        out = b""
        while True:
            ready, _, _ = select.select([master], [], [], 30)
            if not ready:
                break
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        p.wait(timeout=30)
        os.close(master)
        self.assertNotIn("Hint:", out.decode("utf-8", "replace"))


class Commands(Case):
    def test_unknown_command_hint(self):
        for word, wanted in (("new", "yumiscript init"), ("tset", "`yumiscript test`"), ("start", "yumiscript run")):
            code, out, err = self.yumiscript(word, hints="1")
            self.assertEqual(code, 2)
            self.assertIn("yumiscript: `%s` is no command of YumiScript\n" % word, err)
            self.assertIn("Hint: did you mean", err)
            self.assertIn(wanted, err)
        plain = self.yumiscript("new")
        self.assertEqual(plain[2].count("\n"), 1, "the plain text is one line")


class Doctor(Case):
    def test_doctor_names_helpers_and_system_programs(self):
        code, out, err = self.yumiscript("doctor")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[-1][:12], "C compiler: ")
        self.assertIn("Helpers: %s" % (TOOLS.resolve() / "helpers"), lines)
        self.assertTrue(any(l.startswith("System programs: sqlite3 ") and "openssl" in l for l in lines), out)

    def test_doctor_without_helpers_says_what_to_do(self):
        bare = Path(tempfile.mkdtemp(prefix="bare-", dir=_tmp.name))
        for name in ("yumiscript", "yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim"):
            os.symlink(TOOLS / name, bare / name)
        r = subprocess.run([str(bare / "yumiscript"), "doctor"], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "YUMI_HOME": str(bare)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Helpers: not found (programs that use SQLite or https:// cannot run; `yumiscript dist` builds them next to the tools)", r.stdout)


class TestCommandFindsTheHelpers(Case):
    """`yumiscript test` of a project that uses SQLite: the test runs natively (the VM has no std.sqlite) and must find the helpers of the toolchain
    without YUMI_HELPER_DIR (before H9 it failed with 'helper yhp-sqlite not found' right after a documented install)"""

    def test_api_template_tests_pass_with_an_empty_environment(self):
        code, out, err = self.yumiscript("init", "api", "--template", "api")
        self.assertEqual(code, 0, err)
        project = self.dir / "api"
        r = subprocess.run([str(CLI), "test"], cwd=project, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "TMPDIR": str(self.tmp)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1/1 passed", r.stdout)
        self.assertNotIn("helper yhp-sqlite not found", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

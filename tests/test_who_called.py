"""Who called the function that failed (docs/yep/YEP-0024-who-called.md): the lines behind the error, the same in the reference, in bytecode, in both virtual machines and in the native program.

Run:  cd tests && YUMI_RUST_SOURCE=... PYTHONPATH=$PWD/.. python3 -m unittest test_who_called
YUMI_RUST_SOURCE: a `yumiscript` built from native_runtime/ of this tree (without it the Rust machine is not run)."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap/yumic-seed"
HEAD = """import "shop.yus" as shop
import std.json as json
class Cart(items, owner = none_of()) {
    fn price(item) { return item["price"] * 2 }
    fn total() {
        var sum = 0
        for item in self.items { sum = sum + self.price(item) }
        return sum
    }
    fn typed(n: int) -> int { return n }
    fn wrong() -> int { return "text" }
}
class Bad(x = fails(0)) {}
class Strict(n: int) {}
class Walk(at) {
    fn next() { return fails(self.at) }
}
fn none_of() { return null }
fn fails(n) { return 10 / n }
fn deep(n) {
    if n == 0 { return fails(0) }
    return deep(n - 1) + 1
}
fn even(n) {
    if n == 0 { throw "the end" }
    return odd(n - 1)
}
fn odd(n) { return even(n - 1) }
fn apply(f, x) { return f(x) }
fn lasting(f) {
    try { return f() } finally { print("leaving") }
}
fn again(f) { try { return f() } catch problem { throw "again: " + problem.message } }
fn quiet(f) { try { return f() } catch problem { return -1 } }
fn text_of(s) { return json.parse(s) }
fn half(a, b = 2) { return a / b }
fn make() {
    let inner = fn(k) => fails(k)
    return inner
}
fn counted(n) {
    var i = 0
    while i < 3 {
        i = i + 1
        if i == 2 { deep(n) }
    }
}
"""
# name -> (the last lines of the program, the lines that must come behind the error: "NAME LINE:COL TIMES" without the file, None: compared only)
CASES = {
    "nothing": ("fails(1)\nlet x = 1 / 0", []),
    "one": ("fails(0)", ["fails"]),
    "method": ("print(Cart([{\"price\": 1}, {}]).total())", ["price", "total"]),
    "recursion": ("deep(5)", ["fails", "deep*5", "deep"]),
    "two_in_turn": ("even(20)", ["even", "odd", "even", "odd", "even", "odd", "even", "odd", "...12", "even"]),
    "callback": ("print([1, 0].map(fn(x) => fails(x)))", ["fails", "fn"]),
    "sort_key": ("print([1, 0].sort(key = fails))", ["fails"]),
    "function_value": ("let f = fails\nprint(apply(f, 0))", ["fails", "apply"]),
    "closure": ("print(apply(make(), 0))", ["fails", "fn", "apply"]),
    "default_argument": ("apply(half, \"a\")", ["half", "apply"]),
    "finally": ("lasting(fn() => deep(1))", ["fails", "deep", "deep", "fn", "lasting"]),
    "thrown_again": ("again(fn() => deep(1))", ["again"]),
    "after_a_caught_one": ("quiet(fn() => deep(3))\ncounted(1)", ["fails", "deep", "deep", "counted"]),
    "argument_contract": ("fn outer() { return Cart([]).typed(\"a\") }\nouter()", ["outer"]),
    "result_contract": ("fn outer() { return Cart([]).wrong() }\nouter()", ["outer"]),
    "field_contract": ("fn outer() { return Strict(\"a\") }\nouter()", ["outer"]),
    "missing_argument": ("fn outer(f) { return f() }\nouter(fails)", ["outer"]),
    "default_of_a_field": ("fn outer() { return Bad() }\nouter()", ["fails", "outer"]),
    "loop_over_an_object": ("fn outer() { for x in Walk(0) { print(x) } }\nouter()", ["fails", "next", "outer"]),
    "library": ("fn outer(s) { return text_of(s)[\"a\"] }\nouter(\"{\")", ["text_of", "outer"]),
    "other_file": ("print(shop.sell({\"price\": 2}, 0))", ["share", "sell"]),
    "callback_of_another_file": ("print(shop.each([0], fails))", ["fails", "each"]),
    "text_expression": ("fn outer(n) { return f\"${fails(n)}\" }\nprint(outer(0))", ["fails", "outer"]),
    "operator": ("fn outer(n) { return 1 + fails(n) * 2 }\nprint([outer(0)])", ["fails", "outer"]),
    "unknown_member": ("fn outer(o) { return o.wing }\nouter(Cart([]))", ["outer"]),
    "result_contract_through_finally": ("fn outer() {\n    fn inner() -> str? { try { return 1 } finally { print(2) } }\n    return inner()\n}\nouter()", ["outer"]),
    "result_contract_of_a_method_through_finally": ("class Late() {\n    fn give() -> str? { try { return 1 } finally { print(2) } }\n}\nfn outer() { return Late().give() }\nouter()", ["outer"]),
    "result_contract_of_a_value_with_defaults": ("fn outer(f) { return f() }\nouter(fn(k = 5) -> int { return 0.5 })", ["outer"]),
    "result_contract_of_a_method_value_with_defaults": ("class Late() { fn give(k = 5) -> int { return 0.5 } }\nfn outer(f) { return f() }\nouter(Late().give)", ["outer"]),
    "argument_contract_of_a_value_with_defaults": ("fn told(a: int, k = 5) { return a }\nfn outer(f) { return f(\"s\") }\nouter(told)", ["outer"]),
    "error_in_a_value_with_defaults": ("fn told(a, k = 0) { return a / k }\nfn outer(f) { return f(1) }\nouter(told)", ["told", "outer"]),
    "a_float_has_no_add": ("fn outer() {\n    var s: float = 0\n    let y = s\n    s.add(y)\n}\nouter()", ["outer"]),
    # (the place of a missing method is the dot, that of any other error of the call its beginning)
    "no_such_method": ("fn outer(s) { return (s + 1).len() }\nouter(2)", ["outer"]),
    "no_such_method_of_null": ("fn outer(s) { return (s).push(1) }\nouter(null)", ["outer"]),
    "no_such_method_of_a_text": ("fn outer(s) { return s.to_string() }\nouter(\"a\")", ["outer"]),
    "no_such_method_of_an_object": ("fn outer(s) { return s.pop() }\nouter(Cart([]))", ["outer"]),
    "a_method_that_fails": ("import std.collections as c\nfn outer(s) { return s.pop() }\nouter(c.list_builder())", ["outer"]),
    "thrown_map": ("fn outer() { throw {\"code\": 5} }\nouter()", ["outer"]),
}
SHOP = """fn share(price, people) { return price / people }
fn sell(item, people) { return share(item["price"], people) }
fn each(items, f) {
    var out = []
    for item in items { out = out + [f(item)] }
    return out
}
"""


class WhoCalled(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls.dir.name)
        (cls.tmp / "shop.yus").write_text(SHOP)
        cls.vm = cls.tmp / "vm"
        cls.run_ok([SEED, "build", ROOT / "selfhost/vm/yumiscript_vm.yus", "-o", cls.vm, "--profile=v3"])

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    @staticmethod
    def run_ok(command):
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, cwd=ROOT)
        assert done.returncode == 0, done.stdout + done.stderr

    def lines(self, command):
        """[what the program printed, the first line of the error without folders, the lines about the calls]"""
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", YUMI_HINTS="0")
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, cwd=self.tmp, env=env, timeout=120)
        self.assertEqual(done.returncode, 1, done.stderr)
        said = done.stderr.replace(str(self.tmp.resolve()) + "/", "").splitlines()
        calls = [line for line in said if " called at " in line or line.startswith("  ... ")]
        return [done.stdout, said[0], calls]

    def test_the_same_everywhere(self):
        rust = os.environ.get("YUMI_RUST_SOURCE")
        for name, (end, wanted) in CASES.items():
            with self.subTest(case=name):
                file = self.tmp / (name + ".yus")
                file.write_text(HEAD + end + "\n")
                reference = self.lines([sys.executable, ROOT / "yumiscript.py", "run", file])
                shown = []
                for line in reference[2]:
                    word = line.split()
                    if word[0] == "...": shown.append("..." + word[1])
                    else: shown.append(word[0] + ("*" + word[4][1:] if len(word) > 4 else ""))
                self.assertEqual(shown, wanted, reference)
                self.assertLessEqual(len(shown), 10)
                self.run_ok([SEED, "compile", file, "-o", self.tmp / "x.ybc"])
                self.assertEqual(self.lines([sys.executable, ROOT / "yumiscript.py", "run", self.tmp / "x.ybc"]), reference, "bytecode in the reference")
                self.assertEqual(self.lines([self.vm, self.tmp / "x.ybc"]), reference, "the machine in YumiScript")
                if rust:
                    self.assertEqual(self.lines([rust, "run", file]), reference, "the machine in Rust")
                for flag in ([], ["--no-opt"]):
                    self.run_ok([SEED, "build", file, "-o", self.tmp / "x", "--profile=v3", *flag])
                    self.assertEqual(self.lines([self.tmp / "x"]), reference, "native " + " ".join(flag))

    def test_the_other_targets(self):
        node = os.environ.get("YUMI_NODE") or os.environ.get("YUMI_TEST_NODE") or shutil.which("node")
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        wine = os.environ.get("YUMI_WINE_DIR") and shutil.which("sh")
        for target, runner in (("aarch64-linux", [qemu]), ("wasm32", [node, ROOT / "selfhost/native/targets/wasm/host/run_node.js"]), ("x86_64-windows", [wine, ROOT / "platform/wine_run.sh"])):
            for name in ("method", "two_in_turn", "finally", "result_contract_through_finally", "no_such_method", "no_such_method_of_null", "default_of_a_field", "argument_contract", "callback_of_another_file"):
                with self.subTest(target=target, case=name):
                    if not runner[0]:
                        self.skipTest("no runner for " + target)
                    file = self.tmp / (name + ".yus")
                    file.write_text(HEAD + CASES[name][0] + "\n")
                    out = self.tmp / (name + "." + target)
                    self.run_ok([SEED, "build", file, "-o", self.tmp / "x", "--profile=v3"])
                    self.run_ok([SEED, "build", file, "-o", out, "--profile=v3", "--target=" + target])
                    self.assertEqual(self.lines([*runner, out]), self.lines([self.tmp / "x"]))

    def test_nothing_half_written(self):
        """print makes all its texts before it writes the first: a number of more than 4300 digits has none (the Rust machine refuses such a number altogether)"""
        file = self.tmp / "print.yus"
        file.write_text("fn long_one() { return 10 ** 5000 }\ntry { print(1, long_one(), end = \"\") } catch e { print(\"no text\") }\nprint(\"a\", 1, long_one())\n")
        reference = self.lines([sys.executable, ROOT / "yumiscript.py", "run", file])
        self.assertEqual(reference[0], "no text\n")
        self.run_ok([SEED, "build", file, "-o", self.tmp / "x", "--profile=v3"])
        self.assertEqual(self.lines([self.tmp / "x"]), reference)

    def test_names_of_every_length(self):
        """the empty name of the main program lies in front of the table of names: how long the others are does not matter"""
        for length in range(1, 10):
            name = "abcdefghi"[:length]
            file = self.tmp / "long.yus"
            file.write_text("fn %s(n) { return 1 / n }\n%s(0)\n" % (name, name))
            qemu = os.environ.get("YUMI_QEMU_AARCH64") or shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
            targets = [([], [])] + ([([qemu], ["--target=aarch64-linux"])] if qemu else [])
            for runner, options in targets + [([], ["--no-opt"])]:
                with self.subTest(length=length, options=options):
                    self.run_ok([SEED, "build", file, "-o", self.tmp / "long", "--profile=v3", *options])
                    printed, said, calls = self.lines([*runner, self.tmp / "long"])
                    self.assertEqual(calls, ["  %s called at long.yus:2:1" % name])

    def test_recursion_without_an_end(self):
        file = self.tmp / "endless.yus"
        file.write_text("fn down(n) { return down(n + 1) + 1 }\nfn start() { return down(0) }\nstart()\n")
        self.run_ok([SEED, "build", file, "-o", self.tmp / "endless", "--profile=v3"])
        printed, said, calls = self.lines([self.tmp / "endless"])
        self.assertEqual(said, "YumiScript error: maximum nesting or recursion depth exceeded")
        self.assertRegex(calls[0], r"^  down called at endless.yus:1:[0-9]+ \([0-9]{4,} times\)$")
        self.assertRegex(calls[1], r"^  down called at endless.yus:2:[0-9]+$")
        self.assertEqual(calls[2:], ["  start called at endless.yus:3:1"])

    def test_a_caught_error_says_what_it_said(self):
        file = self.tmp / "caught.yus"
        file.write_text(HEAD + "try { deep(3) } catch e { print(e, e.message, e.place) }\n")
        self.run_ok([SEED, "build", file, "-o", self.tmp / "caught", "--profile=v3"])
        done = subprocess.run([self.tmp / "caught"], capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertNotIn("called at", done.stdout)

    def test_our_own_tools_say_one_line(self):
        """--no-call-path, or the line `// build: --no-call-path` in the first comment of a program"""
        file, tool = self.tmp / "tool.yus", self.tmp / "marked.yus"
        file.write_text(HEAD + "deep(3)\n")
        tool.write_text("// a tool\n// build: --no-call-path\n" + HEAD + "deep(3)\n")
        for source, options, calls in ((file, [], True), (file, ["--no-call-path"], False), (tool, [], False)):
            self.run_ok([SEED, "build", source, "-o", self.tmp / "tool", "--profile=v3", *options])
            self.assertEqual(bool(self.lines([self.tmp / "tool"])[2]), calls, (source.name, options))
        for name in ("yumic", "cli/yumiscript", "cli/edit", "ypm/main", "vm/yumiscript_vm"):
            self.assertIn("\n// build: --no-call-path\n", (ROOT / "selfhost" / (name + ".yus")).read_text(encoding="utf-8"), name)


if __name__ == "__main__":
    unittest.main()

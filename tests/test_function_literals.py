"""Function literals with a block body, `fn(x) { ... }` (docs/yep/YEP-0002-function-literals.md): the same program gives the same output from the Python reference, the
native compiler (also with the collector at every third allocation), the YumiScript VM and the Rust VM.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_function_literals
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from yumiscript_core.tooling import format_source
from test_native_closures import ClosureCase
from test_native_backend import compile_program, run_reference

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = (ROOT / "tests/fixtures/function_literals.yus").read_text()
SEED = ROOT / "bootstrap/yumic-seed"
EXPECTED = """2 5
11
2 7 8 8
1 {a: 1} {q: 2} null
[5, 7]
3628800
6 caught zero 99
2 null <function>
<function>
"""


class FunctionLiterals(ClosureCase):
    def test_reference_and_native(self):
        self.assertEqual(self.same(PROGRAM, "literals").stdout, EXPECTED)

    def test_both_virtual_machines(self):
        source = self.snippet(PROGRAM, "literals_vm")
        code = self.tmp / "literals.ybc"
        subprocess.run([SEED, "compile", source, "-o", code], check=True, capture_output=True)
        machine = self.build_v3(ROOT / "selfhost/vm/yumiscript_vm.yus", "yumiscript-vm")
        self.assertEqual(subprocess.run([machine, code], capture_output=True, text=True).stdout, EXPECTED)
        rust = os.environ.get("YUMI_NATIVE_VM")
        if rust and Path(rust).is_file():
            self.assertEqual(subprocess.run([rust, "run", code], capture_output=True, text=True).stdout, EXPECTED)

    def test_the_source_front_end_of_the_rust_virtual_machine(self):
        """YUMI_RUST_SOURCE: a `yumiscript` built from native_runtime/ of this tree (an older one does not know the new forms)"""
        rust = os.environ.get("YUMI_RUST_SOURCE")
        if not rust:
            self.skipTest("YUMI_RUST_SOURCE is not set")
        for name in ("function_literals", "continued_lines"):
            source = ROOT / "tests/fixtures" / (name + ".yus")
            self.assertEqual(subprocess.run([rust, "run", source], capture_output=True, text=True).stdout, run_reference(source).stdout, name)

    def test_the_other_targets(self):
        """Linux ARM64 under qemu and WebAssembly under node; a missing runner is a skip of that part only"""
        source = self.snippet(PROGRAM, "literals_targets")
        node = os.environ.get("YUMI_NODE") or shutil.which("node")
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        for target, runner in (("aarch64-linux", [qemu]), ("wasm32", [node, ROOT / "selfhost/native/targets/wasm/host/run_node.js"])):
            with self.subTest(target=target):
                if not runner[0]:
                    self.skipTest("no runner for " + target)
                out = self.tmp / ("literals." + target)
                built = subprocess.run([SEED, "build", source, "-o", out, "--profile=v3", "--target=" + target], capture_output=True, text=True)
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                self.assertEqual(subprocess.run([*runner, out], capture_output=True, text=True).stdout, EXPECTED)

    def test_a_literal_behaves_as_a_named_inner_function(self):
        shape = """fn make() {
    var n = 0
    var log = []
    %s
    f(2)
    n = n + 10
    f(3)
    return [n, log]
}
print(make())
var g = 1
fn module_level() {
    %s
    h()
    h()
    return g
}
print(module_level(), g)
"""
        body = "{ n = n + k\n log = log + [n]\n }"
        named = self.same(shape % ("fn f(k) " + body, "fn h() { g = g * 3 }"), "named").stdout
        literal = self.same(shape % ("let f = fn(k) " + body, "let h = fn() { g = g * 3 }"), "literal").stdout
        self.assertEqual(named, literal)
        self.assertEqual(literal, "[15, [2, 15]]\n9 9\n")

    def test_the_arrow_form_with_a_map_is_still_a_map(self):
        self.assertEqual(self.same('let f = fn(x) => {"a": x}\nlet g = [fn() => {}, fn() {}]\nprint(f(1), g[0](), g[1]())\n', "arrow_map").stdout, "{a: 1} {} null\n")

    def test_loop_control_does_not_cross_a_literal(self):
        for text in ("while true { let f = fn() { break } }\n", "for i in range(2) { let f = fn() { continue } }\n"):
            source = self.snippet(text, "crossing")
            self.assertIn("loop control outside a loop", run_reference(source).stderr)
            self.assertIn("loop control outside a loop", (lambda d: d.stdout + d.stderr)(compile_program(source, self.tmp / "crossing", ("--profile=v3",))))

    def test_mistakes_have_the_same_place(self):
        for text in ("let f = fn(x)\n", "let f = fn(x) x\n", "let f = fn(x) -> { }\n", "print(fn() { a = 1 b = 2 })\n", "print(fn() { return 1 )\n", "f(fn() {\n  x = )\n})\n"):
            source = self.snippet(text, "mistake")
            wanted = run_reference(source).stderr.split(".yus:", 1)[1].splitlines()[0]
            got = subprocess.run([SEED, "check", source], capture_output=True, text=True)
            self.assertEqual(got.returncode, 1)
            self.assertEqual(got.stdout.split(".yus:", 1)[1].splitlines()[0].replace("E001 ", ""), wanted, text)

    def test_a_literal_may_call_itself(self):
        source = self.snippet("let down = fn(n) { if n == 0 { return 0 }\n return down(n - 1) }\nprint(down(3))\nlet up = fn() { return missing }\n", "itself")
        for command in ([SEED, "check", source], [sys.executable, ROOT / "yumiscript.py", "check", source]):
            got = subprocess.run(command, capture_output=True, text=True)
            lines = [x for x in (got.stdout + got.stderr).splitlines() if "E1" in x]
            self.assertEqual([x.split(".yus:")[1] for x in lines], ["4:24: E103 unknown name: missing"])

    def test_the_formatter_indents_a_body_once(self):
        rough = "ui(fn() {\na = 1\nif a {\nb()\n}\n}, 2)\n"
        neat = "ui(fn() {\n    a = 1\n    if a {\n        b()\n    }\n}, 2)\n"
        self.assertEqual(format_source(rough), neat)
        tool = self.build_v3(ROOT / "selfhost/cli/edit.yus", "yumiscript-edit")
        source = self.snippet(rough, "rough")
        subprocess.run([tool, "fmt", source], check=True, capture_output=True)
        self.assertEqual(Path(source).read_text(), neat)


class ContinuedLines(ClosureCase):
    """docs/yep/YEP-0003-continued-lines.md"""
    SOURCE = (ROOT / "tests/fixtures/continued_lines.yus").read_text()
    WANTED = """{red: #f00, green: #0f0, blue: #00f} 3
{a: {b: [1, 2], c: {}}, d: 1}
{x: 1, y: 2}
3
true 8 ab
2
3 8
true
z
equal
"""

    def test_every_executor(self):
        self.assertEqual(self.same(self.SOURCE, "continued").stdout, self.WANTED)
        source = self.snippet(self.SOURCE, "continued_vm")
        code = self.tmp / "continued.ybc"
        subprocess.run([SEED, "compile", source, "-o", code], check=True, capture_output=True)
        machine = self.build_v3(ROOT / "selfhost/vm/yumiscript_vm.yus", "yumiscript-vm-2")
        self.assertEqual(subprocess.run([machine, code], capture_output=True, text=True).stdout, self.WANTED)

    def test_what_is_still_a_mistake(self):
        for text in ("let a = 1 +;\n2\n", 'let a = {"a": 1;\n"b": 2}\n', 'let a = {"a": 1\n"b": 2}\n', "let a =\n1\n", "let a = 1\n+ 2 +\n", 'let a = {"a"\n: 1}\n', "if true and\n{ print(1) }\n", "return\n"):
            source = self.snippet(text, "still")
            wanted = run_reference(source).stderr.split(".yus:", 1)[1].splitlines()[0]
            got = subprocess.run([SEED, "check", source], capture_output=True, text=True)
            self.assertEqual((got.returncode, got.stdout.split(".yus:", 1)[1].splitlines()[0].replace("E001 ", "")), (1, wanted), text)

    def test_both_formatters_keep_the_lines(self):
        tool = self.build_v3(ROOT / "selfhost/cli/edit.yus", "yumiscript-edit-2")
        rough = "\n".join(line.strip() for line in self.SOURCE.split("\n"))
        source = self.snippet(rough, "rough2")
        subprocess.run([tool, "fmt", source], check=True, capture_output=True)
        self.assertEqual(Path(source).read_text(), self.SOURCE)
        self.assertEqual(format_source(rough), self.SOURCE)


if __name__ == "__main__":
    unittest.main()

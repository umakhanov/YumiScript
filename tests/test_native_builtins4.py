"""Stage G, phase 4: range with a step, min / max of several values, input(), io.write_line (profile v3), differential against the reference.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_builtins4
"""
import subprocess
import sys
import unittest

from test_native_backend import EMPTY_ENV, ROOT, check_elf
from test_native_classes import ClassCase
from test_native_closures import HEADER
from test_native_v3 import first_line, same_text, strip_positions

STDIN = "alice\nbob\ncarol"          # the last line has no newline


class RangeStepTests(ClassCase):
    def test_range_with_a_step(self):
        self.same(HEADER + r'''
for i in range(0, 10, 3) { print(i) }
for i in range(10, 0, -4) { print(i) }
for i in range(5, 5, 2) { print("none") }
for i in range(0, 3, -1) { print("none") }
for i in range(2, -9, -3) { print(i) }
let s = 2
for i in range(1, 8, s + 1) { print(i) }
var total = 0
for i in range(100, 0, -7) {
    if i % 2 == 0 { continue }
    if i < 20 { break }
    total = total + i
}
print(total)
fn evens(n) {
    var out = []
    for i in range(0, n, 2) { out = out + [i] }
    return out
}
print(evens(9), evens(0))
for i in range(true, 4, true) { print(i) }
try { for i in range(0, 5, 0) { print(i) } } catch e { print(e) }
try { for i in range(0, 5, "a") { print(i) } } catch e { print(e) }
try { for i in range(0, 5.5) { print(i) } } catch e { print(e) }
try { for i in range(null, 5) { print(i) } } catch e { print(e) }
''', "range_step")

    def test_min_and_max_of_several_values(self):
        self.same(HEADER + r'''
print(min(3, 1, 2), max(1, 5, 2, 4), min(2, 2), max([4, 9]), min(5, 3, 3), max(1, 2, 3, 4, 5, 6))
print(min("b", "a", "c"), max("b", "a", "c"), min([3, 1], [2, 9], [2, 1]))
print(min(1, 2 ** 70, 3), max(1, 2 ** 70, 3))
try { print(min(1, "a", 3)) } catch e { print(e) }
''', "minmax_n", status=0)


class InputTests(ClassCase):
    def run_both(self, text, name, stdin):
        source = self.snippet(text, name)
        reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], input=stdin, capture_output=True, text=True,
                                   cwd=ROOT, timeout=300)
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        native = subprocess.run([str(binary)], input=stdin, capture_output=True, text=True, env=EMPTY_ENV, cwd="/", timeout=120)
        self.assertEqual(same_text(native.stdout), same_text(reference.stdout), name)
        self.assertEqual(native.returncode, reference.returncode)
        self.assertEqual(same_text(first_line(native.stderr)), same_text(first_line(reference.stderr)))
        return reference

    def test_input_and_write_line(self):
        reference = self.run_both(HEADER + r'''
import std.io as io
io.write_line("hello")
io.write_line([1, 2])
io.write_line(3)
print(input("name? "))
print(input())
let q = input("again ")
print(q + "!")
try { print(input()) } catch e { print(e) }
try { print(input("more ")) } catch e { print(e) }
''', "input_lines", STDIN)
        self.assertIn("name? alice", reference.stdout)
        self.assertIn("EOF when reading a line", reference.stdout)

    def test_input_with_an_empty_stdin_and_a_missing_final_newline(self):
        self.run_both(HEADER + 'print(input("x"))\n', "input_eof", "")
        self.run_both(HEADER + 'print(input("x"))\nprint(input())\n', "input_nonl", "last line")
        self.run_both(HEADER + 'print(len(input()), len(input()))\n', "input_empty_lines", "\n\n")

    def test_examples_that_the_native_compiler_refused_before_phase_4(self):
        # calculator.yus: input(); exceptions.yus: return / break / continue out of try ... finally; model.yus: `T?` annotations
        for path, stdin in (("examples/calculator.yus", "3\n+\n4\n"), ("examples/independent_runtime/exceptions.yus", ""),
                            ("examples/model.yus", "")):
            with self.subTest(example=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.run_both(text, "example_" + path.split("/")[-1][:-4], stdin)

    def test_leftovers_refuse_with_a_reason(self):
        self.refuses(HEADER + 'print(input(1, 2))\n', "input_two", "input expected at most 1 argument, got 2")
        self.refuses(HEADER + 'print(max())\n', "max_none", "max expected at least 1 argument, got 0")
        self.refuses(HEADER + 'for i in range(1, 2, 3, 4) { print(i) }\n', "range_four", "range expected at most 3 arguments, got 4")


if __name__ == "__main__":
    unittest.main()

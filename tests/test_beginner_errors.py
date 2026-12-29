"""The usual mistakes of a beginner: the native compiler says what the reference says, at the same place, instead of `native: unsupported`.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_beginner_errors"""
from pathlib import Path
import subprocess
import unittest

from test_native_backend import run_reference
from test_native_closures import ClosureCase

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap/yumic-seed"
SAME = '''fn f(a) { a = 2 }\\nf(1)
let x = 1\\nx = 2
let x = [1]\\nx[0] = 2
fn f(a) { a[0] = 2 }\\nf([1])
for i in [1] { i = 2 }
for i, x in [1] { i = 2 }
y = 5
foo(1)
print(bar)
fn f(a, b) { return a }\\nprint(f(1))
fn f(a, b) { return a }\\nprint(f(1, 2, 3))
fn f(a, b = 2) { return a }\\nprint(f(c = 1))
fn f(a, b) { return a }\\nprint(f(1, a = 2))
g(1)\\nfn g(a) { return a }
print(len(1, 2))
print(len())
print(min())
print(range())
for i in range(1, 2, 3, 4) { }
import std.math as math\\nprint(math.sqroot(4))
import std.string as string\\nprint(string.uper("a"))
class P(x) { fn go() { return 1 } }\\nlet p = P()\\nprint(p)
class P(x) { fn go() { return 1 } }\\nprint(P(1).go(5))
class P(x) { fn go() { return 1 } }\\nprint(P(1).gone())
let a = 1\\nlet a = 2
fn f() { return 1 }\\nfn f() { return 2 }
let f = 5\\nf(1)
let s = "abc"\\ns[0] = "x"
print(1, sep = "")
let print = 5\\nprint(1)
import std.nothing as n\\nprint(1)
class A extends B {}\\nprint(1)
fn f(a) { return a }\\nf = 3
input("a", "b")'''.split("\n")
# the reference shows words of Python here
OWN = {
    'print(int("1", 2, 3))': "1:7: int expects 1 argument, got 3",
    "print(round())": "1:7: round expects 1 to 2 arguments, got 0",
    "import std.math as math\\nprint(math.sqrt())": "2:7: std.math.sqrt expects 1 argument, got 0",
    'import std.string as string\\nprint(string.upper("a", "b"))': "2:7: std.string.upper expects 1 argument, got 2",
    "import std.files as files\\nfiles.read_text()": "2:1: read_text: missing argument path",
}
SORTED = '''import std.collections as collections
let rows = [["b", 2], ["a", 10], ["c", 2]]
print(collections.sorted(rows, fn(row) => row[1]), collections.sorted([3, 1, 2], null, true), collections.sorted([3, 1]))
print(collections.sorted({"x": 1, "aa": 2, "b": 3}, len, true), collections.sorted("hello"))
let by = collections.sorted
print(by([2, 1]))
'''


class Mistakes(ClosureCase):
    def native(self, text):
        source, out = self.tmp / "wrong.yus", self.tmp / "wrong"
        source.write_text(text)
        done = subprocess.run([str(SEED), "build", str(source), "-o", str(out), "--profile=v3", "--absolute-paths"], capture_output=True, text=True)
        if done.returncode == 0:
            done = subprocess.run([str(out)], capture_output=True, text=True, env={}, timeout=60)
        self.assertEqual(done.returncode, 1)
        return source, (done.stdout + done.stderr).splitlines()[0].replace("YumiScript error: ", "")

    def test_the_text_and_the_place_of_the_reference(self):
        for text in SAME:
            with self.subTest(program=text):
                source, line = self.native(text.replace("\\n", "\n") + "\n")
                self.assertEqual(line, run_reference(source).stderr.splitlines()[0].replace("YumiScript error: ", ""))

    def test_wrong_numbers_of_arguments_of_library_functions(self):
        for text, expected in OWN.items():
            with self.subTest(program=text):
                source, line = self.native(text.replace("\\n", "\n") + "\n")
                self.assertEqual(line, "%s:%s" % (source, expected))

    def test_a_mistake_in_an_imported_file_names_that_file(self):
        (self.tmp / "part.yus").write_text("fn f() {\n    return nothing\n}\n")
        self.assertEqual(self.native('import "part.yus" as part\nprint(part.f())\n')[1], "%s/part.yus:2:12: unknown name: nothing" % self.tmp)

    def test_sorted_with_a_key(self):
        done = self.same(SORTED, "sorted_key")
        self.assertIn("[[b, 2], [c, 2], [a, 10]] [3, 2, 1] [1, 3]", done.stdout)


if __name__ == "__main__":
    unittest.main()

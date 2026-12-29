"""Stage G, findings of the K/L review (docs/FINDINGS_KL.md): KL-19 stack limit, KL-05 / KL-04 encoding.text, KL-01..03 / 06 / 07 error texts,
KL-08 / 09 int() and float() text rules and the 4300-digit limit, KL-10..13 compiler front end (quadratic literals, UTF-8 source, NUL, nesting).

Programs run natively (also under YUMI_GC_STRESS=3 and --no-opt) and are compared with the Python reference: stdout, exit status, first stderr line.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_kl
"""
import resource
import shutil
import subprocess
import time
import unittest

from pathlib import Path

from test_native_backend import EMPTY_ENV
from test_native_classes import ClassCase
from test_native_closures import HEADER

ROOT = Path(__file__).resolve().parent.parent

TEXT = HEADER + "import std.encoding as encoding\n" + r"""
let cases = [fn() => encoding.text([97, 255, 98]), fn() => encoding.text([237, 160, 128]), fn() => encoding.text([240, 159, 152]),
    fn() => encoding.text([192, 128]), fn() => encoding.text([226, 130]), fn() => encoding.text([226, 130, 65]), fn() => encoding.text([240, 144, 128, 65]),
    fn() => encoding.text([244, 144, 128, 128]), fn() => encoding.text([245]), fn() => encoding.text([128]), fn() => encoding.text([104, 105, 226, 130, 172]),
    fn() => encoding.text([240, 159, 152, 128]), fn() => encoding.text([]), fn() => encoding.text([256]), fn() => encoding.text(5), fn() => encoding.text([1.5]),
    fn() => ord(encoding.text([97, 195, 169])[1])]
for c in cases {
    try { print(c()) } catch e { print(e) }
}
"""

TEXTS = HEADER + r"""
let cases = [fn() => chr(1114112), fn() => chr(-1), fn() => chr(55296), fn() => chr(2 ** 70), fn() => chr("a"), fn() => chr(1.5), fn() => chr(null),
    fn() => ord("ab"), fn() => ord(""), fn() => ord(5), fn() => ord(null), fn() => ord([1]), fn() => min([]), fn() => max([]), fn() => min(1), fn() => max(5, "a"),
    fn() => [1][2 ** 62], fn() => [1][-(2 ** 62)], fn() => [1][2 ** 63], fn() => [1][2 ** 70], fn() => "abc"[2 ** 62], fn() => "abc"[2 ** 70],
    fn() => {"a": 1}["x"], fn() => {"a": 1}[5], fn() => {"a": 1}[null], fn() => {"a": 1}[true], fn() => {"a": 1}[1.5],
    fn() => {1: 1}["x\ty"], fn() => {1: 1}["a\\b"], fn() => {1: 1}["a b"], fn() => {1: 1}["it's"], fn() => {1: 1}["q\"q"], fn() => {1: 1}["both'\""],
    fn() => {1: 1}["\x00"], fn() => {1: 1}["é"], fn() => {1: 1}[" "], fn() => {1: 1}["日本"], fn() => {1: 1}["\x7f\x1b"], fn() => {1: 1}["\r\n"]]
for c in cases {
    try { print(c()) } catch e { print(e) }
}
"""

INTTEXT = HEADER + r"""
let cases = [fn() => int("1_000"), fn() => int("1_0_0"), fn() => int("-1_0"), fn() => int("+1_0"), fn() => int("0_0"), fn() => int(" 1_0 "),
    fn() => int("1__0"), fn() => int("_1"), fn() => int("1_"), fn() => int("+_1"), fn() => int("1_ 0"), fn() => int("1 0"), fn() => int(""), fn() => int("  "), fn() => int("-"),
    fn() => int("12 "), fn() => int(" 12"), fn() => int("  7 　"), fn() => int(" 1 "), fn() => int("\u008512"), fn() => int("᠎1"),
    fn() => int("\x1f12"), fn() => int("\x1c12"), fn() => int("١"), fn() => int("12345678901234567890123_4567890"), fn() => int("-123456789012345678901_2345"),
    fn() => float("1e1_0"), fn() => float("1e+1_0"), fn() => float("1_0.5"), fn() => float("1.5_5"), fn() => float("1e_1"), fn() => float("1_e1"), fn() => float("_1.5"),
    fn() => float("1__0.5"), fn() => float("1._5"), fn() => float("1_.5"), fn() => float(" 2.5"), fn() => float(" 1e2 "), fn() => float(" "),
    fn() => float("1e1__0"), fn() => float("1e1_"), fn() => float("١.٥")]
for c in cases {
    try { print(c()) } catch e { print(e) }
}
"""

LIMIT = HEADER + r"""
fn digits(n, d) {
    var s = ""
    var i = 0
    while i < n {
        s = s + d
        i = i + 1
    }
    return s
}
let big = 10 ** 4299
let over = 10 ** 4300
print(len(str(big)), len(str(-big)), len(str([big])))
try { print(len(str(over))) } catch e { print(e) }
try { print(len(str(-over))) } catch e { print(e) }
try { print(len(str([over]))) } catch e { print(e) }
try { print(len(f"{over}")) } catch e { print(e) }
print(len(str(int("1" + digits(4299, "0")))))
try { print(int("1" + digits(4300, "0"))) } catch e { print(e) }
try { print(int(digits(5000, "0") + "7")) } catch e { print(e) }
try { print(int("1" + digits(4300, "0") + "_0")) } catch e { print(e) }
try { print(int("1" + digits(4300, "0") + "x")) } catch e { print(e) }
print(len(str(2 ** 14000)), len(str(2 ** 14200)))
try { print(len(str(2 ** 14300))) } catch e { print(e) }
try { print(len(str(2 ** 15000))) } catch e { print(e) }
"""


def run_limited(binary, stack_kib):
    """Run `binary` with RLIMIT_STACK set to stack_kib KiB; (returncode, stdout, stderr)."""
    def limit():
        resource.setrlimit(resource.RLIMIT_STACK, (stack_kib * 1024, stack_kib * 1024))
    done = subprocess.run([str(binary)], capture_output=True, text=True, env=dict(EMPTY_ENV), cwd="/", preexec_fn=limit, timeout=120)
    return done.returncode, done.stdout, done.stderr


class RuntimeTexts(ClassCase):
    def test_encoding_text_validates_utf8(self):
        self.same(TEXT, "kl_text")

    def test_error_texts(self):
        self.same(TEXTS, "kl_texts")

    def test_int_and_float_text(self):
        self.same(INTTEXT, "kl_inttext")

    def test_the_4300_digit_limit(self):
        self.same(LIMIT, "kl_limit")


class StackLimit(ClassCase):
    """KL-19: the depth limit follows RLIMIT_STACK (a clean error, no SIGSEGV)."""
    def test_deep_recursion_ends_with_the_error_at_every_stack_size(self):
        source = self.snippet("fn f(n) { return f(n + 1) + 1 }\nfn g(n) { if n == 0 { return 0 }\n return g(n - 1) + 1 }\nprint(g(1000))\nprint(f(0))\n", "kl_stack")
        binary = self.build_v3(source, "kl_stack")
        for kib in (128, 256, 512, 1024, 2048, 4096, 8192, 65536):
            with self.subTest(stack_kib=kib):
                code, out, err = run_limited(binary, kib)
                self.assertEqual(code, 1, (out, err[:100]))
                self.assertEqual(out, "1000\n")
                self.assertIn("maximum nesting or recursion depth exceeded", err)

    def test_legal_depth_works_with_a_normal_stack(self):
        source = self.snippet("fn g(n) { if n == 0 { return 0 }\n return g(n - 1) + 1 }\nprint(g(20000))\n", "kl_stack_ok")
        binary = self.build_v3(source, "kl_stack_ok")
        for kib in (2048, 8192):
            with self.subTest(stack_kib=kib):
                self.assertEqual(run_limited(binary, kib)[:2], (0, "20000\n"))


class FrontEnd(ClassCase):
    """The front end checks run the native compiler of the tree itself (built twice: the committed seed has the old runtime inside, the first
    generation has the new one), because the Rust VM that hosts the development driver has other limits (no 4300-digit limit)."""
    compiler = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import tempfile
        cls.cdir = tempfile.mkdtemp(prefix="klc-")
        first, second = cls.cdir + "/mc1", cls.cdir + "/mc2"
        for tool, out in ((str(ROOT / "bootstrap" / "yumic-seed"), first), (first, second)):
            done = subprocess.run([tool, "build", str(ROOT / "selfhost" / "yumic.yus"), "-o", out, "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=600)
            assert done.returncode == 0, done.stderr
        cls.compiler = second

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.cdir, ignore_errors=True)
        super().tearDownClass()

    def compile_text(self, name, data):
        path = self.tmp / (name + ".yus")
        path.write_bytes(data)
        return subprocess.run([self.compiler, "build", str(path), "-o", str(self.tmp / name), "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=600)

    def test_big_literals_compile_in_linear_time(self):
        for name, text in (("list", "let xs = [" + ",".join(str(i) for i in range(30000)) + "]\nprint(len(xs), xs[29999])\n"),
                           ("map", "let m = {" + ",".join("%d: %d" % (i, i) for i in range(15000)) + "}\nprint(len(m), m[14999])\n")):
            with self.subTest(literal=name):
                started = time.time()
                done = self.compile_text("big_" + name, text.encode())
                self.assertEqual(done.returncode, 0, done.stderr[:200])
                self.assertLess(time.time() - started, 60)
                ran = subprocess.run([str(self.tmp / ("big_" + name))], capture_output=True, text=True, env=dict(EMPTY_ENV), cwd="/")
                self.assertEqual(ran.stdout, "30000 29999\n" if name == "list" else "15000 14999\n")

    def test_source_that_is_not_utf8_is_a_diagnostic(self):
        done = self.compile_text("badutf", b'print("\xff")\n')
        self.assertEqual(done.returncode, 1)
        self.assertIn("'utf-8' codec can't decode byte 0xff", done.stdout + done.stderr)
        self.assertFalse((self.tmp / "badutf").exists())

    def test_nul_in_a_string_literal_is_refused_like_the_reference(self):
        done = self.compile_text("nulstr", b'print("a\x00b")\n')
        self.assertEqual(done.returncode, 1)
        self.assertIn("invalid string", done.stdout + done.stderr)

    def test_literal_of_more_than_4300_digits_is_refused(self):
        done = self.compile_text("biglit", ("let x = " + "9" * 4301 + "\nprint(1)\n").encode())
        self.assertEqual(done.returncode, 1)
        self.assertIn("invalid numeric literal", done.stdout + done.stderr)
        done = self.compile_text("okslit", ("let x = " + "9" * 4300 + "\nprint(len(str(x)))\n").encode())
        self.assertEqual(done.returncode, 0, done.stderr[:200])

    def test_deep_nesting_is_refused_by_check_and_build_alike(self):
        text = ("print(" + "not " * 20000 + "true)\n").encode()
        done = self.compile_text("deepnot", text)
        self.assertEqual(done.returncode, 1)
        self.assertIn("maximum nesting or recursion depth exceeded", done.stdout + done.stderr)
        fine = self.compile_text("fewnot", ("print(" + "not " * 500 + "true)\n").encode())
        self.assertEqual(fine.returncode, 0, fine.stderr[:200])


if __name__ == "__main__":
    unittest.main()

"""std.clib: functions of C libraries (docs/yep/YEP-0019-c-libraries.md), native programs on Linux x86-64.

The exact rules of the call are checked against a small library that the test compiles with the C compiler of the system; libm, libz and sqlite3 are used as they
are.  What is not there is skipped with its name.

Run:  cd tests && python3 -m unittest test_native_clib
"""
import ctypes.util
import os
import platform
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
STRESS = {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}
CC = shutil.which("cc") or shutil.which("gcc")
LINUX = platform.system() == "Linux" and platform.machine() == "x86_64" and os.path.exists("/lib64/ld-linux-x86-64.so.2")

C = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
double mixed(int64_t a, double b, int32_t c, float d, uint8_t e, double f, uint32_t g, int64_t h, int64_t i, double j, float k, double l)
{ return a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7.0 * g + 8 * h + 9 * i + 10 * j + 11 * k + 12 * l; }
double many(double a, double b, double c, double d, double e, double f, double g, double h, double i, double j)
{ return a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7 * g + 8 * h + 9 * i + 10 * j; }
int64_t ints(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, int64_t f, int64_t g, int64_t h)
{ return a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7 * g + 8 * h; }
uint64_t big(void) { return 18446744073709551615ULL; }
int64_t low(void) { return INT64_MIN; }
uint64_t same(uint64_t x) { return x; }
int64_t signed_same(int64_t x) { return x; }
int32_t minus(void) { return -7; }
uint32_t top(void) { return 4000000000u; }
_Bool yes(int32_t x) { return x > 3; }
_Bool no(_Bool x) { return !x; }
float third(void) { return 1.0f / 3; }
uint8_t byte_of(int32_t x) { return x; }
void say(const char *s) { printf("C says %s\n", s ? s : "nothing"); }
const char *nothing(void) { return 0; }
const char *broken(void) { return "\xff\xfe"; }
int32_t aligned(void) { char b[64] __attribute__((aligned(16))); __asm__ volatile("movaps %%xmm0, (%0)" :: "r"(b) : "memory"); return ((uintptr_t)b) % 16; }
struct point { int32_t x; double y; };
void *make(int32_t x, double y) { struct point *p = malloc(sizeof *p); p->x = x; p->y = y; return p; }
void drop(void *p) { free(p); }
double sum(struct point *p) { return p ? p->x + p->y : -1; }
void fill(uint8_t *b, int64_t n) { for (int64_t i = 0; i < n; i++) b[i] = i * 3; }
int64_t total(const uint8_t *b, int64_t n) { int64_t s = 0; for (int64_t i = 0; i < n; i++) s += b[i]; return s; }
void crash(void) { *(volatile int *)8 = 1; }
int64_t deep(int64_t n) { char b[1000]; memset(b, (int)n, sizeof b); return n == 0 ? b[5] : deep(n - 1) + b[n % 1000] - b[(n + 1) % 1000]; }
"""

ALL = """import std.clib
import std.async as asyncio
let c = clib.open(PATH)
print("first line")
c.function("say(text)")("жук")
c.function("say(text)")(null)
c.function("say(text)", prints = false)("later")
c.function("say(text)")("now")
print("after C")
print(c.function("ints(int, int, int, int, int, int, int, int) -> int")(1, 2, 3, 4, 5, 6, 7, -8))
print(c.function("many(float, float, float, float, float, float, float, float, float, float) -> float")(1, 2, 3, 4, 5, 6, 7, 8, 9, 0.5))
print(c.function("mixed(int, float, int32, float32, byte, float, uint32, int, int, float, float32, float) -> float")(1, 2.5, -3, 0.5, 255, 6, 4000000000, 8, 9, 10, 0.25, 12))
print(c.function("big() -> uint64")(), c.function("low() -> int")(), c.function("minus() -> int32")(), c.function("top() -> uint32")(), c.function("big() -> int")())
let same = c.function("same(uint64) -> uint64")
let signed = c.function("signed_same(int) -> int")
for x in [0, 1, 4611686018427387904, 9223372036854775807, 9223372036854775808, 18446744073709551615] { print(same(x) == x) }
for x in [0, -1, 4611686018427387904, -4611686018427387905, 9223372036854775807, -9223372036854775807, -9223372036854775807 - 1] { print(signed(x) == x) }
let yes = c.function("yes(int32) -> bool")
print(yes(4), yes(3), c.function("no(bool) -> bool")(true), c.function("third() -> float32")(), c.function("byte_of(int32) -> byte")(511))
print(c.function("nothing() -> text")(), c.function("nothing() -> pointer")(), c.function("aligned() -> int32")())
let make = c.function("make(int32, float) -> pointer")
let sum = c.function("sum(pointer) -> float")
let p = make(20, 0.5)
print(sum(p), sum(null), clib.read(p, "int32"), clib.read(p, "float", 8))
clib.write(p, "int32", 0, -4)
clib.write(p, "float", 8, 0.25)
print(sum(p), clib.copy(p, 4).to_list())
c.function("drop(pointer)")(p)
let b = clib.buffer(10)
c.function("fill(buffer, int)")(b, 10)
let total = c.function("total(bytes, int) -> int")
print(b.to_list(), total(b, 10), total("abc", 3), total([1, 2, 250], 3), sum(clib.buffer(16)))
clib.write(b, "float32", 6, 1.5)
clib.write(b, "uint64", 0, 18446744073709551615)
print(clib.read(b, "byte", 0), clib.read(b, "uint64", 0), clib.read(b, "int", 0), clib.read(b, "bool", 9), c.has("sum"), c.has("nosuch"))
fn trouble(f) { try { f() } catch e { print(e.message) } }
trouble(fn() => yes("4"))
trouble(fn() => yes(4000000000))
trouble(fn() => same(-1))
trouble(fn() => same(18446744073709551616))
trouble(fn() => signed(9223372036854775808))
trouble(fn() => signed(-9223372036854775809))
trouble(fn() => sum(5))
trouble(fn() => total(5, 1))
trouble(fn() => yes(1, 2))
trouble(fn() => c.function("byte_of(byte) -> byte")(256))
trouble(fn() => c.function("no(bool) -> bool")(1))
trouble(fn() => c.function("third(float) -> float")("x"))
trouble(fn() => c.function("fill(buffer, int)")("abc", 3))
trouble(fn() => c.function("say(text)")("a\\u0000b"))
trouble(fn() => c.function("say(text)")(7))
trouble(fn() => c.function("broken() -> text")())
trouble(fn() => clib.read(b, "int", 3))
trouble(fn() => clib.read(b, "int", -1))
trouble(fn() => clib.read(null, "int"))
trouble(fn() => clib.write(b, "byte", 10, 1))
trouble(fn() => clib.write(b, "byte", 0, 256))
trouble(fn() => clib.buffer(-1))
trouble(fn() => clib.copy(null, 4))
trouble(fn() => c.function("nosuch(int)"))
trouble(fn() => c.function("sum(Point) -> float"))
trouble(fn() => c.function("sum"))
trouble(fn() => c.function("sum(pointer) float"))
trouble(fn() => c.function("sum(pointer) -> bytes"))
trouble(fn() => clib.open("no_such_library"))
trouble(fn() => clib.open(""))
trouble(fn() => clib.open("/no/such/file.so"))
print(asyncio.gather([fn() => c.function("deep(int) -> int")(300), fn() => yes(9)]))
print(parallel.map(fn(x) => signed(x) * 2, range(5)))
"""

EXPECTED = """first line
C says жук
C says nothing
C says later
C says now
after C
76
290.0
28000001701.75
18446744073709551615 -9223372036854775808 -7 4000000000 -1
""" + "true\n" * 13 + """true false false 0.3333333432674408 255
null null 0
20.5 -1.0 20 0.5
-3.75 [252, 255, 255, 255]
[0, 3, 6, 9, 12, 15, 18, 21, 24, 27] 135 294 253 0.0
255 18446744073709551615 -1 true true false
yes: argument 1 must be an int from -2147483648 to 2147483647, not str
yes: argument 1 must be an int from -2147483648 to 2147483647, not 4000000000
same: argument 1 must be an int from 0 to 2 ** 64 - 1, not -1
same: argument 1 must be an int from 0 to 2 ** 64 - 1, not 18446744073709551616
signed_same: argument 1 must be an int from -2 ** 63 to 2 ** 63 - 1, not 9223372036854775808
signed_same: argument 1 must be an int from -2 ** 63 to 2 ** 63 - 1, not -9223372036854775809
"""


@unittest.skipUnless(LINUX, "needs Linux x86-64 with glibc")
class CLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.lib = os.path.join(cls.dir.name, "libtry.so")
        if CC:
            source = os.path.join(cls.dir.name, "try.c")
            Path(source).write_text(C, encoding="utf-8")
            subprocess.run([CC, "-O1", "-w", "-shared", "-fPIC", "-o", cls.lib, source], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def build(self, code, name="p", *options, ok=True):
        source = os.path.join(self.dir.name, name + ".yus")
        out = os.path.join(self.dir.name, name)
        Path(source).write_text(code, encoding="utf-8")
        r = subprocess.run([YUMIC, "build", source, "-o", out, "--profile=v3", *options], capture_output=True, text=True, timeout=200)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return out if ok else r

    def run_it(self, path, env=None, code=0):
        r = subprocess.run([path], capture_output=True, text=True, timeout=200, env={**os.environ, **(env or {})})
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r

    def needs_cc(self):
        if not CC:
            self.skipTest("no C compiler for the test library")

    def test_every_type_and_every_message(self):
        self.needs_cc()
        out = self.build(ALL.replace("PATH", '"' + self.lib + '"'), "all")
        r = self.run_it(out)
        self.assertTrue(r.stdout.startswith(EXPECTED), r.stdout)
        rest = r.stdout[len(EXPECTED):].splitlines()
        self.assertEqual(rest[-2:], ["[0, true]", "[0, 2, 4, 6, 8]"], r.stdout)
        self.assertEqual(len(rest), 25 + 2, "\n".join(rest))
        for part in ("a pointer or null, not int", "at most 1 arguments", "0 to 255, not 256", "true or false, not int", "a number, not str", "a buffer (clib.buffer), not str", "character 0", "a text, not int",
                     "not UTF-8", "outside the buffer", "the pointer is null", "has no function nosuch", "unknown type 'Point'", "expected NAME(TYPE", "expected -> before",
                     "bytes cannot be a result", "there is no library no_such_library", "/no/such/file.so"):
            self.assertTrue(any(part in line for line in rest), part + " is missing in\n" + "\n".join(rest))
        self.assertEqual(self.run_it(out, STRESS).stdout, r.stdout)
        self.assertEqual(self.run_it(self.build(ALL.replace("PATH", '"' + self.lib + '"'), "all0", "--no-opt")).stdout, r.stdout)

    def test_a_crash_names_the_function(self):
        self.needs_cc()
        r = self.run_it(self.build('import std.clib\nprint("before")\nclib.open("%s").function("crash()")()\nprint("never")\n' % self.lib, "crash"), code=139)
        self.assertEqual(r.stdout, "before\n")
        self.assertIn("the C function crash crashed (signal 11)", r.stderr)
        # a wrong signature: a number where C wants an address
        r = self.run_it(self.build('import std.clib\nclib.open("%s").function("sum(int) -> float")(5)\n' % self.lib, "crash2"), code=139)
        self.assertIn("the C function sum crashed (signal 11): are its name and the types of its arguments right?", r.stderr)

    def test_wrong_arguments_do_not_leak(self):
        self.needs_cc()
        code = """import std.clib
let mixed = clib.open("%s").function("total(bytes, int) -> int")
let text = "x" * 100000
var n = 0
for i in range(20000) { try { mixed(text, "no") } catch e { n += 1 } }
for i in range(20000) { n += mixed(text, 1) }
print(n)
""" % self.lib
        out = self.build(code, "leak")
        r = subprocess.run(["sh", "-c", "ulimit -v 600000; exec " + out], capture_output=True, text=True, timeout=200)
        self.assertEqual((r.returncode, r.stdout), (0, "2420000\n"), r.stderr)

    def test_libm(self):
        out = self.build('import std.clib\nlet m = clib.open("m")\nprint(m.function("cos(float) -> float")(0.0), m.function("pow(float, float) -> float")(2.0, 10.0), m.function("sqrtf(float32) -> float32")(2.25))\n', "m")
        self.assertEqual(self.run_it(out).stdout, "1.0 1024.0 1.5\n")

    @unittest.skipUnless(ctypes.util.find_library("z"), "no libz")
    def test_libz(self):
        code = """import std.clib
let z = clib.open("z")
let text = "to be or not to be, " * 50
print(z.function("crc32(uint64, bytes, uint32) -> uint64")(0, "123456789", 9))
let size = clib.buffer(8)
clib.write(size, "uint64", 0, 2000)
let small = clib.buffer(2000)
print(z.function("compress(buffer, buffer, bytes, uint64) -> int32")(small, size, text, len(text)))
let packed = clib.read(size, "uint64")
let back = clib.buffer(len(text))
clib.write(size, "uint64", 0, len(text))
print(packed < 100, z.function("uncompress(buffer, buffer, bytes, uint64) -> int32")(back, size, small, packed), encoding.text(back.to_list()) == text)
"""
        self.assertEqual(self.run_it(self.build(code, "z")).stdout, "3421780262\n0\ntrue 0 true\n")

    @unittest.skipUnless(ctypes.util.find_library("sqlite3"), "no sqlite3")
    def test_sqlite3(self):
        code = """import std.clib
let sq = clib.open("sqlite3")
let slot = clib.buffer(8)
print(sq.function("sqlite3_open(text, buffer) -> int32")(":memory:", slot))
let db = clib.read(slot, "pointer")
let prepare = sq.function("sqlite3_prepare_v2(pointer, text, int32, buffer, pointer) -> int32")
let step = sq.function("sqlite3_step(pointer) -> int32")
print(prepare(db, "select 6 * 7, 'жук', 1.5", -1, slot, null))
let row = clib.read(slot, "pointer")
print(step(row), sq.function("sqlite3_column_int64(pointer, int32) -> int")(row, 0), sq.function("sqlite3_column_text(pointer, int32) -> text")(row, 1), sq.function("sqlite3_column_double(pointer, int32) -> float")(row, 2))
print(step(row), sq.function("sqlite3_finalize(pointer) -> int32")(row))
print(prepare(db, "selec", -1, slot, null), sq.function("sqlite3_errmsg(pointer) -> text")(db))
print(sq.function("sqlite3_close(pointer) -> int32")(db))
"""
        out = self.build(code, "sq")
        want = '0\n0\n100 42 жук 1.5\n101 0\n1 near "selec": syntax error\n0\n'
        self.assertEqual(self.run_it(out).stdout, want)
        self.assertEqual(self.run_it(out, STRESS).stdout, want)

    def test_only_a_program_that_asks_is_dynamic(self):
        self.assertNotIn(b"ld-linux", Path(self.build('print("hello")\n', "plain")).read_bytes())
        self.assertIn(b"ld-linux", Path(self.build('import std.clib\nprint(clib.open("m").name)\n', "dyn")).read_bytes())
        # without the import line the name does not exist
        self.assertNotEqual(self.build('print(clib.open("m"))\n', "none", ok=False).returncode, 0)

    def test_other_targets_name_their_loader(self):
        # that the calls work there: tests/platform/test_clib_targets.py
        code = 'import std.clib\nprint(clib.open("m").name)\n'
        self.assertIn(b"/lib/ld-linux-aarch64.so.1", Path(self.build(code, "arm", "--target=aarch64-linux")).read_bytes())
        self.assertIn(b"_dlopen", Path(self.build(code, "mac", "--target=aarch64-macos")).read_bytes())
        self.assertIn(b"LoadLibraryExA", Path(self.build(code, "win.exe", "--target=x86_64-windows")).read_bytes())


if __name__ == "__main__":
    unittest.main()

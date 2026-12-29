"""Tests of the numeric tower of profile v3 (big integers and Float64) of the native x86-64 backend, 0.5.0.

Run:  YUMI_NATIVE_VM=native_runtime/target/release/yumiscript python3 -m unittest discover -s tests -p "test_native_numeric.py"

Every differential test compiles a program with `--profile=v3`, runs the binary with an empty environment and compares stdout
and exit status with the reference interpreter `python3 yumiscript.py run` (the reference prefixes the text of an error with
`FILE:LINE:COL: `, the binary knows no source position, so that prefix is removed from the reference before comparing).
Random cases are seeded (the seeds are fixed, so a failure reproduces).  The native-only tests use sizes the reference cannot
print (CPython refuses to convert integers beyond 4300 digits to text) and compute the expected text in Python.
"""
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

REFERENCE_HOST = sys.version_info[:2] == (3, 13)
from pathlib import Path

from test_native_backend import ROOT, check_elf, compile_program, run_native, run_reference
from test_native_v3 import V3Case, first_line, strip_positions

_DIGIT_LIMIT = sys.get_int_max_str_digits()


def setUpModule():
    # the expected text of 100,000-digit integers is computed in Python; the limit is restored afterwards (it is process-wide and would change
    # the behaviour of other test modules that run in the same process, e.g. the json differential tests)
    sys.set_int_max_str_digits(0)


def tearDownModule():
    sys.set_int_max_str_digits(_DIGIT_LIMIT)

BOUNDARY = sorted({sign * 2 ** k + d for k in (62, 63, 64, 127, 128) for sign in (1, -1) for d in (-1, 0, 1)}
                  | {0, 1, -1, 2, -2, 3, -3, 10 ** 18, -10 ** 18, 12345678901234567890123, -98765432109876543210987654321})


def lit(v):
    """A YumiScript expression for the int or float text v."""
    return "(-%s)" % str(v)[1:] if str(v).startswith("-") else str(v)


def flit(text):
    """float("...") for texts the lexer cannot write as a literal (exponents, inf, nan)."""
    return 'float("%s")' % text


def random_double(rng):
    while True:
        value = struct.unpack("<d", struct.pack("<Q", rng.getrandbits(64)))[0]
        if value == value and abs(value) != math.inf:
            return value


class NumCase(V3Case):
    def check_program(self, text, name):
        native = self.check(text, name)
        self.assertNotEqual(native.stdout, "", "a differential program must print something")
        return native

    def native_only(self, text, name):
        source = self.snippet(text, name)
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        done = run_native(binary)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done


class BigIntTests(NumCase):
    def test_boundary_values_all_operations(self):
        """+ - * % unary - abs, six comparisons, str and f-string for every pair of the +-2^62, 2^63, 2^64, 2^127, 2^128 neighbourhoods."""
        program = "let V = [%s]\n" % ", ".join(lit(v) for v in BOUNDARY) + """
for a in V {
    for b in V {
        try { print(a + b, a - b, a * b) } catch e { print("ERR", e) }
        try { print(a % b) } catch e { print("ERR", e) }
        print(a < b, a <= b, a > b, a >= b, a == b, a != b)
    }
    print(-a, abs(a), str(a), "$a", a == a, a != a)
}
"""
        out = self.check_program(program, "big_boundary").stdout
        self.assertIn("-340282366920938463463374607431768211456", out)   # -2^128 appears
        self.assertIn("28948022309329048855892746252171976963317496166410141009864396001978282409984", out)   # 2^128 * 2^127 style products

    def test_division_with_big_operands(self):
        """int(a / b) follows the reference exactly (a float division first): exact below 2^53, rounded above, errors on overflow."""
        values = [v for v in BOUNDARY if abs(v) < 2 ** 129] + [10 ** 30, -10 ** 30, 7 * 10 ** 20]
        program = "let V = [%s]\n" % ", ".join(lit(v) for v in values) + """
for a in V {
    for b in V {
        try { print(int(a / b)) } catch e { print("ERR", e) }
    }
}
"""
        self.check_program(program, "big_idiv")

    def test_modulo_and_sign_combinations_random(self):
        rng = random.Random(20260705)
        pairs = []
        for _ in range(500):
            a = rng.randint(-10 ** rng.randint(1, 60), 10 ** rng.randint(1, 60))
            b = rng.randint(-10 ** rng.randint(1, 45), 10 ** rng.randint(1, 45)) or 7
            pairs.append((a, b))
        program = "let A = [%s]\nlet B = [%s]\n" % (", ".join(lit(a) for a, _ in pairs), ", ".join(lit(b) for _, b in pairs)) + """
var i = 0
while i < len(A) {
    let a = A[i]
    let b = B[i]
    i = i + 1
    print(a % b, a * b, a + b, a - b, a < b, a == b, -a)
}
"""
        self.check_program(program, "big_random_ops")

    def test_modulo_edge_cases_and_errors(self):
        self.check_program("""
let M = 340282366920938463463374607431768211456
print(M % 1, M % -1, -M % 7, M % -7, (M + 5) % M, (-M - 5) % M, (-M) % M, M % M, (M - 1) % M, 0 % M, 5 % M, -5 % M)
try { print(M % 0) } catch e { print("E", e) }
try { print(5 % 0) } catch e { print("E", e) }
try { print(M / 0) } catch e { print("E", e) }
try { print(M + "a") } catch e { print("E", e) }
try { print(M < "a") } catch e { print("E", e) }
try { print([M] + 1) } catch e { print("E", e) }
print(M * 0, 0 * M, M - M, M + (-M), -(-M), abs(-M), (M * M) % (M - 1), M * M * M * M)
""", "big_edges")

    def test_literals_and_text_parsing(self):
        digits = "9" * 120
        self.check_program("""
let A = 9223372036854775808
let B = -9223372036854775809
let C = 340282366920938463463374607431768211455
let D = 4611686018427387903
let E = 4611686018427387904
let F = -4611686018427387904
let G = -4611686018427387905
print(A, B, C, D, E, F, G, A - 1, B + 1, E - 1, F - 1, G + 1, D + 1, F - 1 + 1)
print(int("123456789012345678901234567890"), int("-123456789012345678901234567890"), int("  +42 "), int("4611686018427387904"), int("-4611686018427387905"))
print(int("00000000000000000000000000000012"), int("-0"), int("0000000000000000000000000000"), int("%s") + 1)
for t in ["12345678901234567890x", "", "-", "1 2", "0x10", "1.5", "123456789012345678901234567890."] {
    try { print(int(t)) } catch e { print("E", e) }
}
let x: int = 2 ** 70
fn takes(v: int) -> int { return v + 1 }
print(takes(2 ** 70), takes(-(2 ** 70)))
try { takes(2.5) } catch e { print("E", e) }
try { takes("1") } catch e { print("E", e) }
""" % digits, "big_literals")

    def test_hash_and_equality_in_maps_and_lists(self):
        self.check_program("""
import std.collections as collections
var m = {}
m[2 ** 70] = 1
m[2 ** 70 + 1] = 2
m[-(2 ** 70)] = 3
m[2 ** 64] = 4
m[2 ** 62] = 5
m[4611686018427387903] = 6
m[2 ** 70] = 7
print(m, len(m), m[2 ** 70], m[2 ** 70 + 1], m[-(2 ** 70)], m[4611686018427387904], m[2 ** 62 - 1])
print(collections.contains(m, 2 ** 70), collections.contains(m, 2 ** 71), collections.contains(m, 2 ** 64 + 1))
var n = {}
var i = 0
while i < 300 {
    n[3 ** (i + 30)] = i
    i = i + 1
}
print(len(n), n[3 ** 30], n[3 ** 329], collections.contains(n, 3 ** 330))
var total = 0
for k in n { total = total + n[k] }
print(total)
print([2 ** 70, 2 ** 70] == [2 ** 70, 2 ** 70], [2 ** 70] == [2 ** 71], {"a": 2 ** 100} == {"a": 2 ** 100}, [2 ** 70] < [2 ** 71], 2 ** 70 == 2 ** 70 + 0)
print(collections.contains([1, 2 ** 80, 3], 2 ** 80), collections.sorted([2 ** 70, -(2 ** 70), 5, 2 ** 64, -3]), collections.unique([2 ** 70, 2 ** 70, 1]))
print(max(2 ** 70, 5), min(2 ** 70, 5), max([2 ** 70, 2 ** 71, 3]), sum([2 ** 62, 2 ** 62, 2 ** 62, -1]))
try { print({[1]: 1}) } catch e { print("E", e) }
""", "big_hash")

    def test_truthiness_and_print_inside_containers(self):
        self.check_program("""
if 2 ** 70 { print("t") } else { print("f") }
if -(2 ** 70) { print("t") } else { print("f") }
if 2 ** 62 - 2 ** 62 { print("t") } else { print("f") }
print(not 2 ** 70, 2 ** 70 and 3, 0 or 2 ** 80)
print([2 ** 70, [-(2 ** 65)]], {2 ** 70: [2 ** 80]})
""", "big_truth")

    def test_overflow_no_longer_traps_in_v3(self):
        done = self.native_only("var x = 4611686018427387903\nprint(x)\nprint(x + 1)\nprint(x * x * x)\nprint(-x - 2)\n", "no_trap")
        self.assertEqual(done.stdout, "4611686018427387903\n4611686018427387904\n98079714615416886871131265939943825866051622981576163327\n-4611686018427387905\n")

    def test_bytes_conversions(self):
        self.check_program("""
import std.encoding as encoding
import std.collections as collections
print(encoding.int_to_bytes(258, 2), encoding.int_to_bytes(258, 2, "big"), encoding.int_to_bytes(-2, 2, "little", true))
print(encoding.int_to_bytes(2 ** 64 - 1, 8), encoding.int_to_bytes(2 ** 63, 8, "big"), encoding.int_to_bytes(-(2 ** 63), 8, "big", true), encoding.int_to_bytes(2 ** 63 - 1, 8, "little", true))
print(encoding.bytes_to_int([1, 2]), encoding.bytes_to_int([1, 2], "big"), encoding.bytes_to_int([255, 255], "little", true), encoding.bytes_to_int([255, 255, 255, 255, 255, 255, 255, 255]), encoding.bytes_to_int([0, 0, 0, 0, 0, 0, 0, 128], "little", true), encoding.bytes_to_int([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]))
for t in [[2 ** 64, 8], [-1, 2], [256, 1], [2 ** 63, 8, "little", true], [-(2 ** 63) - 1, 8, "little", true], [1, 9], [1, 0], [1, 2, "mid"], [1.5, 2], [true, 2], [1, 2, "big", 1]] {
    try {
        if len(t) == 2 { print(encoding.int_to_bytes(t[0], t[1])) } else if len(t) == 3 { print(encoding.int_to_bytes(t[0], t[1], t[2])) } else { print(encoding.int_to_bytes(t[0], t[1], t[2], t[3])) }
    } catch e { print("E", e) }
}
for t in [[[]], [[256]], [[1.5]], [[1], "x"], [[1], "big", 3], [5]] {
    try {
        if len(t) == 1 { print(encoding.bytes_to_int(t[0])) } else if len(t) == 2 { print(encoding.bytes_to_int(t[0], t[1])) } else { print(encoding.bytes_to_int(t[0], t[1], t[2])) }
    } catch e { print("E", e) }
}
let b = collections.byte_buffer()
b.put_u64_le(2 ** 64 - 1)
b.put_u64_le(2 ** 63)
b.put_i64_le(-(2 ** 63))
b.put_i64_le(2 ** 62)
b.put_u64_le(2 ** 62 + 5)
print(b.to_list(), b.len())
for v in [2 ** 64, -1, 2 ** 70] { try { b.put_u64_le(v) } catch e { print("E", e) } }
for v in [2 ** 63, -(2 ** 63) - 1] { try { b.put_i64_le(v) } catch e { print("E", e) } }
try { b.put_u32_le(2 ** 70) } catch e { print("E", e) }
try { b.put_u8(1.5) } catch e { print("E", e) }
print(b.len())
""", "big_bytes")


class BigIntScaleTests(NumCase):
    """Native only: the reference cannot print these (its integer-to-text limit is 4300 digits, which the native code now keeps too:
    digit counts above 4300 are taken by comparison, not by str()) or needs far longer."""

    def test_factorial_fibonacci_and_digit_counts(self):
        done = self.native_only("""
fn fact(n) {
    var r = 1
    var i = 2
    while i <= n {
        r = r * i
        i = i + 1
    }
    return r
}
fn fib(n) {
    var a = 0
    var b = 1
    var i = 0
    while i < n {
        let t = a + b
        a = b
        b = t
        i = i + 1
    }
    return a
}
print(fact(300))
print(fib(1000))
fn ndig(x) {
    var n = 1
    var p = 10
    while x >= p {
        p = p * 10
        n = n + 1
    }
    return n
}
print(len(str(2 ** 4000)), ndig(fact(2000)), ndig(2 ** 100000))
print(fact(300) % 1000000007, (fact(300) * fact(200)) % (fact(150) + 1))
print(fact(100) % fact(60), int(fact(40) / fact(38)), fact(40) % fact(38))
print(float(fact(100)), fact(170) / fact(168), fact(30) / 7)
print(2 ** 4000 % (2 ** 2000 + 1), (3 ** 3000) % (7 ** 500), (10 ** 500 + 7) * (10 ** 500 - 7) == 10 ** 1000 - 49)
""", "big_scale")
        f, a, b = math.factorial, 0, 1
        for _ in range(1000):
            a, b = b, a + b
        lines = [str(f(300)), str(a),
                 "%d %d %d" % (len(str(2 ** 4000)), len(str(f(2000))), len(str(2 ** 100000))),
                 "%d %d" % (f(300) % 1000000007, (f(300) * f(200)) % (f(150) + 1)),
                 "%d %d %d" % (f(100) % f(60), int(f(40) / f(38)), f(40) % f(38)),
                 "%s %s %s" % (repr(float(f(100))), repr(f(170) / f(168)), repr(f(30) / 7)),
                 "%d %d %s" % (2 ** 4000 % (2 ** 2000 + 1), 3 ** 3000 % 7 ** 500, "true")]
        self.assertEqual(done.stdout, "\n".join(lines) + "\n")

    def test_big_division_against_python(self):
        rng = random.Random(77)
        pairs = []
        for _ in range(300):
            a = rng.getrandbits(rng.randint(60, 2500)) * rng.choice([1, -1])
            b = (rng.getrandbits(rng.randint(2, 1300)) or 3) * rng.choice([1, -1])
            pairs.append((a, b))
        program = "let A = [%s]\nlet B = [%s]\n" % (", ".join(lit(a) for a, _ in pairs), ", ".join(lit(b) for _, b in pairs)) + """
var i = 0
while i < len(A) {
    print(A[i] % B[i], A[i] * B[i], A[i] + B[i], A[i] - B[i], A[i] == B[i], A[i] < B[i])
    i = i + 1
}
"""
        done = self.native_only(program, "big_division_scale")
        expected = "".join("%d %d %d %d %s %s\n" % (a % b, a * b, a + b, a - b, str(a == b).lower(), str(a < b).lower()) for a, b in pairs)
        self.assertEqual(done.stdout, expected)


class FloatTests(NumCase):
    @unittest.skipUnless(REFERENCE_HOST, "the error texts of the reference are those of CPython 3.13; other CPython versions word them differently (the native texts follow 3.13)")
    def test_float_basics_and_errors(self):
        self.check_program("""
import std.collections as collections
print(0.1, 0.5, 1.0, 100.0, 2.5, 123456789.123456789, 0.0001, 0.00001)
print(1.0 / 3, 2 / 3, 10 / 4, 7 / 7, 1 / 3 * 3)
print(float("1e16"), float("1e15"), float("0.1"), float("-0.0"), float(" 12 "), float("inf"), float("-inf"), float("nan"), float("1_0"))
print(float(3), float(2 ** 70), float(-(2 ** 63)), float(true))
print(1.5 + 2, 2 * 0.5, 7 - 0.25, 3.0 % 2, -3.0 % 2, 3.5 % -2)
print(1.0 < 2, 2 > 1.5, 2 ** 53 == float(2 ** 53), 2 ** 53 + 1 > float(2 ** 53), 0.1 + 0.2 == 0.3)
print(int(3.9), int(-3.9), int(float("1e30")))
print(-0.0, 0.0 == -0.0, abs(-2.5), -(1.5))
let nan = float("nan")
let inf = float("inf")
print(nan == nan, nan != nan, nan < 1, nan > 1, nan <= nan, nan >= nan, inf > 10 ** 400, -inf < -(10 ** 400), inf - inf, inf * 0)
print(max(1, 2.5), min(1, 2.5), collections.sorted([3, 1.5, 2, 0.5]), sum([0.5, 1, 2]), max(nan, 1), max(1, nan), min(nan, 1))
let m = {1: "a", 2.5: "b", 1.0: "c", 2 ** 70: "d", 2.0 ** 70: "e"}
print(m, len(m), m[1], m[2.5], m[2 ** 70])
print(10000000000000000000000.0, 1.7976931348623157 * 100000.0)
print(0.000000000000000000000000000000000000001, 123456789012345680.0)
try { print(1 / 0) } catch e { print("E", e) }
try { print(1.0 / 0) } catch e { print("E", e) }
try { print(1.0 % 0) } catch e { print("E", e) }
try { print(5 % 0.0) } catch e { print("E", e) }
try { print(int(nan)) } catch e { print("E", e) }
try { print(int(inf)) } catch e { print("E", e) }
try { print(float("abc")) } catch e { print("E", e) }
try { print(float("")) } catch e { print("E", e) }
try { print(float("1e")) } catch e { print("E", e) }
try { print(float("1__0")) } catch e { print("E", e) }
try { print(float(2 ** 2000)) } catch e { print("E", e) }
try { print(float(null)) } catch e { print("E", e) }
try { print(float([1])) } catch e { print("E", e) }
try { print(2 ** 1100 / 3) } catch e { print("E", e) }
try { print(1 + "a") } catch e { print("E", e) }
try { print(1.5 + "a") } catch e { print("E", e) }
try { print("a" * 1.5) } catch e { print("E", e) }
try { print(1.5 < "a") } catch e { print("E", e) }
try { print(-"a") } catch e { print("E", e) }
let x: float = 2.5
print(x)
try { let y: float = 1 } catch e { print("E", e) }
try { let y: int = 1.5 } catch e { print("E", e) }
try { let y: float = 2 ** 70 } catch e { print("E", e) }
fn half(v: float) -> float { return v / 2 }
print(half(3.0))
try { print(half(3)) } catch e { print("E", e) }
print(2 ** 70 / 2 ** 69, 10 ** 400 / 10 ** 399, 7 / -2, 0 / -5, int(7 / 2), int(-7 / 2), int(2 ** 80 / 3))
print([1.5, [2.5, 3 / 4]], {"k": 0.1 + 0.7}, "v=$x")
""", "float_basics")

    def test_float_and_big_int_annotations(self):
        self.check_program("""
let xs: list[float] = [1.5, 2.5]
print(xs)
try { let ys: list[float] = [1.5, 2] } catch e { print("E", e) }
let m: map[str, float] = {"a": 0.5}
print(m)
try { let m2: map[str, float] = {"a": 1} } catch e { print("E", e) }
let zs: list[int] = [1, 2 ** 70]
print(zs)
try { let ws: list[int] = [1, 2.5] } catch e { print("E", e) }
fn f(a: int, b: float) -> float { return a / b }
print(f(1, 4.0))
try { print(f(1.5, 4.0)) } catch e { print("E", e) }
try { print(f(1, 4)) } catch e { print("E", e) }
fn g(a) -> int { return a }
try { print(g(2.5)) } catch e { print("E", e) }
print(g(2 ** 90))
let any_v: any = 2.5
print(any_v)
var v: float = 1.5
v = v * 2
print(v)
try { v = 3 } catch e { print("E", e) }
var n: int = 5
try { n = 2.5 } catch e { print("E", e) }
n = 2 ** 70
print(n, v)
""", "numeric_annotations")

    def test_uncaught_numeric_errors_match_the_reference(self):
        for index, text in enumerate(['print("a")\nprint(1.0 / 0)\n', 'print(float("x"))\n', 'print(int(float("nan")))\n',
                                      'print(2 ** 1100 / 3)\n', 'print(2 ** 70 % 0)\n', 'print(10.0 ** 400)\n']):
            with self.subTest(program=text):
                self.check(text, "uncaught_%d" % index)

    @unittest.skipUnless(REFERENCE_HOST, "the error texts of the reference are those of CPython 3.13; other CPython versions word them differently (the native texts follow 3.13)")
    def test_numeric_index_errors(self):
        self.check_program("""
let xs = [1, 2, 3]
try { print(xs[2 ** 70]) } catch e { print("E", e) }
try { print(xs[-(2 ** 70)]) } catch e { print("E", e) }
try { print(xs[1.0]) } catch e { print("E", e) }
try { print(xs[true]) } catch e { print("E", e) }
try { print("abc"[2 ** 70]) } catch e { print("E", e) }
try { print("abc"[1.0]) } catch e { print("E", e) }
""", "numeric_index_errors")

    def test_float_truthiness_and_loops(self):
        self.check_program("""
if 0.0 { print("t") } else { print("f") }
if -0.0 { print("t") } else { print("f") }
if 0.5 { print("t") } else { print("f") }
if not 0.0 { print("t") } else { print("f") }
print(0.0 or 2.5, 1.5 and 0, not 1.5)
var s = 0.0
var i = 0
while i < 100 {
    s = s + 0.1
    i = i + 1
}
print(s, s == 10.0, s * 10, int(s))
var acc = 1.0
for k in range(1, 40) { acc = acc * 1.5 + k / 7 }
print(acc, int(acc))
""", "float_truth")

    def test_float_text_round_trip_random(self):
        """repr(float) and float(text) for random bit patterns, random decimals and the tricky boundaries (2644 cases)."""
        rng = random.Random(1)
        strs = [repr(random_double(rng)) for _ in range(1200)]
        strs += [repr(rng.uniform(-1, 1) * 10 ** rng.randint(-30, 30)) for _ in range(600)]
        strs += [repr(rng.randint(0, 2 ** rng.randint(1, 100)) * 1.0) for _ in range(300)]
        strs += [repr(rng.randint(1, 10 ** 6) / rng.randint(1, 10 ** 6)) for _ in range(300)]
        for _ in range(200):
            digits = "".join(rng.choice("0123456789") for _ in range(rng.randint(17, 60)))
            strs.append(digits[:1] + "." + digits[1:] + "e" + str(rng.randint(-320, 308)))
        strs += ["9007199254740993", "9007199254740992.5", "9007199254740993.0000000001", "2.2250738585072011e-308",
                 "2.2250738585072014e-308", "4.9406564584124654e-324", "2.4703282292062327e-324", "2.4703282292062328e-324",
                 "1.7976931348623158e308", "1.7976931348623159e308", "1.7976931348623157e308", "1e400", "1e-400", "0.0", "-0.0",
                 "1e22", "1e23", "5e-324", "1.5e-323", "123456789012345678901234567890", "0.1", "0.2", "0.3", "1e16", "1e15",
                 "9999999999999998", "99999999999999990", "1e-4", "1e-5", "0.00011", "12345678.9", "1.0000000000000002",
                 "0.30000000000000004", "100", "1e2", ".5", "5.", "+1.5", "1_000.5", "  7  ", "INF", "-Infinity", "nan", "-nan"]
        program = "let S = [%s]\n" % ", ".join('"%s"' % s for s in strs) + """
for s in S {
    try {
        let x = float(s)
        print(s, x, x + 0.0, -x)
    } catch e { print("E", e) }
}
"""
        self.assertGreater(len(strs), 2600)
        self.check_program(program, "float_roundtrip")

    def test_float_literals_in_source(self):
        """The lexer's float literals (digits.digits) reach the program unchanged, including a 300 digit one."""
        long_literal = "1" + "0" * 300 + ".5"
        self.check_program("""
print(0.1, 3.141592653589793, 2.718281828459045, 0.000001, 123456789.0, 0.30000000000000004, 99999999999999999.0)
print(%s, -%s, 0.%s1)
print(-0.0, 0.0, -1.5, - 2.25, 1.0 - 0.9)
""" % (long_literal, long_literal, "0" * 330), "float_literals")

    @unittest.skipUnless(REFERENCE_HOST, "the error texts of the reference are those of CPython 3.13; other CPython versions word them differently (the native texts follow 3.13)")
    def test_float_arithmetic_random(self):
        """+ - * / % comparisons int(), float() and str() on 1500 random pairs of floats, ints and boundary values."""
        rng = random.Random(1)

        def anynum():
            k = rng.randint(0, 6)
            if k == 0:
                return repr(random_double(rng))
            if k == 1:
                return repr(rng.uniform(-100, 100))
            if k == 2:
                return str(rng.randint(-10 ** rng.randint(1, 40), 10 ** rng.randint(1, 40)))
            if k == 3:
                return repr(float(rng.randint(-1000, 1000)))
            if k == 4:
                return repr(rng.choice([0.5, -0.5, 1.5, 2.5, 1e-310, 5e-324, 1e308, -1e308, 2.0 ** 53, 2.0 ** 63, -2.0 ** 63, 4.5e15]))
            if k == 5:
                return str(rng.choice([0, 1, -1, 2 ** 53, 2 ** 53 + 1, 2 ** 62, 2 ** 63, -2 ** 63, 2 ** 64, 2 ** 100]))
            return repr(rng.randint(1, 10 ** 6) / rng.randint(1, 10 ** 6))

        def expr(text):
            if ("e" in text or "inf" in text) and not text.lstrip("-").isdigit():
                return flit(text)
            return "(%s)" % text if text.startswith("-") else text

        pairs = [(anynum(), anynum()) for _ in range(1500)]
        program = "let A = [%s]\nlet B = [%s]\n" % (", ".join(expr(a) for a, _ in pairs), ", ".join(expr(b) for _, b in pairs)) + """
var i = 0
while i < len(A) {
    let a = A[i]
    let b = B[i]
    i = i + 1
    try { print(a + b, a - b, a * b) } catch e { print("E+", e) }
    try { print(a / b) } catch e { print("E/", e) }
    try { print(a % b) } catch e { print("E%", e) }
    try { print(int(a / b)) } catch e { print("Ei", e) }
    print(a < b, a <= b, a > b, a >= b, a == b, a != b)
    try { print(int(a), int(b)) } catch e { print("Ec", e) }
    try { print(float(a), str(b)) } catch e { print("Ef", e) }
}
"""
        self.check_program(program, "float_arith")

    def test_int_float_comparisons_are_exact(self):
        self.check_program("""
let BIG = 9007199254740992
print(BIG + 1 > float(BIG), BIG + 1 == float(BIG), BIG == float(BIG), BIG - 1 < float(BIG), float(BIG) < BIG + 1)
print(2 ** 63 == 9223372036854775808.0, 2 ** 63 + 1 > 9223372036854775808.0, 2 ** 64 == 2.0 ** 64, 2 ** 64 + 1 == 2.0 ** 64, -(2 ** 63) == -9223372036854775808.0)
print(1 == 1.0, true == 1.0, 0 == -0.0, 3 < 3.5, 4 > 3.5, -3 < -2.5, 3.5 > 3, [1, 2.0] == [1.0, 2], 10 ** 400 > float("1e308"), -(10 ** 400) < -float("1e308"))
let inf = float("inf")
print(inf == inf, 10 ** 400 < inf, -inf < 0, 2 ** 70 < inf, 2 ** 70 > -inf, inf == 2 ** 70)
print(0.1 + 0.2 > 0.3, float("1e300") * float("1e10") == inf, 5 / 2 == 2.5)
""", "float_cmp")

    def test_power(self):
        self.check_program("""
print(2 ** 10, 2 ** 0, (-2) ** 3, 2 ** -2, (-2) ** -3, 10 ** 30, 2.0 ** 10, 2.5 ** 2, 2 ** 3.0, (-2.0) ** 3, 0.5 ** 3, 10.0 ** -2, 1.1 ** 10)
print(2.0 ** -1074, 10.0 ** 300, 2.0 ** 1023, 3.0 ** 100, 0.1 ** 20, 1.5 ** -37, (-0.5) ** 7, 0 ** 0, 0.0 ** 0, 1 ** 100, (-1) ** 101, 7 ** 77, 0 ** 5, 0.0 ** 3, (-0.0) ** 3)
try { print(0 ** -1) } catch e { print("E", e) }
try { print(0.0 ** -2) } catch e { print("E", e) }
try { print(10.0 ** 400) } catch e { print("E", e) }
try { print("a" ** 2) } catch e { print("E", e) }
""", "power")

    def test_math_module(self):
        self.check_program("""
import std.math as math
print(math.pi, math.e, math.sqrt(2), math.sqrt(16), math.sqrt(2 ** 80), math.floor(2.5), math.floor(-2.5), math.ceil(2.1), math.ceil(-2.1), math.ceil(3), math.floor(2.0 ** 70), math.ceil(-0.5))
print(math.is_finite(1.5), math.is_finite(float("inf")), math.is_finite(float("nan")), math.is_finite(5), math.sqrt(0), math.sqrt(0.0), math.sqrt(float("1e300")), math.sqrt(float("5e-324")))
print(math.gcd(12, 18), math.gcd(-12, 18), math.gcd(0, 5), math.gcd(2 ** 70, 2 ** 65 * 3), math.gcd(0, 0), math.gcd(true, 4))
try { print(math.sqrt(-1)) } catch e { print("E", e) }
try { print(math.floor(float("nan"))) } catch e { print("E", e) }
try { print(math.floor(float("inf"))) } catch e { print("E", e) }
try { print(math.sqrt("a")) } catch e { print("E", e) }
try { print(math.ceil(null)) } catch e { print("E", e) }
try { print(math.is_finite(2 ** 2000)) } catch e { print("E", e) }
try { print(math.sqrt(2 ** 2000)) } catch e { print("E", e) }
try { print(math.gcd(1.5, 2)) } catch e { print("E", e) }
try { print(math.gcd("a", 2)) } catch e { print("E", e) }
print(math.sqrt(2) * math.sqrt(2), math.floor(math.sqrt(1000000)), math.ceil(math.pi * 1000))
""", "math_module")

    def test_optimizer_does_not_change_numeric_programs(self):
        source = self.snippet("""
var s = 0.0
var b = 1
var i = 0
while i < 70 {
    b = b * 3
    s = s + b / 7
    i = i + 1
}
print(s, b, int(s) % 1000003, float(b) > s, 2 ** 70 - b)
""", "num_opt")
        plain = run_native(self.build_v3(source, "num_plain", extra=("--no-opt",)))
        tuned = run_native(self.build_v3(source, "num_tuned"))
        self.assertEqual((plain.stdout, plain.returncode), (tuned.stdout, tuned.returncode))
        self.assertEqual(tuned.returncode, 0)
        self.assertEqual(tuned.stdout, run_reference(source).stdout)


class FloatNativeOnlyTests(NumCase):
    def test_float_text_of_many_values_matches_python(self):
        """Larger campaign than the differential one, with the expected text computed in Python (native only: no reference run)."""
        rng = random.Random(4242)
        values = [random_double(rng) for _ in range(3000)]
        program = "let S = [%s]\nfor s in S { print(float(s)) }\n" % ", ".join('"%s"' % repr(v) for v in values)
        done = self.native_only(program, "float_many")
        self.assertEqual(done.stdout, "".join(repr(v) + "\n" for v in values))

    def test_float_arithmetic_chain_matches_python(self):
        rng = random.Random(99)
        xs = [rng.uniform(-1e6, 1e6) for _ in range(200)]
        program = "let X = [%s]\nvar acc = 0.0\nvar i = 0\nwhile i < len(X) {\n    acc = acc * 1.0001 + X[i] / 3 - X[i] * 0.5\n    print(acc)\n    i = i + 1\n}\n" % ", ".join(repr(x) for x in xs)
        done = self.native_only(program, "float_chain")
        acc, lines = 0.0, []
        for x in xs:
            acc = acc * 1.0001 + x / 3 - x * 0.5
            lines.append(repr(acc))
        self.assertEqual(done.stdout, "\n".join(lines) + "\n")


class SseEncodingTests(NumCase):
    """The new SSE2 encodings of x86.yus against the GNU assembler (an independent encoder)."""

    CASES = [("movq xmm0, rax", "asm.movq_xr(0, asm.RAX)"), ("movq xmm1, rcx", "asm.movq_xr(1, asm.RCX)"),
             ("movq rax, xmm0", "asm.movq_rx(asm.RAX, 0)"), ("movq rdx, xmm1", "asm.movq_rx(asm.RDX, 1)"),
             ("addsd xmm0, xmm1", "asm.addsd(0, 1)"), ("subsd xmm0, xmm1", "asm.subsd(0, 1)"),
             ("mulsd xmm0, xmm1", "asm.mulsd(0, 1)"), ("divsd xmm0, xmm1", "asm.divsd(0, 1)"),
             ("sqrtsd xmm0, xmm0", "asm.sqrtsd(0, 0)"), ("cvtsi2sd xmm0, rax", "asm.cvtsi2sd(0, asm.RAX)"),
             ("cvttsd2si rax, xmm0", "asm.cvttsd2si(asm.RAX, 0)"), ("cmpsd xmm0, xmm1, 0", "asm.cmpsd(0, 1, 0)"),
             ("cmpsd xmm0, xmm1, 1", "asm.cmpsd(0, 1, 1)"), ("cmpsd xmm0, xmm1, 2", "asm.cmpsd(0, 1, 2)"),
             ("cmpsd xmm0, xmm1, 3", "asm.cmpsd(0, 1, 3)"), ("movq xmm9, r10", "asm.movq_xr(9, asm.R10)"),
             ("movq r11, xmm12", "asm.movq_rx(asm.R11, 12)"), ("addsd xmm8, xmm3", "asm.addsd(8, 3)"),
             ("addsd xmm2, xmm15", "asm.addsd(2, 15)"), ("cvtsi2sd xmm10, r9", "asm.cvtsi2sd(10, asm.R9)"),
             ("cvttsd2si r12, xmm15", "asm.cvttsd2si(asm.R12, 15)"), ("sqrtsd xmm7, xmm13", "asm.sqrtsd(7, 13)")]

    def test_encodings_equal_the_assembler(self):
        if not (shutil.which("as") and shutil.which("objcopy")):
            self.fail("the GNU assembler (as, objcopy) is required for this test")
        relative = os.path.relpath(ROOT / "selfhost" / "native" / "x86.yus", self.tmp)
        driver = self.tmp / "encode_sse.yus"
        driver.write_text('import "%s" as asm\nasm.reset()\n%s\nprint(asm.bytes())\n' % (relative, "\n".join(call for _, call in self.CASES)))
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(driver)], capture_output=True, text=True, cwd=ROOT, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        ours = bytes(int(x) for x in done.stdout.strip().strip("[]").split(", "))
        asm_source = self.tmp / "sse.s"
        asm_source.write_text(".intel_syntax noprefix\n" + "\n".join(text for text, _ in self.CASES) + "\n")
        subprocess.run(["as", str(asm_source), "-o", str(self.tmp / "sse.o")], check=True, capture_output=True, timeout=60)
        subprocess.run(["objcopy", "-O", "binary", "--only-section=.text", str(self.tmp / "sse.o"), str(self.tmp / "sse.bin")], check=True, capture_output=True, timeout=60)
        self.assertEqual(ours, (self.tmp / "sse.bin").read_bytes())

    def test_a_float_binary_disassembles_without_bad_opcodes(self):
        if not shutil.which("objdump"):
            self.fail("objdump is required for this test")
        binary = self.build_v3(self.snippet("let x = 1.5\nlet y = x * 2 + 3 / 7\nprint(y, int(y), y < 3.0, float(2 ** 80) + 0.5)\n", "sse_prog"), "sse_prog")
        from test_native_backend import parse_elf
        header, phdrs = parse_elf(binary.read_bytes())
        code = next(p for p in phdrs if p["type"] == 1 and p["flags"] & 1)
        done = subprocess.run(["objdump", "-D", "-b", "binary", "-mi386:x86-64", "-M", "intel", "--start-address=%d" % 0x120,
                               "--stop-address=%d" % code["filesz"], str(binary)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("(bad)", done.stdout)
        for mnemonic in ("addsd", "mulsd", "divsd", "cvtsi2sd", "cvttsd2si", "cmpltsd", "movq"):
            self.assertIn(mnemonic, done.stdout)


class YbcFloatConstantTests(NumCase):
    """The self-hosted compiler, compiled natively, writes the same .ybc text (float constants included) as the interpreted one."""

    def run_compiler_program(self, sources, name):
        relative = os.path.relpath(ROOT, self.tmp)
        program = ('import "%s/selfhost/lexer.yus" as lexer\nimport "%s/selfhost/parser.yus" as parser\n'
                   'import "%s/selfhost/compiler.yus" as compiler\nlet SOURCES = [%s]\n' % (relative, relative, relative, ", ".join(
                       '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") for s in sources)) + """
for s in SOURCES {
    try {
        print(compiler.compile(parser.parse(lexer.lex(s)), "x.yus"))
    } catch e {
        print("E", e)
    }
}
""")
        return self.check_program(program, name)

    def test_float_constants_in_the_payload(self):
        big = "1" + "0" * 300 + ".5"
        out = self.run_compiler_program(["print(1.5 + 0.1)\n", "let x = 3.14159265358979\nprint(x * 2.0)\n",
                                         "print(0.1 + 0.2, 123456789.123456789, 1.0, 100.0)\n", "print(0.00001, 0.0001, 99999999999999999.0)\n",
                                         "print(%s)\n" % big, "print(0.%s1)\n" % ("0" * 330), "print(%s)\n" % ("9" * 400 + ".5"),
                                         "let big = 340282366920938463463374607431768211456\nprint(big + 1.5, 2 ** 127)\n"], "ybc_floats")
        self.assertIn("123456789.12345679", out.stdout)
        self.assertIn("1e+300", out.stdout)
        self.assertIn("invalid numeric literal", out.stdout)        # no number holds 400 digits: refused with its place, the same in both

    def test_the_projects_own_sources_compile_to_the_same_bytes(self):
        """Native compiler vs the interpreted compiler on three of the project's own sources (about 600 lines, whole payload compared)."""
        relative = os.path.relpath(ROOT, self.tmp)
        paths = [str(ROOT / "selfhost" / "values.yus"), str(ROOT / "selfhost" / "lexer.yus"), str(ROOT / "selfhost" / "native" / "x86.yus")]
        program = ('import "%s/selfhost/lexer.yus" as lexer\nimport "%s/selfhost/parser.yus" as parser\nimport "%s/selfhost/compiler.yus" as compiler\n'
                   'import std.files as files\nfor path in [%s] {\n    let text = files.read_text(path)\n'
                   '    let payload = compiler.compile(parser.parse(lexer.lex(text)), "p.yus")\n    print(path, len(payload))\n    print(payload)\n}\n'
                   % (relative, relative, relative, ", ".join('"%s"' % p for p in paths)))
        out = self.check_program(program, "ybc_project")
        self.assertGreater(len(out.stdout), 100000)


if __name__ == "__main__":
    unittest.main()

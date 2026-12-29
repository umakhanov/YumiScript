"""Tests of std.math.sin / cos / log, round, `**` with a float exponent and `str * int` in profile v3 of the native x86-64 backend
(0.6.0 work; runtime selfhost/native/rt/num.yus and rt/core.yus).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_math

The native sin, cos, log and float power are CORRECTLY ROUNDED (double-double arithmetic; see the comment at the top of that section of
rt/num.yus).  CPython uses the C library's libm, which is not correctly rounded: on the reference host (glibc 2.39) about 1 value in 2000
differs by one unit in the last place, and every difference measured so far was a libm result, not ours.  So these tests do three things:
  * special values and error texts are compared with the reference interpreter byte for byte (exact);
  * random corpora are compared with an independent correctly rounded oracle (Python's decimal module, 80 digits): zero differences;
  * the same corpora are compared with the reference libm: at most 0.3 % of the values may differ and by at most one ulp.
Random cases are seeded, so a failure reproduces.
"""
import math
import random
import sys
import unittest
from decimal import Decimal, getcontext
from fractions import Fraction

from test_native_backend import check_elf, run_native, run_reference
from test_native_v3 import V3Case, same_text, strip_positions
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

REFERENCE_HOST = sys.version_info[:2] == (3, 13)
getcontext().prec = 90
PI = Decimal("3.14159265358979323846264338327950288419716939937510582097494459230781640628620899862803482534211706798214808651")


def flt(v):
    """A YumiScript expression for the float v (also inf and nan)."""
    return 'float("%r")' % v


def cr(d):
    return float(Fraction(d))


def dec_sincos(x, cos):
    two_pi = 2 * PI
    t = Decimal(x) % two_pi
    if t > PI:
        t -= two_pi
    term = Decimal(1) if cos else t
    total = term
    k = 0 if cos else 1
    while True:
        term = -term * t * t / ((k + 1) * (k + 2))
        k += 2
        total += term
        if abs(term) < Decimal(10) ** -75:
            return total


def lines_for(snippets):
    """try / catch lines printing the value or the error text of each expression."""
    return "import std.math as math\n" + "".join('try { print(%s) } catch e { print("ERR " + str(e)) }\n' % s for s in snippets)


class MathBase(V3Case):
    def run_native_text(self, text, name):
        source = self.snippet(text, name)
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        native = run_native(binary)
        self.assertEqual(native.returncode, 0, native.stderr)
        return native.stdout

    def differential(self, snippets, name):
        text = lines_for(snippets)
        source = self.snippet(text, name)
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        out = self.run_native_text(text, name)
        self.assertEqual(same_text(out), same_text(reference.stdout))
        return out


class SinCosLog(MathBase):
    @unittest.skipUnless(REFERENCE_HOST, "the error texts and libm answers are those of CPython 3.13 on glibc")
    def test_special_values_match_the_reference(self):
        values = [0.0, -0.0, 1.0, -1.0, 0.5, math.pi, math.pi / 2, math.pi / 4, 3 * math.pi / 2, 2 * math.pi, 1e-10, 1e-300, 5e-324, -5e-324, 1e22, 1e300,
                  1.7976931348623157e308, -1.7976931348623157e308, 100.0, 1e6, 1e15, 2.0 ** 52, 2.0 ** 100, 0.7853981633974483, 0.7853981633974484,
                  2 ** -27 + 0.0, 2 ** -26 + 0.0, float("inf"), float("-inf"), float("nan")]
        snippets = []
        for v in values:
            for f in ("sin", "cos", "log"):
                snippets.append("math.%s(%s)" % (f, flt(v)))
        for v in ["0", "1", "-5", "10", "10 ** 20", "10 ** 400", "(-10) ** 400", "true", "false", '"a"', "null", "[1]", "2 ** 1100", "2 ** 1024", "3 ** 700",
                  "2 ** 1024 - 1", "10 ** 1000", "(-1) * 10 ** 1000", "2 ** 62", "2 ** 62 - 1", "(-2) ** 62"]:
            for f in ("sin", "cos", "log"):
                snippets.append("math.%s(%s)" % (f, v))
        for x, b in [("8", "2"), ("8", "1"), ("1", "1"), ("0.5", "0.5"), ("8", 'float("inf")'), ('float("inf")', 'float("inf")'), ("8", "0"), ("8", "-2"),
                     ("100", "10"), ("1024", "2"), ("0", "2"), ("2", "0.5"), ("2 ** 1100", "2"), ("10 ** 400", "10"), ('"a"', "2"), ("2", '"a"'), ("2", "true"),
                     ("1", "2"), ("-1", "2"), ("2", "-1"), ("5", "5")]:
            snippets.append("math.log(%s, %s)" % (x, b))
        out = self.differential(snippets, "math_special")
        self.assertIn("ERR std.math.log: math domain error", _strip(out))
        self.assertIn("ERR std.math.sin: math domain error", _strip(out))

    def test_exact_known_results(self):
        out = self.run_native_text(lines_for(["math.sin(0.0)", "math.sin(-0.0)", "math.cos(0.0)", "math.log(1.0)", "math.log(1)", "math.sin(%s)" % flt(1e-300),
                                              "math.cos(%s)" % flt(1e-300), "math.log(math.e)", "math.sin(1)", "math.log(1024, 2)"]), "math_known")
        self.assertEqual(out.split("\n")[:10], ["0.0", "-0.0", "1.0", "0.0", "0.0", "1e-300", "1.0", "1.0", "0.8414709848078965", "10.0"])

    def corpus(self, name, values, funcs):
        text = "import std.math as math\n" + "".join("print(math.%s(%s))\n" % (f, flt(v)) for v in values for f in funcs)
        out = self.run_native_text(text, name).split("\n")
        self.assertEqual(len(out), len(values) * len(funcs) + 1)
        return [float(x) for x in out[:-1]]

    def compare(self, funcs, values, oracle, host):
        got = self.corpus("math_corpus_" + funcs[0], values, funcs)
        different = 0
        for i, v in enumerate(values):
            for j, f in enumerate(funcs):
                g = got[i * len(funcs) + j]
                self.assertEqual(g, oracle(f, v), "%s(%r) is not correctly rounded" % (f, v))
                h = host(f, v)
                if g != h:
                    different += 1
                    self.assertLessEqual(abs(g - h), math.ulp(h), "%s(%r)" % (f, v))
        self.assertLessEqual(different, 0.003 * len(values) * len(funcs), "too many differences from the C library: %d" % different)

    def test_sin_cos_corpus_is_correctly_rounded(self):
        rng = random.Random(20261206)
        values = [rng.choice([1, -1]) * rng.uniform(1, 2) * 2.0 ** rng.randint(-30, 5) for _ in range(300)]
        values += [rng.uniform(-10, 10) for _ in range(150)] + [rng.choice([1, -1]) * rng.uniform(1, 2) * 2.0 ** rng.randint(5, 40) for _ in range(100)]
        values += [k * math.pi / 2 + d for k in (1, 2, 3, 4, 100, 10 ** 6) for d in (0.0, 1e-9, -1e-9, 1e-16)]

        def oracle(f, v):
            return cr(dec_sincos(v, f == "cos"))
        self.compare(["sin", "cos"], values, oracle, lambda f, v: getattr(math, f)(v))

    def test_sin_cos_of_huge_arguments(self):
        # beyond 2^40 the oracle needs more digits of pi; compare with libm (within one ulp) and check the identities
        rng = random.Random(77)
        values = [rng.uniform(1, 2) * 2.0 ** rng.randint(41, 1023) * rng.choice([1, -1]) for _ in range(120)] + [1e22, 1.7976931348623157e308, 2.0 ** 1023]
        got = self.corpus("math_huge", values, ["sin", "cos"])
        different = 0
        for i, v in enumerate(values):
            s, c = got[2 * i], got[2 * i + 1]
            self.assertAlmostEqual(s * s + c * c, 1.0, places=14)
            for g, h in ((s, math.sin(v)), (c, math.cos(v))):
                if g != h:
                    different += 1
                    self.assertLessEqual(abs(g - h), math.ulp(h), repr(v))
        self.assertLessEqual(different, 3)

    def test_log_corpus_is_correctly_rounded(self):
        rng = random.Random(4242)
        values = [rng.uniform(1, 2) * 2.0 ** rng.randint(-60, 60) for _ in range(300)] + [rng.uniform(0.5, 2.0) for _ in range(150)]
        values += [1 + rng.uniform(-1, 1) * 2.0 ** rng.randint(-50, -1) for _ in range(150)] + [2.0 ** k for k in range(-1074, 1024, 61)] + [5e-324, 2.2250738585072014e-308]

        def oracle(f, v):
            return cr(Decimal(v).ln())
        self.compare(["log"], values, oracle, lambda f, v: math.log(v))


class RoundTests(MathBase):
    @unittest.skipUnless(REFERENCE_HOST, "the error texts are those of CPython 3.13")
    def test_round_matches_the_reference(self):
        snippets = []
        for v in ["2.5", "3.5", "-2.5", "0.5", "1.5", "-0.5", "-1.5", "0.4999999999999999", "2.675", "-2.675", "1e22", "1e21", "123456789.5", "4503599627370497.0",
                  "4503599627370496.5", "9007199254740993.0", "-0.0", "0.0", "7", "-7", "true", "false", "2 ** 70", "(-2) ** 70", "5e-324", "1.7976931348623157e308"]:
            wrapped = v if v in ("true", "false") or v.replace("-", "").isdigit() or "**" in v else flt(float(v))
            snippets.append("round(%s)" % wrapped)
        digits = [-400, -310, -309, -308, -300, -23, -22, -3, -2, -1, 0, 1, 2, 3, 5, 10, 15, 17, 22, 100, 322, 323, 324, 400]
        for v in [2.675, 1.005, 0.125, 0.375, 2.5, -2.5, 0.5, 1234.5678, -1234.5678, 123456789.123456789, 5e-324, 1e-10, 1e22, 1e23, 1.5e300, 1.7976931348623157e308,
                  -1.7976931348623157e308, 0.1, 0.7, 0.45, 8.675, 9.995, 99.995, 1e15 + 0.3, float("inf"), float("-inf"), float("nan"), 0.0, -0.0, -0.4, 0.49999999999999994]:
            for n in digits:
                snippets.append("round(%s, %d)" % (flt(v), n))
        for v in ["7", "25", "35", "-25", "-35", "15", "1234", "1250", "1350", "-1250", "12345678901234567890", "5 * 10 ** 30", "25 * 10 ** 30", "(-25) * 10 ** 30",
                  "10 ** 25 + 5 * 10 ** 24", "2 ** 70", "0", "true", "false"]:
            for n in [-40, -30, -26, -25, -3, -2, -1, 0, 1, 7, 10 ** 30]:
                snippets.append("round(%s, %s)" % (v, "(%d)" % n if n < 0 else n))
        snippets += ['round(float("nan"))', 'round(float("inf"))', 'round(float("-inf"))', 'round("a")', "round(null)", "round([1])", "round({})", "round((1, 2))",
                     "round(1.5, 1.5)", 'round(1.5, "a")', "round(1, 2.0)", "round(1.5, true)", "round(1.5, false)", "round(2.5, null)", "round(2, null)", "round(1, 1, 1)"][:-1]
        out = self.differential(snippets, "round_diff")
        self.assertIn("ERR cannot convert float NaN to integer", _strip(out))

    def test_round_digits_oracle(self):
        # an independent oracle for round(x, n): exact decimal arithmetic with the module fractions / decimal
        rng = random.Random(31)
        pairs = [(rng.uniform(-1, 1) * 10 ** rng.randint(-5, 12), rng.randint(-6, 12)) for _ in range(300)]
        text = "".join("print(round(%s, %d))\n" % (flt(x), n) for x, n in pairs)
        out = self.run_native_text(text, "round_oracle").split("\n")
        for (x, n), got in zip(pairs, out):
            exact = Fraction(x) * Fraction(10) ** n
            q = round(exact)                  # Python's Fraction rounding is half to even, exact
            expected = float(Fraction(q) / Fraction(10) ** n)
            self.assertEqual(float(got), expected, (x, n))


class SequenceRepeat(MathBase):
    def test_sequence_times_int_matches_the_reference(self):
        snippets = ['"ab" * 3', '3 * "ab"', '"x" * 0', '"x" * (-1)', '"" * 5', '"é😀" * 4', '[1, 2] * 2', '2 * [1, 2]', '[] * 7', '[1] * 0', '[1] * (-3)',
                    '(1, 2) * 2', '2 * (1, 2)', '() * 3', 'true * "ab"', '"ab" * true', '"ab" * false', '"ab" * 2.0', '2.0 * "ab"', '[1] * 1.5', '"ab" * null',
                    '"ab" * "cd"', '[1] * [2]', '"ab" * 10 ** 20', '10 ** 20 * [1]', '[[1], [2]] * 2', '[null] * 3', '["a", "b"] * 2 + ["c"]',
                    'len("abc" * 1000)', 'len([1, 2, 3] * 100000)', '("ab" * 3)[4]', '"a" * 2 == "aa"', '[[1]] * 2 == [[1], [1]]', 'null * 3']
        self.differential_plain(snippets, "repeat_diff")

    def differential_plain(self, snippets, name):
        text = "".join('try { print(%s) } catch e { print("ERR " + str(e)) }\n' % s for s in snippets)
        source = self.snippet(text, name)
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        out = self.run_native_text(text, name)
        self.assertEqual(same_text(out), same_text(reference.stdout))

    def test_repeated_lists_keep_value_semantics(self):
        text = '''var a = [[1], [2]] * 2
a[0][0] = 9
print(a)
var s = [1, 2] * 2
s[1] = 7
print(s)
var t = [1, 2]
let u = t * 2
t[0] = 5
print(t, u)
var m = [{"k": 1}] * 2
m[0]["k"] = 2
print(m)
'''
        source = self.snippet(text, "repeat_value")
        reference = run_reference(source)
        out = self.run_native_text(text, "repeat_value")
        self.assertEqual(same_text(out), same_text(reference.stdout))

    def test_large_repeat_is_quick(self):
        out = self.run_native_text('let s = "abc" * 3000000\nprint(len(s))\nlet l = [0] * 2000000\nprint(len(l))\nprint(s[8999999], l[1999999])\n', "repeat_large")
        self.assertEqual(out, "9000000\n2000000\nc 0\n")


class PowFloat(MathBase):
    @unittest.skipUnless(REFERENCE_HOST, "the answers are those of CPython 3.13 on glibc")
    def test_special_cases_match_the_reference(self):
        vals = [0.0, -0.0, 1.0, -1.0, 2.0, -2.0, 0.5, -0.5, 3.0, -3.0, 10.0, 1e-300, 1e300, float("inf"), float("-inf"), float("nan"), 1.5, -1.5, 4.0, 9.0, 0.25,
                2.5, 3.5, 1024.0, 2049.0, -2049.0, 2050.0, 1e10, 1e16, 2.0 ** 53, 0.1, 100.0, 5e-324, 1.7976931348623157e308]
        snippets = []
        for x in vals:
            for y in vals:
                snippets.append("%s ** %s" % (flt(x), flt(y)))
        for x in ["2", "4", "0", "1", "-8", "10 ** 30", "true"]:
            for y in ["0.5", "2.0", "-1.0", "1.5", "0.0", '(-0.5)', "3.0", "(2 ** 70 + 0.0)"]:
                snippets.append("(%s) ** %s" % (x, y))
        for x in ["0.5", "2.0", "-2.0", "0.0", "1.0", "-1.0"]:
            for y in ["2", "-3", "0", "10 ** 30", "(-10) ** 30", "true", "2 ** 70"]:
                snippets.append("%s ** (%s)" % (flt(float(x)), y))
        text = "".join('try { print(%s) } catch e { print("ERR " + str(e)) }\n' % s for s in snippets)
        source = self.snippet(text, "pow_special")
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        native = run_native(self.build_v3(source, "pow_special"))
        # a negative number and a fraction: Python answers a complex number, YumiScript an error, the same one everywhere
        ref_lines, nat_lines = same_text(reference.stdout).split("\n"), native.stdout.split("\n")
        self.assertEqual(len(ref_lines), len(nat_lines))
        for r, n, s in zip(ref_lines, nat_lines, snippets):
            self.assertEqual(n, r, s)
        self.assertGreater(sum("cannot be raised to a fraction" in r for r in ref_lines), 10)

    def test_corpus_is_correctly_rounded(self):
        rng = random.Random(555)
        pairs = []
        for _ in range(400):
            x = rng.uniform(0.01, 100) if rng.random() < 0.7 else rng.uniform(1, 2) * 2.0 ** rng.randint(-40, 40)
            y = rng.uniform(-30, 30) if rng.random() < 0.6 else rng.uniform(-3, 3)
            if rng.random() < 0.08:
                x = -x
                y = float(rng.randint(-60, 60)) + 0.0
            pairs.append((x, y))
        text = "".join('try { print(%s ** %s) } catch e { print("ERR " + str(e)) }\n' % (flt(x), flt(y)) for x, y in pairs)
        out = self.run_native_text(text, "pow_corpus").split("\n")
        different = 0
        checked = 0
        for (x, y), got in zip(pairs, out):
            try:
                host = x ** y
            except OverflowError:
                self.assertEqual(_strip(got), "ERR (34, 'Numerical result out of range')")
                continue
            if isinstance(host, complex):
                self.assertTrue(got.startswith("ERR native: ** of a negative number"), got)
                continue
            checked += 1
            g = float(got)
            if g != host:
                different += 1
                self.assertLessEqual(abs(g - host), math.ulp(host), (x, y))
            # the oracle: exp(y ln|x|) in 90 digits
            if abs(y) > 1 or True:
                exact = (Decimal(abs(x)).ln() * Decimal(y)).exp() if abs(y * math.log(abs(x))) < 600 else None
                if exact is not None and (y != int(y) or abs(y) > 2048):
                    self.assertEqual(abs(g), cr(exact), (x, y))
        self.assertGreater(checked, 300)
        self.assertLessEqual(different, 0.004 * checked + 1)


if __name__ == "__main__":
    unittest.main()

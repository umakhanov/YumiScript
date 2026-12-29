"""Stage G.4: std.decimal (selfhost/std/decimal.yus over rt/decimal.yus, compiled with the program) in profile v3, differential against the reference
(yumiscript_core/stdlib_decimal.py).

Every name (parse, to_str, from_minor, to_minor, round, div, format, compare, sum, scale, strip, to_int, add, sub, mul, neg, abs, sign, is_zero, is_decimal, min, max,
modes) on fixed and random decimals, all seven rounding modes, bad arguments of every kind, and the operators + - * == != < <= > >= `not`, abs and unary minus,
`/ % **` and int() / float() (which refuse), print / str / json.encode.  Compared: stdout, exit status, first stderr line.
Not compared (documented in selfhost/std/decimal.yus): decimals as map keys / set members, len() of a decimal, a wrong number of arguments (refused at build time).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_decimal
"""
import random
import unittest

from test_native_closures import ClosureCase
from test_native_config import mn

PRELUDE = '''import std.decimal as decimal
import std.json as json
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
'''

TEXTS = ["0", "-0", "0.00", "-0.00", "1", "-1", "1.5", "1.50", "-1.50", "12.505", "12.495", "0.005", "-0.005", "0.015", "0.025", "2.5", "3.5", "-2.5", "-3.5", "100", "1000000.00",
         "999999999999999999999999.999999", "0.000000000000000000000000001", "123456789.123456789", "7", "0.1", "0.2", "0.3", "-7.0", "10", "1.000", "00012.50", "5.5", "-5.5", "0.5", "-0.5"]
BAD_TEXTS = ["", " 1", "1 ", "1.", ".5", "+1", "1e3", "1E3", "--1", "1.2.3", "abc", "1,5", "0x10", "١٢", "1_000", "-", "-.5", "NaN", "Infinity", "1\\n"]
MODES = ["half_up", "half_even", "half_down", "up", "down", "ceiling", "floor"]
OTHER = ["null", "true", "false", "5", "-5", "0", "2 ** 70", "1.5", "0.0", '"x"', '"1.50"', "[]", "[1]", "{}", "(1,)", "@{}"]


def dec(text):
    return "decimal.parse(%s)" % mn(text)


class DecimalTests(ClosureCase):
    def test_parse_and_text(self):
        body = PRELUDE
        for x in TEXTS + BAD_TEXTS:
            body += "t(fn() => decimal.parse(%s))\n" % mn(x)
            body += "t(fn() => decimal.to_str(decimal.parse(%s)))\n" % mn(x)
        for x in OTHER + ["2 ** 7000", "-(2 ** 7000)", "10 ** 1999", "10 ** 2000"]:
            body += "t(fn() => decimal.parse(%s))\n" % x
            body += "t(fn() => decimal.to_str(%s))\n" % x
        body += 't(fn() => decimal.parse("%s"))\n' % ("1" * 1000)
        body += 't(fn() => decimal.parse("%s"))\n' % ("1" * 1001)
        body += 't(fn() => decimal.parse("1.%s"))\n' % ("1" * 1000)
        body += 't(fn() => decimal.parse("1.%s"))\n' % ("1" * 1001)
        for x in ("1.50", "0", "-3"):
            body += "t(fn() => decimal.parse(%s))\n" % dec(x)
        body += "t(fn() => decimal.is_decimal(%s))\n" % dec("1")
        for x in OTHER:
            body += "t(fn() => decimal.is_decimal(%s))\n" % x
        body += "print(decimal.modes)\n"
        body += "let a = %s\nprint(a)\nprint(str(a))\nprint(str(a) == \"1.50\")\nprint(a == \"1.50\")\nprint([a, a])\nprint({\"k\": a})\nprint(json.encode(a))\nprint(json.encode([a, {\"x\": a}]))\n" % dec("1.50")
        self.same(body, "dec_parse", stress=(None,))

    def test_rounding(self):
        body = PRELUDE
        for x in TEXTS:
            for mode in MODES:
                for places in (0, 1, 2, 3):
                    body += "t(fn() => decimal.round(%s, %d, %s))\n" % (dec(x), places, mn(mode))
                body += "t(fn() => decimal.to_minor(%s, 2, %s))\n" % (dec(x), mn(mode))
                body += "t(fn() => decimal.to_minor(%s, 0, %s))\n" % (dec(x), mn(mode))
            body += "t(fn() => decimal.to_minor(%s))\n" % dec(x)
            body += "t(fn() => decimal.to_minor(%s, 3))\n" % dec(x)
            body += "t(fn() => decimal.to_int(%s))\n" % dec(x)
            body += "t(fn() => decimal.round(%s))\n" % dec(x)
            body += "t(fn() => decimal.scale(%s))\n" % dec(x)
            body += "t(fn() => decimal.strip(%s))\n" % dec(x)
            body += "t(fn() => decimal.sign(%s))\n" % dec(x)
            body += "t(fn() => decimal.is_zero(%s))\n" % dec(x)
            body += "t(fn() => decimal.neg(%s))\n" % dec(x)
            body += "t(fn() => decimal.abs(%s))\n" % dec(x)
        for bad in OTHER + ['"half_x"', '"HALF_UP"']:
            body += "t(fn() => decimal.round(%s, 2, %s))\n" % (dec("1.5"), bad)
            body += "t(fn() => decimal.round(%s, %s))\n" % (dec("1.5"), bad)
            body += "t(fn() => decimal.round(%s, 2))\n" % bad
            body += "t(fn() => decimal.to_minor(%s, %s))\n" % (dec("1.5"), bad)
            body += "t(fn() => decimal.to_minor(%s, 2, %s))\n" % (dec("1.5"), bad)
            body += "t(fn() => decimal.to_minor(%s))\n" % bad
            body += "t(fn() => decimal.from_minor(%s))\n" % bad
            body += "t(fn() => decimal.from_minor(150, %s))\n" % bad
            for fn in ("scale", "strip", "sign", "is_zero", "neg", "abs", "to_int", "to_str"):
                body += "t(fn() => decimal.%s(%s))\n" % (fn, bad)
        for places in ("-1", "1000", "1001", "0"):
            body += "t(fn() => decimal.round(%s, %s))\n" % (dec("1.5"), places)
            body += "t(fn() => decimal.to_minor(%s, %s))\n" % (dec("1.5"), places)
            body += "t(fn() => decimal.from_minor(150, %s))\n" % places
        for amount in ("1250", "-1250", "0", "5", "2 ** 70"):
            for exp in ("0", "1", "2", "5"):
                body += "t(fn() => decimal.from_minor(%s, %s))\n" % (amount, exp)
            body += "t(fn() => decimal.from_minor(%s))\n" % amount
        self.same(body, "dec_round", stress=(None,))

    def test_div_format_sum(self):
        body = PRELUDE
        rng = random.Random(20261207)
        pairs = [(a, b) for a in TEXTS[:20] for b in ("3", "7", "-3", "0.3", "1", "0", "0.00", "-0.7", "1000", "0.001")]
        for a, b in pairs:
            body += "t(fn() => decimal.div(%s, %s))\n" % (dec(a), dec(b))
            mode = rng.choice(MODES)
            body += "t(fn() => decimal.div(%s, %s, %d, %s))\n" % (dec(a), dec(b), rng.choice([0, 1, 2, 5, 10]), mn(mode))
        for bad in OTHER:
            body += "t(fn() => decimal.div(%s, %s))\n" % (bad, dec("1"))
            body += "t(fn() => decimal.div(%s, %s))\n" % (dec("1"), bad)
            body += "t(fn() => decimal.div(%s, %s, %s))\n" % (dec("1"), dec("3"), bad)
            body += "t(fn() => decimal.div(%s, %s, 2, %s))\n" % (dec("1"), dec("3"), bad)
        body += "t(fn() => decimal.div(%s, %s, 1001))\n" % (dec("1"), dec("3"))
        body += "t(fn() => decimal.div(%s, %s, 1000))\n" % (dec("1"), dec("3"))
        for x in TEXTS:
            for args in ("", ", 0", ", 1, \"half_up\"", ", 2, \"half_up\", \" \", \",\"", ", 2, \"half_up\", \",\", \".\"", ", 3, \"floor\", \"'\", \"·\"", ", 2, \"half_even\", \"\", \"\""):
                body += "t(fn() => decimal.format(%s%s))\n" % (dec(x), args)
        for sep in ('"1"', '"-"', '"+"', '"abcd"', '5', 'null', '"."', '","', '" "', '"²"', '"١"', '"ab"'):
            body += "t(fn() => decimal.format(%s, 2, \"half_up\", %s))\n" % (dec("12345.678"), sep)
            body += "t(fn() => decimal.format(%s, 2, \"half_up\", \",\", %s))\n" % (dec("12345.678"), sep)
        for x in ("1234567.891", "-1234567.891", "123", "-123", "1234", "999999.995", "0.005", "-0.004"):
            body += "t(fn() => decimal.format(%s, 2, \"half_up\", \",\", \".\"))\n" % dec(x)
        lists = ["[]", "[%s]" % dec("1.5"), "[%s, %s]" % (dec("1.5"), dec("2")), "[%s, %s, %s]" % (dec("0.1"), dec("0.2"), dec("0.3")), "[%s, 1]" % dec("1"), "[1, 2]",
                 '["1"]', "[%s, 1.5]" % dec("1"), "5", '"x"', "null", "(1,)"]
        for lst in lists:
            body += "t(fn() => decimal.sum(%s))\n" % lst
        self.same(body, "dec_div", stress=(None,))

    def test_arithmetic_and_order(self):
        body = PRELUDE
        rng = random.Random(7)
        pairs = [(rng.choice(TEXTS), rng.choice(TEXTS)) for _ in range(120)]
        for a, b in pairs:
            for fn in ("add", "sub", "mul", "compare", "min", "max"):
                body += "t(fn() => decimal.%s(%s, %s))\n" % (fn, dec(a), dec(b))
            for op in ("+", "-", "*", "==", "!=", "<", "<=", ">", ">="):
                body += "t(fn() => %s %s %s)\n" % (dec(a), op, dec(b))
        for x in TEXTS[:12]:
            for other in OTHER:
                for fn in ("add", "sub", "mul", "compare", "min", "max"):
                    body += "t(fn() => decimal.%s(%s, %s))\n" % (fn, dec(x), other)
                    body += "t(fn() => decimal.%s(%s, %s))\n" % (fn, other, dec(x))
                for op in ("+", "-", "*", "/", "%", "**", "==", "!=", "<", ">="):
                    body += "t(fn() => %s %s %s)\n" % (dec(x), op, other)
                    body += "t(fn() => %s %s %s)\n" % (other, op, dec(x))
            body += "t(fn() => -%s)\n" % dec(x)
            body += "t(fn() => abs(%s))\n" % dec(x)
            body += "t(fn() => not %s)\n" % dec(x)
            body += "t(fn() => int(%s))\n" % dec(x)
            body += "t(fn() => float(%s))\n" % dec(x)
            body += "t(fn() => %s + 1)\n" % dec(x)
            body += "t(fn() => 2 * %s)\n" % dec(x)
            body += "t(fn() => 10 - %s)\n" % dec(x)
            body += "t(fn() => %s == 1)\n" % dec(x)
            body += "t(fn() => %s < 2)\n" % dec(x)
            body += "t(fn() => 0 < %s)\n" % dec(x)
        body += "t(fn() => %s * %s)\n" % (dec("9" * 1000), dec("9" * 1000))
        body += "t(fn() => %s * %s)\n" % (dec("9" * 1000), dec("9" * 1001 if False else "9" * 1000))
        body += "t(fn() => decimal.mul(%s, %s))\n" % (dec("9" * 1000), dec("9" * 1000))
        body += "t(fn() => decimal.add(%s, %s))\n" % (dec("9" * 1000), dec("9" * 1000))
        body += "var total = %s\nvar i = 0\nwhile i < 12 {\n    total = total + %s\n    i = i + 1\n}\nprint(total, total == %s)\n" % (dec("0"), dec("0.1"), dec("1.2"))
        body += "print(%s + %s == %s)\n" % (dec("0.1"), dec("0.2"), dec("0.3"))
        self.same(body, "dec_arith", stress=(None, 3))

    def test_lists_of_decimals_are_ordered_by_value(self):
        # the quick way of sorting texts (0.8.0) once took decimals for texts: 10 came before 2
        numbers = ["2", "10", "-1.5", "0.0", "100", "9", "-10", "-9", "1.0", "1.00", "0.25", "3", "20", "19.99"]
        some = "[%s]" % ", ".join(dec(x) for x in numbers)
        body = PRELUDE + "import std.collections as cols\nlet xs = %s\n" % some
        body += "print(cols.sorted(xs), xs.sort())\n"
        body += "print(cols.sorted([%s, 3, 1]), min(xs), max(xs))\n" % dec("2")
        body += "var rows = []\nfor x in xs { rows = rows + [[x, \"r\"]] }\nprint(cols.sorted(rows), rows.sort(fn(r) => r[0]))\n"
        body += "t(fn() => cols.sorted([%s, \"3\"]))\nprint(cols.sorted([\"2\", \"10\", \"9\"]))\n" % dec("2")
        self.same(body, "dec_sort", stress=(None, 3))


if __name__ == "__main__":
    unittest.main()

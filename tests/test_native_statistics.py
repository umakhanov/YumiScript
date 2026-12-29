"""Stage G.4: std.statistics (selfhost/std/statistics.yus, compiled with the program) in profile v3, differential against the reference (Python statistics).

Compared: stdout, exit status, first stderr line.  Not compared: a wrong number of arguments (the native compiler refuses it at build time, the reference at run
time), non-finite floats (nan, inf: the native module raises an error), the optional mean argument of variance / stdev.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_statistics
"""
import random
import unittest

from test_native_closures import ClosureCase

PRELUDE = '''import std.statistics as st
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
'''


def plain(x):
    """a float as a literal without an exponent (the language has none)"""
    return "%.9f" % x


def literal(rng):
    kind = rng.random()
    if kind < 0.45:
        return str(rng.randint(-50, 200))
    if kind < 0.55:
        return str(rng.choice([2 ** 70, -(10 ** 25), 10 ** 30 + 1, 3 ** 50]))
    if kind < 0.60:
        return rng.choice(["true", "false"])
    return plain(rng.choice([0.1, 0.2, 0.3, 1.5, 2.25, -7.125, 1000000.5, 3.14159, 0.00001 * rng.randint(1, 9), rng.random() * 1000, rng.random() / 1000]))


class StatisticsTests(ClosureCase):
    def test_fixed_cases(self):
        lists = ["[1, 2, 3, 4]", "[1, 2]", "[1.5, 2.5]", "[]", "[1]", "[2, 2]", "[true, 2]", '["a", "b"]', "5", '"abc"', "null", "[1, null]",
                 "(1, 2, 3)", "[10 ** 30, 1]", "[3, 1, 2]", "[4, 1, 2, 3]", "[1.5, 2]", '["b", "a"]', '[1, "a"]', '["b", "a", "c"]',
                 "[1, 2, 3, 4]", "[1.5, 2.5, 4]", "[2, 2, 2]", "[2, 4, 4, 4, 5, 5, 7, 9]", "[0.1, 0.2, 0.3]", "[1, 2.5]", "[-1, 1]", "[1, 2, 3, 4, 5, 6.5]",
                 "[10, 20, 30]", "[2 ** 70, 2 ** 70 + 2]", "[1.0, 1.0]", "[0.0, 0.0]", "[1.0, 2.0, 3.0]", "[[1], [2]]", "[{}, {}]", "[1, [2]]",
                 "[1000000.5, 1000000.25, 1000000.125]", "[3.0000000000000004, 3.0]"]
        body = PRELUDE
        for item in lists:
            for fn in ("mean", "median", "variance", "stdev"):
                body += "t(fn() => st.%s(%s))\n" % (fn, item)
        self.same(body, "stat_fixed", stress=(None,))

    def test_random_data(self):
        rng = random.Random(20261207)
        body = PRELUDE
        for _ in range(120):
            n = rng.randint(0, 9)
            kind = rng.choice(["int", "float", "mixed", "any"])
            items = []
            for _ in range(n):
                if kind == "int":
                    items.append(str(rng.randint(-1000, 1000)))
                elif kind == "float":
                    items.append(plain(round(rng.uniform(-100, 100), rng.randint(0, 6))))
                elif kind == "mixed":
                    items.append(str(rng.randint(-9, 9)) if rng.random() < 0.5 else plain(rng.uniform(-9, 9)))
                else:
                    items.append(literal(rng))
            data = "[" + ", ".join(items) + "]"
            for fn in ("mean", "median", "variance", "stdev"):
                body += "t(fn() => st.%s(%s))\n" % (fn, data)
        self.same(body, "stat_random", stress=(None,))


if __name__ == "__main__":
    unittest.main()

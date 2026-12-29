"""Long programs: the time of the compiler grows with the size of a program (scripts/dev/growth.py, a few of its forms), a long list or map of literals is made from one text
(rt_table in selfhost/native/rt/num.yus), and sum gives back what the additions of floats round away, as the reference and Python 3.13 do.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_long_programs
"""
import math
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = os.environ.get("YUMIC", str(ROOT / "bootstrap/yumic-seed"))
FORMS = ["numbers", "texts", "mixed numbers", "html", "comparisons", "else if", "match", "a list of maps", "calls with calls", "blocks in blocks"]

VALUES = ["0", "1", "-1", "7", str(2 ** 61), str(-2 ** 62), str(2 ** 62 - 1), str(10 ** 17), str(-10 ** 17), str(10 ** 18 - 1), "0.0", "-0.0", "0.1", "-2.5", "123456789.125",
          "1000000000000000000000.0", "0.000001", '""', '"a"', '"line\\n"', '"say \\"hi\\""', '"\\\\"', '"слово"', '"\U0001f600"', '"\\t;:#1"', '"[3:"', '"%s"' % ("x" * 200),
          "true", "false", "null", "[]", "{}"]


def literal(rng, depth=0):
    kind = rng.randrange(12 if depth < 4 else 8)
    if kind < 7:
        return rng.choice(VALUES)
    if kind == 7:
        return '"word %d"' % rng.randrange(300)
    if kind < 10:
        return "[" + ", ".join(literal(rng, depth + 1) for _ in range(rng.randrange(6))) + "]"
    keys = ['"k%d"' % rng.randrange(6), str(rng.randrange(5)), "true", "1.5"]
    return "{" + ", ".join(rng.choice(keys) + ": " + literal(rng, depth + 1) for _ in range(rng.randrange(6))) + "}"


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="long_programs_")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def output(self, program):
        source, built = self.folder / "p.yus", self.folder / "p"
        source.write_text(program, encoding="utf-8")
        made = subprocess.run([SEED, "build", source, "-o", built, "--profile=v3"], capture_output=True, text=True, timeout=300)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        ran = subprocess.run([built], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return ran.stdout


class GrowthTests(unittest.TestCase):
    def test_time_grows_with_the_size(self):
        done = subprocess.run([sys.executable, ROOT / "scripts/dev/growth.py", "--compiler", SEED, "--seconds", "0.2", "--limit", "3", "--times", "2", *FORMS], capture_output=True, text=True, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class TableTests(Case):
    def test_a_table_is_the_same_value(self):
        """the parts of `parts` are short lists, made by instructions; `whole` is the same items in one list"""
        rng = random.Random(20261226)
        items = [literal(rng) for _ in range(3000)]
        parts = ["[" + ", ".join(items[i:i + 100]) + "]" for i in range(0, len(items), 100)]
        program = "let whole = [\n" + ",\n".join(items) + "\n]\nvar parts = []\n" + "".join("for x in %s { parts.add(x) }\n" % p for p in parts)
        program += "print(len(whole), whole == parts, str(whole) == str(parts))\n"
        self.assertEqual(self.output(program), "3000 true true\n")

    def test_every_time_a_new_one(self):
        words = ", ".join('"w%d"' % (i % 7) for i in range(2500))
        program = "fn f() { return [%s] }\nvar a = f()\na[0] = 7\na.add(1)\nlet b = f()\nprint(a[0], b[0], len(a), len(b))\nvar s = b[1]\ns += \"!\"\nprint(s, b[1], b[8], f()[1])\n" % words
        self.assertEqual(self.output(program), "7 w0 2501 2500\nw1! w1 w1 w1\n")

    def test_whole_numbers_become_floats(self):
        """a written list goes where floats are asked for (YEP-0027)"""
        rows = ", ".join("[%d, %d.5]" % (i, i) for i in range(1500))
        program = "fn f(xs: list[list[float]]) { return xs[3] }\nprint(f([%s]))\nlet ys: list[float] = [%s]\nprint(ys[5], sum(ys))\n" % (rows, ", ".join(map(str, range(2500))))
        self.assertEqual(self.output(program), "[3.0, 3.5]\n5.0 3123750.0\n")

    def test_a_map(self):
        pairs = ", ".join('"k%d": %d' % (i % 2000, i) for i in range(2500))
        self.assertEqual(self.output("let m = {%s}\nprint(len(m), m[\"k0\"], m[\"k1999\"])\n" % pairs), "2000 2000 1999\n")

    def test_a_text_with_the_byte_that_ends_texts(self):
        self.assertEqual(self.output("let a = [%s\"a\\u0001b\"]\nprint(len(a[2500]), a[0])\n" % ("1, " * 2500)), "3 1\n")


def corrected(values):
    """what the reference does, written out: whole numbers exactly, then floats with the correction of Neumaier (a whole number of at most 64 bits is added without it), then `+`"""
    total, i = 0, 0
    small = lambda v: isinstance(v, int) and -2 ** 63 <= v < 2 ** 63
    while i < len(values):
        v = values[i]
        i += 1
        whole = small(v) and small(total)
        total = total + v
        if not whole or not small(total):
            break
    if isinstance(total, float):
        rest = 0.0
        while i < len(values) and (isinstance(values[i], float) or small(values[i])):
            x = float(values[i])
            now = total + x
            if isinstance(values[i], float):
                rest += (total - now) + x if abs(total) >= abs(x) else (x - now) + total
            total = now
            i += 1
        if rest and math.isfinite(rest):
            total += rest
    for v in values[i:]:
        total = total + v
    return total


def written(value):
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return 'float("%r")' % value
    return str(value)


class SumTests(Case):
    def cases(self):
        rng = random.Random(7)
        floats = [0.1, 0.2, 0.3, 1e16, -1e16, 1.0, -0.0, 0.0, 1e308, -1e308, 5e-324, 1e100, -1e100, math.inf]
        wholes = [1, -7, 1000, True, False, 2 ** 62, 2 ** 63 - 1, -2 ** 63, 2 ** 63, -2 ** 70]
        out = [[0.1] * 10, [1e100, 1.0, -1e100], [], [1], [True, 2], [0.5, 1], [1, 0.5], [2 ** 70, 0.1, 0.2, 0.3], [-0.0], [-0.0, -0.0]]
        for _ in range(250):
            source = floats if rng.random() < 0.4 else floats + wholes
            out.append([rng.choice(source) if rng.random() < 0.7 else rng.uniform(-1e6, 1e6) for _ in range(rng.randrange(9))])
        return out

    def program(self, cases):
        text = ""
        for i, values in enumerate(cases):
            text += "var a%d = []\nfor x in [%s] { a%d.add(x) }\nprint(sum([%s]), sum(a%d))\n" % (i, ", ".join(map(written, values)), i, ", ".join(map(written, values)), i)
        return text

    def want(self, cases):
        return "".join("%s %s\n" % ((str(corrected(v)),) * 2) for v in cases)

    def test_the_model_is_the_sum_of_python(self):
        if sys.version_info < (3, 13):
            self.skipTest("the sum of this Python has no correction or another one")
        for values in self.cases():
            self.assertEqual(str(corrected(values)), str(sum(values)), values)

    def test_a_built_program(self):
        cases = self.cases()
        self.assertEqual(self.output(self.program(cases)), self.want(cases))

    def test_the_machine(self):
        cases = self.cases()
        machine, source, code = self.folder / "vm", self.folder / "s.yus", self.folder / "s.ybc"
        source.write_text(self.program(cases))
        for command in ([SEED, "build", ROOT / "selfhost/vm/yumiscript_vm.yus", "-o", machine, "--profile=v3"], [SEED, "compile", source, "-o", code]):
            made = subprocess.run(command, capture_output=True, text=True, timeout=300)
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        ran = subprocess.run([machine, code], capture_output=True, text=True, timeout=120)
        self.assertEqual((ran.returncode, ran.stdout), (0, self.want(cases)), ran.stderr)


if __name__ == "__main__":
    unittest.main()

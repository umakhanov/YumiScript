"""Locals in registers, calls with an expanded usual case, constant divisors (selfhost/native/codegen.yus): generated programs print the same in the
reference and as native programs, also when the collector runs at every allocation.

Run:  cd tests && python3 -m unittest test_native_registers      (YUMI_REGISTER_SEEDS=N: more generated programs)
"""
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
STRESS = {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}


class Writer:
    """One random program: functions with many locals, nested loops, small and big ints, floats, texts and lists, calls with 0 to 8 arguments."""

    def __init__(self, seed):
        self.r = random.Random(seed)
        self.lines = []
        self.functions = []
        self.temp = 0
        self.depth = 0
        self.calls = 0

    def number(self, names, depth=0):
        r = self.r
        k = r.randrange(11 if depth < 3 else 3)
        if k == 0 or not names:
            return str(r.choice([0, 1, 2, 3, 7, 10, 31, 1000, 65536, 2147483647, 4611686018427387903, 9223372036854775807, -1, -5, -4611686018427387904]))
        if k < 4:
            return r.choice(names)
        if k == 4:
            return "(%s %% %d)" % (self.number(names, depth + 1), r.choice([1, 2, 3, 5, 7, 8, 10, 60, 64, 127, 641, 1000, 4096, 1000003, 1000000007, 2147483647, 2147483648, 4294967291, 998244353998]))
        if k == 5:
            return "(%s %% (1 + %s * %s))" % (self.number(names, depth + 1), names[0], names[0])
        if k == 6 and self.functions and self.calls < 3 and self.depth == 0:
            self.calls += 1
            name, count = r.choice(self.functions)
            return "%s(%s)" % (name, ", ".join(self.number(names, 3) for _ in range(count)))
        if k == 7:
            return "len(xs)"
        if k == 8:
            return "xs[%s %% len(xs)]" % self.number(names, depth + 1)
        return "(%s %s %s)" % (self.number(names, depth + 1), r.choice("++-*"), self.number(names, depth + 1))

    def statements(self, names, indent, depth):
        r = self.r
        pad = "    " * indent
        before, self.depth = self.depth, depth
        for _ in range(r.randrange(2, 6)):
            k = r.randrange(12)
            if k < 4:
                self.lines.append("%s%s = %s %% 1000000000000000000007" % (pad, r.choice([n for n in names if n[0] != "i"]), self.number(names)))
            elif k == 4:
                self.lines.append("%sxs[%s %% len(xs)] = %s" % (pad, self.number(names, 2), self.number(names, 2)))
            elif k == 5:
                self.lines.append("%sif len(xs) < 40 { xs = xs + [%s] }" % (pad, self.number(names, 2)))
            elif k == 6:
                self.lines.append("%sf = f * 0.5 + %s / 3" % (pad, self.number(names, 3)))
            elif k == 7:
                self.lines.append("%sif len(t) < 60 { t = t + chr(97 + %s %% 26) }" % (pad, self.number(names, 2)))
            elif k == 8:
                self.lines.append("%sif %s %s %s {" % (pad, self.number(names, 2), r.choice(["<", "<=", ">", ">=", "==", "!="]), self.number(names, 2)))
                self.statements(names, indent + 1, depth + 1)
                self.lines.append(pad + "} else {")
                self.statements(names, indent + 1, depth + 1)
                self.lines.append(pad + "}")
            elif k == 9 and depth < 3:
                self.temp += 1
                i = "i%d" % self.temp
                self.lines.append("%svar %s = 0" % (pad, i))
                self.lines.append("%swhile %s < %d {" % (pad, i, r.randrange(1, 6)))
                self.lines.append("%s    %s = %s + 1" % (pad, i, i))
                if r.randrange(3) == 0:
                    self.lines.append("%s    if %s %% 3 == 1 { continue }" % (pad, r.choice(names)))
                if r.randrange(4) == 0:
                    self.lines.append("%s    if %s %% 7 == 1 { break }" % (pad, r.choice(names)))
                self.statements(names + [i], indent + 1, depth + 1)
                self.lines.append(pad + "}")
            elif k == 10 and depth < 3:
                self.temp += 1
                v = "v%d" % self.temp
                self.lines.append("%sfor %s in xs[:4] {" % (pad, v))
                self.statements(names, indent + 1, depth + 1)
                self.lines.append("%s    %s = %s + %s" % (pad, names[-1] if not names[-1].startswith("i") else names[0], names[0], v))
                self.lines.append(pad + "}")
            elif k == 11 and depth < 2 and r.randrange(3) == 0:
                self.lines.append(pad + "try {")
                self.statements(names, indent + 1, depth + 1)
                self.lines.append('%s    if %s %% 2 == 0 { throw "odd" }' % (pad, r.choice(names)))
                self.lines.append("%s} catch e { %s = %s + 1 }" % (pad, names[0], names[0]))
            self.depth = depth
        self.depth = before

    def program(self):
        r = self.r
        for n in range(4):
            self.calls = 0
            count = [0, 2, 3, 8][n] if r.randrange(2) else r.randrange(1, 9)
            params = ["p%d" % k for k in range(count)]
            names = ["a%d" % k for k in range(r.randrange(2, 12))]
            self.lines.append("fn work%d(%s) {" % (n, ", ".join(params)))
            for k, name in enumerate(names):
                self.lines.append("    var %s = %s" % (name, params[k] if k < count else str(r.randrange(-50, 5000))))
            self.lines += ["    var xs = [3, %d, 5]" % r.randrange(100), '    var t = ""', "    var f = 1.5"]
            self.statements(names, 1, 0)
            self.lines.append("    print(%s, xs, t, f)" % ", ".join(names))
            self.lines.append("    return (%s) %% 1000003" % " + ".join(names))
            self.lines.append("}")
            self.functions.append(("work%d" % n, count))
        for name, count in self.functions:
            for _ in range(2):
                self.lines.append("print(%s(%s))" % (name, ", ".join(str(r.randrange(-1000, 100000)) for _ in range(count))))
        return "\n".join(self.lines) + "\n"


class Generated(unittest.TestCase):
    maxDiff = 2000

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def native(self, text, name="p", flags=()):
        src, exe = Path(self.dir.name) / (name + ".yus"), Path(self.dir.name) / name
        src.write_text(text)
        r = subprocess.run([YUMIC, "build", str(src), "-o", str(exe), "--profile=v3", *flags], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr + text)
        return exe

    def run_it(self, command, env=None):
        r = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=120, env=dict(os.environ, **(env or {})))
        # the place in front of an error is written with the path that was given; only the reference shows the line of the program
        said = [line for line in r.stderr.splitlines() if not line.startswith("  ") or re.match(r"  \w+ called at |  \.\.\. ", line)]
        return r.returncode, r.stdout, re.sub(r"\S*/", "", "\n".join(said))

    def same(self, text, name="p"):
        exe = self.native(text, name)
        want = self.run_it([sys.executable, ROOT / "yumiscript.py", "run", str(exe) + ".yus"])
        for env in ({}, STRESS):
            self.assertEqual(self.run_it([exe], env), want, "\n%s\n%s" % (env, text))
        return want

    def test_generated_programs(self):
        for seed in range(int(os.environ.get("YUMI_REGISTER_SEEDS", "12"))):
            with self.subTest(seed=seed):
                self.same(Writer(seed).program(), "g%d" % seed)

    def test_remainder_by_every_kind_of_constant(self):
        divisors = [1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 16, 25, 60, 100, 127, 128, 129, 641, 1000, 1023, 1024, 1025, 65535, 65537, 1000003, 2 ** 30 - 1, 2 ** 30, 2 ** 30 + 1,
                    2 ** 31 - 1, 2 ** 31, 2 ** 31 + 1, 10 ** 9 + 7, 2 ** 32 - 1, 2 ** 32 + 1, 10 ** 12 + 39, 2 ** 61 - 1, 2 ** 61 + 1, 2 ** 62 - 1, -1, -3, -8, -1000]
        values = [0, 1, 2, 3, 5, 6, 7, 63, 64, 999, 2 ** 31 - 1, 2 ** 31, 2 ** 32, 10 ** 18, 2 ** 61, 2 ** 62 - 2, 2 ** 62 - 1, 2 ** 62, 2 ** 63 - 1, 2 ** 64 + 5, -1, -2, -7, -(2 ** 62), -(2 ** 70)]
        r = random.Random(5)
        values += [r.randrange(2 ** 62) for _ in range(40)] + [d * k + e for d in divisors[4:30:5] for k in (1, 77, 10 ** 6) for e in (-1, 0, 1)]
        body = "".join("    out = out + [v %% %d]\n" % d for d in divisors)
        text = "fn all(v) {\n    var out = []\n%s    return out\n}\nfor v in [%s] { print(v, all(v)) }\n" % (body, ", ".join(map(str, values)))
        rc, out, err = self.run_it([self.native(text)])
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out, "".join("%d %s\n" % (v, [v % d for d in divisors]) for v in values))

    def test_more_locals_than_registers_and_eight_arguments(self):
        names = ["n%d" % k for k in range(30)]
        text = "fn eight(a, b, c, d, e, f, g, h) { return a - b * 2 + c * 3 - d * 4 + e * 5 - f * 6 + g * 7 - h * 8 }\nfn turned(a, b, c, d, e, f) { return eight(f, e, d, c, b, a, b, a) }\n"
        text += "fn work() {\n" + "".join("    var %s = %d\n" % (n, k * k) for k, n in enumerate(names)) + "    var i = 0\n    while i < 50 {\n"
        text += "".join("        %s = (%s + eight(%s) + turned(%s)) %% 1000003\n" % (n, n, ", ".join(names[(k + j) % 30] for j in range(8)), ", ".join(names[(k * 7 + j) % 30] for j in range(6)))
                        for k, n in enumerate(names))
        self.same(text + "        i = i + 1\n    }\n    print(%s)\n}\nwork()\n" % ", ".join(names))

    def test_an_error_in_the_unusual_case_names_its_line(self):
        for line, words in (("s = s + xs[i]", "out of range"), ("s = s % (i - 3)", "zero"), ("xs[i] = 1", "out of range"), ('s = s + names[i - 2]', "")):
            text = 'fn go() {\n    let names = [1, "two"]\n    var xs = [1, 2, 3]\n    var s = 1\n    var i = 0\n    while i < 9 {\n        i = i + 1\n        if i > 1 {\n            %s\n        }\n    }\n    return s\n}\nprint(go())\n' % line
            with self.subTest(line=line):
                rc, out, err = self.same(text)
                self.assertEqual((rc, out), (1, ""))
                self.assertIn(":9:", err)
                self.assertIn(words, err)

    def test_a_list_grows_by_one_item_without_a_list_for_the_item(self):
        text = """fn grow(n) {
    var xs = []
    let before = native_mem_stats()["alloc_count"]
    var i = 0
    while i < n {
        xs = xs + [i]
        i = i + 1
    }
    return [len(xs), xs[n - 1], native_mem_stats()["alloc_count"] - before < 200]
}
print(grow(5000))
fn kept() {
    var xs = [1]
    let old = xs
    xs = xs + [xs]
    xs = xs + [old]
    var words = "a"
    try { words = words + [1] } catch e { print(e) }
    print(xs, old, words)
}
kept()
"""
        rc, out, err = self.run_it([self.native(text)])
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.splitlines()[0], "[5000, 4999, true]")
        self.assertEqual(out.splitlines()[-1], "[1, [1], [1]] [1] a")

    def test_sorted_orders_every_kind_of_list_like_the_reference(self):
        r = random.Random(3)
        lists = [[r.randrange(-(10 ** e), 10 ** e) for _ in range(n)] for e in (1, 4, 9, 18) for n in (2, 50, 700)]
        lists += [[2 ** 62 - 1, -(2 ** 62), 0] * 40, list(range(300)), list(range(300, 0, -1)), [5] * 100, [2 ** 70, 3, -(2 ** 80), 1], [3, 1.5, -2, 2.25]]
        lists += [[r.uniform(-5, 5) for _ in range(300)], ["%x" % r.randrange(4096) for _ in range(400)], ["ж", "я", "a", "", "aa", "Z"], [True, False, True], [[2, 1], [1, 5], [1]]]
        shown = [repr(x).replace("True", "true").replace("False", "false").replace("'", '"') for x in lists]
        self.same("import std.collections as collections\n" + "".join("print(collections.sorted(%s))\n" % x for x in shown) +
                  "".join("print(%s.sort(fn(x) => str(x)))\n" % x for x in shown[:4]))

    def test_big_numbers_agree_with_python(self):
        r = random.Random(9)
        rows = []
        for bits in (61, 62, 63, 64, 93, 94, 200, 2000, 5000):
            for _ in range(4):
                a, b = r.getrandbits(bits) - r.getrandbits(bits - 1), r.choice([-1, 1]) * r.getrandbits(r.choice([1, 5, 31, 32, 62, 63, bits]))
                rows.append((a, b))
        rows += [(2 ** 62, -1), (-(2 ** 62), -1), (-(2 ** 62), 1), (2 ** 63, -2 ** 31), (10 ** 100, 10 ** 9), (10 ** 90, 0)]
        text = "".join("print(%d * %d, %d * %d)\n" % (a, b, b, a) for a, b in rows)
        text = "fn times(a, b) { return a * b }\n" + "".join("print(times(%d, %d), times(%d, %d))\n" % (a, b, b, a) for a, b in rows)
        exe = self.native(text)
        for env in ({}, STRESS):
            self.assertEqual(self.run_it([exe], env), (0, "".join("%d %d\n" % (a * b, a * b) for a, b in rows), ""))


if __name__ == "__main__":
    unittest.main()

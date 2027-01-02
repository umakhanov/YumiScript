"""The short ways of the runtime for split, join, comparing, min and max, and a print that is put together before it is written (selfhost/native/rt/{uni,str,list,core,disp}.yus):
values made at random, compared with what Python says."""
import json
import os
import random
import subprocess
import unittest
from pathlib import Path

import test_native_number_sets as sets
from test_native_number_sets import SEED, said


def text(s):
    """the text as it is written in a program"""
    return json.dumps(s, ensure_ascii=False).replace("$", "\\$")


def shown(v):
    return "[" + ", ".join(map(shown, v)) + "]" if isinstance(v, list) else said(v)


class Texts(unittest.TestCase):
    setUp, outputs = sets.Sets.setUp, sets.Sets.outputs

    def check(self, lines, want):
        for got in self.outputs(lines):
            self.assertEqual(got, want)

    def test_split(self):
        rng = random.Random(51)
        lines, want = [], []
        for i in range(700):
            letters = rng.choice(["ab", "ab ", "a,; ", "a \t\n\x1c\x1f\x0b", "аб -", "é a\u00a0\u2003", "x"])
            s = "".join(rng.choice(letters) for _ in range(rng.choice([0, 1, 3, 7, 8, 9, 16, 17, 40, 200])))
            sep = "".join(rng.choice(letters) for _ in range(rng.choice([1, 2, 2, 3, 4, 7, 8, 9])))
            if rng.random() < 0.3:
                s = sep.join([s, s[:3], "", s[2:9]])
            lines.append(f"print(json.encode({text(s)}.split({text(sep)})), json.encode({text(s)}.split()), {text(s)}.count({text(sep)}))")
            want.append(" ".join([json.dumps(s.split(sep), ensure_ascii=False, separators=(",", ":")), json.dumps(s.split(), ensure_ascii=False, separators=(",", ":")), str(s.count(sep))]))
        got = self.outputs(lines)
        for one in got:
            self.assertEqual([self.plain(x) for x in one], [self.plain(x) for x in want])

    @staticmethod
    def plain(line):
        """a line of JSON values as values: how a sign is escaped does not count"""
        out, at, read = [], 0, json.JSONDecoder()
        while at < len(line):
            v, at = read.raw_decode(line, at)
            out.append(v)
            at += 1
        return out

    def test_join(self):
        rng = random.Random(52)
        lines, want = [], []
        for i in range(500):
            xs = ["".join(rng.choice("abcдж") for _ in range(rng.choice([0, 0, 1, 2, 5, 7, 8, 9, 15, 16, 17, 40, 97, 130]))) for _ in range(rng.choice([0, 1, 2, 3, 9, 40]))]
            sep = "".join(rng.choice("-, ж") for _ in range(rng.choice([0, 1, 2, 7, 8, 9, 20])))
            if xs and rng.random() < 0.2:
                xs[rng.randrange(len(xs))] = rng.choice([5, 2.5, -1])
            made = sep.join(map(str, xs))
            lines += [f"let j{i} = [{', '.join(text(x) if isinstance(x, str) else str(x) for x in xs)}].join({text(sep)})",
                      f"print(len(j{i}), j{i} == {text(made)}, {{j{i}: 1}}.has({text(made)}), \"[\" + j{i} + \"]\")"]
            want.append(f"{len(made)} true true [{made}]")
        self.check(lines, want)

    def test_order_and_equality(self):
        rng = random.Random(53)
        lines, want = [], []

        def value(deep=0):
            kind = rng.random()
            if kind < 0.3 and deep < 2:
                return [value(2) for _ in range(rng.randrange(4))]
            return rng.choice([rng.randrange(-3, 4), rng.randrange(-3, 4), rng.randrange(-3, 4) / 2, 2 ** 62, -2 ** 62, 2 ** 70])

        for _ in range(400):
            a, b = [value() for _ in range(rng.randrange(6))], [value() for _ in range(rng.randrange(6))]
            if rng.random() < 0.6:
                b = a[:rng.randrange(len(a) + 1)] + b[:2]
            try:
                less = said(a < b)
            except TypeError:
                less = "no order"
            lines += [f"print({shown(a)} == {shown(b)})", f"try {{ print({shown(a)} < {shown(b)}) }} catch e {{ print(\"no order\") }}"]
            want += [said(a == b), less]
            flat = [x for x in a + b if not isinstance(x, list)] + [1]
            lines.append(f"print(min({shown(flat)}) == {shown(min(flat))}, max({shown(flat)}) == {shown(max(flat))}, str(min({shown(flat)})), str(max({shown(flat)})))")
            want.append(f"true true {said(min(flat))} {said(max(flat))}")
        for n in range(20):
            s = "".join(rng.choice("abж") for _ in range(n))
            for other in {s, s[:-1] + "c", "c" + s[1:], s + "a", s[:n // 2] + "c" + s[n // 2 + 1:]}:
                lines.append(f"print([{text(s)}] == [\"\" + {text(other)}], [{text(s)}, 1] < [{text(other)}, 1])")
                want.append(f"{said(s == other)} {said([s, 1] < [other, 1])}")
        self.check(lines, want)

    def test_print_in_one_piece(self):
        # long and short values, other ends, io.write between them; and a print whose value fails says nothing of its first half
        source, exe = Path(self.tmp.name, "p.yus"), Path(self.tmp.name, "p")
        source.write_text('''let long = "ж" * 5000
print(1, "two", 3.5, [4, "5"], null, true)
print("a", end = "")
print("b", "c", end = "|")
io.write("w")
print()
print(long, long, 1)
print("x" * 8192, "y")
print("x" * 8191)
fn bad() { print("inside")
 throw "no value" }
try { print("first", bad()) } catch e { print("caught", e) }
for i in range(3000) { print(i, "line") }
print("last", end = "")
''', encoding="utf-8")
        long = "ж" * 5000
        want = '1 two 3.5 [4, 5] null true\nab c|w\n' + f"{long} {long} 1\n" + "x" * 8192 + " y\n" + "x" * 8191 + "\ninside\ncaught no value\n" + "".join(f"{i} line\n" for i in range(3000)) + "last"
        done = subprocess.run([str(SEED), "build", str(source), "-o", str(exe), "--profile=v3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, want, ""))
        # several programs that write into one pipe do not mix their lines
        reading, writing = os.pipe()
        source.write_text('let me = system.getenv("ME")\nfor i in range(3000) { print(me, me, me, i, me) }\n', encoding="utf-8")
        self.assertEqual(subprocess.run([str(SEED), "build", str(source), "-o", str(exe), "--profile=v3"]).returncode, 0)
        running = [subprocess.Popen([str(exe)], stdout=writing, env={**os.environ, "ME": name}) for name in ("aaaa", "bbbb", "cccc")]
        os.close(writing)
        with os.fdopen(reading, encoding="utf-8") as f:
            lines = f.read().splitlines()
        for p in running:
            self.assertEqual(p.wait(60), 0)
        self.assertEqual(sorted(lines), sorted(f"{n} {n} {n} {i} {n}" for n in ("aaaa", "bbbb", "cccc") for i in range(3000)))


if __name__ == "__main__":
    unittest.main()

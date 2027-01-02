"""Sets of whole numbers (selfhost/native/rt/set.yus keeps them as bits while it joins, cuts and subtracts them; the index of the result is made at the first question): random lists, close
together and far apart, with values that are no small whole number between them, compared with Python's dict.
Also: a pattern that begins with a loop is not tried again inside of the same run of letters (regex.yus), compared with Python's re."""
import os
import random
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "bootstrap/yumic-seed"


def said(v):
    return "true" if v is True else "false" if v is False else str(v)


class Sets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def outputs(self, lines):
        source, exe = Path(self.tmp.name, "a.yus"), Path(self.tmp.name, "a")
        source.write_text("\n".join(lines) + "\n", encoding="utf-8")
        out = []
        for options in ([], ["--check-elided"]):
            done = subprocess.run([str(SEED), "build", str(source), "-o", str(exe), "--profile=v3", *options], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            for env in ({}, {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}):
                done = subprocess.run([str(exe)], capture_output=True, text=True, env={**os.environ, **env}, timeout=300)
                self.assertEqual(done.stderr, "")
                out.append(done.stdout.splitlines())
        return out

    def test_joined_cut_and_subtracted(self):
        rng = random.Random(41)
        lines, want = ["import std.collections as collections", "fn all(s) { return [for x in s { x }].sort() }"], []

        def numbers():
            low, spread = rng.choice([0, -50, 10 ** 6, -2 ** 61, 2 ** 61 - 500]), rng.choice([20, 100, 5000, 10 ** 7])
            xs = [low + rng.randrange(spread) for _ in range(rng.choice([0, 1, 9, 31, 32, 33, 40, 70, 300]))]
            if xs and rng.random() < 0.2:
                xs[rng.randrange(len(xs))] = rng.choice([1.0, 2.5, 2 ** 70, -2 ** 62])
            return xs

        for i in range(150):
            a, b, c = numbers(), numbers(), numbers()
            lines += [f"let a{i} = collections.set_union(@{{}}, {a})", f"let b{i} = collections.set_union(a{i}, {b})", f"let c{i} = collections.set_union(@{{}}, {c})"]
            one, two, three = dict.fromkeys(a), dict.fromkeys(a + b), dict.fromkeys(c)
            less, both = [x for x in two if x not in one], [x for x in three if x in two]
            lines += [f"print(all(a{i}), all(b{i}), all(b{i} - a{i}))", f"print(all(collections.set_intersection(b{i}, c{i})), (b{i} - a{i}) < b{i}, collections.set_union(c{i}, a{i}) == collections.set_union(a{i}, c{i}))",
                      f"let d{i} = b{i} - c{i}", f"print([for x in [0, 7, 1000003, 2.5] + {b[:5]} {{ x in d{i} }}])"]
            want += [f"{sorted(one)} {sorted(two)} {sorted(less)}", f"{sorted(both)} {said(bool(one) and len(less) < len(two))} true",
                     "[" + ", ".join(said(x in two and x not in three) for x in [0, 7, 1000003, 2.5] + b[:5]) + "]"]
        for got in self.outputs(lines):
            self.assertEqual(got, want)

    def test_patterns_that_begin_with_a_loop(self):
        rng = random.Random(42)
        lines, want = ["import std.regex as regex"], []
        for _ in range(400):
            head = rng.choice([r"\d", r"\S", r"\w", "[a-c]", "[^ ]"])
            pattern = rng.choice(["{}+{}", "({}+){}", "{}*{}", "(({}+)){}", "{}+?{}", "{}+{}\\d*"]).format(head, rng.choice([" ", "m", "a", "-", "1", "é"]))
            text = "".join(rng.choice("aabc1122m -é") for _ in range(rng.randrange(40)))
            lines.append('print(json.encode(regex.all("{}", "{}")))'.format(pattern.replace("\\", "\\\\"), text))
            want.append("[" + ",".join('"%s"' % m.group(0) for m in re.finditer(pattern, text)) + "]")
        for got in self.outputs(lines):
            self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()

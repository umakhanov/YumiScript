"""Lists of floats are kept without a box for every float (selfhost/native/rt/list.yus, T_FLOATS); a program cannot tell.  Random programs over such lists
print the same in the reference and as native programs, also when the collector runs at every allocation, and the lists really take less memory.

Run:  cd tests && python3 -m unittest test_native_float_lists      (YUMI_FLOAT_LIST_SEEDS=N: more generated programs)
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
HEAD = """import std.collections as collections
import std.json as json
fn total(list) {
    var s = 0.0
    for x in list { s = s + x }
    return s
}
fn doubled(list) {
    var mine = list
    var i = 0
    while i < len(mine) {
        mine[i] = mine[i] * 2 + 0.5
        i = i + 1
    }
    return mine
}
fn weighted(a, b, n) {
    var s = 0.25
    for i in range(n) { s = s + a[i % len(a)] * b[i % len(b)] - a[0] }
    return s
}
fn pure(n) {
    var made = []
    var other = [0.5] * 9
    for i in range(n) {
        made = made + [i / 4]
        other[i % 9] = made[i] - other[(i + 1) % 9]
    }
    var s = 0.0
    for x in made { s = s + x * 3 }
    let first = made[0]
    made[-1] = first - 1.5
    return [s, made, other, first]
}
"""


def program(seed):
    r = random.Random(seed)
    names = ["a", "b", "c"]
    lines = ["fn go() {", "    var a = []", "    var b = []", "    var c = [1.5, 2.5]", '    var o = {"k": []}']

    def number():
        return r.choice(["0.5", "-0.0", "2.25", "float(\"1e300\")", "7", "x / 3", "x * 0.1", "float(x)", "x * 1.5 - 2"])

    def other():
        return r.choice(["7", '"text"', "null", "true", "[1.5]", "float(\"nan\")", "float(\"inf\")", "a", "2 ** 70"])

    lines.append("    for x in range(%d) {" % r.randrange(3, 12))
    for at in range(r.randrange(4, 10)):
        n, m = r.choice(names), r.choice(names)
        value = number() if r.randrange(9) else other()
        line = r.choice([
            "{n} = {n} + [{v}]", "{n} = {n} + [{v}]", "{n}.add({v})", "{n} = {n} + {m}[:3]", "{n} = {m}", "if len({n}) > 2 {{ {n}[x % len({n})] = {v} }}",
            "if len({n}) > 0 {{ {n}[-1] = {v} }}", "{n} = [{v}] * (x + 6)", "o[\"k\"] = o[\"k\"] + [{v}]", "{n} = o[\"k\"]", "try {{ print(total({n})) }} catch e {{ print(e) }}",
            "try {{ {n} = doubled({n}) }} catch e {{ print(e) }}", "try {{ print(weighted({n}, {m}, 7)) }} catch e {{ print(e) }}", "print({n} == {m}, {v} in {n}, len({n}))",
            "try {{ print({n}.sort()) }} catch e {{ print(e) }}", "for i, item in {n} {{ print(i, item) }}", "{n} = {n}[1:]", "let kept{k} = {n}\n        {n} = {n} + [{v}]\n        print(len(kept{k}), len({n}))",
            "try {{ print({n}[{m}]) }} catch e {{ print(e) }}", "try {{ print({n}[len({n})]) }} catch e {{ print(e) }}", "{n} = {n}.map(fn(z) => z)", "try {{ print(json.encode({n})) }} catch e {{ print(e) }}",
            "{n} = {n} + {n}", "{n} = {n}.reverse()", "o[\"k\"].add({v})", "if {n} {{ print(\"some\") }}",
        ]).format(n=n, m=m, v=value, k=at)
        lines.append("        " + line)
        lines.append("        if len(%s) > 40 { %s = %s[:5] }" % (n, n, n))
    lines += ["    }", "    print(a, b, c, o)", "    return [a, b, c]", "}", "print(go())", "print(pure(%d))" % r.randrange(1, 30)]
    return HEAD + "\n".join(lines) + "\n"


class FloatLists(unittest.TestCase):
    maxDiff = 2000

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def native(self, text, name="p"):
        src, exe = Path(self.dir.name) / (name + ".yus"), Path(self.dir.name) / name
        src.write_text(text)
        r = subprocess.run([YUMIC, "build", str(src), "-o", str(exe), "--profile=v3"], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr + text)
        return exe

    def run_it(self, command, env=None):
        r = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=120, env=dict(os.environ, **(env or {})))
        return r.returncode, re.sub(r"/\S*/", "", r.stdout), re.sub(r"\S*/", "", r.stderr.split("\n    ")[0].rstrip("\n"))

    def test_generated_programs(self):
        for seed in range(int(os.environ.get("YUMI_FLOAT_LIST_SEEDS", "25"))):
            text = program(seed)
            with self.subTest(seed=seed):
                exe = self.native(text, "f%d" % seed)
                want = self.run_it([sys.executable, ROOT / "yumiscript.py", "run", str(exe) + ".yus"])
                for env in ({}, STRESS):
                    self.assertEqual(self.run_it([exe], env), want, "\n%s\n%s" % (env, text))

    def test_the_floats_have_no_boxes(self):
        text = """fn used(n) {
    var xs = []
    let before = native_mem_stats()
    var i = 0
    while i < n {
        xs = xs + [i * 0.5]
        i = i + 1
    }
    var s = 0.0
    i = 0
    while i < n {
        xs[i] = xs[i] * 0.5
        s = s + xs[i]
        i = i + 1
    }
    let after = native_mem_stats()
    print(int(s), after["alloc_count"] - before["alloc_count"] < 100, after["live_bytes"] - before["live_bytes"] < n * 20)
}
used(20000)
fn sum(a, b, n) {
    let before = native_mem_stats()["alloc_count"]
    var s = 0.0
    for i in range(n) { s = s + a[i] * b[i] }
    print(int(s), native_mem_stats()["alloc_count"] - before < 20)
}
var row = []
for i in range(1000) { row = row + [i * 0.5] }
sum(row, row, 1000)
"""
        self.assertEqual(self.run_it([self.native(text)]), (0, "49995000 true true\n83208375 true\n".replace("49995000", str(int(sum(i * 0.25 for i in range(20000))))), ""))


if __name__ == "__main__":
    unittest.main()

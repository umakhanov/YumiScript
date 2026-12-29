"""Functions that get or give floats have a second form without objects (selfhost/native/ir3.yus, float_form); a program cannot tell.  Written cases and random programs print the same
in the reference and as native programs, also with the collector at every allocation and without the optimizer; errors have the same text and place.

Run:  cd tests && python3 -m unittest test_native_float_forms      (YUMI_FLOAT_FORM_SEEDS=N: more generated programs)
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
OTHER = """fn half(x) { return x * 0.5 }
fn _own(x: float) -> float { return half(x) + half(1.0) }
fn both(x, y) { return _own(x) + _own(y) }
"""
CASES = """import "other.yus" as other
import std.math as math
fn show(f) { try { print(f()) } catch e { print(e.kind, e.message) } }
let scale = 2.0
fn square(x) { return x * x + 0.25 }
fn typed(x: float, n: int) -> float { return x * n }
fn lies(x) -> float { return x }
fn sometimes(x) { if x > 1.0 { return x * 2.0 }
    return "small" }
fn nothing(x) { let y = x * 2.0 }
fn falls(x) -> float { if x > 1.0 { return x } }
fn fact(x) { if x < 1.5 { return 1.0 }
    return x * fact(x - 1.0) }
fn even(x) { if x < 0.5 { return 1.0 }
    return odd(x - 1.0) * 1.0 }
fn odd(x) { if x < 0.5 { return 0.0 }
    return even(x - 1.0) * 1.0 }
fn kept(x) { let f = fn() => x + 1.0
    return [x, f()] }
fn changed(x) { var y = x
    y = y + 1
    return y * scale }
fn listed(xs, x) { return xs[0] + x * 1.0 }
fn grows(xs: list[float], x) { var mine = xs
    mine.add(x)
    return mine }
fn guarded(x) { try { if x > 2.0 { throw "big" }
        return x * 1.5 } catch e { return -1.0 } finally { print("end") } }
fn defaults(x, y = 2.0) { return x * y + 0.0 }
fn named(x, y) { return x - y * 1.0 }
fn square_of(square) { return square * 2.0 }
fn inner(x) { let square = fn(y) => y - 1.0
    return square(x) * 1.0 }
fn root(x) { return math.sqrt(x) }
fn divide(a, b) { return a / b }
print(square(1.5), square(2), square(scale), square(square(0.5)), [square(1.0)], {"a": square(3.0)}, str(square(0.0)))
print(typed(1.5, 2), typed(square(1.0), 3), fact(5.0), fact(5), even(6.0), odd(6.0), kept(1.5), changed(1.5), changed(3))
print(listed([1.5], 2.0), listed([1], 2), listed([1, 2], 2.5), sometimes(3.0), sometimes(0.5), nothing(1.0), defaults(1.5), defaults(1.5, 3.0), named(y = 1.0, x = 5.0), named(1.0, y = 2.0))
print(guarded(1.0), guarded(3.0), square_of(1.5), inner(4.0), root(2.25), root(4), divide(1, 4), divide(1.0, 4), other.half(3.0), other.both(1.0, 2.0), other.half(3))
let row = [0.5, 1.5]
print(grows(row, 2.5), row, [1.0, 2.0].map(square), square(row[1]) + square(row[0]), -square(1.0), square(-1.0) < 2.0, square(1.0) == 1.25)
var total = 0.0
for i in range(5) { total = total + square(i * 0.5) * typed(0.5, i) }
print(total)
show(fn() => square("a"))
show(fn() => typed(1, 2))
show(fn() => typed("a", 2))
show(fn() => typed(1.5, 2.5))
show(fn() => typed(1.5, "a"))
show(fn() => lies(1))
show(fn() => lies(1.5))
show(fn() => lies("a"))
show(fn() => falls(0.5))
show(fn() => falls(1.5))
show(fn() => divide(1.0, 0))
show(fn() => divide(1.5, 0.0))
show(fn() => root(-1.0))
show(fn() => square(10.0 ** 200) * 10.0 ** 200)
show(fn() => listed([], 1.0))
show(fn() => listed(["a"], 1.0))
"""
PLACES = [
    "fn f(x) { return x * 1.5 + y() }\nfn y() { return 1.0 / z(0.0) }\nfn z(x) { return x * 1.0 }\nprint(f(2.0))\n",
    'fn f(x, s) {\n    return x * 2.0 + s\n}\nprint(f(2.0, "a"))\n',
    "fn f(x) -> float {\n    return x\n}\nprint(1.0 + f(null))\n",
    "fn g(a: int, x) -> float { return a * x }\nlet n = 2.0\nprint(\n    g(n, 1.5))\n",
]


def generated(pick):
    """functions that call the earlier ones, with arguments of every kind"""
    made, lines = [], []

    def expr(names, depth):
        kind = pick.randint(0, 9)
        if depth <= 0 or kind < 3:
            return pick.choice(names + ["1.5", "2", "0.25", "-1.0", "3"])
        if kind < 7:
            return "(%s %s %s)" % (expr(names, depth - 1), pick.choice(["+", "-", "*"]), expr(names, depth - 1))
        if kind == 7:
            return "(%s / 4)" % expr(names, depth - 1)
        if made and kind == 8:
            name, count = pick.choice(made)
            return "%s(%s)" % (name, ", ".join(expr(names, depth - 1) for _ in range(count)))
        return "(if %s < %s { %s } else { %s })" % tuple(expr(names, depth - 2) for _ in range(4))

    for k in range(7):
        names = ["a", "b", "c"][:pick.randint(1, 3)]
        typed = pick.random() < 0.3
        head = ", ".join(n + (": float" if typed and pick.random() < 0.6 else "") for n in names)
        lines.append("fn f%d(%s)%s {" % (k, head, " -> float" if typed and pick.random() < 0.5 else ""))
        local = list(names)
        for j in range(pick.randint(0, 3)):
            way = pick.randint(0, 3)
            if way == 0:
                lines.append("    if %s > %s { return %s }" % (expr(local, 1), expr(local, 1), expr(local, 2)))
            elif way == 1:
                lines.append("    var v%d = %s\n    for i in range(3) { v%d = v%d * 0.5 + %s }" % (j, expr(local, 2), j, j, expr(local, 1)))
                local.append("v%d" % j)
            elif way == 2:
                lines.append("    let v%d = [%s, %s]\n    let w%d = v%d[1]" % (j, expr(local, 2), expr(local, 1), j, j))
                local.append("w%d" % j)
            else:
                lines.append("    let v%d = %s\n    let g%d = fn(q) => q * v%d\n    let w%d = g%d(%s)" % (j, expr(local, 1), j, j, j, j, expr(local, 1)))
                local.append("w%d" % j)
        lines.append("    return %s\n}" % expr(local, 3))
        made.append(("f%d" % k, len(names)))
    lines.append("fn show(f) { try { print(f()) } catch e { print(e.message) } }")
    for k in range(30):
        lines.append("show(fn() => %s)" % expr(["1.25", "7", "0.0"], 4))
    lines.append("fn all() {\n    var s = 0.5")
    for k in range(12):
        lines.append("    try { s = (s + %s) * 0.125 } catch e { print(e.message) }" % expr(["s", "2.5"], 3))
    lines.append("    return s\n}\nprint(all())\nlet table = [%s]\nfor f in table { show(fn() => f(1.5)) }" % ", ".join(n for n, c in made if c == 1))
    return "\n".join(lines) + "\n"


class FloatForms(unittest.TestCase):
    maxDiff = None

    def check(self, source, code=0):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "p.yus")
            path.write_text(source, encoding="utf-8")
            Path(d, "other.yus").write_text(OTHER, encoding="utf-8")
            wanted = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", "p.yus"], capture_output=True, text=True, timeout=200, cwd=d)
            self.assertEqual(wanted.returncode, code, wanted.stderr + source)
            place = re.search(r"p\.yus:\d+:\d+: .*", wanted.stderr)
            for options in ([], ["--no-opt"]):
                built = subprocess.run([YUMIC, "build", "p.yus", "-o", "p", "--profile=v3", *options], capture_output=True, text=True, timeout=200, cwd=d)
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr + source)
                for env in ({}, {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}):
                    seen = subprocess.run([str(Path(d, "p"))], capture_output=True, text=True, timeout=300, env=env, cwd=d)
                    self.assertEqual((seen.returncode, seen.stdout), (code, wanted.stdout), seen.stderr + source)
                    if place:
                        self.assertIn(place[0], seen.stderr)

    def test_written_cases(self):
        self.check(CASES)

    def test_the_place_of_an_error(self):
        for source in PLACES:
            with self.subTest(source):
                self.check(source, 1)

    def test_generated_programs(self):
        for seed in range(int(os.environ.get("YUMI_FLOAT_FORM_SEEDS", "12"))):
            with self.subTest(seed=seed):
                self.check(generated(random.Random(seed)))


if __name__ == "__main__":
    unittest.main()

"""A list or a map that stands beside a call: `print(items, grow(3))`, `counts[name(i)] = counts.get(name(i), 0) + 1`.  The value is the one it had when it was read, whatever the call does to
the variable; and where the call cannot do anything to it nothing is copied, so that a loop over 40,000 keys takes the time of 40,000 keys.  Asked of the machine and of the built program."""
import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))
MACHINE = os.environ.get("YUMI_BIN")

WRITTEN = """var items = [1, 2]
var counts = {"a": 1}
var log = []
fn note(x) {
    log = log + [x]
    return len(log)
}
print(log, note("a"), log, note("b"))
fn grow(n) { items.add(n); counts["g" + str(n)] = n; return n }
fn g2(x, n) { return [x, n] }
fn quiet(n) { return n + 1 }
fn show(xs, n) { return str(xs) + str(n) }
print(items, grow(3))
print(show(items, grow(4)), items)
print([items, grow(5)], items)
print(counts, quiet(1))
counts["z"] = 2
let kept = [counts, quiet(1)]
counts["y"] = 3
print(kept[0], counts)
fn inner() {
    var xs = [1]
    print(xs, xs.add(2), xs)
    print(g2(xs, xs.add(3)), xs)
    let f = fn(n) { xs.add(n); return n }
    print(xs, f(9))
    var m = {"k": 1}
    let a = [m, quiet(2)]
    m["k"] = 5
    print(a, m)
    var q = {"k": [1]}
    let b = {"one": q, "two": quiet(2)}
    q["k"].add(2)
    print(b, q)
    m[str(quiet(1))] = m.get(str(quiet(1)), 0) + 1
    print(m, collections.contains(m, str(quiet(1))))
    var deep = m
    deep[str(quiet(4))] = deep.get(str(quiet(4)), 7)
    print(m, deep)
}
inner()
fn swap() { counts = {"new": 1}; return 1 }
print(counts, swap(), counts)
class Box(items) { fn put(n) { self.items.add(n)
        return n } }
let box = Box([1])
print(box.items, box.put(2), box.items)
var state = {"a": [1]}
fn touch() { state["a"].add(5); return 0 }
print(state, touch(), state["a"], touch(), state)
"""

FAST = """fn name(i) { return "k" + str(i) }
var seen = {}
var counts = {}
fn look() { return len(seen) + len(counts) }
for i in range(40000) {
    if not collections.contains(seen, name(i)) { seen[name(i)] = 1 }
    counts[name(i % 20000)] = counts.get(name(i % 20000), 0) + 1
}
fn inner() {
    var mine = {}
    var xs = []
    for i in range(40000) {
        if not collections.contains(mine, name(i)) { mine[name(i)] = 1 }
        mine[name(i)] = mine.get(name(i), 0) + 1
        if not (len(name(i)) + 100 in xs) { if len(xs) < 50 { xs.add(i) } }
    }
    return len(mine) + len(xs)
}
print(look(), inner())
"""


def program(rng):
    """functions that write to variables of the file, or do not, and lines where a variable stands before a call"""
    text = ["var a = [1]", "var b = {\"k\": 1}", "var c = [[1], [2]]", "var d = {\"k\": [1]}"]
    acts = ["a.add(n)", "b[str(n)] = n", "c[0].add(n)", "d[\"k\"].add(n)", "a[0] = n", "c = [[n]]", "b = {\"k\": n}", "a.remove(0)\n    a.add(n)", "b.remove(\"k\")\n    b[\"k\"] = n", "a = a + [n]", "a += [n]", "c = c + [[n]]", "c[0] += [n]", "b = b + {str(n): n}", "d[\"k\"] = d[\"k\"] + [n]", "let y = n + 1", "let z = a\n    z.add(1)"]
    for i in range(4):
        text.append("fn f%d(n) {\n    %s\n    return n\n}" % (i, rng.choice(acts)))
    text.append("fn g(x, n) { return [x, n] }")
    text.append("fn h(x, n) {\n    var y = x\n    if is_list(y) { y.add(n) } else { y[\"h\"] = n }\n    return [y, x]\n}")
    text.append("fn is_list(v) { return v is list }")

    def value(names):
        one = rng.choice(names)
        return rng.choice([one, one, one, "c[0]" if one == "c" else one, "d[\"k\"]" if one == "d" else one])

    def call(names):
        return rng.choice(["f%d(%d)" % (rng.randrange(4), rng.randint(2, 9)), "f%d(%d)" % (rng.randrange(4), rng.randint(2, 9)), "len(str(%s))" % rng.choice(names), "str(1)"])

    def lines(names, deep):
        out = []
        for _ in range(rng.randint(4, 8)):
            v = value(names)
            out.append(rng.choice(["print(%s, %s, %s)" % (v, call(names), value(names)), "print(g(%s, %s))" % (v, call(names)), "print(h(%s, %s), %s)" % (v, call(names), v),
                                   "let k%d = [%s, %s]" % (rng.randrange(10 ** 6), v, call(names)), "print({\"x\": %s, \"y\": %s})" % (v, call(names)),
                                   "%s[\"q\" + str(%s)] = %s.get(\"q\" + str(%s), 0)" % (("b", call(names), "b", call(names)) if "b" in names else ("m", call(names), "m", call(names))),
                                   "print(%s, %s)" % (names[0], "%s.add(%d)" % (names[0], rng.randint(1, 9)))]))
        out.append("print(%s)" % ", ".join(names))
        return [deep + x for x in out]

    text += lines(["a", "b", "c", "d"], "")
    text += ["fn inner() {", "    var p = [1]", "    var m = {\"k\": 1}", "    var q = [[1]]"] + (["    let w = fn(n) {", "        p.add(n)", "        return n", "    }", "    print(p, w(3), p)"] if rng.random() < 0.4 else [])
    text += lines(["p", "m", "q"], "    ") + ["}", "inner()", "print(a, b, c, d)"]
    return "\n".join(text) + "\n"


class BesideCalls(unittest.TestCase):
    def both(self, source, seconds=60):
        with tempfile.TemporaryDirectory() as folder:
            file, made = Path(folder) / "p.yus", Path(folder) / "p"
            file.write_text(source)
            done = subprocess.run([str(YUMIC), "build", str(file), "-o", str(made), "--profile=v3"], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr + source)
            built = subprocess.run([str(made)], capture_output=True, text=True, timeout=seconds)
            told = subprocess.run([MACHINE, "run", str(file)], capture_output=True, text=True, timeout=60) if MACHINE else None
            return built, told

    def test_written_by_hand(self):
        built, told = self.both(WRITTEN)
        self.assertEqual(built.returncode, 0, built.stderr)
        self.assertTrue(built.stdout.startswith("[] 1 [a] 2\n[1, 2] 3\n[1, 2, 3]4 [1, 2, 3, 4]\n"), built.stdout)
        if told:
            self.assertEqual(built.stdout, told.stdout)

    @unittest.skipUnless(MACHINE, "the machine to compare with is not there (YUMI_BIN)")
    def test_by_chance(self):
        rng = random.Random(int(os.environ.get("BESIDE_SEED", 11)))
        for i in range(int(os.environ.get("BESIDE_PROGRAMS", 40))):
            source = program(rng)
            built, told = self.both(source)
            self.assertEqual((built.returncode, built.stdout), (told.returncode, told.stdout), source + built.stderr + told.stderr)

    def test_nothing_is_copied_where_nothing_can_change(self):
        # with a copy for every key this took 25 seconds, without one 0.05
        built, _ = self.both(FAST, 10)
        self.assertEqual(built.stdout, "60000 40050\n", built.stderr)


if __name__ == "__main__":
    unittest.main()

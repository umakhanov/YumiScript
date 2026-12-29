"""Stage G: builders and last-use moves in profile v3 (selfhost/native/ir3.yus `name_is_dead`, rt/buf.yus `rt_m_pop`).

A container read out of a `list_builder` used to be flagged shared on `pop`, and a container stored by `h.push(c)` was flagged shared
because the variable `c` still held it, so `var c = h.pop(); c[k] = v; h.push(c)` copied the container on every iteration (O(n^2)).
Now `pop` hands the element over (the builder no longer holds it) and a variable that is dead after the statement moves its container
without flagging it.  Value semantics must not change: every program here is compared with the reference, also under a garbage collector
that runs at every 3rd allocation.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_builder
"""
import random
import subprocess
import unittest

from test_native_backend import EMPTY_ENV, ROOT, check_elf, run_native, run_reference
from test_native_v3 import V3Case, first_line, same_text, strip_positions

HEADER = "import std.collections as collections\n"

# --------------------------------------------------------------------------------------------- hand written aliasing scenarios

SCENARIOS = r'''
fn add(c, k) {
    var d = c
    d[k] = 1
    return d
}

fn keep(c, hh) {
    hh.push(c)
}

fn t01() {
    var h = collections.list_builder()
    h.push({})
    var i = 0
    while i < 40 {
        var c = h.pop()
        c[str(i)] = i
        h.push(c)
        i = i + 1
    }
    print(len(h.get(0)), h.get(0)["39"], h.len())
}

// the pushed variable is read again: the pop must not return something the variable still sees
fn t02() {
    let h = collections.list_builder()
    var a = {"x": 1}
    h.push(a)
    var c = h.pop()
    c["y"] = 2
    print(a, c, h.len())
}

// alias taken after the pop
fn t03() {
    let h = collections.list_builder()
    h.push({"x": 1})
    var c = h.pop()
    var d = c
    c["y"] = 2
    print(c, d)
}

// alias taken as the very last use, then the alias is written
fn t04() {
    let h = collections.list_builder()
    h.push({"x": 1})
    var c = h.pop()
    c["y"] = 2
    var d = c
    d["z"] = 3
    print(d)
}

fn t05() {
    let h = collections.list_builder()
    var c = {"x": 1}
    h.push(c)
    h.push(c)
    var p = h.pop()
    p["k"] = 1
    print(h.get(0), h.len(), c, p)
}

// pushed in one branch, read in the other
fn t06(flag) {
    let h = collections.list_builder()
    var c = {"x": 1}
    if flag {
        h.push(c)
    } else {
        print(c)
    }
    var d = h.len()
    c["after"] = d
    print(c, h.len())
}

// the pushed variable lives outside a loop: every iteration pushes the same container
fn t07() {
    let h = collections.list_builder()
    var c = {}
    var i = 0
    while i < 4 {
        h.push(c)
        c["k" + str(i)] = i
        i = i + 1
    }
    print(h.to_list(), c)
}

fn t08() {
    let h = collections.list_builder()
    var c = {"a": 1}
    try {
        h.push(c)
        throw "x"
    } catch e {
        print(e, c)
    }
    var d = h.pop()
    d["b"] = 2
    print(c, d)
}

// nested containers: the inner list is held by three places
fn t09() {
    let h = collections.list_builder()
    let inner = [1, 2]
    var outer = [inner, inner]
    h.push(outer)
    var c = h.pop()
    c[0][0] = 99
    h.push(c)
    print(h.get(0), inner, outer)
}

fn t10() {
    let h = collections.list_builder()
    var outer = [[1, 2], [3]]
    h.push(outer)
    var c = h.pop()
    c[0][0] = 99
    c[1][0] = 77
    h.push(c)
    var e = h.last()
    e[0][1] = 55
    print(h.get(0), e, c)
}

// functions: arguments, results, returned parameters
fn t11() {
    var m = {}
    var m2 = add(m, "a")
    var m3 = add(m, "b")
    print(m, m2, m3)
    var m4 = add(m3, "c")
    print(m4)
    let h = collections.list_builder()
    keep(m4, h)
    var q = h.pop()
    q["z"] = 0
    print(m4, q)
    var r = add({}, "fresh")
    print(r)
}

// get / last / set keep both holders
fn t12() {
    let h = collections.list_builder()
    h.push({"v": 0})
    var i = 0
    while i < 5 {
        var c = h.get(0)
        c["v"] = c["v"] + 1
        h.set(0, c)
        i = i + 1
    }
    var g = h.last()
    g["extra"] = 1
    print(h.get(0), g)
}

// the same container pushed to two builders and popped from both
fn t13() {
    let h1 = collections.list_builder()
    let h2 = collections.list_builder()
    var c = [1, 2, 3]
    h1.push(c)
    h2.push(c)
    var a = h1.pop()
    var b = h2.pop()
    a[0] = 10
    b[1] = 20
    print(a, b, c)
}

// stack of stacks: pop a builder-held list, extend through index writes, push back
fn t14() {
    let h = collections.list_builder()
    h.push([0, 0, 0])
    h.push([1, 1, 1])
    var n = 0
    while n < 30 {
        var top = h.pop()
        top[n % 3] = top[n % 3] + n
        var below = h.pop()
        below[(n + 1) % 3] = below[(n + 1) % 3] - n
        h.push(below)
        h.push(top)
        n = n + 1
    }
    print(h.to_list())
}

// return of a variable, with the container also held elsewhere
fn mk(h) {
    var c = {"n": 1}
    h.push(c)
    c["after"] = 2
    return c
}

fn mk2(h) {
    var c = {"n": 1}
    c["before"] = 2
    h.push(c)
    return c
}

fn mk3(h) {
    var c = {"n": 1}
    if len(h.to_list()) > 0 {
        h.push(c)
        return c
    }
    c["alone"] = 1
    return c
}

fn t15() {
    let h = collections.list_builder()
    var a = mk(h)
    a["x"] = 1
    var b = mk2(h)
    b["y"] = 2
    var c = mk3(h)
    c["z"] = 3
    var d = mk3(h)
    d["w"] = 4
    print(a, b, c, d, h.to_list())
}

// for loop variables and snapshots
fn t16() {
    let h = collections.list_builder()
    let src = [{"a": 1}, {"a": 2}]
    for item in src {
        h.push(item)
    }
    var first = h.pop()
    first["b"] = 1
    print(src, first, h.to_list())
    var xs = [[1], [2]]
    for x in xs {
        xs[0] = [9]
        h.push(x)
    }
    print(xs, h.to_list())
}

// throw / return moves
fn t17() {
    var c = {"k": 1}
    c["j"] = 2
    try {
        throw c
    } catch e {
        var f = e
        f["caught"] = true
        print(f, c)
    }
}

// a closure that mentions the variable: its container is held by the cell and by the builder
fn t18() {
    let h = collections.list_builder()
    var c = {"x": 1}
    let peek = fn() => c
    h.push(c)
    var p = h.pop()
    p["y"] = 2
    print(c, p, peek())
    let q = fn(v) => v
    var d = [1]
    h.push(q(d))
    var e = h.pop()
    e[0] = 5
    print(d, e)
}

t01()
t02()
t03()
t04()
t05()
t06(true)
t06(false)
t07()
t08()
t09()
t10()
t11()
t12()
t13()
t14()
t15()
t16()
t17()
t18()
'''


# --------------------------------------------------------------------------------------------- random programs

class Gen:
    """Random straight-line / branching programs over four map variables and a builder; all maps share a closed shape
    {"c": int-or-map, "n": {"c": int}} so that every write is valid whatever was assigned before."""

    VARS = ["v0", "v1", "v2", "v3"]

    def __init__(self, rng):
        self.rng = rng
        self.count = 0           # known number of elements of the builder
        self.counter = 0

    def var(self):
        return self.rng.choice(self.VARS)

    def num(self):
        self.counter += 1
        return self.counter

    def op(self, depth, indent):
        r = self.rng
        pad = "    " * indent
        kind = r.randrange(16 if depth < 2 else 12)
        a, b = self.var(), self.var()
        if kind == 0:
            return pad + "%s = %s\n" % (a, b)
        if kind == 1:
            self.count += 1
            return pad + "h.push(%s)\n" % a
        if kind == 2:
            if self.count == 0:
                return pad + "print(%s)\n" % a
            self.count -= 1
            return pad + "%s = h.pop()\n" % a
        if kind == 3:
            if self.count == 0:
                return pad + "print(%s)\n" % a
            return pad + "%s = h.get(%d)\n" % (a, r.randrange(self.count))
        if kind == 4:
            if self.count == 0:
                return pad + "print(%s)\n" % a
            return pad + "h.set(%d, %s)\n" % (r.randrange(self.count), a)
        if kind == 5:
            if self.count == 0:
                return pad + "print(%s)\n" % a
            return pad + "%s = h.last()\n" % a
        if kind in (6, 7):
            return pad + '%s["c"] = %d\n' % (a, self.num())
        if kind == 8:
            return pad + '%s["n"]["c"] = %d\n' % (a, self.num())
        if kind == 9:
            return pad + "print(%s)\n" % a
        if kind == 10:
            return pad + '%s["n"] = %s\n' % (a, b)
        if kind == 11:
            return pad + "%s = add(%s, %d)\n" % (a, b, self.num())
        # compound statements
        if kind == 12:
            body = self.block(depth + 1, indent + 1, 3)
            other = self.block(depth + 1, indent + 1, 2)
            # the builder size after a branch is not known: branches must not change it (keep ops valid)
            return pad + "if %s[\"c\"] != 0 {\n%s%s} else {\n%s%s}\n" % (a, body[0], pad, other[0], pad)
        if kind == 13:
            body = self.block(depth + 1, indent + 1, 3, loop=True)
            n = self.num()
            return pad + "var i%d = 0\n%swhile i%d < 2 {\n%s%s    i%d = i%d + 1\n%s}\n" % (n, pad, n, body[0], pad, n, n, pad)
        if kind == 14:
            body = self.block(depth + 1, indent + 1, 3)
            return pad + "try {\n%s%s    throw %d\n%s} catch e {\n%s    print(e, %s)\n%s}\n" % (body[0], pad, self.num(), pad, pad, a, pad)
        return pad + "%s = keep2(%s, h)\n" % (a, b) if self.count_ok() else pad + "print(%s)\n" % a

    def count_ok(self):
        self.count += 1
        return True

    def block(self, depth, indent, n, loop=False):
        """Ops whose builder-count effect is neutral: the generator tracks the count, and a block restores it."""
        saved = self.count
        out = []
        for _ in range(self.rng.randrange(1, n + 1)):
            text = self.op(depth, indent)
            # compound statements and count changes inside branches / loops would make later pops invalid: neutralise by popping back
            out.append(text)
        # restore: the count after the block is what the generator believes; in branches / loops (maybe skipped, maybe repeated) it is unknown
        delta = self.count - saved
        self.count = saved
        if delta != 0:
            # undo the net effect inside the block so that every path leaves the builder size unchanged
            pad = "    " * indent
            while delta > 0:
                out.append(pad + "%s = h.pop()\n" % self.var())
                delta -= 1
            while delta < 0:
                out.append(pad + "h.push(%s)\n" % self.var())
                delta += 1
        return ("".join(out), True)

    def program(self, index, length):
        self.count = 0
        body = ""
        for _ in range(length):
            body += self.op(0, 1)
        tail = "".join("    print(%s)\n" % v for v in self.VARS) + "    print(h.to_list())\n"
        return ("fn p%d() {\n    let h = collections.list_builder()\n"
                '    var v0 = {"c": 1, "n": {"c": 2}}\n    var v1 = {"c": 3, "n": {"c": 4}}\n'
                '    var v2 = {"c": 0, "n": {"c": 5}}\n    var v3 = {"c": 6, "n": {"c": 7}}\n%s%s}\n') % (index, body, tail)


RANDOM_PREAMBLE = '''
fn add(c, k) {
    var d = c
    d["c"] = k
    return d
}

fn keep2(c, hh) {
    hh.push(c)
    return c
}
'''


def random_source(seed, programs=40, length=14):
    rng = random.Random(seed)
    parts = [HEADER, RANDOM_PREAMBLE]
    for i in range(programs):
        parts.append(Gen(rng).program(i, rng.randrange(6, length)))
    parts.append("\n".join("p%d()" % i for i in range(programs)) + "\n")
    return "".join(parts)


class BuilderCase(V3Case):
    def run_with_stress(self, binary, stress):
        env = dict(EMPTY_ENV)
        if stress:
            env["YUMI_GC_STRESS"] = str(stress)
        return subprocess.run([str(binary)], capture_output=True, text=True, env=env, cwd="/", timeout=300)

    def same(self, text, name, stress=(None, 3)):
        source = self.snippet(text, name)
        reference = run_reference(source)
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        for s in stress:
            native = self.run_with_stress(binary, s)
            self.assertEqual(same_text(native.stdout), same_text(reference.stdout), "%s stress=%s" % (name, s))
            self.assertEqual(native.returncode, reference.returncode, native.stderr[:300])
            self.assertEqual(same_text(first_line(native.stderr)), same_text(first_line(reference.stderr)))
        return reference


class AliasingTests(BuilderCase):
    def test_scenarios_match_the_reference(self):
        reference = self.same(HEADER + SCENARIOS, "scenarios")
        self.assertEqual(reference.returncode, 0, reference.stderr)
        self.assertGreater(len(reference.stdout.splitlines()), 20)

    def test_unoptimised_binary_matches_too(self):
        source = self.snippet(HEADER + SCENARIOS, "scenarios_noopt")
        reference = run_reference(source)
        binary = self.build_v3(source, "scenarios_noopt", extra=("--no-opt",))
        self.assertEqual(same_text(run_native(binary).stdout), same_text(reference.stdout))

    def test_random_programs_seed_1(self):
        self.same(random_source(1), "random1")

    def test_random_programs_seed_2(self):
        self.same(random_source(2), "random2")

    def test_random_programs_seed_3(self):
        self.same(random_source(3), "random3")


COPIES = '''import std.collections as collections
native_gc()
let before = native_mem_stats()["collection_copies"]
var h = collections.list_builder()
h.push({})
var i = 0
while i < %(n)d {
    var c = h.pop()
    c[str(i)] = i
    h.push(c)
    i = i + 1
}
print(len(h.get(0)), native_mem_stats()["collection_copies"] - before)
'''

COPIES_NESTED = '''import std.collections as collections
let before = native_mem_stats()["collection_copies"]
let h = collections.list_builder()
h.push({"rows": [[0], [0]], "n": 0})
var i = 0
while i < 3000 {
    var c = h.pop()
    c["n"] = c["n"] + 1
    c["rows"][i %% 2][0] = i
    h.push(c)
    i = i + 1
}
print(h.get(0)["n"], h.get(0)["rows"], native_mem_stats()["collection_copies"] - before)
'''


class CostTests(BuilderCase):
    """The cost model: a pop / write / push round trip performs no copy-on-write copy (native-only counters, so no reference run)."""

    def test_round_trip_makes_no_copies(self):
        binary = self.build_v3(self.snippet(COPIES % {"n": 6000}, "copies"), "copies")
        done = run_native(binary)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "6000 0\n")

    def test_nested_round_trip_makes_no_copies(self):
        binary = self.build_v3(self.snippet(COPIES_NESTED % (), "copies_nested"), "copies_nested")
        done = run_native(binary)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "3000 [[2998], [2999]] 0\n")

    def test_the_repro_of_the_note_is_fast(self):
        import time
        binary = self.build_v3(self.snippet(COPIES % {"n": 60000}, "copies_big"), "copies_big")
        start = time.perf_counter()
        done = run_native(binary)
        elapsed = time.perf_counter() - start
        self.assertEqual(done.stdout, "60000 0\n")
        self.assertLess(elapsed, 2.0)          # quadratic behaviour needs about 70 s for 60,000 writes

    def test_aliased_container_still_copies_once(self):
        text = ("import std.collections as collections\nlet h = collections.list_builder()\nvar a = {\"x\": 1}\nh.push(a)\n"
                "let before = native_mem_stats()[\"collection_copies\"]\nvar c = h.pop()\nc[\"y\"] = 2\nc[\"z\"] = 3\n"
                "print(a, c, native_mem_stats()[\"collection_copies\"] - before)\n")
        done = run_native(self.build_v3(self.snippet(text, "alias_copy"), "alias_copy"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.rstrip().endswith(" 1"), done.stdout)
        self.assertEqual(done.stdout.count("y"), 1, done.stdout)       # `a` was not changed, only the copy `c` has the new keys


if __name__ == "__main__":
    unittest.main()

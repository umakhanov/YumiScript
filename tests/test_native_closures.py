"""Stage G: function values, closures and default parameters in profile v3 (design: docs/stages/g.md, "G-2").

Every program is compiled by the native backend, run natively (also under a garbage collector that runs at every 3rd allocation) and compared with
the Python reference: stdout, exit status and the first line of stderr (without the `FILE:LINE:COL: ` prefix).  Not compared: printing a function
value (the reference shows a Python dataclass repr, the native binary and the Rust VM show `<function>`; tested separately).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_closures
"""
import subprocess
import unittest

from test_native_backend import EMPTY_ENV, check_elf, compile_program, run_native, run_reference
from test_native_v3 import V3Case, first_line, same_text, strip_positions

HEADER = "import std.collections as collections\n"


class ClosureCase(V3Case):
    def run_with_stress(self, binary, stress):
        env = dict(EMPTY_ENV)
        if stress:
            env["YUMI_GC_STRESS"] = str(stress)
        return subprocess.run([str(binary)], capture_output=True, text=True, env=env, cwd="/", timeout=300)

    def same(self, text, name, stress=(None, 3), status=0):
        source = self.snippet(text, name)
        reference = run_reference(source)
        self.assertEqual(reference.returncode, status, "reference: " + reference.stderr[:300])
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        for s in stress:
            native = self.run_with_stress(binary, s)
            self.assertEqual(same_text(native.stdout), same_text(reference.stdout), "%s stress=%s" % (name, s))
            self.assertEqual(native.returncode, reference.returncode, native.stderr[:300])
            self.assertEqual(same_text(first_line(native.stderr)), same_text(first_line(reference.stderr)))
        return reference

    def refuses(self, text, name, reason):
        source = self.snippet(text, name)
        done = compile_program(source, self.tmp / name, ("--profile=v3",))
        self.assertNotEqual(done.returncode, 0)
        self.assertRegex(done.stderr, r"unsupported|\.yus:\d+:\d+: ")      # a limit of the compiler, or a mistake with its place
        self.assertIn(reason, done.stderr)
        self.assertFalse((self.tmp / name).exists())


BASIC = HEADER + r'''
fn sq(x) { return x * x }
fn twice(f, x) { return f(f(x)) }
fn compose(f, g) { return fn(x) => f(g(x)) }
fn make_adder(n) { return fn(x) => x + n }
fn make_counter() {
    var n = 0
    fn inc() {
        n = n + 1
        return n
    }
    return inc
}
fn apply_all(fs, x) {
    var out = []
    for f in fs { out = out + [f(x)] }
    return out
}
fn pick(flag) {
    if flag { return fn(a) => a + 1 }
    return fn(a) => a - 1
}

let inc1 = fn(x) => x + 1
print(inc1(1), inc1(inc1(1)))
print(twice(inc1, 5), twice(sq, 3), twice(fn(v) => v * 2, 7))
let add5 = make_adder(5)
let add10 = make_adder(10)
print(add5(1), add10(1), make_adder(100)(1))
let c1 = make_counter()
let c2 = make_counter()
print(c1(), c1(), c1(), c2(), c1())
print(compose(inc1, sq)(4), compose(sq, inc1)(4))
print(apply_all([inc1, sq, add5, fn(x) => -x], 6))
print(pick(true)(10), pick(false)(10))
let s = sq
print(s(9))
let ops = {"add": fn(a, b) => a + b, "neg": fn(a) => -a, "sq": sq}
print(ops["add"](1, 2), ops["neg"](5), ops["sq"](7))
let lst = [fn() => 1, fn() => 2, add5]
print(lst[0](), lst[1](), lst[2](0))
fn call0(f) { return f() }
print(call0(fn() => "zero"), call0(lst[1]))
let three = fn(a, b, c) => a * 100 + b * 10 + c
print(three(1, 2, 3))
let seven = fn(a, b, c, d, e, f, g) => a + b * 2 + c * 3 + d * 4 + e * 5 + f * 6 + g * 7
print(seven(1, 1, 1, 1, 1, 1, 1), seven(1, 2, 3, 4, 5, 6, 7))
let nested = fn(a) => fn(b) => fn(c) => a + b + c
print(nested(1)(2)(3))
let strs = fn(s) => s + "!"
print(strs("hi"), strs(strs("a")))
fn id(x) { return x }
print(id(id)(id)(3))
fn run_twice(f) {
    f()
    f()
}
var hits = 0
run_twice(fn() => 0)
print("done")
'''

CAPTURE = HEADER + r'''
// closures see variables, not values
var g = 1
fn get_g() { return g }
g = 2
print(get_g())

fn t_mutate_after() {
    var x = 1
    let f = fn() => x
    x = 2
    print(f())
    x = x + 40
    print(f())
}

fn t_shared_state() {
    var total = 0
    fn get() { return total }
    fn bump() {
        total = total + 1
        return total
    }
    bump()
    bump()
    print(get(), total)
    total = 100
    print(get(), bump())
}

fn t_loop_for() {
    var fs = []
    for i in range(4) { fs = fs + [fn() => i * i] }
    print(fs[0](), fs[1](), fs[2](), fs[3]())
    var gs = []
    for w in ["a", "b", "c"] {
        let up = w + w
        gs = gs + [fn() => up + w]
    }
    print(gs[0](), gs[1](), gs[2]())
}

fn t_loop_while() {
    var fs = []
    var j = 0
    while j < 3 {
        let k = j
        fs = fs + [fn() => k + j]
        j = j + 1
    }
    print(fs[0](), fs[1](), fs[2]())
    var counters = []
    var n = 0
    while n < 3 {
        var c = n * 10
        fn step() {
            c = c + 1
            return c
        }
        counters = counters + [step]
        n = n + 1
    }
    print(counters[0](), counters[0](), counters[1](), counters[2](), counters[2]())
}

fn t_container() {
    var lst = [1, 2]
    let f = fn() => lst
    lst[0] = 9
    print(f())
    lst = [5]
    print(f())
    lst = lst + [6]
    print(f(), len(lst))
    let before = f()
    lst[1] = 99
    print(before, f(), lst)
    var m = {"a": 1}
    let readm = fn() => m
    let snap = m
    m["b"] = 2
    print(readm(), snap, m)
    let h = collections.list_builder()
    let push = fn(v) => h.push(v)
    push(1)
    push(2)
    print(h.to_list(), h.len())
}

fn t_deep() {
    var a = 1
    fn mid() {
        var b = 10
        fn inner() {
            a = a + 1
            b = b + 1
            return a * 100 + b
        }
        return inner
    }
    let i = mid()
    print(i(), i(), a)
    let j = mid()
    print(j(), i())
}

fn t_recursion() {
    fn fib(n) {
        if n < 2 { return n }
        return fib(n - 1) + fib(n - 2)
    }
    print(fib(15))
    let fact = fn(n) => n < 2 or n * fact(n - 1)
    fn fact2(n) {
        if n < 2 { return 1 }
        return n * fact2(n - 1)
    }
    print(fact2(10))
    fn even(n) {
        if n == 0 { return true }
        return odd(n - 1)
    }
    fn odd(n) {
        if n == 0 { return false }
        return even(n - 1)
    }
    print(even(10), odd(7), even(7))
    let down = fn(n) => n
    var depth = 0
    fn deep(n) {
        depth = depth + 1
        if n == 0 { return 0 }
        return 1 + deep(n - 1)
    }
    print(deep(60), depth)
}

fn t_params_captured(a, b) {
    let f = fn() => a + b
    let g = fn(k) => a * k
    print(f(), g(3))
    return fn() => a - b
}

fn t_sibling_order() {
    fn first() { return second() + 1 }
    fn second() { return 10 }
    print(first())
    let late = fn() => later_defined()
    fn later_defined() { return "late" }
    print(late())
}

fn t_catch_capture() {
    var fs = []
    for i in range(2) {
        try {
            throw "boom" + str(i)
        } catch e {
            fs = fs + [fn() => e]
        }
    }
    print(fs[0](), fs[1]())
}

fn t_closure_in_closure_list() {
    var acc = []
    let adder = fn(x) => fn(y) => fn() => acc + [x + y]
    let f = adder(1)(2)
    acc = [0]
    print(f())
    acc = [7, 7]
    print(f())
}

t_mutate_after()
t_shared_state()
t_loop_for()
t_loop_while()
t_container()
t_deep()
t_recursion()
let after = t_params_captured(10, 3)
print(after())
t_sibling_order()
t_catch_capture()
t_closure_in_closure_list()

var top = []
for i in range(3) { top = top + [fn() => i + 100] }
print(top[0](), top[2]())
var gcount = 0
fn bump_global() {
    gcount = gcount + 1
}
bump_global()
bump_global()
print(gcount)
let selfref = fn(n) => n == 0 or selfref(n - 1)
print(selfref(5))
'''

DEFAULTS = HEADER + r'''
fn d1(a, b = 1) { return [a, b] }
fn d2(a, b = 1, c = a + b) { return [a, b, c] }
fn d3(a = 5) { return a }
var dv = 10
fn d4(a = dv, b = dv + 1) { return [a, b] }
fn d5(a, b = [1, 2], c = {"k": a}) { return [a, b, c] }
fn d6(x: int, y: int = 3) -> int { return x * y }
fn d7(s = "x", n = 2) { return s * n }
var calls = 0
fn tick() {
    calls = calls + 1
    return calls
}
fn d8(a = tick()) { return a }

print(d1(1), d1(1, 2))
print(d2(1), d2(1, 5), d2(1, 5, 0))
print(d3(), d3(8))
print(d4(), d4(1), d4(1, 2))
dv = 20
print(d4())
print(d5(1), d5(1, [9]), d5(1, [9], {}))
print(d6(2), d6(2, 5))
print(d7(), d7("ab"), d7("ab", 3))
print(d8(), d8(), d8(100), d8(), calls)

// through function values
let f1 = d1
let f2 = d2
let f3 = d3
print(f1(7), f1(7, 8), f2(1), f2(1, 2), f2(1, 2, 3), f3(), f3(4))
let lam = fn(a, b = 10, c = a + b) => [a, b, c]
print(lam(1), lam(1, 2), lam(1, 2, 3))
let lam2 = fn(a = 1) => a * 2
print(lam2(), lam2(21))
fn make(base, step = 1) {
    return fn(n = 1, m = step) => base + n * m
}
let m1 = make(100)
let m2 = make(100, 5)
print(m1(), m1(2), m1(2, 3), m2(), m2(2), m2(2, 3))
fn nest(a, b = 2) {
    fn inner(x, y = a + b) { return x + y }
    return [inner(1), inner(1, 1)]
}
print(nest(1), nest(1, 5))
fn use(f) { return [f(), f(2)] }
print(use(fn(a = 7) => a), use(d3))

// defaults and errors
try {
    let bad = d6("s")
    print(bad)
} catch e {
    print("caught", e)
}
fn d9(a: int = "no") { return a }
try {
    print(d9())
} catch e {
    print("caught", e)
}
print(d9(3))
try {
    print(f2())
} catch e {
    print("caught", e)
}
try {
    print(f1(1, 2, 3))
} catch e {
    print("caught", e)
}
try {
    print(lam())
} catch e {
    print("caught", e)
}
'''

ERRORS = HEADER + r'''
fn two(a, b) { return a + b }
fn t(thunk) {
    try {
        print(thunk())
    } catch e {
        print("caught", e)
    }
}
let one = fn(a) => a
let none = fn() => 1
let two_v = two
t(fn() => one(1, 2))
t(fn() => one())
t(fn() => none(1))
t(fn() => two_v(1))
t(fn() => two_v(1, 2, 3))
let x = 5
t(fn() => x(1))
let nothing = null
t(fn() => nothing())
let items = [1, 2]
t(fn() => items[0](1))
t(fn() => "text"(1))
let typed = fn(a: int) => a
t(fn() => typed("s"))
let ret_typed = fn(a) -> int => a
t(fn() => ret_typed("s"))
t(fn() => ret_typed(4))
fn boom() { throw "from callee" }
let b = boom
t(fn() => b())
t(fn() => [1, 2](0))
'''

UNCAUGHT_ARITY = "let f = fn(a) => a\nprint(f(1, 2))\n"
UNCAUGHT_NOT_CALLABLE = "let x = 5\nprint(x(1))\n"
UNCAUGHT_MISSING = "fn g(a, b) { return a }\nlet h = g\nprint(h(1))\n"

VALUES = HEADER + r'''
// value semantics across closures and function values
fn modify(c) {
    var d = c
    d["k"] = 1
    return d
}
fn t_args() {
    let m = {"a": 0}
    let f = modify
    let r = f(m)
    print(m, r)
    let g = fn(c) => modify(c)
    let r2 = g(r)
    print(r, r2)
}
fn t_captured_container() {
    let a = [1, 2, 3]
    let f = fn() => a
    var b = f()
    b[0] = 99
    print(a, b, f())
    var m = {"x": [1]}
    let get = fn() => m
    var copy = get()
    copy["x"] = [2]
    print(m, copy, get())
    m["x"] = [3]
    print(m, copy, get())
}
fn t_return_container() {
    let make = fn() => [1, 2]
    var a = make()
    var b = make()
    a[0] = 7
    print(a, b, make())
}
fn t_store_in_builder() {
    let h = collections.list_builder()
    var c = {"n": 0}
    let bump = fn(m) => modify(m)
    h.push(c)
    var popped = h.pop()
    popped["n"] = 5
    print(c, popped)
    h.push(bump(c))
    print(h.to_list(), c)
}
fn t_shared_cell() {
    var items = [1]
    let add = fn(v) => items + [v]
    let view = fn() => items
    items = add(2)
    let snap = view()
    items = add(3)
    print(snap, view(), items)
}
t_args()
t_captured_container()
t_return_container()
t_store_in_builder()
t_shared_cell()
'''

EQUALITY = HEADER + r'''
let f = fn(a) => a
let g = fn(a) => a
fn named(a) { return a }
let n1 = named
let n2 = named
print(f == f, f == g, f != g, n1 == n2, n1 == f)
let m = {f: 1}
print(len(m))
let fs = [f, g]
print(fs[0] == f, fs[1] == f, fs == [f, g], fs == [g, f])
if f { print("truthy") }
print(not f)
'''


class ProgramTests(ClosureCase):
    def test_basics(self):
        self.same(BASIC, "basic")

    def test_capture_by_variable_and_cells(self):
        reference = self.same(CAPTURE, "capture")
        self.assertIn("3 4 5", reference.stdout)

    def test_default_parameters(self):
        self.same(DEFAULTS, "defaults")

    def test_call_errors_are_catchable_with_the_reference_texts(self):
        self.same(ERRORS, "errors")

    def test_value_semantics_with_function_values(self):
        self.same(VALUES, "values")

    def test_equality_truthiness_and_keys(self):
        self.same(EQUALITY, "equality")

    def test_uncaught_arity_error(self):
        self.same(UNCAUGHT_ARITY, "unc_arity", status=1)

    def test_uncaught_not_callable(self):
        self.same(UNCAUGHT_NOT_CALLABLE, "unc_callable", status=1)

    def test_uncaught_missing_argument_through_a_value(self):
        self.same(UNCAUGHT_MISSING, "unc_missing", status=1)

    def test_unoptimised_binary_matches_too(self):
        source = self.snippet(CAPTURE, "capture_noopt")
        reference = run_reference(source)
        binary = self.build_v3(source, "capture_noopt", extra=("--no-opt",))
        self.assertEqual(same_text(run_native(binary).stdout), same_text(reference.stdout))


class SmallPrograms(ClosureCase):
    """Many tiny programs in one binary each (a program per case would be too slow to compile one by one): `cases` run in order."""

    CASES = [
        ("let f = fn() => 7\nprint(f())", "7"),
        ("let f = fn(a, b) => a - b\nprint(f(10, 3))", "7"),
        ("fn k(x) { return fn() => x }\nlet a = k(1)\nlet b = k(2)\nprint(a(), b(), a())", "1 2 1"),
        ("var x = 1\nlet f = fn() => x\nx = 5\nprint(f())", "5"),
        ("var l = []\nfor i in range(3) {\n    l = l + [fn() => i]\n}\nprint(l[0](), l[1](), l[2]())", "0 1 2"),
        ("fn f(g) { return g(1) }\nprint(f(fn(x) => x + 1))", "2"),
        ("fn f(n) { return n + 1 }\nlet g = f\nlet h = g\nprint(h(1))", "2"),
        ("fn f(a, b = 2) { return a * b }\nlet g = f\nprint(g(3), g(3, 3))", "6 9"),
        ("let m = {\"f\": fn(x) => x * 2}\nprint(m[\"f\"](21))", "42"),
        ("let f = fn(x) => fn(y) => x * y\nprint(f(6)(7))", "42"),
        ("var n = 0\nfn inc() { n = n + 1 }\ninc()\ninc()\nprint(n)", "2"),
        ("fn outer() {\n    var n = 0\n    fn inc() {\n        n = n + 1\n    }\n    inc()\n    inc()\n    return n\n}\nprint(outer())", "2"),
        ("fn outer() {\n    var s = \"\"\n    for ch in [\"a\", \"b\"] {\n        fn add() {\n            s = s + ch\n        }\n        add()\n        add()\n    }\n    return s\n}\nprint(outer())", "aabb"),
        ("let f = fn(a: int, b: int = 2) -> int => a + b\nprint(f(1), f(1, 1))", "3 2"),
        ("fn f() { return fn() => fn() => 3 }\nprint(f()()())", "3"),
        ("let xs = [1, 2, 3]\nlet f = fn(i) => xs[i]\nprint(f(0), f(2))", "1 3"),
        ("fn fold(xs, f, acc) {\n    var r = acc\n    for x in xs { r = f(r, x) }\n    return r\n}\nprint(fold([1, 2, 3, 4], fn(a, b) => a + b, 0), fold([\"a\", \"b\"], fn(a, b) => a + b, \"\"))", "10 ab"),
        ("fn map(xs, f) {\n    var out = []\n    for x in xs { out = out + [f(x)] }\n    return out\n}\nprint(map([1, 2, 3], fn(x) => x * x))", "[1, 4, 9]"),
        ("fn filter(xs, p) {\n    var out = []\n    for x in xs {\n        if p(x) { out = out + [x] }\n    }\n    return out\n}\nprint(filter([1, 2, 3, 4, 5, 6], fn(x) => x % 2 == 0))", "[2, 4, 6]"),
        ("fn f(x) {\n    let g = fn() => x\n    return g\n}\nprint(f(\"a\")(), f(1.5)(), f([1])(), f(null)())", "a 1.5 [1] null"),
        ("let f = fn(x) => x and 1 or 2\nprint(f(true), f(false))", "true true"),
        ("fn f(n) {\n    var out = []\n    var i = 0\n    while i < n {\n        let sq = i * i\n        out = out + [fn() => sq]\n        i = i + 1\n    }\n    return out\n}\nlet fs = f(4)\nprint(fs[3](), fs[1]())", "9 1"),
        ("fn f() {\n    var a = [1]\n    let g = fn() => a\n    a[0] = 2\n    let x = g()\n    a[0] = 3\n    return [x, g(), a]\n}\nprint(f())", "[[2], [3], [3]]"),
        ("fn f(c) {\n    let g = fn() => c\n    var d = c\n    d[0] = 9\n    return [g(), d]\n}\nprint(f([1]))", "[[1], [9]]"),
        ("let a = fn() => 1\nlet b = a\nprint(a == b)", "true"),
        ("fn f(x = 1, y = x + 1, z = y + 1) { return [x, y, z] }\nprint(f(), f(5), f(5, 1), f(5, 1, 0))", "[1, 2, 3] [5, 6, 7] [5, 1, 2] [5, 1, 0]"),
        ("let f = fn() => [1, 2, 3]\nlet g = fn(l) => l[1]\nprint(g(f()))", "2"),
        ("fn f(a) { return a }\nfn g() { return f }\nprint(g()(8))", "8"),
        ("let fs = {\"a\": fn() => 1}\nlet k = \"a\"\nprint(fs[k]())", "1"),
        ("fn f(n) {\n    if n == 0 { return fn() => \"end\" }\n    let inner = f(n - 1)\n    return fn() => inner() + str(n)\n}\nprint(f(3)())", "end123"),
        ("var log = []\nfn rec(s) { log = log + [s] }\nlet w = fn(s) => rec(s + \"!\")\nw(\"a\")\nw(\"b\")\nprint(log)", "[a!, b!]"),
        ("fn f(a, b = 1) { return a + b }\nfn g(h) { return h(1) + h(1, 5) }\nprint(g(f))", "8"),
        ("fn f() {\n    try {\n        let g = fn() => 1 + \"x\"\n        g()\n    } catch e {\n        return \"caught\"\n    }\n}\nprint(f())", "caught"),
        ("let f = fn(s) => s * 2\nprint(f(\"ab\"), f(21))", "abab 42"),
        ("fn f(n: int) -> int { return n }\nlet g = f\ntry { g(\"s\") } catch e { print(\"bad\") }", "bad"),
        ("let f = fn() => 1\nvar r = []\nfor i in range(3) { r = r + [f()] }\nprint(r)", "[1, 1, 1]"),
    ]

    def test_cases(self):
        # each case is wrapped in a function so that names do not collide; `fn` statements inside it are nested functions
        parts = [HEADER]
        for i, (body, out) in enumerate(self.CASES):
            indented = "\n".join("    " + line for line in body.splitlines())
            parts.append("fn case%d() {\n%s\n}\n" % (i, indented))
        parts.append("\n".join("case%d()" % i for i in range(len(self.CASES))) + "\n")
        reference = self.same("".join(parts), "small")
        lines = reference.stdout.splitlines()
        self.assertEqual(len(lines), len(self.CASES))
        for (body, out), line in zip(self.CASES, lines):
            self.assertEqual(line, out, body)


LIB = r'''
fn make(n) { return fn(x) => x + n }
fn d(a, b = 2, c = a + b) { return [a, b, c] }
fn counter() {
    var n = 0
    fn inc() {
        n = n + 1
        return n
    }
    return inc
}
fn apply(f, v) { return f(v) }
var state = 10
fn bump() {
    state = state + 1
    return state
}
'''

MAIN_WITH_IMPORT = r'''
import "lib.yus" as lib
let add3 = lib.make(3)
print(add3(4), lib.make(10)(1))
print(lib.d(1), lib.d(1, 5), lib.d(1, 5, 0))
let c = lib.counter()
let c2 = lib.counter()
print(c(), c(), c2())
print(lib.apply(fn(v) => v * 2, 21), lib.apply(add3, 0))
fn local(k) { return fn() => lib.bump() + k }
print(local(100)(), local(0)(), lib.state)
'''


class ModuleTests(ClosureCase):
    def test_closures_and_defaults_across_modules(self):
        (self.tmp / "lib.yus").write_text(LIB)
        reference = self.same(MAIN_WITH_IMPORT, "importer")
        self.assertIn("7 11", reference.stdout)


class Refusals(ClosureCase):
    """What is still outside the profile ends with a compile-time `unsupported` reason, never with a wrong answer."""

    def test_named_arguments(self):
        # phase 4: named arguments compile (tests/test_native_named.py); what stays refused is a name the function does not have
        self.refuses("fn f(a, b = 2) { return a + b }\nprint(f(1, c = 5))\n", "named_args", "f: unknown argument c")

    def test_the_old_unsupported_lambda_example_compiles_now(self):
        from test_native_v3 import V3
        done = run_native(self.build_v3(V3 / "unsupported_lambda.yus", "old_lambda"))
        self.assertEqual(done.stdout, "1\n")

    def test_printing_a_function_value_is_native_only(self):
        # the Python reference prints a dataclass repr; the native binary prints what the Rust VM prints
        source = self.snippet("let f = fn(a) => a\nfn g() { return 1 }\nprint(f)\nprint(g == g)\nprint([f])\nprint(str(f))\n", "print_fn")
        done = run_native(self.build_v3(source, "print_fn"))
        self.assertEqual(done.stdout, "<function>\ntrue\n[<function>]\n<function>\n")


if __name__ == "__main__":
    unittest.main()

"""Differential tests: the independent Rust runtime (`native_runtime/`, binary `yumiscript-rt`) against the Python reference.
The same `.ybc` file is run by both; stdout, exit status and the first error line must be identical. Programs outside the
Rust subset must stop with exit status 3, never print a different answer."""
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

import nativebuild
from test_workflow import CLI

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")


def compile_program(directory, source, name="p"):
    path = Path(directory) / f"{name}.yus"
    path.write_text(source, encoding="utf-8")
    out = Path(directory) / f"{name}.ybc"
    done = subprocess.run([*CLI, "compile", str(path), "-o", str(out)], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if done.returncode:
        raise AssertionError("reference compile failed: " + done.stderr)
    return out


@unittest.skipUnless(CARGO, "cargo is not installed")
class Differential(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.binary, _ = nativebuild.binaries()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def both(self, source, max_steps=None):
        directory = tempfile.mkdtemp(dir=self.tmp.name)
        ybc = compile_program(directory, source)
        extra = ["--max-steps", str(max_steps)] if max_steps else []
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        ref = subprocess.run([*CLI, "run", str(ybc), *extra], capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)
        rust = subprocess.run([str(self.binary), *extra, str(ybc)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        return ref, rust

    def same(self, source, max_steps=None):
        ref, rust = self.both(source, max_steps)
        self.assertEqual(rust.stdout, ref.stdout, source)
        self.assertEqual(rust.returncode, ref.returncode, (rust.stderr, ref.stderr))
        if ref.returncode:
            wanted = ref.stderr.splitlines()[0]
            # The reference inherits Python's wording; yumiscript-rt uses the current one (3.13).
            if sys.version_info < (3, 13) and wanted.endswith(": float modulo"):
                wanted += " by zero"
            if sys.version_info < (3, 11) and wanted.endswith(": integer division or modulo by zero"):
                wanted = wanted.replace("integer division or modulo by zero", "integer modulo by zero")
            self.assertEqual(rust.stderr.splitlines()[0], wanted)
        return ref

    def test_recursion_loops_and_closures(self):
        self.same('''
fn fib(n) {
    if n < 2 { return n }
    return fib(n - 1) + fib(n - 2)
}
fn make(k) { return fn(x) => x + k }
fn counter() {
    var n = 0
    fn inc() { n = n + 1
        return n }
    return inc
}
var total = 0
for i in range(5) { total = total + i }
for v in [1, 2, 3, 4] {
    if v == 2 { continue }
    if v == 4 { break }
    total = total + v
}
let add2 = make(2)
let c = counter()
c()
c()
print(total, fib(15), add2(5), c(), fib(0), fib(1))
var k = 0
while k < 3 { k = k + 1 }
print(k)
''')

    def test_collections_and_text(self):
        self.same('''
var xs = [1, 2, 3]
xs[0] = 9
xs[-1] = 7
var m = {"a": 1, "b": [1, 2]}
m["c"] = 3
m["a"] = 10
var nested = [[1, 2], [3, 4]]
nested[1][0] = 99
print(xs, m, nested, len(xs), len(m), len("héllo wörld"), "ab" * 3, [0] * 3, [1] + [2, 3], xs[-2], "héllo"[1], m["b"][1])
print("a" < "b", "b" < "a", [1, 2] == [1, 2], {"x": 1} == {"x": 1}, null == null, 1 == 1.0, true == 1, "x" == "x")
print(append([1], 2), max([3, 9, 4]), min(4, 2, 8), sum([1, 2, 3]), abs(-7), str(12), str([1, "a"]), str(null))
for ch in "añb" { print(ch) }
for k in {"p": 1, "q": 2} { print(k) }
print(range(3), len(range(2, 10, 3)), [1, 2][true])
''')

    def test_numbers_and_float_text(self):
        self.same('''
print(0.1 + 0.2, 1 / 3, 7 / 2, 10 / 5, 2 ** 10, 2 ** -2, 7 % 3, -7 % 3, 7 % -3, 7.5 % 2, -7.5 % 2)
print(10.0 ** 21, 10.0 ** 16, 10.0 ** 15, 123456789012345.0, 1 / 10000, 1 / 100000, 0.00012345, 1.5 * 10.0 ** 300, -0.0, 10.0 ** -323, 1.7976931348623157 * 10.0 ** 308)
print(int(3.9), int(-3.9), int("42"), int(" -7 "), float("2.5"), float(3), round(2.5), round(3.5), round(-0.5), round(7), 3 * 1.5)
print(1 < 2.5, 3 >= 3, 2.0 > 1, -(-4), -2.5, +3, not 0, not 1, 10 ** 15, 3 ** 0.5)
print(9223372036854775807, -9223372036854775807 - 1, 3 - 5, true + true, 5 * true)
''')

    def test_errors_have_the_same_first_line(self):
        cases = ["print(1 / 0)", "print(1 % 0)", "print(nope)", "let a = 1\na = 2", "print([1][5])", "print({\"a\": 1}[\"b\"])",
                 "fn f(a, b) { return a }\nprint(f(1))", "fn f(a) { return a }\nprint(f(1, 2))", "print(1 + \"a\")", "print(\"a\" + 1)",
                 "print(1 < \"a\")", "print(3(4))", "print(len(5))", "print(int(\"x\"))", "let l = [1]\nl[\"a\"] = 2", "print(\"abc\"[9])",
                 "print({[1]: 2})", "print(float(\"zz\"))", "print(range(0, 5, 0))", "print(2 ** 0.5 + 0.0 % 0)", "print(0 ** -1)"]
        for source in cases:
            with self.subTest(source=source):
                ref = self.same(source)
                self.assertEqual(ref.returncode, 1, source)

    def test_budgets_match_the_reference(self):
        ref = self.same("fn f(n) { return f(n + 1) }\nprint(f(0))")
        self.assertIn("VM call frame limit exceeded", ref.stderr)
        ref = self.same("var i = 0\nwhile true { i = i + 1 }", max_steps=1000000)      # no limit without the option since 1.0
        self.assertIn("VM instruction limit exceeded", ref.stderr)
        self.same("var i = 0\nwhile i < 100 { i = i + 1 }\nprint(i)", max_steps=300)
        self.same("var i = 0\nwhile i < 100 { i = i + 1 }\nprint(i)", max_steps=2000)

    EXCEPTION_CASES = {
        'basic_catch': 'try { print(1 / 0) } catch e { print("caught", e) }\nprint("after")',
        'throw_value': 'try { throw "boom" } catch e { print(e) }',
        'throw_list': 'try { throw [1, 2] } catch e { print(e) }',
        'uncaught_throw': 'throw "bad"',
        'uncaught_throw_num': 'print(1)\nthrow 42',
        'finally_runs': 'try { print("a") } finally { print("f") }\nprint("end")',
        'finally_with_error': 'try { try { print(1 / 0) } finally { print("cleanup") } } catch e { print("outer", e) }',
        'catch_finally': 'try { throw "x" } catch e { print("c", e) } finally { print("f") }',
        'nested': 'try { try { throw "inner" } catch e { print("1", e); throw "second" } } catch f { print("2", f) }',
        'rethrow': 'try { try { throw "a" } catch e { throw e } } catch z { print("got", z) }',
        'error_in_catch': 'try { try { throw 1 } catch e { print(1 / 0) } finally { print("fin") } } catch g { print("outer", g) }',
        'error_in_finally': 'try { try { print("body") } finally { throw "from finally" } } catch e { print(e) }',
        'finally_replaces': 'try { try { throw "first" } finally { throw "second" } } catch e { print(e) }',
        'return_in_try': 'fn f() {\n    try { return 1 } finally { print("fin") }\n    return 2\n}\nprint(f())',
        'return_in_finally_overrides': 'fn f() {\n    try { return 1 } finally { return 2 }\n}\nprint(f())',
        'return_in_catch': 'fn f() {\n    try { throw "x" } catch e { return e }\n    return "no"\n}\nprint(f())',
        'break_in_try': 'for i in range(5) {\n    try {\n        if i == 2 { break }\n        print(i)\n    } finally { print("f", i) }\n}\nprint("done")',
        'continue_in_try': 'for i in range(4) {\n    try {\n        if i == 1 { continue }\n        print("b", i)\n    } finally { print("f", i) }\n}',
        'break_in_finally': 'for i in range(3) {\n    try { print("t", i) } finally { if i == 1 { break } }\n}\nprint("x")',
        'while_break': 'var i = 0\nwhile true {\n    i = i + 1\n    try { if i > 3 { break } } finally { print("f", i) }\n}\nprint(i)',
        'nested_loops': 'for a in range(2) {\n    for b in range(3) {\n        try {\n            if b == 1 { continue }\n            if b == 2 { break }\n            print(a, b)\n        } finally { print("f", a, b) }\n    }\n}',
        'try_in_function_in_loop': 'fn g(x) {\n    try {\n        if x == 1 { throw "one" }\n        return x\n    } catch e { return e }\n}\nfor i in range(3) { print(g(i)) }',
        'error_from_called_function': 'fn bad() { return 1 / 0 }\ntry { bad() } catch e { print(e) }',
        'deep_unwind': 'fn a() { return b() }\nfn b() { return c() }\nfn c() { throw "deep" }\ntry { a() } catch e { print(e) }\nprint("ok")',
        'scope_of_catch_var': 'try { throw 5 } catch e { print(e + 1) }\nprint("e" == "e")',
        'catch_var_shadow': 'let e = "outer"\ntry { throw "inner" } catch e { print(e) }\nprint(e)',
        'mutate_in_try': 'var n = 0\ntry { n = 5\nthrow "x" } catch e { n = n + 1 }\nprint(n)',
        'finally_after_catch_throw': 'try { try { throw 1 } catch e { throw 2 } finally { print("f") } } catch g { print(g) }',
        'error_message_text': 'try { print(nope) } catch e { print(e) }',
        'index_error': 'try { print([1][5]) } catch e { print(e) }',
        'throw_in_loop': 'for i in range(3) {\n    try {\n        if i == 1 { throw i }\n        print("ok", i)\n    } catch e { print("caught", e) }\n}',
        'limit_not_catchable': 'var i = 0\ntry { while true { i = i + 1 } } catch e { print("never") }',
        'limit_in_deep_try': 'fn r(n) { try { return r(n + 1) } catch e { print("no") } }\nprint(r(0))',
        'finally_skipped_when_budget_out': 'try { while true { } } finally { print("fin") }',
        'throw_null': 'try { throw null } catch e { print(e) }',
        'throw_map': 'try { throw {"a": 1} } catch e { print(e["a"]) }',
        'try_expression_value_after': 'var r = 0\nfor i in range(3) {\n    try { r = r + i } finally { r = r + 10 }\n}\nprint(r)',
        'return_from_nested_try_in_loop': 'fn f() {\n    for i in range(5) {\n        try {\n            try { if i == 2 { return i } } finally { print("in", i) }\n        } finally { print("out", i) }\n    }\n    return -1\n}\nprint(f())',
    }

    def test_exceptions_match_the_reference(self):
        # try/catch/finally, throw, nesting, rethrow, return/break/continue through finally, errors with coordinates,
        # and budget errors that no program can catch
        for name, source in self.EXCEPTION_CASES.items():
            with self.subTest(name):
                ref = self.same(source, max_steps=20000)
                self.assertIn(ref.returncode, (0, 1))

    OBJECT_CASES = {
        "basics": """
class Counter(count: int = 0, step: int = 1) {
    fn bump() { self.count = self.count + self.step }
    fn read() -> int { return self.count }
}
let a = Counter()
let b = Counter(step=5)
let alias = a
a.bump()
alias.bump()
b.bump()
print(a.read(), alias.count, b.count, a == alias, a == b, a != b)
let c = Counter(7, 2)
print(c.count, c.step, c)
""",
        "inheritance": """
interface Named { fn label(suffix: str = "!") -> str }
abstract class Base(_name: str = "YumiScript") implements Named {
    fn label(suffix: str = "!") -> str { return self._name + suffix }
    fn shout() -> str { return self.label("!!") }
}
class Item(id: int = 2) extends Base { fn change(id: int) { self.id = id } }
class Special(tag: str = "x") extends Item {
    fn label(suffix: str = "!") -> str { return "special " + self.tag + suffix }
}
fn describe(x: Named) -> str { return x.label(suffix="?") }
let item = Item(id=6)
item.change(9)
let sp = Special(tag="t", id=4)
print(describe(item), item.id, describe(sp), sp.shout(), sp.id, sp.tag)
""",
        "enum_match": """
enum State { idle, ready, done }
fn name(s: State) -> str {
    match s {
        case State.idle { return "idle" }
        case State.ready { return "ready" }
        case State.done { return "done" }
    }
    return "?"
}
let s = State.ready
print(name(s), s, State.idle == State.idle, State.idle == State.done, s != State.done)
let all = [State.idle, State.ready, State.done]
var i = 0
while i < len(all) { print(name(all[i])); i = i + 1 }
try { print(State.missing) } catch e { print(e) }
""",
        "struct_and_privacy": """
struct Point(x: int, y: int)
class Box(_value: int = 9) { fn peek() -> int { return self._value } }
class Sub extends Box { fn steal() { return self._value } }
let p = Point(1, 2)
print(p.x, p.y)
try { p.x = 5 } catch e { print(e) }
let box = Box()
print(box.peek())
try { print(box._value) } catch e { print(e) }
try { box._value = 3 } catch e { print(e) }
let sub = Sub()
try { print(sub.steal()) } catch e { print(e) }
""",
        "constructor_errors": """
class A(x: int, y: int = 2) {}
abstract class B { }
interface I { fn go() }
try { A() } catch e { print(e) }
try { A(1, 2, 3) } catch e { print(e) }
try { A(1, z=3) } catch e { print(e) }
try { A(1, x=3) } catch e { print(e) }
try { A("s") } catch e { print(e) }
try { A(1, y=1.5) } catch e { print(e) }
try { B() } catch e { print(e) }
try { I() } catch e { print(e) }
print(A(y=7, x=1).y)
""",
        "member_errors": """
class A(x: int = 1) {}
let a = A()
try { print(a.nothing) } catch e { print(e) }
try { a.nothing = 1 } catch e { print(e) }
let n = 5
try { print(n.x) } catch e { print(e) }
try { n.x = 5 } catch e { print(e) }
try { print(a + 1) } catch e { print(e) }
try { print(a < a) } catch e { print(e) }
try { print(len(a)) } catch e { print(e) }
a.x = 12
print(a.x)
try { a.x = "bad" } catch e { print(e) }
print(a.x)
""",
        "declaration_errors": """
try {
    class Bad(x: int) { fn x() { return 1 } }
} catch e { print(e) }
print("after")
""",
        "contracts": """
class Item(id: int, tags: list[str] = [], price: float = 1.5) {}
fn total(items: list[Item]) -> int {
    var n = 0
    for it in items { n = n + it.id }
    return n
}
fn bad() -> int { return "no" }
fn maybe(x: int | null = null) -> str | null { return null }
let items = [Item(1), Item(2, ["a"]), Item(3, price=2.0)]
print(total(items))
try { print(total([1, 2])) } catch e { print(e) }
try { print(bad()) } catch e { print(e) }
try { Item(1, [1]) } catch e { print(e) }
print(maybe(), maybe(3))
try { maybe("s") } catch e { print(e) }
let m: map[str, Item] = {"a": Item(4)}
print(m["a"].id)
try { let q: map[str, Item] = {"a": 5} } catch e { print(e) }
var v: int = 1
v = 2
try { v = "x" } catch e { print(e) }
print(v)
try { total() } catch e { print(e) }
""",
        "defaults_see_earlier_fields": """
class P(a: int, b: int = a + 1, c: int = a * b) {}
let p = P(2)
print(p.a, p.b, p.c)
let q = P(2, 10)
print(q.b, q.c)
let r = P(1, c=50)
print(r.b, r.c)
""",
        "linked_nodes": """
class Node(value: int, next: Node | null = null) {
    fn length() -> int {
        if self.next == null { return 1 }
        return 1 + self.next.length()
    }
    fn sum() -> int {
        var total = self.value
        var cur = self.next
        while cur != null {
            total = total + cur.value
            cur = cur.next
        }
        return total
    }
}
let list = Node(1, Node(2, Node(3)))
print(list.length(), list.sum())
try { Node(1, 5) } catch e { print(e) }
list.next.next = null
print(list.length())
""",
        "closures_and_objects": """
class Account(balance: int = 0) {
    fn deposit(n: int) -> Account { self.balance = self.balance + n; return self }
    fn adder() { return fn(n) => self.deposit(n) }
}
let acc = Account()
let add = acc.adder()
add(5)
add(7)
let dep = acc.deposit
dep(10)
print(acc.balance)
fn make() {
    let o = Account(100)
    return fn() => o.deposit(1).balance
}
let f = make()
print(f(), f(), f())
""",
        "exceptions_in_methods": """
class Risky(limit: int = 3) {
    fn check(n: int) -> int {
        if n > self.limit { throw "too big: " + str(n) }
        return n
    }
    fn safe(n: int) -> str {
        try { return str(self.check(n)) } catch e { return "caught " + e } finally { print("finally", n) }
    }
    fn fail() { return 1 / 0 }
    fn missing() { return self.nothing }
}
let r = Risky()
print(r.safe(2))
print(r.safe(9))
try { r.check(10) } catch e { print(e) }
try { r.fail() } catch e { print(e) }
try { r.missing() } catch e { print(e) }
r.check(10)
""",
        "uncaught_in_constructor_default": """
class A(x: int = 1 / 0) {}
print("start")
let a = A()
print("unreachable")
""",
        "objects_in_collections": """
class P(n: int) {}
let a = P(1)
let b = P(1)
let ps = [a, b, a]
print(len(ps), ps[0] == ps[2], ps[0] == ps[1])
let m = {"x": a, "y": b}
print(m["x"] == a, m["y"] == a)
let s = @{a, b, a}
print(len(s))
let byId = {a: "first", b: "second"}
print(byId[a], byId[b], len(byId))
let t = (a, 1)
print(t[0] == a)
""",
        "enum_in_collections": """
enum Color { red, green }
let m = {Color.red: 1, Color.green: 2}
print(m[Color.red] + m[Color.green])
let s = @{Color.red, Color.red, Color.green}
print(len(s))
let l: list[Color] = [Color.red, Color.green]
print(l)
try { let bad: list[Color] = [Color.red, 1] } catch e { print(e) }
""",
        "interface_checks": """
interface Shape { fn area() -> int }
class Sq(side: int) implements Shape { fn area() -> int { return self.side * self.side } }
class Rect(w: int, h: int) implements Shape { fn area() -> int { return self.w * self.h } }
fn total(shapes: list[Shape]) -> int {
    var n = 0
    for s in shapes { n = n + s.area() }
    return n
}
print(total([Sq(3), Rect(2, 5)]))
try {
    class Broken implements Shape { }
} catch e { print(e) }
try {
    class Wrong implements Shape { fn area() -> str { return "x" } }
} catch e { print(e) }
""",
        "extends_errors": """
struct S(x: int)
interface I { fn go() }
try { class A extends S { } } catch e { print(e) }
try { class B extends I { } } catch e { print(e) }
try { class C implements S { } } catch e { print(e) }
try { class D extends Missing { } } catch e { print(e) }
print("done")
""",
        "uncaught_member_error": """
class A(x: int = 1) {}
let a = A()
print(a.x)
print(a.y)
""",
        "uncaught_contract_error": """
fn f(x: int) -> int { return x }
print(f(1))
print(f("s"))
""",
        "method_result_contract": """
class A {
    fn bad() -> int { return "s" }
    fn none() -> int { }
}
let a = A()
try { a.bad() } catch e { print(e) }
try { a.none() } catch e { print(e) }
""",
        "named_args_to_methods": """
class Greeter(prefix: str = "hi") {
    fn greet(name: str, punct: str = "!") -> str { return self.prefix + " " + name + punct }
}
let g = Greeter(prefix="yo")
print(g.greet("a"), g.greet(punct="?", name="b"))
try { g.greet() } catch e { print(e) }
try { g.greet("a", name="b") } catch e { print(e) }
try { g.greet("a", other=1) } catch e { print(e) }
""",
        "recursion_with_objects": """
class Tree(value: int, left: Tree | null = null, right: Tree | null = null) {}
fn insert(t: Tree | null, v: int) -> Tree {
    if t == null { return Tree(v) }
    if v < t.value { t.left = insert(t.left, v) } else { t.right = insert(t.right, v) }
    return t
}
fn walk(t: Tree | null) -> list[int] {
    if t == null { return [] }
    return walk(t.left) + [t.value] + walk(t.right)
}
var root = null
for v in [5, 2, 8, 1, 9, 3] { root = insert(root, v) }
print(walk(root))
""",
    }

    def test_objects_match_the_reference(self):
        # classes, structs, interfaces, enums, contracts, privacy and errors, each against the reference
        for name, source in self.OBJECT_CASES.items():
            with self.subTest(name):
                ref = self.same(source, max_steps=200000)
                self.assertIn(ref.returncode, (0, 1))

    def test_unsupported_programs_stop_with_status_3(self):
        cases = {"huge": "print(2 ** 9000000 > 0)", "module": "import std.regex as m\nprint(m.matches(\"a+\", \"aa\"))"}
        for name, source in cases.items():
            with self.subTest(name):
                try:
                    ref, rust = self.both(source)
                except AssertionError:  # the reference does not compile this syntax; nothing to compare
                    continue
                self.assertEqual(ref.returncode, 0, ref.stderr)
                self.assertEqual(rust.returncode, 3, rust.stderr)
                self.assertEqual(rust.stdout, "")
                self.assertIn("not supported yet", rust.stderr)

    def test_big_integers_match_the_reference(self):
        self.same('''
var a = 9223372036854775807
print(a + 1, a * a, -a - 2, a * 3 - a * 3, 2 ** 64, 2 ** 200, (-3) ** 41, 10 ** 30 / 10 ** 12, 10 ** 30 % 7, -(10 ** 30) % 7, 10 ** 30 % -7)
print(2 ** 70 > 2 ** 69, 2 ** 70 == 2 ** 70, 2 ** 70 < 1.5, 2 ** 70 > 10.0 ** 20, 2 ** 70 == 1180591620717411303424.0, 2 ** 53 + 1 > 2.0 ** 53, 2 ** 53 + 1 == 2.0 ** 53)
print(int(10.0 ** 30), int(-(10.0 ** 30)), int("123456789012345678901234567890"), int("-0x1f", 16), int("0b101", 0), int("z", 36), int(" +12_345 "), int(true))
print(float(2 ** 80), abs(-(2 ** 80)), abs(-9223372036854775807 - 1), -(-9223372036854775807 - 1), str(2 ** 90), [2 ** 65, 1], 1 + 2 ** 64 * 0.5)
print(sum([2 ** 62, 2 ** 62, 2 ** 62]), max(2 ** 70, 3), min(2 ** 70, 2 ** 71), round(2 ** 70), round(12345, -2), round(2 ** 70, -20), 7 ** 0, 0 ** 0, 1 ** (2 ** 70), (-1) ** (2 ** 70 + 1))
print(2 ** 70 / 3, (2 ** 70 + 1) / (2 ** 69 - 7), 10 ** 400 / 10 ** 399, -(10 ** 308) / 10 ** 300, 1 / 3 ** 50, 5 / 7 * 2 ** 100)
var f = 1
for i in range(1, 60) { f = f * i }
print(f, f / 3, f % 1000007)
''')
        for source in ("print(2 ** 1000 / 1)", "print(int(\"1e5\"))", "print(int(\"12\", 99))", "print(float(10 ** 400))", "print(2 ** 70 % 0)",
                       "print(10 ** 400 / 0)", "print(int(10.0 ** 308 * 10))", "print(0 ** -1)", "print(10 ** 400 / 10 ** -400)", "print(round(2.5, 1.5))"):
            with self.subTest(source):
                self.same(source)

    def test_float_helpers_match_the_reference(self):
        self.same('''
print(round(2.675, 2), round(0.125, 2), round(-0.125, 2), round(1.5, 0), round(2.5, 0), round(1234.5678, -2), round(0.5), round(1.5), round(-2.5))
print(round(10.0 ** 300, 2), round(10.0 ** -323, 400), round(123.456, 400), round(0.1 + 0.2, 10), round(1234567, -3), round(1500, -3), round(2500, -3), round(true, 2))
''')
        if sys.version_info >= (3, 12):
            self.same('''
print(sum([0.1] * 10), sum([0.1, 0.2, 0.3]), sum([10.0 ** 100, 1.0, -(10.0 ** 100)]), sum([1, 2.5, 3]), sum([0.1, 0.2], 1), sum([]), sum([1.5], 2 ** 70))
''')

    def test_big_random_expressions_match_the_reference(self):
        rng = random.Random(20261206)

        def atom():
            kind = rng.random()
            if kind < .35:
                return str(rng.choice([0, 1, 2, 3, 7, 10, 255, 2 ** 31, 2 ** 53 + 1, 2 ** 62, 2 ** 63 - 1, 2 ** 64, 10 ** 20, 7 ** 40, rng.randint(0, 10 ** 40)]))
            if kind < .55:
                return f"(0 - {rng.choice([1, 5, 2 ** 63 - 1, 2 ** 64 + 5, 10 ** 25, rng.randint(1, 10 ** 30)])})"
            if kind < .75:
                return rng.choice(["2.5", "0.1", "1000000000000000.0", "9007199254740993.0", "1000000000000000000000000000000.0", "123456789.125", "0.5"])
            return rng.choice(["true", "false", "3"])

        def expr(depth):
            if depth == 0 or rng.random() < .2:
                return atom()
            op = rng.choice(["+", "-", "*", "*", "/", "%", "<", ">", "<=", ">=", "==", "!="])
            left, right = expr(depth - 1), expr(depth - 1)
            if op in "/%":
                right = f"(({right}) * ({right}) + 1)"
            return f"({left} {op} {right})"

        for batch in range(8):
            lines = [f"print({expr(3)})" for _ in range(30)]
            self.same("\n".join(lines), max_steps=1_000_000)

    def test_tuples_and_sets_match_the_reference(self):
        self.same('''
let t = (1, "a", 2.5, null, true)
let one = (7,)
print(t, one, (), len(t), len(one), len(()), t[0], t[-1], t[2], one[0])
print((1, 2) + (3,), (1, 2) * 3, 2 * (1,), (1, 2) * 0, (1, 2) == (1, 2), (1, 2) == (1.0, 2), (1, 2) != (1, 3), () == ())
print((1, 2) < (1, 3), (1, 2) < (1, 2, 0), (2,) > (1, 99), (1, 2) <= (1, 2), (1, 2) >= (1, 3), [1, 2] < [1, 3], [1] < [1, 0], [2] > [1, 9], ("a", 1) < ("a", 2))
let seen = {}
seen[(1, 2)] = "p"
seen[(1, (2, 3))] = "q"
print(seen[(1, 2)], seen[(1, (2, 3))], seen[(1.0, 2)], seen)
for x in (4, 5, 6) { print(x) }
print(sum((1, 2, 3)), min((4, 2, 9)), max((4, 2, 9)), sum((0.5, 0.25)), str((1, "a")), [(1, 2), (3,)])
print(not (), not (0,))
let a = @{3, 1, 2, 2}
let b = @{1, 2, 3, 4}
print(a, b, @{}, len(a), len(@{}), a == b, a == @{2, 3, 1}, a != b, a <= b, a < b, b >= a, b > a, a < a, a <= a, b - a, a - b, @{1, 1.0, true})
print(@{"b", "a", "c"}, @{(1, 2), (1, 2)}, @{1, 2} - @{2}, not @{}, @{"x"} == @{"x"}, @{(1, "a")})
''')
        for name, source in {
            "tuple set item": "var t = (1, 2)\nt[0] = 5\nprint(t)",
            "tuple index": "print((1, 2)[5])", "tuple key type": 'print((1, 2)["a"])',
            "tuple list": "print((1, 2) + [3])", "list tuple": "print([1] + (3,))", "tuple minus": "print((1, 2) - (1,))",
            "tuple mixed order": 'print((1, "a") < (1, 2))', "tuple unhashable": "var m = {}\nm[(1, [2])] = 3", "set of lists": "print(@{[1]})",
            "set plus": "print(@{1} + @{2})", "set index": "print(@{1}[0])", "set vs int": "print(@{1} < 3)", "missing tuple key": 'var m = {"a": 1}\nprint(m[(1, "x")])',
            "missing null key": "var m = {}\nprint(m[null])", "int tuple": "print(int((1,)))", "len int": "print(len(5))", "abs tuple": "print(abs((1,)))",
            "tuple times float": "print((1,) * 2.5)", "tuple call": "print((1, 2)(3))",
        }.items():
            with self.subTest(name):
                self.same(source)

    def test_set_iteration_checks_only_guaranteed_semantics(self):
        # LANGUAGE_SPEC.md does not promise an order for walking a set (CPython's order depends on hashing and, for
        # strings, on the process). yumiscript-rt walks a set in the order its items were first added. These programs
        # observe nothing but what is guaranteed: counts, sums, extremes, membership and order-free accumulation.
        self.same("""
let small = @{3, 1, 2, 2}
var total = 0
var count = 0
var biggest = 0
for x in small { total = total + x; count = count + 1; if x > biggest { biggest = x } }
print(total, count, biggest, sum(small), min(small), max(small), len(small))
var big = @{}
var i = 0
var parts = []
while i < 40 { parts = parts + [i % 13, i * 3 % 29]; i = i + 1 }
big = @{parts[0], parts[1], parts[2], parts[3], parts[4], parts[5], parts[6], parts[7], parts[8], parts[9], parts[10], parts[11], parts[12], parts[13], parts[14], parts[15], parts[16], parts[17], parts[18], parts[19]}
print(len(big), sum(big), min(big), max(big), big == big, big <= big, big - big)
let words = @{"alpha", "beta", "gamma", "beta"}
var letters = 0
for w in words { letters = letters + len(w) }
print(letters, len(words), min(words), max(words))
let nested = @{(1, 2), (2, 1), (1, 2)}
var pair_sum = 0
for p in nested { pair_sum = pair_sum + p[0] * 10 + p[1] }
print(len(nested), pair_sum)
let squares = {}
var sq = {}
for x in small { sq[x] = x * x }
print(sq[1], sq[2], sq[3], len(sq))
print(sum(@{0.5, 0.25}), min(@{2.5, 1}), max(@{True, 0}))
""")
        for name, source in {"set loop": "for x in @{1, 2, 3} { print(x) }", "set to list items": "let s = @{5, 6, 7}\nfor x in s { print(x * x) }"}.items():
            with self.subTest(name):
                ref, rust = self.both(source)
                self.assertEqual(rust.returncode, ref.returncode, rust.stderr)
                # the same lines, in an order the language does not define
                self.assertEqual(sorted(rust.stdout.splitlines()), sorted(ref.stdout.splitlines()))

    def test_dictionaries_match_the_reference(self):
        # numeric keys that compare equal are one key; tuples, strings, big integers, sets and objects are keys;
        # entries keep their insertion order; a dictionary larger than the hash threshold behaves like a small one
        self.same("""
var m = {}
m[1] = "int"
m[1.0] = "float"
m[true] = "bool"
m[0] = "zero"
m[-0.0] = "negative zero"
m[False] = "false"
print(m, len(m))
let big = 2 ** 100
var b = {}
b[big] = 1
b[2.0 ** 100] = 2
b[big + 1] = 3
print(len(b), b[big], b[big + 1])
var t = {}
t[(1, "a")] = 1
t[(1.0, "a")] = 2
t[(2, ("x", 3))] = 3
t[("a", 1)] = 4
print(t, t[(1, "a")], t[(2, ("x", 3))], len(t))
var s = {}
s[@{1, 2}] = "set"
s[@{2, 1}] = "same set"
s[@{}] = "empty"
print(len(s), s[@{1, 2}], s[@{}])
var named = {"b": 1, "a": 2}
named["c"] = 3
named["b"] = 10
print(named, len(named))
""")
        self.same("""
var m = {}
var i = 0
while i < 300 {
    m[i * 7 % 101] = i
    m["k" + str(i % 37)] = i
    m[(i % 5, i % 3)] = i
    m[i * 1.0 % 11] = i
    i = i + 1
}
print(len(m), m[0], m[5], m["k3"], m[(2, 1)], m[3.0], m[3])
var total = 0
for k in m { total = total + len(str(k)) }
print(total)
let copy = m
m[1000] = "new"
print(len(copy), len(m), m[1000])
var nested = {"a": {"x": [1, 2, 3]}}
nested["a"]["x"][1] = 20
nested["a"]["y"] = 5
print(nested)
""")
        self.same("""
var m = {}
var i = 0
while i < 2000 { m[i] = i * i; i = i + 1 }
var hits = 0
var j = 0
while j < 4000 { if j < 2000 { hits = hits + m[j] % 7 }; j = j + 3 }
print(len(m), hits, m[1999], m[0])
m[1999] = -1
print(m[1999], len(m))
print(m[2000])
""")
        for name, source in {
            "missing int": "var m = {1: 2}\nprint(m[2])", "missing string": 'var m = {"a": 1}\nprint(m["b"])', "missing tuple": "var m = {(1, 2): 1}\nprint(m[(2, 1)])",
            "missing float": "var m = {1: 1}\nprint(m[1.5])", "list key": "var m = {}\nm[[1]] = 2", "map key": "var m = {}\nm[{}] = 1", "lookup list": "var m = {1: 2}\nprint(m[[1]])",
            "missing big": "var m = {1: 2}\nprint(m[2 ** 100])", "missing in large": "var m = {}\nvar i = 0\nwhile i < 50 { m[i] = i; i = i + 1 }\nprint(m[50])",
        }.items():
            with self.subTest(name):
                self.same(source)

    def test_updates_never_leak_into_shared_values(self):
        # a variable is updated in place only when nothing else holds the same list or map
        self.same("""
var a = [1, 2, 3]
let b = a
a[0] = 9
print(a, b)
var m = {"x": [1, 2], "y": {"z": [0]}}
let snap = m
let inner = m["x"]
m["x"][0] = 5
m["y"]["z"][0] = 6
m["w"] = 1
print(m, snap, inner)
var c = [1]
var d = [c, c]
c[0] = 5
d[0][0] = 7
print(c, d)
fn pick(xs) { return xs }
var e = [10, 20]
let kept = pick(e)
e[1] = 21
print(e, kept)
var grid = [[0, 0], [0, 0]]
let row = grid[1]
grid[1][1] = 4
grid[0][0] = 3
print(grid, row)
var counter = {"n": 0}
fn bump() { counter["n"] = counter["n"] + 1 }
bump()
bump()
let frozen = counter
bump()
print(counter, frozen)
var typed: list[int] = [1, 2]
let before = typed
typed[0] = 5
print(typed, before)
try { typed[0] = "s" } catch e { print(e) }
print(typed)
var self_ref = [1]
self_ref[0] = len(self_ref)
print(self_ref)
""")
        for name, source in {"bad list index": "var a = [1]\na[5] = 2", "bad key type": 'var a = [1]\na["x"] = 2', "immutable": "let a = [1]\na[0] = 2",
                             "not a container": "var a = 5\na[0] = 2", "missing nested": 'var m = {"a": {}}\nm["b"]["c"] = 1', "nested into number": 'var m = {"a": 1}\nm["a"]["c"] = 1'}.items():
            with self.subTest(name):
                self.same(source)

    def test_named_arguments_match_the_reference(self):
        self.same('''
fn f(a, b = 2, c = a + b) { return [a, b, c] }
print(f(1), f(1, 5), f(1, c = 9), f(a = 7, b = 8), f(1, b = 3, c = 4))
fn g(x, y) { return x - y }
let h = fn(p, q = 10) => p * q
print(g(y = 1, x = 10), g(10, y = 4), h(2), h(q = 3, p = 4), [g(x = 5, y = 2), h(p = 1)])
fn outer(n) { return fn(k = n) => k + n }
print(outer(3)(), outer(3)(k = 10))
''')
        for name, source in {
            "unknown": "fn f(a) { return a }\nprint(f(b = 1))", "duplicate": "fn f(a) { return a }\nprint(f(1, a = 2))",
            "missing": "fn f(a, b) { return a }\nprint(f(a = 1))", "too many": "fn f(a) { return a }\nprint(f(1, 2, a = 3))",
            "builtin": "print(len(x = 1))", "not a function": "var n = 5\nprint(n(a = 1))", "order of evaluation": "fn f(a, b) { return a }\nprint(f(b = 1 / 0, a = 2))",
            "str times float": 'print("ab" * 2.5)', "list times list": "print([1] * [2])", "float times list": "print(2.5 * [1])",
        }.items():
            with self.subTest(name):
                self.same(source)

    def test_independent_runtime_examples(self):
        folder = ROOT / "examples" / "independent_runtime"
        names = sorted(path.stem for path in folder.glob("*.yus"))
        self.assertEqual(names, ["bigint", "exceptions", "needs_modules", "objects", "tuples_and_arguments"])
        for name in names:
            with self.subTest(name):
                source = (folder / f"{name}.yus").read_text(encoding="utf-8")
                if name == "needs_modules":
                    ref, rust = self.both(source)
                    self.assertEqual(ref.returncode, 0, ref.stderr)
                    self.assertEqual((rust.returncode, rust.stdout), (3, ""))
                    self.assertIn("not supported yet", rust.stderr)
                else:
                    ref = self.same(source)
                    self.assertEqual(ref.returncode, 0, ref.stderr)
                    self.assertTrue(ref.stdout.strip())

    def test_damaged_object_bytecode_never_crashes(self):
        # bounded fuzz with a fixed seed: random edits of a valid program with classes, enums and contracts must end
        # with a normal status (0 ok, 1 error, 3 unsupported), never with a crash or a hang
        import json
        source = self.OBJECT_CASES["inheritance"] + self.OBJECT_CASES["enum_match"].replace("State", "S2")
        directory = tempfile.mkdtemp(dir=self.tmp.name)
        raw = compile_program(directory, source).read_bytes()
        head = raw[:raw.index(b"\n") + 1]
        data = json.loads(raw[len(head):])
        rng = random.Random(20261207)
        junk = [None, True, -1, 0, 1, 99999, "", "x", "self", "int", [], [None], ["int", []], ["nominal", []], ["union", []], {"a": 1}]
        def slots(node, path=()):
            if isinstance(node, (list, dict)):
                for key, child in (enumerate(node) if isinstance(node, list) else node.items()):
                    yield path + (key,)
                    yield from slots(child, path + (key,))
        sites = list(slots(data[1]))
        for round_ in range(150):
            mutated = json.loads(json.dumps(data))
            for _ in range(rng.randint(1, 3)):
                path = rng.choice(sites)
                node = mutated[1]
                for step in path[:-1]:
                    node = node[step]
                if isinstance(node, dict) or path[-1] < len(node):
                    node[path[-1]] = rng.choice(junk)
            target = Path(directory) / "fuzz.ybc"
            target.write_bytes(head + json.dumps(mutated).encode())
            done = subprocess.run([str(self.binary), "--max-steps", "20000", str(target)], capture_output=True, timeout=30)
            self.assertIn(done.returncode, (0, 1, 3), (round_, done.returncode, done.stderr[-300:]))

    def test_bad_input_files(self):
        directory = Path(tempfile.mkdtemp(dir=self.tmp.name))
        for name, data in {"empty": b"", "magic": b"NOTBYTECODE", "v2": b"YUMISCBC\x02\n[]", "json": b"YUMISCBC\x03\n{", "shape": b"YUMISCBC\x03\n[1,2,3]",
                           "jump": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["JUMP",99,1,1]]}]]',
                           "underflow": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["DROP",null,1,1],["HALT",null,1,1]]}]]',
                           "try_non_region": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["TRY",[0,null,null,null,null],1,1],["HALT",null,1,1]]}]]',
                           "try_bad_chunk": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["TRY",[7,null,null,null,null],1,1],["HALT",null,1,1]]}]]',
                           "signal_outside_region": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["SIGNAL","break",1,1],["HALT",null,1,1]]}]]',
                           "handler_without_name": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["TRY",[1,null,1,null,null],1,1],["HALT",null,1,1]]},{"name":"<protected>","params":[],"result":null,"region":true,"code":[["HALT",null,1,1]]}]]',
                           "closure_of_region": b'YUMISCBC\x03\n["x",[{"name":"<main>","params":[],"result":null,"code":[["CLOSURE",1,1,1],["HALT",null,1,1]]},{"name":"<protected>","params":[],"result":null,"region":true,"code":[["HALT",null,1,1]]}]]'}.items():
            path = directory / name
            path.write_bytes(data)
            done = subprocess.run([str(self.binary), str(path)], capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, 1, (name, done.stderr))
            self.assertTrue(done.stderr.startswith("YumiScript error:"), (name, done.stderr))
        self.assertEqual(subprocess.run([str(self.binary), str(directory / "missing")], capture_output=True, text=True).returncode, 1)

    def test_random_expressions_match_the_reference(self):
        rng = random.Random(20261205)

        def atom():
            kind = rng.random()
            if kind < .45:
                return str(rng.randint(0, 40))
            if kind < .75:
                return f"{rng.randint(0, 99)}.{rng.randint(0, 99)}"
            return rng.choice(["true", "false", "2.5", "0.1", "1000.0", "7"])

        def expr(depth):
            if depth == 0 or rng.random() < .25:
                return atom()
            op = rng.choice(["+", "-", "*", "/", "%", "<", ">", "<=", ">=", "==", "!=", "**"])
            left, right = expr(depth - 1), expr(depth - 1)
            if op in "/%":
                right = f"(({right}) * ({right}) + 1)"  # never zero
            if op == "**":
                left, right = f"(({left}) % 7)", f"(({right}) % 4)"  # small and non-negative: no overflow, no complex numbers
            return f"({left} {op} {right})"

        for batch in range(6):
            lines = [f"print({expr(3)})" for _ in range(40)]
            self.same("\n".join(lines), max_steps=1_000_000)

    def test_performance_is_not_worse_than_the_reference(self):
        # not a benchmark, only a guard that the Rust runtime stays clearly faster on a pure computation
        import time
        source = "fn fib(n) {\n    if n < 2 { return n }\n    return fib(n - 1) + fib(n - 2)\n}\nprint(fib(18))"
        directory = tempfile.mkdtemp(dir=self.tmp.name)
        ybc = compile_program(directory, source)
        started = time.perf_counter()
        ref = subprocess.run([*CLI, "run", str(ybc), "--max-steps", "50000000"], capture_output=True, text=True)
        python_time = time.perf_counter() - started
        started = time.perf_counter()
        rust = subprocess.run([str(self.binary), "--max-steps", "50000000", str(ybc)], capture_output=True, text=True)
        rust_time = time.perf_counter() - started
        self.assertEqual(rust.stdout, ref.stdout)
        self.assertLess(rust_time, python_time)


if __name__ == "__main__":
    unittest.main()

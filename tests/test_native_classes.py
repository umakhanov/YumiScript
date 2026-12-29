"""Stage G: classes and structs (objects, methods, privacy, inheritance, interfaces) in profile v3 (design: docs/stages/g.md, "G-3").

Every program is compiled by the native backend, run natively (also under a garbage collector that runs at every 3rd allocation, and compiled with
--no-opt) and compared with the Python reference: stdout, exit status and the first line of stderr (without the `FILE:LINE:COL: ` prefix).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_classes
"""
import unittest

from test_native_closures import HEADER, ClosureCase
from test_native_v3 import same_text, strip_positions


class ClassCase(ClosureCase):
    def same(self, text, name, stress=(None, 3), status=0):
        reference = super().same(text, name, stress, status)
        # the unoptimised build (--no-opt) must agree as well
        binary = self.build_v3(self.tmp / (name + ".yus"), name + "_o0", ("--no-opt",))
        native = self.run_with_stress(binary, None)
        self.assertEqual(same_text(native.stdout), same_text(reference.stdout), name + " --no-opt")
        self.assertEqual(native.returncode, reference.returncode)
        return reference


BASIC = HEADER + r'''
class Point(x: int, y: int) {
    fn sum() { return self.x + self.y }
    fn scale(k) { return Point(self.x * k, self.y * k) }
    fn show() { return "(" + str(self.x) + ", " + str(self.y) + ")" }
}
class Counter(n: int = 0, step = 1) {
    fn bump() {
        self.n = self.n + self.step
        return self.n
    }
}
fn type_of_ok(o) { return o.sum() > 0 }
let p = Point(3, 4)
print(p.x, p.y, p.sum(), p.scale(2).show())
print(p)
print(p == p, p == Point(3, 4), p != Point(3, 4))
let c = Counter()
print(c.bump(), c.bump(), c.n)
let d = Counter(10, 5)
print(d.bump(), d.bump(), c.n, d.n)
p.x = 100
print(p.sum(), p.x)
let items = [Point(1, 2), Point(3, 4)]
var total = 0
for it in items { total = total + it.sum() }
print(total, items)
let q = p
q.y = 7
print(p.y, str(p), type_of_ok(p))
'''


PRIVATE = HEADER + r"""
class Account(owner: str, _balance: int = 0) {
    fn deposit(n) {
        self._balance = self._balance + n
        return self._balance
    }
    fn balance() { return self._balance }
    fn _audit() { return "ok " + self.owner }
    fn report() { return self._audit() }
}
let a = Account("ann")
print(a.deposit(5), a.deposit(7), a.balance(), a.report(), a.owner)
try { print(a._balance) } catch e { print("caught", e) }
try { a._balance = 1 } catch e { print("caught", e) }
try { print(a._audit()) } catch e { print("caught", e) }
try { print(a.nothing) } catch e { print("caught", e) }
try { print(a.nothing()) } catch e { print("caught", e) }
try { a.nothing = 3 } catch e { print("caught", e) }
try { print(a.deposit()) } catch e { print("caught", e) }
try { print(a.deposit(1, 2)) } catch e { print("caught", e) }
"""

INHERIT = HEADER + r"""
class Animal(name: str, legs: int = 4) {
    fn describe() { return self.name + " has " + str(self.legs) + " legs" }
    fn sound() { return "..." }
    fn speak() { return self.name + " says " + self.sound() }
}
class Dog(tricks: int = 0) extends Animal {
    fn sound() { return "woof" }
    fn learn() {
        self.tricks = self.tricks + 1
        return self.tricks
    }
}
class Bird extends Animal {
    fn sound() { return "tweet" }
    fn describe() { return "bird: " + self.name }
}
let animals = [Animal("thing"), Dog("rex"), Bird("tweety", 2)]
for a in animals { print(a.describe(), "|", a.speak()) }
let d = Dog("fido", 3, 1)
print(d.name, Dog("rex").tricks)
print(d.learn(), d.learn(), d.legs, d.tricks)
print(d)
"""

IFACE = HEADER + r"""
interface Shape {
    fn area()
    fn name()
}
abstract class Base(id: int) {
    abstract fn area()
    fn label() { return "#" + str(self.id) + " " + str(self.area()) }
}
class Square(side: int) extends Base implements Shape {
    fn area() { return self.side * self.side }
    fn name() { return "square" }
}
class Rect(w: int, h: int) extends Base implements Shape {
    fn area() { return self.w * self.h }
    fn name() { return "rect" }
}
let shapes = [Square(1, 3), Rect(2, 4, 5)]
for s in shapes { print(s.name(), s.area(), s.label()) }
try { let b = Base(1) } catch e { print("caught", e) }
try { let b = Shape() } catch e { print("caught", e) }
fn area_of(s: Shape) { return s.area() }
print(area_of(Square(9, 2)))
try { area_of(3) } catch e { print("caught", e) }
class Other(v: int) { fn area() { return 0 } }
try { area_of(Other(1)) } catch e { print("caught", e) }
"""

STRUCT = HEADER + r"""
struct Pair(a: int, b: int) {
    fn swap() { return Pair(self.b, self.a) }
}
let p = Pair(1, 2)
print(p.a, p.b, p.swap().a)
try { p.a = 5 } catch e { print("caught", e) }
let mk = Pair
try { let q = mk(1) } catch e { print("caught", e) }
try { let q = Pair(1, "x") } catch e { print("caught", e) }
"""

VALUES = HEADER + r"""
class Box(items: list[int], f: int = 0) {
    fn first() { return self.items[0] }
    fn adder(n) { return fn(x) => x + n + self.first() }
    fn each() {
        var out = []
        for i in self.items { out = out + [i * 2] }
        return out
    }
}
let b = Box([10, 20, 30])
let g = b.adder(5)
print(g(1), b.first(), b.each())
let m = b.first
print(m())
let xs = b.items
let ys = b.items
print(xs == ys, xs)
b.items = [1, 2]
print(xs, b.items, b.each())
class Holder(fn_field: int) {
    fn call() { return self.fn_field }
}
class Cb(cb) {
    fn run(v) { return self.cb(v) }
}
print(Cb(fn(v) => v * 3).run(4))
let h = {"o": Box([5])}
print(h["o"].first(), str(h["o"]))
var counts = {}
let k = Box([1])
counts[k] = 3
print(counts[k], k == k, k != Box([1]))
print(k == k)
"""

GCHEAVY = HEADER + r"""
class Node(value: int, next_node = null) {
    fn total() {
        var t = 0
        var cur = self
        while cur != null {
            t = t + cur.value
            cur = cur.next_node
        }
        return t
    }
}
var head = null
var i = 0
while i < 400 {
    head = Node(i, head)
    i = i + 1
}
print(head.total(), head.value)
var names = []
for j in range(50) { names = names + [Node(j).total()] }
print(len(names), names[49])
"""

ENUMS = HEADER + r"""
enum Level { low, mid, high }
enum Color { red, green }
fn name_of(l) {
    match l {
        case Level.low { return "L" }
        case Level.mid { return "M" }
        else { return "H" }
    }
}
for l in [Level.low, Level.mid, Level.high] { print(name_of(l), l, str(l)) }
print(Level.low == Level.low, Level.low != Level.mid, Level.low == Color.red)
fn kind(l: Level) { return "level" }
print(kind(Level.high))
try { kind(Color.red) } catch e { print("caught", e) }
try { print(Level.none) } catch e { print("caught", e) }
try { print(Level.low.name) } catch e { print("caught", e) }
var seen = []
for x in [3, 1, 2, "a", true] {
    match x {
        case 1 { seen = seen + ["one"] }
        case 2 { seen = seen + ["two"] }
        case "a" { seen = seen + ["a"] }
        else { seen = seen + ["other"] }
    }
}
print(seen)
match 5 { case 4 { print("four") } }
print([Level.low, Color.green], {"k": Level.mid})
let table = {Level.low: 1, Level.high: 3}
print(table[Level.high])
"""

MATCH_CLASS = HEADER + r"""
enum State { idle, busy }
class Job(id: int, state: State = State.idle) {
    fn start() {
        match self.state {
            case State.idle {
                self.state = State.busy
                return "started " + str(self.id)
            }
            else { return "already busy" }
        }
    }
}
let j = Job(1)
print(j.start(), j.start(), j.state)
try { j.state = 3 } catch e { print("caught", e) }
try { Job(2, 5) } catch e { print("caught", e) }
"""

SHARED_NAMES = HEADER + r"""
class Stack(items: list[int] = []) {
    fn push(v) {
        self.items = self.items + [v]
        return len(self.items)
    }
    fn pop() {
        let top = self.items[len(self.items) - 1]
        var rest = []
        var i = 0
        while i < len(self.items) - 1 {
            rest = rest + [self.items[i]]
            i = i + 1
        }
        self.items = rest
        return top
    }
    fn get(i) { return self.items[i] }
}
let s = Stack()
print(s.push(4), s.push(5), s.get(0), s.pop(), s.items)
let lb = collections.list_builder()
lb.push(1)
lb.push(2)
print(lb.pop(), lb.get(0), lb.len())
let sb = collections.string_builder()
sb.push("ab")
print(sb.to_string())
"""

LIB = r"""
class Vec(x: int, y: int) {
    fn add(o) { return Vec(self.x + o.x, self.y + o.y) }
    fn _norm1() { return self.x + self.y }
    fn norm1() { return self._norm1() }
}
enum Dir { up, down }
fn origin() { return Vec(0, 0) }
fn is_up(d) { return d == Dir.up }
"""

MAIN = r"""
import "classlib.yus" as lib
let v = lib.Vec(1, 2)
print(v.add(lib.origin()).x, v.add(v).y, v, v.norm1())
print(lib.Dir.up, lib.is_up(lib.Dir.up), lib.is_up(lib.Dir.down))
try { print(v._norm1()) } catch e { print("caught", e) }
"""


class BasicTests(ClassCase):
    def test_basic(self):
        self.same(BASIC, "cls_basic")

    def test_private(self):
        self.same(PRIVATE, "cls_private")

    def test_inherit(self):
        self.same(INHERIT, "cls_inherit")

    def test_interface(self):
        self.same(IFACE, "cls_iface")

    def test_struct(self):
        self.same(STRUCT, "cls_struct")

    def test_values(self):
        self.same(VALUES, "cls_values")

    def test_enums(self):
        self.same(ENUMS, "cls_enums")

    def test_match_class(self):
        self.same(MATCH_CLASS, "cls_match")

    def test_builder_method_names(self):
        self.same(SHARED_NAMES, "cls_names")

    def test_modules(self):
        (self.tmp / "classlib.yus").write_text(LIB)
        self.same(MAIN, "cls_modules")

    def test_refused(self):
        # phase 5: a class inside a function is hoisted (tests/test_native_localtypes.py); one that uses a local name of the function is refused
        self.refuses("class A(x: int) {}\nfn f(n) {\n    class B(y: int) { fn m() { return n } }\n    return B(1)\n}\nprint(f(1))\n", "ref_nested", "uses the local name n")
        # phase 4: A(x=1) compiles (tests/test_native_named.py); an unknown argument name is refused
        # YEP-0026: arguments that a class does not take are told when the call runs, with the words of the reference
        self.same("class A(x: int) {}\nfor f in [fn() => A(z=1).x, fn() => A(1, 2).x, fn() => A(1, x = 2).x] { try { print(f()) } catch e { print(e) } }\n", "ref_named")
        # an enum itself is a value like any other
        for text in ("fn f() { return Status }\nprint(f().On)\n", "let s = Status\nprint(s.On, s == Status)\nfor one in s { print(one) }\n", "print([Status][0].Off)\n", "let s = Status\ntry { print(s.Up) } catch e { print(e) }\n"):
            self.same("enum Status { On, Off }\n" + text, "ref_enum")
        self.refuses("class A extends Missing {}\nprint(A())\n", "ref_extends", "unknown name: Missing")
        self.refuses("class A(x: int) {}\nclass B(y: int) extends A { fn x() { return 1 } }\nprint(1)\n", "ref_dup_member", "duplicate member")

    def test_gc(self):
        self.same(GCHEAVY, "cls_gc", stress=(None, 1, 7))


if __name__ == "__main__":
    unittest.main()

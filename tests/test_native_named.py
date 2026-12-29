"""Stage G, phase 4: named arguments in profile v3 (functions, constructors, module functions, methods), differential against the reference.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_named
"""
import unittest

from test_native_classes import ClassCase
from test_native_closures import HEADER


class NamedArgumentTests(ClassCase):
    def test_functions(self):
        self.same(HEADER + r'''
fn sub(a, b) { return a - b }
fn area(w, h = 1, scale = 1) { return w * h * scale }
fn trace(tag, v = 0) {
    print("eval", tag)
    return v
}
fn three(a, b = 10, c = 100) { return [a, b, c] }
print(sub(b = 1, a = 5), sub(7, b = 2), sub(a = 1, b = 7))
print(area(3), area(3, 4), area(3, scale = 2), area(h = 5, w = 2), area(w = 1, scale = 9, h = 2))
print(three(1, c = 3), three(c = 3, a = 1), three(a = 1, b = 2, c = 3))
// evaluation order: positional, then the named ones as written, whatever the order of the parameters
print(three(trace("p", 1), c = trace("c", 3), b = trace("b", 2)))
print(three(a = trace("a", 1), c = trace("c", 2)))
let big = 2 ** 70
print(three(big, c = big + 1))
''', "named_functions")

    def test_constructors_and_inheritance(self):
        self.same(HEADER + r'''
class P(x: int, y: int) { fn s() { return self.x + self.y } }
class Q(z: int = 5, w: int = 6) extends P { fn all() { return [self.x, self.y, self.z, self.w] } }
struct S(a: int, b: str = "dflt")
let p = P(y = 2, x = 1)
print(p.x, p.y, p.s(), P(3, y = 4).s())
let q = Q(1, 2, w = 9)
print(q.all(), Q(y = 1, x = 2).all(), Q(w = 3, z = 4, y = 5, x = 6).all())
let s = S(b = "x", a = 1)
print(s.a, s.b, S(a = 7).b)
print(p)
print(q)
''', "named_ctor")

    def test_module_functions(self):
        base = self.snippet('''
fn clamp(v, lo = 0, hi = 10) {
    if v < lo { return lo }
    if v > hi { return hi }
    return v
}
class Box(w: int, h: int = 2) { fn area() { return self.w * self.h } }
''', "named_mod_lib")
        self.same(HEADER + r'''
import "named_mod_lib.yus" as lib
print(lib.clamp(15), lib.clamp(15, hi = 12), lib.clamp(hi = 3, v = 9), lib.clamp(-4, hi = 2, lo = -1))
print(lib.Box(h = 3, w = 4).area(), lib.Box(w = 5).area())
''', "named_mod_main")

    def test_methods(self):
        self.same(HEADER + r'''
class Acc(total: int = 0) {
    fn add(n, times = 1, label = "x") {
        self.total = self.total + n * times
        return label + str(self.total)
    }
    fn pair(a, b) { return [a, b] }
}
class Sub extends Acc {
    fn add(n, times = 1, label = "x") { return "sub" + str(n * times) + label }
}
let a = Acc()
print(a.add(1), a.add(2, times = 3), a.add(n = 1, label = "L"), a.add(times = 2, n = 5))
print(a.pair(b = 1, a = 2), a.pair(1, b = 2))
let s = Sub()
print(s.add(2, label = "z"), s.add(times = 4, n = 1))
let items = [a, s]
for it in items { print(it.add(n = 1, times = 2)) }
''', "named_methods")

    def test_inside_expressions_closures_and_logic(self):
        self.same(HEADER + r'''
fn f(a, b = 0, c = 0) { return a * 100 + b * 10 + c }
fn t(x) { return x > 0 }
let g = fn(n) => f(n, c = n + 1)
print(g(4), f(1, b = 2) + f(c = 3, a = 4), [f(1, c = 2), f(a = 3)])
fn pick(a, flag = false) {
    if flag { return a }
    return 0
}
print(pick(1, flag = t(1) and t(2)), pick(flag = t(0) or t(f(1)), a = 7), [pick(2, flag = t(1) and t(1)), 5])
print(f(2, c = f(a = 1, b = 1)))
var total = 0
for i in range(5) { total = total + f(i, c = i) }
print(total)
''', "named_expr", stress=(None, 3))

    def test_leftovers_refuse_with_a_reason(self):
        self.refuses(HEADER + 'fn f(a, b) { return a }\nprint(f(1, c = 2))\n', "named_unknown", "unknown argument c")
        self.refuses(HEADER + 'fn f(a, b) { return a }\nprint(f(1, a = 2, b = 3))\n', "named_dup", "duplicate argument a")
        self.refuses(HEADER + 'fn f(a, b) { return a }\nprint(f(b = 2))\n', "named_missing", "missing argument a")
        self.refuses(HEADER + 'fn outer(k) {\n    fn inner(a, b = 1) { return a + b + k }\n    return inner(b = 5, a = 1)\n}\nprint(outer(1))\n', "named_nested", "named arguments to a function value")
        self.refuses(HEADER + 'let h = fn(a, b) => a\nprint(h(a = 1, b = 2))\n', "named_value", "named arguments to a function value")


if __name__ == "__main__":
    unittest.main()

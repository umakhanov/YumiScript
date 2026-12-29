"""Stage G, phase 5: class / struct / enum statements inside functions (profile v3: hoisted to the module level), differential against the reference.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_localtypes
"""
import unittest

from test_native_classes import ClassCase
from test_native_closures import HEADER


class LocalTypeTests(ClassCase):
    def test_types_declared_in_functions_blocks_and_methods(self):
        self.same(HEADER + r'''
class Base() { fn hi() { return "hi" } }
fn f() {
    class A(v: int) { fn get() { return self.v } }
    let a = A(3)
    return a.get()
}
print(f(), f())
fn g(n) {
    enum Color { red, green }
    struct P(x: int, y: int = 1)
    class B(c: Color) extends Base { fn name() { return "B" + self.hi() } }
    let b = B(Color.green)
    print(b.c == Color.green, P(n), P(n, y = 5).y, b.name(), Color.red == Color.green, b.c)
    if n > 0 {
        class Deep(z: int) { fn twice() { return self.z * 2 } }
        var total = 0
        for i in range(3) { total = total + Deep(i + n).twice() }
        return total
    }
    return 0
}
print(g(4), g(0))
class Outer(k: int) {
    fn make() {
        class Inner(m: int) { fn s() { return self.m + 1 } }
        return Inner(self.k).s()
    }
}
print(Outer(5).make())
fn check(x: int) {
    struct T(a: int)
    let t = T(x)
    try { T("no") } catch e { print(e) }
    return t
}
print(check(1))
fn annotated(n) {
    class Box(v: int | null) { fn show() { return str(self.v) } }
    let b: Box = Box(n)
    return b.show()
}
print(annotated(7), annotated(null))
''', "localtypes")

    def test_leftovers_refuse_with_a_reason(self):
        self.refuses(HEADER + 'fn f(n) {\n    class A(v: int) { fn get() { return self.v + n } }\n    return A(1).get()\n}\nprint(f(2))\n', "local_capture", "uses the local name n")
        self.refuses(HEADER + 'fn f() {\n    class A(v: int) { }\n    return A(1)\n}\nfn g() {\n    class A(w: int) { }\n    return A(1)\n}\nprint(f())\n', "local_twice", "defined twice")
        self.refuses(HEADER + 'fn f() {\n    class A(v: int) extends Later { }\n    return A(1)\n}\nclass Later() { }\nprint(f())\n', "local_later", "unknown name: Later")


if __name__ == "__main__":
    unittest.main()

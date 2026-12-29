"""KL-54: `print` as a value (the body of an arrow function, an argument, a return value) in the native compiler: it prints and gives null, like the reference.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_print_value
"""
import unittest

from test_native_classes import ClassCase

SOURCE = 'let f = fn(x) => print("a", x)\nlet r = f(1)\nprint(r)\nlet g = fn() => print("b")\nprint(g() == null)\nlet h = print("c")\nprint(h)\nfn k() { return print("d") }\nprint(k())\nfn each(xs, f) {\n    var out = []\n    for x in xs { out = out + [f(x)] }\n    return out\n}\nprint(each([1, 2], fn(v) => print(v)))\nclass A { fn go(x) { return print("m", x) } }\nprint(A().go(3))\nlet t = fn() => print()\nprint(t())\n'


class PrintAsValue(ClassCase):
    def test_print_as_a_value_equals_the_reference(self):
        self.same(SOURCE, "print_value", stress=(None, 3))


if __name__ == "__main__":
    unittest.main()

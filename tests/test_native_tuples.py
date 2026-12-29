"""Stage G, phase 6: tuples (and sets) stay immutable in profile v3, also after the value was shared (`let u = t`) and when the write goes through a
nested index (`t[0][1] = v`, a tuple inside a list or a map).  The bug: copy-on-write copied a shared tuple into a plain list, so `t[0] = 5` worked
and printed `[5, 2]` where the reference raises `index assignment requires list or map`.  Every case is compared with the reference: stdout, the
first line of stderr (positions stripped) and the exit status.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_tuples
"""
import unittest

from test_native_classes import ClassCase


class TupleImmutability(ClassCase):
    def test_the_reported_program(self):
        self.same("var t = (1, 2)\nlet u = t\nt[0] = 5\nprint(t)\nprint(u)\n", "tuple_reported", status=1)

    def test_plain_write(self):
        self.same("var t = (1, 2)\nt[0] = 5\nprint(t)\n", "tuple_plain", status=1)

    def test_write_after_sharing_in_every_way(self):
        for name, text in {
            "param": "fn w(x) {\n    var y = x\n    y[1] = 7\n    return y\n}\nlet t = (1, 2)\nprint(w(t))\n",
            "returned": "fn f() { return (1, 2) }\nvar t = f()\nlet u = t\nt[0] = 9\nprint(t, u)\n",
            "returned_twice": "fn f(a) { return a }\nvar t = f(f((3, 4)))\nlet u = t\nlet v = t\nt[1] = 0\nprint(t, u, v)\n",
            "in_list": "var l = [(1, 2), (3, 4)]\nlet k = l\nl[0][0] = 5\nprint(l, k)\n",
            "in_list_shared_tuple": "let t = (1, 2)\nvar l = [t, t]\nl[1][0] = 5\nprint(l, t)\n",
            "in_map": "var m = {\"a\": (1, 2)}\nlet k = m\nm[\"a\"][0] = 5\nprint(m, k)\n",
            "nested_tuples": "var t = ((1, 2), 3)\nlet u = t\nt[0][1] = 5\nprint(t, u)\n",
            "tuple_in_tuple_outer": "var t = ((1, 2), 3)\nlet u = t\nt[1] = 5\nprint(t, u)\n",
            "list_in_tuple": "var t = ([1, 2], 3)\nlet u = t\nt[0][1] = 5\nprint(t, u)\n",
            "field": "class Box(items: any) {}\nlet b = Box((1, 2))\nvar x = b.items\nlet c = b.items\nx[0] = 5\nprint(x, c, b.items)\n",
            "global_in_function": "var t = (1, 2)\nlet u = t\nfn w() {\n    t[0] = 5\n}\nw()\nprint(t, u)\n",
            "closure_call": "fn make(x) {\n    fn inner() {\n        var y = x\n        y[0] = 5\n        return y\n    }\n    return inner\n}\nlet f = make((1, 2))\nprint(f())\n",
            "loop": "var t = (1, 2, 3)\nvar i = 0\nwhile i < 3 {\n    let u = t\n    t[i] = 0\n    i = i + 1\n}\nprint(t)\n",
        }.items():
            with self.subTest(name):
                self.same(text, "tuple_" + name, status=1)

    def test_errors_can_be_caught_and_the_tuple_is_unchanged(self):
        self.same(r'''var t = (1, 2)
let u = t
try { t[0] = 5 } catch e { print("caught", e) }
print(t, u, t == u)
var l = [(1, 2), [3, 4]]
let k = l
try { l[0][0] = 9 } catch e { print("caught", e) }
l[1][0] = 8
print(l, k)
var m = {"a": (1, 2), "b": [1]}
let n = m
try { m["a"][1] = 9 } catch e { print("caught", e) }
m["b"][0] = 7
print(m, n)
var s = @{1, 2}
let r = s
try { s[0] = 1 } catch e { print("caught", e) }
print(s, r, s == r)
let a = [1, 2]
var b = a
b[0] = 9
print(a, b)
let tt = (1, [2, 3])
var uu = tt
try { uu[1][0] = 5 } catch e { print("caught", e) }
print(tt, uu)
try { uu[0] = 1 } catch e { print("caught", e) }
''', "tuple_caught")

    def test_sets_stay_sets_when_shared(self):
        self.same("import std.collections as collections\nvar s = @{3, 1}\nlet u = s\ntry { s[1] = 2 } catch e { print(\"caught\", e) }\n"
                  "print(s == u, s == @{1, 3}, u)\nprint(collections.set_union(s, @{9}))\n", "set_shared")


if __name__ == "__main__":
    unittest.main()

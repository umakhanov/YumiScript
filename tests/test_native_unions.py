"""Stage G, phase 4: union and optional annotations (`int | str`, `str?`, `Point | null`) in profile v3, differential against the reference.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_unions
"""
import unittest

from test_native_classes import ClassCase
from test_native_closures import HEADER


class UnionAnnotationTests(ClassCase):
    def test_unions_and_optionals_are_checked(self):
        self.same(HEADER + r'''
fn f(x: int | str) { return x }
print(f(1), f("a"), f(2 ** 70))
var a: int? = null
a = 3
print(a)
try { f(1 == 1) } catch e { print(e) }
try { f(null) } catch e { print(e) }
try { f([1]) } catch e { print(e) }
try { a = "s" } catch e { print(e) }
class P(x: int) { fn m() { return self.x } }
class Q(y: int) extends P { fn n() { return self.y } }
fn g(p: P | null) { return p }
print(g(null) == null, g(P(1)).m(), g(Q(1, 2)).n())
try { g(3) } catch e { print(e) }
struct R(v: int | null, w: str? = null)
print(R(null), R(1, "a"))
try { R("x") } catch e { print(e) }
try { R(1, 2) } catch e { print(e) }
fn h(a: int | str | bool | null) -> int | str { return 1 }
print(h(1), h(null), h(true))
fn k(flag) -> int | null {
    if flag { return 1 }
    return "no"
}
print(k(true))
try { k(false) } catch e { print(e) }
let m: map[str, int]? = null
print(m)
var xs: list[int] | null = [1, 2]
print(xs)
try { xs = [1, "a"] } catch e { print(e) }
xs = null
try { xs = {"a": 1} } catch e { print(e) }
var mm: map[str, int] | int = {"a": 1}
mm = 5
try { mm = {"a": "b"} } catch e { print(e) }
try { mm = {1: 2} } catch e { print(e) }
fn names(v: list[str]?) { return v }
print(names(["a"]), names(null))
try { names([1]) } catch e { print(e) }
let name: str | null = "x"
print(name)
''', "union_checks")

    def test_members_with_arguments_still_refuse(self):
        self.refuses(HEADER + 'fn f(x: list[int] | map[str, int]) { return x }\nprint(f(null))\n', "union_args", "member with type arguments")
        self.refuses(HEADER + 'fn f(x: int | str | bool | null | float) { return x }\nprint(f(1))\n', "union_five", "more than four members")


if __name__ == "__main__":
    unittest.main()

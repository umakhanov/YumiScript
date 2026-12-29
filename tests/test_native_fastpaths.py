"""Stage G: the in-line fast paths of the v3 code generator (small-int + - * %, fused comparison branches, in-line rt_share / rt_tag).

Each program is compiled natively (also with --no-opt and under a collector that runs at every 3rd allocation) and compared with the Python
reference: stdout, exit status and the first stderr line.  The programs sit on the edges of the fast paths: the 63-bit overflow into big integers,
negative divisors and dividends, zero divisors, ints compared with floats / bools / null / strings, copy on write of shared containers.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_fastpaths
"""
import unittest

from test_native_classes import ClassCase
from test_native_closures import HEADER

EDGES = HEADER + r"""
let big = 4611686018427387903
let small = -4611686018427387904
print(big + 1, big + big, small - 1, small + small, big * 2, small * 2, big * big)
print(big - 1 + 1, small + 1 - 1, 0 - big, 0 - small, big * 1, big * 0, small * 0, 3 * -4, -3 * -4)
print(7 % 3, -7 % 3, 7 % -3, -7 % -3, 0 % 5, 6 % 3, big % 7, small % 7, 5 % big)
print(10 + 0.5, 1 + true, true + true, 2 * 1.5, 7 % 2.5, 3 - false)
print("a" + "b", [1] + [2], 2 * 3 + 4 * 5 - 6)
var i = 0
var acc = 0
while i < 50 {
    acc = acc + i * i - i % 5
    i = i + 1
}
print(acc)
for k in [1, 2.5, true, false, null, "s", [1], {"a": 1}] {
    print(k == 1, k != 1, k == null, k != null)
}
"""

CMP = HEADER + r"""
fn big_neg() { return -4611686018427387904 }
fn classify(a, b) {
    if a < b { return "lt" }
    if a == b { return "eq" }
    if a > b { return "gt" }
    return "?"
}
print(classify(1, 2), classify(2, 2), classify(3, 2), classify(1.5, 2), classify(2, 2.0), classify(-1, 0), classify(big_neg(), 0))
print(classify("a", "b"), classify(true, false), classify(1, true), classify([1], [2]))
fn fits(a, b) { return a <= b and a >= 0 or a != b }
print(fits(1, 2), fits(2, 1), fits(-1, -1), fits(0, 0))
var n = 0
var x = null
while x == null {
    n = n + 1
    if n > 5 { x = n }
}
print(n, x != null, x == 6, null == null, null != x)
var t = 0
for j in range(20) {
    if j % 3 == 0 and j != 9 or j == 4 { t = t + j }
}
print(t)
try { print(1 < "a") } catch e { print("caught", e) }
try { print(null < 1) } catch e { print("caught", e) }
try { print(1 % 0) } catch e { print("caught", e) }
try { print(5 % 0.0) } catch e { print("caught", e) }
try { print([1] - 1) } catch e { print("caught", e) }
"""

SHARING = HEADER + r"""
fn grow(xs) {
    var ys = xs
    ys[0] = 99
    return ys
}
let a = [1, 2, 3]
let b = a
let c = grow(a)
print(a, b, c, a == b)
let m = {"k": [1, 2]}
let inner = m["k"]
var copy = inner
copy[1] = 7
print(m, inner, copy)
var rows = [[0, 0], [0, 0]]
var i = 0
while i < 2 {
    var r = rows[i]
    r[i] = i + 1
    rows[i] = r
    i = i + 1
}
print(rows)
let lb = collections.list_builder()
lb.push([1, 2])
var got = lb.get(0)
got[0] = 5
print(lb.get(0), got, lb.len())
"""


class FastPathTests(ClassCase):
    def test_edges(self):
        self.same(EDGES, "fp_edges", stress=(None, 3))

    def test_comparisons(self):
        self.same(CMP, "fp_cmp")

    def test_sharing(self):
        self.same(SHARING, "fp_share", stress=(None, 1, 5))


if __name__ == "__main__":
    unittest.main()

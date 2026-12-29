"""Stage G, phase 7: `range(...)` as a value in profile v3 (rt/range.yus): printing, len, indexing (negative, out of range, wrong type), iteration through a variable,
==, truthiness, collections functions, ints of any size as bounds and step, argument errors.  `for x in range(...)` written in place stays the counting loop of
ir3.lower_for (small ints only: bigint bounds there are refused: "range takes numbers below 2 ** 62 in a built program").  Compared with the reference (stdout, first stderr line, status).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_range
"""
import unittest

from test_native_classes import ClassCase

PROGRAM = r'''import std.collections as collections
let r = range(1, 6, 2)
print(r)
print(range(3), range(2, 5), range(5, 0, -2), range(0))
print(len(r), len(range(0)), len(range(10, 0, -3)), len(range(5, 1)), len(range(1, 2)))
print(r[0], r[-1], r[2], r[true], r[-3])
try { print(r[3]) } catch e { print(e) }
try { print(r[-4]) } catch e { print(e) }
try { print(r["a"]) } catch e { print(e) }
try { print(r[1.5]) } catch e { print(e) }
try { print(r[null]) } catch e { print(e) }
for x in r { print(x) }
print(r == range(1, 6, 2), r == range(1, 7, 2), r == [1, 3, 5], range(0) == range(5, 5), range(0, 3) == range(0, 3, 1), r != range(1, 5))
print(range(0, 5, 2) == range(0, 6, 2), range(0, 5, 2) == range(0, 5, 3), range(1, 2) == range(1, 3, 2), range(3) == 3)
print(sum(r), min(r), max(r))
print(collections.sorted(r), collections.reversed(r), collections.unique(r))
print(str(r), [range(2), range(3)], {"k": range(2)})
if range(0) { print("t") } else { print("f") }
if range(2) { print("t") } else { print("f") }
try { range(0, 3, 0) } catch e { print(e) }
try { range("a") } catch e { print(e) }
try { range(1.5) } catch e { print(e) }
try { range(0, 1.5) } catch e { print(e) }
try { range(0, 3, "s") } catch e { print(e) }
try { range() } catch e { print(e) }
try { range(1, 2, 3, 4) } catch e { print(e) }
print(range(2 ** 70, 2 ** 70 + 3), len(range(2 ** 70, 2 ** 70 + 3)))
print(range(-2 ** 70, 0, 2 ** 68))
try { print(len(range(0, 2 ** 70))) } catch e { print(e) }
print(range(0, 2 ** 70)[2 ** 69], range(10 ** 20)[10 ** 19], range(2 ** 70, 2 ** 70 + 7, 3)[2], range(2 ** 70, 0, -(2 ** 69))[1])
print(len(range(0, 2 ** 62)), len(range(2 ** 70, 2 ** 70 + 7, 3)))
let big = range(2 ** 70, 2 ** 70 + 2)
for i in big { print(i) }
try { print(r + r) } catch e { print(e) }
try { print(r < r) } catch e { print(e) }
try { print(-r) } catch e { print(e) }
var v = range(3)
try { v[0] = 1 } catch e { print(e) }
print(range(true, 3), range(false, true))
var total = 0
for i in range(100000) { total = total + i }
print(total)
let nested = [range(1), range(2, 4)]
for q in nested { for z in q { print(z) } }
fn make(n) { return range(n, 0, -1) }
for k in make(3) { print(k) }
let again = r
print(again == r, len(again))
'''


class RangeValues(ClassCase):
    def test_range_as_a_value_equals_the_reference(self):
        self.same(PROGRAM, "range_values")

    def test_range_under_gc_stress_with_big_elements(self):
        self.same("let a = range(2 ** 70, 2 ** 70 + 2000)\nvar t = 0\nfor x in a { t = t + (x % 1000) }\nprint(t, len(a), a[1999], a[-1])\n"
                  "var keep = []\nvar i = 0\nwhile i < 300 {\n    keep = keep + [range(i, i + 3)]\n    i = i + 1\n}\nprint(len(keep), keep[299], keep[0] == range(3))\n", "range_stress")

    def test_item_assignment_text_of_values_that_are_not_lists_or_maps(self):
        # found with the range work: the native text was "'str' object does not support item assignment"
        self.same('var s = "ab"\ntry { s[0] = "x" } catch e { print(e) }\nvar n = 5\ntry { n[0] = 1 } catch e { print(e) }\nvar r = range(2)\ntry { r[0] = 1 } catch e { print(e) }\n'
                  'var f = 1.5\ntry { f[0] = 1 } catch e { print(e) }\n', "item_assign_text")

    def test_range_is_hashable_and_a_collections_argument(self):
        """KL-30 (range as a dict key / set element), KL-31 (collections.contains / set_union / set_intersection take a range): round 8.
        Equal ranges are one key (an empty range ignores start and step, a one-element range ignores the step); contains answers without walking
        the range, for ints of any size, bools, integral floats and values that cannot be elements."""
        self.same(PROGRAM_KL30, "range_hash_contains")


PROGRAM_KL30 = r'''import std.collections as collections
fn t(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR " + str(e)) }
}
let rs = [range(0), range(5), range(2, 9, 3), range(9, 2, -3), range(5, 5), range(3, 4), range(3, 4, 5), range(-3, 3), range(0, 2 ** 70, 2 ** 65), range(2 ** 64, 2 ** 64 + 4), range(10, 0, -1)]
let xs = [0, 1, 2, 3, 5, 8, 9, -3, true, false, 2.0, 2.5, 2.0 ** 65, "a", null, [1], 2 ** 65, 2 ** 64 + 2, 2 ** 70]
for r in rs {
    for x in xs {
        t("contains " + str(r) + " " + str(x), fn() => collections.contains(r, x))
    }
}
var m = {}
for r in rs { m[r] = len(r) }
print(m)
t("empty", fn() => m[range(0, 0)])
t("one", fn() => m[range(3, 4, 99)])
t("same", fn() => m[range(2, 9, 3)])
t("same2", fn() => m[range(2, 10, 3)])
t("other", fn() => m[range(2, 12, 3)])
let s = @{range(3), range(0, 3), range(0, 3, 1), range(1, 3), range(0), range(5, 5), 1, "x", (1, 2), range(2, 9, 3)}
print(s, len(s))
t("in-set", fn() => collections.contains(s, range(0, 3)))
t("in-set2", fn() => collections.contains(s, range(0, 4)))
fn tuple_key() {
    var q = {}
    q[(range(2), 1)] = 5
    return q[(range(0, 2), 1)]
}
t("tuple-key", tuple_key)
t("nested-set", fn() => @{@{range(2)}, @{range(0, 2)}})
t("union", fn() => collections.set_union(@{1}, range(3)))
t("union-down", fn() => collections.set_union(@{9}, range(3, 0, -1)))
t("union-empty", fn() => collections.set_union(@{9}, range(0)))
t("inter", fn() => collections.set_intersection(@{1, 2, 7}, range(3)))
t("inter-empty", fn() => collections.set_intersection(@{1, 2}, range(5, 5)))
t("union-first-arg", fn() => collections.set_union(range(3), @{1}))
t("union-int", fn() => collections.set_union(@{1}, 5))
'''


if __name__ == "__main__":
    unittest.main()

"""Stage G, phase 5: sets `@{...}` in profile v3 (a flagged map: rt/set.yus), differential against the reference.

Iteration order of a set is not promised by the language; the programs below iterate only sets of ints, which the native code visits in ascending order.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_sets
"""
import unittest

from test_native_classes import ClassCase
from test_native_closures import HEADER


class SetTests(ClassCase):
    def test_sets(self):
        self.same(HEADER + r'''
let s = @{3, 1, 2, 3}
let e = @{}
print(s, len(s), e, len(e), s == @{1, 2, 3}, s != @{1}, @{1, 2} == [1, 2], @{} == {})
print(collections.contains(s, 2), collections.contains(s, 9))
print(collections.set_union(s, @{9}), collections.set_intersection(s, @{1, 9}), collections.set_union(s, [7, 7]), collections.set_intersection(s, "ab"))
for x in s { print(x) }
print(collections.sorted(s), collections.unique(s))
print(@{(1, 2)}, @{"b", "a", "ab"} == @{"a", "b", "ab"}, @{"b", "a", "ab"})
print(s < @{1,2,3,4}, s <= s, s < s, s > @{1}, s >= s, s > s, @{1, 9} < s, @{1, 9} > s)
print(sum(s), min(s), max(s))
var m = {}
m[s] = 1
m[@{1, 2, 3}] = 2
print(m, len(m))
print(s - @{1}, s - s, e - s)
print(@{1, 1.0, true}, @{10, 3, 8, 3, 100}, @{"é", "z", "a"}, @{null, false})
let l = [s, s]
print(l[0] == l[1], l)
if e { print("no") } else { print("empty falsy") }
if s { print("set truthy") }
for t in [@{1}, @{2}] { print(len(t)) }
try { print(s[0]) } catch err { print(err) }
try { print(s + @{4}) } catch err { print(err) }
try { print(s - 1) } catch err { print(err) }
try { print(@{[1]}) } catch err { print(err) }
try { print(collections.set_union([1], s)) } catch err { print(err) }
try { print(s < [1]) } catch err { print(err) }
try { print(collections.items(s)) } catch err { print(err) }
var vs = @{1}
try { vs[1] = 2 } catch err { print(err) }
fn f(x: set[int]) { return len(x) }
print(f(@{1, 2}))
try { f(@{"a"}) } catch err { print(err) }
try { f([1]) } catch err { print(err) }
try { f({1: 2}) } catch err { print(err) }
fn g(x: map[int, int]) { return len(x) }
try { g(@{1}) } catch err { print(err) }
let o: set[str]? = null
print(o)
''', "sets_all")

    def test_sets_in_collections_and_classes(self):
        self.same(HEADER + r'''
class Tags(names: set[str], count: int = 0) {
    fn has(x) { return collections.contains(self.names, x) }
    fn merged(other) { return Tags(collections.set_union(self.names, other.names)) }
}
let a = Tags(@{"x", "y"})
let b = Tags(@{"y", "z"})
print(a.has("x"), a.has("q"), a.merged(b).names, len(a.merged(b).names))
var seen = @{}
var i = 0
while i < 5 {
    seen = collections.set_union(seen, [i % 3])
    i = i + 1
}
print(seen, len(seen))
let nested = @{@{1, 2}, @{2, 1}, @{3}}
print(len(nested), nested)
''', "sets_classes")

    def test_set_literal_of_many_elements(self):
        values = ", ".join(str(i * 37 % 1001) for i in range(300))
        self.same(HEADER + "let s = @{" + values + "}\nprint(len(s))\nvar total = 0\nfor x in s { total = total + x }\nprint(total, collections.contains(s, 37), collections.contains(s, 38))\n", "sets_many")

    def test_reversed_and_json_encode_refuse_sets(self):
        """KL-32 (reversed of a set) and KL-33 (json.encode of a set, also nested): round 8.  A set has no order and is no JSON value; the reference
        refuses both with the texts below.  Lists, strings, ranges and maps stay reversible; a non-iterable gets the reference's 'not reversible'."""
        self.same(HEADER + r'''import std.json as json
fn t(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR " + str(e)) }
}
t("set", fn() => collections.reversed(@{1, 2, 3}))
t("empty set", fn() => collections.reversed(@{}))
t("list", fn() => collections.reversed([1, 2, 3]))
t("range", fn() => collections.reversed(range(4)))
t("str", fn() => collections.reversed("abc"))
t("map", fn() => collections.reversed({"a": 1, "b": 2}))
t("int", fn() => collections.reversed(5))
t("null", fn() => collections.reversed(null))
t("json empty", fn() => json.encode(@{}))
t("json set", fn() => json.encode(@{1, 2}))
t("json in list", fn() => json.encode([@{1}]))
t("json in map", fn() => json.encode({"a": @{"x"}}))
t("json range", fn() => json.encode(range(3)))
t("json map", fn() => json.encode({"a": [1, 2.5, null, true]}))
''', "sets_reversed_json")


if __name__ == "__main__":
    unittest.main()

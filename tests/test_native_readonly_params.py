"""KL-45: a container passed to a user function that only READS that parameter is not marked shared, so the caller's next write does not copy it.

Run:  YUMI_NATIVE_VM=$PWD/native_runtime/target/release/yumiscript python3 -m unittest discover -s tests -p "test_native_readonly_params.py"

Two kinds of evidence:
  * effect: the `A_read_in_fn` shape (`m[i] = i; t = t + size(m)`) makes no copy per iteration (`native_mem_stats()["collection_copies"]`, a v3 builtin);
  * safety: every program below is a hazard for the optimisation (the callee or another argument writes the container, the callee returns or keeps the
    parameter or one of its elements, default values, recursion, loops that pass and then write); each must give the reference's stdout, exit status
    and first error line.  YumiScript containers have value semantics (a callee sees the container as it was at the call), which the reference implements by
    copying and the native backend by copy-on-write, so any missed sharing mark shows up as a changed value.
"""
import unittest

from test_native_backend import run_native
from test_native_v3 import V3Case

COPIES = """
fn size(m) { return len(m) }
var m = {}
var i = 0
var t = 0
let c0 = native_mem_stats()["collection_copies"]
while i < 2000 {
    m[i] = i
    t = t + size(m)
    i = i + 1
}
let c1 = native_mem_stats()["collection_copies"]
print(t, c1 - c0 < 10)
"""

PROGRAMS = {
    # the callee writes a global container that it also received
    "callee_writes_the_global_it_received": """
var g = [1, 2, 3]
fn gw(p) {
    g[1] = 55
    return len(p) + p[1]
}
print(gw(g), g)
print(gw(g), g)
""",
    # another argument is a call that writes the container before the callee runs
    "call_in_another_argument_writes": """
var g = [1, 2, 3]
fn writer() {
    g[0] = 99
    return 0
}
fn f(p, q) { return p[0] + q }
print(f(g, writer()))
print(g)
var h = [4, 5]
fn writer2() {
    h[0] = 77
    return 1
}
fn f2(q, p) { return p[0] + q }
print(f2(writer2(), h))
""",
    "callee_returns_the_parameter": """
fn same(p) { return p }
var a = [1, 2]
var b = same(a)
b[0] = 9
print(a, b)
a[1] = 8
print(a, b)
""",
    "callee_returns_an_element": """
fn first(p) { return p[0] }
var a = [[1, 2], [3]]
var x = first(a)
x[0] = 9
print(a, x)
""",
    "callee_returns_the_parameter_plus_empty": """
fn dup(p) { return p + [] }
var a = [1, 2]
var c = dup(a)
c[1] = 7
print(a, c)
a[0] = 5
print(a, c)
""",
    "callee_returns_the_parameter_through_or": """
fn pick(p) { return len(p) > 5 or p }
var a = [1, 2]
var r = pick(a)
r[0] = 9
print(a, r)
""",
    "callee_returns_a_loop_variable": """
fn last(p) {
    var r = null
    for x in p { r = x }
    return r
}
var a = [[1], [2]]
var l = last(a)
l[0] = 7
print(a, l)
""",
    "callee_binds_the_parameter_with_let": """
fn f(p) {
    let q = p
    return len(q)
}
var a = [1, 2, 3]
print(f(a))
a[0] = 5
print(a)
""",
    # (assignment to a parameter or to a catch variable is refused by the native compiler: "assignment to immutable", so no hazard program for them)
    "callee_throws_the_parameter": """
fn t(p) { throw p }
var a = [1, 2]
try { t(a) } catch e {
    var c = e
    c[0] = 9
    print(c, e)
}
print(a)
""",
    "default_value_writes_the_container": """
var g = [1, 2, 3]
fn h() {
    g[0] = 99
    return 5
}
fn f(p, n = h()) { return p[0] + n }
print(f(g))
print(g)
""",
    "recursion_with_writes_between_calls": """
fn depth(p, n) {
    if n == 0 { return len(p) }
    return depth(p, n - 1)
}
var a = [1, 2, 3]
var i = 0
var t = 0
while i < 6 {
    a[0] = i
    t = t + depth(a, 3)
    a = a + [i]
    i = i + 1
}
print(t, a)
""",
    "loop_pass_then_write_list_and_map": """
fn size(m) { return len(m) }
fn total(m) {
    var s = 0
    for x in m { s = s + x }
    return s
}
var l = []
var m = {}
var i = 0
var t = 0
while i < 50 {
    l = l + [i]
    m[i] = i * 2
    t = t + size(l) + size(m) + total(l)
    i = i + 1
}
print(t, size(l), size(m), total(l))
""",
    "nested_containers_read_then_inner_rewritten": """
fn total(p) {
    var s = 0
    for x in p { s = s + len(x) }
    return s
}
var m = [[1], [2, 3]]
var i = 0
var t = 0
while i < 5 {
    m[0] = m[0] + [i]
    t = t + total(m)
    i = i + 1
}
print(t, m)
""",
    "element_read_as_a_scalar": """
fn peek(p) { return len(p[0]) + p[1][0] }
var inner = [1, 2]
var m = [inner, [10]]
print(peek(m))
inner[0] = 9
m[1][0] = 20
print(peek(m), inner, m)
""",
    "comparisons_and_str_of_the_parameter": """
fn same_as(p, q) { return p == q }
fn show(p) { return str(p) }
var a = [1, 2]
var s = show(a)
a[0] = 3
print(s, show(a), same_as(a, [3, 2]), same_as(a, [1, 2]))
""",
    "same_container_as_both_parameters": """
fn both(p, q) { return len(p) + len(q) }
var a = [1, 2]
var n = both(a, a)
a[0] = 5
print(n, both(a, a), a)
""",
    "read_only_callee_inside_a_larger_expression": """
fn size(m) { return len(m) }
var m = [1]
var i = 0
var t = 0
while i < 4 {
    m = m + [i]
    t = t + size(m) * 2 + size(m)
    m[0] = t
    i = i + 1
}
print(t, m)
""",
    "callee_catches_a_conversion_error": """
fn safe(p) {
    try { return int(p[0]) } catch e { return -1 }
}
var a = ["12", "x"]
print(safe(a))
a[0] = "z"
print(safe(a), a)
""",
    "callee_is_called_through_a_function_value": """
fn size(m) { return len(m) }
var f = size
var a = [1, 2, 3]
print(f(a))
a[0] = 4
print(f(a), a)
""",
    "runtime_error_in_the_callee_keeps_the_caller_intact": """
fn bad(p) { return p[10] }
var a = [1, 2, 3]
try { print(bad(a)) } catch e { print(e) }
a[0] = 9
print(a)
""",
}


class ReadOnlyParams(V3Case):
    def test_no_copy_per_iteration_when_the_callee_only_reads(self):
        binary = self.build_v3(self.snippet(COPIES, "kl45_copies"), "kl45_copies")
        run = run_native(binary)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "2001000 true")

    def test_hazard_programs_match_the_reference(self):
        for name, text in PROGRAMS.items():
            with self.subTest(program=name):
                self.check(text, "kl45_" + name)


if __name__ == "__main__":
    unittest.main()

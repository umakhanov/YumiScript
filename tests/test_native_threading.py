"""Stage G, phase 10: native std.threading (selfhost/std/threading.yus): map(fn, items, workers = 4) against the reference (ThreadPoolExecutor).

One program run by the reference and natively (normal, GC stress, --no-opt): the results and their order, every argument error, the first failing item, nested maps.
Known difference (documented in threading.yus): the calls run one after another on the calling thread (no native thread: the heap, allocator and non-moving
collector are single-threaded and values are copies), so `workers` gives no speed-up and later items are not called after a failing one.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/..:$PWD python3 -m unittest test_native_threading
"""
import unittest

from test_native_classes import ClassCase

PROGRAM = r'''import std.threading as threading
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn sq(x) { return x * x }
fn bad(x) {
    if x == 3 { throw "three" }
    return x
}
tryit("ok", fn() => threading.map(sq, [1, 2, 3]))
tryit("empty", fn() => threading.map(sq, []))
tryit("workers0", fn() => threading.map(sq, [1], 0))
tryit("workers33", fn() => threading.map(sq, [1], 33))
tryit("workers str", fn() => threading.map(sq, [1], "2"))
tryit("workers float", fn() => threading.map(sq, [1], 2.0))
tryit("workers bool", fn() => threading.map(sq, [1], true))
tryit("bad", fn() => threading.map(bad, [1, 2, 3, 4]))
tryit("string", fn() => threading.map(fn(c) => c + "!", "abc"))
tryit("map", fn() => threading.map(fn(k) => k, {"a": 1, "b": 2}))
tryit("tuple", fn() => threading.map(sq, (1, 2)))
tryit("int", fn() => threading.map(sq, 5))
tryit("null items", fn() => threading.map(sq, null))
tryit("not fn", fn() => threading.map(5, [1]))
tryit("zero args fn", fn() => threading.map(fn() => 1, [1]))
tryit("two args fn", fn() => threading.map(fn(a, b) => a, [1]))
tryit("nested", fn() => threading.map(fn(x) => threading.map(sq, [x, x + 1]), [1, 2]))
tryit("list result", fn() => threading.map(fn(x) => [x, str(x)], [1, 2]))
tryit("workers 1", fn() => threading.map(sq, [4, 5], 1))
tryit("workers 32", fn() => threading.map(sq, [4, 5], 32))
tryit("kw none", fn() => threading.map(sq, [1, 2], null))
tryit("order", fn() => threading.map(fn(x) => x * 10, [5, 4, 3, 2, 1, 0], 3))
tryit("strings", fn() => threading.map(fn(s) => s + s, ["a", "b"]))
tryit("big", fn() => threading.map(fn(x) => x + 1, [1000000000000, 2]))
tryit("first error wins", fn() => threading.map(fn(x) => bad(x + 1), [2, 5, 2]))
'''


class ThreadingCase(ClassCase):
    def test_map_matches_the_reference(self):
        done = self.same(PROGRAM, "threading_map")
        self.assertGreaterEqual(done.stdout.count("\n"), 24)
        self.assertIn("ok [1, 4, 9]", done.stdout)
        self.assertIn("three", done.stdout)


if __name__ == "__main__":
    unittest.main()

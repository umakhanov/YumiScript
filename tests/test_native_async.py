"""Stage G, phase 11: native std.async (selfhost/std/async.yus): gather(functions) against the reference (asyncio.gather over asyncio.to_thread).

One program run by the reference and natively (normal, GC stress, --no-opt): the results and their order, the check of the argument, the exception of a failing function, nested gathers.
Known differences (documented in async.yus): the functions run one after another on the calling thread (no native thread; see docs/stages/g.md phase 10, std.threading), so sleeps add
up, a function that waits for another one of the list never finishes, and after the first failing function the later ones are not called.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/..:$PWD python3 -m unittest test_native_async
"""
import unittest

from test_native_classes import ClassCase

PROGRAM = r'''import std.async as tasks
import std.collections as collections
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn five() { return 5 }
fn bad() { throw "three" }
fn pair() { return [1, "x"] }
fn nothing() { return null }
fn many(n) {
    let out = collections.list_builder()
    var i = 0
    while i < n {
        out.push(fn() => i)
        i = i + 1
    }
    return out.to_list()
}
tryit("ok", fn() => tasks.gather([fn() => 5, fn() => 8]))
tryit("named", fn() => tasks.gather([five, pair, nothing]))
tryit("empty", fn() => tasks.gather([]))
tryit("one", fn() => tasks.gather([fn() => "only"]))
tryit("maps", fn() => tasks.gather([fn() => {"a": 1}, fn() => {"b": [2, 3]}]))
tryit("float", fn() => tasks.gather([fn() => 1.5, fn() => 2 * 3]))
tryit("failing", fn() => tasks.gather([five, bad]))
tryit("failing first", fn() => tasks.gather([bad, five]))
tryit("not a list map", fn() => tasks.gather({"a": five}))
tryit("not a list tuple", fn() => tasks.gather((five, five)))
tryit("not a list text", fn() => tasks.gather("abc"))
tryit("not a list number", fn() => tasks.gather(5))
tryit("not a list null", fn() => tasks.gather(null))
tryit("element number", fn() => tasks.gather([five, 5]))
tryit("element text", fn() => tasks.gather(["x"]))
tryit("element null", fn() => tasks.gather([null]))
tryit("element list", fn() => tasks.gather([[five]]))
tryit("nested", fn() => tasks.gather([fn() => tasks.gather([five, five]), fn() => tasks.gather([])]))
tryit("closures", fn() => tasks.gather([fn() => 1 + 1, fn() => len("abc")]))
tryit("a hundred", fn() => len(tasks.gather(many(100))))
tryit("results", fn() => tasks.gather([fn() => "é", fn() => true, fn() => false]))
'''


class AsyncCase(ClassCase):
    def test_gather_matches_the_reference(self):
        done = self.same(PROGRAM, "async_gather")
        self.assertGreaterEqual(done.stdout.count("\n"), 20)
        self.assertIn("ok [5, 8]", done.stdout)
        self.assertIn("expected a list of zero-argument functions", done.stdout)
        self.assertIn("three", done.stdout)


if __name__ == "__main__":
    unittest.main()

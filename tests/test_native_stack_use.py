"""How deep a native program may go: the frames of recursive functions are no larger than in 0.7.0, and a text that json.parse reads never ends a program, wherever it is read (SEC-22).

Run:  cd tests && python3 -m unittest test_native_stack_use      (YUMI_QEMU_AARCH64: also for ARM64)
"""
import os
import resource
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
QEMU = os.environ.get("YUMI_QEMU_AARCH64") or shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
DEPTH = """import std.tasks as tasks
fn plain(n) { if n == 0 { return 0 }
    return 1 + plain(n - 1) }
fn walk(tree) {
    var s = 1
    for child in tree { s = s + walk(child) }
    return s
}
fn nest(n) {
    var t = []
    for i in range(n) { t = [t] }
    return t
}
print(%s)
"""
# json.parse at every depth around the limits; `under`: with that many calls above it, up to where the calls themselves leave no room
JSON = """import std.json as json
import std.tasks as tasks
fn text(kind, n) { return if kind == "list" { "[" * n + "]" * n } else { "{\\"a\\":" * n + "1" + "}" * n } }
fn ask(kind, n) {
    try {
        json.parse(text(kind, n))
        return "ok"
    } catch e { return if e.message.has("nesting exceeds") { "refused" } else { e.message } }
}
fn under(k, kind, n) { return if k == 0 { ask(kind, n) } else { under(k - 1, kind, n) + "" } }
fn all(most) {
    for kind in ["list", "map"] {
        var line = []
        for n in [1, 127, 128, 130, 5000, 9997, 9998, 9999, 20000, 100000] { line.add(ask(kind, n)) }
        print(kind, line.join(" "))
        var k = 0
        while k < most {
            if under(k, kind, 100000) != "refused" or under(k, kind, 100) != "ok" { print("wrong under", k) }
            k = k + 977
        }
    }
    // {"a": [[[... and a list of deep texts, one after another
    print(ask("map", 100), [ask("list", 30000), ask("list", 3), ask("map", 30000), ask("map", 3)].join(" "))
    return "end"
}
print(all(%d))
print(tasks.wait(tasks.spawn(all, [%d])))
print("the program goes on")
"""
WANTED = """list ok ok ok refused refused refused refused refused refused refused
map ok ok ok refused refused refused refused refused refused refused
ok refused ok refused ok
end
"""
# the same limit met inside a green thread under 30000 calls, one more at every round, while the collector runs all the time
AT_THE_LIMIT = """import std.json as json
import std.tasks as tasks
fn once(open, close) {
    try { json.parse(open * 9000 + "1" + close * 9000)
        return "read" } catch e { return e.message + " " + e.kind }
}
fn under(k, open, close) { return if k == 0 { once(open, close) } else { under(k - 1, open, close) + "" } }
for k in range(30000, 30004) {
    let a = tasks.wait(tasks.spawn(fn() => under(k, "[", "]"), []))
    let b = tasks.wait(tasks.spawn(fn() => under(k, "{\\"k\\": ", "}"), []))
    print(a == b, a)
}
"""


def usual_stack():
    resource.setrlimit(resource.RLIMIT_STACK, (8 << 20, resource.getrlimit(resource.RLIMIT_STACK)[1]))


class StackUse(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def program(self, source, *options):
        path, exe = Path(self.temp.name, "p.yus"), Path(self.temp.name, "p")
        path.write_text(source, encoding="utf-8")
        built = subprocess.run([YUMIC, "build", str(path), "-o", str(exe), "--profile=v3", *options], capture_output=True, text=True, timeout=200)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        return str(exe)

    def test_recursion_reaches_as_deep_as_in_0_7_0(self):
        for call, main, thread in (("plain(%d)", 130868, 60555), ("walk(nest(%d))", 51766, 24422)):
            for expression, depth in ((call % main, main), ("tasks.wait(tasks.spawn(fn() => %s, []))" % (call % thread), thread)):
                with self.subTest(expression):
                    seen = subprocess.run([self.program(DEPTH % expression)], capture_output=True, text=True, timeout=200, preexec_fn=usual_stack)
                    self.assertEqual((seen.returncode, seen.stdout), (0, "%d\n" % (depth + (call[0] == "w"))), seen.stderr)

    def test_a_deep_json_text_is_an_error_that_catch_gets(self):
        # (15000 and 40000 calls of `under` leave room for the calls that build and read the text)
        for options, run in (([], []), (["--no-opt"], []), (["--target=aarch64-linux"], [QEMU])):
            with self.subTest(options=options):
                if run == [None]:
                    self.skipTest("no qemu-aarch64")
                seen = subprocess.run([*run, self.program(JSON % (40000, 15000), *options)], capture_output=True, text=True, timeout=600, preexec_fn=usual_stack)
                self.assertEqual((seen.returncode, seen.stdout), (0, WANTED * 2 + "the program goes on\n"), seen.stderr)

    def test_the_error_at_the_limit_has_room_for_a_collection(self):
        text = "true std.json.parse: JSON nesting exceeds supported depth data\n"
        for options, run, every in (([], [], "301"), (["--target=aarch64-linux"], [QEMU], "2001")):
            with self.subTest(options=options):
                if run == [None]:
                    self.skipTest("no qemu-aarch64")
                seen = subprocess.run([*run, self.program(AT_THE_LIMIT, *options)], capture_output=True, text=True, timeout=600, preexec_fn=usual_stack,
                                      env=dict(os.environ, YUMI_GC_STRESS=every, YUMI_HEAP_CHECK="1"))
                self.assertEqual((seen.returncode, seen.stdout), (0, text * 4), seen.stderr)

    def test_variables_that_share_a_place_keep_their_values_across_waits_and_collections(self):
        # closures, try/catch/finally, loop variables and calls with eight arguments, in seven threads that change at every step
        source, wanted = [Path(ROOT, "tests", "fixtures", "shared_places." + e).read_text(encoding="utf-8") for e in ("yus", "txt")]
        for options, run in (([], []), (["--no-opt"], []), (["--target=aarch64-linux"], [QEMU])):
            if run == [None]:
                self.skipTest("no qemu-aarch64")
            exe = self.program(source, *options)
            for every in ("0", "1", "3", "7"):
                with self.subTest(options=options, every=every):
                    seen = subprocess.run([*run, exe], capture_output=True, text=True, timeout=600, env=dict(os.environ, YUMI_GC_STRESS=every, YUMI_HEAP_CHECK="1"))
                    self.assertEqual((seen.returncode, seen.stdout), (0, wanted), seen.stderr)


if __name__ == "__main__":
    unittest.main()

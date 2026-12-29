"""std.parallel (docs/yep/YEP-0015-parallel-map.md): work in several processes, results in order, errors in the caller, nothing left behind.

Run:  cd tests && python3 -m unittest test_native_parallel
"""
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
STRESS = {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}

VALUES = """class Point(x, y) { fn far() { return self.x * self.x + self.y * self.y } }
print(parallel.map(fn(p) => p.far(), [Point(1, 2), Point(3, 4)]))
let made = parallel.map(fn(i) => Point(i, i * 0.5), [1, 2, 3])
print(made[2].far(), made[0].y)
let parts = parallel.map(fn(i) => {"k": [i, 2 ** 80 + i, -(2 ** 70), 1.5, null, true, false, "жук", (1, i)], "s": @{i}, "f": [i * 0.5, 2.5], "e": []}, [1, 2])
print(parts)
var own = parts[0]["k"]
own.add(1)
own[0] = "new"
print(len(own), parts[0]["k"][0])
var floats = parallel.map(fn(i) => [0.5] * 9 + [i / 4], [1])[0]
floats = floats + [2.5]
print(floats)
print(parallel.map(fn(s) => s + "!", ["a", "b"]), parallel.map(fn(x) => x, []), parallel.map(fn(x) => x * x, range(5)))
print(parallel.map(fn(n) => len("x" * n), [3000000, 0, 5]), [len(x) for x in []] if false else "")
let all = parallel.map(fn(i) => i * 3, range(20000))
print(len(all), all[0], all[19999], all[777])
print(parallel.map(["a", "b"], fn(s) => s + "?"), parallel.map(range(3), str), parallel.map((1, 2), fn(x) => x + 1, 2), parallel.map([], str), parallel.map(str, range(2)))
class Body(mass, note) { fn heavier() { self.mass = self.mass + 0.5
        return self } }
let bodies = parallel.map(fn(i) => Body(i * 0.5 + 0.25, "n" + str(i)), [1, 2, 3])
print(bodies[2].mass, bodies[2].note, [bodies[1].heavier().mass + 1.0, bodies[0].mass], parallel.map(fn(x) => x.heavier().mass, bodies))
"""

ERRORS = """import std.system as system
fn odd(i) {
    if i > 2 { throw "odd " + str(i) }
    return i
}
fn place(i) { return [1, 2][i] }
class Node(next) {}
fn ring(i) {
    var node = Node(null)
    node.next = node
    return node
}
fn quits(i) { system.exit(3) }
fn check(f, items) { try { print(parallel.map(f, items)) } catch e { print("caught:", e) } }
check(odd, range(100))
check(place, [0, 1, 2, 3])
check(fn(i) => fn() => i, [1])
check(fn(i) => [1, {"a": check}], [1])
check(ring, [1])
check(quits, [1, 2])
check(3, [1])
try { parallel.map(place, [0], 0) } catch e { print("caught:", e) }
print(parallel.map(odd, [1, 7]))
"""


class Parallel(unittest.TestCase):
    maxDiff = 3000

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def build(self, text, *flags, suffix=""):
        src, exe = Path(self.dir.name) / "p.yus", Path(self.dir.name) / ("p" + suffix)
        src.write_text(text)
        r = subprocess.run([YUMIC, "build", str(src), "-o", str(exe), "--profile=v3", *flags], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return exe

    def run_it(self, exe, env=None):
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120, env=dict(os.environ, **(env or {})))
        return r.returncode, r.stdout, re.sub(r"\S*/", "", r.stderr)

    def children(self, pid):
        out = []
        for d in Path("/proc").iterdir():
            if d.name.isdigit():
                try:
                    if int((d / "stat").read_text().rsplit(")", 1)[1].split()[1]) == pid:
                        out.append(int(d.name))
                except (OSError, IndexError):
                    pass
        return out

    def gone(self, pids, seconds=5):
        def running(pid):
            try:
                return Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0] != "Z"
            except OSError:  # it ended, also between two looks
                return False

        end = time.time() + seconds
        while time.time() < end:
            left = [p for p in pids if running(p)]
            if not left:
                return True
            time.sleep(0.02)
        return False

    def test_values_come_back_in_order_as_copies(self):
        exe = self.build(VALUES.replace(', [len(x) for x in []] if false else ""', ""))
        want = """[5, 25]
11.25 0.5
[{k: [1, 1208925819614629174706177, -1180591620717411303424, 1.5, null, true, false, жук, (1, 1)], s: @{1}, f: [0.5, 2.5], e: []}, {k: [2, 1208925819614629174706178, -1180591620717411303424, 1.5, null, true, false, жук, (1, 2)], s: @{2}, f: [1.0, 2.5], e: []}]
10 1
[0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.25, 2.5]
[a!, b!] [] [0, 1, 4, 9, 16]
[3000000, 0, 5]
20000 0 59997 2331
[a?, b?] [0, 1, 2] [2, 3] [] [0, 1]
1.75 n3 [2.75, 0.75] [1.25, 2.25, 2.25]
"""
        for env in ({}, STRESS):
            self.assertEqual(self.run_it(exe, env), (0, want, ""), env)

    def test_the_first_error_is_raised_in_the_caller(self):
        exe = self.build(ERRORS)
        want = """caught: odd 3
caught: p.yus:6:22: list index out of range
caught: p.yus:14:34: std.parallel.map: a function cannot be sent back from a worker process
caught: p.yus:14:34: std.parallel.map: a function cannot be sent back from a worker process
caught: p.yus:14:34: std.parallel.map: a value that is nested more than 1000 deep or holds itself cannot be sent back from a worker process
caught: p.yus:14:34: std.parallel.map: a worker process ended with status 3 before its work was done
caught: p.yus:14:34: std.parallel.map: expected a list and a function
caught: p.yus:22:7: std.parallel.map: workers must be 1..256
"""
        for env in ({}, STRESS):
            rc, out, err = self.run_it(exe, env)
            self.assertEqual((rc, re.sub(r"/\S*/", "", out)), (1, want), env)
            self.assertEqual(err, "YumiScript error: p.yus:3:16: uncaught exception: odd 7\n")

    def test_it_really_uses_several_processes(self):
        exe = self.build("""import std.time as time
let start = time.monotonic()
print(parallel.map(fn(i) => time.sleep(0.4), range(8), 8))
print(time.monotonic() - start < 1.6, parallel.cores() >= 1)
""")
        self.assertEqual(self.run_it(exe), (0, "[%s]\ntrue true\n" % ", ".join(["null"] * 8), ""))

    def test_the_workers_end_with_the_program(self):
        exe = self.build("import std.time as time\nprint(\"go\")\nparallel.map(fn(i) => time.sleep(60), range(4), 4)\n")
        p = subprocess.Popen([str(exe)], stdout=subprocess.PIPE)
        try:
            self.assertEqual(p.stdout.readline(), b"go\n")
            end = time.time() + 5
            while len(self.children(p.pid)) < 4 and time.time() < end:
                time.sleep(0.02)
            workers = self.children(p.pid)
            self.assertEqual(len(workers), 4)
        finally:
            p.send_signal(signal.SIGKILL)
            p.wait()
            p.stdout.close()
        self.assertTrue(self.gone(workers), workers)

    def test_a_deadline_ends_the_workers_and_the_program_goes_on(self):
        exe = self.build("""import std.tasks as tasks
import std.time as time
let start = time.monotonic()
let t = tasks.spawn(fn() => parallel.map(fn(i) => time.sleep(30), range(3), 3), timeout = 0.3)
try { tasks.wait(t) } catch e { print("late") }
print(time.monotonic() - start < 5)
print(parallel.map(fn(i) => i + 1, [1, 2]))
print(input())
""")
        p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            self.assertEqual([p.stdout.readline() for _ in range(3)], [b"late\n", b"true\n", b"[2, 3]\n"])
            self.assertEqual(self.children(p.pid), [])
            self.assertEqual(len(os.listdir("/proc/%d/fd" % p.pid)), 3)
            self.assertEqual(p.communicate(b"end\n", timeout=20)[0], b"end\n")
        finally:
            p.kill()
            p.wait()

    def test_a_server_answers_while_the_cores_work(self):
        exe = self.build("""import std.web as web
import std.time as time
let app = web.app()
web.route(app, "GET", "/slow", fn(r) => web.json(parallel.map(fn(i) => time.sleep(1.5), range(2), 2)))
web.route(app, "GET", "/quick", fn(r) => web.json("quick"))
web.serve(app, 0)
""")
        p = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            port = None
            while port is None:
                line = p.stdout.readline().decode()
                self.assertTrue(line, "the server ended")
                found = re.search(r":(\d{4,5})\b", line)
                port = found and int(found[1])
            import threading
            slow = []
            thread = threading.Thread(target=lambda: slow.append(urllib.request.urlopen("http://127.0.0.1:%d/slow" % port, timeout=30).read()))
            thread.start()
            time.sleep(0.4)
            self.assertEqual(len(self.children(p.pid)), 2)
            for _ in range(5):
                at = time.time()
                self.assertEqual(urllib.request.urlopen("http://127.0.0.1:%d/quick" % port, timeout=30).read(), b"\"quick\"")
                self.assertLess(time.time() - at, 0.5)
            self.assertEqual(slow, [])
            thread.join(30)
            self.assertEqual(slow, [b"[null, null]"])
        finally:
            p.kill()
            p.wait()
            p.stdout.close()

    def test_one_after_another_where_a_program_cannot_copy_itself(self):
        text = 'var n = 0\nfn f(i) {\n    n = n + 1\n    return [1, 2, 3][i]\n}\nprint(parallel.map(f, [2, 0]), n)\ntry { parallel.map(f, [5]) } catch e { print("caught") }\n'
        wine = os.environ.get("YUMI_WINE_DIR", "")
        node = next((c for c in (os.environ.get("YUMI_NODE"), "/opt/node22/bin/node", shutil.which("node")) if c and os.path.exists(c)), None)
        ways = []
        if node:
            ways.append(("wasm32", [node, str(ROOT / "selfhost/native/targets/wasm/host/run_node.js")]))
        if os.path.isdir(wine):
            ways.append(("x86_64-windows", ["sh", str(ROOT / "platform" / "wine_run.sh")]))
        if not ways:
            self.skipTest("neither node nor Wine")
        for target, runner in ways:
            exe = self.build(text, "--target=" + target, suffix=".exe" if "windows" in target else ".wasm")
            r = subprocess.run([*runner, str(exe)], capture_output=True, text=True, timeout=120)
            self.assertEqual((r.returncode, r.stdout.replace("\r", "")), (0, "[3, 1] 2\ncaught\n"), (target, r.stderr))


if __name__ == "__main__":
    unittest.main()

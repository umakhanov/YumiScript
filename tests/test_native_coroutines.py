"""Green threads of the native runtime (selfhost/native/rt/coro.yus): std.async.gather, std.threading.map and std.time.sleep overlapping on one OS thread.

Run:  YUMI_NATIVE_VM=$PWD/native_runtime/target/release/yumiscript python3 -m unittest discover -s tests -p "test_native_coroutines.py"

Every program is compiled natively (profile v3) and compared with the reference (`yumiscript.py run`, real threads) on stdout, exit status and first error line.  Timing
questions are asked as booleans with a wide margin (a sequential run would take several times longer than the bound).  The same binaries also run with
YUMI_GC_STRESS=1 (a collection at every allocation: every stack of every green thread must be scanned) and must print the same.
"""
import os
import subprocess
import unittest

from test_native_backend import EMPTY_ENV, check_elf, run_native, run_reference
from test_native_v3 import V3Case, first_line, strip_positions
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

PROGRAMS = {
    # the sleeps of the functions overlap: four sleeps of 0.2 s take far less than 0.8 s
    "gather_overlaps_sleeps": """
import std.async as aa
import std.time as time
fn work(n) {
    time.sleep(0.2)
    return n * 2
}
let t0 = time.monotonic()
let r = aa.gather([fn() => work(1), fn() => work(2), fn() => work(3), fn() => work(4)])
let dt = time.monotonic() - t0
print(r, dt < 0.6, dt >= 0.2)
""",
    # the order of events shows real switching at sleep
    "interleaving_at_sleep": """
import std.async as aa
import std.time as time
fn a() {
    print("a1")
    time.sleep(0.3)
    print("a2")
    return "A"
}
fn b() {
    time.sleep(0.05)
    print("b1")
    time.sleep(0.05)
    print("b2")
    return "B"
}
print(aa.gather([fn() => a(), fn() => b()]))
""",
    # every function runs to its end, then the exception of the first failing one (in list order) reaches the caller
    "gather_exceptions": """
import std.async as aa
import std.time as time
fn ok(n) {
    time.sleep(0.05 + n * 0.05)
    print("done", n)
    return n
}
fn boom(msg, wait) {
    time.sleep(wait)
    throw msg
}
try {
    aa.gather([fn() => ok(1), fn() => boom("first", 0.1), fn() => boom("second", 0.01), fn() => ok(2)])
} catch e {
    print("caught", e)
}
print(aa.gather([]))
""",
    "gather_argument_errors": """
import std.async as aa
try { aa.gather(3) } catch e { print(e) }
try { aa.gather([1, 2]) } catch e { print(e) }
print(aa.gather([fn() => null, fn() => [1, {"a": 2}], fn() => "text"]))
""",
    "map_workers_and_order": """
import std.threading as th
import std.time as time
fn slow(x) {
    time.sleep(0.1)
    return x * x
}
let t0 = time.monotonic()
let r = th.map(fn(x) => slow(x), [1, 2, 3, 4, 5, 6, 7, 8], 4)
let dt = time.monotonic() - t0
print(r, dt < 0.6, dt >= 0.2)
print(th.map(fn(x) => x + 1, [], 3))
print(th.map(fn(x) => x + 1, (5, 6, 7)))
print(th.map(fn(c) => c + c, "abc", 2))
""",
    "map_first_failing_item_in_order": """
import std.threading as th
import std.time as time
fn f(x) {
    if x == 3 {
        time.sleep(0.1)
        throw "three"
    }
    if x == 5 { throw "five" }
    return x
}
try {
    th.map(fn(x) => f(x), [1, 2, 3, 4, 5, 6], 3)
} catch e {
    print("caught", e)
}
print(th.map(fn(x) => x, [1, 2, 3], 32))
try { th.map(fn(x) => x, [1], 0) } catch e { print(e) }
try { th.map(fn(x) => x, 5, 2) } catch e { print(e) }
""",
    "nested_gather_and_map": """
import std.async as aa
import std.threading as th
import std.time as time
let r = aa.gather([fn() => aa.gather([fn() => 1, fn() => 2]), fn() => th.map(fn(x) => x + 1, [1, 2, 3], 2), fn() => 7])
print(r)
fn inner(x) {
    time.sleep(0.02)
    return aa.gather([fn() => x, fn() => x * 10])
}
print(th.map(fn(x) => inner(x), [1, 2, 3, 4], 2))
""",
    # allocation-heavy functions on several stacks: the collector must keep what only a suspended stack references
    "allocation_on_many_stacks": """
import std.async as aa
import std.threading as th
import std.time as time
fn churn(n) {
    var keep = []
    var i = 0
    while i < 3000 {
        keep = keep + [str(i * n)]
        if len(keep) > 50 { keep = [] }
        if i % 500 == 0 { time.sleep(0.001) }
        i = i + 1
    }
    return n * 1000 + len(keep)
}
print(th.map(fn(x) => churn(x), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 4))
print(aa.gather([fn() => churn(1), fn() => churn(2), fn() => churn(3)]))
var fs = []
var i = 0
while i < 150 {
    let k = i
    fs = fs + [fn() => k * k]
    i = i + 1
}
let sq = aa.gather(fs)
print(len(sq), sq[149], sq[12])
""",
    "big_values_survive_a_switch": """
import std.async as aa
import std.time as time
fn build(tag, n) {
    var big = {}
    var i = 0
    while i < n {
        big[str(i)] = [tag, i, str(i) + tag]
        if i % 200 == 0 { time.sleep(0.001) }
        i = i + 1
    }
    return big
}
let parts = aa.gather([fn() => build("x", 1500), fn() => build("y", 1200), fn() => build("z", 900)])
print(len(parts[0]), len(parts[1]), len(parts[2]), parts[0]["1499"], parts[1]["7"], parts[2]["899"])
""",
    # a deep recursion inside a green thread ends with the language's own error (the recursion limit of each stack), like in the reference
    "recursion_limit_in_a_green_thread": """
import std.async as aa
fn deep(n) {
    if n == 0 { return 0 }
    return 1 + deep(n - 1)
}
print(aa.gather([fn() => deep(50), fn() => deep(100)]))
print(aa.gather([fn() => deep(100000000)]))
""",
    "sleep_without_green_threads_is_unchanged": """
import std.time as time
let t0 = time.monotonic()
time.sleep(0.1)
print(time.monotonic() - t0 >= 0.1)
""",
}


# std.net has no reference counterpart in Python: the expected text is written out
NET_PROGRAMS = {
    # a server and three clients in one process: accept, read_line and sleep wait in the scheduler, the clients' waits overlap
    "net_echo_in_one_process": (r'''import std.async as aa
import std.net as net
import std.time as time

let listener = net.listen("127.0.0.1", 0)
let port = net.local_port(listener)

fn handle(c) {
    let line = net.read_line(c)
    net.send(c, "echo:" + line + "\n")
    net.close(c)
    return line
}

fn server(n) {
    var conns = []
    var i = 0
    while i < n {
        conns = conns + [net.accept(listener)]
        i = i + 1
    }
    return aa.gather([fn() => handle(conns[0]), fn() => handle(conns[1]), fn() => handle(conns[2])])
}

fn client(id, wait) {
    let c = net.connect("127.0.0.1", port)
    time.sleep(wait)
    net.send(c, "hello" + str(id) + "\n")
    let reply = net.read_line(c)
    net.close(c)
    return reply
}

let t0 = time.monotonic()
let r = aa.gather([fn() => server(3), fn() => client(1, 0.3), fn() => client(2, 0.1), fn() => client(3, 0.2)])
let dt = time.monotonic() - t0
print(r, dt < 0.55)
net.close(listener)
''', "[[hello1, hello2, hello3], echo:hello1, echo:hello2, echo:hello3] true\n"),
    # the receive timeout of a connection is honoured while other green threads run
    "net_timeout_with_other_threads": (r'''import std.async as aa
import std.net as net
import std.time as time

let listener = net.listen("127.0.0.1", 0)
let port = net.local_port(listener)

fn silent_server() {
    let c = net.accept(listener)
    time.sleep(0.4)
    net.close(c)
    return "server done"
}

fn patient_client() {
    let c = net.connect("127.0.0.1", port)
    net.set_timeout(c, 100)
    var out = "no error"
    try {
        net.read_line(c)
    } catch e {
        out = e
    }
    net.close(c)
    return out
}

fn ticker() {
    var n = 0
    while n < 6 {
        time.sleep(0.05)
        n = n + 1
    }
    return n
}

print(aa.gather([fn() => silent_server(), fn() => patient_client(), fn() => ticker()]))
net.close(listener)
''', "[server done, std.net.read_line: timed out, 6]\n"),
}


class CoroutineTests(V3Case):
    def test_each_program_matches_the_reference(self):
        for name, text in PROGRAMS.items():
            with self.subTest(program=name):
                self.check(text, name)

    def test_a_collection_at_every_allocation_changes_nothing(self):
        for name in ("gather_exceptions", "map_first_failing_item_in_order", "nested_gather_and_map", "allocation_on_many_stacks",
                     "big_values_survive_a_switch"):
            with self.subTest(program=name):
                source = self.snippet(PROGRAMS[name], name + "_stress")
                binary = self.build_v3(source, name + "_stress")
                plain = run_native(binary)
                env = dict(EMPTY_ENV, YUMI_GC_STRESS="1")
                stressed = subprocess.run([str(binary)], capture_output=True, text=True, env=env, cwd="/", timeout=600)
                self.assertEqual(stressed.stdout, plain.stdout)
                self.assertEqual(stressed.returncode, plain.returncode)

    def test_sockets_wait_in_the_scheduler(self):
        for name, (text, expected) in NET_PROGRAMS.items():
            with self.subTest(program=name):
                source = self.snippet(text, name)
                binary = self.build_v3(source, name)
                done = run_native(binary)
                self.assertEqual((_strip(done.stdout), done.returncode, done.stderr), (expected, 0, ""))
                env = dict(EMPTY_ENV, YUMI_GC_STRESS="1")
                stressed = subprocess.run([str(binary)], capture_output=True, text=True, env=env, cwd="/", timeout=600)
                self.assertEqual((_strip(stressed.stdout), stressed.returncode), (expected, 0))

    # before 1.0.0 a function that ended without coro.exit() returned to the address 0
    ENDS = """import std.coro as coro

// a thread whose function simply ends (also with a value, also after it waited) is over like one that calls coro.exit()
var count = 0
fn plain() { count = count + 1 }
fn value() {
    coro.yield()
    count = count + 1
    return "a value for nobody"
}
for round in range(300) {
    coro.start(plain)
    coro.start(value)
    coro.start(fn() {
        coro.yield()
        count = count + 1
        coro.exit()
    })
    for _ in range(4) { coro.yield() }
}
native_gc()
print(count)
"""

    # SEC-21: a green thread that waits while MORE THAN EIGHT threads come to life wakes up in a moved table.  Before 0.7.0 it then wrote into the old
    # (freed) table, and its own record kept the descriptors of the finished poll: the next wait of that thread ended at once ("timed out"),
    # the answer of a helper was taken for the next one's ("out of step"), and the heap was damaged.  No load and no timing luck is needed here.
    MOVED_TABLE = """
import std.net as net
import std.process as process
import std.tasks as tasks
import std.time as time
let quick = process.spawn(["/bin/sh", "-c", "/bin/sleep 0.3; echo quick; /bin/sleep 3"], {"stdout": "pipe"})
let idle = process.spawn(["/bin/sh", "-c", "/bin/sleep 3"], {"stdout": "pipe"})
let slow = process.spawn(["/bin/sh", "-c", "/bin/sleep 1; echo slow"], {"stdout": "pipe"})
fn waiter() {
    let ready = net.poll([idle, quick], 10000)    // waits while the table moves; `quick` then stays readable
    let line = process.read_line(slow)             // must wait for `slow`, not end because `quick` is readable
    return [len(ready), line, process.read_line(quick)]
}
fn sleeper(n) {
    time.sleep(0.2)
    var junk = []
    for i in range(0, 200) { junk = junk + [str(i) + "x"] }
    time.sleep(0.2)
    return n + len(junk)
}
let w = tasks.spawn(waiter)
time.sleep(0.05)
var many = []
for i in range(0, 40) { many = many + [tasks.spawn(fn() => sleeper(i))] }
print(tasks.wait(w))
var total = 0
for t in many { total = total + tasks.wait(t) }
print(total)
"""

    # another green thread closes the handle while the first one reads: an error for the reader, never a read into freed memory
    CLOSED_WHILE_READ = """
import std.process as process
import std.tasks as tasks
import std.time as time
let h = process.spawn(["/bin/sh", "-c", "/bin/sleep 5"], {"stdout": "pipe"})
let r = tasks.spawn(fn() => process.read_line(h))
time.sleep(0.1)
process.kill(h, 9)
process.close(h)
var said = ""
try { said = str(tasks.wait(r)) } catch e { said = "error" }
print(said == "null" or said == "error")
"""

    def test_waiting_threads_survive_a_growing_table(self):
        for name, source, want in (("function_that_ends", self.ENDS, "900\n"), ("moved_table", self.MOVED_TABLE, "[1, slow, quick]\n8780\n"), ("closed_while_read", self.CLOSED_WHILE_READ, "true\n")):
            binary = self.build_v3(self.snippet(source, name), name)
            for env in ({}, {"YUMI_HEAP_CHECK": "1"}, {"YUMI_HEAP_CHECK": "1", "YUMI_GC_STRESS": "7"}):
                with self.subTest(program=name, env=env):
                    done = subprocess.run([str(binary)], capture_output=True, text=True, env={**EMPTY_ENV, **env}, timeout=120)
                    self.assertEqual((done.returncode, done.stdout), (0, want), done.stderr)

    # SEC-27: the stack of an ended thread goes back to the kernel, which gives the same addresses to the heap.  A record that still names one keeps alive
    # whatever lies there now: the list of this program (about 200 MB), or at least some of its texts, for as long as the program runs.
    HELD = """import std.tasks as tasks
import std.collections as collections
fn small(i) {
    tasks.sleep(1)
    return i
}
fn fill(n) {
    let b = collections.list_builder()
    for i in range(n) { b.push("x" * 1000 + str(i)) }
    return len(b.to_list())
}
fn threads(n) {
    var ts = []
    for i in range(n) { ts = ts + [tasks.spawn(small, [i])] }
    for t in ts { tasks.wait(t) }
    return 0
}
threads(100)
native_gc()
let before = native_mem_stats()["live_bytes"]
fill(200000)
native_gc()
print(native_mem_stats()["live_bytes"] - before)
"""

    def test_ended_threads_keep_nothing_alive(self):
        exe = self.build_v3(self.snippet(self.HELD, "held"), "held")
        for _ in range(3):
            seen = subprocess.run([str(exe)], capture_output=True, text=True, env=EMPTY_ENV, timeout=100)
            self.assertEqual(seen.returncode, 0, seen.stderr)
            self.assertLess(int(seen.stdout), 65536)

    def test_the_binary_stays_static(self):
        source = self.snippet(PROGRAMS["gather_overlaps_sleeps"], "static_check")
        check_elf(self, self.build_v3(source, "static_check"))


if __name__ == "__main__":
    unittest.main()

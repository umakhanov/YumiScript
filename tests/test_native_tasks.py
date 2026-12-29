"""Stage G.4: native std.tasks (selfhost/std/tasks.yus, on std.coro green threads) against the reference (yumiscript_core/concurrency.py, OS threads under one interpreter lock).

Every program is run by the reference and natively (normal, GC stress, --no-opt): stdout, exit status, the first line of stderr, and (test_log_lines) every JSON error line a
failing task / queue item / periodic job writes to stderr.  Cancellation, deadlines (spawn timeout, tasks.timeout, gather timeout), errors inside tasks, queues, periodic
jobs, gather / map limits, shutdown and every refusal text are covered.  No test depends on the speed of the machine: a wait that must time out waits on a task that sleeps
30 s (and is cancelled afterwards), a deadline test uses a task that sleeps 30 s, everything that must finish is waited for without a limit.

PARTIAL, documented in selfhost/std/tasks.yus and docs/RUST_VM_COVERAGE.md: the ORDER in which two ready tasks start is the scheduler's (programs here never depend on it);
a task function takes at most 8 arguments; tasks.timeout that expires outside any task ends the native program with "YumiScript error: operation timed out" (status 1) while the
reference ends with a Python traceback (test_timeout_outside_a_task_is_a_documented_difference).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_tasks
"""
import subprocess
import unittest
from pathlib import Path

from test_native_backend import run_reference
from test_native_classes import ClassCase
from test_native_v3 import strip_positions

BASICS = r'''import std.tasks as tasks
import std.time as time
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn add(a, b) { return a + b }
fn boom() { throw "boom" }
fn div0() { return 1 / 0 }
fn slow() {
    tasks.sleep(30)
    return 1
}
fn fin_task() {
    try { tasks.sleep(30) } catch e { print("caught", e) }
    finally { print("fin") }
    print("after")
}
fn nested_timeout() {
    try {
        tasks.timeout(slow, 0.05)
    } catch e { print("inner caught", e) }
    finally { print("inner fin") }
    return "not reached"
}
let t = tasks.spawn(add, [20, 22])
tryit("wait", fn() => tasks.wait(t))
print(tasks.done(t), tasks.failed(t))
tryit("wait again", fn() => tasks.wait(t))
let b = tasks.spawn(boom)
tryit("boom", fn() => tasks.wait(b))
print(tasks.done(b), tasks.failed(b))
let d = tasks.spawn(div0, null, "divider")
tryit("div0", fn() => tasks.wait(d))
let c = tasks.spawn(fin_task)
tasks.sleep(0.05)
tasks.cancel(c)
tryit("cancelled", fn() => tasks.wait(c))
print(tasks.done(c), tasks.failed(c))
tasks.cancel(c)
let s = tasks.spawn(slow)
tryit("wait timeout", fn() => tasks.wait(s, 0.05))
print(tasks.done(s))
tryit("stop", fn() => tasks.stop(s, 5))
print(tasks.done(s), tasks.failed(s))
let dl = tasks.spawn(slow, null, "dl", 0.05)
tryit("deadline", fn() => tasks.wait(dl))
print(tasks.failed(dl))
let nt = tasks.spawn(nested_timeout)
tryit("nested", fn() => tasks.wait(nt))
tryit("timeout ok", fn() => tasks.timeout(fn() => 7, 5))
tryit("timeout slow in task", fn() => tasks.wait(tasks.spawn(fn() => tasks.timeout(slow, 0.05))))
tryit("spawn not fn", fn() => tasks.spawn(5))
tryit("spawn args", fn() => tasks.spawn(add, 5))
tryit("spawn args str", fn() => tasks.spawn(add, "ab"))
tryit("spawn timeout 0", fn() => tasks.spawn(add, [1, 2], null, 0))
tryit("spawn timeout neg", fn() => tasks.spawn(add, [1, 2], null, -1))
tryit("spawn timeout str", fn() => tasks.spawn(add, [1, 2], null, "x"))
tryit("spawn timeout bool", fn() => tasks.spawn(add, [1, 2], null, true))
tryit("spawn name int", fn() => tasks.spawn(add, [1, 2], 5))
tryit("spawn name empty", fn() => tasks.wait(tasks.spawn(add, [1, 2], "")))
tryit("wait not task", fn() => tasks.wait(5))
tryit("wait null", fn() => tasks.wait(null))
tryit("done not task", fn() => tasks.done("x"))
tryit("failed not task", fn() => tasks.failed([]))
tryit("cancel bad", fn() => tasks.cancel(5))
tryit("stop bad", fn() => tasks.stop(5))
tryit("timeout bad", fn() => tasks.timeout(5, 1))
tryit("timeout zero", fn() => tasks.timeout(fn() => 1, 0))
tryit("timeout neg", fn() => tasks.timeout(fn() => 1, -2))
tryit("timeout str", fn() => tasks.timeout(fn() => 1, "x"))
tryit("sleep bad", fn() => tasks.sleep(-1))
tryit("sleep big", fn() => tasks.sleep(86401))
tryit("sleep str", fn() => tasks.sleep("1"))
tryit("sleep bool", fn() => tasks.sleep(true))
tryit("sleep zero", fn() => tasks.sleep(0))
tryit("wait timeout str", fn() => tasks.wait(tasks.spawn(add, [1, 2]), "x"))
let r = tasks.spawn(fn() => tasks.spawn(add, [1, 1]))
tryit("task returns task", fn() => tasks.wait(tasks.wait(r)))
var many = []
var i = 0
while i < 50 {
    many = many + [tasks.spawn(add, [i, i])]
    i = i + 1
}
var total = 0
for m in many { total = total + tasks.wait(m) }
print("total", total)
fn throws_q() { throw "x\"y\\z\n" + "é" }
let long_msg = tasks.spawn(throws_q)
tryit("quote", fn() => tasks.wait(long_msg))
print("end")
'''

QUEUES_GATHER = r'''import std.tasks as tasks
import std.time as time
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
var total = 0
fn addto(x) { total = total + x }
fn failing(x) {
    if x == 3 { throw "bad item" }
    total = total + x
}
fn slow_item(x) { tasks.sleep(30) }
fn nop(x) { return 1 }
let q = tasks.queue(addto, 2, 10, "adder")
var i = 1
while i <= 5 {
    tasks.submit(q, i)
    i = i + 1
}
print("drain", tasks.drain(q))
print(tasks.stats(q), total)
let q2 = tasks.queue(failing)
for x in [1, 2, 3, 4] { tasks.submit(q2, x) }
tasks.drain(q2, 30)
print(tasks.stats(q2))
print("stop", tasks.stop(q2, 5))
tryit("closed", fn() => tasks.submit(q2, 9))
tryit("cancel done queue", fn() => tasks.cancel(q2))
print("stop q", tasks.stop(q, 5))
let q3 = tasks.queue(slow_item, 1, 2, "slow")
var full = ""
var n = 0
while full == "" and n < 20 {
    try { tasks.submit(q3, n) } catch e { full = e }
    n = n + 1
}
print("full", full)
print("drain timeout", tasks.drain(q3, 0.05))
tasks.cancel(q3)
print("stop cancelled", tasks.stop(q3, 5))
print("pending", tasks.stats(q3)["pending"], tasks.stats(q3)["errors"])
tryit("queue not fn", fn() => tasks.queue(5))
tryit("queue workers 0", fn() => tasks.queue(nop, 0))
tryit("queue workers 33", fn() => tasks.queue(nop, 33))
tryit("queue size 0", fn() => tasks.queue(nop, 2, 0))
tryit("queue size big", fn() => tasks.queue(nop, 2, 100001))
tryit("queue workers str", fn() => tasks.queue(nop, "2"))
tryit("queue workers bool", fn() => tasks.queue(nop, true))
tryit("queue size float", fn() => tasks.queue(nop, 2, 1.0))
tryit("submit bad", fn() => tasks.submit(5, 1))
tryit("drain bad", fn() => tasks.drain(5))
tryit("stats bad", fn() => tasks.stats(5))
tryit("stats task", fn() => tasks.stats(tasks.spawn(nop, [1])))
tryit("drain str", fn() => tasks.drain(tasks.queue(nop), "x"))
// periodic
var ticks = 0
fn tick() { ticks = ticks + 1 }
fn bad_tick() { throw "tick failed" }
let p = tasks.every(0.02, tick, "ticker", true)
while ticks < 3 { tasks.sleep(0.01) }
print("stop periodic", tasks.stop(p, 5))
let frozen = ticks
tasks.sleep(0.1)
print("frozen", ticks == frozen)
let pe = tasks.every(30, bad_tick, "bad", true)
tasks.sleep(0.1)
print("stop bad", tasks.stop(pe, 5))
let pc = tasks.every(30, tick)
tryit("cancel periodic", fn() => tasks.cancel(pc))
tryit("every not fn", fn() => tasks.every(1, 5))
tryit("every small", fn() => tasks.every(0.001, tick))
tryit("every big", fn() => tasks.every(700000, tick))
tryit("every str", fn() => tasks.every("1", tick))
tryit("every bool", fn() => tasks.every(true, tick))
// gather, map
var running = 0
var peak = 0
fn work(x) {
    running = running + 1
    if running > peak { peak = running }
    tasks.sleep(0.02)
    running = running - 1
    return x * 10
}
fn mk(x) { return fn() => work(x) }
let fns = [mk(1), mk(2), mk(3), mk(4), mk(5), mk(6)]
tryit("gather", fn() => tasks.gather(fns, 2))
print("peak", peak)
peak = 0
tryit("gather wide", fn() => tasks.gather(fns, 6))
print("peak", peak)
tryit("gather empty", fn() => tasks.gather([]))
tryit("gather bad list", fn() => tasks.gather(5))
tryit("gather bad item", fn() => tasks.gather([5]))
tryit("gather limit0", fn() => tasks.gather(fns, 0))
tryit("gather limit65", fn() => tasks.gather(fns, 65))
tryit("gather limit str", fn() => tasks.gather(fns, "x"))
fn gfail() { throw "gather boom" }
tryit("gather fail", fn() => tasks.gather([mk(1), gfail, mk(2)]))
fn gslow() { tasks.sleep(30) }
tryit("gather timeout", fn() => tasks.gather([gslow], 4, 0.05))
tryit("gather timeout ok", fn() => tasks.gather([mk(1)], 4, 30))
tryit("map", fn() => tasks.map(work, [1, 2, 3], 2))
tryit("map list first", fn() => tasks.map([1, 2, 3], work, 2))
tryit("map list first empty", fn() => tasks.map([], work))
tryit("map two lists", fn() => tasks.map([1], [2]))
tryit("map two functions", fn() => tasks.map(work, work))
tryit("map empty", fn() => tasks.map(work, []))
tryit("map empty bad limit", fn() => tasks.map(work, [], 0))
tryit("map bad", fn() => tasks.map(5, [1]))
tryit("map bad list", fn() => tasks.map(work, "abc"))
tryit("map limit", fn() => tasks.map(work, [1], 100))
fn mfail(x) {
    if x == 2 { throw "map fail" }
    return x
}
tryit("map fail", fn() => tasks.map(mfail, [1, 2, 3]))
print("end")
'''

SHUTDOWN = r'''import std.tasks as tasks
import std.time as time
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn slow() {
    try { tasks.sleep(30) } finally { print("slow cleanup") }
}
fn slow_item(x) { tasks.sleep(30) }
fn tick() { tasks.sleep(30) }
fn quick() { return 1 }
tryit("shutdown none", fn() => tasks.shutdown(1))
let a = tasks.spawn(slow, null, "a")
let b = tasks.spawn(slow, null, "b")
let q = tasks.queue(slow_item, 2, 10, "sq")
tasks.submit(q, 1)
tasks.submit(q, 2)
let p = tasks.every(30, tick, "pp", true)
tasks.sleep(0.1)
tryit("shutdown bad", fn() => tasks.shutdown(null))
tryit("shutdown str", fn() => tasks.shutdown("x"))
let left = tasks.shutdown(10)
print("left", left)
print(tasks.done(a), tasks.done(b), tasks.failed(a))
tryit("wait a", fn() => tasks.wait(a))
print(tasks.stats(q)["errors"])
tryit("submit closed", fn() => tasks.submit(q, 3))
print("stop q", tasks.stop(q, 5))
print("left after stop", tasks.shutdown(1))
let t0 = time.monotonic()
time.sleep(20)
tasks.sleep(20)
print("sleeps skipped", time.monotonic() - t0 < 10)
let t = tasks.spawn(quick)
print(tasks.wait(t))
'''

SHUTDOWN_FROM_TASK = r'''import std.tasks as tasks
import std.time as time
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn killer() {
    return tasks.shutdown(5)
}
fn slow() { tasks.sleep(30) }
let a = tasks.spawn(slow, null, "a")
let k = tasks.spawn(killer, null, "k")
tryit("killer", fn() => tasks.wait(k))
// a's sleep ends at its cancellation; a loaded host can take longer than a fixed 0.2 s to let the reference's thread finish (seen: "false" there), so wait for it
// up to 5 s by the clock (after the shutdown every tasks.sleep of the main program ends at once, so counting sleeps does not wait)
let until = time.monotonic() + 5
while not tasks.done(a) and time.monotonic() < until { tasks.sleep(0.01) }
print(tasks.done(a), tasks.done(k))
print("end")
'''

LOAD = r'''import std.tasks as tasks
var total = 0
fn add(x) {
    tasks.sleep(0)
    total = total + x
}
fn sq(x) {
    tasks.sleep(0.001)
    return x * x
}
fn tiny(x) {
    tasks.sleep(0.001)
    return x + 1
}
let q = tasks.queue(add, 4, 1000, "bulk")
var i = 1
while i <= 600 {
    tasks.submit(q, i)
    i = i + 1
}
print(tasks.drain(q, 60), tasks.stats(q), total)
print(tasks.stop(q, 10))
var ts = []
i = 0
while i < 200 {
    ts = ts + [tasks.spawn(tiny, [i])]
    i = i + 1
}
var s2 = 0
for t in ts { s2 = s2 + tasks.wait(t) }
print(s2)
let r = tasks.map(sq, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20], 10)
print(r)
var rounds = 0
while rounds < 30 {
    let a = tasks.spawn(tiny, [rounds])
    let b = tasks.queue(add, 2, 5)
    tasks.submit(b, 1)
    tasks.drain(b, 30)
    tasks.stop(b, 5)
    tasks.wait(a)
    rounds = rounds + 1
}
print("rounds", rounds, total)
'''


FINALLY = r'''import std.tasks as tasks
fn body() {
    try {
        try { tasks.sleep(30) } catch e { print("catch must not run", e) } finally { print("finally runs") }
        print("must not run")
    } finally { print("outer finally runs") }
}
let t = tasks.spawn(body)
tasks.sleep(0.05)
tasks.cancel(t)
try { tasks.wait(t) } catch e { print(e) }
print(tasks.done(t), tasks.failed(t))
fn dl() {
    try { tasks.sleep(30) } catch e { print("catch must not run", e) } finally { print("deadline finally") }
}
let d = tasks.spawn(dl, null, "d", 0.05)
try { tasks.wait(d) } catch e { print(e) }
print(tasks.done(d), tasks.failed(d))
'''

OUTSIDE = r'''import std.tasks as tasks
fn slow() { tasks.sleep(30) }
print("before")
tasks.timeout(slow, 0.05)
print("not reached")
'''


class TasksCase(ClassCase):
    def test_basics_match_the_reference(self):
        done = self.same(BASICS, "tasks_basics")
        self.assertIn("task was cancelled", done.stdout)
        self.assertIn("task timed out", done.stdout)
        self.assertIn("total 2450", done.stdout)

    def test_queues_periodic_gather_map_match_the_reference(self):
        done = self.same(QUEUES_GATHER, "tasks_queues")
        self.assertIn("queue is full", done.stdout)
        self.assertIn("peak 2", done.stdout)
        self.assertIn("limit must be 1..64", done.stdout)

    def test_shutdown_matches_the_reference(self):
        done = self.same(SHUTDOWN, "tasks_shutdown")
        self.assertIn("sleeps skipped true", done.stdout)

    def test_shutdown_from_inside_a_task(self):
        self.same(SHUTDOWN_FROM_TASK, "tasks_shutdown_task")

    def test_cancel_and_deadline_run_finally_but_not_catch(self):
        done = self.same(FINALLY, "tasks_finally")
        self.assertNotIn("must not run", done.stdout)
        self.assertEqual(done.stdout.count("finally runs"), 2)

    def test_an_error_handled_in_finally_does_not_end_the_cancellation(self):
        source = (Path(__file__).resolve().parent / "fixtures/cancel_in_finally.yus").read_text()
        done = self.same(source, "tasks_cancel_in_finally")
        self.assertNotIn("must not", done.stdout)
        self.assertEqual(done.stdout.count("outer finally"), 2)

    def test_load_many_tasks_and_queue_items(self):
        done = self.same(LOAD, "tasks_load", stress=(None,))
        self.assertIn("processed: 600", done.stdout)
        self.assertIn("rounds 30", done.stdout)

    def test_log_lines_match_the_reference(self):
        """the JSON error lines of failing tasks / queue items / periodic jobs (the order of lines of different tasks is not compared)"""
        for name, text in (("tasks_logs1", BASICS), ("tasks_logs2", QUEUES_GATHER)):
            source = self.snippet(text, name)
            reference = run_reference(source)
            binary = self.build_v3(source, name)
            native = self.run_with_stress(binary, None)
            # full lines, positions included (the reference and the development-driver build name the snippet by the same real path)
            want = sorted(reference.stderr.splitlines())
            got = sorted(native.stderr.splitlines())
            self.assertEqual(got, want)
            self.assertTrue(any('"level": "error"' in line for line in got))

    def test_repeated_runs_are_stable(self):
        """the same binary run 6 times, also with several in parallel (a loaded machine): identical output every time"""
        source = self.snippet(QUEUES_GATHER, "tasks_repeat")
        binary = self.build_v3(source, "tasks_repeat")
        first = self.run_with_stress(binary, None)
        self.assertEqual(first.returncode, 0)
        for _ in range(5):
            again = self.run_with_stress(binary, None)
            self.assertEqual((again.stdout, again.returncode), (first.stdout, 0))
        procs = [subprocess.Popen([str(binary)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd="/") for _ in range(4)]
        for proc in procs:
            out, _err = proc.communicate(timeout=300)
            self.assertEqual(out, first.stdout)

    def test_timeout_outside_a_task_is_a_documented_difference(self):
        """PARTIAL: the reference lets its internal Deadline end the program with a Python traceback (status 1); the native program says so in one line (status 1)"""
        source = self.snippet(OUTSIDE, "tasks_outside")
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 1)
        self.assertIn("Deadline", reference.stderr)
        binary = self.build_v3(source, "tasks_outside")
        native = self.run_with_stress(binary, None)
        self.assertEqual(native.returncode, 1)
        self.assertEqual(native.stdout, "before\n")
        self.assertEqual(strip_positions(native.stderr.splitlines()[0]), "YumiScript error: operation timed out")

    def test_argument_limit_is_an_explicit_refusal(self):
        """PARTIAL: more than 8 task arguments are refused (the reference accepts any number)"""
        text = ('import std.tasks as tasks\nfn f(a, b, c, d, e, f2, g, h, i) { return a + i }\n'
                'try { tasks.spawn(f, [1, 2, 3, 4, 5, 6, 7, 8, 9]) } catch e { print(e) }\n')
        source = self.snippet(text, "tasks_nine")
        binary = self.build_v3(source, "tasks_nine")
        native = self.run_with_stress(binary, None)
        self.assertIn("native tasks take at most 8 arguments", native.stdout)


if __name__ == "__main__":
    unittest.main()

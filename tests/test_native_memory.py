"""Tests of the memory management of the native backend (YumiScript 0.5.0): the allocator and the non-moving mark-sweep collector of
selfhost/native/rt/mem.yus (profile v3), and the ownership analysis for lists of profile v2 (sieve investigation).

Run:  YUMI_NATIVE_VM=$PWD/native_runtime/target/release/yumiscript python3 -m unittest discover -s tests -p "test_native_memory.py"

How the checks are made
  * counters: the v3-only builtins `native_mem_stats()` (a map of integers) and `native_gc()`;
  * resident set size: measured by a small helper process (`python3 -I -c ...` that starts the binary and reads wait4's ru_maxrss), never by
    this (large) test process;
  * differential: the Python reference (`python3 yumiscript.py run`) gives stdout / exit status, the binary must agree, also under the debug
    knob YUMI_GC_STRESS=N (collect at every N-th allocation);
  * only the compiled binary reads YUMI_GC_STRESS; every other test runs with an empty environment like the rest of the suite.
"""
import os
import random
import re
import subprocess
import sys
import unittest
from pathlib import Path

from test_native_backend import EMPTY_ENV, NativeCase, ROOT, check_elf, compile_program, run_reference

V3 = ROOT / "examples" / "native" / "v3"
FLAGS = ("--profile=v3",)
# the reference prefixes run-time errors with FILE:LINE:COL: (the binary knows no source); the pattern does not eat a leading "[" or ","
POSITION = re.compile(r"[^\s:\[\],]+\.yus:\d+:\d+: ")

HELPER = r"""
import ctypes, json, os, signal, subprocess, sys, threading
# Peak resident set of the child, measured by a SMALL helper process.  A plain wait4 ru_maxrss also counts what the parent held at fork time
# (about 11 MiB for Python), so the child is stopped at its exit event (ptrace PTRACE_O_TRACEEXIT) and VmHWM of the exec'ed image is read from /proc;
# where ptrace is not permitted the helper falls back to ru_maxrss and says so ("exact": false).
env = json.loads(sys.argv[2])
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.restype = ctypes.c_long
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
def traceme():
    libc.ptrace(0, 0, None, None)
p = subprocess.Popen([sys.argv[1]] + sys.argv[3:], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd="/", preexec_fn=traceme)
out, err = [], []
t1 = threading.Thread(target=lambda: out.append(p.stdout.read())); t1.start()
t2 = threading.Thread(target=lambda: err.append(p.stderr.read())); t2.start()
hwm = 0
traced = False
usage = None
first = True
while True:
    _, st, usage = os.wait4(p.pid, 0)
    if os.WIFEXITED(st) or os.WIFSIGNALED(st):
        break
    if first:
        first = False
        traced = libc.ptrace(0x4200, p.pid, None, ctypes.c_void_p(0x40)) == 0       # PTRACE_SETOPTIONS, PTRACE_O_TRACEEXIT
        libc.ptrace(7, p.pid, None, None)
        continue
    if (st >> 16) == 6:                                                              # PTRACE_EVENT_EXIT: the process is still complete
        for line in open("/proc/%d/status" % p.pid):
            if line.startswith("VmHWM:"):
                hwm = int(line.split()[1])
        libc.ptrace(7, p.pid, None, None)
    else:
        sig = os.WSTOPSIG(st)
        libc.ptrace(7, p.pid, None, ctypes.c_void_p(0 if sig == signal.SIGTRAP else sig))
t1.join(); t2.join()
exact = hwm > 0
sys.stdout.write(json.dumps({"out": out[0].decode(), "err": err[0].decode(), "status": os.waitstatus_to_exitcode(st),
                             "rss_kib": hwm if exact else usage.ru_maxrss, "exact": exact}))
"""


def same_text(text):
    # the full text (positions kept); only the CPython wording of modulo by zero is unified
    return text.replace("integer division or modulo by zero", "integer modulo by zero")


def strip_positions(text):
    return POSITION.sub("", text).replace("integer division or modulo by zero", "integer modulo by zero")


def first_line(text):
    return text.splitlines()[0] if text else ""


class Result:
    def __init__(self, out, err, status, rss_kib, exact):
        self.stdout, self.stderr, self.returncode, self.rss_kib, self.exact = out, err, status, rss_kib, exact

    @property
    def rss_mib(self):
        """peak resident set in MiB: exact (VmHWM of the binary), or ru_maxrss (includes ~11-13 MiB of the helper) when ptrace is unavailable"""
        return self.rss_kib / 1024

    @property
    def floor(self):
        return 0 if self.exact else 14


def run_measured(binary, stress=None, timeout=300):
    """Run a binary in a helper process; returns stdout, stderr, status and the peak resident set (KiB) of the child."""
    import json
    env = dict(EMPTY_ENV)
    if stress:
        env["YUMI_GC_STRESS"] = str(stress)
    done = subprocess.run([sys.executable, "-I", "-c", HELPER, str(binary), json.dumps(env)], capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise AssertionError("helper failed: " + done.stderr)
    data = json.loads(done.stdout)
    return Result(data["out"], data["err"], data["status"], data["rss_kib"], data["exact"])


def parse_stats(text):
    """`{allocated_bytes: 1, ...}` as printed by the runtime -> dict of ints"""
    body = text.strip()
    assert body.startswith("{") and body.endswith("}"), body
    return {k.strip(): int(v) for k, v in (item.split(":") for item in body[1:-1].split(","))}


class MemCase(NativeCase):
    def build_v3(self, text, name, extra=()):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        output = self.tmp / name
        done = compile_program(source, output, FLAGS + tuple(extra))
        self.assertEqual(done.returncode, 0, "compile failed: %s" % done.stderr)
        return output

    def build_file(self, source, name=None, flags=FLAGS, extra=()):
        output = self.tmp / (name or Path(source).stem)
        done = compile_program(source, output, tuple(flags) + tuple(extra))
        self.assertEqual(done.returncode, 0, "compile failed: %s" % done.stderr)
        return output

    def same_as_reference(self, source, binary, stress_values=(None,), label=""):
        reference = run_reference(source)
        for stress in stress_values:
            native = run_measured(binary, stress)
            where = "%s stress=%s" % (label or Path(source).name, stress)
            self.assertEqual(same_text(native.stdout), same_text(reference.stdout), where)
            self.assertEqual(native.returncode, reference.returncode, where + ": " + native.stderr[:200])
            self.assertEqual(same_text(first_line(native.stderr)), same_text(first_line(reference.stderr)), where)

    def check_text(self, text, name, stress_values=(None, 1, 3)):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        binary = self.build_v3(text, name)
        self.same_as_reference(source, binary, stress_values, name)
        return binary


# ---------------------------------------------------------------------------------------------- counters

class CounterTests(MemCase):
    def test_counters_are_exposed_and_consistent(self):
        text = ("var xs = []\nvar i = 0\nwhile i < 2000 {\n    xs = xs + [[i, str(i)]]\n    let dropped = [i, i, i, i, i, i, i, i]\n    i = i + 1\n}\nnative_gc()\n"
                "print(native_mem_stats())\n")
        binary = self.build_v3(text, "counters")
        run = run_measured(binary)
        self.assertEqual(run.returncode, 0, run.stderr)
        stats = parse_stats(run.stdout)
        self.assertEqual(set(stats), {"allocated_bytes", "freed_bytes", "live_bytes", "peak_live_bytes", "mapped_bytes", "peak_heap_bytes",
                                      "alloc_count", "collection_copies", "gc_cycles"})
        self.assertEqual(stats["live_bytes"], stats["allocated_bytes"] - stats["freed_bytes"])
        self.assertGreater(stats["alloc_count"], 6000)
        self.assertGreaterEqual(stats["gc_cycles"], 1)
        self.assertGreaterEqual(stats["peak_live_bytes"], stats["live_bytes"])
        self.assertGreaterEqual(stats["peak_heap_bytes"], stats["mapped_bytes"])
        # 2000 pairs of (list, string) are alive, the 2000 lists `dropped` are not (`xs` itself grows in place)
        self.assertLess(stats["live_bytes"], 2 * 1024 * 1024)
        self.assertGreater(stats["freed_bytes"], stats["live_bytes"])

    def test_native_gc_returns_the_heap_to_its_baseline(self):
        text = ("native_gc()\nlet before = native_mem_stats()[\"live_bytes\"]\n"
                "var junk = []\nvar i = 0\nwhile i < 20000 {\n    junk = junk + [[i, [i, [i]]]]\n    if len(junk) > 500 { junk = [] }\n    i = i + 1\n}\n"
                "junk = []\nnative_gc()\nlet after = native_mem_stats()[\"live_bytes\"]\nprint(before, after, after - before < 262144)\n")
        # 20000 lists of three nested pairs (about 2.9 MB) were created; a conservative root may still hold the very last one (about 70 KB)
        run = run_measured(self.build_v3(text, "baseline"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(run.stdout.strip().endswith("true"), run.stdout)

    def test_collection_copies_count_copy_on_write_copies(self):
        text = ("var a = [1, 2, 3]\nlet c0 = native_mem_stats()[\"collection_copies\"]\n"
                "var i = 0\nwhile i < 1000 {\n    a[i % 3] = i\n    i = i + 1\n}\n"             # an unshared list is written in place
                "let c1 = native_mem_stats()[\"collection_copies\"]\n"
                "var b = a\na[0] = 99\n"                                                           # the first write after sharing copies
                "let c2 = native_mem_stats()[\"collection_copies\"]\n"
                "a[1] = 98\n"                                                                      # a is a fresh unshared copy now
                "let c3 = native_mem_stats()[\"collection_copies\"]\n"
                "var m = {\"k\": [1]}\nvar n = m\nm[\"k2\"] = 2\n"
                "let c4 = native_mem_stats()[\"collection_copies\"]\n"
                "print(c1 - c0, c2 - c1, c3 - c2, c4 - c3, b[0] != 99, a[0])\n")
        run = run_measured(self.build_v3(text, "cow_count"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "0 1 0 1 true 99")

    def test_counters_are_cumulative_and_peak_is_monotonic(self):
        text = ("var i = 0\nvar last = 0\nvar ok = true\nwhile i < 30 {\n    var t = []\n    var j = 0\n    while j < 300 {\n        t = t + [[j]]\n        j = j + 1\n    }\n"
                "    let s = native_mem_stats()\n    if s[\"allocated_bytes\"] < last { ok = false }\n    last = s[\"allocated_bytes\"]\n    i = i + 1\n}\n"
                "print(ok)\n")
        run = run_measured(self.build_v3(text, "monotonic"))
        self.assertEqual(run.stdout.strip(), "true", run.stderr)


# ---------------------------------------------------------------------------------------------- plateau / rss

PLATEAU = """
fn build(n, seed) {
    var index = {}
    var i = 0
    while i < n {
        let row = [i, "tok" + str(i + seed), [i % 7, i % 11, {"v": i}]]
        index["k" + str(i)] = row
        i = i + 1
    }
    return index
}
var round = 0
var total = 0
while round < ROUNDS {
    let idx = build(20000, round)
    total = total + len(idx)
    let text = "x" + str(round) + "...................................................................................................."
    var big = ""
    var k = 0
    while k < 200 { big = big + text; k = k + 1 }
    total = total + len(big)
    round = round + 1
}
let s = native_mem_stats()
print(total, s)
"""


class PlateauTests(MemCase):
    def test_peak_heap_plateaus_in_a_build_and_drop_loop(self):
        small = run_measured(self.build_v3(PLATEAU.replace("ROUNDS", "6"), "plateau6"))
        large = run_measured(self.build_v3(PLATEAU.replace("ROUNDS", "60"), "plateau60"))
        self.assertEqual(small.returncode, 0, small.stderr)
        self.assertEqual(large.returncode, 0, large.stderr)
        s6 = parse_stats(small.stdout.split(" ", 1)[1])
        s60 = parse_stats(large.stdout.split(" ", 1)[1])
        self.assertGreater(s60["allocated_bytes"], 8 * s6["allocated_bytes"])         # ten times the work ...
        self.assertLess(s60["peak_heap_bytes"], 1.35 * s6["peak_heap_bytes"] + 4 * 1024 * 1024)   # ... the same heap
        self.assertLess(s60["peak_live_bytes"], 1.35 * s6["peak_live_bytes"] + 4 * 1024 * 1024)
        self.assertGreater(s60["gc_cycles"], s6["gc_cycles"])
        self.assertGreater(s60["freed_bytes"], 0.9 * s60["allocated_bytes"] - 40 * 1024 * 1024)
        # the same measured from outside: peak resident set of the child process
        self.assertLess(large.rss_mib, 1.3 * small.rss_mib + 16, "rss %.1f -> %.1f MiB" % (small.rss_mib, large.rss_mib))
        self.assertLess(large.rss_mib, 120)

    def test_no_library_call_keeps_its_last_argument(self):
        # an address that stays in a variable of the runtime keeps a text of the caller alive, or whatever large object comes to the place of a block that was given back
        text = r"""import std.crypto
import std.files
import std.json
import std.process

fn deep(n) {
    if n == 0 { return 0 }
    return deep(n - 1) + 1
}

fn living() {
    deep(400)
    native_gc()
    return native_mem_stats()["live_bytes"]
}

let PATH = "PLACE"
let child = process.spawn(["/bin/cat"], {"stdin": "pipe", "stdout": "null"})

fn text(n) { return "0123456789abcdef" * int(n / 16) }
fn parsed() { return len(json.parse("[\"" + text(3000000) + "\"]")) }
fn refused() { try { json.parse("[\"" + text(3000000) + "\"") } catch problem { } }
fn hashed() { return crypto.md5(text(3000000)) }
fn signed() { return crypto.hmac_sha256("key", text(3000000)) }
fn sent() { process.write(child, text(3000000)) }

// the block of the file is given back; a list of the same size comes to its place
fn read() { return len(files.read_bytes(PATH)) }
fn list_there() {
    var made = 0
    for _ in range(12) {
        let numbers = [7] * 131000
        made = made + len(numbers)
    }
    return made
}

fn check(name, work) {
    let before = living()
    work()
    let more = living() - before
    print(name, if more < 500000 { "ok" } else { "still alive: " + str(more) })
}

files.write_bytes(PATH, [1] * 600000)
check("json.parse", parsed)
check("json.parse, refused", refused)
check("crypto.md5", hashed)
check("crypto.hmac_sha256", signed)
check("process.write", sent)
check("files.read_bytes", fn() {
    read()
    list_there()
})
process.close_stdin(child)
process.wait(child)
""".replace("PLACE", str(self.tmp / "stale.bin"))
        run = run_measured(self.build_v3(text, "stale"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines(), [name + " ok" for name in
                         ("json.parse", "json.parse, refused", "crypto.md5", "crypto.hmac_sha256", "process.write", "files.read_bytes")])

    def test_the_stack_of_a_thread_does_not_hold_the_object_before_it(self):
        # the end of a large object and the start of a stack lie in the same 64 KiB: the address of the stack is no reference to the object
        run = run_measured(self.build_v3(r"""import std.tasks

// green threads that wait: each has a stack of its own, and the large objects that come later are put right before them
fn deep(n) {
    if n == 0 { return 0 }
    return deep(n - 1) + 1
}
fn living() {
    deep(400)
    native_gc()
    return native_mem_stats()["live_bytes"]
}
fn waits() { tasks.sleep(3) }
fn work(k) { return len([7] * (100000 + k * 1000)) }

let first = living()
var all = []
var highest = 0
for k in range(24) {
    all = all + [tasks.spawn(waits)]
    tasks.sleep(0.001)
    work(k)
    let more = living() - first
    if more > highest { highest = more }
}
print(if highest < 600000 { "ok" } else { "still alive: " + str(highest) })
for t in all { tasks.wait(t) }
""", "beside"))
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, "ok\n", ""))

    def test_large_objects_are_returned_to_the_system(self):
        # 120 rounds of building and dropping a 0.8 MB list, a 1 MB string and a 40000 entry map: all large objects
        text = ("import std.collections as collections\nvar r = 0\nvar t = 0\nwhile r < 120 {\n    let lb = collections.list_builder()\n    var i = 0\n    while i < 100000 {\n        lb.push(i)\n        i = i + 1\n    }\n"
                "    let xs = lb.to_list()\n    var s = \"0123456789abcdef\"\n    i = 0\n    while i < 16 {\n        s = s + s\n        i = i + 1\n    }\n"
                "    var m = {}\n    i = 0\n    while i < 3000 {\n        m[str(i)] = [i, s]\n        i = i + 1\n    }\n    t = t + len(s) + len(m) + len(xs)\n    r = r + 1\n}\n"
                "print(t, native_mem_stats()[\"peak_heap_bytes\"] < 64 * 1024 * 1024)\n")
        run = run_measured(self.build_v3(text, "large_objects"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(run.stdout.strip().endswith("true"), run.stdout)
        self.assertLess(run.rss_mib, 120)

    def test_long_running_loop_with_garbage_only(self):
        text = ("var i = 0\nvar total = 0\nwhile i < 2000000 {\n    let junk = str(i) + \"..........................\" + str(i)\n    total = total + len(junk)\n    i = i + 1\n}\n"
                "let s = native_mem_stats()\nprint(total, s[\"gc_cycles\"] > 5, s[\"peak_heap_bytes\"] < 40 * 1024 * 1024)\n")
        run = run_measured(self.build_v3(text, "long_loop"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(run.stdout.strip().endswith("true true"), run.stdout)
        self.assertLess(run.rss_mib, 60)

    def test_growing_live_data_costs_at_most_a_small_multiple(self):
        # 150000 live records (about 30 MB) built with churn on the side: the heap follows the live size
        text = ("var m = {}\nvar i = 0\nwhile i < 150000 {\n    m[\"k\" + str(i)] = [i, \"tok\" + str(i), [i % 7]]\n    let junk = [i, [i, [i]]]\n    i = i + 1\n}\n"
                "native_gc()\nlet s = native_mem_stats()\nprint(len(m), s[\"live_bytes\"], s[\"peak_heap_bytes\"])\n")
        run = run_measured(self.build_v3(text, "growing"))
        self.assertEqual(run.returncode, 0, run.stderr)
        _, live, peak = (int(x) for x in run.stdout.split())
        self.assertGreater(live, 10 * 1024 * 1024)
        self.assertLess(peak, 3.2 * live)
        self.assertLess(run.rss_mib, 4.2 * live / 1048576 + 20)


# ---------------------------------------------------------------------------------------------- exceptions

UNWIND = """
fn payload(n) { return {"n": n, "list": [n, [n, str(n)]], "text": "p" + str(n)} }
fn level(d, n) {
    let mine = payload(n)
    if d == 0 { throw payload(n * 2) }
    let r = level(d - 1, n + 1)
    return r + len(mine["text"])
}
var caught = 0
var checksum = 0
var i = 0
while i < ITERATIONS {
    try {
        level(DEPTH, i)
    } catch e {
        caught = caught + 1
        checksum = checksum + e["n"] + len(e["list"][1][1]) + len(e["text"])
    }
    i = i + 1
}
let s = native_mem_stats()
print(caught, checksum, s["gc_cycles"] > 0, s["peak_heap_bytes"] < 48 * 1024 * 1024)
"""


class UnwindTests(MemCase):
    def test_exception_unwinding_in_loops_matches_the_reference_and_plateaus(self):
        text = UNWIND.replace("ITERATIONS", "30000").replace("DEPTH", "12")
        source = self.tmp / "unwind.yus"
        source.write_text(text)
        binary = self.build_v3(text, "unwind")
        # the reference has no native_mem_stats: compare the first two numbers with a reference program without the counters
        ref_text = text.replace('let s = native_mem_stats()\nprint(caught, checksum, s["gc_cycles"] > 0, s["peak_heap_bytes"] < 48 * 1024 * 1024)', "print(caught, checksum)")
        ref_source = self.tmp / "unwind_ref.yus"
        ref_source.write_text(ref_text)
        reference = run_reference(ref_source)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        run = run_measured(binary)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.split()[:2], reference.stdout.split()[:2])
        self.assertTrue(run.stdout.strip().endswith("true true"), run.stdout)
        self.assertLess(run.rss_mib, 60)

    def test_exception_unwinding_under_gc_stress(self):
        text = UNWIND.replace("ITERATIONS", "300").replace("DEPTH", "9")
        ref_text = text.replace('let s = native_mem_stats()\nprint(caught, checksum, s["gc_cycles"] > 0, s["peak_heap_bytes"] < 48 * 1024 * 1024)', "print(caught, checksum)")
        ref_source = self.tmp / "unwind_s_ref.yus"
        ref_source.write_text(ref_text)
        binary = self.build_v3(ref_text, "unwind_stress")
        self.same_as_reference(ref_source, binary, (None, 1, 4), "unwind_stress")

    def test_uncaught_error_after_collections_keeps_the_reference_output(self):
        text = ("fn mk(n) { return [n, [str(n)]] }\nvar keep = []\nvar i = 0\nwhile i < 500 {\n    keep = keep + [mk(i)]\n    i = i + 1\n}\n"
                "print(len(keep))\nprint(keep[1000])\n")
        self.check_text(text, "uncaught_after_gc", (None, 1, 2))

    def test_finally_and_rethrow_under_stress(self):
        text = ("fn f(n) {\n    let held = [n, \"h\" + str(n), {\"a\": [n]}]\n    try {\n        if n % 3 == 0 { throw held }\n        return held\n"
                "    } catch e {\n        throw [e, \"again\"]\n    }\n}\nvar out = []\nvar i = 0\nwhile i < 40 {\n    try {\n        out = out + [f(i)]\n    } catch z {\n"
                "        out = out + [z[1], z[0][0]]\n    }\n    i = i + 1\n}\nprint(out)\n")
        self.check_text(text, "finally_stress", (None, 1, 2, 7))


# ---------------------------------------------------------------------------------------------- out of memory

class OutOfMemoryTests(MemCase):
    CHAIN = "var chain = []\nvar i = 0\nwhile i < 100000000 {\n    chain = [i, chain]\n    i = i + 1\n}\nprint(len(chain))\n"

    def test_out_of_memory_trap_with_a_small_heap_limit(self):
        binary = self.build_v3(self.CHAIN, "oom_chain", extra=("--heap-limit=8388608",))
        run = run_measured(binary)
        self.assertEqual(run.returncode, 1)
        # 0.6.1 (SEC-02): gradual growth ends in the catchable "out of memory" error; uncaught, it is reported with its position like every
        # runtime error (0.6.0 ended the process with the bare text "YumiScript error: out of memory")
        self.assertRegex(run.stderr, r"\AYumiScript error: \S+:\d+:\d+: out of memory\n\Z")
        self.assertEqual(run.stdout, "")
        self.assertLess(run.rss_mib, 20)

    def test_a_limit_smaller_than_the_first_request_traps_at_once(self):
        binary = self.build_v3("print(\"never\")\nlet xs = [1, 2, 3]\nprint(xs)\n", "oom_tiny", extra=("--heap-limit=64",))
        run = run_measured(binary)
        self.assertEqual((run.returncode, run.stderr), (1, "YumiScript error: out of memory\n"))

    def test_one_huge_request_traps(self):
        text = "import std.collections as collections\nlet b = collections.byte_buffer()\nvar i = 0\nwhile i < 100000000 {\n    b.push(i % 256)\n    i = i + 1\n}\nprint(b.len())\n"
        run = run_measured(self.build_v3(text, "oom_buffer", extra=("--heap-limit=16777216",)))
        # 0.6.1 (SEC-02): growth ends in the catchable "out of memory" error; uncaught, it carries its position like every runtime error
        self.assertEqual(run.returncode, 1)
        self.assertRegex(run.stderr, r"\AYumiScript error: \S+:\d+:\d+: out of memory\n\Z")

    def test_garbage_does_not_reach_the_limit(self):
        # 0.4.9 stopped here (nothing was freed); now the collector makes room again and again under a 12 MiB limit
        text = ("var i = 0\nvar t = 0\nwhile i < 600000 {\n    let junk = [str(i), [i, str(i) + \"..........\"]]\n    t = t + len(junk[0])\n    i = i + 1\n}\nprint(t)\n")
        source = self.tmp / "no_oom.yus"
        source.write_text(text)
        binary = self.build_v3(text, "no_oom", extra=("--heap-limit=12582912",))
        self.same_as_reference(source, binary, (None,), "no_oom")

    def test_a_cleared_buffer_gives_its_memory_back(self):
        # a server that had taken in a large body kept it with every connection that was gone: 60 buffers of a megabyte, emptied and still held, under a limit of 24 MiB
        text = ("import std.collections as collections\nlet part = \"0123456789abcdef\" * 4096\nvar held = []\nfor i in range(60) {\n    let b = collections.string_builder()\n"
                "    for k in range(16) { b.push(part) }\n    let xs = collections.list_builder()\n    for k in range(20000) { xs.push([k]) }\n    b.clear()\n    xs.clear()\n    held = held + [[b, xs]]\n}\n"
                "for h in held {\n    h[0].push(\"x\")\n    h[1].push(7)\n}\nprint(len(held), held[3][0].to_string(), held[59][1].to_list())\n")
        source = self.tmp / "cleared.yus"
        source.write_text(text)
        binary = self.build_v3(text, "cleared", extra=("--heap-limit=25165824",))
        self.same_as_reference(source, binary, (None,), "cleared")

    def test_stable_with_a_limited_heap_and_a_live_set_below_the_limit(self):
        # about 4 MB stay alive; 300 MB of garbage pass through a 16 MiB heap
        text = ("var keep = {}\nvar i = 0\nwhile i < 20000 {\n    keep[str(i)] = [i, str(i)]\n    i = i + 1\n}\n"
                "var t = 0\nvar j = 0\nwhile j < 400000 {\n    let junk = [j, [j, str(j) + \"abcdefghijklmnop\"]]\n    t = t + len(junk[1][1]) + keep[str(j % 20000)][0] % 3\n    j = j + 1\n}\nprint(t, len(keep))\n")
        source = self.tmp / "limited.yus"
        source.write_text(text)
        binary = self.build_v3(text, "limited", extra=("--heap-limit=16777216",))
        self.same_as_reference(source, binary, (None,), "limited")

    def test_exit_status_and_message_survive_collections_before_the_trap(self):
        text = ("var keep = []\nvar i = 0\nwhile i < 40000 {\n    let junk = [i, str(i)]\n    if i % 4 == 0 { keep = [junk, keep] }\n    i = i + 1\n}\nprint(\"unreachable\")\n")
        run = run_measured(self.build_v3(text, "oom_after_gc", extra=("--heap-limit=1048576",)))
        # 0.6.1 (SEC-02): growth ends in the catchable "out of memory" error; uncaught, it carries its position like every runtime error
        self.assertEqual(run.returncode, 1)
        self.assertRegex(run.stderr, r"\AYumiScript error: \S+:\d+:\d+: out of memory\n\Z")


# ---------------------------------------------------------------------------------------------- semantics

COW = """
fn bump(source) {
    var xs = source
    xs[0] = xs[0] + 1
    return xs
}
var a = [[1, 2], {"k": [3]}, "s"]
var b = a
var c = [a, a]
a[0][0] = 100
c[1][1]["k"][0] = 7
print(a, b, c)
var d = bump(b[0])
print(d, b)
var m = {"x": a, "y": [a]}
a[2] = "changed"
m["x"][0][1] = 55
print(a, m)
var snapshot = a
var cnt = 0
for part in snapshot {
    snapshot = []
    cnt = cnt + 1
}
print(cnt, snapshot)
var xs = [1, 2, 3]
var ys = xs
var i = 0
while i < 20 {
    xs[i % 3] = xs[i % 3] + i
    if i % 5 == 0 { ys = xs }
    i = i + 1
}
print(xs, ys)
var nested = {"a": {"b": {"c": [1]}}}
var copy = nested
nested["a"]["b"]["c"][0] = 2
nested["a"]["b"]["d"] = [3]
print(nested, copy)
"""


class SemanticsTests(MemCase):
    def test_copy_on_write_semantics_are_preserved(self):
        self.check_text(COW, "cow_semantics", (None, 1, 2))

    def test_strings_lists_and_maps_across_collections(self):
        text = ("var s = \"\"\nvar xs = []\nvar m = {}\nvar i = 0\nwhile i < 300 {\n    s = s + str(i) + \",\"\n    if i % 50 == 0 {\n        xs = xs + [[i, s]]\n    }\n"
                "    m[str(i % 40)] = [i, s]\n    i = i + 1\n}\nprint(len(s), len(xs), len(m), m[\"7\"][0], xs[2][0])\n")
        self.check_text(text, "strings_lists_maps", (None, 1, 2))

    def test_builders_survive_collections(self):
        text = ("import std.collections as collections\nlet lb = collections.list_builder()\nlet sb = collections.string_builder()\nlet bb = collections.byte_buffer()\n"
                "var i = 0\nwhile i < 3000 {\n    lb.push([i, str(i)])\n    sb.push(str(i))\n    bb.push(i % 256)\n    i = i + 1\n}\n"
                "let l = lb.to_list()\nprint(len(l), l[2999], len(sb.to_string()), bb.len(), bb.get(300))\n"
                "var t = 0\nfor x in lb.to_list() { t = t + x[0] }\nprint(t)\n")
        self.check_text(text, "builders_gc", (None, 1, 5))

    def test_sorting_and_sets_under_stress(self):
        text = ("import std.collections as collections\nvar xs = []\nvar i = 0\nwhile i < 200 {\n    xs = xs + [(i * 7919) % 101]\n    i = i + 1\n}\n"
                "let s = collections.sorted(xs)\nlet u = collections.unique(xs)\nlet r = collections.reversed(u)\nprint(s[0], s[199], len(u), r[0], sum(xs), min(xs), max(xs))\n"
                "var words = []\ni = 0\nwhile i < 120 {\n    words = words + [\"w\" + str((i * 37) % 53)]\n    i = i + 1\n}\nprint(collections.sorted(words))\n")
        self.check_text(text, "sort_stress", (None, 1, 3))

    def test_deep_structures_do_not_overflow_the_collector(self):
        # a chain of 300000 pairs is traced with an explicit mark stack: no recursion in the collector
        text = ("var chain = []\nvar i = 0\nwhile i < 300000 {\n    chain = [i, chain]\n    i = i + 1\n}\nnative_gc()\nlet s = native_mem_stats()\n"
                "var n = 0\nvar p = chain\nwhile len(p) > 0 {\n    n = n + 1\n    p = p[1]\n}\nprint(n, s[\"live_bytes\"] > 300000 * 40)\n")
        run = run_measured(self.build_v3(text, "deep_chain"))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "300000 true")

    def test_deep_recursion_with_allocation_under_stress(self):
        text = ("fn mk(n) {\n    if n == 0 { return [0, \"base\"] }\n    let here = [n, str(n)]\n    let below = mk(n - 1)\n    return [here, below, n]\n}\n"
                "fn sum(t) {\n    if len(t) == 2 { return t[0] }\n    return t[0][0] + sum(t[1])\n}\nprint(sum(mk(3000)))\n")
        # 3000 nested calls are beyond the reference VM's frame limit: native only, the answer is 3000 * 3001 / 2
        binary = self.build_v3(text, "deep_recursion")
        for stress in (None, 1, 9):
            run = run_measured(binary, stress)
            self.assertEqual((run.returncode, run.stdout), (0, "4501500\n"), "stress=%s %s" % (stress, run.stderr))


# ---------------------------------------------------------------------------------------------- dangling references

DANGLING = r"""
import std.collections as collections

var g_tree = []
var g_map = {}
var g_text = ""

fn tree(d, k) {
    if d == 0 { return [k, "leaf" + str(k)] }
    return [tree(d - 1, k * 2), {"k": k, "sub": tree(d - 1, k * 2 + 1)}, "node" + str(d)]
}

fn digest(t) {
    if len(t) == 2 and t[0] >= 0 { return t[0] + len(t[1]) }
    let sub = t[1]["sub"]
    return digest(t[0]) * 3 + digest(sub) + t[1]["k"] + len(t[2])
}

fn churn(n) {
    var junk = []
    var i = 0
    while i < n {
        junk = junk + [[i, "j" + str(i), [i]]]
        if len(junk) > 20 { junk = [] }
        i = i + 1
    }
    return len(junk)
}

fn deep(n, held) {
    let mine = tree(2, n)
    if n == 0 {
        churn(300)
        return digest(held) + digest(mine)
    }
    let r = deep(n - 1, [held, 1][0])
    churn(50)
    return r + digest(mine) + digest(held)
}

fn thrower(n) {
    let payload = {"t": tree(3, n), "s": "payload" + str(n), "l": [n, [n, [n]]]}
    churn(100)
    if n == 0 { throw payload }
    thrower(n - 1)
    return 0
}

print("frames", deep(8, tree(3, 5)))

g_tree = tree(4, 1)
g_map = {"a": tree(3, 2), "b": [tree(2, 3), tree(2, 4)]}
g_text = "text-" + str(churn(10))
churn(2000)
print("globals", digest(g_tree), digest(g_map["a"]), digest(g_map["b"][0]) + digest(g_map["b"][1]), g_text)

try {
    thrower(12)
} catch e {
    churn(2000)
    print("exception", digest(e["t"]), e["s"], e["l"])
}

let lb = collections.list_builder()
let sb = collections.string_builder()
var i = 0
while i < 40 {
    var x = tree(2, i)
    lb.push(x)
    sb.push("s" + str(i))
    x = []
    i = i + 1
}
churn(3000)
var total = 0
for item in lb.to_list() { total = total + digest(item) }
print("builders", total, len(sb.to_string()), lb.len())

var snapshot = [tree(1, 1), tree(1, 2), tree(1, 3)]
var seen = 0
for t in snapshot {
    snapshot = []
    churn(1000)
    seen = seen + digest(t)
}
print("snapshot", seen, len(snapshot))

var a = tree(2, 7)
var b = a
churn(500)
a[2] = "changed"
churn(500)
print("cow", a[2], b[2], digest(b), len(a))

var survivor = {"deep": [[tree(2, 9), [tree(1, 8)]], "x"]}
var r = 0
while r < 30 {
    var dropped = {"r": r, "list": [tree(2, r), [tree(1, r), {"z": tree(1, r + 1)}]]}
    r = r + 1
}
print("survivor", digest(survivor["deep"][0][0]), digest(survivor["deep"][0][1][0]), survivor["deep"][1])
"""


class DanglingReferenceTests(MemCase):
    def test_values_kept_alive_only_through_frames_globals_maps_lists_and_exceptions(self):
        self.check_text(DANGLING, "dangling", (None, 1, 2, 3, 17, 101))

    def test_dangling_program_at_the_default_threshold_uses_real_collections(self):
        # the same program with a few collections that happen "naturally": scale the churn up so that the 8 MiB threshold is crossed
        text = DANGLING.replace("churn(3000)", "churn(300000)").replace("churn(2000)", "churn(200000)")
        source = self.tmp / "dangling_big.yus"
        source.write_text(text)
        binary = self.build_v3(text, "dangling_big")
        self.same_as_reference(source, binary, (None,), "dangling_big")
        stats_text = text + "print(native_mem_stats()[\"gc_cycles\"] > 0)\n"
        run = run_measured(self.build_v3(stats_text, "dangling_big_stats"))
        self.assertTrue(run.stdout.strip().endswith("true"), run.stdout[-200:])


# ---------------------------------------------------------------------------------------------- randomized

def random_program(seed, statements=70):
    r = random.Random(seed)
    L = ["l0", "l1", "l2", "l3"]
    M = ["m0", "m1", "m2"]
    S = ["s0", "s1", "s2"]
    out = []
    w = out.append
    w("import std.collections as collections")
    w("fn mk(n, k) {\n    var r = []\n    var i = 0\n    while i < n {\n        r = r + [(i * 3 + k) % 11]\n        i = i + 1\n    }\n    return r\n}")
    w("fn nest(d, k) {\n    if d == 0 { return [k, str(k)] }\n    return [nest(d - 1, k + 1), {\"d\": d, \"k\": nest(d - 1, k + 2)}, \"n\" + str(d)]\n}")
    w("var l0 = mk(3, 1)\nvar l1 = mk(5, 2)\nvar l2 = nest(3, 1)\nvar l3 = [[1, 2], [3, [4, 5]], \"x\"]")
    w("var m0 = {\"a\": [1, 2], \"b\": {\"c\": [3]}}\nvar m1 = {}\nvar m2 = {\"k\": \"v\"}")
    w("var s0 = \"alpha\"\nvar s1 = \"beta\"\nvar s2 = \"\"")
    w("let lb = collections.list_builder()\nlet sb = collections.string_builder()\nvar keep = []\nvar caught = []")

    def val():
        c = r.random()
        if c < 0.3:
            return str(r.randint(-5, 50))
        if c < 0.5:
            return '"' + r.choice(["p", "qq", "rrr", "é"]) + '"'
        if c < 0.7:
            return r.choice(L)
        if c < 0.85:
            return r.choice(M)
        return "[" + str(r.randint(0, 9)) + ", " + r.choice(S) + "]"

    def stmt():
        k = r.randint(0, 21)
        a, b = r.choice(L), r.choice(L)
        if k == 0: return f"{a} = {b}"
        if k == 1: return f"{a} = {a} + [{val()}]"
        if k == 2: return f"{a} = append({a}, {val()})"
        if k == 3: return f"{a} = {a} + {b}"
        if k == 4: return f"if len({a}) > 0 {{ {a}[{r.randint(0, 40)} % len({a})] = {val()} }}"
        if k == 5: return f"{r.choice(M)}[\"k{r.randint(0, 6)}\"] = {a}"
        if k == 6: return f"{r.choice(M)}[\"n{r.randint(0, 5)}\"] = {r.choice(M)}"
        if k == 7: return f"{r.choice(S)} = {r.choice(S)} + str({r.randint(0, 99)})"
        if k == 8: return f"{r.choice(S)} = {r.choice(S)} + {r.choice(S)}"
        if k == 9: return f"try {{ throw {a} }} catch e {{ {b} = e }}"
        if k == 10: return f"lb.push({a})"
        if k == 11: return f"keep = keep + [{r.choice(M)}]"
        if k == 12: return "if len(keep) > 6 { keep = [] }"
        if k == 13: return f"if len({a}) > 30 {{ {a} = mk(2, {r.randint(0, 5)}) }}"
        if k == 14: return f"if len({r.choice(S)}) > 60 {{ s0 = \"r\" }}"
        if k == 15: return f"sb.push({r.choice(S)})"
        if k == 16: return f"{a} = nest({r.randint(0, 3)}, {r.randint(0, 5)})"
        if k == 17: return f"{r.choice(M)}[{r.choice(S)}] = {val()}"
        if k == 18: return f"if len({a}) > 1 {{ {b} = [{a}[0], {a}[len({a}) - 1]] }}"
        if k == 19: return f"try {{ caught = caught + [{a}[{r.randint(0, 80)}]] }} catch e {{ caught = caught + [e] }}"
        if k == 20: return "if len(caught) > 8 { caught = [] }"
        return "if lb.len() > 40 { lb.clear() }"

    def caps(indent):
        for x in L:
            w(f"{indent}if len({x}) > 40 {{ {x} = mk(2, 1) }}")
        for x in S:
            w(f"{indent}if len({x}) > 50 {{ {x} = \"r\" }}")

    show = "print(" + ", ".join(L + M + S) + ", keep, caught, lb.len(), sb.len())"
    for i in range(statements):
        if r.random() < 0.25:
            w(f"var i{i} = 0\nwhile i{i} < {r.randint(2, 6)} {{")
            for _ in range(r.randint(1, 4)):
                w("    " + stmt())
            caps("    ")
            w(f"    i{i} = i{i} + 1\n}}")
        else:
            w(stmt())
        if i % 2 == 1:
            caps("")
        if i % 12 == 11:
            w(show)
    w(show)
    return "\n".join(out) + "\n"


class RandomizedTests(MemCase):
    SEEDS = (3, 8, 15, 21, 34, 55, 89, 144)

    def test_random_programs_match_the_reference_with_and_without_gc_stress(self):
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                text = random_program(seed)
                source = self.tmp / ("random_%d.yus" % seed)
                source.write_text(text)
                binary = self.build_v3(text, "random_%d" % seed)
                self.same_as_reference(source, binary, (None, 1, 2, 13), "random_%d" % seed)

    def test_the_generator_is_deterministic_and_nontrivial(self):
        self.assertEqual(random_program(5), random_program(5))
        self.assertNotEqual(random_program(5), random_program(6))
        text = random_program(5)
        for needle in ("try {", "while ", "collections.list_builder", "throw", "nest("):
            self.assertIn(needle, text)


# ---------------------------------------------------------------------------------------------- the v3 differential programs under stress

def v3_programs():
    return sorted(p for p in V3.glob("*.yus") if not p.name.startswith(("trap_", "unsupported_", "native_only_", "bench_")))


class StressDifferentialTests(MemCase):
    def test_every_v3_differential_program_under_gc_stress(self):
        programs = v3_programs()
        self.assertGreaterEqual(len(programs), 7)
        for program in programs:
            with self.subTest(program=program.name):
                binary = self.build_file(program, "stress_" + program.stem)
                check_elf(self, binary)
                self.same_as_reference(program, binary, (None, 1, 7), program.name)

    def test_trap_programs_keep_their_error_text_under_gc_stress(self):
        for name in ("trap_overflow.yus", "trap_uncaught_index.yus"):
            program = V3 / name
            if not program.exists():
                continue
            with self.subTest(program=name):
                binary = self.build_file(program, "stress_" + program.stem)
                self.same_as_reference(program, binary, (None, 1, 3), name)

    def test_native_only_scale_programs_survive_gc_stress(self):
        for name in ("native_only_scale.yus", "native_only_deep.yus"):
            program = V3 / name
            if not program.exists():
                continue
            with self.subTest(program=name):
                binary = self.build_file(program, "stress_" + program.stem)
                plain = run_measured(binary)
                stressed = run_measured(binary, 50)
                self.assertEqual((plain.returncode, plain.stdout), (stressed.returncode, stressed.stdout), name)
                self.assertEqual(plain.returncode, 0, plain.stderr)


# ---------------------------------------------------------------------------------------------- sieve / profile v2 ownership

SIEVE_N = """let n = NN
var flags = [true]
var k = 1
while k <= n {
    flags = flags + [true]
    k = k + 1
}
var i = 2
while i * i <= n {
    if flags[i] {
        var j = i * i
        while j <= n {
            flags[j] = false
            j = j + i
        }
    }
    i = i + 1
}
var count = 0
var m = 2
while m <= n {
    if flags[m] { count = count + 1 }
    m = m + 1
}
print(count)
"""

V2_ALIASING = r"""
fn bump(source: list[int]) -> list[int] {
    var ys = source
    ys[0] = ys[0] + 100
    return ys
}
fn grow(xs: list[int], n: int) -> list[int] {
    var acc = xs
    var i = 0
    while i < n {
        acc = acc + [i]
        i = i + 1
    }
    return acc
}
var a = [1, 2, 3]
var b = a
a[0] = 9
print(a[0], b[0], len(a), len(b))
var c = [5, 6, 7]
var d = bump(c)
c[1] = 60
print(c[0], c[1], d[0], d[1])
var e = [1]
var f = e
e = e + [2]
e = append(e, 3)
print(len(e), len(f), f[0])
var g = grow(e, 5)
e[0] = 42
print(len(g), g[0], e[0])
var h = [10, 20, 30]
var snap = 0
for x in h {
    h[0] = 99
    h = h + [x]
    snap = snap + x
}
print(snap, len(h), h[0])
var w = ["a", "b"]
var w2 = w
w[1] = "z"
w = w + ["c"]
print(w[1], w2[1], len(w), len(w2))
var k = [1, 2, 3, 4]
k[0] = k[3]
k[-1] = k[1] + 1
k = k + k
k[0] = len(k)
print(k[0], k[3], k[7], len(k))
var m = [0]
var i = 0
while i < 10 {
    m = m + [i * i]
    m[i] = m[i] + 1
    i = i + 1
}
print(m[0], m[5], m[10], len(m))
var shared = [1, 2, 3]
fn touch() -> int {
    shared[0] = shared[0] + 1
    return shared[0]
}
var before = shared
var t = touch() + touch()
print(t, shared[0], before[0])
var ys = shared
shared[1] = 50
print(shared[1], ys[1])
var big = [0]
var n = 0
while n < 300 {
    big = big + [n]
    n = n + 1
}
var total = 0
for v in big { total = total + v }
big[5] = 1000
var total2 = 0
for v in big { total2 = total2 + v }
print(total, total2, len(big))
var errs = [1, 2, 3]
errs[5] = 1
"""


def random_v2_program(seed, statements=60):
    r = random.Random(seed)
    A = ["a0", "a1", "a2", "a3"]
    out = []
    w = out.append
    w("fn total(xs: list[int]) -> int {\n    var t = 0\n    for x in xs { t = t * 3 % 100003 + x }\n    return t\n}")
    w("fn twist(xs: list[int], k: int) -> list[int] {\n    var ys = xs\n    if len(ys) > 0 { ys[k % len(ys)] = ys[0] + k }\n    ys = ys + [k]\n    return ys\n}")
    w("fn same(xs: list[int]) -> list[int] { return xs }")
    w("var a0 = [1, 2, 3]\nvar a1 = [4, 5]\nvar a2 = [0]\nvar a3 = [7, 7, 7, 7]\nlet fixed = [9, 8, 7]\nvar g = [3, 1, 2]\nvar names = [\"x\", \"y\"]\nvar acc = 0")

    def val():
        c = r.random()
        if c < 0.5:
            return str(r.randint(-9, 99))
        if c < 0.7:
            return f"len({r.choice(A)})"
        if c < 0.85:
            return f"total({r.choice(A)})"
        return f"fixed[{r.randint(0, 2)}]"

    def stmt():
        k = r.randint(0, 17)
        a, b = r.choice(A), r.choice(A)
        if k == 0: return f"{a} = {b}"
        if k == 1: return f"{a} = {a} + [{val()}]"
        if k == 2: return f"{a} = append({a}, {val()})"
        if k == 3: return f"{a} = {a} + {b}"
        if k == 4: return f"if len({a}) > 0 {{ {a}[{r.randint(0, 40)} % len({a})] = {val()} }}"
        if k == 5: return f"{a} = twist({b}, {r.randint(0, 9)})"
        if k == 6: return f"{a} = same({b})"
        if k == 7: return f"acc = (acc + total({a})) % 1000003"
        if k == 8: return f"for x in {a} {{ acc = (acc + x) % 1000003 }}"
        if k == 9: return f"if len({a}) > 0 {{ for x in {a} {{ {a}[0] = x + 1 }} }}"
        if k == 10: return f"if len({a}) > 1 {{ for x in {a} {{ {a} = {a} + [x] }} }}"
        if k == 11: return f"g[{r.randint(0, 5)} % len(g)] = {val()}"
        if k == 12: return f"{a} = g"
        if k == 13: return f"g = {a} + [1]"
        if k == 14: return f"if len({a}) > 0 {{ {a}[-1] = {a}[0] }}"
        if k == 15: return f"names[{r.randint(0, 3)} % len(names)] = \"n{r.randint(0, 9)}\"\nnames = names + [names[0]]\nif len(names) > 6 {{ names = [\"x\"] }}"
        if k == 16: return f"{a} = [{val()}, {val()}, len({b})]"
        return f"if len({a}) > 0 and len({b}) > 0 {{ {a}[0] = {b}[0] }}"

    def caps():
        for x in A:
            w(f"if len({x}) > 24 {{ {x} = [len({x})] }}")
        w("if len(g) > 24 { g = [1, 2] }")

    show = "print(" + ", ".join(f"total({x}), len({x})" for x in A) + ", total(g), len(g), acc, names[0], len(names), fixed[0])"
    for i in range(statements):
        if r.random() < 0.2:
            w(f"var i{i} = 0\nwhile i{i} < {r.randint(2, 5)} {{")
            for _ in range(r.randint(1, 3)):
                w("    " + stmt().replace("\n", "\n    "))
            w(f"    i{i} = i{i} + 1\n}}")
        else:
            w(stmt())
        if i % 2 == 1:
            caps()
        if i % 10 == 9:
            w(show)
    w(show)
    return "\n".join(out) + "\n"


class SieveAndOwnershipTests(MemCase):
    """Step 5: the sieve of benchmarks/cross/sieve.yus took 141.4 MiB under profile v2 (a copy of the 24 KB list for every write, nothing freed)
    and 34.6 MiB under v3 (garbage was never collected): exact numbers of the 0.5.0 build are in the report; the bounds here are loose."""

    def test_sieve_v2_uses_flat_memory(self):
        source = ROOT / "benchmarks" / "cross" / "sieve.yus"
        binary = self.build_file(source, "sieve_v2", flags=("--profile=v2",))
        run = run_measured(binary)
        self.assertEqual((run.returncode, run.stdout), (0, "430\n"), run.stderr)
        self.assertLess(run.rss_mib - run.floor, 4.0, "peak resident set (MiB), it was 141.4 before the ownership analysis")

    def test_sieve_v3_uses_flat_memory(self):
        source = ROOT / "benchmarks" / "cross" / "sieve.yus"
        binary = self.build_file(source, "sieve_v3")
        run = run_measured(binary)
        self.assertEqual((run.returncode, run.stdout), (0, "430\n"), run.stderr)
        self.assertLess(run.rss_mib - run.floor, 8.0, "peak resident set (MiB), it was 34.6 before the collector")

    def test_sieve_memory_does_not_grow_quadratically_in_v2(self):
        # the growth loop `flags = flags + [true]` and the writes were O(n^2) memory: 12000 would have needed more than 2 GB
        text = SIEVE_N.replace("NN", "12000")
        source = self.tmp / "sieve12000.yus"
        source.write_text(text)
        reference = run_reference(source)
        binary = self.build_file(source, "sieve12000_v2", flags=("--profile=v2",))
        run = run_measured(binary)
        self.assertEqual((run.returncode, run.stdout), (0, reference.stdout), run.stderr)
        self.assertLess(run.rss_mib - run.floor, 6.0)

    def test_sieve_variants_match_the_reference(self):
        for n in (1, 2, 3, 50, 1000):
            with self.subTest(n=n):
                text = SIEVE_N.replace("NN", str(n))
                source = self.tmp / ("sieve_n%d.yus" % n)
                source.write_text(text)
                reference = run_reference(source)
                for flags, label in ((("--profile=v2",), "v2"), (FLAGS, "v3")):
                    binary = self.build_file(source, "sieve_n%d_%s" % (n, label), flags=flags)
                    run = run_measured(binary)
                    self.assertEqual((run.returncode, run.stdout), (reference.returncode, reference.stdout), label)

    def test_v2_aliasing_programs_keep_value_semantics(self):
        source = self.tmp / "v2_aliasing.yus"
        source.write_text(V2_ALIASING)
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 1)
        for flags, label in ((("--profile=v2",), "v2"), (("--profile=v2", "--no-opt"), "v2 --no-opt")):
            binary = self.build_file(source, "v2_aliasing_" + label.replace(" ", "_").replace("-", ""), flags=flags)
            run = run_measured(binary)
            # profile v2 has no position table (only v3 programs carry the reference's FILE:LINE:COL): the texts after it are compared
            self.assertEqual(strip_positions(run.stdout), strip_positions(reference.stdout), label)
            self.assertEqual(run.returncode, 1, label)
            self.assertEqual(strip_positions(first_line(run.stderr)), strip_positions(first_line(reference.stderr)), label)

    def test_random_v2_programs_match_the_reference(self):
        for seed in (1, 2, 3, 5, 8, 13, 21, 34):
            with self.subTest(seed=seed):
                text = random_v2_program(seed)
                source = self.tmp / ("random_v2_%d.yus" % seed)
                source.write_text(text)
                reference = run_reference(source)
                self.assertEqual(reference.returncode, 0, reference.stderr)
                binary = self.build_file(source, "random_v2_%d" % seed, flags=("--profile=v2",))
                run = run_measured(binary)
                self.assertEqual((run.returncode, run.stdout), (0, reference.stdout), "seed %d: %s" % (seed, run.stderr))

    def test_v2_growth_and_writes_in_a_loop_do_not_accumulate_garbage(self):
        # 200000 appends and 200000 writes on a list of 300 elements: with the old copy-on-every-write behaviour this took 1.3 GB
        # (a list that is also iterated with `for` anywhere in the program is NOT owned: the loop snapshot is a second holder and the analysis is
        # flow-insensitive, so such a list keeps copy-on-write; that case is covered for correctness in test_v2_aliasing_programs_keep_value_semantics)
        text = ("var xs = [0]\nvar i = 1\nwhile i < 300 {\n    xs = xs + [i]\n    i = i + 1\n}\nvar r = 0\nwhile r < 200000 {\n    xs[r % 300] = r\n"
                "    r = r + 1\n}\nvar t = xs[5] + xs[299] + len(xs)\nprint(t)\n")
        source = self.tmp / "v2_writes.yus"
        source.write_text(text)
        reference = run_reference(source)
        binary = self.build_file(source, "v2_writes", flags=("--profile=v2",))
        run = run_measured(binary)
        self.assertEqual((run.returncode, run.stdout), (0, reference.stdout), run.stderr)
        self.assertLess(run.rss_mib - run.floor, 4.0)


# ---------------------------------------------------------------------------------------------- the runtime keeps its promises

class RuntimeContractTests(MemCase):
    def test_memory_handed_out_is_zeroed_after_reuse(self):
        # a list built with `[x] * n`-like construction through list_builder, dropped and rebuilt: never sees stale data
        text = ("import std.collections as collections\nvar r = 0\nvar bad = 0\nwhile r < 200 {\n    let lb = collections.list_builder()\n    var i = 0\n    while i < 500 {\n        lb.push(r * 1000 + i)\n        i = i + 1\n    }\n"
                "    var m = {}\n    i = 0\n    while i < 50 {\n        m[str(i)] = [r, i]\n        i = i + 1\n    }\n    if len(m) != 50 or lb.len() != 500 { bad = bad + 1 }\n    r = r + 1\n}\nprint(bad)\n")
        self.check_text(text, "zeroed", (None, 1, 5))

    def test_the_environment_variable_is_only_a_debug_knob(self):
        binary = self.build_v3("print(\"ok\", native_mem_stats()[\"gc_cycles\"] >= 0)\n", "knob")
        plain = run_measured(binary)
        for value in ("1", "0", "abc", "7x"):
            import json
            env = dict(EMPTY_ENV)
            env["YUMI_GC_STRESS"] = value
            done = subprocess.run([str(binary)], capture_output=True, text=True, env=env, cwd="/", timeout=60)
            self.assertEqual((done.returncode, done.stdout), (0, plain.stdout), value)

    def test_stress_really_collects(self):
        text = "var xs = []\nvar i = 0\nwhile i < 200 {\n    xs = xs + [[i]]\n    i = i + 1\n}\nprint(native_mem_stats()[\"gc_cycles\"])\n"
        binary = self.build_v3(text, "stress_counts")
        calm = int(run_measured(binary).stdout)
        stressed = int(run_measured(binary, 1).stdout)
        self.assertEqual(calm, 0)
        self.assertGreater(stressed, 200)

    def test_elf_stays_wx_free_and_uses_only_mmap_munmap(self):
        binary = self.build_v3("var xs = []\nvar i = 0\nwhile i < 3000 {\n    xs = xs + [i]\n    i = i + 1\n}\nprint(len(xs))\n", "elf_check")
        check_elf(self, binary)
        data = binary.read_bytes()
        self.assertEqual(data[:4], b"\x7fELF")


if __name__ == "__main__":
    unittest.main()

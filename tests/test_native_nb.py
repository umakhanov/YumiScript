"""NB-1 / NB-2: std.net.connect and std.net.send cooperate with the green-thread scheduler (selfhost/native/rt/net.yus).

Before: a connect that waits (full accept queue) and a send of more bytes than the socket buffer holds blocked the whole process, so every other green
thread stopped (and a program whose reader lived in another green thread deadlocked).  Now, while other green threads exist, both wait in the scheduler.
Without other green threads nothing changes (the old blocking path).  Loopback only; no external network.  (The Python reference has no std.net, so the expectations are written out; the independent check is the byte count, 3 * 2,621,440.)

Compiler: bootstrap/yumic-seed unless YUMIC names another one.   Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_native_nb"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}

BIG_WRITE = '''import std.net as net
import std.async as async
import std.time as time
let listener = net.listen("127.0.0.1", 0)
let port = net.local_port(listener)
let client = net.connect("127.0.0.1", port)
let server = net.accept(listener)
var chunk = "0123456789"
var k = 0
while k < 18 {
    chunk = chunk + chunk
    k = k + 1
}
let TOTAL = len(chunk) * 3
fn sender() {
    net.send(client, chunk)
    net.send(client, chunk)
    net.send(client, chunk)
    net.shutdown_write(client)
    return "sent"
}
fn receiver() {
    var total = 0
    var first = -1
    var last = -1
    var reads = 0
    while true {
        let part = net.read_bytes(server, 65536)
        if part == null or len(part) == 0 { break }
        if first < 0 { first = part[0] }
        last = part[len(part) - 1]
        total = total + len(part)
        reads = reads + 1
        if reads % 16 == 0 { time.sleep(0.001) }
    }
    return [total, first, last]
}
let out = async.gather([sender, receiver])
print(out[0], out[1][0], out[1][0] == TOTAL, out[1][1], out[1][2])
'''

CONNECT = '''import std.net as net
import std.async as async
import std.time as time
let listener = net.listen("127.0.0.1", 0, 1)
let port = net.local_port(listener)
var held = []
var filled = false
var tries = 0
while not filled and tries < 12 {
    tries = tries + 1
    try {
        held = held + [net.connect("127.0.0.1", port, 300)]
    } catch e {
        filled = true
    }
}
print("queue full after", tries > 1, filled)
fn stuck() {
    try {
        net.connect("127.0.0.1", port, 700)
        return "connected"
    } catch e {
        return "failed: " + str(e)
    }
}
fn ticker() {
    var n = 0
    let end = time.monotonic() + 0.5
    while time.monotonic() < end {
        time.sleep(0.01)
        n = n + 1
    }
    return n > 20
}
let started = time.monotonic()
let out = async.gather([stuck, ticker])
let elapsed = time.monotonic() - started
print(out[0])
print("ticker ran", out[1])
print("overlapped", elapsed > 0.6 and elapsed < 1.05)
'''

REFUSED = '''import std.net as net
import std.async as async
let listener = net.listen("127.0.0.1", 0)
let port = net.local_port(listener)
net.close(listener)
fn attempt() {
    try {
        net.connect("127.0.0.1", port, 500)
        return "connected"
    } catch e {
        return str(e)
    }
}
print("alone:", attempt())
let out = async.gather([attempt, attempt])
print("shared:", out[0])
print("same:", out[0] == out[1])
'''


TWO_SENDERS = '''import std.net as net
import std.async as async
import std.collections as collections
import std.time as time
let listener = net.listen("127.0.0.1", 0)
let port = net.local_port(listener)
let c1 = net.connect("127.0.0.1", port)
let s1 = net.accept(listener)
let c2 = net.connect("127.0.0.1", port)
let s2 = net.accept(listener)
fn block(value) {
    let b = collections.list_builder()
    var i = 0
    while i < 3000000 {
        b.push(value)
        i = i + 1
    }
    return b.to_list()
}
fn send_all(conn, value) {
    net.send(conn, block(value))
    net.shutdown_write(conn)
    return value
}
fn drain(conn) {
    var total = 0
    var sum = 0
    var reads = 0
    while true {
        let part = net.read_bytes(conn, 65536)
        if part == null or len(part) == 0 { break }
        for b in part { sum = sum + b }
        total = total + len(part)
        reads = reads + 1
        if reads % 8 == 0 { time.sleep(0.001) }
    }
    return [total, sum]
}
let out = async.gather([fn() => send_all(c1, 65), fn() => send_all(c2, 66), fn() => drain(s1), fn() => drain(s2)])
print(out[2][0], out[2][1] == 65 * 3000000, out[3][0], out[3][1] == 66 * 3000000)
'''


def build_and_run(text, reference=False, timeout=60):
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        tmp = Path(tmp)
        source = tmp / "probe.yus"
        source.write_text(text)
        built = subprocess.run([COMPILER, "build", str(source), "-o", str(tmp / "probe"), "--profile=v3"], cwd=ROOT, env=ENV,
                               capture_output=True, text=True, timeout=600)
        assert built.returncode == 0, built.stdout + built.stderr
        run_env = {"PATH": "/nonexistent"}
        if os.environ.get("NB_GC_STRESS"):            # a collection at every n-th allocation: NB_GC_STRESS=3
            run_env["YUMI_GC_STRESS"] = os.environ["NB_GC_STRESS"]
        native = subprocess.run([str(tmp / "probe")], cwd=ROOT, env=run_env, capture_output=True, text=True, timeout=timeout)
        ref = None
        if reference:
            ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], cwd=ROOT, env=ENV, capture_output=True, text=True, timeout=timeout)
        return native, ref


class Cooperation(unittest.TestCase):
    def test_a_send_larger_than_the_socket_buffer_does_not_block_the_reader(self):
        native, _ = build_and_run(BIG_WRITE)
        self.assertEqual(native.returncode, 0, native.stderr)
        self.assertEqual(native.stdout, "sent 7864320 true 48 57\n")

    def test_two_green_threads_sending_lists_of_bytes_do_not_share_the_data_block(self):
        native, _ = build_and_run(TWO_SENDERS)
        self.assertEqual(native.returncode, 0, native.stderr)
        self.assertEqual(native.stdout, "3000000 true 3000000 true\n")

    def test_a_connect_that_waits_lets_other_green_threads_run(self):
        native, _ = build_and_run(CONNECT)
        self.assertEqual(native.returncode, 0, native.stderr)
        lines = native.stdout.splitlines()
        self.assertEqual(lines[0], "queue full after true true", native.stdout)
        self.assertTrue(lines[1].startswith("failed: ") and "timed out" in lines[1], native.stdout)
        self.assertEqual(lines[2:], ["ticker ran true", "overlapped true"], native.stdout)

    def test_a_refused_connect_reads_the_same_with_and_without_other_green_threads(self):
        native, _ = build_and_run(REFUSED)
        self.assertEqual(native.returncode, 0, native.stderr)
        alone, shared, same = native.stdout.splitlines()
        self.assertEqual(alone.split(": ", 1)[1], shared.split(": ", 1)[1])
        self.assertEqual(same, "same: true")
        self.assertIn("refused", alone.lower())


if __name__ == "__main__":
    unittest.main()

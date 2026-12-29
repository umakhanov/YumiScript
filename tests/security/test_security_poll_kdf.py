"""Security checks of the runtime pieces that G2 added: net.poll / poll_write / accept_some / read_some / send_some /
process.read_some (selfhost/native/rt/poll.yus) and std.crypto.pbkdf2_hmac_sha256 / random_bytes (rt/kdf.yus).

Run:  cd tests/security && python3 -m unittest test_security_poll_kdf -v        (compiler: bootstrap/yumic-seed, or YUMIC=path)

Same rules as test_security.py: every check compiles a small program with the native compiler and runs the ELF (under
resource limits where a limit is the point); a check passes when the program ends *by itself* with the expected clean
outcome - never by a signal, never by the harness timeout.  Peers are Python sockets on 127.0.0.1; nothing leaves the machine.
Tests named test_gap_* pin the CURRENT behaviour of a documented finding (KL-nn in docs/FINDINGS_KL.md) and fail on purpose
when it is fixed.
"""
import hashlib
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sectool import compiler, limits  # noqa: E402
from test_security import Base, IMPORTS  # noqa: E402


class KdfArguments(Base):
    """Every bad argument of pbkdf2_hmac_sha256 / random_bytes is a catchable error with the same text; nothing is computed for it."""

    PBKDF2 = "std.crypto.pbkdf2_hmac_sha256: "
    ITER = PBKDF2 + "iterations must be an integer in 1..100000000"
    LEN = PBKDF2 + "length must be an integer in 1..1024"
    DATA = "data must be text or a list of bytes"
    BYTES = "bytes must be integers in 0..255"
    SIZE = "std.crypto.random_bytes: size must be an integer in 0..1048576"

    PROGRAM = r'''
fn t(label, f) {
    try { print(label, "ok", f()) } catch e { print(label, "ERR", e) }
}
'''

    def table(self, calls):
        body = self.PROGRAM + "".join('t("%s", fn() => %s)\n' % (label, expr) for label, expr in calls)
        out = self.run_src(body, timeout=120)
        self.assertEqual(out.rc, 0, out)
        return [line.split(" ", 2) for line in out.out.splitlines()]

    def test_iterations(self):
        bad = [("neg", "-5"), ("zero", "0"), ("over", "100000001"), ("2^62", "4611686018427387904"), ("2^70", "2 ** 70"),
               ("float", "1.5"), ("str", '"5"'), ("null", "null"), ("bool", "true"), ("list", "[1]")]
        got = self.table([(l, 'crypto.pbkdf2_hmac_sha256("p", "s", %s)' % v) for l, v in bad])
        self.assertEqual(got, [[l, "ERR", self.ITER] for l, _ in bad])

    def test_length(self):
        bad = [("zero", "0"), ("neg", "-1"), ("1025", "1025"), ("2^40", "2 ** 40"), ("float", "2.5"), ("str", '"8"')]
        got = self.table([(l, 'crypto.pbkdf2_hmac_sha256("p", "s", 1, %s)' % v) for l, v in bad] +
                         [("max", 'len(crypto.pbkdf2_hmac_sha256("p", "s", 1, 1024))'), ("one", 'len(crypto.pbkdf2_hmac_sha256("p", "s", 1, 1))'),
                          ("null-is-the-default", 'len(crypto.pbkdf2_hmac_sha256("p", "s", 1, null))')])
        self.assertEqual(got[:-3], [[l, "ERR", self.LEN] for l, _ in bad])
        self.assertEqual(got[-3:], [["max", "ok", "2048"], ["one", "ok", "2"], ["null-is-the-default", "ok", "64"]])

    def test_password_and_salt_types(self):
        data = [("int", "5", self.DATA), ("null", "null", self.DATA), ("map", "{}", self.DATA), ("float", "1.5", self.DATA),
                ("bool", "false", self.DATA), ("big-byte", "[256]", self.BYTES), ("neg-byte", "[-1]", self.BYTES),
                ("text-in-list", '["a"]', self.BYTES), ("nested", "[[1]]", self.BYTES), ("float-byte", "[1.5]", self.BYTES)]
        calls = [("pw-" + l, 'crypto.pbkdf2_hmac_sha256(%s, "s", 1)' % v) for l, v, _ in data]
        calls += [("salt-" + l, 'crypto.pbkdf2_hmac_sha256("p", %s, 1)' % v) for l, v, _ in data]
        got = self.table(calls)
        expected = [["pw-" + l, "ERR", self.PBKDF2 + "password: " + why] for l, _, why in data]
        expected += [["salt-" + l, "ERR", self.PBKDF2 + "salt: " + why] for l, _, why in data]
        self.assertEqual(got, expected)

    def test_empty_inputs_are_legal_and_agree(self):
        got = self.table([("text", 'crypto.pbkdf2_hmac_sha256("", "", 1)'), ("bytes", "crypto.pbkdf2_hmac_sha256([], [], 1)")])
        self.assertEqual(got[0][1:], got[1][1:])
        self.assertEqual(got[0][:2], ["text", "ok"])

    def test_random_bytes_sizes(self):
        bad = [("neg", "-1"), ("over", "1048577"), ("2^62", "4611686018427387904"), ("2^70", "2 ** 70"), ("float", "1.5"), ("str", '"5"'),
               ("null", "null"), ("bool", "true")]
        got = self.table([(l, "crypto.random_bytes(%s)" % v) for l, v in bad] +
                         [("zero", "crypto.random_bytes(0)"), ("max", "len(crypto.random_bytes(1048576))")])
        self.assertEqual(got[:-2], [[l, "ERR", self.SIZE] for l, _ in bad])
        self.assertEqual(got[-2:], [["zero", "ok", "[]"], ["max", "ok", "1048576"]])

    def test_refused_calls_do_not_leak_and_the_biggest_answers_can_be_repeated_under_a_memory_limit(self):
        out = self.run_src(r'''
var refused = 0
var i = 0
while i < 60000 {
    try { crypto.pbkdf2_hmac_sha256("pw", "salt", -1) } catch e { refused = refused + 1 }
    try { crypto.random_bytes(2000000) } catch e { refused = refused + 1 }
    i = i + 1
}
var total = 0
var j = 0
while j < 40 {
    total = total + len(crypto.random_bytes(1048576)) + len(crypto.pbkdf2_hmac_sha256("pw", "salt", 1, 1024))
    j = j + 1
}
print(refused, total)
''', preexec=limits(address_space=1 << 30), timeout=300)
        self.assertEqual((out.rc, out.out), (0, "%d %d\n" % (120000, 40 * (1048576 + 2048))), out)

    def test_cost_is_linear_and_the_limit_is_checked_before_any_work(self):
        t0 = time.time()
        out = self.run_src('try { crypto.pbkdf2_hmac_sha256("p", "s", 100000001) } catch e { print("E", e) }\n')
        self.assertLess(time.time() - t0, 30)
        self.assertEqual(out.out, "E " + self.ITER + "\n")


class KdfInGreenThreads(Base):
    """A long derivation in a green thread lets the others run, is not disturbed by them, and stops (with its key material cleared) when it is cancelled."""

    ENVS = ({}, {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"})

    def program(self, text, env=None):
        import os
        with tempfile.TemporaryDirectory() as d:
            src, exe = Path(d) / "p.yus", Path(d) / "p"
            src.write_text(text)
            r = subprocess.run([str(compiler()), "build", str(src), "-o", str(exe), "--profile=v3"], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ, **(env or {})))
            try:
                yield p
            finally:
                p.kill()
                p.communicate()

    def test_two_derivations_at_once_are_right_and_others_run_between(self):
        text = """import std.tasks as tasks
import std.crypto as crypto
var ticks = 0
var busy = true
fn tick() {
    while busy {
        ticks = ticks + 1
        let waste = [ticks, str(ticks)]
        tasks.sleep(0.001)
    }
}
tasks.spawn(tick)
let a = tasks.spawn(fn() => crypto.pbkdf2_hmac_sha256("first password", "salt one", 600000))
let b = tasks.spawn(fn() => crypto.pbkdf2_hmac_sha256("second" * 20, "salt two", 300000, 80))
print(tasks.wait(a))
print(tasks.wait(b))
busy = false
print(ticks >= 4)
"""
        want = [hashlib.pbkdf2_hmac("sha256", b"first password", b"salt one", 600000).hex(),
                hashlib.pbkdf2_hmac("sha256", b"second" * 20, b"salt two", 300000, 80).hex(), "True"]
        for env in self.ENVS:
            for p in self.program(text, env):
                out, err = p.communicate(timeout=120)
                self.assertEqual((p.returncode, out.decode().replace("true", "True").split()), (0, want), err)

    def test_a_cancelled_derivation_ends_soon_and_leaves_no_key_block(self):
        password = b"correct horse battery staple 0123456789"
        text = """import std.tasks as tasks
import std.crypto as crypto
let t = tasks.spawn(fn() => crypto.pbkdf2_hmac_sha256("%s", "salt", 100000000))
tasks.sleep(0.05)
tasks.cancel(t)
try { tasks.wait(t) } catch e { print("stopped:", e) }
let line = input()
print("end")
""" % password.decode()
        for env in self.ENVS:
            for p in self.program(text, env):
                line = p.stdout.readline().decode()
                self.assertIn("stopped:", line)
                self.assertIn("cancel", line)
                memory = b""
                with open("/proc/%d/maps" % p.pid) as maps, open("/proc/%d/mem" % p.pid, "rb", 0) as mem:
                    for row in maps:
                        span, mode = row.split()[:2]
                        if "w" not in mode or "[" in row:
                            continue
                        lo, hi = (int(x, 16) for x in span.split("-"))
                        try:
                            mem.seek(lo)
                            memory += mem.read(min(hi - lo, 1 << 26))
                        except OSError:
                            pass
                self.assertGreater(len(memory), 4096)
                for pad in (0x36, 0x5C):
                    # the first words of a freed block hold the allocator's links: the rest would still be there
                    self.assertNotIn(bytes(c ^ pad for c in password[24:]), memory)
                out, err = p.communicate(b"\n", timeout=30)
                self.assertEqual((p.returncode, out), (0, b"end\n"), err)


class PollArguments(Base):
    """Hostile arguments of the non-blocking network calls: always a catchable error, never a crash, never a wait."""

    HEAD = r'''
fn t(label, f) {
    try { print(label, "ok", f()) } catch e { print(label, "ERR", e) }
}
let l = net.listen("127.0.0.1", 0)
let c = net.connect("127.0.0.1", net.local_port(l))
let s = net.accept(l)
let dead = net.connect("127.0.0.1", net.local_port(l))
net.close(dead)
'''

    def table(self, body, **kw):
        out = self.run_src(self.HEAD + body, timeout=60, **kw)
        self.assertEqual(out.rc, 0, out)
        return [line.split(" ", 2) if " ERR " in line or " ok " in line else line for line in out.out.splitlines()]

    def test_byte_counts(self):
        counts = ["-1", "0", "1.5", '"x"', "null", "2 ** 62", "67108865", "2 ** 70"]
        body = "".join('t("n%d", fn() => net.read_some(c, %s))\n' % (i, v) for i, v in enumerate(counts))
        got = self.table(body + 't("max", fn() => net.read_some(c, 67108864))\nt("one", fn() => net.read_some(c, 1))\n')
        msg = "std.net.read_some: byte count must be an integer in 1..67108864"
        self.assertEqual(got[:-2], [["n%d" % i, "ERR", msg] for i in range(len(counts))])
        self.assertEqual(got[-2:], [["max", "ok", "[]"], ["one", "ok", "[]"]])

    def test_send_some_data(self):
        data = ["5", "null", "{}", "1.5", "true", "[256]", "[-1]", '["a"]', "[[1]]", "[1.5]"]
        body = "".join('t("d%d", fn() => net.send_some(c, %s))\n' % (i, v) for i, v in enumerate(data))
        got = self.table(body + 't("empty", fn() => net.send_some(c, ""))\nt("none", fn() => net.send_some(c, []))\n')
        whys = ["data must be text or a list of bytes"] * 5 + ["bytes must be integers in 0..255"] * 5
        self.assertEqual(got[:-2], [["d%d" % i, "ERR", "std.net.send_some: " + w] for i, w in enumerate(whys)])
        self.assertEqual(got[-2:], [["empty", "ok", "0"], ["none", "ok", "0"]])

    def test_timeouts_and_handle_lists(self):
        tmo = ["-1", "3600001", "2 ** 62", "2 ** 70", "1.5", '"x"', "true"]
        handles = ["5", "null", '"x"', "{}"]
        bad_items = ["[5]", "[null]", "[1.5]", "[dead]", "[c, 7]", "[[c]]", "[-1]", "[2 ** 70]"]
        body = "".join('t("poll-t%d", fn() => net.poll([c], %s))\nt("pollw-t%d", fn() => net.poll_write([c], %s))\n' % (i, v, i, v) for i, v in enumerate(tmo))
        body += "".join('t("poll-h%d", fn() => net.poll(%s, 0))\n' % (i, v) for i, v in enumerate(handles))
        body += "".join('t("poll-i%d", fn() => net.poll(%s, 0))\n' % (i, v) for i, v in enumerate(bad_items))
        body += 't("empty-forever", fn() => net.poll([], null))\nt("empty-0", fn() => net.poll([], 0))\nt("dup", fn() => net.poll([c, c, s, s], 0))\n'
        got = self.table(body)
        tm = "timeout must be an integer in 0..3600000 (milliseconds)"
        expected = []
        for i in range(len(tmo)):
            expected += [["poll-t%d" % i, "ERR", "std.net.poll: " + tm], ["pollw-t%d" % i, "ERR", "std.net.poll_write: " + tm]]
        expected += [["poll-h%d" % i, "ERR", "std.net.poll: handles must be a list"] for i in range(len(handles))]
        expected += [["poll-i%d" % i, "ERR", "std.net.poll: invalid or closed handle"] for i in range(len(bad_items))]
        expected += [["empty-forever", "ERR", "std.net.poll: nothing to wait for (an empty list needs a timeout)"],
                     ["empty-0", "ok", "[]"], ["dup", "ok", "[]"]]
        self.assertEqual(got, expected)

    def test_wrong_kind_of_handle(self):
        calls = ["net.accept_some(c)", "net.accept_some(5)", "net.accept_some(dead)", "net.read_some(l, 5)", "net.send_some(l, \"a\")",
                 "net.read_some(dead, 5)", "net.send_some(dead, \"a\")", "net.read_some(12345, 5)", "net.read_some(-1, 5)",
                 "net.read_some(2 ** 70, 5)", "net.read_some(null, 5)", "process.read_some(c, 5)", "process.read_some(l, 5)"]
        got = self.table("".join('t("k%d", fn() => %s)\n' % (i, e) for i, e in enumerate(calls)))
        for i, (row, call) in enumerate(zip(got, calls)):
            self.assertEqual(row[:2], ["k%d" % i, "ERR"], call)
            self.assertTrue(row[2].endswith(": invalid or closed handle"), (call, row))

    def test_process_streams(self):
        got = self.table(r'''
let pr = process.spawn(["/bin/sh", "-c", "echo out; echo err 1>&2; sleep 0.3"])
t("max0", fn() => process.read_some(pr, 0))
t("stream3", fn() => process.read_some(pr, 5, 3))
t("streamstr", fn() => process.read_some(pr, 5, "x"))
t("stream-neg", fn() => process.read_some(pr, 5, -1))
t("net-on-process", fn() => net.read_some(pr, 5))
t("ready", fn() => len(net.poll([pr], 2000)))
t("out", fn() => process.read_some(pr, 100))
process.kill(pr, 9)
t("after-kill-and-wait", fn() => process.wait(pr))
t("closed", fn() => process.read_some(pr, 1))
''')
        self.assertEqual(got[0], ["max0", "ERR", "std.process.read_some: byte count must be an integer in 1..67108864"])
        self.assertEqual(got[1], ["stream3", "ERR", "std.process.read_some: stream must be 1 (stdout) or 2 (stderr)"])
        self.assertEqual(got[2], ["streamstr", "ERR", "std.process.read_some: stream must be 1 (stdout) or 2 (stderr)"])
        self.assertEqual(got[3], ["stream-neg", "ERR", "std.process.read_some: stream must be 1 (stdout) or 2 (stderr)"])
        self.assertEqual(got[4], ["net-on-process", "ERR", "std.net.read_some: invalid or closed handle"])
        self.assertEqual(got[5], ["ready", "ok", "1"])
        self.assertEqual(got[6], ["out", "ok", "[111, 117, 116, 10]"])
        self.assertEqual(got[-1][:2], ["closed", "ERR"])

    def test_too_many_handles_in_one_call(self):
        out = self.run_src(self.HEAD + r'''
var many = []
var i = 0
while i < 8193 { many = many + [c]; i = i + 1 }
t("8193", fn() => len(net.poll(many, 0)))
t("8193-write", fn() => len(net.poll_write(many, 0)))
''', timeout=60)
        self.assertEqual(out.out.splitlines(), ["8193 ERR std.net.poll: too many handles", "8193-write ERR std.net.poll_write: too many handles"])


class PollHostilePeers(Base):
    """Peers that stall, trickle, reset or never read: the server loop built on poll stays responsive and ends by itself."""

    def serve(self, body, peer, timeout=60, limit=None, nofile=None):
        exe = self.w.build(IMPORTS + 'import std.time as time\n' + 'let l = net.listen("127.0.0.1", 0)\nprint(net.local_port(l))\n' + body)
        pre = limits(address_space=limit, nofile=nofile) if (limit or nofile) else None
        p = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={"PATH": "/usr/bin"}, preexec_fn=pre)
        port = int(p.stdout.readline())
        err = []
        th = threading.Thread(target=lambda: self.guard(peer, port, err))
        th.start()
        try:
            out, errtext = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            self.fail("server did not end by itself")
        th.join()
        self.assertEqual(err, [], err)
        self.assertGreaterEqual(p.returncode, 0, "server killed by a signal")
        return p.returncode, self.w.checked(exe, out.decode(), "stdout"), self.w.checked(exe, errtext.decode(), "stderr")

    @staticmethod
    def guard(peer, port, err):
        try:
            peer(port)
        except OSError:
            pass            # the server may close early: not an error of the test
        except Exception as exc:  # noqa: BLE001
            err.append(repr(exc))

    def test_slow_peer_one_byte_at_a_time_never_blocks_the_loop(self):
        def trickle(port):
            with socket.create_connection(("127.0.0.1", port)) as s:
                for _ in range(10):
                    s.sendall(b"x")
                    time.sleep(0.08)
        t0 = time.time()
        rc, out, err = self.serve(r'''
let c = net.accept(l)
var got = 0
var spins = 0
var idle_polls = 0
var done = false
while not done and spins < 400 {
    spins = spins + 1
    let ready = net.poll([c], 50)
    if len(ready) == 0 { idle_polls = idle_polls + 1 }
    else {
        let chunk = net.read_some(c, 4096)
        if chunk == null { done = true } else { got = got + len(chunk) }
    }
}
print(got, done, idle_polls > 0)
''', trickle)
        self.assertEqual((rc, out), (0, "10 true true\n"), err)
        self.assertLess(time.time() - t0, 20)

    def test_peer_that_connects_and_vanishes_or_resets(self):
        def reset(port):
            s = socket.create_connection(("127.0.0.1", port))
            s.sendall(b"hello")
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            s.close()       # RST instead of FIN

        def vanish(port):
            socket.create_connection(("127.0.0.1", port)).close()
        for peer in (reset, vanish):
            rc, out, err = self.serve(r'''
let c = net.accept(l)
var total = 0
var spins = 0
var how = "spun"
while spins < 100 and how == "spun" {
    spins = spins + 1
    try {
        let ready = net.poll([c], 200)
        if len(ready) > 0 {
            let chunk = net.read_some(c, 100)
            if chunk == null { how = "eof" } else { total = total + len(chunk) }
        }
    } catch e {
        how = "error"
    }
}
print(how != "spun", total <= 5)
''', peer)
            self.assertEqual((rc, out), (0, "true true\n"), (peer.__name__, err))

    def test_send_some_to_a_peer_that_never_reads_reports_a_full_buffer_and_never_blocks(self):
        def sleeper(port):
            with socket.create_connection(("127.0.0.1", port)):
                time.sleep(4)
        t0 = time.time()
        rc, out, err = self.serve(r'''
let c = net.accept(l)
var chunk = "abcdefgh"
var k = 0
while k < 10 { chunk = chunk + chunk; k = k + 1 }
var sent = 0
var rounds = 0
var full = false
while rounds < 20000 and not full {
    rounds = rounds + 1
    let n = net.send_some(c, chunk)
    if n == 0 { full = true } else { sent = sent + n }
}
let writable = net.poll_write([c], 100)
var consistent = true
if len(writable) > 0 {
    consistent = net.send_some(c, "x") > 0  # the kernel freed some space meanwhile: poll_write and send_some must agree
}
print(full, sent > 0, sent < 20000 * 8192, consistent)
''', sleeper, limit=1 << 30)
        self.assertEqual((rc, out), (0, "true true true true\n"), err)
        self.assertLess(time.time() - t0, 25)

    def test_flood_of_data_is_read_in_bounded_pieces_under_a_memory_limit(self):
        total = 24 << 20

        def flood(port):
            with socket.create_connection(("127.0.0.1", port)) as s:
                block = b"z" * 65536
                sent = 0
                while sent < total:
                    s.sendall(block)
                    sent += len(block)
        rc, out, err = self.serve(r'''
let c = net.accept(l)
var got = 0
var biggest = 0
var done = false
var spins = 0
while not done and spins < 200000 {
    spins = spins + 1
    if len(net.poll([c], 100)) > 0 {
        let chunk = net.read_some(c, 8192)
        if chunk == null { done = true } else {
            got = got + len(chunk)
            if len(chunk) > biggest { biggest = len(chunk) }
        }
    }
}
print(got, biggest <= 8192, done)
''', flood, limit=1 << 29, timeout=120)
        self.assertEqual((rc, out), (0, "%d true true\n" % total), err)

    def test_connection_storm_and_descriptor_exhaustion_with_accept_some(self):
        def storm(port):
            socks = []
            try:
                for _ in range(120):
                    socks.append(socket.create_connection(("127.0.0.1", port), timeout=2))
                time.sleep(1.0)
            finally:
                for s in socks:
                    s.close()
        rc, out, err = self.serve(r'''
var conns = []
var errors = 0
var spins = 0
var idle = 0
while spins < 300 and idle < 8 {
    spins = spins + 1
    if len(net.poll([l], 100)) == 0 { idle = idle + 1 }
    else {
        try {
            let c = net.accept_some(l)
            if c != null { conns = conns + [c] }
        } catch e {
            errors = errors + 1
            if errors > 3 { idle = 100 }
        }
    }
}
print(len(conns) > 10, len(conns) < 64, errors > 0)
''', storm, nofile=64, timeout=120)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, "true true true\n")

    def test_peer_half_close_delivers_data_then_end_of_stream(self):
        def half(port):
            with socket.create_connection(("127.0.0.1", port)) as s:
                s.sendall(b"abc\n")
                s.shutdown(socket.SHUT_WR)
                time.sleep(0.5)
        rc, out, err = self.serve(r'''
let c = net.accept(l)
var seen = []
var done = false
var spins = 0
while not done and spins < 50 {
    spins = spins + 1
    if len(net.poll([c], 200)) > 0 {
        let chunk = net.read_some(c, 100)
        if chunk == null { done = true } else { seen = seen + chunk }
    }
}
print(seen, done, net.read_some(c, 1))
''', half)
        self.assertEqual((rc, out), (0, "[97, 98, 99, 10] true null\n"), err)

    def test_poll_wakes_promptly_when_the_peer_closes_instead_of_waiting_the_whole_timeout(self):
        def closer(port):
            s = socket.create_connection(("127.0.0.1", port))
            time.sleep(0.3)
            s.close()
        rc, out, err = self.serve(r'''
let c = net.accept(l)
let t0 = time.monotonic()
let ready = net.poll([c], 20000)
let took = time.monotonic() - t0
print(len(ready), took < 10)
''', closer, timeout=60)
        self.assertEqual((rc, out), (0, "1 true\n"), err)


if __name__ == "__main__":
    unittest.main()

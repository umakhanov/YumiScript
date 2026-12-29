"""EV-1: event-driven waiting in the native green-thread scheduler and in std.web WebSockets (no timer polling).

Runtime (selfhost/native/rt/coro.yus): coro.park(ms) / coro.wake(index) / coro.self(), and co_poll (std.net.poll) that blocks in the scheduler's single
poll(2) instead of looping on 1 ms sleeps.  std.web: ws_receive parks the handler's green thread; the server loop wakes it when bytes arrive or the connection ends.

Needs a compiler that contains the change (the committed seed bootstrap/yumic-seed does not until the integrator rebuilds it): set YUMIC.  With an old
seed the build of these programs is refused ("unsupported") and the tests FAIL (not skip).  Loopback only.
Run:  cd tests && YUMIC=... PYTHONPATH=.. python3 -m unittest test_native_events"""
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_native_web_ws import Client, ROOT, COMPILER, start, stop  # noqa: E402

CORO = '''import std.coro as coro
import std.time as time
import std.io as io
var box = [0]
fn waiter() {
    let a = coro.park(-1)
    io.write_line("woken " + str(a) + " box=" + str(box[0]))
    let t0 = time.monotonic()
    let b = coro.park(80)
    let dt = time.monotonic() - t0
    var ok = "short"
    if dt >= 0.07 and dt < 1.0 { ok = "ok" }
    io.write_line("timeout " + str(b) + " " + ok)
    coro.finish(true, null)
}
fn sleeper() {
    let t0 = time.monotonic()
    time.sleep(0.3)
    let dt = time.monotonic() - t0
    var ok = "early"
    if dt >= 0.29 { ok = "full" }
    io.write_line("sleeper " + ok)
    coro.finish(true, null)
}
io.write_line("self " + str(coro.self()))
let h = coro.start(fn() => waiter())
let s = coro.start(fn() => sleeper())
time.sleep(0.05)
box[0] = 7
io.write_line("wake " + str(coro.wake(h)))
io.write_line("wake a sleeping thread " + str(coro.wake(s)))
io.write_line("wake out of range " + str(coro.wake(9999)))
io.write_line("wake main " + str(coro.wake(0)))
coro.wait(h)
io.write_line("wake finished " + str(coro.wake(h)))
coro.wait(s)
io.write_line("done")
'''

CORO_EXPECTED = """self 0
wake 1
wake a sleeping thread 0
wake out of range 0
wake main 0
woken 1 box=7
timeout 0 ok
wake finished 0
sleeper full
done
"""

DEADLOCK = '''import std.coro as coro
coro.park(-1)
'''

ALONE = '''import std.coro as coro
import std.io as io
let r = coro.park(30)
io.write_line("alone " + str(r))
'''

# a pure-YumiScript use of the primitives: 300 parked consumers are woken once each
LOAD = '''import std.coro as coro
import std.io as io
var got = 0
fn consumer(k) {
    let r = coro.park(-1)
    got = got + r
    coro.finish(true, null)
}
var ids = []
var k = 0
while k < 300 {
    let n = k
    ids = ids + [coro.start(fn() => consumer(n))]
    k = k + 1
}
coro.yield()
var woke = 0
for id in ids { woke = woke + coro.wake(id) }
for id in ids { coro.wait(id) }
io.write_line("woke " + str(woke) + " got " + str(got))
'''

APP = '''import std.web as web
let app = web.app()
let room = web.hub()
fn echo(conn) {
    while web.ws_open(conn) {
        let m = web.ws_receive(conn)
        if m == null { return null }
        web.ws_send(conn, "echo " + m)
    }
}
fn chat(conn) {
    web.ws_join(room, conn)
    web.ws_send(conn, "joined")
    while web.ws_open(conn) {
        let m = web.ws_receive(conn)
        if m == null { break }
        let n = web.ws_broadcast(room, "msg " + m, conn)
        web.ws_send(conn, "sent to " + str(n) + " of " + str(web.ws_count(room)))
    }
    web.ws_leave(room, conn)
}
fn late(conn) {
    let m = web.ws_receive(conn, 0.25)
    if m == null { web.ws_send(conn, "timeout") } else { web.ws_send(conn, "got " + m) }
}
web.route(app, "GET", "/hello", fn(req) => web.text("hi"))
web.websocket(app, "/echo", echo)
web.websocket(app, "/chat", chat)
web.websocket(app, "/late", late)
web.run(app, 0)
'''


def build(tmp, name, source):
    path = Path(tmp) / (name + ".yus")
    path.write_text(source)
    out = Path(tmp) / name
    built = subprocess.run([COMPILER, "build", str(path), "-o", str(out), "--profile=v3"], cwd=ROOT, capture_output=True, text=True, timeout=900, env={"PATH": "/usr/bin:/bin"})
    return built, out


def cpu_seconds(pid):
    with open("/proc/%d/stat" % pid) as f:
        fields = f.read().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


class Coro_Primitives(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="native_ev_")

    def run_program(self, name, source, timeout=20):
        built, out = build(self.tmp, name, source)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        return subprocess.run([str(out)], capture_output=True, text=True, timeout=timeout, env={"PATH": "/nonexistent"})

    def test_park_wake_self_timeout_and_misuse(self):
        r = self.run_program("coro_basic", CORO)
        self.assertEqual((r.returncode, r.stdout), (0, CORO_EXPECTED), r.stderr)

    def test_unlimited_park_with_nobody_to_wake_it_is_a_deadlock_error(self):
        r = self.run_program("coro_deadlock", DEADLOCK)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("deadlock", r.stderr)

    def test_limited_park_alone_just_sleeps(self):
        r = self.run_program("coro_alone", ALONE)
        self.assertEqual((r.returncode, r.stdout), (0, "alone 0\n"), r.stderr)

    def test_300_parked_green_threads_are_woken_exactly_once(self):
        r = self.run_program("coro_load", LOAD)
        self.assertEqual((r.returncode, r.stdout), (0, "woke 300 got 300\n"), r.stderr)


class Events_WebSocket(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="native_ev_ws_")
        built, cls.exe = build(cls.tmp, "evapp", APP)
        assert built.returncode == 0, built.stdout + built.stderr

    def launch(self):
        process, port = start([str(self.exe)], {"PATH": "/nonexistent"})
        self.addCleanup(stop, process)
        return process, port

    def test_idle_connections_cost_no_cpu(self):
        process, port = self.launch()
        clients = [Client(port, "/echo") for _ in range(60)]
        time.sleep(0.3)
        before = cpu_seconds(process.pid)
        time.sleep(2.0)
        used = cpu_seconds(process.pid) - before
        # the loop wakes every 200 ms for signals; 60 parked handlers cost nothing.  A 1-10 ms polling loop per handler used 0.3 s and more.
        self.assertLess(used, 0.03, "idle CPU in 2 s: %.3f s" % used)
        for c in clients:
            c.close()

    def test_message_latency_and_load(self):
        process, port = self.launch()
        clients = [Client(port, "/echo") for _ in range(100)]
        worst = 0.0
        for round_no in range(5):
            for i, c in enumerate(clients):
                t0 = time.monotonic()
                c.send(1, ("m%d-%d" % (round_no, i)).encode())
                self.assertEqual(c.frame(), (1, ("echo m%d-%d" % (round_no, i)).encode()))
                worst = max(worst, time.monotonic() - t0)
        self.assertLess(worst, 0.5, "slowest round trip %.3f s" % worst)
        for c in clients:
            c.send(8, b"\x03\xe8")
            self.assertEqual(c.frame()[0], "close")
            c.close()

    def test_all_connections_answer_when_sent_at_once(self):
        process, port = self.launch()
        clients = [Client(port, "/echo") for _ in range(100)]
        for i, c in enumerate(clients):
            c.send(1, b"burst%d" % i)
        for i, c in enumerate(clients):
            self.assertEqual(c.frame(), (1, b"echo burst%d" % i))
            c.close()

    def test_peer_disconnect_wakes_the_parked_handler(self):
        process, port = self.launch()
        a, b = Client(port, "/chat"), Client(port, "/chat")
        self.assertEqual((a.frame(), b.frame()), ((1, b"joined"), (1, b"joined")))
        a.sock.close()                       # no Close frame: the TCP connection just ends
        deadline = time.monotonic() + 3
        answer = None
        while time.monotonic() < deadline:
            b.send(1, b"ping")
            answer = b.frame()
            if answer == (1, b"sent to 0 of 1"):
                break
            time.sleep(0.05)
        self.assertEqual(answer, (1, b"sent to 0 of 1"))
        b.close()

    def test_receive_timeout_is_kept_and_a_message_wins_over_it(self):
        process, port = self.launch()
        t0 = time.monotonic()
        c = Client(port, "/late")
        self.assertEqual(c.frame(), (1, b"timeout"))
        dt = time.monotonic() - t0
        self.assertTrue(0.2 <= dt < 1.5, dt)
        c.close()
        c = Client(port, "/late")
        c.send(1, b"early")
        t0 = time.monotonic()
        self.assertEqual(c.frame(), (1, b"got early"))
        self.assertLess(time.monotonic() - t0, 0.2)
        c.close()

    def test_shutdown_wakes_every_parked_handler(self):
        process, port = self.launch()
        clients = [Client(port, "/echo") for _ in range(40)]
        time.sleep(0.2)
        t0 = time.monotonic()
        process.send_signal(signal.SIGTERM)
        for c in clients:
            self.assertEqual(c.frame(), ("close", 1001))
        process.wait(5)
        self.assertLess(time.monotonic() - t0, 3.0)
        self.assertEqual(process.returncode, 0)

    def test_http_is_served_while_handlers_are_parked(self):
        process, port = self.launch()
        clients = [Client(port, "/echo") for _ in range(20)]
        for _ in range(20):
            s = socket.create_connection(("127.0.0.1", port), timeout=3)
            s.sendall(("GET /hello HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n" % port).encode())
            data = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
            s.close()
            self.assertTrue(data.startswith(b"HTTP/1.1 200") and data.endswith(b"hi"), data)
        for c in clients:
            c.close()


if __name__ == "__main__":
    unittest.main()

"""EV-2: SSE through a hub in the native std.web (web.sse_subscribe, sse_publish, sse_heartbeat, sse_count, sse_close).

The subscriber's connection is handed to the hub and owned by the event loop: no green thread, no callback; many streams at once.  The event bytes are compared with the
Python reference (the same events written by web.event inside a web.sse callback must give identical bytes after the headers).  The hub functions themselves are native-only
(the reference has no counterpart).  Loopback only.
Needs a compiler with the EV-1 runtime (coro.park): set YUMIC.   Run:  cd tests && YUMIC=... PYTHONPATH=.. python3 -m unittest test_native_sse_hub"""
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_native_web_ws import ROOT, COMPILER, start, stop  # noqa: E402
from test_native_events import build  # noqa: E402

CASES = '''[["plain", null, null, null], ["line1\\nline2\\r\\nline3", "note", null, null], ["x", null, "id-7", 1500], ["", "empty", "0", null], [{"a": [1, 2.5, "ü"], "b": null}, "json", "9", 0], ["tail\\n", null, null, null]]'''

REF = '''import std.web as web
let app = web.app()
let cases = ''' + CASES + '''
fn feed(out) {
    for c in cases { web.event(out, c[0], c[1], c[2], c[3]) }
}
web.route(app, "GET", "/ref", fn(req) => web.sse(feed))
web.run(app, 0)
'''

APP = '''import std.web as web
import std.string as string
import std.collections as collections
let app = web.app()
let room = web.hub()
let cases = ''' + CASES + '''
fn num(req, key, fallback) {
    if not collections.contains(req["query"], key) { return fallback }
    return int(req["query"][key][0])
}
web.route(app, "GET", "/sub", fn(req) => web.sse_subscribe(room))
web.route(app, "GET", "/subfirst", fn(req) => web.sse_subscribe(room, "welcome"))
web.route(app, "GET", "/pubcase", fn(req) => web.text(str(web.sse_publish(room, cases[num(req, "i", 0)][0], cases[num(req, "i", 0)][1], cases[num(req, "i", 0)][2], cases[num(req, "i", 0)][3]))))
web.route(app, "GET", "/pub", fn(req) => web.text(str(web.sse_publish(room, req["query"]["d"][0]))))
fn zs(k) {
    var t = "z"
    var i = 0
    while i < k {
        t = t + t
        i = i + 1
    }
    return t
}
web.route(app, "GET", "/big", fn(req) => web.text(str(web.sse_publish(room, zs(num(req, "k", 10))))))
web.route(app, "GET", "/beat", fn(req) => web.text(str(web.sse_heartbeat(room))))
web.route(app, "GET", "/count", fn(req) => web.text(str(web.sse_count(room))))
web.route(app, "GET", "/close", fn(req) => web.text(str(web.sse_close(room))))
fn tried(f) {
    try { f() } catch e { return str(e) }
    return "no error"
}
web.route(app, "GET", "/errors", fn(req) => web.text(string.join("|", [
    tried(fn() => web.sse_publish(1, "x")),
    tried(fn() => web.sse_subscribe("room")),
    tried(fn() => web.sse_subscribe(room, "two\\nlines")),
    tried(fn() => web.sse_publish(room, "x", "bad\\nname")),
    tried(fn() => web.sse_publish(room, "x", null, null, -5)),
    tried(fn() => web.sse_count(null)),
    tried(fn() => web.sse_close(room)),
])))
fn chat(conn) {
    web.ws_join(room, conn)
    while web.ws_open(conn) {
        let m = web.ws_receive(conn)
        if m == null { break }
        web.ws_send(conn, "ws " + m)
    }
}
web.websocket(app, "/ws", chat)
web.run(app, 0)
'''


class Sub:
    """a raw SSE subscriber"""
    def __init__(self, port, path="/sub", method="GET"):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.sock.sendall(("%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAccept: text/event-stream\r\n\r\n" % (method, path, port)).encode())
        self.buf = b""          # what was sent, without the framing
        self.raw = b""          # received and not yet taken apart
        self.chunked = False
        self.last_chunk = False
        while b"\r\n\r\n" not in self.raw and self._receive():
            pass
        self.head, mark, self.raw = self.raw.partition(b"\r\n\r\n")
        self.head += mark
        self.status = int(self.head.split()[1])
        self.chunked = b"\r\ntransfer-encoding: chunked\r\n" in self.head.lower()
        self._take_apart()

    def _receive(self):
        got = self.sock.recv(1 << 20)
        self.raw += got
        return bool(got)

    def _take_apart(self):
        """moves whole chunks from raw to buf; wrong framing is an error"""
        if not self.chunked:
            self.buf += self.raw
            self.raw = b""
            return
        while b"\r\n" in self.raw:
            size, _, rest = self.raw.partition(b"\r\n")
            if not size or size.strip(b"0123456789abcdef"):
                raise AssertionError("bad chunk size %r" % size[:40])
            n = int(size, 16)
            if len(rest) < n + 2:
                return
            if rest[n:n + 2] != b"\r\n" or self.last_chunk:
                raise AssertionError("bad chunk framing")
            self.buf += rest[:n]
            self.raw = rest[n + 2:]
            self.last_chunk = n == 0

    def _more(self):
        alive = self._receive()
        self._take_apart()
        return alive

    def take(self, n, timeout=5):
        end = time.monotonic() + timeout
        self.sock.settimeout(timeout)
        while len(self.buf) < n and time.monotonic() < end:
            try:
                if not self._more():
                    break
            except socket.timeout:
                break
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def rest(self, timeout=5):
        """everything until the server closes the stream; a chunked stream must have ended with its last chunk"""
        self.sock.settimeout(timeout)
        try:
            while self._more():
                pass
        except socket.timeout:
            raise AssertionError("the stream did not end")
        if self.chunked and (not self.last_chunk or self.raw):
            raise AssertionError("the stream was cut")
        data, self.buf = self.buf, b""
        return data

    def events(self, count, timeout=5):
        """the next `count` blocks (separated by a blank line), as bytes"""
        out = []
        end = time.monotonic() + timeout
        while len(out) < count and time.monotonic() < end:
            if b"\n\n" in self.buf:
                block, _, self.buf = self.buf.partition(b"\n\n")
                out.append(block + b"\n\n")
                continue
            self.sock.settimeout(max(0.05, end - time.monotonic()))
            try:
                if not self._more():
                    break
            except socket.timeout:
                break
        return out

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def get(port, path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=5) as r:
        return r.read().decode()


class Sse_Hub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="native_sse_")
        built, cls.exe = build(cls.tmp, "sseapp", APP)
        assert built.returncode == 0, built.stdout + built.stderr
        ref = Path(cls.tmp) / "ref.yus"
        ref.write_text(REF)
        cls.ref_source = ref

    def launch(self):
        process, port = start([str(self.exe)], {"PATH": "/nonexistent"})
        self.addCleanup(stop, process)
        return process, port

    def test_event_bytes_equal_the_reference(self):
        ref, ref_port = start([sys.executable, str(ROOT / "yumiscript.py"), "run", str(self.ref_source)], dict(os.environ))
        self.addCleanup(stop, ref)
        r = Sub(ref_port, "/ref")
        expected = r.rest()
        self.assertEqual(r.status, 200)
        process, port = self.launch()
        s = Sub(port)
        self.assertEqual(s.status, 200)
        self.assertIn(b"text/event-stream", s.head)
        self.assertIn(b"no-cache", s.head)
        for i in range(6):
            self.assertEqual(get(port, "/pubcase?i=%d" % i), "1")
        got = b"".join(s.events(6))
        self.assertEqual(got, expected)
        s.close()

    def test_many_subscribers_each_get_every_event_in_order(self):
        process, port = self.launch()
        subs = [Sub(port) for _ in range(150)]
        self.assertEqual(get(port, "/count"), "150")
        for k in range(3):
            self.assertEqual(get(port, "/pub?d=m%d" % k), "150")
        for s in subs:
            self.assertEqual(s.events(3), [b"data: m0\n\n", b"data: m1\n\n", b"data: m2\n\n"])
            s.close()

    def test_a_closed_subscriber_is_forgotten(self):
        process, port = self.launch()
        a, b = Sub(port), Sub(port)
        self.assertEqual(get(port, "/pub?d=1"), "2")
        a.close()
        time.sleep(0.3)
        self.assertEqual(get(port, "/count"), "1")
        self.assertEqual(get(port, "/pub?d=2"), "1")
        self.assertEqual(b.events(2), [b"data: 1\n\n", b"data: 2\n\n"])
        b.close()

    def test_a_subscriber_that_never_reads_does_not_hold_back_the_others(self):
        process, port = self.launch()
        lazy = Sub(port)
        reader = Sub(port)
        total = 0
        t0 = time.monotonic()
        for _ in range(60):
            get(port, "/big?k=17")        # 7.8 MB in all: more than a socket buffer and the 1 MiB output limit of the loop
            total += 1
            self.assertEqual(len(reader.take(131072 + len("data: \n\n"))), 131072 + len("data: \n\n"))
        self.assertLess(time.monotonic() - t0, 20)
        self.assertEqual(total, 60)
        self.assertEqual(get(port, "/count"), "1")      # the lazy one was dropped
        lazy.close()
        reader.close()

    def test_greeting_heartbeat_head_request_and_close(self):
        process, port = self.launch()
        s = Sub(port, "/subfirst")
        self.assertEqual(s.events(1), [b": welcome\n\n"])
        self.assertEqual(get(port, "/beat"), "1")
        self.assertEqual(s.events(1), [b": ping\n\n"])
        head = Sub(port, "/sub", method="HEAD")           # a HEAD request is answered and not registered
        head.close()
        time.sleep(0.2)
        self.assertEqual(get(port, "/count"), "1")
        self.assertEqual(get(port, "/close"), "1")
        self.assertEqual(s.rest(), b"")                   # the stream ended
        self.assertEqual(get(port, "/count"), "0")
        self.assertEqual(get(port, "/pub?d=late"), "0")

    def test_argument_errors_are_named(self):
        process, port = self.launch()
        parts = get(port, "/errors").split("|")
        self.assertEqual(len(parts), 7)
        self.assertIn("expected a hub", parts[0])
        self.assertIn("expected a hub", parts[1])
        self.assertIn("first must be one line of text", parts[2])
        self.assertIn("cannot contain line breaks", parts[3])
        self.assertIn("retry must be milliseconds", parts[4])
        self.assertIn("expected a hub", parts[5])
        self.assertEqual(parts[6], "no error")

    def test_server_stop_ends_every_stream(self):
        process, port = self.launch()
        subs = [Sub(port) for _ in range(30)]
        time.sleep(0.2)
        t0 = time.monotonic()
        process.send_signal(signal.SIGTERM)
        for s in subs:
            self.assertEqual(s.rest(), b"")
        process.wait(5)
        self.assertLess(time.monotonic() - t0, 3.0)
        self.assertEqual(process.returncode, 0)

    def test_sse_and_websocket_share_a_server_and_a_hub(self):
        from test_native_web_ws import Client
        process, port = self.launch()
        s = Sub(port)
        w = Client(port, "/ws")
        w.send(1, b"hi")
        self.assertEqual(w.frame(), (1, b"ws hi"))
        self.assertEqual(get(port, "/pub?d=both"), "1")
        self.assertEqual(s.events(1), [b"data: both\n\n"])
        w.close()
        s.close()


if __name__ == "__main__":
    unittest.main()

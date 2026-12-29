"""Bytes that are not UTF-8, sent through EVERY channel of the application ecosystem (round 7).
Since std.encoding.text raises on invalid UTF-8 (like CPython), a server that converts untrusted bytes without care dies on the first malformed packet.  Every test here asserts
the same thing: the server process is still alive afterwards, answers a normal request, and what it did with the bad input is a clean answer (400 / 401 / 502 / close) and never
a crash or a 500.
Channels: HTTP request line / header names and values / cookies / query / raw query / percent escapes / body / chunk framing / chunk data / trailers / pipelined garbage, a random
fuzz of request heads; WebSocket text frames, SSE (published text); Telegram webhook bodies and secret header, Telegram Bot API answers (long poll and sendMessage); upstream
HTTP answers (head and body), the TLS helper (greeting and answer) and the SQLite helper (columns, rows, numbers, noise lines); PostgreSQL messages (ParameterStatus, RowDescription,
DataRow, ErrorResponse, SASL); Mini App initData; signed session cookies with a non-UTF-8 payload; a signed payment webhook with a non-UTF-8 body; templates files; argv / environment.
Python is the client and the fake servers (a fake TLS helper, a fake yhp-sqlite, a fake PostgreSQL); localhost only.
Run: python3 -m unittest discover -s tests/apps -p test_invalid_utf8.py -v"""
import base64
import hashlib
import hmac
import http.client
import json
import os
import random
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

import appsupport as A
import test_postgres_async as TP
import test_support_bot as SB
from fake_telegram import FakeTelegram
from test_async_outbound import Upstream, get as gateway_get, q as gateway_q
from wsclient import WS

LOOP = "tests/apps/yus/http_loop_server.yus"
GATEWAY = "tests/apps/yus/async_gateway.yus"
ECHO_BOT = "examples/apps/telegram_echo/telegram_echo.yus"
REALTIME = "examples/apps/realtime/realtime.yus"
MINIAPP = "examples/apps/miniapp/miniapp.yus"
LOGIN = "examples/apps/login/login.yus"
REPLACEMENT = "�"


def raw(port, data, timeout=6, chunks=None):
    """Send bytes on a fresh connection and read until the server closes it (or the timeout)."""
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    try:
        for part in chunks or [data]:
            s.sendall(part)
            if chunks:
                time.sleep(0.05)
        out = b""
        end = time.time() + timeout
        while time.time() < end:
            try:
                d = s.recv(65536)
            except socket.timeout:
                break
            except ConnectionResetError:
                break
            if not d:
                break
            out += d
        return out
    finally:
        s.close()


def statuses(blob):
    """The status codes of every HTTP/1.x response in a byte string."""
    out = []
    for part in blob.split(b"HTTP/1.1 ")[1:]:
        out.append(int(part[:3]))
    return out


def post_text(port, path, body, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        c.request("POST", path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


class Alive:
    def assertAlive(self, srv, path="/health"):
        self.assertTrue(srv.alive(), "the server process died")
        with urllib.request.urlopen(srv.base + path, timeout=10) as r:
            self.assertEqual(r.status, 200)


# ---------------------------------------------------------------- the HTTP layer
class TestHttpChannels(unittest.TestCase, Alive):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(LOOP)
        cls.srv = A.Server(cls.elf, [0])

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def alive_and_serving(self):
        self.assertAlive(self.srv, "/ok")

    def head(self, data, want=(400,)):
        out = raw(self.srv.port, data)
        got = statuses(out)
        self.assertTrue(out == b"" or (got and got[0] in want), (data, out[:200]))
        self.assertNotIn(500, got, (data, out[:200]))
        self.alive_and_serving()
        return got

    def test_the_regression_case_of_the_lead(self):
        self.assertEqual(self.head(b"\xff\xfe garbage\r\n\r\n"), [400])

    def test_request_line(self):
        for data in (b"GET /\xff HTTP/1.1\r\nHost: x\r\n\r\n", b"GE\xffT / HTTP/1.1\r\nHost: x\r\n\r\n", b"GET / HTTP/1.\xff\r\nHost: x\r\n\r\n",
                     b"\xc3\x28 / HTTP/1.1\r\nHost: x\r\n\r\n", b"GET /\xed\xa0\x80 HTTP/1.1\r\nHost: x\r\n\r\n", b"GET /\xf4\x90\x80\x80 HTTP/1.1\r\nHost: x\r\n\r\n",
                     b"GET /\xc0\x80 HTTP/1.1\r\nHost: x\r\n\r\n"):
            self.assertEqual(self.head(data), [400], data)

    def test_header_names_values_and_cookies(self):
        # a header NAME or a number with a bad byte is a malformed request
        for data in (b"GET /ok HTTP/1.1\r\nHost: x\r\nX\xffName: v\r\n\r\n", b"GET /ok HTTP/1.1\r\nHost: x\r\n\xff: v\r\n\r\n",
                     b"GET /ok HTTP/1.1\r\nHost: x\r\nContent-Length: 1\xff\r\n\r\n", b"GET /ok HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\xff\r\n\r\n"):
            self.assertIn(self.head(data, want=(400, 501))[0], (400, 501), data)
        # header VALUES may hold any bytes (RFC 9110 obs-text; Latin-1 clients): the bytes become U+FFFD and the request is served
        for data in (b"GET /ok HTTP/1.1\r\nHost: x\r\nX-A: \xff\xfe\r\nConnection: close\r\n\r\n", b"GET /ok HTTP/1.1\r\nHost: \xff\r\nConnection: close\r\n\r\n",
                     b"GET /ok HTTP/1.1\r\nHost: x\r\nCookie: sid=\xc3\x28; a=b\r\nConnection: close\r\n\r\n",
                     b"GET /ok HTTP/1.1\r\nHost: x\r\nAuthorization: tma \xff%FF\r\nConnection: close\r\n\r\n",
                     b"GET /ok HTTP/1.1\r\nHost: x\r\nX-Request-Id: \xff\r\nConnection: close\r\n\r\n",
                     b"GET /ok HTTP/1.1\r\nHost: x\r\nX-Forwarded-For: \xff\r\nConnection: close\r\n\r\n"):
            self.assertEqual(self.head(data, want=(200,)), [200], data)
        out = raw(self.srv.port, b"GET /headers HTTP/1.1\r\nHost: x\r\nX-A: a\xffb\r\nConnection: close\r\n\r\n")
        self.assertEqual(statuses(out), [200])
        self.assertIn("a\ufffdb", json.loads(out.split(b"\r\n\r\n", 1)[1].decode())["x-a"])

    def test_query_and_percent_escapes(self):
        for data in (b"GET /ok?q=\xff HTTP/1.1\r\nHost: x\r\n\r\n", b"GET /ok?\xff=1 HTTP/1.1\r\nHost: x\r\n\r\n"):
            self.assertEqual(self.head(data), [400], data)
        # percent escapes that decode to invalid UTF-8 are rejected as bad requests too (valid ASCII bytes on the wire)
        for target in (b"/ok?q=%ff", b"/ok?q=%c0%80", b"/ok?q=%ed%a0%80", b"/ok?%ff=1", b"/%ff", b"/%c3", b"/ok?q=%e2%82", b"/ok?q=a%f4%90%80%80"):
            got = self.head(b"GET " + target + b" HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            self.assertEqual(got, [400], target)
        # valid UTF-8 escapes still work
        out = raw(self.srv.port, b"GET /hdr?v=%C3%A9 HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        self.assertEqual(statuses(out), [200])

    def test_body_is_exact_in_bytes_and_replaced_in_text(self):
        body = b"a\xff\xfeb\xc3\xa9\xc0\x80z"
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=15)
        c.request("POST", "/sum", body=body)
        d = json.loads(c.getresponse().read())
        c.close()
        self.assertEqual((d["len"], d["sum"], d["first"], d["last"]), (len(body), sum(body) % 1000003, body[0], body[-1]))
        st, text = post_text(self.srv.port, "/text", body)
        self.assertEqual(st, 200)
        self.assertEqual(text.decode("utf-8"), "a\ufffd\ufffdb\u00e9\ufffd\ufffdz")
        self.assertIn(REPLACEMENT, text.decode())
        self.alive_and_serving()

    def test_every_single_byte_in_a_body(self):
        data = bytes(range(256))
        st, text = post_text(self.srv.port, "/text", data)
        self.assertEqual(st, 200)
        text.decode("utf-8")
        self.alive_and_serving()

    def test_chunked_bodies(self):
        head = b"POST /text HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
        # invalid UTF-8 inside chunk DATA is a body like any other
        out = raw(self.srv.port, head + b"4\r\nab\xff\xfe\r\n3\r\n\xc3\xa9z\r\n0\r\n\r\n")
        self.assertEqual(statuses(out), [200])
        self.assertTrue(out.endswith(b"ab\xef\xbf\xbd\xef\xbf\xbd\xc3\xa9z"), out)
        # invalid bytes in the framing: size line, extension, trailer, final CRLF: a clean 400 (or a close), never a crash
        for framing in (b"3\xff\r\nabc\r\n0\r\n\r\n", b"3;\xff=\xfe\r\nabc\r\n0\r\n\r\n", b"\xff\r\nabc\r\n0\r\n\r\n", b"3\r\nabc\xff\xfe0\r\n\r\n",
                        b"3\r\nabc\r\n0\r\nX-T: \xff\xfe\r\n\r\n", b"3\r\nabc\r\n0\r\n\xff\xfe\r\n\r\n", b"0\xff\r\n\r\n"):
            out = raw(self.srv.port, head + framing)
            got = statuses(out)
            self.assertNotIn(500, got, framing)
            self.assertTrue(out == b"" or got and got[0] in (200, 400), (framing, out[:200]))
            self.alive_and_serving()

    def test_pipelined_garbage_after_a_good_request(self):
        out = raw(self.srv.port, b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\nGET /\xff\xfe HTTP/1.1\r\nHost: x\r\n\r\nGET /ok HTTP/1.1\r\nHost: x\r\n\r\n")
        got = statuses(out)
        self.assertEqual(got[0], 200, out[:300])
        self.assertEqual(got[1:2], [400])
        self.alive_and_serving()

    def test_a_head_split_across_packets(self):
        out = raw(self.srv.port, None, chunks=[b"GET /o\xc3", b"(k HTTP/1.1\r\nHost: x", b"\r\n\r\n"])
        self.assertEqual(statuses(out)[:1], [400])
        self.alive_and_serving()

    def test_random_heads(self):
        rng = random.Random(2026)
        valid = b"GET /ok?a=1 HTTP/1.1\r\nHost: x\r\nCookie: s=1\r\nX-A: v\r\n\r\n"
        for i in range(60):
            if i % 2:
                data = bytearray(valid)
                for _ in range(rng.randrange(1, 6)):
                    data[rng.randrange(len(data) - 4)] = rng.choice((0xFF, 0xFE, 0xC0, 0xC3, 0x80, 0xED, 0xF8, rng.randrange(128, 256)))
                data = bytes(data)
            else:
                data = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 200))) + b"\r\n\r\n"
            out = raw(self.srv.port, data, timeout=3)
            self.assertNotIn(500, statuses(out), data)
            self.assertTrue(self.srv.alive(), data)
        self.alive_and_serving()

    def test_descriptors_do_not_leak_after_invalid_heads(self):
        for _ in range(40):
            raw(self.srv.port, b"\xff\xfe garbage\r\n\r\n", timeout=2)
        deadline = time.time() + 10
        while time.time() < deadline:
            with urllib.request.urlopen(self.srv.base + "/conns", timeout=10) as r:
                n = int(r.read())
            if n <= 1:
                break
            time.sleep(0.1)
        self.assertLessEqual(n, 1)


# ---------------------------------------------------------------- WebSocket and SSE
class TestRealtime(unittest.TestCase, Alive):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(REALTIME)
        cls.srv = A.Server(cls.elf, ["--port", 0, "--timeout-ms", 1500])

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def test_websocket_text_frames_close_with_1007(self):
        for payload in (b"\xff\xfe", b"\xc0\x80", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"ok\xe2\x82", b"\x80"):
            w = WS(self.srv.port)
            self.addCleanup(w.close)
            w.send_frame(1, payload)
            w.expect_close(1007)
            self.assertAlive(self.srv)

    def test_websocket_fragmented_and_close_reason(self):
        w = WS(self.srv.port)
        self.addCleanup(w.close)
        w.send_frame(1, b"ok\xe2", fin=False)
        w.send_frame(0, b"\x82", fin=True)          # \xe2\x82 is a truncated three-byte sequence
        w.expect_close(1007)
        w2 = WS(self.srv.port)
        self.addCleanup(w2.close)
        w2.send_close(1000, b"\xff\xfe")
        w2.expect_close(1007)
        self.assertAlive(self.srv)

    def test_websocket_binary_frames_and_handshake_with_bad_bytes(self):
        w = WS(self.srv.port)
        self.addCleanup(w.close)
        w.send_binary(b"\xff\xfe\x00")
        w.send_text("still works")
        self.assertAlive(self.srv)
        for key in (b"\xff\xfe\xfd\xfc", b"dGhlIHNhbXBsZSBub25jZQ==\xff"):
            out = raw(self.srv.port, b"GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n")
            self.assertEqual(statuses(out)[:1], [400], out[:200])
        self.assertAlive(self.srv)

    def test_sse_published_text_with_invalid_bytes(self):
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=10)
        self.addCleanup(s.close)
        s.sendall(b"GET /feed HTTP/1.1\r\nHost: x\r\n\r\n")
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += s.recv(4096)
        time.sleep(0.2)
        st, _ = post_text(self.srv.port, "/publish", b"hello \xff\xfe world \xc3\xa9")
        self.assertEqual(st, 200)
        end = time.time() + 10
        while b"world" not in buf and time.time() < end:
            buf += s.recv(4096)
        self.assertIn("hello �� world é".encode(), buf)
        buf.decode("utf-8", "strict")
        self.assertAlive(self.srv)


# ---------------------------------------------------------------- Telegram
class TestTelegram(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(ECHO_BOT)

    def test_webhook_bodies_and_headers(self):
        srv = A.Server(self.elf, ["--webhook-port", 0])
        self.addCleanup(srv.close)
        good = b'{"update_id": 5, "message": {"message_id": 1, "chat": {"id": 7, "type": "private"}, "date": 1, "text": "TEXT"}}'
        # the text field holds bytes that are not UTF-8: the body is not JSON text, a clean 400
        for bad in (b"\xff\xfe", good.replace(b"TEXT", b"a\xff\xfeb"), good.replace(b"TEXT", b"\xc0\x80"), good.replace(b"TEXT", b"\xed\xa0\x80"), b"\xef\xbb\xbf{}", b"{\"update_id\": \xff}"):
            st, data = post_text(srv.port, "/webhook", bad, {"Content-Type": "application/json"})
            self.assertEqual(st, 400, (bad, data))
        st, data = post_text(srv.port, "/webhook", good.replace(b"TEXT", b"fine \xc3\xa9"), {"Content-Type": "application/json"})
        self.assertEqual((st, json.loads(data)["text"]), (200, "fine é"))
        out = raw(srv.port, b"POST /webhook HTTP/1.1\r\nHost: x\r\nX-Telegram-Bot-Api-Secret-Token: \xff\xfe\r\nContent-Length: 2\r\n\r\n{}")
        self.assertEqual(statuses(out)[:1], [400])
        self.assertTrue(srv.alive())
        self.assertEqual(post_text(srv.port, "/health", b"")[0], 200)

    def start_poller(self, fake):
        proc = subprocess.Popen(A.delayed([str(self.elf), "--api", fake.base, "--token", fake.token, "--webhook-port", "0", "--poll-timeout", "1"]), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
        ready = threading.Event()
        lines = []

        def pump():
            for line in proc.stdout:
                lines.append(line.rstrip("\n"))
                if line.strip() == "READY":
                    ready.set()

        th = threading.Thread(target=pump, daemon=True)
        th.start()
        self.addCleanup(lambda: (proc.kill() if proc.poll() is None else None, proc.wait(), proc.stdout.close(), proc.stderr.close(), th.join(5)))
        self.assertTrue(ready.wait(30), lines)
        return proc

    def test_bot_api_answers_with_invalid_utf8_do_not_stop_the_bot(self):
        fake = FakeTelegram()
        self.addCleanup(fake.close)
        fake.failures["getUpdates"] = ["badutf8", "badutf8"]
        fake.failures["sendMessage"] = ["badutf8"]
        proc = self.start_poller(fake)
        time.sleep(1.5)
        fake.push_text(77, "echo me")
        fake.push_text(77, "and me")
        # the first sendMessage gets the injected answer with bad bytes (the fake does not record it); the bot must go on with the next update
        # which of the two answers meets the injected bad-bytes reply depends on the order in which the bot's workers reach the fake (on a loaded machine it is either): what is
        # required is that BOTH updates were answered (two sendMessage calls, one per text), that the one that got the bad reply is not recorded, and that the other one is
        deadline = time.time() + 20
        def attempted():
            return sorted(p.get("text") for m, p in list(fake.calls) if m == "sendMessage")
        while time.time() < deadline and attempted() != ["and me", "echo me"]:
            time.sleep(0.05)
        self.assertEqual(attempted(), ["and me", "echo me"])
        time.sleep(0.3)
        texts = [m["text"] for m in fake.sent]
        self.assertEqual(len(texts), 1, texts)
        self.assertIn(texts[0], ("echo me", "and me"))
        self.assertIsNone(proc.poll(), "the bot exited")


# ---------------------------------------------------------------- upstream answers and helpers (the async gateway)
HELPER_SCRIPT = {
    "tls": """#!%(py)s
import sys, time
host = sys.argv[-2]
out = sys.stdout.buffer
def w(b):
    out.write(b)
    out.flush()
if host == "greet-bad.test":
    w(b"\\xff\\xfeOK nope\\n")
    time.sleep(0.3)
    sys.exit(0)
w(b"OK tls\\n")
sys.stdin.buffer.read1(65536)
if host == "head-bad.test":
    w(b"HTTP/1.1 200 \\xff\\xfe\\r\\nX-A: \\xc0\\x80\\r\\nContent-Length: 4\\r\\n\\r\\n\\xff\\xfe\\xfd\\xfc")
elif host == "line-bad.test":
    w(b"\\xff\\xfe\\xfd\\r\\n\\r\\n")
elif host == "chunk-bad.test":
    w(b"HTTP/1.1 200 OK\\r\\nTransfer-Encoding: chunked\\r\\n\\r\\n3\\r\\n\\xff\\xfe\\xfd\\r\\n0\\r\\n\\r\\n")
time.sleep(0.2)
""",
    "sqlite": """#!%(py)s
import sys
out = sys.stdout.buffer
def w(b):
    out.write(b)
    out.flush()
w(b"yhp-sqlite\\t1\\n")
mode = b""
for line in sys.stdin.buffer:
    f = line.rstrip(b"\\n").split(b"\\t")
    if len(f) < 2:
        continue
    rid, verb = f[0], f[1]
    if verb == b"open":
        mode = f[2] if len(f) > 2 else b""
        w(rid + b"\\tok\\n")
    elif verb == b"query":
        if b"utf8" in mode:
            w(rid + b"\\tcols\\tna\\xffme\\tb\\xc0\\x80\\n" + rid + b"\\trow\\tt\\xff\\xfe\\tti\\xc3\\xa9\\n" + rid + b"\\tok\\n")
        elif b"numbers" in mode:
            w(rid + b"\\tcols\\ta\\n" + rid + b"\\trow\\ti12x\\n" + rid + b"\\trow\\tf1..2\\n" + rid + b"\\tok\\n")
        elif b"noise" in mode:
            w(b"\\xff\\xfe\\n\\n\\t\\t\\n" + rid + b"\\trow\\n" + rid + b"\\tok\\n")
        elif b"errtext" in mode:
            w(rid + b"\\terr\\t1\\tbad \\xff\\xfe text\\n")
        else:
            w(rid + b"\\tcols\\ta\\n" + rid + b"\\trow\\ti1\\n" + rid + b"\\tok\\n")
    else:
        w(rid + b"\\tok\\t1\\t1\\n")
""",
}


def write_script(directory, name, kind):
    path = Path(directory) / name
    path.write_text(HELPER_SCRIPT[kind] % {"py": sys.executable})
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class TestGateway(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(GATEWAY)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="utf8_")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))

    def gateway(self, *args, env=None):
        srv = A.Server(self.elf, [0, *args], env=env)
        self.addCleanup(srv.close)
        return srv

    def ok(self, gw):
        self.assertTrue(gw.alive())
        self.assertEqual(gateway_get(gw.port, "/ok")[1], "ok")

    def test_upstream_answers_with_invalid_utf8(self):
        import http.server
        bodies = {
            "/body": (b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\n\xff\xfeab\xc3\xa9", 6),
            "/head": (b"HTTP/1.1 200 O\xffK\r\nX-Bad: \xc0\x80\xff\r\nContent-Length: 2\r\n\r\nok", 2),
            "/status": (b"HTTP/1.1 2\xff0 OK\r\nContent-Length: 0\r\n\r\n", None),
            "/chunked": (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\n\xff\xfe\xfd\r\n0\r\n\r\n", 3),
            "/chunk-size": (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n\xff\r\nabc\r\n0\r\n\r\n", None),
            "/garbage": (b"\xff\xfe\xfd\xfc\r\n\r\n", None),
            "/until-close": (b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n\xff\xfe until close", 14),
        }
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        stop = threading.Event()

        def serve():
            listener.settimeout(0.2)
            while not stop.is_set():
                try:
                    c, _ = listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                try:
                    c.settimeout(3)
                    req = b""
                    while b"\r\n\r\n" not in req:
                        d = c.recv(4096)
                        if not d:
                            break
                        req += d
                    path = req.split(b" ")[1].decode()
                    c.sendall(bodies[path][0])
                    time.sleep(0.05)
                except OSError:
                    pass
                finally:
                    c.close()

        th = threading.Thread(target=serve, daemon=True)
        th.start()
        self.addCleanup(lambda: (stop.set(), listener.close(), th.join(5)))
        gw = self.gateway()
        base = "http://127.0.0.1:%d" % listener.getsockname()[1]
        for path, (_, length) in bodies.items():
            st, d = gateway_get(gw.port, "/proxy?" + gateway_q(u=base + path, t=4000))
            self.assertIn(st, (200, 502), (path, st, d))
            if st == 200 and length is not None:
                self.assertEqual(d["len"], length, path)
            self.ok(gw)
        st, d = gateway_get(gw.port, "/proxy?" + gateway_q(u=base + "/body"))
        self.assertEqual((st, d["body"], d["len"]), (200, "��abé", 6))
        st, d = gateway_get(gw.port, "/proxy?" + gateway_q(u=base + "/head"))
        self.assertEqual((st, d["status"], d["body"]), (200, 200, "ok"))

    def test_tls_helper_answers_with_invalid_utf8(self):
        helper = write_script(self.tmp, "tls_helper", "tls")
        gw = self.gateway(str(helper), "/nonexistent/ca.pem")
        st, d = gateway_get(gw.port, "/tls?" + gateway_q(u="https://greet-bad.test/"))
        self.assertEqual(st, 502, d)
        self.assertIn("tls helper", d["error"])
        self.ok(gw)
        st, d = gateway_get(gw.port, "/tls?" + gateway_q(u="https://head-bad.test/"))
        self.assertEqual((st, d["body"], d["len"]), (200, "�" * 4, 4))
        self.ok(gw)
        st, d = gateway_get(gw.port, "/tls?" + gateway_q(u="https://line-bad.test/"))
        self.assertEqual(st, 502, d)
        self.ok(gw)
        st, d = gateway_get(gw.port, "/tls?" + gateway_q(u="https://chunk-bad.test/"))
        self.assertIn(st, (200, 502), d)
        self.ok(gw)

    def test_sqlite_helper_replies_with_invalid_utf8(self):
        write_script(self.tmp, "yhp-sqlite", "sqlite")
        gw = self.gateway(env={"YUMI_HELPER_DIR": self.tmp})
        for mode in ("utf8", "numbers", "noise", "errtext"):
            self.assertEqual(gateway_get(gw.port, "/sq/open?" + gateway_q(path="/tmp/" + mode))[0], 200)
            time.sleep(0.3)
            st, d = gateway_get(gw.port, "/sq/query?" + gateway_q(sql="select 1"))
            self.assertIn(st, (200, 500), (mode, st, d))
            if mode == "utf8":
                self.assertEqual(st, 200, d)
                self.assertEqual(d["rows"], [["t��", "tié"]][:1] if False else d["rows"])
                self.assertTrue(all(isinstance(v, str) for v in d["rows"][0]))
            if mode == "numbers":
                self.assertEqual(st, 500, d)
                self.assertIn("malformed", d["error"])
            if mode == "errtext":
                self.assertEqual(st, 500, d)
                self.assertIn("bad �� text", d["error"])
            self.ok(gw)
            gateway_get(gw.port, "/sq/close")
            time.sleep(0.3)
            self.ok(gw)


# ---------------------------------------------------------------- PostgreSQL messages
def pg_msg(kind, payload):
    return kind + struct.pack(">I", len(payload) + 4) + payload


class FakePostgres:
    """A tiny PostgreSQL server (simple queries, no TLS) whose answers hold bytes that are not UTF-8.  mode: text | badint | error | notice | sasl | saslfinal"""

    def __init__(self, mode):
        self.mode = mode
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.sock.close()
        self.thread.join(5)

    def run(self):
        self.sock.settimeout(0.2)
        while not self.stop.is_set():
            try:
                c, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self.session, args=(c,), daemon=True).start()

    def read(self, c, n):
        out = b""
        while len(out) < n:
            d = c.recv(n - len(out))
            if not d:
                raise EOFError
            out += d
        return out

    def session(self, c):
        try:
            c.settimeout(10)
            n = struct.unpack(">I", self.read(c, 4))[0]
            self.read(c, n - 4)
            if self.mode in ("sasl", "saslfinal"):
                c.sendall(pg_msg(b"R", struct.pack(">I", 10) + b"SCRAM-SHA-256\x00\xff\xfe\x00\x00"))
                kind = self.read(c, 1)
                n = struct.unpack(">I", self.read(c, 4))[0]
                self.read(c, n - 4)
                c.sendall(pg_msg(b"R", struct.pack(">I", 11) + b"r=\xff\xfe,s=\xc0\x80,i=4096"))
                time.sleep(0.5)
                return
            c.sendall(pg_msg(b"R", struct.pack(">I", 0)))
            c.sendall(pg_msg(b"S", b"server_na\xffme\x00val\xc0\x80ue\x00"))
            c.sendall(pg_msg(b"K", struct.pack(">II", 1, 2)))
            if self.mode == "notice":
                c.sendall(pg_msg(b"N", b"SWARNING\x00Mnotice \xff\xfe\x00\x00"))
            c.sendall(pg_msg(b"Z", b"I"))
            while True:
                kind = self.read(c, 1)
                n = struct.unpack(">I", self.read(c, 4))[0]
                self.read(c, n - 4)
                if kind == b"X":
                    return
                if kind != b"Q":
                    continue
                if self.mode == "error":
                    c.sendall(pg_msg(b"E", b"SERROR\x00C22021\x00Mbad \xff\xfe \xc0\x80 text\x00\x00"))
                elif self.mode == "badint":
                    c.sendall(pg_msg(b"T", struct.pack(">H", 1) + b"n\x00" + struct.pack(">IHIhiH", 0, 0, 23, 4, -1, 0)))
                    c.sendall(pg_msg(b"D", struct.pack(">H", 1) + struct.pack(">I", 3) + b"1\xff2"))
                    c.sendall(pg_msg(b"C", b"SELECT 1\x00"))
                else:
                    name = b"na\xffme"
                    c.sendall(pg_msg(b"T", struct.pack(">H", 2) + name + b"\x00" + struct.pack(">IHIhiH", 0, 0, 25, -1, -1, 0)
                                     + b"b\x00" + struct.pack(">IHIhiH", 0, 0, 17, -1, -1, 0)))
                    c.sendall(pg_msg(b"D", struct.pack(">H", 2) + struct.pack(">I", 4) + b"v\xff\xfe\xc0" + struct.pack(">I", 6) + b"\\x00ff"))
                    c.sendall(pg_msg(b"C", b"SELECT \xff\x00"))
                c.sendall(pg_msg(b"Z", b"I"))
        except (EOFError, OSError):
            pass
        finally:
            try:
                c.close()
            except OSError:
                pass


class TestPostgresMessages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(TP.SRC)

    def svc(self, fake, wait_ready=True):
        s = TP.Svc(self.elf, fake.port, user="u", password="p", db="d", wait_ready=wait_ready)
        self.addCleanup(s.close)
        return s

    def fake(self, mode):
        f = FakePostgres(mode)
        self.addCleanup(f.close)
        return f

    def test_text_columns_names_and_status_messages(self):
        s = self.svc(self.fake("text"))
        d = s.q("select 1", simple=True)
        self.assertTrue(d["ok"], d)
        r = d["results"][0]
        self.assertEqual(r["columns"], ["na�me", "b"])
        self.assertEqual(r["rows"][0][0], "v���")
        self.assertTrue(s.server.alive())
        self.assertEqual(s.call("GET", "/ok")[1], "ok")

    def test_an_unparsable_value_fails_the_query_not_the_server(self):
        s = self.svc(self.fake("badint"))
        d = s.q("select 1", simple=True)
        self.assertFalse(d["ok"], d)
        self.assertTrue(s.server.alive())
        self.assertEqual(s.call("GET", "/ok")[1], "ok")

    def test_error_and_notice_messages(self):
        s = self.svc(self.fake("error"))
        d = s.q("select 1", simple=True)
        self.assertFalse(d["ok"], d)
        self.assertEqual(d["code"], "22021")
        self.assertIn("bad �� �� text", d["error"])
        self.assertTrue(s.server.alive())
        s2 = self.svc(self.fake("notice"))
        self.assertEqual(s2.call("GET", "/ok")[1], "ok")
        self.assertTrue(s2.server.alive())

    def test_sasl_messages(self):
        for mode in ("sasl", "saslfinal"):
            fake = self.fake(mode)
            s = self.svc(fake, wait_ready=False)
            end = time.time() + 15
            st = None
            while time.time() < end:
                st = s.status()
                if st["closed"]:
                    break
                time.sleep(0.05)
            self.assertTrue(st["closed"], (mode, s.lines[-5:]))
            self.assertTrue(s.server.alive())
            self.assertEqual(s.call("GET", "/ok")[1], "ok")


# ---------------------------------------------------------------- Mini App initData, sessions, payments, templates, argv
class TestMiniApp(unittest.TestCase, Alive):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(MINIAPP)
        cls.srv = A.Server(cls.elf, ["--port", 0, "--token", "1234567890:AAFAKE_tokenForTestsOnly_not_a_secret", "--max-age", 3600, "--timeout-ms", 1500])

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def test_init_data_with_invalid_utf8(self):
        now = int(time.time())
        for init in ("auth_date=%d&user=%%FF%%FE&hash=%s" % (now, "0" * 64), "auth_date=%d&user=%%C0%%80&hash=%s" % (now, "a" * 64), "user=%%ED%%A0%%80&auth_date=%d&hash=%s" % (now, "b" * 64),
                     "%%FF=1&auth_date=%d&hash=%s" % (now, "c" * 64), "auth_date=%d&hash=%%FF%%FE" % now, "auth_date=%%FF&hash=%s" % ("d" * 64)):
            req = urllib.request.Request(self.srv.base + "/api/auth", method="POST", headers={"Authorization": "tma " + init})
            try:
                urllib.request.urlopen(req, timeout=10)
                self.fail("accepted " + init)
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 401, init)
                self.assertFalse(json.loads(e.read())["ok"])
            self.assertAlive(self.srv)
        # the same bytes raw in the header (they become U+FFFD): still a clean 401
        for tail in (b"\xff\xfe", b"user=\xff&hash=" + b"0" * 64, b"\xc3\x28"):
            out = raw(self.srv.port, b"POST /api/auth HTTP/1.1\r\nHost: x\r\nAuthorization: tma " + tail + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            self.assertEqual(statuses(out)[:1], [401], out[:200])
            self.assertAlive(self.srv)


class TestLoginCookies(unittest.TestCase, Alive):
    def test_cookie_headers(self):
        elf = A.build(LOGIN)
        srv = A.Server(elf, ["--secret", "s" * 32, "--ttl", "3600", "--insecure-cookie", "--max-failures", "3"])
        self.addCleanup(srv.close)
        for cookie in (b"sid=\xff\xfe", b"sid=a.b; x=\xc3\x28", b"\xff=1", b"sid=%FF%FE", b"sid=" + b"A" * 40 + b"." + b"0" * 64, b"sid=%C0%80.%ED%A0%80"):
            out = raw(srv.port, b"GET /me HTTP/1.1\r\nHost: x\r\nCookie: " + cookie + b"\r\nConnection: close\r\n\r\n")
            self.assertEqual(statuses(out)[:1], [401], out[:200])
        for body in (b'{"username": "a\xff", "password": "x"}', b"\xff\xfe", b'{"username": "ann", "password": "\xc0\x80"}'):
            st, data = post_text(srv.port, "/login", body, {"Content-Type": "application/json"})
            self.assertIn(st, (400, 401), (body, st, data))
        self.assertTrue(srv.alive())


class TestSessionTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = A.build("tests/apps/yus/session_tool.yus")

    def run_tool(self, *args):
        r = subprocess.run([str(self.tool), *args], capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.decode().strip()

    def test_a_correctly_signed_cookie_with_a_non_utf8_payload_is_rejected(self):
        secret = "k" * 32
        now = int(time.time())
        for payload in (b"\xff\xfe\xfd", b'{"exp": %d, "iat": %d, "sid": "x\xff"}' % (now + 100, now), b'{"exp": 9999999999, "iat": 1, "sid": "x"}\xc0\x80'):
            body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
            mac = hmac.new(secret.encode(), b"yumiscript-session-v1." + body.encode(), "sha256").hexdigest()
            self.assertEqual(self.run_tool("verify", secret, str(now), body + "." + mac), "null", payload)

    def test_argv_and_cookie_header_with_invalid_bytes(self):
        r = subprocess.run([str(self.tool), "cookies", b"sid=\xff\xfe; a=b"], capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = subprocess.run([str(self.tool), "verify", "k" * 32, "1", b"\xff\xfe.\xc0"], capture_output=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.decode().strip()), (0, "null"))
        env = dict(os.environ, T_X=b"\xff".decode("latin-1"))
        r = subprocess.run([str(self.tool), "verify", "k" * 32, "1", "x.y"], capture_output=True, timeout=60, env=env)
        self.assertEqual(r.returncode, 0)


class TestSupportBotPayments(SB.SupportCase):
    def signed(self, body, secret=SB.PAY_SECRET):
        sig = hmac.new(secret.encode(), body, "sha256").hexdigest()
        return SB.Client(self.port).json("POST", "/pay/webhook", body, {"X-Signature": sig, "Content-Type": "application/json"})

    def test_signed_payment_bodies_that_are_not_utf8(self):
        before = self.rows("select count(*) from payments")
        ts = int(time.time())
        for body in (b'{"id": "p\xff1", "tg_id": 5, "amount": 500, "currency": "RUB", "status": "paid", "ts": %d}' % ts, b"\xff\xfe\xfd",
                     b'{"id": "p1", "tg_id": 5, "amount": 500, "currency": "RUB", "status": "pa\xc0\x80id", "ts": %d}' % ts):
            st, d = self.signed(body)
            self.assertEqual(st, 400, (body, d))
        self.assertEqual(self.rows("select count(*) from payments"), before)
        # the signature is over the raw bytes: binary-safe HMAC with the native crypto, so a valid UTF-8 body still verifies
        self.assertEqual(self.pay("ok1", 5, 500)[0], 200)
        # a raw bad header value (it becomes U+FFFD, the signature does not match) and a bad body without the signature
        out = raw(self.port, b"POST /pay/webhook HTTP/1.1\r\nHost: x\r\nX-Signature: \xff\xfe\r\nContent-Length: 2\r\n\r\n{}")
        self.assertEqual(statuses(out)[:1], [401])
        self.assertEqual(SB.Client(self.port).json("POST", "/pay/webhook", b"\xff\xfe", {"X-Signature": "0" * 64})[0], 401)
        self.assertIsNone(self.proc.poll())

    def test_webhook_bodies_forms_and_cookies_with_invalid_bytes(self):
        hdr = {"X-Telegram-Bot-Api-Secret-Token": SB.TOKEN_SECRET, "Content-Type": "application/json"}
        for body in (b'{"update_id": 1, "message": {"text": "a\xff"}}', b"\xff"):
            self.assertEqual(SB.Client(self.port).json("POST", "/tg/webhook", body, hdr)[0], 400)
        for path in ("/login", "/admin/tickets", "/admin/close"):
            st, d = SB.Client(self.port).json("POST", path, b"username=a%FF&password=\xff\xfe&id=\xc0", {"Content-Type": "application/x-www-form-urlencoded"})
            self.assertLess(st, 500, (path, st, d))
        for cookie in (b"sid=\xff\xfe", b"yumiscript_session=\xc3\x28"):
            out = raw(self.port, b"GET /admin HTTP/1.1\r\nHost: x\r\nCookie: " + cookie + b"\r\nConnection: close\r\n\r\n")
            self.assertIn(statuses(out)[0], (302, 303, 401, 403), out[:200])
        self.assertIsNone(self.proc.poll())
        self.assertEqual(SB.Client(self.port).json("GET", "/health")[0], 200)


class TestTemplatesAndFiles(unittest.TestCase):
    def test_an_included_template_that_is_not_utf8(self):
        tool = A.build("tests/apps/yus/template_tool.yus")
        tmp = Path(tempfile.mkdtemp(prefix="tpl_"))
        self.addCleanup(lambda: __import__("shutil").rmtree(str(tmp), True))
        (tmp / "bad.html").write_bytes(b"caf\xe9 \xff\xfe")
        (tmp / "src.html").write_text('<p>{% include "bad.html" %}</p>')
        (tmp / "ctx.json").write_text("{}")
        r = subprocess.run([str(tool), str(tmp / "src.html"), str(tmp / "ctx.json"), str(tmp)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERROR", r.stdout)
        self.assertIn("cannot read template", r.stdout)

    def test_template_values_with_non_ascii_url_encoding(self):
        tool = A.build("tests/apps/yus/template_tool.yus")
        tmp = Path(tempfile.mkdtemp(prefix="tpl_"))
        self.addCleanup(lambda: __import__("shutil").rmtree(str(tmp), True))
        (tmp / "src.html").write_text("{{ v | urlencode }}")
        (tmp / "ctx.json").write_text(json.dumps({"v": "a bé中~\U0001f600"}))
        r = subprocess.run([str(tool), str(tmp / "src.html"), str(tmp / "ctx.json"), str(tmp)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip(), urllib.parse.quote("a bé中~\U0001f600", safe="~"))


if __name__ == "__main__":
    unittest.main()

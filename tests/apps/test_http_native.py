"""Tests of ecosystem/http (HTTP/1.1 in YumiScript) as native ELFs.

Run:  cd /path/to/worktree && YUMI_NATIVE_VM=/path/to/rust/yumiscript python3 -m unittest discover -s tests/apps -p 'test_http_native.py' -v
(or YUMIC=/path/to/native/yumic).  Python is only the client/oracle: urllib / http.client talk to the YumiScript server,
http.server is the origin the YumiScript client talks to.  Everything is on 127.0.0.1."""
import http.client
import http.server
import json
import os
import random
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

import appsupport as A

SERVER_SRC = "tests/apps/yus/http_echo_server.yus"
CLIENT_SRC = "tests/apps/yus/http_client_tool.yus"
MAX_BODY = 20000


def raw_exchange(port, data, read_timeout=20.0, shutdown_write=False):
    """Send raw bytes, return everything the server answers until it closes (or the timeout)."""
    s = socket.create_connection(("127.0.0.1", port), timeout=read_timeout)
    try:
        if data:
            try:
                s.sendall(data)
            except (BrokenPipeError, ConnectionResetError):
                pass
        if shutdown_write:
            s.shutdown(socket.SHUT_WR)
        out = b""
        while True:
            try:
                chunk = s.recv(65536)
            except (socket.timeout, ConnectionResetError):
                break
            if not chunk:
                break
            out += chunk
        return out
    finally:
        s.close()


def status_of(raw):
    if not raw.startswith(b"HTTP/1.1 "):
        return None
    return int(raw[9:12])


class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SERVER_SRC)
        cls.srv = A.Server(cls.elf, [0, MAX_BODY])

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def get(self, path, **kw):
        return urllib.request.urlopen(self.srv.base + path, timeout=10, **kw)

    def assertAlive(self):
        self.assertTrue(self.srv.alive(), "server process died")
        with self.get("/echo") as r:
            self.assertEqual(r.status, 200)


class TestServerWellFormed(ServerCase):
    def test_get_echo_query_decoding(self):
        with self.get("/echo?a=b%20c&d=%C3%A9&e=x+y&e2") as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers["Content-Type"], "application/json")
            self.assertEqual(r.headers["Connection"], "close")
            self.assertIn("Date", r.headers)
        with self.get("/echo?a=b%20c&d=%C3%A9&e=x+y&e2") as r:
            body = json.loads(r.read())
        self.assertEqual(body["method"], "GET")
        self.assertEqual(body["query"], {"a": "b c", "d": "é", "e": "x y", "e2": ""})
        self.assertEqual(body["version"], "HTTP/1.1")
        self.assertEqual(body["headers"]["host"], "127.0.0.1:%d" % self.srv.port)

    def test_path_is_decoded(self):
        with self.get("/ec%68o") as r:
            self.assertEqual(json.loads(r.read())["path"], "/echo")

    def test_post_body_with_non_ascii(self):
        payload = "привет, мир 中 é".encode()
        req = urllib.request.Request(self.srv.base + "/echo", data=payload, method="POST", headers={"Content-Type": "text/plain"})
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read())
        self.assertEqual(body["body"], payload.decode())
        self.assertEqual(body["body_len"], len(payload))
        self.assertEqual(body["method"], "POST")

    def test_other_methods(self):
        for m in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            req = urllib.request.Request(self.srv.base + "/echo", data=b"x" if m != "OPTIONS" else None, method=m)
            with urllib.request.urlopen(req, timeout=10) as r:
                self.assertEqual(json.loads(r.read())["method"], m)

    def test_head_has_length_and_no_body(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        c.request("HEAD", "/echo")
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        self.assertGreater(int(r.getheader("Content-Length")), 10)
        self.assertEqual(r.read(), b"")
        c.close()

    def test_404_and_500(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/nope")
        self.assertEqual(cm.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/crash")
        self.assertEqual(cm.exception.code, 500)
        self.assertAlive()

    def test_binary_body_all_bytes(self):
        with self.get("/bytes") as r:
            self.assertEqual(r.read(), bytes(range(256)))

    def test_large_response(self):
        n = 3 * 1024 * 1024
        with self.get("/big?n=%d" % n) as r:
            data = r.read()
        self.assertEqual(len(data), n)
        self.assertEqual(set(data), {ord("x")})

    def test_chunked_request_body(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        parts = [b"alpha ", "бета ".encode(), b"gamma" * 3000]
        c.request("POST", "/echo", body=iter(parts), headers={"Transfer-Encoding": "chunked"}, encode_chunked=True)
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        body = json.loads(r.read())
        self.assertEqual(body["body"], b"".join(parts).decode())
        c.close()

    def test_chunked_with_extension_and_trailer(self):
        raw = (b"POST /echo HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n"
               b"5;ext=1\r\nhello\r\n6\r\n world\r\n0\r\nX-Trailer: 1\r\n\r\n")
        out = raw_exchange(self.srv.port, raw)
        self.assertEqual(status_of(out), 200)
        self.assertEqual(json.loads(out.split(b"\r\n\r\n", 1)[1])["body"], "hello world")

    def test_expect_100_continue(self):
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=30)
        s.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\nExpect: 100-continue\r\n\r\n")
        first = s.recv(100)
        self.assertTrue(first.startswith(b"HTTP/1.1 100 Continue\r\n\r\n"), first)
        s.sendall(b"data")
        out = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
        s.close()
        self.assertEqual(status_of(out), 200)
        self.assertEqual(json.loads(out.split(b"\r\n\r\n", 1)[1])["body"], "data")

    def test_http10_and_bare_lf(self):
        out = raw_exchange(self.srv.port, b"GET /echo HTTP/1.0\r\n\r\n")
        self.assertEqual(status_of(out), 200)
        out = raw_exchange(self.srv.port, b"GET /echo HTTP/1.1\nHost: a\n\n")
        self.assertEqual(status_of(out), 200)

    def test_split_writes(self):
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=30)
        for piece in (b"GE", b"T /ec", b"ho HTTP/1.1\r\nHo", b"st: a\r\n", b"\r", b"\n"):
            s.sendall(piece)
            time.sleep(0.05)
        out = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
        s.close()
        self.assertEqual(status_of(out), 200)

    def test_response_header_injection_is_neutralised(self):
        out = raw_exchange(self.srv.port, b"GET /hdr?v=a%0d%0aX-Evil:%201 HTTP/1.1\r\nHost: a\r\n\r\n")
        head = out.split(b"\r\n\r\n", 1)[0].lower()
        self.assertNotIn(b"\r\nx-evil:", head)
        self.assertIn(b"x-test: a  x-evil: 1", head)

    def test_sequential_clients_after_each_other(self):
        for i in range(40):
            with self.get("/echo?i=%d" % i) as r:
                self.assertEqual(json.loads(r.read())["query"]["i"], str(i))


class TestServerMalformed(ServerCase):
    """Every malformed request gets a 4xx/5xx (or a silent close for nothing / a vanished client) and the server stays alive."""

    def expect(self, data, status, **kw):
        out = raw_exchange(self.srv.port, data, **kw)
        self.assertEqual(status_of(out), status, out[:200])
        self.assertIn(b"Connection: close", out)
        self.assertAlive()

    def test_bad_request_lines(self):
        self.expect(b"GARBAGE\r\n\r\n", 400)
        self.expect(b"GET /\r\n\r\n", 400)
        self.expect(b"GET / HTTP/1.1 extra\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET  / HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"G\x00T / HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET / HTTX/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET http://evil/ HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET relative HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"\xff\xfe\xfd\r\n\r\n", 400)

    def test_unsupported_version(self):
        self.expect(b"GET / HTTP/2.0\r\nHost: a\r\n\r\n", 505)
        self.expect(b"GET / HTTP/0.9\r\nHost: a\r\n\r\n", 505)

    def test_missing_host(self):
        self.expect(b"GET /echo HTTP/1.1\r\n\r\n", 400)

    def test_bad_escapes_and_nul(self):
        self.expect(b"GET /%zz HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET /%2 HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET /a%00b HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET /%ff HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET /echo?a=%zz HTTP/1.1\r\nHost: a\r\n\r\n", 400)
        self.expect(b"GET /a\x01b HTTP/1.1\r\nHost: a\r\n\r\n", 400)

    def test_bad_headers(self):
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\nNoColon\r\n\r\n", 400)
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\nBad Name: v\r\n\r\n", 400)
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\nName : v\r\n\r\n", 400)
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\nX: 1\r\n folded\r\n\r\n", 400)
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\nX: a\x00b\r\n\r\n", 400)
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\n: v\r\n\r\n", 400)
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\nHost: b\r\n\r\n", 400)

    def test_oversize_request_line_and_head(self):
        self.expect(b"GET /" + b"a" * 9000 + b" HTTP/1.1\r\nHost: a\r\n\r\n", 414)
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\nX: " + b"v" * 20000 + b"\r\n\r\n", 431)
        many = b"".join(b"X%d: 1\r\n" % i for i in range(150))
        self.expect(b"GET /echo HTTP/1.1\r\nHost: a\r\n" + many + b"\r\n", 431)
        # a head that never ends: 200 KB without a newline
        self.expect(b"GET /" + b"a" * 200000, 414)

    def test_content_length_problems(self):
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: abc\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: -5\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: +5\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nContent-Length: 6\r\n\r\nhello!", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: 99999999999999999999\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n\r\n" % (MAX_BODY + 1), 413)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: 4294967296\r\n\r\n", 413)

    def test_body_exactly_at_the_limit_is_accepted(self):
        body = b"y" * MAX_BODY
        out = raw_exchange(self.srv.port, b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n\r\n" % MAX_BODY + body)
        self.assertEqual(status_of(out), 200)

    def test_transfer_encoding_problems(self):
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n5\r\nhello\r\n0\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: gzip\r\n\r\n", 501)
        self.expect(b"POST /echo HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\nhello\r\n0\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n\r\nhello\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhelloXX0\r\n\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n" + b"1" * 70 + b"\r\n", 400)
        self.expect(b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\nFFFFFFFFFFFFF\r\n", 413)

    def test_chunked_body_over_the_limit(self):
        chunk = b"z" * 4000
        data = b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n" + b"".join(b"%x\r\n%s\r\n" % (len(chunk), chunk) for _ in range(8)) + b"0\r\n\r\n"
        self.expect(data, 413)

    def test_truncated_bodies_and_vanishing_clients(self):
        # body shorter than announced, then the client closes: nothing to answer, the server must go on
        raw_exchange(self.srv.port, b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: 100\r\n\r\nshort", shutdown_write=True)
        self.assertAlive()
        raw_exchange(self.srv.port, b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhel", shutdown_write=True)
        self.assertAlive()
        raw_exchange(self.srv.port, b"GET /echo HTTP/1.1\r\nHo", shutdown_write=True)
        self.assertAlive()
        raw_exchange(self.srv.port, b"", shutdown_write=True)
        self.assertAlive()
        # client resets right after sending (RST)
        s = socket.create_connection(("127.0.0.1", self.srv.port))
        s.sendall(b"GET /big?n=2000000 HTTP/1.1\r\nHost: a\r\n\r\n")
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
        s.close()
        self.assertAlive()

    def test_idle_connection_times_out_and_server_moves_on(self):
        t0 = time.time()
        s = socket.create_connection(("127.0.0.1", self.srv.port))  # sends nothing
        time.sleep(0.2)
        # while the idle client holds the (sequential) server, another request waits at most the 1.5 s timeout
        with self.get("/echo") as r:
            self.assertEqual(r.status, 200)
        waited = time.time() - t0
        self.assertLess(waited, 15.0)   # the idle client is dropped after the 1.5 s server timeout; the bound only has to prove it is not infinite
        s.close()

    def test_slow_head_gets_408(self):
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=8)
        s.sendall(b"GET /echo HTTP/1.1\r\nHost: a\r\n")  # never finishes
        out = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
        s.close()
        self.assertEqual(status_of(out), 408)
        self.assertAlive()

    def test_fuzz_random_requests_never_kill_the_server(self):
        rng = random.Random(20261206)
        base = b"POST /echo?x=1 HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\nX-A: b\r\n\r\nhello"
        alphabet = b"GET POST/HTTP1.\r\n :;%0123456789abcdefABCDEF\x00\xff"
        for i in range(150):
            if i % 3 == 0:
                data = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 300)))
            elif i % 3 == 1:
                b = bytearray(base)
                for _ in range(rng.randrange(1, 6)):
                    b[rng.randrange(len(b))] = rng.choice(alphabet)
                data = bytes(b)
            else:
                data = bytes(rng.choice(alphabet) for _ in range(rng.randrange(1, 120))) + b"\r\n\r\n"
            out = raw_exchange(self.srv.port, data, read_timeout=4, shutdown_write=True)
            self.assertTrue(out == b"" or out.startswith(b"HTTP/1.1 "), (i, data[:80], out[:80]))
            if out:
                self.assertIn(status_of(out), (200, 400, 404, 408, 413, 414, 431, 501, 505), (data, out[:100]))
        self.assertAlive()


class Origin(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    log_requests = []

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", headers=(), close=False):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.wfile.flush()
        if close:
            self.close_connection = True

    def handle_error_quiet(self):
        pass

    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        Origin.log_requests.append((self.command, self.path, dict(self.headers), body))
        p = self.path.split("?")[0]
        if p == "/len":
            self.reply(200, body, [("Content-Length", str(len(body))), ("Content-Type", "text/plain")], close=True)
        elif p == "/chunked":
            self.send_response(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for part in (b"hello ", "мир ".encode(), b"x" * 70000):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.wfile.write(b"0\r\nTrailer: t\r\n\r\n")
            self.wfile.flush()
            self.close_connection = True
        elif p == "/eof":
            self.send_response(200)
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"until the end " * 1000)
            self.wfile.flush()
            self.close_connection = True
        elif p == "/204":
            self.reply(204, close=True)
        elif p == "/404":
            self.reply(404, b"nope", [("Content-Length", "4")], close=True)
        elif p == "/redirect":
            self.reply(302, b"", [("Location", "/len"), ("Content-Length", "0")], close=True)
        elif p == "/hang":
            time.sleep(3)
            self.reply(200, b"late", [("Content-Length", "4")], close=True)
        elif p == "/big":
            self.reply(200, b"b" * 3000000, [("Content-Length", "3000000")], close=True)
        elif p == "/lie":
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"too short")
            self.wfile.flush()
            self.close_connection = True
        elif p == "/garbage":
            self.wfile.write(b"this is not http\r\n\r\n")
            self.wfile.flush()
            self.close_connection = True
        elif p == "/continue":
            self.wfile.write(b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            self.wfile.flush()
            self.close_connection = True
        elif p == "/badchunk":
            self.wfile.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\nxx\r\n")
            self.wfile.flush()
            self.close_connection = True
        else:
            self.reply(200, b"default", [("Content-Length", "7")], close=True)

    def safe(self):
        try:
            self.handle_any()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = safe


class TestClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = A.build(CLIENT_SRC)
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, method, path, body="-", timeout=5000, max_body=8388608, expect_ok=True):
        r = subprocess.run(A.delayed([str(self.tool), method, self.base + path, body, str(timeout), str(max_body)]), capture_output=True, text=True, timeout=60, env={"PATH": "/nonexistent"})
        if expect_ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return json.loads(r.stdout)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("ERROR "), r.stdout)
        return r.stdout

    def test_get_with_content_length(self):
        Origin.log_requests.clear()
        r = self.call("GET", "/len?x=1%202")
        self.assertEqual((r["status"], r["reason"]), (200, "OK"))
        self.assertEqual(r["headers"]["content-type"], "text/plain")
        m, path, headers, body = Origin.log_requests[-1]
        self.assertEqual((m, path), ("GET", "/len?x=1%202"))
        self.assertEqual(headers["Host"], self.base[len("http://"):])
        self.assertEqual(headers["X-Client"], "yumiscript")
        self.assertEqual(headers["Connection"], "close")

    def test_post_body_round_trip_with_unicode(self):
        text = "тест 中 é {\"a\": 1}"
        r = self.call("POST", "/len", text)
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["body"], text)
        self.assertEqual(Origin.log_requests[-1][3], text.encode())
        self.assertEqual(Origin.log_requests[-1][2]["Content-Length"], str(len(text.encode())))

    def test_put_delete_patch_methods(self):
        for m in ("PUT", "DELETE", "PATCH"):
            r = self.call(m, "/len", "abc" if m != "DELETE" else "-")
            self.assertEqual(r["status"], 200)
            self.assertEqual(Origin.log_requests[-1][0], m)

    def test_chunked_response(self):
        r = self.call("GET", "/chunked")
        self.assertEqual(r["body"], "hello мир " + "x" * 70000)
        self.assertEqual(r["body_len"], len("hello мир ".encode()) + 70000)

    def test_body_until_close(self):
        r = self.call("GET", "/eof")
        self.assertEqual(r["body"], "until the end " * 1000)

    def test_204_and_404_and_redirect_not_followed(self):
        self.assertEqual(self.call("GET", "/204")["status"], 204)
        r = self.call("GET", "/404")
        self.assertEqual((r["status"], r["body"]), (404, "nope"))
        r = self.call("GET", "/redirect")
        self.assertEqual(r["status"], 302)
        self.assertEqual(r["headers"]["location"], "/len")

    def test_head_has_no_body(self):
        r = self.call("HEAD", "/404")
        self.assertEqual((r["status"], r["body"]), (404, ""))

    def test_interim_100_continue(self):
        r = self.call("GET", "/continue")
        self.assertEqual((r["status"], r["body"]), (200, "ok"))

    def test_timeout(self):
        err = self.call("GET", "/hang", timeout=600, expect_ok=False)   # the origin answers only after 3 s: success would mean the timeout did not work
        self.assertIn("timed out", err)

    def test_body_limit(self):
        err = self.call("GET", "/big", max_body=1000000, expect_ok=False)
        self.assertIn("larger than the limit", err)
        r = self.call("GET", "/big", max_body=4000000)
        self.assertEqual(r["body_len"], 3000000)

    def test_protocol_violations_are_errors_not_crashes(self):
        self.assertIn("http:", self.call("GET", "/lie", expect_ok=False))
        self.assertIn("http:", self.call("GET", "/garbage", expect_ok=False))
        self.assertIn("http:", self.call("GET", "/badchunk", expect_ok=False))

    def test_connection_refused_and_bad_urls(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        r = subprocess.run([str(self.tool), "GET", "http://127.0.0.1:%d/" % port], capture_output=True, text=True, timeout=30, env={"PATH": "/nonexistent"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("Connection refused", r.stdout)
        # the tool is copied into an empty directory: helpers are looked up next to the program (and in helpers/ below it), and the run's build directory may hold some
        lonely = tempfile.mkdtemp(prefix="http_nohelper_")
        self.addCleanup(shutil.rmtree, lonely, True)
        shutil.copy(self.tool, os.path.join(lonely, "tool"))
        for url, word in (("ftp://127.0.0.1/", "unsupported URL"), ("http://example.invalid/", "cannot resolve the host name"), ("https://127.0.0.1/", "tls_helper"), ("http://127.0.0.1:99999999/", "port")):
            r = subprocess.run([os.path.join(lonely, "tool"), "GET", url], capture_output=True, text=True, timeout=30, env={"PATH": "/nonexistent"}, cwd=lonely)
            self.assertEqual(r.returncode, 1, url)
            self.assertIn(word, r.stdout, url)


class TestClientAgainstYumiScriptServer(unittest.TestCase):
    """Native client <-> native server (both ours), then both against Python as the oracle in the other classes."""

    def test_roundtrip(self):
        srv = A.Server(A.build(SERVER_SRC), [0])
        try:
            tool = A.build(CLIENT_SRC)
            r = subprocess.run([str(tool), "POST", srv.base + "/echo?q=%C3%A9", "тело"], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out = json.loads(r.stdout)
            self.assertEqual(out["status"], 200)
            inner = json.loads(out["body"])
            self.assertEqual(inner["body"], "тело")
            self.assertEqual(inner["query"], {"q": "é"})
            self.assertEqual(inner["headers"]["x-client"], "yumiscript")
        finally:
            srv.close()


if __name__ == "__main__":
    unittest.main()

"""std.web acceptance tests. Every test runs against BOTH transports:
the threaded development server and the Uvicorn production server."""
import concurrent.futures
from contextlib import closing, contextmanager
import http.client
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import signal
import socket
import subprocess
import tempfile
from threading import Thread
import time
import unittest
from urllib.parse import urlsplit

from test_workflow import CLI

try:
    import uvicorn  # noqa: F401
    HAVE_UVICORN = True
except ImportError:  # pragma: no cover
    HAVE_UVICORN = False
try:
    from websockets.sync.client import connect as ws_connect
    from websockets.exceptions import InvalidStatus, ConnectionClosed
except ImportError:  # pragma: no cover
    ws_connect = None

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "webapp"


class Server:
    def __init__(self, mode, base):
        self.base = Path(base)
        self.app = self.base / "app"
        shutil.copytree(FIXTURE, self.app)
        (self.base / "uploads").mkdir()
        self.mark = self.base / "mark.txt"
        env = {**os.environ, "MODE": mode, "UPLOAD_DIR": str(self.base / "uploads"),
               "MARK_FILE": str(self.mark), "PYTHONIOENCODING": "utf-8"}
        self.child = subprocess.Popen([*CLI, "run", "app.yus"], cwd=self.app, env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      encoding="utf-8")
        lines = Queue()
        Thread(target=lambda: [lines.put(l.strip()) for l in self.child.stdout], daemon=True).start()
        try:
            self.url = lines.get(timeout=15)
        except Exception:
            self.child.kill()
            self.child.wait()
            message = self.child.stderr.read()
            self.child.stderr.close()
            self.child.stdout.close()
            raise AssertionError("server did not start: " + message)
        assert self.url.startswith("http://127.0.0.1:"), self.url
        self.host, self.port = urlsplit(self.url).hostname, urlsplit(self.url).port

    def request(self, method, path, body=None, headers=None, raw=False):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        headers = dict(headers or {})
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
            headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            body = body.encode()
        try:
            conn.request(method, path, body, headers)
            reply = conn.getresponse()
            data = reply.read()
            return reply.status, (data if raw else data.decode("utf-8", "replace")), reply
        finally:
            conn.close()

    def json(self, method, path, body=None, headers=None):
        status, text, reply = self.request(method, path, body, headers)
        return status, json.loads(text), reply

    def stop(self):
        if self.child.poll() is None:
            self.child.send_signal(signal.SIGTERM)
            try:
                self.child.wait(12)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        self.child.stderr.close()
        self.child.stdout.close()


def multipart(fields, files):
    boundary = "----yumiscriptBoundary7"
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (filename, content) in files.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                     f'Content-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    return body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}


class WebCases:
    mode = "dev"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.srv = Server(cls.mode, cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        cls.tmp.cleanup()

    # ---- routing, groups, middleware, validation ---------------------
    def test_groups_middleware_after_and_query_validation(self):
        s = self.srv
        self.assertEqual(s.json("GET", "/api/items/5")[0], 401)
        status, body, reply = s.json("GET", "/api/items/5?page=2", headers={"X-Key": "k"})
        self.assertEqual((status, body), (200, {"id": "5", "valid": {"query": {"page": 2}}}))
        self.assertEqual(reply.getheader("X-Api"), "1")
        status, body, _ = s.json("GET", "/api/items/5?page=0", headers={"X-Key": "k", "Accept": "application/json"})
        self.assertEqual(status, 422)
        self.assertIn("page", body["fields"])
        self.assertEqual(s.request("GET", "/api/v2/ping", headers={"X-Key": "k"})[1], "pong")
        self.assertEqual(s.request("GET", "/api/v2/ping")[0], 401)

    def test_body_validation_coercion_and_unknown_fields(self):
        s = self.srv
        status, body, _ = s.json("POST", "/items", {"title": "ok", "evil": 1, "tags": ["a"]})
        self.assertEqual((status, body), (201, {"title": "ok", "qty": 1, "tags": ["a"]}))
        status, body, _ = s.json("POST", "/items", "title=form&qty=3".encode(),
                                 {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual((status, body["qty"], body["title"]), (201, 3, "form"))
        status, body, _ = s.json("POST", "/items", {"title": "x" * 21, "qty": 99, "email": "nope"})
        self.assertEqual(status, 422)
        self.assertEqual(sorted(body["fields"]), ["email", "qty", "title"])
        page = s.request("POST", "/items", {"title": ""}, {"Accept": "text/html"})
        self.assertEqual(page[0], 422)
        self.assertIn("<code>title</code>", page[1])

    def test_error_pages_follow_the_client(self):
        s = self.srv
        status, text, reply = s.request("GET", "/nope", headers={"Accept": "text/html"})
        self.assertEqual(status, 404)
        self.assertIn("Страница не найдена", text)
        self.assertIn("text/html", reply.getheader("Content-Type"))
        status, body, _ = s.json("GET", "/nope", headers={"Accept": "application/json"})
        self.assertEqual((status, body["error"]), (404, "Not Found"))
        self.assertEqual(s.request("GET", "/nope")[1], "Not Found")
        self.assertEqual(s.request("POST", "/count")[0], 405)
        status, body, _ = s.json("GET", "/abort", headers={"Accept": "application/json"})
        self.assertEqual((status, body["message"]), (409, "already exists"))
        status, text, reply = s.request("GET", "/boom", headers={"Accept": "text/html"})
        self.assertEqual(status, 500)
        self.assertNotIn("kaboom", text)  # internals are not shown outside dev reload mode
        self.assertTrue(reply.getheader("X-Request-ID"))
        self.assertIn(reply.getheader("X-Request-ID"), text)

    def test_limits_and_content_types(self):
        s = self.srv
        self.assertEqual(s.request("POST", "/items", json.dumps({"title": "x" * 5000}).encode(),
                                   {"Content-Type": "application/json"})[0], 413)
        self.assertEqual(s.request("POST", "/items", b"<x/>", {"Content-Type": "text/xml"})[0], 415)
        self.assertEqual(s.request("POST", "/items", b"{bad", {"Content-Type": "application/json"})[0], 400)

    # ---- static files ----------------------------------------------
    def test_static_files_and_traversal(self):
        s = self.srv
        (s.app / "public" / "escape").symlink_to(s.app / "app.yus")
        status, text, reply = s.request("GET", "/assets/app.css")
        self.assertEqual((status, text), (200, "body{color:#123}\n"))
        self.assertIn("text/css", reply.getheader("Content-Type"))
        etag = reply.getheader("ETag")
        self.assertEqual(s.request("GET", "/assets/app.css", headers={"If-None-Match": etag})[0], 304)
        self.assertEqual(s.request("HEAD", "/assets/app.css")[:2], (200, ""))
        self.assertEqual(s.request("GET", "/assets/sub/a.txt")[1], "nested\n")
        for path in ("/assets/.secret", "/assets/../app.yus", "/assets/%2e%2e/app.yus",
                     "/assets/..%2fapp.yus", "/assets/sub/%2e%2e/%2e%2e/app.yus",
                     "/assets/..%5capp.yus", "/assets/app.css%00.png", "/assets/escape",
                     "/assets/", "/assets", "/assets/sub", "/assets//etc/passwd"):
            with self.subTest(path=path):
                status, text, _ = s.request("GET", path)
                self.assertEqual(status, 404, path)
                self.assertNotIn("import std.web", text)
        self.assertIn(s.request("POST", "/assets/app.css")[0], (404, 405))

    # ---- templates ---------------------------------------------------
    def test_templates_inherit_and_escape(self):
        text = self.srv.request("GET", "/page")[1]
        self.assertIn("<h1>&lt;Hi&gt;</h1>", text)
        self.assertIn("<li>1:a</li><li>2:&lt;b&gt;</li>", text)
        self.assertIn("USER", text)
        self.assertIn("<footer>S</footer>", text)

    # ---- multipart ---------------------------------------------------
    def test_multipart_upload_is_stored_safely(self):
        s = self.srv
        body, headers = multipart({"title": "Привет"}, {"doc": ("../../x.txt", b"file bytes")})
        status, data, _ = s.json("POST", "/upload", body, headers)
        self.assertEqual((status, data["size"], data["title"], data["orig"]), (201, 10, "Привет", "x.txt"))
        stored = Path(s.base / "uploads" / data["name"])
        self.assertEqual(stored.read_bytes(), b"file bytes")
        self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("x.txt", data["name"])
        body, headers = multipart({"title": "t"}, {"doc": ("evil.exe", b"MZ")})
        status, data, _ = s.json("POST", "/upload", body, headers)
        self.assertEqual(status, 400)
        self.assertIn("not allowed", data["error"])
        body, headers = multipart({"title": "t"}, {"doc": ("big.txt", b"x" * 70_000)})
        self.assertEqual(s.request("POST", "/upload", body, headers)[0], 413)
        self.assertEqual(s.request("POST", "/upload", b"--nope", {"Content-Type": "multipart/form-data; boundary=zz"})[0], 400)
        self.assertEqual(len(list((s.base / "uploads").iterdir())), 1)

    # ---- rate limit, OpenAPI ----------------------------------------
    def test_rate_limit(self):
        s = self.srv
        codes = [s.request("GET", "/limited/ping")[0] for _ in range(5)]
        self.assertEqual(codes, [200, 200, 200, 429, 429])
        status, _, reply = s.request("GET", "/limited/ping")
        self.assertGreaterEqual(int(reply.getheader("Retry-After")), 1)
        self.assertEqual(s.request("GET", "/count")[0], 200)  # other routes unaffected

    def test_openapi_document_and_docs_page(self):
        s = self.srv
        status, spec, _ = s.json("GET", "/openapi.json")
        self.assertEqual((status, spec["openapi"], spec["info"]["title"]), (200, "3.0.3", "Fixture API"))
        post = spec["paths"]["/items"]["post"]
        schema = post["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(schema["properties"]["title"]["maxLength"], 20)
        self.assertEqual(schema["required"], ["title"])
        self.assertEqual(spec["paths"]["/api/items/{id}"]["get"]["parameters"][0]["name"], "id")
        self.assertNotIn("/docs", spec["paths"])
        self.assertIn("Fixture API", s.request("GET", "/docs")[1])

    # ---- streaming ---------------------------------------------------
    def test_stream_and_sse_arrive_incrementally(self):
        s = self.srv
        self.assertEqual(s.request("GET", "/stream")[1], "abc")
        conn = http.client.HTTPConnection(s.host, s.port, timeout=10)
        started = time.monotonic()
        conn.request("GET", "/events")
        reply = conn.getresponse()
        self.assertIn("text/event-stream", reply.getheader("Content-Type"))
        self.assertEqual(reply.getheader("Cache-Control"), "no-cache")
        first = [reply.readline() for _ in range(4)]
        arrived = time.monotonic() - started
        self.assertEqual(first, [b"event: tick\n", b"id: 0\n", b'data: {"n": 0}\n', b"\n"])
        self.assertLess(arrived, .25)  # the first event is not buffered until the end
        rest = reply.read()
        self.assertEqual(rest.count(b"event: tick"), 2)
        self.assertGreater(time.monotonic() - started, .55)
        conn.close()

    # ---- concurrency -------------------------------------------------
    def test_parallel_requests_overlap_and_state_stays_consistent(self):
        s = self.srv
        started = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda _: s.request("GET", "/nap")[0], range(8)))
        self.assertEqual(codes, [200] * 8)
        self.assertLess(time.monotonic() - started, 2.0)  # serial execution would need 3.2 s
        before = s.json("GET", "/count")[1]["n"]
        with concurrent.futures.ThreadPoolExecutor(16) as pool:
            replies = list(pool.map(lambda _: s.json("POST", "/inc")[1]["n"], range(200)))
        self.assertEqual(s.json("GET", "/count")[1]["n"], before + 200)
        self.assertEqual(sorted(replies), list(range(before + 1, before + 201)))  # no lost or duplicate update

    def test_request_deadline_returns_504(self):
        started = time.monotonic()
        self.assertEqual(self.srv.request("GET", "/slow")[0], 504)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(self.srv.request("GET", "/count")[0], 200)

    # ---- WebSocket ---------------------------------------------------
    @unittest.skipIf(ws_connect is None, "websockets client is not installed")
    def test_websocket_echo_broadcast_and_origin(self):
        s = self.srv
        url = f"ws://{s.host}:{s.port}"
        with ws_connect(url + "/ws") as ws:
            ws.send("héllo")
            self.assertEqual(ws.recv(timeout=5), "echo:héllo")
            ws.send("x" * 100_000)
            self.assertEqual(len(ws.recv(timeout=5)), 100_005)
        with ws_connect(url + "/chat") as a, ws_connect(url + "/chat") as b:
            time.sleep(.2)
            a.send("hi all")
            self.assertEqual(a.recv(timeout=5), "hi all")
            self.assertEqual(b.recv(timeout=5), "hi all")
        with self.assertRaises(InvalidStatus) as caught:
            ws_connect(url + "/ws", origin="http://evil.test").__enter__()
        self.assertEqual(caught.exception.response.status_code, 403)
        with self.assertRaises(InvalidStatus) as caught:
            ws_connect(url + "/missing").__enter__()
        self.assertIn(caught.exception.response.status_code, (403, 404))
        with ws_connect(url + "/ws", max_size=None) as ws:  # oversized message closes the connection
            try:  # the server may close while the client is still sending: both outcomes are correct
                ws.send("y" * (1024 * 1024 + 10))
            except (ConnectionClosed, OSError):
                pass
            with self.assertRaises(ConnectionClosed):
                while True:
                    ws.recv(timeout=5)


@unittest.skipIf(not HAVE_UVICORN, "uvicorn is not installed")
class ProductionWebTests(WebCases, unittest.TestCase):
    mode = "production"

    def test_keep_alive_requests_are_not_delayed_by_nagle(self):
        # Regression: without TCP_NODELAY on the listener every keep-alive request after the first took ~40 ms.
        s = self.srv
        sock = socket.create_connection((s.host, s.port), timeout=5)
        self.addCleanup(sock.close)
        times = []
        for _ in range(12):
            sock.sendall(f"GET /hello HTTP/1.1\r\nHost: {s.host}:{s.port}\r\nConnection: keep-alive\r\n\r\n".encode())
            started = time.perf_counter()
            data = b""
            while b"\r\n\r\n" not in data:
                data += sock.recv(65536)
            head, _, body = data.partition(b"\r\n\r\n")
            length = int([row.split(b":")[1] for row in head.split(b"\r\n") if row.lower().startswith(b"content-length")][0])
            while len(body) < length:
                body += sock.recv(65536)
            times.append(time.perf_counter() - started)
        times.sort()
        self.assertLess(times[len(times) // 2], 0.02, times)


class DevWebTests(WebCases, unittest.TestCase):
    mode = "dev"

    def test_websocket_protocol_violations(self):
        s = self.srv
        import base64
        import struct

        def handshake():
            sock = socket.create_connection((s.host, s.port), timeout=5)
            key = base64.b64encode(os.urandom(16)).decode()
            sock.sendall((f"GET /ws HTTP/1.1\r\nHost: {s.host}:{s.port}\r\nUpgrade: websocket\r\n"
                          f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            data = b""
            while b"\r\n\r\n" not in data:
                data += sock.recv(1)
            self.assertIn(b"101", data.split(b"\r\n")[0])
            return sock

        def close_code(sock):
            sock.settimeout(5)
            head = sock.recv(2)
            self.assertEqual(head[0] & 0x0F, 8)
            return int.from_bytes(sock.recv(head[1] & 0x7F)[:2], "big")

        with closing(handshake()) as sock:  # unmasked client frame: protocol error 1002
            sock.sendall(b"\x81\x02hi")
            self.assertEqual(close_code(sock), 1002)
        with closing(handshake()) as sock:  # binary frames are refused with 1003
            sock.sendall(b"\x82\x80\x00\x00\x00\x00")
            self.assertEqual(close_code(sock), 1003)
        with closing(handshake()) as sock:  # declared size beyond the message limit: 1009
            sock.sendall(b"\x81\xff" + struct.pack(">Q", 10 * 1024 * 1024) + b"\x00\x00\x00\x00")
            self.assertEqual(close_code(sock), 1009)
        with closing(handshake()) as sock:  # ping is answered with pong
            sock.sendall(b"\x89\x84\x00\x00\x00\x00ping")
            sock.settimeout(5)
            self.assertEqual(sock.recv(6), b"\x8a\x04ping")
        status, _, _ = s.request("GET", "/ws", headers={"Upgrade": "websocket", "Connection": "Upgrade",
                                                        "Sec-WebSocket-Version": "13",
                                                        "Sec-WebSocket-Key": "not-base64"})
        self.assertEqual(status, 400)


class ShutdownTests(unittest.TestCase):
    def check(self, mode):
        with tempfile.TemporaryDirectory() as tmp:
            s = Server(mode, tmp)
            try:
                conn = http.client.HTTPConnection(s.host, s.port, timeout=10)
                conn.request("GET", "/forever")
                reply = conn.getresponse()
                self.assertEqual(reply.readline(), b"data: start\n")
                started = time.monotonic()
                s.child.send_signal(signal.SIGTERM)
                self.assertEqual(s.child.wait(15), 0)
                self.assertLess(time.monotonic() - started, 12)
                self.assertEqual(s.mark.read_text(), "shutdown-hook")  # hook ran after the stream ended
                conn.close()
            finally:
                s.stop()

    def test_dev_graceful_shutdown_with_open_stream(self):
        self.check("dev")

    @unittest.skipIf(not HAVE_UVICORN, "uvicorn is not installed")
    def test_production_graceful_shutdown_with_open_stream(self):
        self.check("production")


if __name__ == "__main__":
    unittest.main()

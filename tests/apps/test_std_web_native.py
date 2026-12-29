"""The native std.web (G, tier 1: app/route/group/before/after/abort/json/html/text/headers/validate/serve) under concurrency and hostile connections, compiled natively
(tests/apps/yus/std_web_app.yus, one ELF, no Python at run time).  test_native_web.py (G) proves the API and the answers equal the Python reference; this file adds what a
service needs: 200 clients at the same instant, silent / half-sent / slowly dripping / abandoned connections that must not starve the others, oversized and malformed requests,
the process surviving all of it with no descriptor leak.
Handlers run one after another (std.web is single-threaded on the poll loop of ecosystem/http); connections are served concurrently.  Loopback only.
Run: python3 -m unittest discover -s tests/apps -p test_std_web_native.py -v"""
import http.client
import json
import os
import socket
import statistics
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

import appsupport as A

ROOT = Path(__file__).resolve().parents[2]
APP = "tests/apps/yus/std_web_app.yus"


class Web:
    def __init__(self, elf):
        self.proc = subprocess.Popen(A.delayed([str(elf)]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
        line = self.proc.stdout.readline()
        if not line.startswith("http://127.0.0.1:"):
            self.proc.kill()
            raise AssertionError("no address line: %r %r" % (line, self.proc.stderr.read()))
        self.port = int(line.strip().rsplit(":", 1)[1])

    def call(self, method, path, body=None, headers=None, timeout=30):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path, body=body, headers=headers or {})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def fds(self):
        return len(os.listdir("/proc/%d/fd" % self.proc.pid))

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(APP)

    def setUp(self):
        self.web = Web(self.elf)
        self.addCleanup(self.web.close)


class TestApi(Case):
    def test_routes_params_json_validation_errors_and_after_hook(self):
        st, h, b = self.web.call("GET", "/hello")
        self.assertEqual((st, b, h.get("X-Stamp")), (200, b"hello", "1"))
        st, h, b = self.web.call("GET", "/items/7?a=1&a=2&b=x")
        d = json.loads(b)
        self.assertEqual((st, d["id"], d["q"]), (200, "7", {"a": ["1", "2"], "b": ["x"]}))     # parse_qs: every value is a list
        st, h, b = self.web.call("POST", "/items", json.dumps({"name": "né"}).encode(), {"Content-Type": "application/json"})
        self.assertEqual((st, json.loads(b)), (201, {"created": "né"}))
        st, h, b = self.web.call("POST", "/items", b"{}", {"Content-Type": "application/json"})
        self.assertEqual(st, 422)
        st, h, b = self.web.call("POST", "/items", b"{not json", {"Content-Type": "application/json"})
        self.assertEqual(st, 400)
        self.assertEqual(self.web.call("GET", "/boom")[0], 500)
        self.assertEqual(self.web.call("GET", "/deny")[0], 403)
        self.assertEqual(self.web.call("GET", "/nosuch")[0], 404)
        self.assertEqual(self.web.call("DELETE", "/hello")[0], 405)
        st, h, b = self.web.call("GET", "/hello", headers={"Host": "evil.example"})
        self.assertEqual(st, 403)                                                       # the Host check of the reference pipeline
        self.assertIsNone(self.web.proc.poll())


class TestHostileConnections(Case):
    def test_silent_half_sent_and_dripping_connections_do_not_starve_a_request(self):
        socks = []
        for _ in range(20):
            socks.append(socket.create_connection(("127.0.0.1", self.web.port)))             # connect, say nothing
        for _ in range(20):
            s = socket.create_connection(("127.0.0.1", self.web.port))
            s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\n")                                 # head never finished
            socks.append(s)
        s = socket.create_connection(("127.0.0.1", self.web.port))
        s.sendall(b"POST /items HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n{")   # body never finished
        socks.append(s)
        time.sleep(0.3)
        t0 = time.time()
        for _ in range(30):
            self.assertEqual(self.web.call("GET", "/hello", timeout=10)[:1], (200,))
        self.assertLess(time.time() - t0, 5, "requests were held up by idle connections")
        for s in socks:
            s.close()
        time.sleep(0.5)
        self.assertEqual(self.web.call("GET", "/hello")[0], 200)
        self.assertLess(self.web.fds(), 12)                                                  # abandoned connections were released

    def test_oversized_and_malformed_requests_are_refused_and_the_process_lives(self):
        def raw(data, read=True):
            s = socket.create_connection(("127.0.0.1", self.web.port), timeout=20)
            s.sendall(data)
            out = b""
            try:
                while read:
                    c = s.recv(65536)
                    if not c:
                        break
                    out += c
            except (socket.timeout, ConnectionResetError):
                pass
            s.close()
            return out
        self.assertTrue(raw(b"GET /" + b"a" * 20000 + b" HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n").startswith(b"HTTP/1.1 414"))
        self.assertTrue(raw(b"POST /items HTTP/1.1\r\nHost: x\r\nContent-Length: 99999999\r\nConnection: close\r\n\r\n").startswith(b"HTTP/1.1 413"))
        self.assertTrue(raw(b"GARBAGE\r\n\r\n").startswith(b"HTTP/1.1 400"))
        self.assertTrue(raw(b"GET /hello HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\nContent-Length: 3\r\nConnection: close\r\n\r\n").startswith(b"HTTP/1.1 400"))
        self.assertTrue(raw(b"GET /hello HTTP/9.9\r\nHost: x\r\n\r\n").startswith(b"HTTP/1.1 505"))
        self.assertEqual(self.web.call("GET", "/hello")[0], 200)
        self.assertIsNone(self.web.proc.poll())


STREAMS = """import std.web as web
import std.system as system
let app = web.app()
web.route(app, "GET", "/stream", fn(req) => web.stream(fn(out) { web.write(out, "ab") ; web.write(out, "") ; web.write(out, "cde") }, "text/plain"))
web.route(app, "GET", "/broken", fn(req) => web.stream(fn(out) { web.write(out, "half") ; throw "no more" }, "text/plain"))
web.route(app, "GET", "/known", fn(req) => web.text("known"))
web.run(app, int(system.getenv("PORT", "0")))
"""


class TestFraming(unittest.TestCase):
    def test_only_an_answer_without_a_known_length_is_chunked_and_only_for_http_1_1(self):
        """RFC 9112, 6.1 and 6.3: the last chunk tells an HTTP/1.1 client that a streamed body is whole; an HTTP/1.0 client reads until the connection ends"""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "streams.yus"
            source.write_text(STREAMS, encoding="utf-8")
            built = subprocess.run([str(ROOT / "bootstrap/yumic-seed"), "build", str(source), "-o", folder + "/streams", "--profile=v3"], capture_output=True, text=True, timeout=600)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            server = subprocess.Popen([folder + "/streams"], env={"PORT": "0"}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            try:
                port = int(server.stdout.readline().strip().rsplit(":", 1)[1])

                def ask(line):
                    with socket.create_connection(("127.0.0.1", port), 10) as s:
                        s.sendall((line + "\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n" % port).encode())
                        data = b""
                        while piece := s.recv(65536):
                            data += piece
                    head, _, body = data.partition(b"\r\n\r\n")
                    names = dict(line.lower().split(": ", 1) for line in head.decode().split("\r\n")[1:])
                    return names.get("transfer-encoding"), names.get("content-length"), body
                self.assertEqual(ask("GET /stream HTTP/1.1"), ("chunked", None, b"2\r\nab\r\n3\r\ncde\r\n0\r\n\r\n"))        # an empty piece is not the end
                self.assertEqual(ask("GET /stream HTTP/1.0"), (None, None, b"abcde"))
                self.assertEqual(ask("HEAD /stream HTTP/1.1"), ("chunked", None, b""))
                self.assertEqual(ask("GET /broken HTTP/1.1"), ("chunked", None, b"4\r\nhalf\r\n"))                             # no last chunk: the client sees that it is cut
                for version in ("1.0", "1.1"):
                    self.assertEqual(ask("GET /known HTTP/" + version), (None, "5", b"known"))
            finally:
                server.kill()
                server.wait()
                server.stdout.close()


class TestLoad(Case):
    def test_200_clients_at_the_same_instant_with_keep_alive_and_mixed_routes(self):
        n = 200
        barrier = threading.Barrier(n)
        verdict = [None] * n
        times = [0.0] * n
        fds0 = self.web.fds()

        def client(i):
            try:
                c = http.client.HTTPConnection("127.0.0.1", self.web.port, timeout=120)
                barrier.wait(120)
                t0 = time.time()
                ok = []
                for k in range(5):                                                   # five requests on one keep-alive connection
                    c.request("GET", "/items/%d?k=%d" % (i, k))
                    r = c.getresponse()
                    d = json.loads(r.read())
                    ok.append(r.status == 200 and d["id"] == str(i) and d["q"]["k"] == [str(k)])
                c.request("POST", "/items", body=json.dumps({"name": "c%d" % i}).encode(), headers={"Content-Type": "application/json"})
                r = c.getresponse()
                ok.append(r.status == 201 and json.loads(r.read()) == {"created": "c%d" % i})
                c.request("GET", "/boom")
                r = c.getresponse()
                r.read()
                ok.append(r.status == 500)
                c.close()
                verdict[i] = ok
                times[i] = time.time() - t0
            except Exception as e:
                verdict[i] = [repr(e)]

        threads = [threading.Thread(target=client, args=(i,)) for i in range(n)]
        t0 = time.time()
        for t in threads:
            t.start()
        for t in threads:
            t.join(300)
        total = time.time() - t0
        bad = [(i, v) for i, v in enumerate(verdict) if v is None or not all(x is True for x in v)]
        self.assertEqual(bad[:5], [], "wrong answers (first 5 of %d)" % len(bad))
        self.assertIsNone(self.web.proc.poll())
        time.sleep(1.0)
        self.assertLessEqual(self.web.fds(), fds0 + 3)
        print("\n  std.web load: %d clients x 7 requests in %.1f s (%.0f requests/s client side), per-client median %.2f s max %.2f s"
              % (n, total, n * 7 / total, statistics.median(times), max(times)))


if __name__ == "__main__":
    unittest.main()

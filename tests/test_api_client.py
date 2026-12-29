"""ecosystem/api/client.yus: REST client over std.http.json -- base address, default headers, retries with back-off and Retry-After, pagination, checked answers.

One program runs under the Python reference (`yumiscript run`) and as a native ELF built by the seed compiler against a loopback HTTP server of this test (stdlib only);
the outputs must be equal.  The server counts the requests per path, so the number of tries is checked too.  The compiler is bootstrap/yumic-seed unless YUMIC names another one.
Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_api_client"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
COMPILER = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hits = {}
    lock = threading.Lock()

    def log_message(self, *args):
        pass

    def reply(self, status, payload, extra=None, raw=None):
        body = raw if raw is not None else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json" if raw is None else "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def handle_any(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        tag = self.headers.get("X-Run", "?")
        key = (tag, self.command, url.path)
        with self.lock:
            self.hits[key] = self.hits.get(key, 0) + 1
            n = self.hits[key]
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        path = url.path
        if path == "/v1/echo":
            return self.reply(200, {"method": self.command, "query": query, "auth": self.headers.get("Authorization"), "x": self.headers.get("X-Extra"),
                                    "body": json.loads(body) if body else None, "ctype": self.headers.get("Content-Type")})
        if path == "/v1/flaky":
            if n <= 2:
                return self.reply(500, {"error": "boom"})
            return self.reply(200, {"ok": True, "n": n})
        if path == "/v1/down":
            return self.reply(500, {"error": "boom"})
        if path == "/v1/limited":
            if n == 1:
                return self.reply(429, {"error": "slow down"}, {"Retry-After": "1"})
            return self.reply(200, {"ok": True})
        if path == "/v1/missing":
            return self.reply(404, {"error": "no such item"})
        if path in ("/v1/unsafe", "/v1/unsafe2"):
            if n <= 1:
                return self.reply(503, {"error": "later"})
            return self.reply(201, {"created": n})
        if path == "/v1/plain":
            return self.reply(200, None, raw=b"just text")
        if path == "/v1/pages":
            page = int(query.get("page", "1"))
            items = [{"id": page * 10 + i} for i in range(2)] if page <= 3 else []
            return self.reply(200, {"items": items})
        if path == "/v1/cursor":
            cur = query.get("cursor")
            nxt = {None: "c2", "c2": "c3", "c3": None}[cur]
            return self.reply(200, {"data": [cur or "first"], "next_cursor": nxt})
        if path == "/v1/badpages":
            return self.reply(200, {"nothing": 1})
        return self.reply(404, {"error": "unknown"})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any


PROGRAM = '''import "%(module)s" as api

fn show(label, r) {
    print(label + " ok=" + str(r["ok"]) + " status=" + str(r["status"]) + " attempts=" + str(r["attempts"]) + " json=" + str(r["json"]))
}
fn attempt(label, f) {
    try { f() } catch e { print(label + ": " + str(e)) }
}
let c = api.client("http://127.0.0.1:%(port)d/v1/", {"Authorization": "Bearer t", "X-Run": "%(tag)s"}, 5, 2, 0.05)
show("echo", api.get(c, "/echo", {"a": 1, "b": "x y"}, {"X-Extra": "e"}))
show("post", api.post(c, "/echo", {"k": [1, 2]}))
show("put", api.put(c, "/echo", {"k": 1}))
show("patch", api.patch(c, "/echo", {"k": 2}))
show("delete", api.delete(c, "/echo", {"d": 1}))
show("flaky", api.get(c, "/flaky"))
show("limited", api.get(c, "/limited"))
let m = api.get(c, "/missing")
show("missing", m)
attempt("must", fn() => api.must(m))
show("plain", api.get(c, "/plain"))
show("unsafe", api.post(c, "/unsafe", {"x": 1}))
let u = api.client("http://127.0.0.1:%(port)d/v1", {"X-Run": "%(tag)s"}, 5, 2, 0.05, true)
show("unsafe retried", api.post(u, "/unsafe2", {"x": 1}))
let fast = api.client("http://127.0.0.1:%(port)d/v1", {"X-Run": "%(tag)s"}, 5, 0, 0.05)
show("no retries", api.get(fast, "/down"))
print(api.paginate_page(c, "/pages", {"size": 2}, "items"))
print(api.paginate_cursor(c, "/cursor", null, "data", "next_cursor", "cursor"))
attempt("badpages", fn() => api.paginate_page(c, "/badpages", null, "items"))
attempt("too many", fn() => api.paginate_page(c, "/pages", null, "items", "page", 1, 2))
attempt("not ok", fn() => api.paginate_page(c, "/missing", null, "items"))
let item = api.must(api.get(c, "/pages", {"page": 1}))
print(api.check(item, {"items": [{"id": "int"}]}))
attempt("check type", fn() => api.check(item, {"items": [{"id": "str"}]}))
attempt("check missing", fn() => api.check(item, {"items": [{"id": "int", "name": "str"}]}))
print(api.check(item, {"items": [{"id": "int", "name?": "str"}]}))
attempt("check shape", fn() => api.check(1, 5))
attempt("bad path", fn() => api.get(c, "items"))
attempt("bad base", fn() => api.client("ftp://x"))
attempt("bad retries", fn() => api.client("http://127.0.0.1:1", null, 5, 99))
let dead = api.client("http://127.0.0.1:1/v1", null, 2, 1, 0.01)
attempt("refused", fn() => api.get(dead, "/x"))
print("done")
'''

EXPECTED = """echo ok=true status=200 attempts=1 json={method: GET, query: {a: 1, b: x y}, auth: Bearer t, x: e, body: null, ctype: null}
post ok=true status=200 attempts=1 json={method: POST, query: {}, auth: Bearer t, x: null, body: {k: [1, 2]}, ctype: application/json}
put ok=true status=200 attempts=1 json={method: PUT, query: {}, auth: Bearer t, x: null, body: {k: 1}, ctype: application/json}
patch ok=true status=200 attempts=1 json={method: PATCH, query: {}, auth: Bearer t, x: null, body: {k: 2}, ctype: application/json}
delete ok=true status=200 attempts=1 json={method: DELETE, query: {d: 1}, auth: Bearer t, x: null, body: null, ctype: null}
flaky ok=true status=200 attempts=3 json={ok: true, n: 3}
limited ok=true status=200 attempts=2 json={ok: true}
missing ok=false status=404 attempts=1 json={error: no such item}
must: std.api: HTTP 404 on GET /missing: {"error": "no such item"}
plain ok=true status=200 attempts=1 json=null
unsafe ok=false status=503 attempts=1 json={error: later}
unsafe retried ok=true status=201 attempts=2 json={created: 2}
no retries ok=false status=500 attempts=1 json={error: boom}
[{id: 10}, {id: 11}, {id: 20}, {id: 21}, {id: 30}, {id: 31}]
[first, c2, c3]
badpages: std.api.paginate_page: the answer has no list under "items"
too many: std.api.paginate_page: more than 2 pages
not ok: std.api: HTTP 404 on GET /missing: {"error": "no such item"}
{items: [{id: 10}, {id: 11}]}
check type: std.api.check: $.items[0].id: expected str, got int
check missing: std.api.check: $.items[0].name: missing
{items: [{id: 10}, {id: 11}]}
check shape: std.api.check: a shape is a type name, a one-element list or a map
bad path: std.api.request: the path must start with /
bad base: std.api.client: base must start with http:// or https://
bad retries: std.api.client: retries must be an integer in 0..10
refused: std.http.json: ValueError
done
"""


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]
        cls.tmp = Path(tempfile.mkdtemp(prefix="apiclient_"))
        module = os.path.relpath(ROOT / "ecosystem" / "api" / "client.yus", cls.tmp)
        cls.out = {}
        for tag in ("ref", "nat"):
            src = cls.tmp / ("prog_%s.yus" % tag)
            src.write_text(PROGRAM % {"module": module, "port": cls.port, "tag": tag}, encoding="utf-8")
            if tag == "ref":
                cls.out[tag] = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, cwd=cls.tmp,
                                              env=dict(os.environ, PYTHONPATH=str(ROOT)), timeout=300)
            else:
                built = subprocess.run([COMPILER, "build", str(src), "-o", str(cls.tmp / "prog_nat"), "--profile=v3", "--absolute-paths"], capture_output=True, text=True, timeout=1200)
                assert built.returncode == 0, built.stderr[-800:] + built.stdout[-800:]
                cls.out[tag] = subprocess.run([str(cls.tmp / "prog_nat")], capture_output=True, text=True, cwd=cls.tmp, env={}, timeout=300)

    @staticmethod
    def plain(text):
        """the error texts without their `file:line:col: ` (EXPECTED is written without positions)"""
        return re.sub(r"/\S+\.yus:\d+:\d+: ", "", text)

    def test_reference(self):
        self.maxDiff = None
        self.assertEqual(self.out["ref"].returncode, 0, self.out["ref"].stderr)
        self.assertEqual(self.plain(self.out["ref"].stdout), EXPECTED)

    def test_native_equals_reference(self):
        self.maxDiff = None
        self.assertEqual(self.out["nat"].returncode, 0, self.out["nat"].stderr)
        # full texts, positions included: both name the library's call site by its real path (the native build with --absolute-paths, as `yumiscript run`)
        self.assertEqual(self.out["nat"].stdout, self.out["ref"].stdout)

    def test_try_counts_on_the_server(self):
        for tag in ("ref", "nat"):
            self.assertEqual(Handler.hits[(tag, "GET", "/v1/flaky")], 3)
            self.assertEqual(Handler.hits[(tag, "GET", "/v1/down")], 1)
            self.assertEqual(Handler.hits[(tag, "GET", "/v1/limited")], 2)
            self.assertEqual(Handler.hits[(tag, "POST", "/v1/unsafe")], 1)  # no retry without retry_unsafe
            self.assertEqual(Handler.hits[(tag, "POST", "/v1/unsafe2")], 2)  # one retry with it


if __name__ == "__main__":
    unittest.main()

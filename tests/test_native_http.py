"""Stage G, round 15: native std.http (selfhost/std/http.yus: request, json, quote, unquote) over std.net and the yhp-tls helper.

The same program is run by the Python reference (urllib / http.client underneath) and by the native build (normal and, for the small ones, GC stress) against a loopback
server that lives in this process (no external network): stdout, exit status and the first line of stderr must agree.  The server answers canned bytes (framing,
chunked, truncated and broken answers), echoes the request it received (request line, headers, body: the reference's urllib is the oracle for what is sent), or
stalls (time-outs).  For https:// a local TLS server with a throw-away certificate is used; both sides trust it through SSL_CERT_FILE (the reference's ssl module and the Go
helper both read it).  The helper is built here with `go build` (as experiments/syslib/helpers/build.sh does); without Go the helper tests are SKIPPED with that reason (a skip
is not a pass).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_http
"""
import json
import os
import re
import shutil
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

import syshelpers
from test_native_backend import EMPTY_ENV, check_elf, run_reference
from test_native_classes import ClassCase
from test_native_v3 import first_line, same_text, strip_positions
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

ROOT = Path(__file__).resolve().parent.parent
HELPER_SOURCE = ROOT / "experiments" / "syslib" / "helpers" / "tls_pipe.go"
BUILT = {}
HTTP_DATE = re.compile(r"[A-Z][a-z]{2}, \d\d [A-Z][a-z]{2} \d{4} \d\d:\d\d:\d\d GMT")


def mask_date(text):
    """The loopback server stamps a Date header with the current second; the reference and the native run happen seconds apart."""
    return HTTP_DATE.sub("DATE", text)


def helper_dir():
    """The directory with yhp-tls, or (None, reason): the YumiScript program over the system `openssl s_client` (tests/syshelpers.py) unless
    YUMI_TEST_HELPERS=c asks for the legacy Go helper."""
    if "dir" not in BUILT and not syshelpers.legacy():
        BUILT["dir"] = syshelpers.build_dir()
    if "dir" not in BUILT:
        out = Path(tempfile.mkdtemp(prefix="yhp_tls_test_"))
        problem = None
        if shutil.which("go") is None:
            problem = "go is needed to build the TLS helper"
        else:
            env = dict(os.environ, CGO_ENABLED="0", GOCACHE=os.environ.get("GOCACHE", "/tmp/yhp-gocache"), GOFLAGS="-mod=mod")
            done = subprocess.run(["go", "build", "-trimpath", "-ldflags=-s -w", "-o", str(out / "yhp-tls"), "tls_pipe.go"], cwd=HELPER_SOURCE.parent,
                                  capture_output=True, text=True, env=env)
            if done.returncode:
                problem = "helper build failed: " + done.stderr[-300:]
        BUILT["dir"] = (out, problem)
    return BUILT["dir"]


def certificate():
    """(cert.pem, key.pem) for localhost / 127.0.0.1 / ::1, or (None, reason)."""
    if "cert" not in BUILT:
        out = Path(tempfile.mkdtemp(prefix="yhp_cert_"))
        if shutil.which("openssl") is None:
            BUILT["cert"] = (None, "openssl is needed to make a test certificate")
        else:
            done = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(out / "key.pem"), "-out", str(out / "cert.pem"),
                                   "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1"],
                                  capture_output=True, text=True)
            BUILT["cert"] = ((out / "cert.pem", out / "key.pem"), None) if done.returncode == 0 else (None, "openssl failed: " + done.stderr[-200:])
    return BUILT["cert"]


def reset(conn):
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    conn.close()


def stall(seconds):
    return lambda conn, request: time.sleep(seconds)


def partial_then_stall(conn, request):
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nab")
    time.sleep(3)


def read_request(conn):
    data = b""
    while b"\r\n\r\n" not in data:
        more = conn.recv(65536)
        if not more:
            return data, b""
        data += more
    head, _, rest = data.partition(b"\r\n\r\n")
    length = 0
    chunked = False
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value.strip() or 0)
        if name.strip().lower() == b"transfer-encoding":
            chunked = True
    while len(rest) < length:
        more = conn.recv(65536)
        if not more:
            break
        rest += more
    return head, rest


def echo(conn, request):
    """Send back what the client sent (request line, headers in order, body), without the User-Agent (it names the client)."""
    head, body = request if isinstance(request, tuple) else (request, b"")
    lines = [line for line in head.split(b"\r\n") if not line.lower().startswith(b"user-agent:")]
    text = b"\n".join(lines).decode("latin-1").encode("ascii", "backslashreplace") + b"\nBODY=" + body
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: " + str(len(text)).encode() + b"\r\nX-Echo: yes\r\n\r\n" + text)


def json_reply(conn, request):
    head, body = request
    text = json.dumps({"method": head.split(b" ")[0].decode(), "target": head.split(b" ")[1].decode(), "body": body.decode("utf-8", "replace")}).encode()
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + str(len(text)).encode() + b"\r\n\r\n" + text)


UTF_BODY = "\u043f\u0440\u0438\u0432\u0435\u0442 \u00e9\u4e16".encode("utf-8")
ROUTES = {
    "/short": b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nabc",
    "/chunkshort": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n",
    "/chunkbad": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nZZ\r\nhello\r\n0\r\n\r\n",
    "/chunk": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nX: y\r\n\r\n5;ext=1\r\nhello\r\n6\r\n world\r\n0\r\nTrail: 1\r\n\r\n",
    "/nolen": b"HTTP/1.0 200 OK\r\nX-A: 1\r\n\r\nuntil close",
    "/badstatus": b"FOO 200 OK\r\n\r\n",
    "/badstatus2": b"HTTP/1.1 abc OK\r\n\r\n",
    "/status99": b"HTTP/1.1 99 X\r\n\r\n",
    "/h2": b"HTTP/2.0 200 OK\r\nContent-Length: 0\r\n\r\n",
    "/empty": b"",
    "/slow": partial_then_stall,
    "/slowhead": stall(3),
    "/dups": b"HTTP/1.1 200 OK\r\nSet-Cookie: a=1\r\nX-B: 1\r\nset-cookie: b=2\r\nSet-Cookie: c=3\r\nContent-Length: 2\r\n\r\nok",
    "/pad": b"HTTP/1.1 200 OK\r\nX-Pad:   padded value  \t\r\nX-Fold: a\r\n  b\r\nContent-Length: 0\r\n\r\n",
    "/nocolon": b"HTTP/1.1 200 OK\r\nX-A: 1\r\nbad line\r\nX-B: 2\r\nContent-Length: 0\r\n\r\n",
    "/cont": b"HTTP/1.1 100 Continue\r\nX-I: 1\r\n\r\nHTTP/1.1 201 Created\r\nContent-Length: 2\r\n\r\nok",
    "/204": b"HTTP/1.1 204 No Content\r\nContent-Length: 5\r\n\r\nhello",
    "/head": b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello",
    "/redir": b"HTTP/1.1 302 Found\r\nLocation: /x\r\nContent-Length: 3\r\n\r\nabc",
    "/404": b"HTTP/1.1 404 Not Found\r\nContent-Length: 3\r\n\r\nnop",
    "/500": b"HTTP/1.1 500 Oops\r\nContent-Length: 0\r\n\r\n",
    "/badutf": b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n\xff\xfe",
    "/utf": b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nX-Name: caf\xe9\r\n\r\n" % len(UTF_BODY) + UTF_BODY,
    "/neglen": b"HTTP/1.1 200 OK\r\nContent-Length: -5\r\n\r\nabc",
    "/junklen": b"HTTP/1.1 200 OK\r\nContent-Length: abc\r\n\r\nabc",
    "/bothlen": b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n",
    "/longline": b"HTTP/1.1 200 OK\r\nX: " + b"a" * 70000 + b"\r\n\r\n",
    "/manyh": b"HTTP/1.1 200 OK\r\n" + b"".join(b"X%d: 1\r\n" % i for i in range(120)) + b"Content-Length: 0\r\n\r\n",
    "/lf": b"HTTP/1.1 200 OK\nX-A: 1\nContent-Length: 2\n\nok",
    "/rst": reset,
    "/big": b"HTTP/1.1 200 OK\r\nContent-Length: 9000000\r\n\r\n" + b"a" * 9000000,
    "/bom": b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\n\xef\xbb\xbfabc",
    "/echo": echo,
    "/": echo,
    "/json": json_reply,
    "/jsonbad": b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 5\r\n\r\n{oops",
    "/jsonplus": b'HTTP/1.1 200 OK\r\nContent-Type: Application/Problem+JSON; charset=x\r\nContent-Length: 12\r\n\r\n{"a": [1,2]}',
    "/jsonempty": b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 0\r\n\r\n",
    "/jsonnan": b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 3\r\n\r\nNaN",
    "/jsondeep": b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2002\r\n\r\n" + b"[" * 1000 + b"]" * 1000 + b" " * 2,
    "/jsontext": b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 4\r\n\r\n\"hi\"",
    "/jsonhtml": b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 2\r\n\r\n{}',
}


class Server:
    """A loopback server: ROUTES by path (canned bytes or a function of (connection, request)); one thread per connection."""

    def __init__(self, family=socket.AF_INET, tls=None):
        self.sock = socket.socket(family)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("::1" if family == socket.AF_INET6 else "127.0.0.1", 0))
        self.sock.listen(64)
        self.port = self.sock.getsockname()[1]
        self.context = None
        if tls:
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.context.load_cert_chain(str(tls[0]), str(tls[1]))
        self.seen = []
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(conn,), daemon=True).start()

    def handle(self, conn):
        try:
            conn.settimeout(8)
            if self.context:
                conn = self.context.wrap_socket(conn, server_side=True)
            head, body = read_request(conn)
            parts = head.split(b" ")
            path = parts[1].decode("latin-1").split("?")[0] if len(parts) > 1 else ""
            route = ROUTES.get(path)
            if callable(route):
                route(conn, (head, body))
            elif route is not None:
                conn.sendall(route)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def close(self):
        self.sock.close()


class HttpCase(ClassCase):
    server = None
    extra_env = {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = Server()

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        super().tearDownClass()

    def reference(self, source):
        env = dict(os.environ, **self.extra_env)
        return subprocess.run(["python3", str(ROOT / "yumiscript.py"), "run", str(source)], capture_output=True, text=True, cwd=ROOT, timeout=600, env=env)

    def run_with_stress(self, binary, stress):
        env = dict(EMPTY_ENV, **self.extra_env)
        if stress:
            env["YUMI_GC_STRESS"] = str(stress)
        return subprocess.run([str(binary)], capture_output=True, text=True, env=env, cwd="/", timeout=300)

    def same(self, text, name, stress=(None, 3), status=0):
        """Reference and native run the same program (after substituting PORT); both are compared on stdout, status and the first stderr line."""
        text = text.replace("PORT", str(self.server.port))
        source = self.snippet(text, name)
        reference = self.reference(source)
        self.assertEqual(reference.returncode, status, "reference: " + reference.stderr[:300])
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        for s in stress:
            native = self.run_with_stress(binary, s)
            self.assertEqual(mask_date(same_text(native.stdout)), mask_date(same_text(reference.stdout)), "%s stress=%s" % (name, s))
            self.assertEqual(native.returncode, reference.returncode, native.stderr[:300])
            self.assertEqual(same_text(first_line(native.stderr)), same_text(first_line(reference.stderr)))
        return reference


def probe(items):
    """A program that requests every path (or (method, path) pair) and prints the status, headers and body (or the error)."""
    lines = ["import std.http as http", "import std.string as string", "fn cut(s) {\n  if len(s) > 40 { return string.slice(s, 0, 40) }\n  return s\n}"]
    for item in items:
        method, path = item if isinstance(item, tuple) else ("GET", item)
        lines.append('try { let r = http.request("%s", "http://127.0.0.1:PORT%s", null, null, 1)\n  print("%s", r["status"], r["headers"], len(r["body"]), cut(r["body"])) } catch e { print("%s", e) }' % (method, path, path, path))
    return "\n".join(lines) + "\n"


class QuoteTests(HttpCase):
    def test_quote_and_unquote_match_the_reference(self):
        text = r'''import std.http as http
for s in ["", "a b/c", "café 世界", "~_.-", "100%", "\u0000\n\"'<>"] {
    print(http.quote(s), http.unquote(http.quote(s)))
}
for s in ["a%20b", "%C3%A9", "%E4%B8%96%E7%95%8C", "%ZZ", "%e", "%", "%%41", "%41%", "%C3", "%C3%", "%C3x", "%E2%82", "%E2%82A", "%F0%9F%98%80", "%ED%A0%80", "%C0%80", "%FF", "a%00b", "é%C3%A9", "%C3é", "x%2", "%2g", "café", "+"] {
    print(s, "->", http.unquote(s))
}
for v in [5, null, [1], {}, true] {
    try { print(http.quote(v)) } catch e { print("q", e) }
    try { print(http.unquote(v)) } catch e { print("u", e) }
}
'''
        done = self.same(text, "http_quote")
        self.assertIn("%C3%A9", done.stdout)


class ArgumentTests(HttpCase):
    def test_argument_checks_match_the_reference(self):
        text = r'''import std.http as http
let u = "http://127.0.0.1:1/"
let cases = [
    ["FOO", u, null, null, 1], ["get", u, null, null, 1], [[1], u, null, null, 1], [{}, u, null, null, 1], [5, u, null, null, 1], [null, u, null, null, 1],
    ["GET", u, null, null, 0], ["GET", u, null, null, -1], ["GET", u, null, null, 121], ["GET", u, null, null, "x"], ["GET", u, null, null, true], ["GET", u, null, null, null],
    ["GET", u, null, null, 120.5], ["GET", u, null, null, 0.5],
    ["GET", "ftp://x/", null, null, 1], ["GET", "x", null, null, 1], ["GET", "", null, null, 1], ["GET", "http://", null, null, 1], ["GET", "http:///x", null, null, 1],
    ["GET", "http://u@127.0.0.1:1/", null, null, 1], ["GET", "http://u:p@127.0.0.1:1/", null, null, 1], ["GET", "http://@127.0.0.1:1/", null, null, 1],
    ["GET", "//127.0.0.1:1/", null, null, 1], ["GET", "http:127.0.0.1:1/", null, null, 1], ["GET", "http://[::1/", null, null, 1], ["GET", "http://::1]/", null, null, 1],
    ["GET", 5, null, null, 1], ["GET", 0, null, null, 1], ["GET", [], null, null, 1], ["GET", {}, null, null, 1], ["GET", [1], null, null, 1], ["GET", 0.0, null, null, 1], ["GET", false, null, null, 1], ["GET", null, null, null, 1], ["GET", true, null, null, 1], ["GET", 1.5, null, null, 1],
    ["GET", u, 5, null, 1], ["GET", u, [1], null, 1], ["GET", u, {}, null, 1],
    ["GET", u, null, 5, 1], ["GET", u, null, [1], 1], ["GET", u, null, {"a": 1}, 1], ["GET", u, null, {1: "a"}, 1], ["GET", u, null, {"a": null}, 1],
    ["GET", "http://127.0.0.1:x/", null, null, 1], ["GET", "http://127.0.0.1:99999/", null, null, 1], ["GET", "http://127.0.0.1:65536/", null, null, 1], ["GET", "http://127.0.0.1:1234567/", null, null, 1], ["GET", "http://127.0.0.1:/", null, null, 1], ["GET", "http://127.0.0.1:0/", null, null, 1],
    ["GET", "http://127.0.0.1:1/a b", null, null, 1], ["GET", "http://127.0.0.1:1/é", null, null, 1], ["GET", "http://127.0.0.1:1/a\u007fb", null, null, 1],
    ["GET", u, null, {"a:b": "c"}, 1], ["GET", u, null, {"": "c"}, 1], ["GET", u, null, {" a": "c"}, 1], ["GET", u, null, {":a": "c"}, 1], ["GET", u, null, {"a\nb": "c"}, 1],
    ["GET", u, null, {"a": "b\nc"}, 1], ["GET", u, null, {"a": "b\r\n c"}, 1], ["GET", u, null, {"a": "b\rc"}, 1], ["GET", u, null, {"a": "bé"}, 1], ["GET", u, null, {"a": "b世"}, 1],
    ["GET", u, null, {"é": "b"}, 1],
]
for c in cases {
    try {
        print(c, "->", http.request(c[0], c[1], c[2], c[3], c[4]))
    } catch e {
        print(c, "->", e)
    }
}
try { print(http.json("GET", u, null, 5)) } catch e { print("j1", e) }
try { print(http.json("GET", u, null, null, 5)) } catch e { print("j2", e) }
try { print(http.json("GET", 5, null, {"a": 1})) } catch e { print("j3", e) }
try { print(http.json("GET", u, null, null, null, 0)) } catch e { print("j4", e) }
try { print(http.json("NOPE", u)) } catch e { print("j5", e) }
try { print(http.json("GET", u, {"a": 1})) } catch e { print("j6", e) }
try { print(http.json("POST", u, {"a": 1})) } catch e { print("j7", e) }
'''
        done = self.same(text, "http_args")
        self.assertIn("ValueError", done.stdout)
        self.assertIn("InvalidURL", done.stdout)
        self.assertIn("AttributeError", done.stdout)
        self.assertIn("TypeError", done.stdout)


class WireTests(HttpCase):
    def test_answers_match_the_reference(self):
        paths = [p for p in ROUTES if p not in ("/echo", "/json", "/slow", "/slowhead", "/big") and not p.startswith("/json")]
        text = probe(paths)
        done = self.same(text, "http_answers")
        for expected in ("IncompleteRead", "BadStatusLine", "UnknownProtocol", "LineTooLong", "HTTPException", "UnicodeDecodeError"):
            self.assertIn(expected, done.stdout)

    def test_head_and_other_methods(self):
        text = probe([("HEAD", "/head"), ("HEAD", "/204"), ("HEAD", "/404"), ("HEAD", "/redir"), ("DELETE", "/404"), ("DELETE", "/redir"), ("OPTIONS", "/head"), ("GET", "/head")])
        self.same(text, "http_methods")

    def test_timeouts_before_and_after_the_headers(self):
        text = probe(["/slowhead", "/slow"])
        started = time.time()
        done = self.same(text, "http_timeouts", stress=(None,))
        self.assertIn("TimeoutError", done.stdout)
        self.assertIn("ValueError", done.stdout)
        self.assertGreater(time.time() - started, 2)

    def test_response_over_8_mib_is_refused(self):
        self.same(probe(["/big"]), "http_big", stress=(None,))

    def test_connection_refused_and_reset(self):
        text = 'import std.http as http\ntry { http.request("GET", "http://127.0.0.1:1/") } catch e { print(e) }\ntry { http.request("GET", "http://localhost:1/") } catch e { print(e) }\n'
        self.same(text, "http_refused")

    def test_server_closes_without_a_word(self):
        self.same(probe(["/empty", "/rst", "/nothing"]), "http_closed")


class RequestTests(HttpCase):
    def test_what_is_sent_matches_urllib(self):
        text = r'''import std.http as http
let U = "http://127.0.0.1:PORT"
fn show(label, r) { print(label, r["status"], r["headers"]); print(r["body"]) }
show("get", http.request("GET", U + "/echo"))
show("query", http.request("GET", U + "/echo?a=1&b=%20x#frag"))
show("nopath", http.request("GET", "http://127.0.0.1:PORT?x=1"))
show("upper", http.request("GET", "HTTP://127.0.0.1:PORT/echo"))
show("post", http.request("POST", U + "/echo", "hello é world"))
show("empty", http.request("POST", U + "/echo", ""))
show("put0", http.request("PUT", U + "/echo"))
show("patch0", http.request("PATCH", U + "/echo"))
show("delete", http.request("DELETE", U + "/echo"))
show("options", http.request("OPTIONS", U + "/echo"))
show("headers", http.request("GET", U + "/echo", null, {"x-custom-THING": "a", "Accept": "text/plain", "ACCEPT-language": "ru", "X-Num2x": "1"}))
show("dup", http.request("GET", U + "/echo", null, {"x-a": "1", "X-A": "2", "X-b": "3"}))
show("ctype", http.request("POST", U + "/echo", "{}", {"content-type": "application/json"}))
show("clen", http.request("POST", U + "/echo", "abcdef", {"Content-Length": "6"}))
show("host", http.request("GET", U + "/echo", null, {"host": "example.test"}))
show("agent", http.request("GET", U + "/echo", null, {"User-Agent": "mine"}))
show("conn", http.request("GET", U + "/echo", null, {"Connection": "keep-alive"}))
show("accenc", http.request("GET", U + "/echo", null, {"Accept-Encoding": "gzip"}))
show("value", http.request("GET", U + "/echo", null, {"X-V": "  padded  ", "X-F": "a\r\n b", "X-L": "café"}))
show("float", http.request("GET", U + "/echo", null, null, 2.5))
show("int", http.request("GET", U + "/echo", null, null, 120))
show("percent", http.request("GET", U + "/echo?p=%2Fx&q=%C3%A9"))
var big = ""
var i = 0
while i < 700 { big = big + "0123456789" * 10 ; i = i + 1 }
show("long", http.request("POST", U + "/echo", big))
'''
        done = self.same(text, "http_sent")
        self.assertIn("Accept-Encoding: identity", done.stdout)

    def test_unicode_body_and_headers_round_trip(self):
        self.same(probe(["/utf"]), "http_utf")


class JsonTests(HttpCase):
    def test_json_matches_the_reference(self):
        text = r'''import std.http as http
let U = "http://127.0.0.1:PORT"
fn show(r) { print(r["status"], r["headers"], r["body"], r["json"]) }
show(http.json("GET", U + "/json"))
show(http.json("POST", U + "/json", {"a": [1, 2.5, null, true, "é"], "b": {"c": "d"}}))
show(http.json("GET", U + "/json", null, {"q": "a b&c", "n": 5, "f": 1.5, "t": true, "z": null, "l": [1, "x y"], "e": []}))
show(http.json("GET", U + "/json?k=v", null, {"q": "1"}))
show(http.json("GET", U + "/json?k=v#frag", null, {}))
show(http.json("GET", U + "/json?", null, {"é": "é"}))
show(http.json("GET", U + "/json", null, null, {"X-One": "1", "Accept": "text/x"}))
show(http.json("POST", U + "/json", "just text", null, {"content-type": "x/y"}))
show(http.json("GET", U + "/jsonplus"))
show(http.json("GET", U + "/jsonempty"))
show(http.json("GET", U + "/jsonhtml"))
try { show(http.json("GET", U + "/jsonbad")) } catch e { print("bad", e) }
try { show(http.json("GET", U + "/jsonnan")) } catch e { print("nan", e) }
try { show(http.json("GET", U + "/jsondeep")) } catch e { print("deep", e) }
show(http.json("GET", U + "/jsontext"))
try { show(http.json("GET", U + "/nothing")) } catch e { print("nothing", e) }
try { show(http.json("GET", "http://127.0.0.1:1/")) } catch e { print("refused", e) }
try { show(http.json("GET", U + "/json", null, {"m": {"a": 1}})) } catch e { print("m", e) }
'''
        done = self.same(text, "http_json")
        self.assertIn("application/json", done.stdout)


class HelperCase(HttpCase):
    """https:// and names go through yhp-tls."""

    def setUp(self):
        super().setUp()
        out, problem = helper_dir()
        if problem:
            self.skipTest(problem)
        # replace atomically: a helper still exiting from the previous test keeps the old file busy (ETXTBSY on an in-place copy)
        staged = self.tmp / ("yhp-tls.%d.tmp" % os.getpid())
        shutil.copy(out / "yhp-tls", staged)
        os.replace(staged, self.tmp / "yhp-tls")


class HttpsTests(HelperCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cert, cls.problem = certificate()
        cls.secure = Server(tls=cls.cert) if cls.cert else None
        cls.extra_env = {"SSL_CERT_FILE": str(cls.cert[0])} if cls.cert else {}

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        if cls.secure:
            cls.secure.close()

    def setUp(self):
        super().setUp()
        if not self.cert:
            self.skipTest(self.problem)

    def test_https_matches_the_reference(self):
        text = r'''import std.http as http
let S = "https://localhost:SPORT"
let T = "https://127.0.0.1:SPORT"
fn show(label, r) { print(label, r["status"], r["headers"]); print(r["body"]) }
show("get", http.request("GET", S + "/echo"))
show("ip", http.request("GET", T + "/echo?x=1"))
show("post", http.request("POST", S + "/echo", "body é", {"X-A": "b"}))
show("json", http.json("POST", S + "/json", {"k": [1, 2]}, {"q": "v"}))
show("redir", http.request("GET", S + "/redir"))
show("chunk", http.request("GET", S + "/chunk"))
show("nolen", http.request("GET", S + "/nolen"))
show("dups", http.request("GET", S + "/dups"))
try { http.request("GET", S + "/badutf") } catch e { print("bad", e) }
try { http.request("GET", S + "/short") } catch e { print("short", e) }
try { print(http.request("GET", "https://localhost:1/")) } catch e { print("refused", e) }
'''.replace("SPORT", str(self.secure.port))
        done = self.same(text, "https_main")
        self.assertIn("BODY=body", done.stdout)

    def test_an_untrusted_certificate_is_refused(self):
        # no SSL_CERT_FILE: the throw-away certificate is not a trusted root for either side
        text = 'import std.http as http\ntry { print(http.request("GET", "https://localhost:%d/echo")) } catch e { print(e) }\n' % self.secure.port
        source = self.snippet(text, "https_untrusted")
        reference = run_reference(source)
        binary = self.build_v3(source, "https_untrusted")
        native = subprocess.run([str(binary)], capture_output=True, text=True, env=EMPTY_ENV, cwd="/", timeout=60)
        self.assertEqual(mask_date(same_text(native.stdout)), mask_date(same_text(reference.stdout)))
        self.assertIn("std.http.request: ValueError", native.stdout)

    def test_wrong_host_name_is_refused(self):
        text = 'import std.http as http\ntry { print(http.request("GET", "https://127.0.0.2:%d/echo")) } catch e { print(e) }\n' % self.secure.port
        self.same(text, "https_wrong_host")


class PlainThroughHelperTests(HelperCase):
    def test_http_to_a_host_name_goes_through_the_helper(self):
        """G.7 follow-up: plain http to a NAME is resolved by the system program getent (helpers.resolve_ipv4) and connects directly; here the name comes from a
        hosts file given by YUMI_HOSTS_FILE (so the test always runs, no SKIP), the reference runs the same program with `localhost`."""
        name = "yumiscript-plain.test"
        hosts = self.tmp / "hosts"
        hosts.write_text("# test hosts file\n127.0.0.1\tlocalhost\n127.0.0.1   %s other.test # trailing comment\n" % name)
        template = ('import std.http as http\nlet r = http.request("GET", "http://%s:PORT/echo?z=1")\nprint(r["status"], r["headers"])\nprint(r["body"])\n'
                    'try { http.request("GET", "http://%s:PORT/short") } catch e { print(e) }\nprint(http.request("GET", "http://%s:PORT/chunk")["body"])\n'
                    'print(http.request("GET", "http://%s:PORT/nolen")["body"])\n')
        port = str(self.server.port)
        reference_source = self.snippet((template % (("localhost",) * 4)).replace("PORT", port), "plain_name_ref")
        reference = self.reference(reference_source)
        self.assertEqual(reference.returncode, 0, reference.stderr[:300])
        native_source = self.snippet((template % ((name,) * 4)).replace("PORT", port), "plain_name")
        binary = self.build_v3(native_source, "plain_name")
        env = dict(EMPTY_ENV, YUMI_HOSTS_FILE=str(hosts))
        for stress in (None, 3):
            if stress:
                env["YUMI_GC_STRESS"] = str(stress)
            native = subprocess.run([str(binary)], capture_output=True, text=True, env=env, cwd="/", timeout=300)
            self.assertEqual(native.returncode, 0, native.stderr[:300])
            # the echo server returns the Host header, so the length of the body (and its Content-Length) depends on the length of the name
            mask = lambda text: re.sub(r"Content-Length: \d+", "Content-Length: N", mask_date(text))
            self.assertEqual(mask(native.stdout.replace(name, "localhost")), mask(strip_positions(reference.stdout)))
        self.assertIn("Host: %s:" % name, native.stdout)

    def test_unresolvable_name_is_a_named_error(self):
        text = 'import std.http as http\ntry { http.request("GET", "http://no-such-host.invalid:1/") } catch e { print(e) }\n'
        binary = self.build_v3(self.snippet(text, "plain_unresolved"), "plain_unresolved")
        done = subprocess.run([str(binary)], capture_output=True, text=True, env=dict(EMPTY_ENV), cwd="/", timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[:300])
        self.assertIn("cannot resolve the host name no-such-host.invalid", done.stdout)


class MissingHelperTests(HttpCase):
    def test_https_without_the_helper_is_an_explicit_refusal(self):
        text = 'import std.http as http\ntry { http.request("GET", "https://localhost:1/") } catch e { print(e) }\ntry { http.request("GET", "http://example.invalid/") } catch e { print(e) }\ntry { http.json("GET", "https://localhost:1/") } catch e { print(e) }\n'
        source = self.snippet(text, "http_nohelper")
        binary = self.build_v3(source, "http_nohelper")
        (self.tmp / "nowhere").mkdir()
        moved = shutil.copy(binary, self.tmp / "nowhere" / "prog")
        done = self.run_with_stress(moved, None)
        self.assertEqual(done.returncode, 0)
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 3, done.stdout)
        self.assertTrue(_strip(lines[0]).startswith("std.http.request: helper yhp-tls not found; looked in: "), lines[0])
        self.assertIn("YUMI_HELPER_DIR", lines[0])
        # G.7: plain http to a name no longer needs the helper (the client resolves it with getent): the refusal is the named resolution error
        self.assertTrue(lines[1].startswith(f"{source}:3:7: std.http.request: cannot resolve the host name example.invalid"), lines[1])
        self.assertTrue(lines[2].startswith(f"{source}:4:7: std.http.json: helper yhp-tls not found"), lines[2])

    def test_helper_is_found_through_yumiscript_helper_dir(self):
        out, problem = helper_dir()
        if problem:
            self.skipTest(problem)
        text = 'import std.http as http\ntry { http.request("GET", "https://localhost:1/") } catch e { print(e) }\n'
        binary = self.build_v3(self.snippet(text, "http_helperdir"), "http_helperdir")
        (self.tmp / "elsewhere").mkdir()
        moved = shutil.copy(binary, self.tmp / "elsewhere" / "prog")
        env = dict(EMPTY_ENV, YUMI_HELPER_DIR=str(out))
        done = subprocess.run([str(moved)], capture_output=True, text=True, env=env, cwd="/", timeout=60)
        self.assertEqual(_strip(done.stdout).strip(), "std.http.request: ValueError")


if __name__ == "__main__":
    unittest.main()

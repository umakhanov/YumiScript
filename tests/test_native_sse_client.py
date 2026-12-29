"""Stage H: the Server-Sent Events client of ecosystem/websocket/sse_client.yus (connect, receive, last_id, close).

A native ELF built by the seed compiler reads event streams from a hand-written HTTP server of this test (stdlib only, loopback): plain and chunked bodies, events cut at
awkward byte positions (inside a UTF-8 character, between CR and LF, inside a chunk header), CR / LF / CRLF line ends, a byte-order mark, comments, multi-line data, ids,
retry, unknown fields, events without data, a pause longer than the client's timeout, refusals.  The client prints what it got and the transcript is compared with a fixed text.

The compiler is bootstrap/yumic-seed unless YUMIC names another one.  Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_native_sse_client"""
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")

HEAD = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"


def chunk(data):
    return b"%x\r\n" % len(data) + data + b"\r\n"


class Server:
    def __init__(self):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.port = self.listener.getsockname()[1]
        self.requests = []
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(conn,), daemon=True).start()

    def serve(self, s):
        s.settimeout(10)
        try:
            raw = b""
            while b"\r\n\r\n" not in raw:
                raw += s.recv(4096)
            first = raw.split(b"\r\n")[0].decode()
            self.requests.append(raw.decode())
            name = first.split(" ")[1].split("?")[0].strip("/")
            getattr(self, "do_" + name)(s)
        except (OSError, EOFError):
            pass
        finally:
            s.close()

    def do_plain(self, s):
        s.sendall(HEAD + b"Connection: close\r\n\r\n")
        s.sendall(b"\xef\xbb\xbf: a comment\r\ndata: one\r\n\r\n")
        s.sendall(b"event: tick\nid: 7\nretry: 1500\ndata: two\ndata:  three\n\n")
        s.sendall(b"data\n\n")  # an empty data line is an event with empty text
        s.sendall(b"event: nodata\n\n")  # nothing to dispatch
        s.sendall(b"foo: bar\rdata: cr line ends\r\r")
        s.sendall(b"id: bad\x00id\ndata: keeps the old id\n\n")
        s.sendall(b"data: unfinished")  # no blank line: never dispatched

    def do_chunked(self, s):
        s.sendall(HEAD + b"Transfer-Encoding: chunked\r\n\r\n")
        body = "data: héllo\n\ndata: wörld\r\nid: 9\r\n\r\ndata: end\n\n".encode()
        # cut every few bytes, also inside the UTF-8 characters and between CR and LF
        pieces = [body[i:i + 5] for i in range(0, len(body), 5)]
        for p in pieces:
            s.sendall(chunk(p))
            time.sleep(0.01)
        s.sendall(b"0\r\n\r\n")

    def do_slow(self, s):
        s.sendall(HEAD + b"Connection: close\r\n\r\n")
        s.sendall(b"data: first\n\n")
        time.sleep(0.8)
        s.sendall(b"data: second\n\n")

    def do_notfound(self, s):
        s.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")

    def do_wrongtype(self, s):
        s.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n<p>no</p>")

    def do_badutf8(self, s):
        s.sendall(HEAD + b"Connection: close\r\n\r\ndata: \xff\xfe\n\n")


PROGRAM = '''import "%(module)s" as sse
import "%(api)s" as api
import "%(live)s" as live

fn show(ev) {
    if ev["type"] == "event" { print("event " + ev["event"] + " [" + ev["data"] + "] id=" + str(ev["id"]) + " retry=" + str(ev["retry"])) }
    else { print(ev["type"]) }
}
fn attempt(label, f) {
    try { f() } catch e { print(label + ": " + str(e)) }
}
let base = "http://127.0.0.1:%(port)d"
let a = sse.connect(base + "/plain?x=1", {"Authorization": "Bearer t", "Last-Event-ID": "3"})
var i = 0
while i < 6 {
    show(sse.receive(a, 5))
    i = i + 1
}
print("last " + str(sse.last_id(a)) + " open " + str(sse.is_open(a)))
show(sse.receive(a, 5))
let c = sse.connect(base + "/chunked")
i = 0
while i < 4 {
    show(sse.receive(c, 5))
    i = i + 1
}
print("last " + str(sse.last_id(c)))
let s = sse.connect(base + "/slow")
show(sse.receive(s, 5))
show(sse.receive(s, 0.2))
show(sse.receive(s, 5))
show(sse.receive(s, 5))
sse.close(s)
sse.close(s)
attempt("404", fn() => sse.connect(base + "/notfound"))
attempt("type", fn() => sse.connect(base + "/wrongtype"))
let b = sse.connect(base + "/badutf8")
attempt("badutf8", fn() => sse.receive(b, 5))
let lc = api.client(base, {"X-Via": "live"})
let ls = live.stream(lc, "/plain")
show(sse.receive(ls, 5))
sse.close(ls)
attempt("https", fn() => sse.connect("https://127.0.0.1:1/x"))
attempt("name", fn() => sse.connect("http://example.org/x"))
attempt("scheme", fn() => sse.connect("ws://127.0.0.1:1/x"))
attempt("header", fn() => sse.connect(base + "/plain", {"Accept": "x"}))
attempt("timeout", fn() => sse.receive(s, 0))
print("done")
'''

EXPECTED_OUT = """event message [one] id=null retry=null
event tick [two
 three] id=7 retry=1500
event message [] id=7 retry=1500
event message [cr line ends] id=7 retry=1500
event message [keeps the old id] id=7 retry=1500
end
last 7 open false
end
event message [héllo] id=null retry=null
event message [wörld] id=9 retry=null
event message [end] id=9 retry=null
end
last 9
event message [first] id=null retry=null
timeout
event message [second] id=null retry=null
end
404: std.sse.connect: the server answered: HTTP/1.1 404 Not Found
type: std.sse.connect: the content type is not text/event-stream: text/html
badutf8: std.sse.receive: the stream is not valid UTF-8
event message [one] id=null retry=null
https: std.sse.connect: https:// needs the yhp-tls helper, which this client does not use yet (only http:// to localhost or an IPv4 address)
name: std.sse.connect: host names need the yhp-tls helper, which this client does not use yet (use localhost or an IPv4 address)
scheme: std.sse.connect: the url must start with http://
header: std.sse.connect: the header Accept is set by the client
timeout: std.sse.receive: timeout must be a number of seconds in (0, 3600]
done
"""


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server()
        cls.tmp = Path(tempfile.mkdtemp(prefix="sseclient_"))
        src = cls.tmp / "client.yus"
        src.write_text(PROGRAM % {"module": os.path.relpath(ROOT / "ecosystem" / "websocket" / "sse_client.yus", cls.tmp), "api": os.path.relpath(ROOT / "ecosystem" / "api" / "client.yus", cls.tmp), "live": os.path.relpath(ROOT / "ecosystem" / "api" / "live.yus", cls.tmp), "port": cls.server.port}, encoding="utf-8")
        built = subprocess.run([COMPILER, "build", str(src), "-o", str(cls.tmp / "client"), "--profile=v3"], capture_output=True, text=True, timeout=1200)
        assert built.returncode == 0, built.stderr[-800:] + built.stdout[-800:]
        cls.outcome = subprocess.run([str(cls.tmp / "client")], capture_output=True, text=True, timeout=120, env={})

    def test_transcript(self):
        self.maxDiff = None
        self.assertEqual(self.outcome.stderr, "")
        self.assertEqual(self.outcome.stdout, EXPECTED_OUT)
        self.assertEqual(self.outcome.returncode, 0)

    def test_request(self):
        first = self.server.requests[0]
        self.assertTrue(first.startswith("GET /plain?x=1 HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n" % self.server.port), first)
        self.assertIn("Accept: text/event-stream\r\n", first)
        self.assertIn("Cache-Control: no-cache\r\n", first)
        self.assertIn("Authorization: Bearer t\r\n", first)
        self.assertIn("Last-Event-ID: 3\r\n", first)
        self.assertTrue(any("X-Via: live" in r and "GET /plain" in r for r in self.server.requests), self.server.requests)  # ecosystem/api/live.stream passes the client headers


if __name__ == "__main__":
    unittest.main()

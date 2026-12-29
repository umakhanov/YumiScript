"""EV-3: streamed request bodies in the native std.web (web.stream_route, web.body_read, web.body_read_all; ecosystem/http limits["stream_body"], http.body_chunk).

The body is not collected: the handler reads it in pieces while the loop keeps serving other connections; only a bounded window of it is held in memory.
Compared with the buffered path on the same data (a JSON body gives the same length and checksum through /up and through /buf).  Content-Length and chunked
(extensions, trailers) bodies, slow and aborting senders, limits (413, 400, 408), Expect: 100-continue, keep-alive after a streamed body, concurrent uploads.
Native only: the Python reference collects bodies whole (and refuses chunked ones), so there is nothing to compare the streaming itself with.  Loopback only.
Needs a compiler with the EV-1 runtime: set YUMIC.   Run:  cd tests && YUMIC=... PYTHONPATH=..:. python3 -m unittest test_native_body_stream"""
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_native_web_ws import start, stop  # noqa: E402
from test_native_events import build  # noqa: E402

APP = '''import std.web as web
import std.encoding as encoding
import std.collections as collections
let app = web.app()
fn digest(parts) {
    var n = 0
    var h = 7
    var biggest = 0
    for part in parts {
        if len(part) > biggest { biggest = len(part) }
        for b in part {
            h = (h * 31 + b) % 1000000007
            n = n + 1
        }
    }
    return "n=" + str(n) + ";h=" + str(h) + ";chunks=" + str(len(parts)) + ";biggest=" + str(biggest)
}
fn num(req, key, fallback) {
    if not collections.contains(req["query"], key) { return fallback }
    return int(req["query"][key][0])
}
fn up(req) {
    let m = num(req, "m", 65536)
    var parts = []
    while true {
        let part = web.body_read(req, m)
        if len(part) == 0 { break }
        parts = parts + [part]
    }
    return web.text(digest(parts))
}
fn all(req) {
    let body = web.body_read_all(req, num(req, "limit", 16777216))
    return web.text(digest([body]))
}
fn early(req) { return web.text("early") }
fn sizes(req) {
    var total = 0
    var biggest = 0
    while true {
        let part = web.body_read(req, 1000000)
        if len(part) == 0 { break }
        total = total + len(part)
        if len(part) > biggest { biggest = len(part) }
    }
    return web.text("n=" + str(total) + ";biggest=" + str(biggest))
}
fn buffered(req) { return web.text(digest([encoding.utf8(req["raw"])])) }
fn errors(req) {
    var out = []
    try { web.body_read({}, 10) } catch e { out = out + [str(e)] }
    try { web.body_read(req, 0) } catch e { out = out + [str(e)] }
    try { web.body_read_all(req, -1) } catch e { out = out + [str(e)] }
    return web.text(string_join(out))
}
fn string_join(items) {
    var out = ""
    for x in items { out = out + x + "|" }
    return out
}
web.stream_route(app, "POST", "/up", up)
web.stream_route(app, "POST", "/all", all)
web.stream_route(app, "POST", "/early", early)
web.stream_route(app, "POST", "/sizes", sizes)
web.stream_route(app, "POST", "/errors", errors)
web.route(app, "POST", "/buf", buffered)
web.route(app, "GET", "/hello", fn(req) => web.text("hi"))
web.run(app, 0)
'''


def checksum(data):
    h, n = 7, 0
    for b in data:
        h = (h * 31 + b) % 1000000007
        n += 1
    return "n=%d;h=%d" % (n, h)


class Conn:
    def __init__(self, port, timeout=15):
        self.port = port
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.buf = b""

    def head(self, path, extra="", length=None, chunked=False, method="POST"):
        lines = "%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n" % (method, path, self.port)
        if length is not None:
            lines += "Content-Length: %d\r\n" % length
        if chunked:
            lines += "Transfer-Encoding: chunked\r\n"
        self.sock.sendall((lines + extra + "\r\n").encode())

    def read_response(self):
        """(status, headers, body) of the next response; None at a closed connection"""
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        head, _, self.buf = self.buf.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        status = int(lines[0].split()[1])
        headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        length = int(headers.get("content-length", "0"))
        while len(self.buf) < length:
            chunk = self.sock.recv(65536)
            if not chunk:
                break
            self.buf += chunk
        body, self.buf = self.buf[:length], self.buf[length:]
        return status, headers, body.decode("utf-8", "replace")

    def send_chunked(self, pieces, ext=False, trailer=False):
        for p in pieces:
            self.sock.sendall(b"%x%s\r\n" % (len(p), b";name=value" if ext else b"") + p + b"\r\n")
        self.sock.sendall(b"0\r\n" + (b"X-Trailer: yes\r\n" if trailer else b"") + b"\r\n")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def post(port, path, body, extra="Content-Type: application/json\r\n"):
    c = Conn(port)
    c.head(path, extra, length=len(body))
    c.sock.sendall(body)
    r = c.read_response()
    c.close()
    return r


def json_body(n):
    return b'"' + (b"abc\xc3\xbc0123456789" * (n // 16 + 1))[:n - 2].rstrip(b"\xc3") + b'"'


def get(port, path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=5) as r:
        return r.read().decode()


class Body_Stream(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="native_body_")
        built, cls.exe = build(cls.tmp, "bodyapp", APP)
        assert built.returncode == 0, built.stdout + built.stderr

    def launch(self):
        process, port = start([str(self.exe)], {"PATH": "/nonexistent"})
        self.addCleanup(stop, process)
        return process, port

    def test_same_length_and_checksum_as_the_buffered_path(self):
        process, port = self.launch()
        for n in (3, 1000, 70000, 200000):
            body = json_body(n)
            a = post(port, "/up", body)
            b = post(port, "/buf", body)
            self.assertEqual(a[0], 200, a)
            self.assertEqual(b[0], 200, b)
            self.assertEqual(a[2].split(";chunks")[0], b[2].split(";chunks")[0], n)
            self.assertEqual(a[2].split(";chunks")[0], checksum(body))

    def test_pieces_are_bounded_by_max_and_a_big_body_is_not_buffered(self):
        process, port = self.launch()
        body = b"x" * 3000000
        r = post(port, "/up?m=4096", body, extra="")
        self.assertEqual(r[0], 200, r)
        self.assertEqual(r[2].split(";chunks")[0], checksum(body))
        self.assertLessEqual(int(r[2].split("biggest=")[1]), 4096)
        r = post(port, "/sizes", b"y" * 5000000, extra="")
        self.assertEqual(r[2].split(";")[0], "n=5000000")
        self.assertLessEqual(int(r[2].split("biggest=")[1]), 262144 + 65536)   # the window, not the body
        with open("/proc/%d/status" % process.pid) as f:
            peak = int([l for l in f if l.startswith("VmHWM")][0].split()[1])
        self.assertLess(peak, 120000, "peak resident memory %d kB for 8 MB of bodies" % peak)

    def test_chunked_bodies_with_extensions_and_trailers(self):
        process, port = self.launch()
        data = bytes(range(256)) * 400
        want = checksum(data)
        for size, ext, trailer in ((1, False, False), (7, True, False), (1000, False, True), (65536, True, True)):
            c = Conn(port)
            c.head("/up", chunked=True)
            pieces = [data[i:i + size] for i in range(0, 20000 if size < 100 else len(data), size)]
            sent = b"".join(pieces)
            c.send_chunked(pieces, ext=ext, trailer=trailer)
            r = c.read_response()
            c.close()
            self.assertEqual(r[0], 200, r)
            self.assertEqual(r[2].split(";chunks")[0], checksum(sent), (size, ext, trailer))
        c = Conn(port)
        c.head("/up", chunked=True)
        c.send_chunked([data])
        self.assertEqual(c.read_response()[2].split(";chunks")[0], want)
        c.close()

    def test_chunked_to_a_buffered_route_is_still_refused(self):
        process, port = self.launch()
        c = Conn(port)
        c.head("/buf", "Content-Type: application/json\r\n", chunked=True)
        c.send_chunked([b'"x"'])
        self.assertEqual(c.read_response()[0], 400)
        c.close()
        self.assertEqual(post(port, "/buf", b'"' + b"x" * 1100000 + b'"')[0], 413)   # the buffered limit is unchanged

    def test_slow_sender_does_not_block_other_requests(self):
        process, port = self.launch()
        result = {}

        def slow():
            c = Conn(port)
            c.head("/up", length=20)
            for i in range(20):
                c.sock.sendall(b"a")
                time.sleep(0.05)
            result["r"] = c.read_response()
            c.close()

        t = threading.Thread(target=slow)
        t.start()
        worst = 0.0
        while t.is_alive():
            t0 = time.monotonic()
            self.assertEqual(get(port, "/hello"), "hi")
            worst = max(worst, time.monotonic() - t0)
            time.sleep(0.02)
        t.join()
        self.assertEqual(result["r"][0], 200)
        self.assertTrue(result["r"][2].startswith("n=20;"), result["r"])
        self.assertLess(worst, 0.5)

    def test_sender_that_leaves_in_the_middle(self):
        process, port = self.launch()
        for mode in ("length", "chunked"):
            c = Conn(port)
            if mode == "length":
                c.head("/up", length=100000)
                c.sock.sendall(b"z" * 30000)
            else:
                c.head("/up", chunked=True)
                c.sock.sendall(b"7d00\r\n" + b"z" * 100)
            time.sleep(0.2)
            c.close()
            time.sleep(0.2)
            self.assertEqual(get(port, "/hello"), "hi")
            self.assertIsNone(process.poll())
        r = post(port, "/up", b"after", extra="")
        self.assertEqual(r[2].split(";chunks")[0], checksum(b"after"))

    def test_limits_and_malformed_bodies(self):
        process, port = self.launch()
        c = Conn(port)                                    # a declared length above the stream limit: refused at once, nothing is read
        c.head("/up", length=2 * 1024 ** 3)
        self.assertEqual(c.read_response()[0], 413)
        c.close()
        r = post(port, "/all?limit=1000", b"q" * 5000, extra="")   # the handler's own limit
        self.assertEqual(r[0], 413)
        for bad, why in ((b"zz\r\nabc\r\n0\r\n\r\n", "bad hex"), (b"3\r\nabcXX0\r\n\r\n", "no CRLF after the data"), (b"\r\n0\r\n\r\n", "empty size")):
            c = Conn(port)
            c.head("/up", chunked=True)
            c.sock.sendall(bad)
            r = c.read_response()
            self.assertEqual(r[0], 400, (why, r))
            c.close()
        c = Conn(port)
        c.head("/up", chunked=True)
        c.sock.sendall(b"ffffffffffffff\r\n")
        self.assertEqual(c.read_response()[0], 413)
        c.close()
        self.assertEqual(get(port, "/hello"), "hi")

    def test_no_progress_for_the_timeout_is_a_408(self):
        process, port = self.launch()
        c = Conn(port, timeout=20)
        c.head("/up", length=100)
        c.sock.sendall(b"only a few bytes")
        t0 = time.monotonic()
        r = c.read_response()
        self.assertEqual(r[0], 408, r)
        self.assertGreater(time.monotonic() - t0, 9.0)
        c.close()

    def test_expect_100_continue_is_answered_at_the_first_read(self):
        process, port = self.launch()
        c = Conn(port)
        c.head("/up", "Expect: 100-continue\r\n", length=5)
        time.sleep(0.1)
        c.sock.settimeout(5)
        interim = c.sock.recv(100)
        self.assertTrue(interim.startswith(b"HTTP/1.1 100"), interim)
        c.sock.sendall(b"hello")
        r = c.read_response()
        self.assertEqual((r[0], r[2].split(";chunks")[0]), (200, checksum(b"hello")))
        c.close()
        c = Conn(port)                                   # a handler that answers without reading never invites the body
        c.head("/early", "Expect: 100-continue\r\n", length=1000000)
        raw = b""
        c.sock.settimeout(5)
        while b"early" not in raw:
            raw += c.sock.recv(4096)
        self.assertNotIn(b"100 Continue", raw)
        self.assertIn(b"HTTP/1.1 200", raw)
        c.close()

    def test_answer_before_the_body_ends_the_connection_and_keep_alive_after_a_whole_body(self):
        process, port = self.launch()
        c = Conn(port)
        c.head("/early", length=500000)
        c.sock.sendall(b"k" * 200000)
        r = c.read_response()
        self.assertEqual((r[0], r[2]), (200, "early"))
        self.assertEqual(r[1].get("connection"), "close")
        c.close()
        k = Conn(port)                                   # a fully read body: the connection is reused
        for i in range(3):
            k.head("/up", length=3)
            k.sock.sendall(b"abc")
            self.assertEqual(k.read_response()[2].split(";chunks")[0], checksum(b"abc"))
            k.head("/hello", method="GET")
            self.assertEqual(k.read_response()[2], "hi")
        k.close()

    def test_many_concurrent_uploads(self):
        process, port = self.launch()
        results = {}

        def one(i):
            data = bytes([65 + i % 26]) * (150000 + i * 1000)
            results[i] = (post(port, "/up?m=%d" % (1000 + i * 37), data, extra=""), checksum(data))

        threads = [threading.Thread(target=one, args=(i,)) for i in range(24)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for i, (r, want) in results.items():
            self.assertEqual(r[0], 200, (i, r))
            self.assertEqual(r[2].split(";chunks")[0], want, i)

    def test_argument_errors(self):
        process, port = self.launch()
        r = post(port, "/errors", b"x", extra="")
        self.assertEqual(r[0], 200)
        parts = r[2].split("|")
        self.assertIn("expected the request of a stream route", parts[0])
        self.assertIn("max must be an integer", parts[1])
        self.assertIn("limit must be a number of bytes", parts[2])


if __name__ == "__main__":
    unittest.main()

"""Many streamed answers of one std.web server at the same time (native): each callback has a green thread of its own.  100 streams at once next to ordinary requests, clients that read slowly
or not at all, clients that leave, a stop of the server.

Run from the repository root:  python3 -m unittest discover -s tests -p test_native_web_streams.py -v"""
import hashlib
import http.client
import re
import signal
import socket
import threading
import time
import unittest

from test_native_web_tier3 import EMPTY_ENV, ClassCase, start, stop

APP = r"""import std.web as web
var working = 0
var most = 0
fn counted(out, f) {
    working = working + 1
    if working > most { most = working }
    try { f(out) } finally { working = working - 1 }
}
fn ticks(out, name) {
    for i in range(0, 5) {
        web.event(out, name + " " + str(i))
        if not web.pause(out, 0.2) { return null }
    }
}
fn block() {
    var out = "0123456789abcdef"
    while len(out) < 65536 { out = out + out }
    return out
}
let BLOCK = block()
fn flood(out, n) { for i in range(0, n) { web.write(out, BLOCK) } }
fn wait_long(out) {
    web.write(out, "waiting")
    web.pause(out, 600)
}
fn busy(out) {
    var n = 0
    while web.alive(out) { n = n + 1 }
}
let app = web.app()
web.max_connections(app, 400)
web.route(app, "GET", "/ticks/:name", fn(req) => web.sse(fn(out) => counted(out, fn(o) => ticks(o, req["params"]["name"]))))
web.route(app, "GET", "/flood/:n", fn(req) => web.stream(fn(out) => counted(out, fn(o) => flood(o, int(req["params"]["n"])))))
web.route(app, "GET", "/one/:n", fn(req) => web.stream(fn(out) => web.write(out, web_text(int(req["params"]["n"])))))
web.route(app, "GET", "/wait", fn(req) => web.stream(fn(out) => counted(out, wait_long)))
web.route(app, "GET", "/busy", fn(req) => web.stream(fn(out) => counted(out, busy)))
web.route(app, "GET", "/state", fn(req) => web.json({"working": working, "most": most}))
web.route(app, "GET", "/ping", fn(req) => web.text("pong"))
fn web_text(n) {
    var out = ""
    for i in range(0, n) { out = out + BLOCK }
    return out
}
web.run(app, 0)
"""
BLOCK = b"0123456789abcdef" * 4096


class ManyStreams(ClassCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.binary = None

    def setUp(self):
        if type(self).binary is None:
            type(self).binary = self.build_v3(self.snippet(APP, "web_streams"), "web_streams")
        self.process, self.port = start([str(self.binary)], dict(EMPTY_ENV))
        self.addCleanup(self.end)

    def end(self):
        if self.process.poll() is None:
            stop(self.process)
        else:
            self.process.stdout.close()
            self.process.stderr.close()

    def get(self, path, timeout=60):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            connection.request("GET", path)
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            connection.close()

    def raw(self, path, buffer=None):
        client = socket.socket()
        self.addCleanup(client.close)
        if buffer:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, buffer)
        client.settimeout(30)
        client.connect(("127.0.0.1", self.port))
        client.sendall(b"GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % (path.encode(), self.port))
        return client

    def state(self):
        import json
        return json.loads(self.get("/state")[1])

    def wait_for(self, working, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.state()["working"] == working:
                return
            time.sleep(0.05)
        self.assertEqual(self.state()["working"], working)

    def memory(self):
        with open("/proc/%d/status" % self.process.pid) as f:
            return int(re.search(r"VmRSS:\s+(\d+)", f.read()).group(1)) / 1024

    def test_a_hundred_at_once(self):
        got = {}
        workers = [threading.Thread(target=lambda n=n: got.__setitem__(n, self.get("/ticks/s%d" % n))) for n in range(100)]
        for w in workers:
            w.start()
        time.sleep(0.5)
        self.assertEqual(self.get("/ping"), (200, b"pong"))       # ordinary requests are served meanwhile
        for w in workers:
            w.join(60)
        for n in range(100):
            self.assertEqual(got[n], (200, b"".join(b"data: s%d %d\n\n" % (n, i) for i in range(5))))
        state = self.state()
        self.assertEqual((state["working"], state["most"]), (0, 100))

    def test_clients_that_do_not_read_hold_back_nobody(self):
        lazy = [self.raw("/flood/1600", 4096) for _ in range(20)]     # 100 MiB each
        self.wait_for(20)
        self.assertEqual(self.get("/ping"), (200, b"pong"))
        status, body = self.get("/flood/160")
        self.assertEqual((status, len(body), hashlib.sha256(body).digest()), (200, len(BLOCK) * 160, hashlib.sha256(BLOCK * 160).digest()))
        self.assertLess(self.memory(), 400)       # MiB; what the 20 have not taken is 2 GiB
        for client in lazy:
            client.close()
        self.wait_for(0)

    def test_a_slow_reader_gets_everything(self):
        client = self.raw("/flood/64", 4096)
        data = b""
        while True:
            piece = client.recv(65536)
            if not piece:
                break
            data += piece
            if len(data) < 1000000:
                time.sleep(0.01)
        body, rest = b"", data.partition(b"\r\n\r\n")[2]
        while rest:
            size, _, rest = rest.partition(b"\r\n")
            n = int(size, 16)
            body, rest = body + rest[:n], rest[n + 2:]
        self.assertEqual(n, 0)      # the last chunk: the body is whole
        self.assertEqual(body, BLOCK * 64)

    def test_one_large_write(self):
        self.assertEqual(self.get("/one/160"), (200, BLOCK * 160))      # 10 MiB in one web.write

    def test_a_client_that_leaves_ends_its_callback(self):
        waiting = [self.raw("/wait") for _ in range(10)] + [self.raw("/flood/100000", 4096) for _ in range(5)] + [self.raw("/busy") for _ in range(3)]
        self.wait_for(18)
        for client in waiting:
            client.close()
        self.wait_for(0)            # pause(600), a write that waits and a loop that asks alive
        self.assertEqual(self.get("/ping"), (200, b"pong"))

    def test_the_server_stops_with_streams_open(self):
        for _ in range(60):
            self.raw("/wait")
        for _ in range(20):
            self.raw("/flood/100000", 4096)
        self.wait_for(80)
        begin = time.monotonic()
        self.process.send_signal(signal.SIGTERM)
        self.assertEqual(self.process.wait(15), 0)
        self.assertLess(time.monotonic() - begin, 5)


if __name__ == "__main__":
    unittest.main()

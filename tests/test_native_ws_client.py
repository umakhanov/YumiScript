"""Stage H: the WebSocket client of ecosystem/websocket/client.yus (connect, send, send_binary, receive, ping/pong, close, timeouts, refusals, protocol errors).

A native ELF built by the seed compiler talks to a hand-written RFC 6455 server of this test (stdlib only, loopback, no external network).  The server records what it
saw (frame opcodes, that every client frame is masked, close codes), the client prints what it got; both transcripts are compared with fixed expectations.

The compiler is bootstrap/yumic-seed unless YUMIC names another one.  Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_native_ws_client"""
import base64
import hashlib
import os
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def frame(opcode, payload=b"", fin=True):
    head = bytes([(128 if fin else 0) | opcode])
    n = len(payload)
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


def read_exact(sock, n):
    out = b""
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        if not chunk:
            raise EOFError
        out += chunk
    return out


def read_frame(sock):
    b0, b1 = read_exact(sock, 2)
    n = b1 & 127
    if n == 126:
        n = struct.unpack(">H", read_exact(sock, 2))[0]
    elif n == 127:
        n = struct.unpack(">Q", read_exact(sock, 8))[0]
    masked = bool(b1 & 128)
    mask = read_exact(sock, 4) if masked else b""
    data = read_exact(sock, n)
    if masked:
        data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
    return b0 & 15, bool(b0 & 128), masked, data


class Server:
    def __init__(self):
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.port = self.listener.getsockname()[1]
        self.log = []
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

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
            head = raw.split(b"\r\n\r\n")[0].decode()
            lines = head.split("\r\n")
            path = lines[0].split(" ")[1]
            headers = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:]}
            key = headers["sec-websocket-key"].encode()
            accept = base64.b64encode(hashlib.sha1(key + GUID).digest())
            name = path.split("?")[0].strip("/")
            self.log.append("%s: request %s host=%s extra=%s" % (name, lines[0], headers.get("host"), headers.get("x-test")))
            if name == "refuse":
                s.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
            if name == "badaccept":
                accept = b"AAAAAAAAAAAAAAAAAAAAAAAAAAA="
            s.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
            getattr(self, "do_" + name)(s)
        except (EOFError, OSError):
            pass
        finally:
            s.close()

    def seen(self, name, opcode, fin, masked, data):
        self.log.append("%s: got op=%d fin=%s masked=%s len=%d %s" % (name, opcode, fin, masked, len(data), data[:12]))

    def do_echo(self, s):
        for _ in range(3):
            op, fin, masked, data = read_frame(s)
            self.seen("echo", op, fin, masked, data)
            s.sendall(frame(10 if op == 9 else op, data))
        s.sendall(frame(9, b"are you there"))
        op, fin, masked, data = read_frame(s)  # the automatic pong (log shows the first 12 bytes)
        self.seen("echo", op, fin, masked, data)
        s.sendall(frame(10, b"unsolicited"))
        s.sendall(frame(1, b"bye"))
        s.sendall(frame(8, struct.pack(">H", 4001) + b"going away"))
        op, fin, masked, data = read_frame(s)  # the Close echo
        self.seen("echo", op, fin, masked, data)

    def do_silent(self, s):
        op, fin, masked, data = read_frame(s)
        self.seen("silent", op, fin, masked, data)
        if op == 8:
            s.sendall(frame(8, data))

    def do_frag(self, s):
        s.sendall(frame(1, b"he", fin=False) + frame(9, b"mid") + frame(0, b"ll", fin=False) + frame(0, b"o", fin=True))
        op, fin, masked, data = read_frame(s)
        self.seen("frag", op, fin, masked, data)
        s.sendall(frame(8, struct.pack(">H", 1000)))
        try:
            op, fin, masked, data = read_frame(s)
            self.seen("frag", op, fin, masked, data)
        except EOFError:
            pass

    def do_utf8(self, s):
        s.sendall(frame(1, b"\xff\xfe"))
        op, fin, masked, data = read_frame(s)
        self.seen("utf8", op, fin, masked, data)

    def do_big(self, s):
        op, fin, masked, data = read_frame(s)
        self.seen("big", op, fin, masked, data)
        s.sendall(frame(op, data))
        op, fin, masked, data = read_frame(s)
        self.seen("big", op, fin, masked, data)
        if op == 8:
            s.sendall(frame(8, data))

    def do_toolarge(self, s):
        try:
            s.sendall(frame(1, b"x" * (1048576 + 1)))
            op, fin, masked, data = read_frame(s)
            self.seen("toolarge", op, fin, masked, data)
        except (ConnectionError, EOFError):
            # the client gives up in the middle of the 1 MiB message and closes with unread data: TCP may reset the
            # connection and drop the Close frame that was already queued (a race of the transport, not of the client)
            self.log.append("toolarge: reset before the Close frame arrived")

    def do_badaccept(self, s):
        pass

    def do_hangup(self, s):
        s.sendall(frame(1, b"last words"))


PROGRAM = '''import "%(module)s" as wsc
import "%(api)s" as api
import "%(live)s" as live
import std.string as string

fn show(ev) {
    if ev["type"] == "close" { print("event close " + str(ev["code"]) + " " + ev["reason"]) }
    else if ev["type"] == "timeout" { print("event timeout") }
    else { print("event " + ev["type"] + " " + str(ev["data"])) }
}
fn attempt(label, f) {
    try { f() } catch e { print(label + ": " + str(e)) }
}

let base = "ws://127.0.0.1:%(port)d"
// 1. echo, binary, ping/pong, close from the server
let c = wsc.connect(base + "/echo?a=1&b=2", {"X-Test": "yes"}, 5)
print("open " + str(wsc.is_open(c)))
wsc.send(c, "héllo")
show(wsc.receive(c))
wsc.send_binary(c, [0, 1, 2, 255])
show(wsc.receive(c))
wsc.ping(c, [7, 8])
show(wsc.receive(c))
show(wsc.receive(c))
show(wsc.receive(c))
show(wsc.receive(c))
print("open " + str(wsc.is_open(c)))
attempt("send after close", fn() => wsc.send(c, "x"))
// 2. a timeout, then a normal close
let q = wsc.connect(base + "/silent")
show(wsc.receive(q, 0.2))
let answer = wsc.close(q, 1000, "done")
print("close answer " + str(answer["code"]))
print("open " + str(wsc.is_open(q)))
// 3. refusals
attempt("refused", fn() => wsc.connect(base + "/refuse"))
attempt("bad accept", fn() => wsc.connect(base + "/badaccept"))
attempt("scheme", fn() => wsc.connect("http://127.0.0.1:1/x"))
attempt("name", fn() => wsc.connect("ws://no-such-name.invalid/x"))
attempt("port", fn() => wsc.connect("ws://127.0.0.1:99999/x"))
attempt("header", fn() => wsc.connect(base + "/echo", {"Upgrade": "x"}))
attempt("timeout", fn() => wsc.connect(base + "/echo", null, 0))
// 4. a fragmented message with a ping between the fragments, then the server closes with 1000
let f = wsc.connect(base + "/frag")
show(wsc.receive(f))
wsc.send(f, "reply")
show(wsc.receive(f))
// 5. invalid UTF-8 from the server: Close 1007 and an error
let u = wsc.connect(base + "/utf8")
attempt("utf8", fn() => wsc.receive(u))
attempt("after error", fn() => wsc.receive(u))
// 6. a 100 KB text echoed back
var big = ""
var n = 0
while n < 10000 {
    big = big + "0123456789"
    n = n + 1
}
let b = wsc.connect(base + "/big", null, 10)
wsc.send(b, big)
let ev = wsc.receive(b, 10)
print("big " + ev["type"] + " " + str(len(ev["data"])) + " " + str(ev["data"] == big))
wsc.close(b)
// 7. a message over 1 MiB
let t = wsc.connect(base + "/toolarge")
attempt("toolarge", fn() => wsc.receive(t, 10))
// 8. the peer hangs up without a Close
let h = wsc.connect(base + "/hangup")
show(wsc.receive(h))
show(wsc.receive(h))
let ac = api.client("http" + string.slice(base, 2, len(base)))
let lw = live.websocket(ac, "/big")
wsc.send(lw, "ping-pong")
print("live " + str(wsc.receive(lw, 5)["data"]))
wsc.close(lw)
print("done")
'''

EXPECTED_OUT = """open true
event text héllo
event binary [0, 1, 2, 255]
event text bye
event close 4001 going away
event close 4001 going away
event close 4001 going away
open false
send after close: std.websocket.send: the connection is closed
event timeout
close answer 1000
open false
refused: std.websocket.connect: the server did not switch protocols: HTTP/1.1 403 Forbidden
bad accept: std.websocket.connect: Sec-WebSocket-Accept does not match the key
scheme: std.websocket.connect: the url must start with ws:// or wss://
name: std.websocket.connect: the name no-such-name.invalid has no address
port: std.websocket.connect: bad port in the url
header: std.websocket.connect: the header Upgrade is set by the client
timeout: std.websocket.connect: timeout must be a number of seconds in (0, 3600]
event text hello
event close 1000 
utf8: std.websocket: protocol error: text message is not valid UTF-8
after error: std.websocket.receive: the connection is closed
big text 100000 true
toolarge: std.websocket: protocol error: message too big
event text last words
event close 1006 
live ping-pong
done
"""


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server()
        cls.tmp = Path(tempfile.mkdtemp(prefix="wsclient_"))
        src = cls.tmp / "client.yus"
        src.write_text(PROGRAM % {"module": os.path.relpath(ROOT / "ecosystem" / "websocket" / "client.yus", cls.tmp), "api": os.path.relpath(ROOT / "ecosystem" / "api" / "client.yus", cls.tmp), "live": os.path.relpath(ROOT / "ecosystem" / "api" / "live.yus", cls.tmp), "port": cls.server.port}, encoding="utf-8")
        built = subprocess.run([COMPILER, "build", str(src), "-o", str(cls.tmp / "client"), "--profile=v3"], capture_output=True, text=True, timeout=1200)
        assert built.returncode == 0, built.stderr[-800:] + built.stdout[-800:]
        cls.outcome = subprocess.run([str(cls.tmp / "client")], capture_output=True, text=True, timeout=120, env={})

    def test_transcript(self):
        self.assertEqual(self.outcome.stderr, "")
        self.maxDiff = None
        self.assertEqual(self.outcome.stdout, EXPECTED_OUT)
        self.assertEqual(self.outcome.returncode, 0)

    def test_server_side(self):
        deadline = time.time() + 15
        while time.time() < deadline and not any(l.startswith("toolarge: ") for l in self.server.log):
            time.sleep(0.1)  # the server threads log what they read a moment after the client has finished
        log = self.server.log
        echo = [l for l in log if l.startswith("echo: got")]
        self.assertEqual(len(echo), 5, echo)
        self.assertTrue(all("masked=True" in l for l in log if ": got" in l), log)  # every client frame is masked
        self.assertIn("echo: request GET /echo?a=1&b=2 HTTP/1.1 host=127.0.0.1:%d extra=yes" % self.server.port, log)
        self.assertIn("echo: got op=10 fin=True masked=True len=13 b'are you ther'", log)  # the automatic pong (log shows the first 12 bytes)
        self.assertIn("echo: got op=8 fin=True masked=True len=2 b'\\x0f\\xa1'", log)  # the Close echo: 4001, no reason
        self.assertIn("silent: got op=8 fin=True masked=True len=6 b'\\x03\\xe8done'", log)  # close(q, 1000, "done")
        self.assertIn("utf8: got op=8 fin=True masked=True len=2 b'\\x03\\xef'", log)  # Close 1007
        self.assertTrue("toolarge: got op=8 fin=True masked=True len=2 b'\\x03\\xf1'" in log or "toolarge: reset before the Close frame arrived" in log, log)  # Close 1009, unless TCP reset it first
        self.assertIn("frag: got op=1 fin=True masked=True len=5 b'reply'", log)


class WithoutTheHelper(unittest.TestCase):
    def test_wss_names_the_missing_helper(self):
        """a program of its own: the replay of the sessions above has the helper beside its programs or not, as it comes"""
        with tempfile.TemporaryDirectory(prefix="wsclient_") as folder:
            source = Path(folder) / "wss.yus"
            source.write_text('import "%s" as wsc\ntry { wsc.connect("wss://127.0.0.1:1/x") } catch e { print(e) }\n' % os.path.relpath(ROOT / "ecosystem" / "websocket" / "client.yus", folder), encoding="utf-8")
            built = subprocess.run([COMPILER, "build", str(source), "-o", folder + "/wss", "--profile=v3"], capture_output=True, text=True, timeout=1200)
            self.assertEqual(built.returncode, 0, built.stderr + built.stdout)
            done = subprocess.run([folder + "/wss"], capture_output=True, text=True, timeout=60, env={}, cwd=folder)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertRegex(done.stdout, r"std\.websocket\.connect: helper yhp-tls not found \(needed for https://; set YUMI_HELPER_DIR\); looked in: ")


if __name__ == "__main__":
    unittest.main()

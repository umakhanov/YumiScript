"""Stage H, WS-4/5: WebSockets in the native std.web (websocket, ws_receive, ws_send, ws_close, ws_open, hub, ws_join, ws_leave, ws_broadcast, ws_count).

One app (APP below) is run by the Python reference (`yumiscript run`, development server) and as a native ELF built by the seed compiler; the same raw-socket client
scripts (loopback only, no external network) run against both and the transcripts must be equal: handshake status and headers, every frame (opcode, payload),
close codes, error statuses.  Differences the module header documents (the Close reply echoes the peer's code, the 256-message inbox, shutdown with 1001) are
checked on the native server only.

The compiler is bootstrap/yumic-seed unless YUMIC names another one.  Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_native_web_ws"""
import base64
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
KEY = "dGhlIHNhbXBsZSBub25jZQ=="

APP = '''import std.web as web
import std.string as string
let app = web.app()
let room = web.hub()
web.route(app, "GET", "/hello", fn(req) => web.text("hi"))
fn tail(e, text) {
    if string.ends_with(str(e), text) { return "ok: " + text }
    return "BAD: " + str(e)
}
fn echo(conn) {
    web.ws_send(conn, "hello " + conn["params"]["name"] + " " + str(conn["query"]))
    while web.ws_open(conn) {
        let m = web.ws_receive(conn)
        if m == null { return null }
        if m == "json" {
            web.ws_send(conn, {"n": 1, "list": [1, 2.5, "x"], "text": "привет"})
        } else if m == "close4001" {
            web.ws_close(conn, 4001)
        } else if m == "badclose" {
            try { web.ws_close(conn, 1005) } catch e { web.ws_send(conn, tail(e, "invalid WebSocket close code")) }
        } else if m == "notconn" {
            try { web.ws_send({"id": "nope"}, "x") } catch e { web.ws_send(conn, tail(e, "expected a WebSocket connection")) }
            try { web.ws_receive(conn, -1) } catch e { web.ws_send(conn, tail(e, "timeout must be seconds")) }
            try { web.ws_receive(conn, "1") } catch e { web.ws_send(conn, tail(e, "timeout must be seconds")) }
        } else {
            web.ws_send(conn, "echo " + m)
        }
    }
}
fn chat(conn) {
    web.ws_join(room, conn)
    web.ws_send(conn, "joined")
    while web.ws_open(conn) {
        let m = web.ws_receive(conn)
        if m == null { break }
        let n = web.ws_broadcast(room, "msg " + m, conn)
        web.ws_send(conn, "sent to " + str(n) + " of " + str(web.ws_count(room)))
    }
    web.ws_leave(room, conn)
}
fn waiter(conn) {
    let m = web.ws_receive(conn, 0.3)
    if m == null { web.ws_send(conn, "timeout") } else { web.ws_send(conn, "got " + m) }
}
fn boom(conn) {
    web.ws_send(conn, "before")
    throw "kaboom"
}
web.websocket(app, "/echo/:name", echo)
web.websocket(app, "/chat", chat)
web.websocket(app, "/wait", waiter)
web.websocket(app, "/boom", boom)
web.run(app, 0)
'''


def start(command, env=None):
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=str(ROOT))
    line = process.stdout.readline().strip()
    if not line.startswith("http://127.0.0.1:"):
        process.kill()
        raise AssertionError("the server did not start: %r %s" % (line, process.stderr.read()[:300]))
    return process, int(line.rsplit(":", 1)[1])


def stop(process):
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    process.stdout.close()
    process.stderr.close()


# ---------------------------------------------------------------- an independent client (struct, no library)
class Client:
    def __init__(self, port, path, headers=None, key=KEY, version="13", host=None, upgrade=True, timeout=5):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.buf = b""
        lines = [f"GET {path} HTTP/1.1", f"Host: {host or '127.0.0.1:%d' % port}"]
        if upgrade:
            lines += ["Upgrade: websocket", "Connection: Upgrade"]
        if key is not None:
            lines.append(f"Sec-WebSocket-Key: {key}")
        if version is not None:
            lines.append(f"Sec-WebSocket-Version: {version}")
        lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.sock.recv(65536)
            if not chunk:
                break
            data += chunk
        head, _, self.buf = data.partition(b"\r\n\r\n")
        text = head.decode("latin-1").split("\r\n")
        self.status = int(text[0].split()[1])
        self.headers = {}
        for line in text[1:]:
            name, _, value = line.partition(":")
            self.headers[name.lower()] = value.strip()
        if self.status != 101:   # an ordinary HTTP answer: read the body
            length = int(self.headers.get("content-length", "0"))
            while len(self.buf) < length:
                chunk = self.sock.recv(65536)
                if not chunk:
                    break
                self.buf += chunk
            self.body = self.buf[:length]

    def need(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise EOFError
            self.buf += chunk

    def send(self, opcode, payload=b"", fin=True, mask=b"\x37\xfa\x21\x3d", rsv=0, raw_length=None):
        head = bytes([(0x80 if fin else 0) | (rsv << 4) | opcode])
        n = len(payload) if raw_length is None else raw_length
        flag = 0x80 if mask is not None else 0
        if n < 126:
            head += bytes([flag | n])
        elif n < 65536:
            head += bytes([flag | 126]) + struct.pack(">H", n)
        else:
            head += bytes([flag | 127]) + struct.pack(">Q", n)
        body = payload if mask is None else bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(head + (mask or b"") + body)

    def frame(self):
        """(opcode, payload) of the next server frame, or ("eof", b"") when the server closed the connection."""
        try:
            self.need(2)
            n = self.buf[1] & 127
            off = 2
            if n == 126:
                self.need(4)
                n, off = struct.unpack(">H", self.buf[2:4])[0], 4
            elif n == 127:
                self.need(10)
                n, off = struct.unpack(">Q", self.buf[2:10])[0], 10
            self.need(off + n)
        except (EOFError, ConnectionError, socket.timeout):
            return ("eof", b"")
        opcode, payload = self.buf[0] & 15, self.buf[off:off + n]
        self.buf = self.buf[off + n:]
        if opcode == 8:
            return ("close", struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 0)
        return (opcode, payload)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def rid(value):
    return re.sub(rb"\b[0-9a-f]{12}\b", b"RID", value) if isinstance(value, bytes) else re.sub(r"\b[0-9a-f]{12}\b", "RID", value)


# ---------------------------------------------------------------- scenarios: each returns a transcript (a list), run against both servers
def s_handshake_and_echo(port):
    c = Client(port, "/echo/anna?x=1")
    out = [c.status, c.headers.get("upgrade"), c.headers.get("connection"), c.headers.get("sec-websocket-accept"), rid(c.headers.get("x-request-id", "")) != ""]
    out.append(c.frame())
    for text in ("hi", "привет", "json", "badclose", "notconn"):
        c.send(1, text.encode())
        out.append(c.frame())
        if text in ("badclose",):
            pass
    out.append(c.frame())
    out.append(c.frame())
    c.send(9, b"pp")
    out.append(c.frame())
    c.send(10, b"unsolicited")
    c.send(1, b"after pong")
    out.append(c.frame())
    c.send(8, struct.pack(">H", 1000))
    out.append(c.frame())
    out.append(c.frame())
    c.close()
    return out


def s_server_close_code(port):
    c = Client(port, "/echo/bob")
    out = [c.frame()]
    c.send(1, b"close4001")
    out += [c.frame(), c.frame()]
    c.close()
    return out


def s_fragments_and_sizes(port):
    c = Client(port, "/echo/f")
    out = [c.frame()]
    c.send(1, b"he", fin=False)
    c.send(9, b"mid")
    c.send(0, b"l", fin=False)
    c.send(0, "лo".encode(), fin=True)
    out += [c.frame(), c.frame()]
    big = "x" * 600000
    c.send(1, big.encode())
    out.append(c.frame()[1] == ("echo " + big).encode())
    c.send(1, b"")
    out.append(c.frame())
    c.send(1, b"a" * 125)
    out.append(len(c.frame()[1]))
    c.send(1, b"a" * 126)
    out.append(len(c.frame()[1]))
    c.send(1, b"a" * 65536)
    out.append(len(c.frame()[1]))
    c.close()
    return out


def violation(port, action):
    c = Client(port, "/echo/v")
    c.frame()
    action(c)
    out = [c.frame(), c.frame()]
    c.close()
    return out


def s_violations(port):
    cases = {
        "unmasked": lambda c: c.send(1, b"x", mask=None),
        "rsv1": lambda c: c.send(1, b"x", rsv=4),
        "binary": lambda c: c.send(2, b"\x00\x01"),
        "bad utf8": lambda c: c.send(1, b"\xff\xfe\xfd"),
        "too big": lambda c: c.send(1, b"", raw_length=1048577),
        "opcode 3": lambda c: c.send(3, b"x"),
        "fragmented ping": lambda c: c.send(9, b"x", fin=False),
        "long ping": lambda c: c.send(9, b"y" * 126),
        "continuation first": lambda c: c.send(0, b"x"),
        "text in text": lambda c: (c.send(1, b"a", fin=False), c.send(1, b"b")),
    }
    return {name: violation(port, action) for name, action in cases.items()}


def s_handshake_errors(port):
    out = {}
    for name, kwargs, path in (("version 12", {"version": "12"}, "/echo/a"), ("no version", {"version": None}, "/echo/a"), ("no key", {"key": None}, "/echo/a"),
                               ("short key", {"key": "abc"}, "/echo/a"), ("not base64", {"key": "!" * 24}, "/echo/a"),
                               ("foreign origin", {"headers": {"Origin": "http://evil.example"}}, "/echo/a"), ("own origin ok", {"headers": {"Origin": "http://127.0.0.1:%PORT%"}}, "/echo/a"),
                               ("unknown path", {}, "/nope"), ("wrong host", {"host": "evil.example"}, "/echo/a")):
        if "headers" in kwargs:
            kwargs["headers"] = {k: v.replace("%PORT%", str(port)) for k, v in kwargs["headers"].items()}
        c = Client(port, path, **kwargs)
        out[name] = c.status
        c.close()
    c = Client(port, "/echo/a", upgrade=False)
    out["plain GET on a WS route"] = c.status
    c.close()
    return out


def s_hub(port):
    a, b, c = (Client(port, "/chat") for _ in range(3))
    out = [x.frame() for x in (a, b, c)]
    a.send(1, b"from a")
    out += [a.frame(), b.frame(), c.frame()]
    b.send(1, b"from b")
    out += [b.frame(), a.frame(), c.frame()]
    c.close()                       # leaves without a Close frame
    time.sleep(0.6)
    a.send(1, b"after c left")
    out += [a.frame(), b.frame()]
    a.close()
    b.close()
    return out


def s_timeout_and_failure(port):
    w = Client(port, "/wait")
    started = time.monotonic()
    out = [w.frame(), w.frame()]
    out.append(0.25 < time.monotonic() - started < 3)
    w.close()
    w = Client(port, "/wait")
    w.send(1, b"early")
    out += [w.frame(), w.frame()]
    w.close()
    boom = Client(port, "/boom")
    out += [boom.frame(), boom.frame()]
    boom.close()
    return out


def s_http_next_to_websockets(port):
    import http.client
    c = Client(port, "/echo/h")
    c.frame()
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", "/hello")
    response = connection.getresponse()
    out = [response.status, response.read()]
    c.send(1, b"still here")
    out.append(c.frame())
    c.close()
    return out


SCENARIOS = [s_handshake_and_echo, s_server_close_code, s_fragments_and_sizes, s_violations, s_handshake_errors, s_hub, s_timeout_and_failure, s_http_next_to_websockets]


class Web_WebSocket(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="native_ws_"))
        cls.source = cls.tmp / "wsapp.yus"
        cls.source.write_text(APP)
        built = subprocess.run([COMPILER, "build", str(cls.source), "-o", str(cls.tmp / "wsapp"), "--profile=v3"], cwd=ROOT, capture_output=True, text=True, timeout=900,
                               env={"PATH": "/usr/bin:/bin"})
        assert built.returncode == 0, built.stdout + built.stderr
        cls.reference, cls.reference_port = start([sys.executable, str(ROOT / "yumiscript.py"), "run", str(cls.source)], dict(os.environ))
        native_env = {"PATH": "/nonexistent"}
        if os.environ.get("WS_GC_STRESS"):          # a collection at every n-th allocation: WS_GC_STRESS=3
            native_env["YUMI_GC_STRESS"] = os.environ["WS_GC_STRESS"]
        cls.native, cls.native_port = start([str(cls.tmp / "wsapp")], native_env)

    @classmethod
    def tearDownClass(cls):
        stop(cls.reference)
        stop(cls.native)

    def both(self, scenario):
        return scenario(self.reference_port), scenario(self.native_port)

    def test_handshake_echo_json_ping_close(self):
        expected, actual = self.both(s_handshake_and_echo)
        # the reference's answer to the client's Close frame is not compared: its reader and handler threads race for the closing (about one run in two it
        # drops the Close frame and only shuts the socket); the native server must always answer with Close(1000)
        self.assertEqual(actual[:-2], expected[:-2])
        self.assertEqual(actual[-2:], [("close", 1000), ("eof", b"")])
        self.assertEqual(actual[0], 101)
        self.assertEqual(actual[3], "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_server_side_close_with_an_application_code(self):
        expected, actual = self.both(s_server_close_code)
        self.assertEqual(actual, expected)
        self.assertEqual(actual[1], ("close", 4001))

    def test_fragments_and_message_sizes(self):
        expected, actual = self.both(s_fragments_and_sizes)
        self.assertEqual(actual, expected)

    def test_protocol_violations_close_with_the_same_codes(self):
        expected, actual = self.both(s_violations)
        rfc = {"unmasked": 1002, "rsv1": 1002, "binary": 1003, "bad utf8": 1007, "too big": 1009, "opcode 3": 1002, "fragmented ping": 1002, "long ping": 1002,
               "continuation first": 1002, "text in text": 1002}
        for name, code in rfc.items():
            self.assertEqual(actual[name][0], ("close", code), name)
            # the reference closes a socket that still has unread input, which can reset the connection before the client reads its Close frame:
            # compare with it whenever it did send one
            if expected[name][0][0] == "close":
                self.assertEqual(actual[name], expected[name], name)

    def test_handshake_errors_and_origin_rules(self):
        expected, actual = self.both(s_handshake_errors)
        self.assertEqual(actual, expected)
        self.assertEqual(actual["version 12"], 400)
        self.assertEqual(actual["foreign origin"], 403)
        self.assertEqual(actual["own origin ok"], 101)
        self.assertEqual(actual["unknown path"], 404)

    def test_hub_broadcast_count_and_leave(self):
        expected, actual = self.both(s_hub)
        self.assertEqual(actual, expected)
        self.assertEqual(actual[3], (1, b"sent to 2 of 3"))

    def test_receive_timeout_and_a_failing_handler(self):
        expected, actual = self.both(s_timeout_and_failure)
        self.assertEqual(actual, expected)
        self.assertEqual(actual[-1], ("close", 1011))

    def test_http_requests_are_served_while_a_websocket_is_open(self):
        expected, actual = self.both(s_http_next_to_websockets)
        self.assertEqual(actual, expected)

    # ---- native only
    def test_many_clients_at_once(self):
        clients = [Client(self.native_port, "/echo/c%d" % i) for i in range(40)]
        for c in clients:
            self.assertEqual(c.frame()[0], 1)
        for round_ in range(5):
            for i, c in enumerate(clients):
                c.send(1, ("m%d-%d" % (i, round_)).encode())
            for i, c in enumerate(clients):
                self.assertEqual(c.frame(), (1, ("echo m%d-%d" % (i, round_)).encode()))
        for c in clients:
            c.close()

    def test_burst_of_small_frames_is_answered_in_order(self):
        c = Client(self.native_port, "/echo/burst", timeout=20)
        c.frame()
        c.sock.sendall(b"".join(struct.pack("BB", 0x81, 0x80 | 5) + b"\x00\x00\x00\x00" + b"%05d" % i for i in range(1500)))
        for i in range(1500):
            self.assertEqual(c.frame(), (1, b"echo %05d" % i))
        c.close()

    def test_close_reply_echoes_the_peers_code(self):
        c = Client(self.native_port, "/echo/e")
        c.frame()
        c.send(8, struct.pack(">H", 1001) + b"bye")
        self.assertEqual(c.frame(), ("close", 1001))
        c.close()

    def test_invalid_close_payloads_are_protocol_errors(self):
        for payload, code in ((b"\x03", 1002), (struct.pack(">H", 1005), 1002), (struct.pack(">H", 1000) + b"\xff\xfe", 1007)):
            c = Client(self.native_port, "/echo/e")
            c.frame()
            c.send(8, payload)
            self.assertEqual(c.frame(), ("close", code), payload)
            c.close()

    def test_a_client_that_vanishes_does_not_stop_the_server(self):
        for _ in range(20):
            c = Client(self.native_port, "/echo/gone")
            c.frame()
            c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))   # RST on close
            c.close()
        time.sleep(0.5)
        c = Client(self.native_port, "/echo/alive")
        self.assertEqual(c.frame()[0], 1)
        c.close()


class ChatExample(unittest.TestCase):
    """examples/apps/chat_ws.yus, the documented std.web chat: the same transcript from the reference and from the native build."""

    def run_scenario(self, port):
        ann = Client(port, "/chat/main?name=ann")
        out = [ann.frame()]
        bob = Client(port, "/chat/main?name=%20bob%20")
        out += [bob.frame(), ann.frame()]
        other = Client(port, "/chat/side")
        out.append(other.frame())
        bob.send(1, "привет".encode())
        out += [bob.frame(), ann.frame()]
        ann.send(1, b"/who")
        out.append(ann.frame())
        ann.send(1, b"   ")                    # blank messages are dropped
        ann.send(1, b"after blank")
        out += [ann.frame(), bob.frame()]
        bob.send(1, b"/leave")
        out += [bob.frame(), bob.frame(), ann.frame()]
        rooms = Client(port, "/rooms", upgrade=False)
        out.append(rooms.body)
        for c in (ann, other, rooms):
            c.close()
        return out

    def test_the_example_chat_behaves_the_same_natively_and_in_the_reference(self):
        tmp = Path(tempfile.mkdtemp(prefix="native_chat_"))
        built = subprocess.run([COMPILER, "build", str(ROOT / "examples" / "apps" / "chat_ws.yus"), "-o", str(tmp / "chat"), "--profile=v3"], cwd=ROOT, capture_output=True, text=True,
                               timeout=900, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        ref, ref_port = start([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "examples" / "apps" / "chat_ws.yus")], dict(os.environ))
        nat, nat_port = start([str(tmp / "chat")], {"PATH": "/nonexistent"})
        try:
            expected, actual = self.run_scenario(ref_port), self.run_scenario(nat_port)
        finally:
            stop(ref)
            stop(nat)
        self.assertEqual(actual, expected)
        self.assertEqual(actual[0], (1, b"* ann joined (1 here)"))
        self.assertIn((1, "bob: привет".encode()), actual)
        self.assertIn((1, b"here: ann, bob"), actual, actual)


class Fuzz(unittest.TestCase):
    """WS-10: garbage after a good handshake never takes the native server down; the next request is served."""

    def test_random_frames_and_bytes_leave_the_server_serving(self):
        import random
        tmp = Path(tempfile.mkdtemp(prefix="native_ws_fuzz_"))
        source = tmp / "wsapp.yus"
        source.write_text(APP)
        built = subprocess.run([COMPILER, "build", str(source), "-o", str(tmp / "wsapp"), "--profile=v3"], cwd=ROOT, capture_output=True, text=True, timeout=900,
                               env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        env = {"PATH": "/nonexistent"}
        if os.environ.get("WS_GC_STRESS"):
            env["YUMI_GC_STRESS"] = os.environ["WS_GC_STRESS"]
        process, port = start([str(tmp / "wsapp")], env)
        rng = random.Random(20261207)
        ends = {"close": 0, "eof": 0, "other": 0}
        try:
            for round_no in range(90):
                c = Client(port, rng.choice(["/echo/f", "/chat", "/wait"]), timeout=0.7)
                kind = round_no % 3
                if kind == 0:                      # raw random bytes
                    c.sock.sendall(bytes(rng.randrange(256) for _ in range(rng.randrange(1, 300))))
                elif kind == 1:                    # well-formed headers with random opcode, flags, lengths (some lying) and masks
                    for _ in range(rng.randrange(1, 6)):
                        n = rng.choice([0, 1, 5, 125, 126, 300, 70000])
                        data = bytes(rng.randrange(256) for _ in range(min(n, 400)))
                        try:
                            c.send(rng.randrange(16), data, fin=rng.random() < 0.7, mask=rng.choice([None, b"abcd"]), rsv=rng.choice([0, 0, 0, 1, 4]),
                                   raw_length=rng.choice([None, None, n + rng.randrange(1, 50)]))
                        except OSError:
                            break
                else:                              # a valid text frame cut in half, then silence or reset
                    c.sock.sendall(b"\x81\x85abcd" + b"xy")
                    if rng.random() < 0.5:
                        c.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                got = c.frame()
                ends["close" if got[0] == "close" else "eof" if got[0] == "eof" else "other"] += 1
                c.close()
            self.assertIsNone(process.poll(), "the native server died during the fuzz run")
            http = Client(port, "/hello", upgrade=False)
            self.assertEqual(http.status, 200)
            self.assertEqual(http.body, b"hi")
            ok = Client(port, "/echo/z")
            ok.frame()
            ok.send(1, b"still here")
            self.assertEqual(ok.frame(), (1, b"echo still here"))
            ok.close()
            http.close()
        finally:
            stop(process)
        self.assertEqual(sum(ends.values()), 90, ends)       # every fuzzed connection was answered with a frame (greeting, Close) or EOF, none hung


class SlowClient(unittest.TestCase):
    """WS-9: a hub member that never reads is dropped once its unsent output passes max_out (4 MiB); the others keep receiving every message, the server keeps serving."""

    def test_a_member_that_never_reads_does_not_hold_back_the_room(self):
        tmp = Path(tempfile.mkdtemp(prefix="native_ws_slow_"))
        source = tmp / "wsapp.yus"
        source.write_text(APP)
        built = subprocess.run([COMPILER, "build", str(source), "-o", str(tmp / "wsapp"), "--profile=v3"], cwd=ROOT, capture_output=True, text=True, timeout=900,
                               env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        process, port = start([str(tmp / "wsapp")], {"PATH": "/nonexistent"})
        try:
            slow = Client(port, "/chat", timeout=20)
            fast = Client(port, "/chat", timeout=20)
            self.assertEqual(fast.frame(), (1, b"joined"))
            big = b"x" * 900000
            began = time.time()
            replies = []
            for n in range(14):                       # 14 x 0.9 MB, about 12.6 MB to everybody
                fast.send(1, big)
                got = fast.frame()
                replies.append(got[1].decode())
            self.assertLess(time.time() - began, 15)  # the room was never held back by the member that does not read
            self.assertEqual(replies[0], "sent to 1 of 2")
            self.assertEqual(replies[-1], "sent to 0 of 1")      # the member that does not read was dropped from the hub once its backlog passed max_out
            http = Client(port, "/hello", upgrade=False)
            self.assertEqual((http.status, http.body), (200, b"hi"))
            http.close()
            # the member that never read was dropped: reading its socket now ends (frames the kernel buffered, then EOF or reset)
            slow.sock.settimeout(10)
            total, ended = 0, False
            try:
                while True:
                    chunk = slow.sock.recv(1 << 20)
                    if not chunk:
                        ended = True
                        break
                    total += len(chunk)
                    if total > 60 << 20:
                        break
            except (ConnectionError, socket.timeout):
                ended = True
            self.assertTrue(ended, "the slow member was not dropped (read %d bytes)" % total)
            self.assertLess(total, 8 << 20)           # about max_out (4 MiB) plus what the kernel buffered, nowhere near all 12.6 MB
            fast.close()
            slow.close()
            self.assertIsNone(process.poll())
        finally:
            stop(process)


class Shutdown(unittest.TestCase):
    def test_native_server_closes_open_connections_on_sigterm(self):
        tmp = Path(tempfile.mkdtemp(prefix="native_ws_stop_"))
        source = tmp / "wsapp.yus"
        source.write_text(APP)
        built = subprocess.run([COMPILER, "build", str(source), "-o", str(tmp / "wsapp"), "--profile=v3"], cwd=ROOT, capture_output=True, text=True, timeout=900,
                               env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        process, port = start([str(tmp / "wsapp")], {"PATH": "/nonexistent"})
        c = Client(port, "/echo/z")
        c.frame()
        process.send_signal(signal.SIGTERM)
        self.assertIn(c.frame(), (("close", 1000), ("close", 1001)))   # 1000 when the handler saw the shutdown first (as the reference), 1001 otherwise
        self.assertEqual(process.wait(10), 0)
        c.close()
        process.stdout.close()
        process.stderr.close()


if __name__ == "__main__":
    unittest.main()

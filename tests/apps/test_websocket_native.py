"""Tests of ecosystem/websocket (RFC 6455 server) and sse.yus through examples/apps/realtime, a native ELF.

Oracles: tests/apps/wsclient.py (an independent raw-socket RFC 6455 client written for these tests, also used to send deliberately broken frames) and,
when it is installed (it is not installed by the tests), the standard `websockets` package as a second, independent client.
Run: python3 -m unittest discover -s tests/apps -p test_websocket_native.py -v"""
import http.client
import socket
import struct
import threading
import time
import unittest
import urllib.request

import appsupport as A
from wsclient import WS, Closed, accept_of

APP = "examples/apps/realtime/realtime.yus"
MAXMSG = 100000

try:
    import websockets
    from websockets.sync.client import connect as ws_connect
except ImportError:      # pragma: no cover
    websockets = None


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(APP)
        cls.srv = A.Server(cls.elf, ["--port", 0, "--max-message", MAXMSG, "--timeout-ms", 1500])
        cls.port = cls.srv.port

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def assertAlive(self):
        self.assertTrue(self.srv.alive())
        with urllib.request.urlopen(self.srv.base + "/health", timeout=10) as r:
            self.assertEqual(r.status, 200)

    def ws(self, **kw):
        w = WS(self.port, **kw)
        self.addCleanup(w.close)
        return w


class TestHandshake(Base):
    def test_rfc_example_key(self):
        self.assertEqual(accept_of("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        w = self.ws(key="dGhlIHNhbXBsZSBub25jZQ==")
        self.assertEqual(w.response["status"], 101)
        self.assertEqual(w.response["headers"]["sec-websocket-accept"], "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        self.assertEqual(w.response["headers"]["upgrade"].lower(), "websocket")
        self.assertIn("upgrade", w.response["headers"]["connection"].lower())
        self.assertNotIn("sec-websocket-extensions", w.response["headers"])
        self.assertNotIn("sec-websocket-protocol", w.response["headers"])
        w.send_close(1000)
        w.expect_close(1000)

    def test_random_keys_get_the_right_accept(self):
        for _ in range(5):
            w = self.ws()
            self.assertEqual(w.response["status"], 101)
            self.assertEqual(w.response["headers"]["sec-websocket-accept"], accept_of(w.key))
            w.send_close(1000)
            w.expect_close(1000)

    def test_header_variants(self):
        w = self.ws(connection="keep-alive, Upgrade", upgrade="WebSocket")
        self.assertEqual(w.response["status"], 101)
        w.send_close(1000)
        w.expect_close(1000)

    def test_refusals(self):
        self.assertEqual(self.ws(version="12").response["status"], 426)
        self.assertEqual(self.ws(version="12").response["headers"]["sec-websocket-version"], "13")
        self.assertEqual(self.ws(version="").response["status"], 426)
        self.assertEqual(self.ws(key="").response["status"], 400)
        self.assertEqual(self.ws(key="c2hvcnQ=").response["status"], 400)          # decodes to 5 bytes, not 16
        self.assertEqual(self.ws(key="!!!!!!!!!!!!!!!!!!!!!!==").response["status"], 400)
        self.assertEqual(self.ws(connection="keep-alive").response["status"], 400)
        self.assertEqual(self.ws(connection="").response["status"], 400)
        self.assertEqual(self.ws(method="POST").response["status"], 400)
        self.assertEqual(self.ws(http_version="HTTP/1.0").response["status"], 400)
        self.assertEqual(self.ws(upgrade="").response["status"], 400)      # no Upgrade header: not a WebSocket request
        self.assertAlive()

    def test_plain_get_of_the_websocket_path_is_not_an_upgrade(self):
        with self.assertRaises(Exception) as cm:
            urllib.request.urlopen(self.srv.base + "/ws", timeout=10)
        self.assertEqual(cm.exception.code, 400)

    def test_origin_allow_list(self):
        srv = A.Server(self.elf, ["--port", 0, "--origin", "http://good.example"])
        try:
            def status(headers):
                w = WS(srv.port, headers=headers)
                try:
                    return w.response["status"]
                finally:
                    w.close()
            self.assertEqual(status({"Origin": "http://good.example"}), 101)
            self.assertEqual(status({"Origin": "http://evil.example"}), 403)
            self.assertEqual(status({}), 403)     # no Origin header at all: refused when a list is configured
            self.assertEqual(status({"Origin": "http://good.example.evil"}), 403)
        finally:
            srv.close()

    def test_frame_right_behind_the_handshake(self):
        # a client that does not wait for the 101 and pipelines its first frame
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        key = "dGhlIHNhbXBsZSBub25jZQ=="
        req = ("GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % key).encode()
        mask = b"\x01\x02\x03\x04"
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(b"early"))
        s.sendall(req + b"\x81\x85" + mask + body)
        data = b""
        end = time.time() + 5
        while b"echo: early" not in data and time.time() < end:
            data += s.recv(4096)
        s.close()
        self.assertIn(b"echo: early", data)


class TestMessages(Base):
    def test_text_echo_unicode_and_empty(self):
        w = self.ws()
        for t in ("hello", "", "Привет, мир 中 😀 é", "line\nbreak\ttab \"q\" \\"):
            w.send_text(t)
            self.assertEqual(w.recv_message(), "echo: " + t)
        w.send_close(1000)
        w.expect_close(1000)

    def test_binary_echo_all_bytes(self):
        w = self.ws()
        data = bytes(range(256)) * 3
        w.send_binary(data)
        self.assertEqual(w.recv_message(), data)
        w.send_binary(b"")
        self.assertEqual(w.recv_message(), b"")

    def test_length_encodings(self):
        w = self.ws()
        for n in (1, 124, 125, 126, 127, 128, 65535, 65536, 65537, MAXMSG):
            data = bytes((i * 7) % 256 for i in range(n))
            w.send_binary(data)
            self.assertEqual(w.recv_message(), data, n)

    def test_fragmented_client_message_with_interleaved_ping(self):
        w = self.ws()
        w.send_frame(1, "frag".encode(), fin=False)
        w.send_frame(9, b"mid")                       # a control frame between the fragments is allowed
        self.assertEqual(w.recv_message(answer_pings=False), ("pong", b"mid"))
        w.send_frame(0, "men".encode(), fin=False)
        w.send_frame(0, "ts é".encode(), fin=True)
        self.assertEqual(w.recv_message(), "echo: fragments é")
        # a multi-byte character cut between two fragments is valid
        e = "é".encode()
        w.send_frame(1, e[:1], fin=False)
        w.send_frame(0, e[1:], fin=True)
        self.assertEqual(w.recv_message(), "echo: é")

    def test_server_sends_fragments(self):
        w = self.ws()
        w.send_text("!frag")
        frames = [w.recv_frame() for _ in range(3)]
        self.assertEqual([(f["opcode"], f["fin"], f["payload"]) for f in frames], [(1, False, b"a"), (0, False, b"b"), (0, True, b"c")])

    def test_ping_pong(self):
        w = self.ws()
        for payload in (b"", b"x", bytes(range(125))):
            w.send_frame(9, payload)
            self.assertEqual(w.recv_message(answer_pings=False), ("pong", payload))
        w.send_text("!ping")
        self.assertEqual(w.recv_message(answer_pings=False), ("ping", bytes([1, 2, 3])))
        self.assertEqual(w.recv_message(), "pinged")
        w.send_frame(10, b"unsolicited pong")        # ignored
        w.send_text("still here")
        self.assertEqual(w.recv_message(), "echo: still here")

    def test_idle_connection_is_pinged_and_stays_usable(self):
        w = self.ws(timeout=10)
        m = w.recv_message(answer_pings=False)         # the server's receive() times out after 1.5 s and pings
        self.assertEqual(m, ("ping", b""))
        w.send_frame(10, b"")
        w.send_text("after idle")
        self.assertEqual(w.recv_message(), "echo: after idle")

    def test_large_server_message(self):
        w = self.ws()
        w.send_text("!big 70000")
        self.assertEqual(w.recv_message(), "x" * 70000)

    def test_masking_keys_vary(self):
        w = self.ws()
        for key in (b"\x00\x00\x00\x00", b"\xff\xff\xff\xff", b"\x12\x34\x56\x78"):
            w.send_frame(1, b"mask test", mask_key=key)
            self.assertEqual(w.recv_message(), "echo: mask test")


class TestClosing(Base):
    def test_client_close_is_echoed_then_tcp_closes(self):
        w = self.ws()
        w.send_close(1000, b"done")
        self.assertEqual(w.expect_close(1000), b"")      # the server echoes the code
        self.assertTrue(w.at_eof())
        self.assertAlive()

    def test_close_without_status_code(self):
        w = self.ws()
        w.send_close()
        m = w.recv_message()
        self.assertEqual(m, ("close", b""))
        self.assertTrue(w.at_eof())

    def test_valid_codes_are_echoed(self):
        for code in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011, 3000, 4999):
            w = self.ws()
            w.send_close(code)
            w.expect_close(code)
            self.assertTrue(w.at_eof())

    def test_server_initiated_close(self):
        w = self.ws()
        w.send_text("!close")
        self.assertEqual(w.expect_close(1000), b"bye")
        w.send_close(1000)                                 # the client's reply
        self.assertTrue(w.at_eof())
        self.assertAlive()

    def test_abrupt_disconnects_do_not_hurt_the_server(self):
        w = self.ws()
        w.close()
        self.assertAlive()
        w = self.ws()
        w.sock.sendall(b"\x81\x85\x01\x02")                # half a frame header, then gone
        w.close()
        self.assertAlive()
        w = self.ws()
        w.send_frame(2, b"x" * 1000)
        w.sock.sendall(b"\x82\xfe\x01\x00ab")              # announces more than it sends, then RST
        w.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        w.close()
        self.assertAlive()


class TestViolations(Base):
    def violation(self, code, action):
        w = self.ws()
        action(w)
        w.expect_close(code)
        self.assertTrue(w.at_eof(), "server must close the TCP connection after a protocol error")
        self.assertAlive()

    def test_unmasked_client_frame(self):
        self.violation(1002, lambda w: w.send_frame(1, b"x", mask=False))

    def test_reserved_bits(self):
        for rsv in (1, 2, 4, 7):
            self.violation(1002, lambda w, rsv=rsv: w.send_frame(1, b"x", rsv=rsv))

    def test_unknown_opcodes(self):
        for op in (3, 4, 5, 6, 7, 11, 12, 13, 14, 15):
            self.violation(1002, lambda w, op=op: w.send_frame(op, b"x"))

    def test_bad_control_frames(self):
        self.violation(1002, lambda w: w.send_frame(9, b"x", fin=False))             # fragmented ping
        self.violation(1002, lambda w: w.send_frame(9, b"x" * 126))                  # too long
        self.violation(1002, lambda w: w.send_frame(8, b"\x03\xe8" + b"x" * 124))    # 126-byte close

    def test_bad_fragmentation(self):
        self.violation(1002, lambda w: w.send_frame(0, b"orphan"))                   # continuation without a start
        def interleave(w):
            w.send_frame(1, b"a", fin=False)
            w.send_frame(1, b"b")                                                    # a new message inside a fragmented one
        self.violation(1002, interleave)

    def test_invalid_utf8(self):
        self.violation(1007, lambda w: w.send_frame(1, b"\xff\xfe"))
        self.violation(1007, lambda w: w.send_frame(1, b"\xc0\x80"))                 # overlong
        self.violation(1007, lambda w: w.send_frame(1, b"\xed\xa0\x80"))             # surrogate
        self.violation(1007, lambda w: w.send_frame(1, b"\xf4\x90\x80\x80"))         # above U+10FFFF
        def fragmented(w):
            w.send_frame(1, b"ok \xe2\x82", fin=False)
            w.send_frame(0, b"x")                                                    # the cut character is not completed
        self.violation(1007, fragmented)

    def test_invalid_utf8_in_binary_is_fine(self):
        w = self.ws()
        w.send_binary(b"\xff\xfe\x00")
        self.assertEqual(w.recv_message(), b"\xff\xfe\x00")

    def test_bad_close_frames(self):
        for code in (1004, 1005, 1006, 999, 1012, 2999, 5000, 0):
            self.violation(1002, lambda w, code=code: w.send_close(code))
        self.violation(1002, lambda w: w.send_close(raw=b"\x03"))                    # one byte payload
        self.violation(1007, lambda w: w.send_close(1000, b"\xff\xfe"))              # reason not UTF-8

    def test_message_limits(self):
        self.violation(1009, lambda w: w.send_binary(b"x" * (MAXMSG + 1)))
        def fragments(w):
            for i in range(3):
                w.send_frame(2 if i == 0 else 0, b"y" * 40000, fin=False)
        self.violation(1009, fragments)
        # declared length far beyond the limit: refused from the header alone, the payload is never sent
        self.violation(1009, lambda w: w.send_frame(2, b"", length_override=2 ** 40))
        self.violation(1009, lambda w: w.send_frame(2, b"", length_override=MAXMSG + 1))

    def test_64bit_length_with_top_bit(self):
        self.violation(1002, lambda w: w.send_frame(2, b"", length_override=2 ** 63 + 5))

    def test_server_survives_a_garbage_stream(self):
        import random
        rng = random.Random(61)
        for i in range(40):
            w = self.ws()
            w.sock.sendall(bytes(rng.randrange(256) for _ in range(rng.randrange(1, 200))))
            w.sock.shutdown(socket.SHUT_WR)
            w.at_eof(timeout=3)
            w.close()
        self.assertAlive()


class TestOpenSocketsDoNotBlock(Base):
    def test_an_open_websocket_does_not_block_other_clients(self):
        # this replaced the round-2 test that documented "one connection at a time": the poll loop serves everybody
        w = self.ws(timeout=10)
        w.send_text("occupy")
        self.assertEqual(w.recv_message(), "echo: occupy")
        t0 = time.time()
        for _ in range(10):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("GET", "/health")
            self.assertEqual(c.getresponse().status, 200)
            c.close()
        self.assertLess(time.time() - t0, 2)
        w.send_text("still here")
        self.assertEqual(w.recv_message(), "echo: still here")
        w.send_close(1000)
        w.expect_close(1000)


def read_sse_events(sock, want, timeout=20):
    """Collect `want` data lines of event "msg" from a raw SSE socket.  Only COMPLETE lines count: a data line whose end has not arrived yet waits for the next
    recv().  (The first version counted a partial last line as an event; under CPU load the reader catches up with the writer, the last 60000-byte event arrives in
    pieces, and the test saw a truncated element: reproduced 8 of 15 runs with 4 CPU burners, the truncated element was always the last one.)"""
    sock.settimeout(timeout)
    buf = bytearray()
    in_body = False
    got = []
    while len(got) < want:
        chunk = sock.recv(65536)
        if not chunk:
            break
        buf += chunk
        if not in_body:
            end = buf.find(b"\r\n\r\n")
            if end < 0:
                continue
            del buf[:end + 4]
            in_body = True
        while len(got) < want:
            nl = buf.find(b"\n")
            if nl < 0:
                break
            line = bytes(buf[:nl])
            del buf[:nl + 1]
            if line.startswith(b"data: "):
                got.append(line[6:].decode())
    return got


class TestFanOut(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(APP)

    def start(self, *args):
        srv = A.Server(self.elf, ["--port", 0, "--timeout-ms", 5000, *args])
        self.addCleanup(srv.close)
        return srv

    def publish(self, srv, text):
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
        c.request("POST", "/publish", body=text.encode())
        r = c.getresponse()
        import json
        out = json.loads(r.read())
        c.close()
        return out

    def stats(self, srv):
        import json
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
        c.request("GET", "/stats")
        out = json.loads(c.getresponse().read())
        c.close()
        return out

    def test_publish_reaches_80_sse_and_40_websocket_subscribers_in_order(self):
        srv = self.start()
        feeds = []
        for _ in range(80):
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.send(b"GET /feed HTTP/1.1\r\nHost: x\r\n\r\n")
            feeds.append(s)
        wss = []
        for _ in range(40):
            w = WS(srv.port, timeout=20)
            w.send_text("!sub")
            self.assertEqual(w.recv_message(), "subscribed")
            wss.append(w)
        deadline = time.time() + 10
        while time.time() < deadline and self.stats(srv)["sse"] < 80:
            time.sleep(0.1)
        self.assertEqual((self.stats(srv)["sse"], self.stats(srv)["ws"]), (80, 40))
        for i in range(25):
            r = self.publish(srv, "message %d \u00e9" % i)
            self.assertEqual(r, {"sse": 80, "ws": 40, "dropped": 0})
        for s in feeds:
            self.assertEqual(read_sse_events(s, 25), ["message %d \u00e9" % i for i in range(25)])
            s.close()
        for w in wss:
            self.assertEqual([w.recv_message() for _ in range(25)], ["message %d \u00e9" % i for i in range(25)])
            w.close()

    def test_departed_subscribers_are_forgotten_and_the_rest_still_served(self):
        srv = self.start()
        feeds = []
        for _ in range(30):
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.send(b"GET /feed HTTP/1.1\r\nHost: x\r\n\r\n")
            feeds.append(s)
        w = WS(srv.port, timeout=20)
        w.send_text("!sub")
        w.recv_message()
        time.sleep(0.5)
        for s in feeds[:20]:
            s.close()
        w.close()
        time.sleep(0.5)
        self.publish(srv, "after leaving")          # writes to dead sockets: they are dropped
        deadline = time.time() + 10
        st = {}
        while time.time() < deadline:
            st = self.stats(srv)
            if st["sse"] == 10 and st["sockets"] == 0:
                break
            time.sleep(0.2)
        self.assertEqual((st["sse"], st["sockets"], st["ws"]), (10, 0, 0), st)
        for s in feeds[20:]:
            self.assertEqual(read_sse_events(s, 1), ["after leaving"])
            s.close()

    def test_a_subscriber_that_never_reads_is_dropped_and_others_keep_receiving(self):
        srv = self.start("--max-out", 200000)
        slow = socket.create_connection(("127.0.0.1", srv.port))
        self.addCleanup(slow.close)
        slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        slow.send(b"GET /feed HTTP/1.1\r\nHost: x\r\n\r\n")
        fast = socket.create_connection(("127.0.0.1", srv.port))
        self.addCleanup(fast.close)
        fast.send(b"GET /feed HTTP/1.1\r\nHost: x\r\n\r\n")
        result = {}
        n = 150

        def reader():
            result["got"] = read_sse_events(fast, n, timeout=60)

        th = threading.Thread(target=reader)
        th.start()
        time.sleep(0.3)
        big = "z" * 60000          # 9 MB in total: more than the kernel buffers of the stalled socket plus max_out
        dropped = 0
        t0 = time.time()
        for i in range(n):
            dropped += self.publish(srv, big)["dropped"]
        self.assertLess(time.time() - t0, 40)
        th.join(60)
        self.assertEqual(dropped, 1)                    # exactly the stalled subscriber, once
        self.assertEqual(self.stats(srv)["sse"], 1)
        self.assertEqual(len(result["got"]), n)         # the healthy subscriber lost nothing
        self.assertTrue(all(g == big for g in result["got"]))

    def test_many_timed_event_streams_run_at_once(self):
        srv = self.start()
        socks = []
        t0 = time.time()
        for i in range(50):
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.send(b"GET /events?count=5&interval_ms=100&name=t HTTP/1.1\r\nHost: x\r\n\r\n")
            socks.append(s)
        for s in socks:
            s.settimeout(20)
            buf = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
            self.assertEqual(buf.count(b"event: t\n"), 5)
            self.assertIn(b": done", buf)
            s.close()
        self.assertLess(time.time() - t0, 6)           # 50 streams x 0.5 s in parallel, not 25 s one after another

    def test_websocket_ping_and_http_requests_interleave_with_a_flood_of_messages(self):
        srv = self.start()
        w = WS(srv.port, timeout=20)
        for i in range(300):
            w.send_text("m%d" % i)
        for i in range(300):
            self.assertEqual(w.recv_message(), "echo: m%d" % i)
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        c.request("GET", "/health")
        self.assertEqual(c.getresponse().status, 200)
        c.close()
        w.close()


@unittest.skipIf(websockets is None, "the websockets package is not installed")
class TestWithWebsocketsPackage(Base):
    def test_text_and_binary(self):
        with ws_connect("ws://127.0.0.1:%d/ws" % self.port, open_timeout=10, max_size=None) as c:
            c.send("hello é 😀")
            self.assertEqual(c.recv(timeout=10), "echo: hello é 😀")
            c.send(bytes(range(256)))
            self.assertEqual(c.recv(timeout=10), bytes(range(256)))
            c.send("x" * 60000)
            self.assertEqual(c.recv(timeout=10), "echo: " + "x" * 60000)

    def test_fragmented_send_and_ping(self):
        with ws_connect("ws://127.0.0.1:%d/ws" % self.port, open_timeout=10) as c:
            c.send(["frag", "ment", "ed"])                # the library sends three frames
            self.assertEqual(c.recv(timeout=10), "echo: fragmented")
            pong = c.ping(b"abc")
            self.assertTrue(pong.wait(10))

    def test_server_fragments_and_close_code(self):
        with ws_connect("ws://127.0.0.1:%d/ws" % self.port, open_timeout=10) as c:
            c.send("!frag")
            self.assertEqual(c.recv(timeout=10), "abc")
            c.send("!close")
            with self.assertRaises(websockets.exceptions.ConnectionClosedOK) as cm:
                c.recv(timeout=10)
            self.assertEqual((cm.exception.rcvd.code, cm.exception.rcvd.reason), (1000, "bye"))
        self.assertAlive()

    def test_library_close_handshake(self):
        c = ws_connect("ws://127.0.0.1:%d/ws" % self.port, open_timeout=10)
        c.close(1001, "leaving")
        self.assertEqual(c.protocol.close_code, 1001)
        self.assertAlive()

    def test_message_over_the_limit_closes_with_1009(self):
        with ws_connect("ws://127.0.0.1:%d/ws" % self.port, open_timeout=10, max_size=None) as c:
            c.send(b"z" * (MAXMSG + 10))
            with self.assertRaises(websockets.exceptions.ConnectionClosed) as cm:
                c.recv(timeout=10)
            self.assertEqual(cm.exception.rcvd.code, 1009)


def read_sse(port, path, headers=None, limit=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    c.request("GET", path, headers=headers or {})
    r = c.getresponse()
    raw = b""
    while True:
        chunk = r.read(256)
        if not chunk:
            break
        raw += chunk
        if limit and raw.count(b"\n\n") >= limit:
            break
    c.close()
    return r, raw.decode()


class TestSSE(Base):
    def test_stream_format_and_end(self):
        r, text = read_sse(self.port, "/events?count=4&interval_ms=20")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "text/event-stream; charset=utf-8")
        self.assertEqual(r.getheader("Cache-Control"), "no-cache")
        self.assertIsNone(r.getheader("Content-Length"))
        blocks = text.split("\n\n")
        self.assertEqual(blocks[0], "retry: 1500")
        events = [b for b in blocks[1:] if b.startswith("event:")]
        self.assertEqual(len(events), 4)
        self.assertEqual(events[0], "event: tick\nid: 1\ndata: counter 1\ndata: second line")
        self.assertEqual(events[3], "event: tick\nid: 4\ndata: counter 4\ndata: second line")
        self.assertIn(": done", blocks)
        self.assertTrue(text.endswith("\n\n"))

    def test_last_event_id_resumes(self):
        r, text = read_sse(self.port, "/events?count=2&interval_ms=0", headers={"Last-Event-ID": "41"})
        self.assertIn("id: 42\n", text)
        self.assertIn("id: 43\n", text)
        self.assertNotIn("id: 1\n", text)

    def test_field_injection_is_neutralised(self):
        r, text = read_sse(self.port, "/events?count=1&interval_ms=0&name=a%0d%0adata:%20evil%0aid:%20999")
        lines = text.split("\n")
        self.assertFalse([l for l in lines if l.startswith("data: evil") or l.startswith("id: 999")], lines)
        self.assertIn("event: a  data: evil id: 999\n", text)

    def test_bad_parameters(self):
        for q in ("count=-1", "count=100000", "interval_ms=999999", "count=abc"):
            r, text = read_sse(self.port, "/events?" + q)
            self.assertEqual(r.status, 400, q)
        self.assertAlive()

    def test_client_leaving_mid_stream(self):
        r, text = read_sse(self.port, "/events?count=1000&interval_ms=5", limit=3)     # reads 3 blocks, then closes
        self.assertGreaterEqual(text.count("\n\n"), 3)
        time.sleep(0.2)
        self.assertAlive()
        r, text = read_sse(self.port, "/events?count=2&interval_ms=0")
        self.assertEqual(r.status, 200)

    def test_page_is_served(self):
        with urllib.request.urlopen(self.srv.base + "/", timeout=10) as r:
            body = r.read().decode()
        self.assertIn("new WebSocket", body)
        self.assertIn("EventSource", body)


if __name__ == "__main__":
    unittest.main()

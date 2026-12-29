"""Stage H3: the WebSocket CLIENT of ecosystem/websocket/client.yus (subprotocols, permessage-deflate) against an independent raw-socket server.

The server is tests/apps/wsz.py RawServer: hand-written RFC 6455 / RFC 7692 on raw sockets with Python's zlib as the oracle of every DEFLATE byte.  The client under test is a
native ELF (tests/apps/yus/ws_client_tool.yus) that is driven line by line over standard input.  Checked: the handshake headers the client sends, what it does with every
kind of answer (a subprotocol that was not offered, two values, a malformed value; an extension that was not offered, unknown or repeated parameters, no
server_no_context_takeover, client_max_window_bits that was not offered), compression of outgoing messages above the threshold (RSV1 on the first frame only), inflation of
incoming ones (also fragmented, also with a small server window), and every protocol error the RFC names (RSV1 without agreement, on a continuation or control frame,
RSV2/3, damaged compressed data -> 1007, a decompression bomb -> 1009, oversized messages -> 1009) with the Close code the SERVER side saw.
At the end the client talks to the native server of tests/apps/yus/ws_compat_server.yus (native against native).
Run: python3 -m unittest discover -s tests/apps -p test_ws_client_h3.py -v"""
import hashlib
import json
import struct
import subprocess
import threading
import unittest
import zlib

import appsupport as A
from wsz import RawServer, deflate_message, inflate_message, TAIL
from test_ws_compat import gen_text, pattern, noise, jsonish

TOOL = "tests/apps/yus/ws_client_tool.yus"
COMPAT = "tests/apps/yus/ws_compat_server.yus"
OFFER = "permessage-deflate; client_no_context_takeover; server_no_context_takeover"
AGREED = "permessage-deflate; server_no_context_takeover; client_no_context_takeover"


def sha1(data):
    return hashlib.sha1(data).hexdigest()


class Tool:
    """The native client program: one JSON line per answer."""

    def __init__(self, port, *args, path="/ws"):
        self.proc = subprocess.Popen(A.delayed([str(A.build(TOOL)), "ws://127.0.0.1:%d%s" % (port, path), *args]), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     env={"PATH": "/usr/bin:/bin"})
        self.first = json.loads(self.proc.stdout.readline())

    def cmd(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def send(self, kind, data):
        return self.cmd("send%s %s" % (kind, data.hex()))

    def recv(self, ms=5000):
        return self.cmd("recv %d" % ms)

    def finish(self):
        try:
            self.proc.stdin.write("quit\n")
            self.proc.stdin.flush()
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        err = self.proc.stderr.read()
        for pipe in (self.proc.stdout, self.proc.stderr):
            pipe.close()
        return err


class ClientCase(unittest.TestCase):
    def serve(self, script, answer=None):
        srv = RawServer(script, answer)
        self.addCleanup(srv.close)
        return srv

    def tool(self, srv, *args, **kw):
        t = Tool(srv.port, *args, **kw)
        self.addCleanup(t.finish)
        return t

    def settle(self, srv, n=1):
        self.assertTrue(srv.wait_completed(n), "the server script did not end")
        self.assertEqual(srv.errors, [])


def echo_script(compress=True, level=6):
    seen = []

    def script(ctx, request):
        while True:
            m = ctx.recv_message()
            if m[0] == "close":
                ctx.send_frame(8, m[1][:2])
                return
            kind, data, compressed = m
            seen.append((kind, len(data), compressed))
            ctx.send_message(kind, data, compress=compress, level=level)
    script.seen = seen
    return script


class TestDefaultsDoNotChange(ClientCase):
    def test_no_options_no_new_headers_and_nothing_is_negotiated(self):
        srv = self.serve(echo_script(compress=False))
        t = self.tool(srv)
        self.assertEqual(t.first, {"connected": True, "protocol": None, "compressed": False})
        headers = srv.requests[0]["headers"]
        self.assertNotIn("sec-websocket-protocol", headers)
        self.assertNotIn("sec-websocket-extensions", headers)
        self.assertEqual(headers["sec-websocket-version"], "13")
        self.assertEqual(t.send("text", b"hello"), {"sent": "text"})
        self.assertEqual(t.recv()["sha1"], sha1(b"hello"))
        t.cmd("close 1000")
        self.settle(srv)

    def test_a_large_message_is_never_compressed_without_the_option(self):
        script = echo_script(compress=False)
        srv = self.serve(script)
        t = self.tool(srv)
        t.cmd("gentext 100000")
        self.assertEqual(t.recv()["sha1"], sha1(gen_text(100000).encode()))
        t.cmd("close 1000")
        self.settle(srv)
        self.assertEqual(script.seen, [(1, 100000, False)])

    def test_an_unsolicited_subprotocol_or_extension_in_the_answer_fails_the_connection(self):
        for header, value, text in (("Sec-WebSocket-Protocol", "chat", "was not offered"), ("Sec-WebSocket-Extensions", "permessage-deflate", "was not offered"),
                                    ("Sec-WebSocket-Extensions", "x-foo", "was not offered")):
            srv = self.serve(lambda ctx, req: None, {header: value})
            t = Tool(srv.port)
            self.assertIn("connect_error", t.first, (header, value))
            self.assertIn(text, t.first["connect_error"])
            t.finish()
            srv.close()


class TestSubprotocols(ClientCase):
    def test_offer_and_choice(self):
        srv = self.serve(lambda ctx, req: None, lambda req: {"Sec-WebSocket-Protocol": "b"})
        t = self.tool(srv, "protocols=a,b,c")
        self.assertEqual(srv.requests[0]["headers"]["sec-websocket-protocol"], "a, b, c")
        self.assertEqual(t.first, {"connected": True, "protocol": "b", "compressed": False})
        self.assertEqual(t.cmd("info"), {"open": True, "protocol": "b", "compressed": False})

    def test_the_server_may_choose_nothing(self):
        srv = self.serve(lambda ctx, req: None, {})
        t = self.tool(srv, "protocols=a,b")
        self.assertEqual(t.first, {"connected": True, "protocol": None, "compressed": False})

    def test_every_subprotocol_the_client_offered_can_be_chosen(self):
        for name in ("a", "chat.v2", "X-Y_z", "!#$%&'*+-.^_`|~09AZaz"):
            srv = self.serve(lambda ctx, req: None, {"Sec-WebSocket-Protocol": name})
            t = Tool(srv.port, "protocols=" + name + ",other")
            self.assertEqual(t.first.get("protocol"), name, (name, t.first))
            t.finish()
            srv.close()

    def test_an_answer_that_was_not_offered_or_is_not_one_token_fails(self):
        for answer in ("zzz", "a, b", "a,b", "A", "a b", "", "a;q=1", "\"a\""):
            srv = self.serve(lambda ctx, req: None, {"Sec-WebSocket-Protocol": answer})
            t = Tool(srv.port, "protocols=a,b")
            self.assertIn("connect_error", t.first, answer)
            self.assertIn("std.websocket.connect", t.first["connect_error"])
            t.finish()
            srv.close()

    def test_two_answer_lines_fail(self):
        # RawServer writes a dict: use one header written twice through a custom script of the handshake
        import socket

        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        def run():
            s, _ = listener.accept()
            raw = s.recv(4096).decode()
            key = [l.split(":", 1)[1].strip() for l in raw.split("\r\n") if l.lower().startswith("sec-websocket-key")][0]
            import base64
            acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            s.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\nSec-WebSocket-Protocol: a\r\nSec-WebSocket-Protocol: b\r\n\r\n" % acc).encode())
            s.recv(10)
            s.close()
        th = threading.Thread(target=run, daemon=True)
        th.start()
        t = Tool(port, "protocols=a,b")
        self.assertIn("connect_error", t.first)
        t.finish()
        listener.close()

    def test_bad_option_values_throw_before_anything_is_sent(self):
        srv = self.serve(lambda ctx, req: None)
        for value in ("bad name", "a,a", "a,,b", "ü", "a/b", "a;b", ","):
            t = Tool(srv.port, "protocols=" + value)
            self.assertIn("connect_error", t.first, value)
            self.assertIn("std.websocket.connect", t.first["connect_error"])
            t.finish()
        self.assertEqual(srv.requests, [])        # not one connection was made

    def test_the_other_options_are_checked_too(self):
        srv = self.serve(lambda ctx, req: None)
        for arg in ("level=0", "level=5000", "threshold=-1", "ratio=-5", "max=0", "max=99999999"):
            t = Tool(srv.port, arg)
            self.assertIn("connect_error", t.first, arg)
            t.finish()
        self.assertEqual(srv.requests, [])


class TestDeflateNegotiation(ClientCase):
    def test_the_offer(self):
        srv = self.serve(lambda ctx, req: None, {"Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1")
        self.assertEqual(srv.requests[0]["headers"]["sec-websocket-extensions"], OFFER)
        self.assertEqual(t.first, {"connected": True, "protocol": None, "compressed": True})

    def test_a_server_that_does_not_compress_is_fine(self):
        srv = self.serve(lambda ctx, req: None, {})
        t = self.tool(srv, "deflate=1")
        self.assertEqual(t.first, {"connected": True, "protocol": None, "compressed": False})

    def test_acceptable_answers(self):
        for answer in (AGREED, "permessage-deflate; server_no_context_takeover", "permessage-deflate;server_no_context_takeover;client_no_context_takeover",
                       "permessage-deflate; server_no_context_takeover; server_max_window_bits=10", "permessage-deflate; server_no_context_takeover; server_max_window_bits=\"9\"",
                       "PERMESSAGE-DEFLATE; Server_No_Context_Takeover"):
            srv = self.serve(lambda ctx, req: None, {"Sec-WebSocket-Extensions": answer})
            t = Tool(srv.port, "deflate=1")
            self.assertEqual(t.first.get("compressed"), True, (answer, t.first))
            t.finish()
            srv.close()

    def test_unusable_answers_fail_the_connection(self):
        bad = [
            ("permessage-deflate", "server_no_context_takeover"),                                            # context takeover on the server side: not supported
            ("permessage-deflate; client_no_context_takeover", "server_no_context_takeover"),
            ("permessage-deflate; server_no_context_takeover; client_max_window_bits=12", "client_max_window_bits"),   # was not offered
            ("permessage-deflate; server_no_context_takeover; unknown", "unknown"),
            ("permessage-deflate; server_no_context_takeover; server_no_context_takeover", "repeated"),
            ("permessage-deflate; server_no_context_takeover; server_max_window_bits=7", "server_max_window_bits"),
            ("permessage-deflate; server_no_context_takeover; server_max_window_bits=16", "server_max_window_bits"),
            ("permessage-deflate; server_no_context_takeover; server_max_window_bits", "server_max_window_bits"),
            ("permessage-deflate; server_no_context_takeover=1", "no value"),
            ("permessage-deflate, permessage-deflate; server_no_context_takeover", "not offered"),             # two entries
            ("permessage-deflate; server_no_context_takeover, x-foo", "not offered"),
            ("x-foo", "not offered"),
            ("permessage-deflate; a=\"b", "malformed"),
            ("permessage-deflate;", "malformed"),
        ]
        for answer, word in bad:
            srv = self.serve(lambda ctx, req: None, {"Sec-WebSocket-Extensions": answer})
            t = Tool(srv.port, "deflate=1")
            self.assertIn("connect_error", t.first, answer)
            self.assertIn(word, t.first["connect_error"], answer)
            t.finish()
            srv.close()

    def test_both_features_in_one_handshake(self):
        srv = self.serve(lambda ctx, req: None, {"Sec-WebSocket-Protocol": "chat.v2", "Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1", "protocols=chat.v2,chat.v1")
        self.assertEqual(t.first, {"connected": True, "protocol": "chat.v2", "compressed": True})


class TestDeflateMessages(ClientCase):
    def test_outgoing_messages_are_compressed_above_the_threshold_only_when_it_pays(self):
        script = echo_script(compress=True)
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1", "ratio=0")       # the test data repeats itself 1000 times over: the default ratio limit of 128 would end the connection
        plan = [("text", "gentext 100", False), ("text", "gentext 255", False), ("text", "gentext 256", True), ("text", "gentext 5000", True), ("text", "gentext 300000", True),
                ("bin", "genbin 2000", True), ("bin", "genbin 300000", True), ("bin", "genrand 3000", False)]
        want = {"gentext": lambda n: gen_text(n).encode(), "genbin": pattern, "genrand": noise}
        for kind, cmd, compressed in plan:
            name, n = cmd.split()
            self.assertEqual(t.cmd(cmd), {"sent": "text" if kind == "text" else "binary"})
            ev = t.recv(20000)
            self.assertEqual((ev["type"], ev["len"], ev["sha1"]), ("text" if kind == "text" else "binary", int(n), sha1(want[name](int(n)))), cmd)
        t.cmd("close 1000")
        self.settle(srv)
        self.assertEqual([c for _, _, c in script.seen], [p[2] for p in plan])

    def test_empty_and_tiny_messages(self):
        script = echo_script(compress=True)
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1", "threshold=0")
        for data in (b"", b"a", b"ab", b"a" * 50):
            t.send("text", data)
            self.assertEqual(t.recv()["sha1"], sha1(data))
            t.send("bin", data)
            self.assertEqual(t.recv()["sha1"], sha1(data))
        t.cmd("close 1000")
        self.settle(srv)

    def test_the_threshold_and_level_options(self):
        script = echo_script(compress=False)
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1", "threshold=5000", "level=1")
        t.cmd("gentext 4999")
        t.recv()
        t.cmd("gentext 5000")
        t.recv()
        t.cmd("close 1000")
        self.settle(srv)
        self.assertEqual([c for _, _, c in script.seen], [False, True])

    def test_incoming_compressed_messages_of_all_kinds(self):
        text = jsonish(70000)

        def script(ctx, request):
            ctx.send_message(1, text.encode(), compress=True)
            ctx.send_message(2, pattern(100000), compress=True)
            ctx.send_message(1, text.encode(), compress=True, fragments=5)
            ctx.send_message(1, b"", compress=True)
            ctx.send_message(1, b"plain one")
            # a ping in the middle of a compressed fragmented message
            packed = deflate_message(text.encode())
            half = len(packed) // 2
            ctx.send_frame(2, packed[:half], fin=False, rsv=4)
            ctx.send_frame(9, b"mid")
            ctx.send_frame(0, packed[half:])
            # the empty message as the single byte 00, and a message that ends with a BFINAL block
            ctx.send_frame(1, b"\x00", rsv=4)
            c = zlib.compressobj(6, zlib.DEFLATED, -15)
            ctx.send_frame(1, c.compress(b"final " * 100) + c.flush(), rsv=4)
            m = ctx.recv_message()      # the client's Close
            if m[0] == "close":
                ctx.send_frame(8, m[1][:2])
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1")
        expect = [text.encode(), pattern(100000), text.encode(), b"", b"plain one"]
        for data in expect:
            ev = t.recv(10000)
            self.assertEqual((ev["len"], ev["sha1"]), (len(data), sha1(data)))
        ev = t.recv(10000)
        self.assertEqual((ev["type"], ev["len"], ev["sha1"]), ("binary", len(text), sha1(text.encode())))
        self.assertEqual(t.recv(10000)["len"], 0)
        ev = t.recv(10000)
        self.assertEqual(ev["sha1"], sha1(b"final " * 100))
        t.cmd("close 1000")

    def test_server_max_window_bits_in_the_answer(self):
        text = gen_text(50000).encode()

        def script(ctx, request):
            c = zlib.compressobj(6, zlib.DEFLATED, -9)
            ctx.send_frame(1, (c.compress(text) + c.flush(zlib.Z_SYNC_FLUSH))[:-4], rsv=4)
            m = ctx.recv_message()
            if m[0] == "close":
                ctx.send_frame(8, m[1][:2])
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED + "; server_max_window_bits=9"})
        t = self.tool(srv, "deflate=1")
        self.assertTrue(t.first["compressed"])
        self.assertEqual(t.recv(10000)["sha1"], sha1(text))
        t.cmd("close 1000")

    def test_close_handshake_with_compression_agreed(self):
        got = []

        def script(ctx, request):
            ctx.send_close(4001, b"bye")
            got.append(ctx.recv_frame())
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1")
        self.assertEqual(t.recv(), {"type": "close", "code": 4001, "reason": "bye"})
        self.assertTrue(srv.wait_completed())
        f = got[0]
        self.assertEqual((f["opcode"], f["rsv"], f["masked"], struct.unpack(">H", f["payload"][:2])[0]), (8, 0, True, 4001))

    def test_every_frame_the_client_sends_is_masked_and_control_frames_are_plain(self):
        frames = []

        def script(ctx, request):
            while True:
                f = ctx.recv_frame()
                frames.append(f)
                if f["opcode"] == 8:
                    ctx.send_frame(8, f["payload"][:2])
                    return
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = self.tool(srv, "deflate=1")
        t.cmd("gentext 3000")
        t.cmd("ping " + (b"x" * 125).hex())
        t.cmd("genbin 3000")
        t.cmd("close 1000")
        self.settle(srv)
        self.assertEqual([(f["opcode"], f["rsv"], f["masked"], f["fin"]) for f in frames], [(1, 4, True, True), (9, 0, True, True), (2, 4, True, True), (8, 0, True, True)])


class TestProtocolErrors(ClientCase):
    """What the client does with frames that break the rules: it sends Close with the right code, drops the connection and reports the error."""

    def case(self, script_frames, deflate, want_code, want_text, answer=AGREED):
        seen = []

        def script(ctx, request):
            script_frames(ctx)
            try:
                f = ctx.recv_frame()
                seen.append(f)
            except Exception:       # the client may drop the connection first
                pass
        srv = self.serve(script, {"Sec-WebSocket-Extensions": answer} if deflate else {})
        t = Tool(srv.port, *(["deflate=1"] if deflate else []))
        self.addCleanup(t.finish)
        self.assertTrue(t.first.get("connected"), t.first)
        ev = t.recv(5000)
        self.assertIn("error", ev, ev)
        self.assertIn("protocol error", ev["error"])
        self.assertIn(want_text, ev["error"])
        self.assertTrue(srv.wait_completed())
        self.assertEqual(len(seen), 1, seen)
        self.assertEqual((seen[0]["opcode"], struct.unpack(">H", seen[0]["payload"][:2])[0]), (8, want_code))

    def test_rsv1_when_nothing_was_agreed(self):
        self.case(lambda ctx: ctx.send_frame(1, deflate_message(b"hello " * 100), rsv=4), False, 1002, "reserved bits")

    def test_rsv1_on_a_continuation_frame(self):
        packed = deflate_message(jsonish(5000).encode())

        def frames(ctx):
            ctx.send_frame(1, packed[:20], fin=False, rsv=4)
            ctx.send_frame(0, packed[20:], rsv=4)
        self.case(frames, True, 1002, "RSV1")

    def test_rsv1_on_a_control_frame(self):
        self.case(lambda ctx: ctx.send_frame(9, b"x", rsv=4), True, 1002, "reserved bits")

    def test_rsv2_and_rsv3(self):
        for rsv in (1, 2, 3, 5, 6, 7):
            self.case(lambda ctx, rsv=rsv: ctx.send_frame(1, b"hello", rsv=rsv), True, 1002, "reserved bits")

    def test_damaged_compressed_data_is_1007(self):
        self.case(lambda ctx: ctx.send_frame(1, b"\xff\xff\xff\xff", rsv=4), True, 1007, "invalid compressed data")

    def test_invalid_utf8_after_inflating_is_1007(self):
        def frames(ctx):
            ctx.send_message(1, b"abc \xff\xfe def " * 50, compress=True)
        self.case(frames, True, 1007, "not valid UTF-8")

    def test_a_decompression_bomb_is_1009(self):
        def frames(ctx):
            ctx.send_frame(2, deflate_message(b"\x00" * (20 * 1024 * 1024), level=9), rsv=4)
        self.case(frames, True, 1009, "too big")

    def test_a_message_over_max_message_is_1009_also_when_compressed(self):
        seen = []

        def script(ctx, request):
            ctx.send_message(1, jsonish(60000).encode(), compress=True)
            try:
                seen.append(ctx.recv_frame())
            except Exception:
                pass
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = Tool(srv.port, "deflate=1", "max=50000", "ratio=0")
        self.addCleanup(t.finish)
        ev = t.recv(5000)
        self.assertIn("too big", ev["error"])
        self.assertTrue(srv.wait_completed())
        self.assertEqual(struct.unpack(">H", seen[0]["payload"][:2])[0], 1009)

    def test_the_ratio_option(self):
        seen = []
        data = b"\x00" * 200000

        def script(ctx, request):
            ctx.send_frame(2, deflate_message(data, level=9), rsv=4)
            try:
                seen.append(ctx.recv_frame())
            except Exception:
                pass
        srv = self.serve(script, {"Sec-WebSocket-Extensions": AGREED})
        t = Tool(srv.port, "deflate=1", "ratio=0")          # no ratio limit: 200000 zeros are fine under the default max_message
        self.addCleanup(t.finish)
        self.assertEqual(t.recv(5000)["len"], 200000)
        t.cmd("close 1000")
        self.assertTrue(srv.wait_completed())

    def test_max_message_without_compression(self):
        def frames(ctx):
            ctx.send_frame(1, b"a" * 1001)
        seen = []

        def script(ctx, request):
            frames(ctx)
            try:
                seen.append(ctx.recv_frame())
            except Exception:
                pass
        srv = self.serve(script, {})
        t = Tool(srv.port, "max=1000")
        self.addCleanup(t.finish)
        self.assertIn("too big", t.recv(5000)["error"])
        self.assertTrue(srv.wait_completed())
        self.assertEqual(struct.unpack(">H", seen[0]["payload"][:2])[0], 1009)

    def test_a_larger_max_message_is_honoured(self):
        data = noise(2 * 1024 * 1024)
        done = []

        def script(ctx, request):
            ctx.send_frame(2, data)
            done.append(ctx.recv_message())
        srv = self.serve(script, {})
        t = Tool(srv.port, "max=3000000")
        self.addCleanup(t.finish)
        ev = t.recv(30000)
        self.assertEqual((ev["type"], ev["len"], ev["sha1"]), ("binary", len(data), sha1(data)))
        t.cmd("close 1000")
        self.assertTrue(srv.wait_completed())


class TestNativeAgainstNative(unittest.TestCase):
    """The native client against the native server of ws_compat_server.yus: subprotocol, compression both ways, sizes up to 1 MiB, Close with a code and a reason."""

    def test_roundtrip(self):
        with A.Server(A.build(COMPAT), [0, "deflate=1", "protocols=chat.v2,chat.v1", "max_message=2000000", "ratio=0"]) as srv:
            t = Tool(srv.port, "deflate=1", "protocols=chat.v1,chat.v2", "max=2000000", "ratio=0")
            self.addCleanup(t.finish)
            self.assertEqual(t.first, {"connected": True, "protocol": "chat.v2", "compressed": True})
            for cmd, want in (("gentext 1000", gen_text(1000).encode()), ("gentext 300000", gen_text(300000).encode()), ("genbin 70000", pattern(70000)),
                              ("genrand 5000", noise(5000)), ("gentext 1048576", gen_text(1048576).encode())):
                t.cmd(cmd)
                ev = t.recv(60000)
                self.assertEqual((ev["len"], ev["sha1"]), (len(want), sha1(want)), cmd)
            t.send("text", b"!close 4001 see you")
            self.assertEqual(t.recv(), {"type": "close", "code": 4001, "reason": "see you"})

    def test_server_sends_with_deflate_the_client_did_not_ask_for(self):
        with A.Server(A.build(COMPAT), [0, "deflate=1", "ratio=0"]) as srv:
            t = Tool(srv.port)
            self.addCleanup(t.finish)
            self.assertEqual(t.first, {"connected": True, "protocol": None, "compressed": False})
            t.cmd("gentext 5000")
            self.assertEqual(t.recv(10000)["len"], 5000)

    def test_required_subprotocol_refusal_is_a_failed_connect(self):
        with A.Server(A.build(COMPAT), [0, "protocols=chat.v2", "required=1"]) as srv:
            t = Tool(srv.port, "protocols=other")
            self.assertIn("connect_error", t.first)
            self.assertIn("400", t.first["connect_error"])
            t.finish()


if __name__ == "__main__":
    unittest.main()

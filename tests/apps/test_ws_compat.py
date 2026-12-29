"""Stage H3: WebSocket subprotocols and permessage-deflate (RFC 6455 4.2.2, RFC 7692) of the native servers, against an INDEPENDENT peer.

The peer is tests/apps/wsz.py: a raw-socket RFC 6455 client written for the tests, with Python's zlib as the oracle of every DEFLATE byte (zlib compresses what the
server must inflate, zlib inflates what the server compressed).  Servers under test, both native ELFs without Python:
  - tests/apps/yus/ws_compat_server.yus: ecosystem/websocket over ecosystem/http (text and binary, every option on the command line);
  - tests/apps/yus/ws_web_app.yus: the same features through std.web (web.websocket options, web.ws_defaults, web.ws_protocol, web.ws_close with a reason).
Test groups: negotiation tables (subprotocol and extension offers, valid and malformed), messages (sizes, thresholds, fragmentation, limits, bombs), std.web, and an
Autobahn-style scenario table (class TestScenarioTable) written for the cases of RFC 6455 / 7692 that matter: it runs against three servers and prints how many
cases passed.  The Chromium compatibility tests are in test_ws_browser.py, the YumiScript client against a raw-socket server is tests/apps/test_ws_client_h3.py.
Run: python3 -m unittest discover -s tests/apps -p test_ws_compat.py -v"""
import json
import os
import socket
import struct
import subprocess
import time
import unittest
import urllib.parse
import zlib

import appsupport as A
from wsz import WSZ, Closed, TAIL, deflate_message, inflate_message

COMPAT = "tests/apps/yus/ws_compat_server.yus"
WEBAPP = "tests/apps/yus/ws_web_app.yus"
CHROMIUM_OFFER = "permessage-deflate; client_max_window_bits"
PLAIN_ANSWER = "permessage-deflate; server_no_context_takeover; client_no_context_takeover"


def gen_text(n):
    """The text of the server's !gen N command."""
    block = '{"id":1234567,"name":"user-1234567","tags":["alpha","beta","gamma"],"ok":true},'
    return (block * (n // len(block) + 1))[:n]


def pattern(n):
    return bytes((k * 7 + k // 251) % 251 for k in range(n))


def noise(n, seed=12345):
    out, x = bytearray(), seed
    for _ in range(n):
        x = (x * 1103515245 + 12345) % 2147483648
        out.append((x // 65536) % 256)
    return bytes(out)


def jsonish(n):
    """Compressible, but not absurdly so (a ratio of about 5): varying numbers inside repeating keys."""
    parts, size, i = [], 0, 0
    while size < n:
        s = '{"id":%d,"name":"user-%d","score":%d.%d,"tags":["a%d","b"]},' % (i, i * 7919 % 100003, i * 31 % 977, i % 10, i % 13)
        parts.append(s)
        size += len(s)
        i += 1
    return "".join(parts)[:n]


class WebServer:
    """std.web programs print their address (http://127.0.0.1:PORT) as the first line."""

    def __init__(self, elf, args=()):
        self.proc = subprocess.Popen(A.delayed([str(elf), *map(str, args)]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin"})
        line = self.proc.stdout.readline()
        if not line.startswith("http://127.0.0.1:"):
            self.proc.kill()
            raise AssertionError("web app did not report its address: %r %r" % (line, self.proc.stderr.read()))
        self.port = int(line.strip().rsplit(":", 1)[1])

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for pipe in (self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass


def inflate_small_window(wire, bits):
    """Inflate a permessage-deflate message with a window of 2^bits bytes, handing zlib small output buffers so that it cannot satisfy a back reference from the output
    it has just produced: a distance beyond the window fails ("invalid distance too far back").  The oracle of server_max_window_bits."""
    d = zlib.decompressobj(-bits)
    data, out = wire + TAIL, b""
    while data:
        chunk = d.decompress(data, 50)
        out += chunk
        data = d.unconsumed_tail
        if not chunk and not data:
            break
    return out


def close_code(w):
    """The next message must be a Close frame: its code (None for an empty payload)."""
    m = w.recv_message_z()[0]
    assert isinstance(m, tuple) and m[0] == "close", m
    return struct.unpack(">H", m[1][:2])[0] if len(m[1]) >= 2 else None


def handshake_raw(port, request_lines, path="/ws"):
    """A handshake written by hand (several header lines of one name etc.): (status, headers dict, socket)."""
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    key = "dGhlIHNhbXBsZSBub25jZQ=="
    head = ["GET %s HTTP/1.1" % path, "Host: 127.0.0.1:%d" % port, "Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Key: " + key, "Sec-WebSocket-Version: 13"] + request_lines
    s.sendall(("\r\n".join(head) + "\r\n\r\n").encode("latin1"))
    data = b""
    while b"\r\n\r\n" not in data:
        c = s.recv(4096)
        if not c:
            break
        data += c
    lines = data.split(b"\r\n\r\n")[0].decode("latin1").split("\r\n")
    headers = {}
    for l in lines[1:]:
        k, _, v = l.partition(":")
        headers[k.strip().lower()] = v.strip()
    return int(lines[0].split()[1]), headers, s


class CompatBase(unittest.TestCase):
    """One compat server per class: ARGS are its command line (after the port)."""
    ARGS = ()
    PATH = "/ws"

    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(COMPAT)
        cls.srv = A.Server(cls.elf, [0, *cls.ARGS])
        cls.port = cls.srv.port

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def conn(self, **kw):
        kw.setdefault("path", self.PATH)
        w = WSZ(self.port, **kw)
        self.addCleanup(w.close)
        return w

    def assertAlive(self):
        self.assertTrue(self.srv.alive())
        w = WSZ(self.port)
        self.assertEqual(w.response["status"], 101)
        w.close()


# ------------------------------------------------------------------------------------------------------------------ subprotocols
class TestSubprotocols(CompatBase):
    ARGS = ("protocols=chat.v2,chat.v1",)

    def test_the_application_order_of_preference_decides(self):
        for offered, want in ((["chat.v1", "chat.v2"], "chat.v2"), (["x", "chat.v1"], "chat.v1"), (["chat.v2"], "chat.v2"), ("chat.v1,   chat.v2", "chat.v2"), (["zzz", "chat.v2", "chat.v1", "yyy"], "chat.v2")):
            w = self.conn(protocols=offered)
            self.assertEqual(w.response["status"], 101, offered)
            self.assertEqual(w.protocol, want, offered)
            self.assertNotIn(",", w.response["headers"]["sec-websocket-protocol"])
            w.send_text("!info")
            self.assertEqual(json.loads(w.recv_message_z()[0])["protocol"], want)

    def test_no_match_accepts_without_the_header(self):
        for offered in (["zzz"], ["CHAT.V2"], ["chat.v3", "chat"], None):
            w = self.conn(protocols=offered)
            self.assertEqual(w.response["status"], 101, offered)
            self.assertNotIn("sec-websocket-protocol", w.response["headers"], offered)
            w.send_text("!info")
            self.assertIsNone(json.loads(w.recv_message_z()[0])["protocol"])

    def test_malformed_offers_are_refused_with_400(self):
        for bad in ("a b", "a,,b", "chat.v1, chat.v1", ",", "chat v1", '"chat.v1"', "chat.v1;q=1", "a/b", "chat(v1)", "ü"):
            raw = bad.encode("latin1") if bad != "ü" else b"\xc3\xbc"
            s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
            s.sendall(b"GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: " + raw + b"\r\n\r\n")
            answer = s.recv(4096)
            s.close()
            self.assertTrue(answer.startswith(b"HTTP/1.1 400"), (bad, answer[:60]))
        self.assertAlive()

    def test_several_header_lines_are_one_list(self):
        status, headers, s = handshake_raw(self.port, ["Sec-WebSocket-Protocol: a", "Sec-WebSocket-Protocol: chat.v1"])
        s.close()
        self.assertEqual((status, headers.get("sec-websocket-protocol")), (101, "chat.v1"))
        status, headers, s = handshake_raw(self.port, ["Sec-WebSocket-Protocol: chat.v1", "Sec-WebSocket-Protocol: chat.v1"])
        s.close()
        self.assertEqual(status, 400)

    def test_the_header_is_validated_only_when_the_application_declares_subprotocols(self):
        # the default behaviour of a server without options does not change: the header is not looked at
        elf = A.build(COMPAT)
        with A.Server(elf, [0]) as plain:
            w = WSZ(plain.port, path="/ws", protocols="a b,,")
            self.assertEqual(w.response["status"], 101)
            self.assertNotIn("sec-websocket-protocol", w.response["headers"])
            w.close()


class TestSubprotocolRequired(CompatBase):
    ARGS = ("protocols=chat.v2,chat.v1", "required=1")

    def assertAlive(self):
        self.assertTrue(self.srv.alive())
        w = WSZ(self.port, protocols=["chat.v2"])
        self.assertEqual(w.response["status"], 101)
        w.close()

    def test_a_missing_or_unknown_subprotocol_is_a_400_and_no_upgrade(self):
        for offered in (None, ["zzz"], ["CHAT.V1"]):
            w = WSZ(self.port, protocols=offered)
            self.assertEqual(w.response["status"], 400, offered)
            self.assertNotIn("sec-websocket-accept", w.response["headers"])
            w.close()
        w = self.conn(protocols=["chat.v1"])
        self.assertEqual((w.response["status"], w.protocol), (101, "chat.v1"))
        self.assertAlive()


# ------------------------------------------------------------------------------------------------------------------ extension negotiation
class TestDeflateNegotiation(CompatBase):
    ARGS = ("deflate=1",)

    OFFERS = [
        # (offer header, the answer's Sec-WebSocket-Extensions or None when the offer is declined / ignored)
        ("permessage-deflate", PLAIN_ANSWER),
        (CHROMIUM_OFFER, PLAIN_ANSWER),
        ("permessage-deflate; client_max_window_bits=12", PLAIN_ANSWER),
        ("permessage-deflate; client_no_context_takeover; server_no_context_takeover", PLAIN_ANSWER),
        ("PERMESSAGE-DEFLATE; Server_No_Context_Takeover", PLAIN_ANSWER),
        ("permessage-deflate; server_max_window_bits=10", PLAIN_ANSWER + "; server_max_window_bits=10"),
        ("permessage-deflate; server_max_window_bits=15", PLAIN_ANSWER + "; server_max_window_bits=15"),
        ("permessage-deflate; server_max_window_bits=8", PLAIN_ANSWER + "; server_max_window_bits=8"),
        ('permessage-deflate; server_max_window_bits="9"', PLAIN_ANSWER + "; server_max_window_bits=9"),
        # offers the server must decline (RFC 7692 5.1): the connection still works, without compression
        ("permessage-deflate; server_max_window_bits=7", None),
        ("permessage-deflate; server_max_window_bits=16", None),
        ("permessage-deflate; server_max_window_bits=010", None),
        ("permessage-deflate; server_max_window_bits", None),
        ("permessage-deflate; server_max_window_bits=x", None),
        ("permessage-deflate; client_max_window_bits=7", None),
        ("permessage-deflate; server_no_context_takeover=1", None),
        ("permessage-deflate; client_no_context_takeover; client_no_context_takeover", None),
        ("permessage-deflate; unknown_parameter", None),
        ("permessage-deflate; unknown=1", None),
        # several offers: the first acceptable one wins, others are skipped
        ("permessage-deflate; unknown, permessage-deflate; client_max_window_bits", PLAIN_ANSWER),
        ("permessage-deflate; server_max_window_bits=7, permessage-deflate; server_max_window_bits=11", PLAIN_ANSWER + "; server_max_window_bits=11"),
        ("permessage-deflate; server_max_window_bits=12, permessage-deflate; server_max_window_bits=9", PLAIN_ANSWER + "; server_max_window_bits=12"),
        # other extensions are ignored
        ("x-webkit-deflate-frame", None),
        ("foo; bar=baz, permessage-deflate", PLAIN_ANSWER),
        ("permessage-deflate, foo", PLAIN_ANSWER),
        ("", None),
    ]

    def test_offers(self):
        for offer, want in self.OFFERS:
            with self.subTest(offer=offer):
                w = self.conn(extensions=offer)
                self.assertEqual(w.response["status"], 101)
                self.assertEqual(w.extensions, want)
                w.send_text("hello")
                self.assertEqual(w.recv_message_z()[0], "hello")

    def test_malformed_extension_headers_are_a_400_and_never_crash(self):
        for bad in ("permessage-deflate;", "permessage-deflate; =x", 'permessage-deflate; a="b', "permessage-deflate;;", "; x", "permessage-deflate; a=", "a b", "permessage-deflate x=1", 'permessage-deflate; a="\\', "permessage-deflate; a=\"b\"c"):
            w = WSZ(self.port, extensions=bad)
            self.assertEqual(w.response["status"], 400, bad)
            w.close()
        self.assertAlive()

    def test_empty_list_elements_are_ignored(self):
        w = self.conn(extensions=" , permessage-deflate ,, ")
        self.assertEqual(w.extensions, PLAIN_ANSWER)

    def test_several_header_lines_are_one_list(self):
        status, headers, s = handshake_raw(self.port, ["Sec-WebSocket-Extensions: foo", "Sec-WebSocket-Extensions: permessage-deflate; client_max_window_bits"])
        s.close()
        self.assertEqual((status, headers.get("sec-websocket-extensions")), (101, PLAIN_ANSWER))

    def test_both_features_together(self):
        w = self.conn(protocols=["x"], extensions=CHROMIUM_OFFER)
        self.assertEqual(w.response["status"], 101)
        self.assertEqual(w.extensions, PLAIN_ANSWER)
        w.send_text("!info")
        self.assertEqual(json.loads(w.recv_message_z()[0]), {"protocol": None, "compressed": True})


class TestDeflateIsOffByDefault(CompatBase):
    """No option: an offering client gets no extension (the behaviour of existing servers does not change)."""
    ARGS = ()

    def test_offer_is_ignored_and_rsv1_is_a_protocol_error(self):
        w = self.conn(extensions=CHROMIUM_OFFER)
        self.assertEqual(w.response["status"], 101)
        self.assertNotIn("sec-websocket-extensions", w.response["headers"])
        w.send_text("!info")
        self.assertEqual(json.loads(w.recv_message_z()[0])["compressed"], False)
        w.send_frame(1, deflate_message(b"hello hello hello hello hello"), rsv=4)
        self.assertEqual(close_code(w), 1002)
        self.assertTrue(w.at_eof())

    def test_malformed_extension_header_is_not_looked_at(self):
        w = self.conn(extensions="permessage-deflate;;;==")
        self.assertEqual(w.response["status"], 101)


class TestDeflateOptionOnTheServerButNotOnTheClient(CompatBase):
    ARGS = ("deflate=1",)

    def test_a_client_that_does_not_offer_gets_plain_frames(self):
        w = self.conn()
        self.assertEqual(w.response["status"], 101)
        self.assertNotIn("sec-websocket-extensions", w.response["headers"])
        w.send_text("!gen 5000")
        f = w.recv_frame()
        self.assertEqual((f["opcode"], f["rsv"], len(f["payload"])), (1, 0, 5000))


# ------------------------------------------------------------------------------------------------------------------ messages
class TestDeflateMessages(CompatBase):
    ARGS = ("deflate=1", "max_message=1048576", "threshold=256", "ratio=128")

    def offer(self, extensions=CHROMIUM_OFFER):
        w = self.conn(extensions=extensions)
        self.assertTrue(w.deflate)
        return w

    def test_echo_of_texts_and_binaries_of_many_sizes(self):
        w = self.offer()
        for n in (0, 1, 2, 100, 255, 256, 257, 1000, 4096, 65535, 65536, 65537, 300000):
            text = jsonish(n)
            w.send_text_z(text)
            self.assertEqual(w.recv_message_z()[0], text, n)
            data = pattern(n)
            w.send_binary_z(data)
            self.assertEqual(w.recv_message_z()[0], data, n)
            data = noise(n)
            w.send_binary_z(data)
            self.assertEqual(w.recv_message_z()[0], data, n)
        self.assertAlive()

    def test_levels_and_windows_of_the_oracle_compressor(self):
        w = self.offer()
        text = jsonish(20000).encode()
        for level in (0, 1, 3, 6, 9):
            for bits in (9, 12, 15):
                c = zlib.compressobj(level, zlib.DEFLATED, -bits)
                packed = (c.compress(text) + c.flush(zlib.Z_SYNC_FLUSH))[:-4]
                w.send_frame(1, packed, rsv=4)
                self.assertEqual(w.recv_message_z()[0].encode(), text, (level, bits))

    def test_small_messages_are_sent_plain_and_larger_ones_compressed(self):
        w = self.offer()
        w.send_text("!gen 255")
        f = w.recv_frame()
        self.assertEqual((f["rsv"], len(f["payload"])), (0, 255))
        w.send_text("!gen 256")
        f = w.recv_frame()
        self.assertEqual(f["rsv"], 4)
        self.assertLess(len(f["payload"]), 256)
        self.assertEqual(inflate_message(f["payload"]).decode(), gen_text(256))

    def test_incompressible_data_is_not_inflated(self):
        w = self.offer()
        w.send_text("!rand 5000")
        f = w.recv_frame()
        self.assertEqual((f["opcode"], f["rsv"], len(f["payload"])), (2, 0, 5000))
        self.assertEqual(f["payload"], noise(5000))

    def test_generated_messages_are_inflated_by_zlib(self):
        w = self.offer()
        for cmd, op, want in (("!gen 300000", 1, gen_text(300000).encode()), ("!genbin 300000", 2, pattern(300000)), ("!genbin 1048576", 2, pattern(1048576))):
            w.send_text(cmd)
            parts = []
            while True:
                f = w.recv_frame()
                self.assertEqual(f["opcode"], op if not parts else 0)
                self.assertEqual(f["rsv"], 4 if not parts else 0)
                parts.append(f["payload"])
                if f["fin"]:
                    break
            self.assertEqual(inflate_message(b"".join(parts)), want, cmd)
            self.assertLess(len(b"".join(parts)), len(want) // 5)

    def test_fragmented_compressed_messages(self):
        w = self.offer()
        text = jsonish(30000)
        for fragments in (2, 3, 10, 100):
            w.send_text_z(text, fragments=fragments)
            self.assertEqual(w.recv_message_z()[0], text, fragments)
        # control frames between the fragments
        packed = deflate_message(text.encode())
        third = len(packed) // 3
        w.send_frame(1, packed[:third], fin=False, rsv=4)
        w.send_frame(9, b"ping-in-the-middle")
        w.send_frame(0, packed[third:2 * third], fin=False)
        w.send_frame(10, b"a pong")
        w.send_frame(0, packed[2 * third:])
        m, _ = w.recv_message_z(answer_pings=False)
        self.assertEqual(m, ("pong", b"ping-in-the-middle"))
        self.assertEqual(w.recv_message_z()[0], text)

    def test_empty_compressed_message_and_a_final_block(self):
        w = self.offer()
        # RFC 7692, section 7.2.3, subsection 6: an empty message is the single byte 00
        w.send_frame(1, b"\x00", rsv=4)
        self.assertEqual(w.recv_message_z()[0], "")
        w.send_frame(2, b"\x00", rsv=4)
        self.assertEqual(w.recv_message_z()[0], b"")
        # the compressor's own empty output
        self.assertEqual(deflate_message(b""), b"\x00")
        # a message that ends with a block that has BFINAL set (RFC 7692, section 7.2.3, subsection 4: the receiver must handle it)
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        w.send_frame(1, c.compress(b"final block " * 50) + c.flush(), rsv=4)
        self.assertEqual(w.recv_message_z()[0], "final block " * 50)

    def test_plain_and_compressed_messages_mix(self):
        w = self.offer()
        for k in range(6):
            text = jsonish(1000 + k)
            if k % 2:
                w.send_text(text)
            else:
                w.send_text_z(text)
            self.assertEqual(w.recv_message_z()[0], text)

    def test_server_max_window_bits_is_honoured_by_the_compressor(self):
        w = self.offer("permessage-deflate; server_max_window_bits=9")
        self.assertTrue(w.extensions.endswith("server_max_window_bits=9"))
        w.send_text("!gen 100000")
        f = w.recv_frame()
        self.assertEqual(inflate_small_window(f["payload"], 9).decode(), gen_text(100000))
        w.send_text("!genbin 70000")
        f = w.recv_frame()
        self.assertEqual(inflate_small_window(f["payload"], 9), pattern(70000))

    def test_invalid_compressed_data_is_1007(self):
        for junk in (b"\xff\xff\xff\xff", b"\x07", b"\x01\x02\x03\x04\x05", noise(300), b"\x00\x01\x02\x03", b"\xf3\x48\xcd\xc9\xc9\x07\x00\xaa" * 3):
            w = self.offer()
            w.send_frame(1, junk, rsv=4)
            self.assertIn(close_code(w), (1007, 1002), junk[:8])
            self.assertTrue(w.at_eof())
            self.assertAlive()

    def test_invalid_compressed_data_is_exactly_1007(self):
        w = self.offer()
        w.send_frame(1, b"\xff\xff\xff\xff", rsv=4)     # BTYPE 3
        self.assertEqual(close_code(w), 1007)

    def test_invalid_utf8_inside_a_compressed_text_message_is_1007(self):
        w = self.offer()
        w.send_message_z(1, b"valid prefix \xff\xfe invalid " * 20)
        self.assertEqual(close_code(w), 1007)

    def test_a_client_that_keeps_its_context_fails_with_1007(self):
        """The answer says client_no_context_takeover.  A peer that compresses the second message against the first (a back reference into it) breaks the contract: the
        server has no history, so the stream is invalid (distance too far back)."""
        w = self.offer()
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        text = jsonish(3000).encode()
        first = (c.compress(text) + c.flush(zlib.Z_SYNC_FLUSH))[:-4]
        w.send_frame(1, first, rsv=4)
        self.assertEqual(w.recv_message_z()[0].encode(), text)
        second = (c.compress(text) + c.flush(zlib.Z_SYNC_FLUSH))[:-4]      # all back references
        w.send_frame(1, second, rsv=4)
        self.assertEqual(close_code(w), 1007)

    def test_rsv1_on_a_continuation_or_control_frame_is_1002(self):
        packed = deflate_message(jsonish(2000).encode())
        half = len(packed) // 2
        w = self.offer()
        w.send_frame(1, packed[:half], fin=False, rsv=4)
        w.send_frame(0, packed[half:], rsv=4)
        self.assertEqual(close_code(w), 1002)
        for op in (8, 9, 10):
            w = self.offer()
            w.send_frame(op, b"", rsv=4)
            self.assertEqual(close_code(w), 1002, op)

    def test_rsv2_and_rsv3_stay_forbidden(self):
        for rsv in (1, 2, 3, 5, 6, 7):
            w = self.offer()
            w.send_frame(1, deflate_message(b"hello " * 100), rsv=rsv)
            self.assertEqual(close_code(w), 1002, rsv)

    def test_no_message_limit_is_exceeded_by_the_compressed_size(self):
        # max_message 1 MiB applies to the DECOMPRESSED size: a message of exactly 1 MiB of mixed data is accepted
        w = self.offer()
        text = jsonish(1048576)
        w.send_text_z(text)
        self.assertEqual(w.recv_message_z()[0], text)


class TestDecompressionLimits(CompatBase):
    ARGS = ("deflate=1", "max_message=100000", "ratio=128")

    def offer(self):
        w = self.conn(extensions=CHROMIUM_OFFER)
        self.assertTrue(w.deflate)
        return w

    def test_a_decompression_bomb_is_1009(self):
        # 10 MiB of zeros are 10 KiB on the wire (a ratio of 1000)
        bomb = deflate_message(b"\x00" * (10 * 1024 * 1024), level=9)
        self.assertLess(len(bomb), 20000)
        w = self.offer()
        w.send_frame(2, bomb, rsv=4)
        self.assertEqual(close_code(w), 1009)
        self.assertTrue(w.at_eof())
        self.assertAlive()

    def test_ratio_limit_cuts_before_the_size_limit(self):
        # 90000 zeros (under max_message) compress to about 100 bytes: the output limit is max(64 KiB, 128 * 100) = 64 KiB
        w = self.offer()
        w.send_frame(2, deflate_message(b"\x00" * 90000, level=9), rsv=4)
        self.assertEqual(close_code(w), 1009)
        # the same size of ordinary data passes (ratio about 5)
        w = self.offer()
        text = jsonish(90000)
        w.send_text_z(text)
        self.assertEqual(w.recv_message_z()[0], text)

    def test_the_size_limit_counts_decompressed_bytes(self):
        w = self.offer()
        data = noise(100000)
        w.send_binary_z(data)           # incompressible: the wire size is above the limit by a few bytes (stored blocks), the content is exactly the limit
        self.assertEqual(w.recv_message_z()[0], data)
        w = self.offer()
        w.send_binary_z(noise(100001))
        self.assertEqual(close_code(w), 1009)

    def test_a_wire_size_far_above_the_limit_is_1009_at_once(self):
        w = self.offer()
        w.send_frame(2, b"", rsv=4, length_override=100000 * 2)
        self.assertEqual(close_code(w), 1009)

    def test_fragments_of_a_compressed_message_count_together(self):
        w = self.offer()
        data = noise(100001)
        w.send_binary_z(data, fragments=20)
        self.assertEqual(close_code(w), 1009)


class TestNoRatioLimit(CompatBase):
    ARGS = ("deflate=1", "max_message=1000000", "ratio=0")

    def test_only_the_size_limit_applies(self):
        w = self.conn(extensions=CHROMIUM_OFFER)
        w.send_frame(2, deflate_message(b"\x00" * 1000000, level=9), rsv=4)
        self.assertEqual(w.recv_message_z()[0], b"\x00" * 1000000)
        w.send_frame(2, deflate_message(b"\x00" * 1000001, level=9), rsv=4)
        self.assertEqual(close_code(w), 1009)


class TestThresholdAndLevelOptions(CompatBase):
    ARGS = ("deflate=1", "threshold=0", "level=1")

    def test_a_threshold_of_zero_compresses_every_message_that_gets_shorter(self):
        w = self.conn(extensions=CHROMIUM_OFFER)
        compressed = []
        for n in (1, 2, 5, 12, 40, 200, 2000):
            w.send_text("!gen %d" % n)
            f = w.recv_frame()
            if f["rsv"] == 4:
                compressed.append(n)
                self.assertLess(len(f["payload"]), n)
                self.assertEqual(inflate_message(f["payload"]).decode(), gen_text(n))
            else:
                self.assertEqual(f["payload"].decode(), gen_text(n))
            self.assertLessEqual(len(f["payload"]), n)       # a message never gets longer
        self.assertIn(2000, compressed)
        self.assertNotIn(1, compressed)


# ------------------------------------------------------------------------------------------------------------------ std.web
class WebBase(unittest.TestCase):
    ARGS = ()

    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(WEBAPP)
        cls.srv = WebServer(cls.elf, [0, *cls.ARGS])
        cls.port = cls.srv.port

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def conn(self, **kw):
        w = WSZ(self.port, **kw)
        self.addCleanup(w.close)
        return w

    def http_get(self, target):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        s.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n" % (target, self.port)).encode())
        out = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
        s.close()
        return out.split(b"\r\n\r\n", 1)[1].decode()


class TestWebServerOptions(WebBase):
    ARGS = ("deflate=1",)

    def test_route_options_and_defaults(self):
        # /echo takes the app-wide default (deflate on, no subprotocols), /strict its own options
        w = self.conn(path="/echo", protocols=["a"], extensions=CHROMIUM_OFFER)
        self.assertEqual((w.protocol, w.extensions), (None, PLAIN_ANSWER))
        w.send_text("!info")
        self.assertEqual(json.loads(w.recv_message_z()[0]), {"protocol": None, "compressed": True})
        w = self.conn(path="/strict", protocols=["x", "chat.v1", "chat.v2"], extensions=CHROMIUM_OFFER)
        self.assertEqual((w.response["status"], w.protocol, w.extensions), (101, "chat.v2", PLAIN_ANSWER))
        self.assertEqual(w.recv_message_z()[0], "protocol=chat.v2 compressed=true")
        for offered in (None, ["zzz"]):
            w = WSZ(self.port, path="/strict", protocols=offered, extensions=CHROMIUM_OFFER)
            self.assertEqual(w.response["status"], 400, offered)
            w.close()

    def test_messages_in_both_directions_and_compression_of_the_replies(self):
        w = self.conn(path="/echo", extensions=CHROMIUM_OFFER)
        text = jsonish(70000)
        w.send_text_z(text)
        self.assertEqual(w.recv_message_z(), (text, True))
        w.send_text("short")
        self.assertEqual(w.recv_message_z(), ("short", False))
        w.send_text("!gen 200000")
        self.assertEqual(w.recv_message_z(), (gen_text(200000), True))

    def test_close_with_a_code_and_a_reason(self):
        w = self.conn(path="/echo")
        w.send_text("!close 4002 so long, and thanks")
        m = w.recv_message_z()[0]
        self.assertEqual(m[0], "close")
        self.assertEqual((struct.unpack(">H", m[1][:2])[0], m[1][2:]), (4002, b"so long, and thanks"))
        w = self.conn(path="/echo")
        w.send_text("!bye")
        self.assertEqual(close_code(w), 4001)

    def test_binary_still_closes_with_1003_like_the_reference(self):
        w = self.conn(path="/echo", extensions=CHROMIUM_OFFER)
        w.send_binary_z(b"x" * 1000)
        self.assertEqual(close_code(w), 1003)

    def test_a_broadcast_reaches_compressed_and_plain_members_with_the_right_framing(self):
        plain = self.conn(path="/room")
        packed = self.conn(path="/room", extensions=CHROMIUM_OFFER)
        other = self.conn(path="/room", extensions="permessage-deflate; server_max_window_bits=9")
        for w in (plain, packed, other):
            self.assertEqual(w.recv_message_z()[0], "joined")
        text = gen_text(3000)
        self.assertEqual(self.http_get("/bcast?text=" + urllib.parse.quote(text)), "3")
        for w, rsv in ((plain, 0), (packed, 4), (other, 4)):
            f = w.recv_frame()
            self.assertEqual(f["rsv"], rsv)
            data = f["payload"]
            if rsv:
                data = inflate_small_window(data, 9 if w is other else 15)
            self.assertEqual(data.decode(), text)
        # a member sends: the others get it, the sender gets "sent 2"
        packed.send_text_z(gen_text(1000))
        self.assertEqual(packed.recv_message_z()[0], "sent 2")
        self.assertEqual(plain.recv_message_z()[0], gen_text(1000))
        self.assertEqual(other.recv_message_z()[0], gen_text(1000))
        big = self.http_get("/bcastgen?n=500000")
        self.assertEqual(big, "3")
        for w in (plain, packed, other):
            self.assertEqual(w.recv_message_z()[0], gen_text(500000))
        self.assertEqual(self.http_get("/count"), "3")

    def test_the_handler_keeps_working_after_a_peer_leaves_without_a_close(self):
        w = self.conn(path="/room")
        w.recv_message_z()
        w.sock.close()
        time.sleep(0.3)
        for _ in range(20):
            if self.http_get("/count") == "0":
                break
            time.sleep(0.2)
        self.assertEqual(self.http_get("/count"), "0")


class TestWebServerWithoutOptions(WebBase):
    ARGS = ()

    def test_defaults_are_as_before(self):
        w = self.conn(path="/echo", protocols=["x"], extensions=CHROMIUM_OFFER)
        self.assertEqual(w.response["status"], 101)
        self.assertNotIn("sec-websocket-protocol", w.response["headers"])
        self.assertNotIn("sec-websocket-extensions", w.response["headers"])
        w.send_text("!info")
        self.assertEqual(json.loads(w.recv_message_z()[0]), {"protocol": None, "compressed": False})
        w.send_frame(1, b"hello", rsv=4)
        self.assertEqual(close_code(w), 1002)

    def test_strict_route_works_without_app_defaults(self):
        w = self.conn(path="/strict", protocols=["chat.v1"], extensions=CHROMIUM_OFFER)
        self.assertEqual((w.protocol, w.extensions), ("chat.v1", PLAIN_ANSWER))


class TestWebAppDefaultsFromTheCommandLine(WebBase):
    ARGS = ("protocols=chat.v2,chat.v1", "required=1", "deflate=1", "threshold=1000")

    def test_ws_defaults_apply_to_routes_without_options(self):
        w = self.conn(path="/echo", protocols=["chat.v1"], extensions=CHROMIUM_OFFER)
        self.assertEqual((w.protocol, w.extensions), ("chat.v1", PLAIN_ANSWER))
        w.send_text("!info")
        self.assertEqual(json.loads(w.recv_message_z()[0]), {"protocol": "chat.v1", "compressed": True})
        w2 = WSZ(self.port, path="/echo")
        self.assertEqual(w2.response["status"], 400)
        w2.close()
        # below the threshold of 1000 a reply is plain, above it compressed
        w.send_text("!gen 900")
        self.assertEqual(w.recv_frame()["rsv"], 0)
        w.send_text("!gen 1100")
        self.assertEqual(w.recv_frame()["rsv"], 4)


# ------------------------------------------------------------------------------------------------------------------ Autobahn-style scenario table
CASES = []


def case(cid, desc, needs=()):
    """A scenario of the table.  needs: "binary" (the server echoes binary), "deflate" (permessage-deflate negotiated), "nodeflate" (it is not)."""
    def deco(fn):
        CASES.append((cid, desc, set(needs), fn))
        return fn
    return deco


def _unmasked_check(h, w, opcode, payload=b"x"):
    w.send_frame(opcode, payload, mask=False)
    assert close_code(w) == 1002
    assert w.at_eof()


for _n in (0, 1, 2, 125, 126, 127, 128, 65535, 65536):
    def _text_len(h, w, n=_n):
        w.send_text("x" * n)
        assert w.recv_message_z()[0] == "x" * n
    case("1.1.%d" % _n, "text message of %d bytes is echoed (all payload length encodings)" % _n)(_text_len)
    def _bin_len(h, w, n=_n):
        data = noise(n)
        w.send_binary(data)
        assert w.recv_message_z()[0] == data
    case("1.2.%d" % _n, "binary message of %d bytes is echoed" % _n, ["binary"])(_bin_len)


def masked_raw(opcode, payload, form):
    """A masked frame with the length written in the 16-bit ('l2') or the 64-bit ('l8') form whatever the size."""
    key = b"\x01\x02\x03\x04"
    n = len(payload)
    head = bytes([0x80 | opcode, 0x80 | (126 if form == "l2" else 127)]) + (struct.pack(">H", n) if form == "l2" else struct.pack(">Q", n))
    return head + key + bytes(b ^ key[i % 4] for i, b in enumerate(payload))


@case("1.3.1", "a 5-byte message sent with the 8-byte length form is accepted (receivers may be liberal; RFC 5.2 binds senders to the minimal form)")
def _(h, w):
    w.sock.sendall(masked_raw(1, b"hello", "l8"))
    assert w.recv_message_z()[0] == "hello"


@case("1.3.2", "text message with the 16-bit length form for 100 bytes is accepted")
def _(h, w):
    w.sock.sendall(masked_raw(1, b"y" * 100, "l2"))
    assert w.recv_message_z()[0] == "y" * 100


@case("2.1", "ping without payload is answered with an empty pong")
def _(h, w):
    w.send_frame(9, b"")
    assert w.recv_message_z(answer_pings=False)[0] == ("pong", b"")


@case("2.2", "ping with a text payload: the pong carries the same bytes")
def _(h, w):
    w.send_frame(9, b"Hello, world!")
    assert w.recv_message_z(answer_pings=False)[0] == ("pong", b"Hello, world!")


@case("2.3", "ping with 125 bytes (the largest control payload)")
def _(h, w):
    data = noise(125)
    w.send_frame(9, data)
    assert w.recv_message_z(answer_pings=False)[0] == ("pong", data)


@case("2.4", "ping with 126 bytes is a protocol error (1002)")
def _(h, w):
    w.send_frame(9, b"z" * 126)
    assert close_code(w) == 1002


@case("2.5", "a fragmented ping is a protocol error (1002)")
def _(h, w):
    w.send_frame(9, b"abc", fin=False)
    assert close_code(w) == 1002


@case("2.6", "an unsolicited pong is ignored, the connection goes on")
def _(h, w):
    w.send_frame(10, b"nobody asked")
    w.send_text("after")
    assert w.recv_message_z()[0] == "after"


@case("2.7", "three pings in a row are answered in order")
def _(h, w):
    for k in range(3):
        w.send_frame(9, b"p%d" % k)
    got = [w.recv_message_z(answer_pings=False)[0] for _ in range(3)]
    assert got == [("pong", b"p0"), ("pong", b"p1"), ("pong", b"p2")], got


@case("2.8", "a pong with a payload followed by a text message")
def _(h, w):
    w.send_frame(10, b"payload")
    w.send_text("x")
    assert w.recv_message_z()[0] == "x"


@case("2.9", "a ping between the fragments of a text message: pong first, then the whole message")
def _(h, w):
    w.send_frame(1, b"Hello, ", fin=False)
    w.send_frame(9, b"mid")
    w.send_frame(0, b"world!")
    assert w.recv_message_z(answer_pings=False)[0] == ("pong", b"mid")
    assert w.recv_message_z()[0] == "Hello, world!"


for _rsv in range(1, 8):
    def _rsv_plain(h, w, rsv=_rsv):
        w.send_frame(1, b"hello", rsv=rsv)
        assert close_code(w) == 1002
        assert w.at_eof()
    case("3.%d" % _rsv, "RSV bits %s on a text frame without a negotiated extension: 1002" % bin(_rsv)[2:].zfill(3), ["nodeflate"])(_rsv_plain)
    if _rsv != 4:
        def _rsv_z(h, w, rsv=_rsv):
            w.send_frame(1, b"hello", rsv=rsv)
            assert close_code(w) == 1002
        case("3.%d.z" % _rsv, "RSV bits %s on a text frame with permessage-deflate negotiated (only RSV1 is defined): 1002" % bin(_rsv)[2:].zfill(3), ["deflate"])(_rsv_z)


@case("3.8", "RSV1 on a ping without negotiation: 1002", ["nodeflate"])
def _(h, w):
    w.send_frame(9, b"x", rsv=4)
    assert close_code(w) == 1002


@case("3.9", "RSV1 on a ping with permessage-deflate negotiated (control frames are never compressed): 1002", ["deflate"])
def _(h, w):
    w.send_frame(9, b"x", rsv=4)
    assert close_code(w) == 1002


for _op in (3, 4, 5, 6, 7):
    def _reserved_data(h, w, op=_op):
        w.send_frame(op, b"hello")
        assert close_code(w) == 1002
    case("4.1.%d" % _op, "reserved non-control opcode %d: 1002" % _op)(_reserved_data)
for _op in (11, 12, 13, 14, 15):
    def _reserved_ctl(h, w, op=_op):
        w.send_frame(op, b"")
        assert close_code(w) == 1002
    case("4.2.%d" % _op, "reserved control opcode %d: 1002" % _op)(_reserved_ctl)


@case("5.1", "a continuation frame without a message in progress: 1002")
def _(h, w):
    w.send_frame(0, b"orphan")
    assert close_code(w) == 1002


@case("5.2", "a text message in two fragments is echoed whole")
def _(h, w):
    w.send_frame(1, b"fragment1", fin=False)
    w.send_frame(0, b"fragment2")
    assert w.recv_message_z()[0] == "fragment1fragment2"


@case("5.3", "five fragments with empty ones in between")
def _(h, w):
    w.send_frame(1, b"a", fin=False)
    w.send_frame(0, b"", fin=False)
    w.send_frame(0, b"b", fin=False)
    w.send_frame(0, b"", fin=False)
    w.send_frame(0, b"c")
    assert w.recv_message_z()[0] == "abc"


@case("5.4", "an empty text message in two empty frames")
def _(h, w):
    w.send_frame(1, b"", fin=False)
    w.send_frame(0, b"")
    assert w.recv_message_z()[0] == ""


@case("5.5", "a new data frame inside a fragmented message: 1002")
def _(h, w):
    w.send_frame(1, b"first", fin=False)
    w.send_frame(1, b"second")
    assert close_code(w) == 1002


@case("5.6", "a binary message in three fragments", ["binary"])
def _(h, w):
    w.send_frame(2, b"\x00\x01", fin=False)
    w.send_frame(0, b"\x02\x03", fin=False)
    w.send_frame(0, b"\x04")
    assert w.recv_message_z()[0] == b"\x00\x01\x02\x03\x04"


@case("5.7", "a message after a fragmented one")
def _(h, w):
    w.send_frame(1, b"one", fin=False)
    w.send_frame(0, b"two")
    assert w.recv_message_z()[0] == "onetwo"
    w.send_text("three")
    assert w.recv_message_z()[0] == "three"


@case("5.8", "1000 fragments of 100 bytes")
def _(h, w):
    for k in range(1000):
        w.send_frame(1 if k == 0 else 0, b"q" * 100, fin=(k == 999))
    assert w.recv_message_z()[0] == "q" * 100000


@case("5.9", "a fragmented message, then a fragmented ping: 1002")
def _(h, w):
    w.send_frame(1, b"one", fin=False)
    w.send_frame(9, b"half", fin=False)
    assert close_code(w) == 1002


@case("6.1", "valid UTF-8 text is echoed")
def _(h, w):
    text = "Hello-µ@ßöäüàá-UTF-8!!"
    w.send_text(text)
    assert w.recv_message_z()[0] == text


@case("6.2", "the 4-byte sequence of U+1F600 and the largest code point U+10FFFF are valid")
def _(h, w):
    for raw in ("\U0001F600".encode(), "\U0010FFFF".encode(), "\ud7ff".encode(), "\ue000".encode(), b"\xef\xbf\xbd"):
        w.send_frame(1, raw)
        assert w.recv_message_z()[0].encode() == raw


for _i, (_name, _raw) in enumerate([("a lone 0xFF byte", b"\xff"), ("an overlong NUL (C0 80)", b"\xc0\x80"), ("a 3-byte sequence cut off (E2 82)", b"ok\xe2\x82"),
                                    ("a UTF-16 surrogate (ED A0 80)", b"\xed\xa0\x80"), ("a code point above U+10FFFF (F4 90 80 80)", b"\xf4\x90\x80\x80"),
                                    ("an overlong 3-byte sequence (E0 80 80)", b"\xe0\x80\x80"), ("a continuation byte alone (80)", b"\x80"), ("5-byte form (F8 88 80 80 80)", b"\xf8\x88\x80\x80\x80"),
                                    ("a valid text followed by 0xC1", b"valid text \xc1"), ("0xFE", b"\xfe")], 1):
    def _bad_utf8(h, w, raw=_raw):
        w.send_frame(1, raw)
        assert close_code(w) == 1007
        assert w.at_eof()
    case("6.3.%d" % _i, "invalid UTF-8 in a text message: %s -> 1007" % _name)(_bad_utf8)


@case("6.4", "invalid UTF-8 in the second fragment -> 1007")
def _(h, w):
    w.send_frame(1, b"first part is fine ", fin=False)
    w.send_frame(0, b"\xff", fin=True)
    assert close_code(w) == 1007


@case("6.5", "a multi-byte character split between two fragments is valid")
def _(h, w):
    raw = "κόσμε".encode()
    w.send_frame(1, raw[:3], fin=False)
    w.send_frame(0, raw[3:])
    assert w.recv_message_z()[0] == "κόσμε"


@case("6.6", "invalid UTF-8 in a BINARY message is just data", ["binary"])
def _(h, w):
    w.send_frame(2, b"\xff\xfe\xc0\x80")
    assert w.recv_message_z()[0] == b"\xff\xfe\xc0\x80"


@case("6.7", "a Close reason that is not UTF-8 -> 1007")
def _(h, w):
    w.send_frame(8, struct.pack(">H", 1000) + b"\xff\xfe")
    assert close_code(w) == 1007


@case("7.1", "a Close frame without payload is answered with a Close frame and the TCP connection ends")
def _(h, w):
    w.send_frame(8, b"")
    m = w.recv_message_z()[0]
    assert m[0] == "close" and len(m[1]) in (0, 2), m
    assert w.at_eof()


for _code in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011, 3000, 3999, 4000, 4999):
    def _good_close(h, w, code=_code):
        w.send_frame(8, struct.pack(">H", code) + b"reason")
        assert close_code(w) == code
        assert w.at_eof()
    case("7.2.%d" % _code, "Close with the valid code %d is echoed with the same code" % _code)(_good_close)
for _code in (0, 999, 1004, 1005, 1006, 1012, 1013, 1014, 1015, 1016, 1100, 2000, 2999, 5000, 65535):
    def _bad_close(h, w, code=_code):
        w.send_frame(8, struct.pack(">H", code))
        assert close_code(w) == 1002
        assert w.at_eof()
    case("7.3.%d" % _code, "Close with the invalid code %d: 1002" % _code)(_bad_close)


@case("7.4", "a Close payload of one byte: 1002")
def _(h, w):
    w.send_frame(8, b"\x03")
    assert close_code(w) == 1002


@case("7.5", "a Close reason of 123 bytes (a 125-byte control frame) is fine, 124 bytes is a protocol error")
def _(h, w):
    w.send_frame(8, struct.pack(">H", 1000) + b"r" * 123)
    assert close_code(w) == 1000


@case("7.6", "a Close frame of 126 bytes: 1002")
def _(h, w):
    w.send_frame(8, struct.pack(">H", 1000) + b"r" * 124)
    assert close_code(w) == 1002


@case("7.7", "a fragmented Close frame: 1002")
def _(h, w):
    w.send_frame(8, struct.pack(">H", 1000), fin=False)
    assert close_code(w) == 1002


@case("7.8", "data sent after the Close frame is not answered; the connection ends")
def _(h, w):
    w.send_frame(8, struct.pack(">H", 1000))
    try:
        w.send_text("too late")
    except OSError:
        pass
    assert close_code(w) == 1000
    assert w.at_eof()


@case("7.9", "the client closes the TCP connection in the middle of a frame: the server lives on")
def _(h, w):
    w.sock.sendall(bytes([0x81, 0x80 | 100]) + b"\x01\x02\x03\x04" + b"partial")
    w.sock.close()
    time.sleep(0.2)
    assert h.alive()
    w2 = h.new()
    w2.send_text("still here")
    assert w2.recv_message_z()[0] == "still here"
    w2.close()


@case("7.10", "the client vanishes without a Close handshake after a message")
def _(h, w):
    w.send_text("bye")
    assert w.recv_message_z()[0] == "bye"
    w.sock.close()
    time.sleep(0.2)
    assert h.alive()


@case("9.1", "a text message of 64 KiB and one of exactly the limit are echoed")
def _(h, w):
    text = jsonish(65536)
    w.send_text(text)
    assert w.recv_message_z()[0] == text
    text = jsonish(h.max_message)
    w.send_text(text)
    assert w.recv_message_z()[0] == text


@case("9.2", "a binary message of exactly the limit is echoed", ["binary"])
def _(h, w):
    data = noise(h.max_message)
    w.send_binary(data)
    assert w.recv_message_z()[0] == data


@case("9.3", "a message one byte over the limit: 1009")
def _(h, w):
    w.send_text("a" * (h.max_message + 1))
    assert close_code(w) == 1009
    assert w.at_eof()


@case("9.4", "a frame that announces 2^40 bytes: 1009 at once, nothing is buffered")
def _(h, w):
    w.sock.sendall(bytes([0x82, 0x80 | 127]) + struct.pack(">Q", 1 << 40) + b"\x01\x02\x03\x04")
    assert close_code(w) == 1009


@case("9.5", "a 64-bit length with the most significant bit set: 1002 (or 1009 for a length that is only huge)")
def _(h, w):
    w.sock.sendall(bytes([0x82, 0x80 | 127]) + struct.pack(">Q", 1 << 63) + b"\x01\x02\x03\x04")
    assert close_code(w) in (1002, 1009)


@case("9.6", "fragments whose sum exceeds the limit: 1009")
def _(h, w):
    piece = h.max_message // 2 + 1
    w.send_frame(1, b"a" * piece, fin=False)
    w.send_frame(0, b"a" * piece, fin=True)
    assert close_code(w) == 1009


@case("9.7", "a ping whose length is written in the 64-bit form (length byte 127): 1002")
def _(h, w):
    w.sock.sendall(masked_raw(9, b"hello", "l8"))
    assert close_code(w) == 1002


@case("10.1", "an unmasked text frame from the client: 1002")
def _(h, w):
    _unmasked_check(h, w, 1)


@case("10.2", "an unmasked ping from the client: 1002")
def _(h, w):
    _unmasked_check(h, w, 9, b"")


@case("10.3", "an unmasked Close from the client: 1002")
def _(h, w):
    _unmasked_check(h, w, 8, struct.pack(">H", 1000))


@case("10.4", "a mask of four zero bytes is a valid mask")
def _(h, w):
    w.send_frame(1, b"zero mask", mask_key=b"\x00\x00\x00\x00")
    assert w.recv_message_z()[0] == "zero mask"


@case("11.1", "a compressed text message is echoed (and the server compresses the answer)", ["deflate"])
def _(h, w):
    text = jsonish(20000)
    w.send_text_z(text)
    assert w.recv_message_z() == (text, True)


@case("11.2", "a compressed binary message is echoed", ["deflate", "binary"])
def _(h, w):
    data = pattern(20000)
    w.send_binary_z(data)
    assert w.recv_message_z() == (data, True)


@case("11.3", "a compressed message in 2, 3 and 7 fragments", ["deflate"])
def _(h, w):
    text = jsonish(20000)
    for n in (2, 3, 7):
        w.send_text_z(text, fragments=n)
        assert w.recv_message_z()[0] == text


@case("11.4", "the empty compressed message (a single 00 byte)", ["deflate"])
def _(h, w):
    w.send_frame(1, b"\x00", rsv=4)
    assert w.recv_message_z()[0] == ""


@case("11.5", "a compressed message whose last block has BFINAL set", ["deflate"])
def _(h, w):
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    w.send_frame(1, c.compress(b"x" * 1000 + b"y" * 1000) + c.flush(), rsv=4)
    assert w.recv_message_z()[0] == "x" * 1000 + "y" * 1000


@case("11.6", "RSV1 on a continuation frame: 1002", ["deflate"])
def _(h, w):
    packed = deflate_message(jsonish(2000).encode())
    w.send_frame(1, packed[:10], fin=False, rsv=4)
    w.send_frame(0, packed[10:], rsv=4)
    assert close_code(w) == 1002


@case("11.7", "undecodable compressed data: 1007", ["deflate"])
def _(h, w):
    w.send_frame(1, b"\xff\xff\xff\xff", rsv=4)
    assert close_code(w) == 1007


@case("11.8", "a decompression bomb (10 MiB of zeros in about 10 KiB): 1009", ["deflate"])
def _(h, w):
    w.send_frame(2, deflate_message(b"\x00" * (10 * 1024 * 1024), level=9), rsv=4)
    assert close_code(w) in (1009, 1003)       # std.web closes a binary message with 1003 as the reference does


@case("11.9", "invalid UTF-8 inside a compressed text message: 1007", ["deflate"])
def _(h, w):
    w.send_message_z(1, b"fine \xff\xfe broken " * 50)
    assert close_code(w) == 1007


@case("11.10", "plain and compressed messages mixed on one connection", ["deflate"])
def _(h, w):
    for k in range(4):
        text = jsonish(3000 + k)
        w.send_text(text) if k % 2 else w.send_text_z(text)
        assert w.recv_message_z()[0] == text


@case("11.11", "a ping inside a compressed fragmented message", ["deflate"])
def _(h, w):
    text = jsonish(8000)
    packed = deflate_message(text.encode())
    half = len(packed) // 2
    w.send_frame(1, packed[:half], fin=False, rsv=4)
    w.send_frame(9, b"hi")
    w.send_frame(0, packed[half:])
    assert w.recv_message_z(answer_pings=False)[0] == ("pong", b"hi")
    assert w.recv_message_z()[0] == text


@case("11.12", "RSV1 on a ping with permessage-deflate: 1002", ["deflate"])
def _(h, w):
    w.send_frame(9, b"", rsv=4)
    assert close_code(w) == 1002


@case("11.13", "a compressed message of exactly the limit (mixed content) is echoed", ["deflate"])
def _(h, w):
    text = jsonish(h.max_message)
    w.send_text_z(text)
    assert w.recv_message_z()[0] == text


class Harness:
    def __init__(self, name, port, path, deflate, binary, max_message):
        self.name, self.port, self.path, self.deflate, self.binary, self.max_message = name, port, path, deflate, binary, max_message
        self.proc = None

    def new(self):
        w = WSZ(self.port, path=self.path, extensions=CHROMIUM_OFFER if self.deflate else None)
        assert w.response["status"] == 101, w.response
        assert w.deflate == self.deflate
        return w

    def alive(self):
        return self.proc.poll() is None


class ScenarioMixin:
    NAME = ""
    DEFLATE = False
    BINARY = True
    SERVER = "compat"

    @classmethod
    def setUpClass(cls):
        if cls.SERVER == "compat":
            cls.srv = A.Server(A.build(COMPAT), [0, "max_message=1048576", "deflate=%d" % cls.DEFLATE, "ratio=128"])
            path = "/ws"
        else:
            cls.srv = WebServer(A.build(WEBAPP), [0, "deflate=%d" % cls.DEFLATE])
            path = "/echo"
        cls.h = Harness(cls.NAME, cls.srv.port, path, cls.DEFLATE, cls.BINARY, 1048576)
        cls.h.proc = cls.srv.proc
        cls.results = {"passed": [], "failed": [], "not_applicable": []}

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()
        r = cls.results
        print("\nAUTOBAHN-STYLE %-34s passed %3d  failed %d  not applicable %2d  (of %d cases)" % (cls.NAME, len(r["passed"]), len(r["failed"]), len(r["not_applicable"]), len(CASES)))
        if r["failed"]:
            print("   failed: " + ", ".join(r["failed"]))
        if r["not_applicable"]:
            print("   not applicable: " + ", ".join(r["not_applicable"]))

    def test_all_cases(self):
        for cid, desc, needs, fn in CASES:
            reason = None
            if "binary" in needs and not self.BINARY:
                reason = "std.web delivers text messages only"
            if "deflate" in needs and not self.DEFLATE:
                reason = "needs permessage-deflate"
            if "nodeflate" in needs and self.DEFLATE:
                reason = "needs a server without permessage-deflate"
            if reason:
                self.results["not_applicable"].append(cid)
                continue
            w = None
            try:
                w = self.h.new()
                fn(self.h, w)
                self.results["passed"].append(cid)
            except Exception as e:      # noqa: BLE001 - every kind of failure is a failed case
                self.results["failed"].append(cid)
                with self.subTest(case=cid, description=desc):
                    self.fail("%s: %r" % (desc, e))
            finally:
                if w is not None:
                    w.close()
            if not self.h.alive():
                self.fail("the server died in case %s" % cid)
        self.assertEqual(self.results["failed"], [])


class TestScenarioTableCompatPlain(ScenarioMixin, unittest.TestCase):
    NAME = "ecosystem/websocket, no deflate"
    DEFLATE = False


class TestScenarioTableCompatDeflate(ScenarioMixin, unittest.TestCase):
    NAME = "ecosystem/websocket, permessage-deflate"
    DEFLATE = True


class TestScenarioTableStdWeb(ScenarioMixin, unittest.TestCase):
    NAME = "std.web, permessage-deflate"
    DEFLATE = True
    BINARY = False
    SERVER = "web"


if __name__ == "__main__":
    unittest.main()

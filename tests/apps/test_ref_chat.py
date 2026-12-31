"""Reference application "chat" (examples/reference_apps/chat): protocol and HTTP level tests against the native ELF.

Every route, every close code and every error path of the application is exercised with an independent RFC 6455 client over raw sockets (tests/apps/wsclient.py,
tests/apps/test_ws_many.py: Peer).  Throw-away SQLite files, 127.0.0.1 only.  Chromium tests are in test_ref_chat_browser.py.
Run: python3 -m unittest -v test_ref_chat   (from tests/apps, YUMIC / YUMI_NATIVE_VM as for the other tests of this directory)"""
import hashlib
import json
import re
import select
import signal
import socket
import sqlite3
import struct
import sys
import threading
import time
import unittest
import zlib

import appsupport as A
import refapps as R
import wsclient
from test_ws_many import Peer, raise_nofile, percentile

SRC = "examples/reference_apps/chat/src/main.yus"
FAST = ["--rate", "1000", "--burst", "1000"]


class Client:
    """One chat connection: JSON frames in, JSON frames out."""

    def __init__(self, port, room, nick, after=None, origin=True, extensions=None, timeout=8):
        q = "nick=" + nick if nick is not None else ""
        if after is not None:
            q += "&after=%d" % after
        headers = {}
        if origin:
            headers["Origin"] = "http://127.0.0.1:%d" % port
        if extensions:
            headers["Sec-WebSocket-Extensions"] = extensions
        self.ws = wsclient.WS(port, "/ws/%s?%s" % (room, q), headers=headers, timeout=timeout)
        self.status = self.ws.response["status"]
        self.nick = nick

    def send(self, obj):
        self.ws.send_text(obj if isinstance(obj, str) else json.dumps(obj))

    def say(self, text, cid=None):
        m = {"t": "msg", "text": text}
        if cid:
            m["cid"] = cid
        self.send(m)

    def recv(self):
        m = self.ws.recv_message()
        if isinstance(m, tuple):
            return m
        return json.loads(m)

    def until(self, kind, limit=50):
        """The next frame of type `kind` (others are skipped)."""
        for _ in range(limit):
            m = self.recv()
            if isinstance(m, dict) and m.get("t") == kind:
                return m
            if isinstance(m, tuple):
                raise AssertionError("connection closed while waiting for %r: %r" % (kind, m))
        raise AssertionError("no %r frame" % kind)

    def close_code(self):
        """Reads until the Close frame; returns (code, reason)."""
        for _ in range(100):
            m = self.recv()
            if isinstance(m, tuple) and m[0] == "close":
                code = struct.unpack(">H", m[1][:2])[0] if len(m[1]) >= 2 else None
                return code, m[1][2:].decode()
        raise AssertionError("no close frame")

    def close(self):
        self.ws.close()


class ChatCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def start(self, *extra, restartable=False):
        d = R.temp_dir(self)
        self.dir = d
        app = R.App(self.elf, ["--port", 0, "--db", d / "chat.db", *extra])
        self.addCleanup(app.close)
        self.app = app
        return app

    def client(self, room, nick, **kw):
        c = Client(self.app.port, room, nick, **kw)
        self.addCleanup(c.close)
        return c

    def join(self, room, nick, **kw):
        c = self.client(room, nick, **kw)
        self.assertEqual(c.status, 101)
        hello = c.until("hello")
        return c, hello

    def metrics(self):
        return R.get_json(self.app.base + "/metrics")[1]


class TestHttp(ChatCase):
    def test_page_and_security_headers(self):
        app = self.start()
        for path in ("/", "/r/lobby", "/r/some-room_2"):
            st, h, body = R.http("GET", app.base + path)
            self.assertEqual(st, 200, path)
            self.assertTrue(h["content-type"].startswith("text/html"))
            self.assertEqual(h["x-content-type-options"], "nosniff")
            self.assertEqual(h["x-frame-options"], "DENY")
            page = body.decode()
            # the policy names the hashes of the one inline script and the one inline style, nothing else may run
            csp = h["content-security-policy"]
            script = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
            style = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
            import base64
            for text, directive in ((script, "script-src"), (style, "style-src")):
                digest = base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()
                self.assertIn("%s 'sha256-%s'" % (directive, digest), csp)
            self.assertNotIn("unsafe-inline", csp)
            # the page is a WebAssembly program: 'wasm-unsafe-eval' lets it be compiled; eval of JavaScript stays forbidden (test_ref_chat_browser tries it)
            self.assertNotIn("'unsafe-eval'", csp)
            self.assertEqual(page.count("<script"), 1)
            # no inline event handlers and no innerHTML / document.write / eval in the script: messages are written with textContent only
            self.assertIsNone(re.search(r"\son\w+=", page))
            for bad in ("innerHTML", "document.write", "eval(", "insertAdjacentHTML", "outerHTML"):
                self.assertNotIn(bad, script)

    def test_unknown_paths_and_methods(self):
        app = self.start()
        self.assertEqual(R.http("GET", app.base + "/nope")[0], 404)
        self.assertEqual(R.http("GET", app.base + "/r/a/b")[0], 404)
        self.assertEqual(R.http("POST", app.base + "/health", body="x")[0], 405)
        self.assertEqual(R.http("DELETE", app.base + "/api/rooms")[0], 405)
        self.assertEqual(R.get_json(app.base + "/health"), (200, {"ok": True}))

    def test_history_api_validation(self):
        app = self.start()
        self.assertEqual(R.get_json(app.base + "/api/history/lobby"), (200, {"messages": [], "more": False}))
        self.assertEqual(R.http("GET", app.base + "/api/history/Lobby")[0], 400)           # upper case is not a room name
        self.assertEqual(R.http("GET", app.base + "/api/history/a%20b")[0], 400)
        self.assertEqual(R.http("GET", app.base + "/api/history/" + "x" * 33)[0], 400)
        for q in ("limit=abc", "limit=-1", "before=x", "limit=999999999999999999", "before=%00"):
            st, body = R.get_json(app.base + "/api/history/lobby?" + q)
            self.assertEqual(st, 200, q)
            self.assertEqual(body["messages"], [])

    def test_pagination(self):
        app = self.start(*FAST)
        c, _ = self.join("pages", "ann")
        for i in range(130):
            c.say("message %03d" % i)
        ids = [c.until("msg")["id"] for _ in range(130)]
        self.assertEqual(ids, sorted(ids))
        st, page1 = R.get_json(app.base + "/api/history/pages?limit=50")
        self.assertEqual([m["text"] for m in page1["messages"]][0], "message 080")
        self.assertEqual([m["text"] for m in page1["messages"]][-1], "message 129")
        self.assertTrue(page1["more"])
        first_id = page1["messages"][0]["id"]
        st, page2 = R.get_json(app.base + "/api/history/pages?limit=50&before=%d" % first_id)
        self.assertEqual(page2["messages"][0]["text"], "message 030")
        self.assertEqual(page2["messages"][-1]["text"], "message 079")
        self.assertTrue(page2["more"])
        st, page3 = R.get_json(app.base + "/api/history/pages?limit=50&before=%d" % page2["messages"][0]["id"])
        self.assertEqual(len(page3["messages"]), 30)
        self.assertEqual(page3["messages"][0]["text"], "message 000")
        self.assertFalse(page3["more"])
        # the page size is capped by --page-size (default 50 here is the maximum), and a smaller limit is honoured
        self.assertEqual(len(R.get_json(app.base + "/api/history/pages?limit=200")[1]["messages"]), 50)
        self.assertEqual(len(R.get_json(app.base + "/api/history/pages?limit=7")[1]["messages"]), 7)
        self.assertEqual(len(R.get_json(app.base + "/api/history/pages?limit=0")[1]["messages"]), 1)

    def test_rooms_listing_and_metrics(self):
        app = self.start()
        a, _ = self.join("alpha", "ann")
        a.say("hi")
        a.until("msg")
        self.join("beta", "bob")
        rooms = {r["room"]: r for r in R.get_json(app.base + "/api/rooms")[1]["rooms"]}
        self.assertEqual(rooms["alpha"]["messages"], 1)
        self.assertEqual(rooms["alpha"]["online"], 1)
        self.assertNotIn("beta", rooms)                  # a room with no message is not listed
        m = self.metrics()
        self.assertEqual(m["messages"], 1)
        self.assertEqual(m["open"], 2)
        self.assertEqual(m["rooms_online"], 2)
        self.assertEqual(m["stored"], 1)


class TestProtocol(ChatCase):
    def test_hello_join_message_leave(self):
        self.start()
        a, hello = self.join("lobby", "ann")
        self.assertEqual(hello["room"], "lobby")
        self.assertEqual(hello["nick"], "ann")
        self.assertEqual(hello["online"], 1)
        self.assertEqual(hello["users"], ["ann"])
        self.assertEqual(hello["max_text"], 2000)
        b, hello = self.join("lobby", "bob")
        self.assertEqual(hello["users"], ["ann", "bob"])
        self.assertEqual(a.until("join"), {"t": "join", "nick": "bob", "online": 2})
        a.say("hello bob", "c1")
        ma = a.until("msg")
        mb = b.until("msg")
        self.assertEqual(ma, mb)                          # the sender gets its own message, with its cid
        self.assertEqual((ma["nick"], ma["text"], ma["cid"]), ("ann", "hello bob", "c1"))
        self.assertGreater(ma["id"], 0)
        self.assertLess(abs(ma["ts"] - time.time() * 1000), 60000)
        b.close()
        self.assertEqual(a.until("leave"), {"t": "leave", "nick": "bob", "online": 1})

    def test_rooms_are_separate(self):
        self.start()
        a, _ = self.join("one", "ann")
        b, _ = self.join("two", "bob")
        a.say("only in one")
        a.until("msg")
        b.say("only in two")
        self.assertEqual(b.until("msg")["text"], "only in two")
        b.send({"t": "ping"})
        self.assertEqual(b.until("pong"), {"t": "pong"})

    def test_same_nick_in_two_rooms_and_after_leaving(self):
        self.start()
        a, _ = self.join("one", "ann")
        self.join("two", "ann")
        c = self.client("one", "ann")
        self.assertEqual(c.status, 101)
        err = c.until("error")
        self.assertEqual(err["code"], "nick_taken")
        self.assertEqual(c.close_code()[0], 4001)
        a.close()
        R.wait_for(lambda: self.metrics()["open"] == 1, what="the first connection to be gone")
        d, hello = self.join("one", "ann")                # free again
        self.assertEqual(hello["users"], ["ann"])

    def test_bad_nicknames_and_rooms(self):
        self.start()
        for nick in ("", "%20", "x" * 25, "a%00b", "a%0Ab", "two%20%20spaces", "rtl%E2%80%AEx", "zw%E2%80%8Bsp", "%E2%80%A8ls", "nb%C2%A0sp", "%E3%80%80ideo"):
            c = self.client("lobby", nick)
            self.assertEqual(c.status, 101, nick)
            self.assertEqual(c.until("error")["code"], "bad_params")
            self.assertEqual(c.close_code()[0], 4002, nick)
        c = Client(self.app.port, "lobby", None)
        self.addCleanup(c.close)
        self.assertEqual(c.until("error")["code"], "bad_params")
        self.assertEqual(c.close_code()[0], 4002)
        for room in ("Lobby", "a%20b", "x" * 33, "a.b", "a%2Fb"):
            c = self.client(room, "ann")
            self.assertEqual(c.until("error")["code"], "bad_params", room)
            self.assertEqual(c.close_code()[0], 4002, room)
        # good ones: unicode nick, 24 characters, a trimmed nick
        for nick in ("%D0%90%D0%BD%D1%8F", "y" * 24, "%20pad%20"):
            _, hello = self.join("lobby", nick)
            self.assertTrue(1 <= len(hello["nick"]) <= 24)
        self.assertEqual(self.join("lobby", "%20pad2%20")[1]["nick"], "pad2")
        self.assertGreaterEqual(self.metrics()["bad_params"], 16)

    def test_text_is_cleaned_and_checked(self):
        self.start()
        a, _ = self.join("lobby", "ann")
        a.say("  <script>alert(1)</script> \u0007bell\u202eRTL\u200b  ")
        m = a.until("msg")
        self.assertEqual(m["text"], "<script>alert(1)</script> bellRTL")      # stored as text, controls dropped, never interpreted by the server
        a.say("line1\nline2\ttab")
        self.assertEqual(a.until("msg")["text"], "line1\nline2\ttab")
        a.say("   ")
        self.assertEqual(a.until("error")["code"], "empty")
        a.send({"t": "msg"})
        self.assertEqual(a.until("error")["code"], "empty")
        a.send({"t": "msg", "text": 123})
        self.assertEqual(a.until("error")["code"], "empty")
        a.say("\u00e9\u4e2d\U0001F600")
        self.assertEqual(a.until("msg")["text"], "\u00e9\u4e2d\U0001F600")
        # the connection survived all of it
        a.send({"t": "ping"})
        self.assertEqual(a.until("pong"), {"t": "pong"})

    def test_malformed_frames(self):
        self.start()
        a, _ = self.join("lobby", "ann")
        for raw, code in (("nope", "bad_json"), ("[1,2]", "bad_message"), ("{}", "bad_message"), ('{"t":"fly"}', "bad_message"), ('{"t":"msg","text":"x","cid":"bad cid!"}', "bad_message"),
                          ('{"t":"msg","text":"x","cid":"%s"}' % ("c" * 33), "bad_message"), ("null", "bad_message")):
            a.send(raw)
            self.assertEqual(a.until("error")["code"], code, raw)
        a.send({"t": "ping"})
        self.assertEqual(a.until("pong"), {"t": "pong"})
        m = self.metrics()
        self.assertEqual(m["messages"], 0)

    def test_a_binary_frame_closes_with_1003(self):
        self.start()
        a, _ = self.join("lobby", "ann")
        a.ws.send_binary(b"\x01\x02")
        self.assertEqual(a.close_code()[0], 1003)

    def test_message_size_limit(self):
        self.start("--max-text", "100")
        a, hello = self.join("lobby", "ann")
        self.assertEqual(hello["max_text"], 100)
        a.say("x" * 100)
        self.assertEqual(len(a.until("msg")["text"]), 100)
        a.say("\u00e9" * 51)                                 # 102 bytes in UTF-8, 51 characters
        self.assertEqual(a.until("error")["code"], "too_big")
        self.assertEqual(a.close_code()[0], 4009)
        b, _ = self.join("lobby", "bob")
        b.send("x" * 1000)                                    # a frame far beyond the limit
        self.assertEqual(b.until("error")["code"], "too_big")
        self.assertEqual(b.close_code()[0], 4009)
        self.assertEqual(self.metrics()["too_big"], 2)
        self.assertEqual(self.metrics()["messages"], 1)

    def test_rate_limit_then_close(self):
        self.start("--rate", "2", "--burst", "3", "--strikes", "3")
        a, _ = self.join("lobby", "ann")
        for i in range(12):
            a.say("fast %d" % i)
        kinds, code = [], None
        while code is None:
            m = a.recv()
            if isinstance(m, tuple):
                code = struct.unpack(">H", m[1][:2])[0]
                break
            kinds.append(m["t"] if m["t"] != "error" else "error:" + m["code"])
        self.assertEqual(code, 1008)
        self.assertGreaterEqual(kinds.count("msg"), 3)
        self.assertLessEqual(kinds.count("msg"), 5)             # the burst, plus what the refill allowed while the test sent
        self.assertEqual(kinds.count("error:rate"), 3)
        m = self.metrics()
        self.assertEqual(m["closed_rate"], 1)
        self.assertGreaterEqual(m["rate_limited"], 3)

    def test_rate_limit_recovers(self):
        self.start("--rate", "20", "--burst", "2", "--strikes", "50")
        a, _ = self.join("lobby", "ann")
        for i in range(40):                                   # many more than 20 per second even on a loaded machine; fewer than the 50 strikes
            a.say("burst %d" % i)
        seen = []
        while len(seen) < 40:                                 # every message has its answer (shown or refused): the server is through with the burst
            m = a.recv()
            if m["t"] in ("msg", "error"):
                seen.append(m["text"] if m["t"] == "msg" else "error:" + m["code"])
        time.sleep(0.6)                                       # the bucket refills (20 per second)
        a.say("after the pause")
        end = time.time() + 5
        while time.time() < end:
            m = a.recv()
            seen.append(m["text"] if m["t"] == "msg" else m["t"] + (":" + m["code"] if m["t"] == "error" else ""))
            if "after the pause" in seen:
                break
        self.assertIn("after the pause", seen)
        self.assertIn("error:rate", seen)

    def test_idle_connection_is_closed(self):
        self.start("--idle-seconds", "5")
        a, _ = self.join("lobby", "ann")
        b, _ = self.join("lobby", "bob")
        t0 = time.time()
        for _ in range(4):                                    # bob keeps talking, ann does not
            time.sleep(2)
            b.send({"t": "ping"})
            b.until("pong")
        code, reason = a.close_code()
        self.assertEqual((code, reason), (1000, "idle"))
        self.assertLess(time.time() - t0, 20)
        b.send({"t": "ping"})
        self.assertEqual(b.until("pong"), {"t": "pong"})      # bob is still there

    def test_room_and_server_limits(self):
        self.start("--room-size", "2", "--max-rooms", "2")
        self.join("a", "n1")
        self.join("a", "n2")
        c = self.client("a", "n3")
        self.assertEqual(c.until("error")["code"], "full")
        self.assertEqual(c.close_code()[0], 4003)
        self.join("b", "n1")
        c = self.client("c", "n1")
        self.assertEqual(c.until("error")["code"], "full")
        self.assertEqual(c.close_code()[0], 4003)
        self.assertEqual(self.metrics()["rejected_full"], 2)

    def test_a_foreign_origin_is_refused(self):
        app = self.start()
        w = wsclient.WS(app.port, "/ws/lobby?nick=eve", headers={"Origin": "http://evil.example"})
        self.assertEqual(w.response["status"], 403)
        w.close()
        w = wsclient.WS(app.port, "/ws/lobby?nick=eve", headers={"Origin": "http://127.0.0.1:%d" % app.port})
        self.assertEqual(w.response["status"], 101)
        w.close()

    def test_not_a_websocket_request(self):
        app = self.start()
        st, _, _ = R.http("GET", app.base + "/ws/lobby?nick=ann")
        self.assertIn(st, (400, 404, 426))

    def test_graceful_shutdown_closes_with_1001(self):
        app = self.start()
        a, _ = self.join("lobby", "ann")
        b, _ = self.join("other", "bob")
        rc = app.stop()
        self.assertEqual(rc, 0, app.log())
        self.assertEqual(a.close_code()[0], 1001)
        self.assertEqual(b.close_code()[0], 1001)

    def test_a_client_that_vanishes_leaves_the_room(self):
        self.start()
        a, _ = self.join("lobby", "ann")
        b, _ = self.join("lobby", "bob")
        b.ws.sock.close()                                     # no Close frame, the TCP connection just ends
        self.assertEqual(a.until("leave")["nick"], "bob")
        R.wait_for(lambda: self.metrics()["open"] == 1, what="open == 1")
        b2, hello = self.join("lobby", "bob")
        self.assertEqual(hello["users"], ["ann", "bob"])


class TestHistory(ChatCase):
    def test_history_survives_a_restart_and_ids_continue(self):
        app = self.start()
        a, _ = self.join("lobby", "ann")
        for t in ("one", "two", "three"):
            a.say(t)
        first = [a.until("msg")["id"] for _ in range(3)]
        a.close()
        app.restart()
        st, h = R.get_json(app.base + "/api/history/lobby")
        self.assertEqual([m["text"] for m in h["messages"]], ["one", "two", "three"])
        self.assertEqual([m["id"] for m in h["messages"]], first)
        a, _ = self.join("lobby", "ann")
        a.say("four")
        self.assertGreater(a.until("msg")["id"], first[-1])

    def test_replay_after_a_reconnect(self):
        self.start()
        a, _ = self.join("lobby", "ann")
        for t in ("m1", "m2", "m3", "m4"):
            a.say(t)
        ids = [a.until("msg")["id"] for _ in range(4)]
        b = self.client("lobby", "bob", after=ids[1])
        hello = b.until("hello")
        replay = b.until("replay")
        self.assertEqual([m["text"] for m in replay["messages"]], ["m3", "m4"])
        self.assertFalse(replay["more"])
        self.assertEqual(self.metrics()["replayed"], 2)
        # nothing missed: an empty replay; a garbage "after" counts as 0 (no replay at all)
        c = self.client("lobby", "carl", after=ids[3])
        c.until("hello")
        self.assertEqual(c.until("replay")["messages"], [])
        d = Client(self.app.port, "lobby", "dora&after=junk")
        self.addCleanup(d.close)
        d.until("hello")
        d.send({"t": "ping"})
        self.assertEqual(d.recv(), {"t": "pong"})

    def test_replay_is_limited_and_says_so(self):
        self.start(*FAST, "--replay", "3")
        a, _ = self.join("lobby", "ann")
        for i in range(8):
            a.say("m%d" % i)
        ids = [a.until("msg")["id"] for _ in range(8)]
        b = self.client("lobby", "bob", after=ids[0])
        b.until("hello")
        r = b.until("replay")
        self.assertEqual(len(r["messages"]), 3)
        self.assertTrue(r["more"])

    def test_resend_with_the_same_cid_is_stored_once(self):
        self.start()
        a, _ = self.join("lobby", "ann")
        a.say("once", "same-1")
        first = a.until("msg")
        a.say("once", "same-1")                              # the browser did not see the answer and sends again
        second = a.until("msg")
        self.assertEqual(first["id"], second["id"])
        a.say("twice", "same-2")
        self.assertNotEqual(a.until("msg")["id"], first["id"])
        st, h = R.get_json(self.app.base + "/api/history/lobby")
        self.assertEqual([m["text"] for m in h["messages"]], ["once", "twice"])
        self.assertEqual(self.metrics()["dups"], 1)
        # without a cid every message is new
        a.say("no cid")
        a.say("no cid")
        a.until("msg")
        a.until("msg")
        self.assertEqual(len(R.get_json(self.app.base + "/api/history/lobby")[1]["messages"]), 4)

    def test_old_messages_are_pruned(self):
        self.start(*FAST, "--keep", "10")
        a, _ = self.join("lobby", "ann")
        for i in range(105):
            a.say("m%d" % i)
        for _ in range(105):
            a.until("msg")
        st, h = R.get_json(self.app.base + "/api/history/lobby?limit=200")
        # the room was pruned to the newest 10 when message 100 was stored; five more came after
        self.assertEqual(len(h["messages"]), 15)
        self.assertEqual(h["messages"][-1]["text"], "m104")

    def test_sql_injection_is_just_text(self):
        self.start()
        a, _ = self.join("lobby", "ann")
        evil = "'); DROP TABLE messages; --"
        a.say(evil, "x1")
        self.assertEqual(a.until("msg")["text"], evil)
        a.say("still here", "x2")
        a.until("msg")
        h = R.get_json(self.app.base + "/api/history/lobby")[1]["messages"]
        self.assertEqual([m["text"] for m in h], [evil, "still here"])
        c = Client(self.app.port, "lobby", "bob'--")
        self.addCleanup(c.close)
        self.assertEqual(c.until("hello")["nick"], "bob'--")


class TestDeflate(ChatCase):
    def test_permessage_deflate_is_negotiated_and_messages_inflate(self):
        app = self.start()
        c = Client(app.port, "lobby", "ann", extensions="permessage-deflate; client_max_window_bits")
        self.addCleanup(c.close)
        self.assertEqual(c.ws.response["headers"]["sec-websocket-extensions"], "permessage-deflate; server_no_context_takeover; client_no_context_takeover")
        # the hello frame is small (below the threshold of 128 bytes? no: it carries the user list), a long message from the server is compressed on the wire
        c.until("hello")
        text = "compress me " * 100
        c.say(text)
        got = None
        compressed = False
        while got is None:
            f = c.ws.recv_frame()
            if f["opcode"] == 1 and f["rsv"] & 4:
                compressed = True
                data = zlib.decompressobj(-15).decompress(f["payload"] + b"\x00\x00\xff\xff")
            elif f["opcode"] == 1:
                data = f["payload"]
            else:
                continue
            m = json.loads(data)
            if m["t"] == "msg":
                got = m
        self.assertTrue(compressed)
        self.assertEqual(got["text"], text.strip())

    def test_no_deflate_option(self):
        app = self.start("--no-deflate")
        c = Client(app.port, "lobby", "ann", extensions="permessage-deflate")
        self.addCleanup(c.close)
        self.assertNotIn("sec-websocket-extensions", c.ws.response["headers"])
        self.assertEqual(c.until("hello")["nick"], "ann")


class TestConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def run_elf(self, *args, env=None):
        import subprocess
        e = R.helper_env(env)
        return subprocess.run([str(self.elf), *map(str, args)], capture_output=True, text=True, env=e, timeout=30)

    def test_help_and_config(self):
        r = self.run_elf("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--max-text", r.stdout)
        r = self.run_elf("--print-config", "--port", "9", env={"CHAT_RATE": "7"})
        self.assertEqual(r.returncode, 0)
        cfg = json.loads(r.stdout)
        self.assertEqual((cfg["port"], cfg["rate"]), (9, 7))

    def test_bad_options_are_reported_together(self):
        r = self.run_elf("--port", "70000", "--rate", "x", "--nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("port", r.stdout)
        self.assertIn("rate", r.stdout)
        self.assertIn("nope", r.stdout)

    def test_a_message_costs_the_same_in_a_full_room(self):
        """what is asked for every message must find its rows by an index: the look for a resent message read the whole room once, and two hours of talk made every message slower"""
        text = (R.REF / "chat" / "src" / "store.yus").read_text()
        asked = [q for q in re.findall(r'"(SELECT [^"]*)"', text) if "WHERE room = ?" in q]
        self.assertEqual(len(asked), 4)
        d = R.temp_dir(self)
        app = R.App(self.elf, ["--port", 0, "--db", d / "chat.db"])
        app.stop()
        with sqlite3.connect(d / "chat.db") as db:
            for query in asked:
                plan = " / ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + query, [None] * query.count("?")))
                with self.subTest(query):
                    self.assertNotIn("SCAN", plan)
                    self.assertIn("messages_room_nick_cid_key (room=? AND nick=? AND cid=?)" if "cid = ?" in query else "messages_room_id (room=?", plan)

    def test_a_database_that_cannot_be_made_stops_the_start(self):
        import subprocess
        d = R.temp_dir(self)
        r = subprocess.run([str(self.elf), "--port", "0", "--db", str(d)], capture_output=True, text=True, env=R.helper_env(), timeout=30)
        self.assertNotEqual(r.returncode, 0)


class Swarm:
    """Many raw clients driven by one poll loop (no thread per client)."""

    def __init__(self, port, room, n, deflate=False, nick="u%04d"):
        self.peers = []
        self.port = port
        for i in range(n):
            p = Peer(port, "/ws/%s?nick=%s" % (room, nick % i), extensions="permessage-deflate" if deflate else None)
            assert p.status == 101, p.head
            self.peers.append(p)
        self.deflate = deflate
        self.texts = [[] for _ in self.peers]

    def take(self, i):
        """The complete frames that peer i has read already."""
        for op, rsv1, payload in self.peers[i].frames():
            if op != 1:
                continue
            if rsv1:
                payload = zlib.decompressobj(-15).decompress(payload + b"\x00\x00\xff\xff")
            self.texts[i].append(json.loads(payload))

    def pump(self, seconds):
        """Reads from all sockets for up to `seconds`; stops early when nothing arrived for a second (0.3 s was a pause of a busy machine)."""
        end = time.monotonic() + seconds
        quiet = time.monotonic() + 1
        byfd = {p.fileno(): i for i, p in enumerate(self.peers)}
        for i in range(len(self.peers)):         # what came in one read with the answer 101: nothing more has to come for the last client, and its hello was never looked at
            self.take(i)
        while time.monotonic() < end:
            r, _, _ = select.select(list(byfd), [], [], 0.05)
            if r:
                quiet = time.monotonic() + 1
            for fd in r:
                self.peers[byfd[fd]].pull()
                self.take(byfd[fd])
            if not r and time.monotonic() > quiet:
                break

    def count(self, kind):
        return [sum(1 for m in t if m["t"] == kind) for t in self.texts]

    def close(self):
        for p in self.peers:
            p.close()


class TestManyClients(ChatCase):
    def run_swarm(self, deflate):
        raise_nofile(2000)
        app = self.start("--rate", "1000", "--burst", "1000")
        base_rss = app.rss_kb()
        n = 300
        t0 = time.monotonic()
        swarm = Swarm(app.port, "big", n, deflate)
        self.addCleanup(swarm.close)
        open_time = time.monotonic() - t0
        swarm.pump(30)
        self.assertEqual(R.get_json(app.base + "/metrics")[1]["open"], n)
        self.assertTrue(all(c == 1 for c in swarm.count("hello")), swarm.count("hello")[:10])
        self.assertEqual(sum(swarm.count("join")), n * (n - 1) // 2)       # every join reaches the ones who were already there
        for t in swarm.texts:
            t.clear()
        # one client talks, 300 receive it (the sender too), exactly once each
        text = "broadcast to everybody " * 8
        t1 = time.monotonic()
        swarm.peers[0].send_text(json.dumps({"t": "msg", "text": text, "cid": "bc1"}))
        swarm.pump(30)
        took = time.monotonic() - t1
        counts = swarm.count("msg")
        self.assertEqual(counts, [1] * n, "copies per client: %r" % sorted(set(counts)))
        for t in swarm.texts:
            self.assertEqual([m["text"] for m in t if m["t"] == "msg"], [text.strip()])
        rss = app.rss_kb()
        print("CHAT-300 deflate=%s: open %d clients in %.2f s, broadcast to all %.3f s (incl. client loop), server RSS %d KB -> %d KB, fds %d, log lines %d" %
              (deflate, n, open_time, took, base_rss, rss, app.fds(), len(app.errors)))
        # a second round of 20 messages from different clients, all delivered everywhere
        for t in swarm.texts:
            t.clear()
        for i in range(1, 21):
            swarm.peers[i].send_text(json.dumps({"t": "msg", "text": "round %d" % i}))
        swarm.pump(30)
        self.assertEqual(swarm.count("msg"), [20] * n)
        self.assertEqual(self.app.errors, [])

    def test_300_clients_in_one_room_get_every_broadcast(self):
        self.run_swarm(False)

    def test_300_clients_with_permessage_deflate(self):
        self.run_swarm(True)


if __name__ == "__main__":
    unittest.main()

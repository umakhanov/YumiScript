#!/usr/bin/env python3
"""Soak test of the chat: a mixed load for N minutes against the native program.

    python3 tests/apps/soak_ref_chat.py --binary ./chat [--minutes 10] [--clients 40]

(the binary is built with `yumiscript build src/main.yus -o chat`; YUMI_HELPER_DIR must name the directory of the SQLite helper, as for any run of the program.)
Load: `--clients` long-lived WebSocket clients spread over 5 rooms, each posting a message every 0.7-2 s and checking that its own message comes back (by its cid) within
5 s and that message ids only grow; every client reconnects now and then with `after=<last id>` and must get its gap replayed without a hole or a repeat; two workers
churn short connections (join, one message, leave); one worker sends malformed frames (the server must answer with an error frame and stay up); two workers read the HTTP side
(page, history, rooms, health, metrics).  Reported: operations, errors, memory (VmRSS) and descriptors over time.  Exit code 0 only without errors.
Needs the repository checkout (it borrows the raw WebSocket client of tests/apps/wsclient.py)."""
import json
import os
import random
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))                                  # tests/apps (soak_ref_common, wsclient)
import soak_ref_common as C          # noqa: E402
import wsclient                  # noqa: E402

ROOMS = ["soak-%d" % i for i in range(5)]


def http_get(port, path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=10) as r:
        return r.status, r.read()


class Chatter:
    """One long-lived client: posts, waits for its own echo, reconnects with `after`."""

    def __init__(self, port, room, nick, stats):
        self.port, self.room, self.nick, self.stats = port, room, nick, stats
        self.last = None
        self.n = 0
        self.ws = None
        self.reconnect_at = time.monotonic() + random.uniform(20, 60)
        self.ping_at = 0

    def connect(self):
        after = "" if self.last is None else "&after=%d" % self.last
        headers = {"Origin": "http://127.0.0.1:%d" % self.port}
        self.ws = wsclient.WS(self.port, "/ws/%s?nick=%s%s" % (self.room, self.nick, after), headers=headers, timeout=10)
        if self.ws.response["status"] != 101:
            raise RuntimeError("upgrade refused: %r" % (self.ws.response["status"],))
        hello = self.read()
        if hello.get("t") != "hello":
            raise RuntimeError("no hello: %r" % (hello,))
        if self.last is not None:
            # the gap since our last message, replayed in order, without repeats
            rep = self.read()
            for _ in range(10):
                if rep.get("t") == "replay":
                    break
                rep = self.read()
            if rep.get("t") != "replay":
                raise RuntimeError("no replay after reconnect: %r" % (rep,))
            ids = [m["id"] for m in rep["messages"]]
            if ids != sorted(set(ids)) or (ids and ids[0] <= self.last):
                raise RuntimeError("bad replay ids %r after %r" % (ids[:5], self.last))
            if ids:
                self.last = ids[-1]
            self.stats.ok("replays")
        self.stats.ok("connects")

    def read(self):
        m = self.ws.recv_message()
        if isinstance(m, tuple):
            raise RuntimeError("closed by the server: %r" % (m,))
        return json.loads(m)

    def note(self, m):
        if m.get("t") == "msg":
            if self.last is not None and m["id"] <= self.last:
                raise RuntimeError("id went back: %r after %r" % (m["id"], self.last))
            self.last = m["id"]

    def step(self):
        if self.ws is None:
            self.connect()
        now = time.monotonic()
        if now >= self.reconnect_at:
            self.ws.close()
            self.ws = None
            self.reconnect_at = now + random.uniform(20, 60)
            return
        if now >= self.ping_at:
            self.ws.send_text(json.dumps({"t": "ping"}))
            self.ping_at = now + 20
        self.n += 1
        cid = "%s-%d" % (self.nick, self.n)
        self.ws.send_text(json.dumps({"t": "msg", "text": "soak %s #%d %s" % (self.nick, self.n, "x" * random.randint(0, 200)), "cid": cid}))
        deadline = time.monotonic() + 5
        got = False
        while not got:
            if time.monotonic() > deadline:
                raise RuntimeError("no echo of %s within 5 s" % cid)
            m = self.read()
            self.note(m)
            if m.get("t") == "msg" and m.get("cid") == cid:
                got = True
            elif m.get("t") == "error":
                raise RuntimeError("error frame: %r" % (m,))
        self.stats.ok("messages")


def long_lived(port, room, nick):
    def worker(stop, stats):
        c = Chatter(port, room, nick, stats)
        try:
            while not stop.is_set():
                c.step()
                stop.wait(random.uniform(.7, 2.0))
        finally:
            if c.ws:
                try:
                    c.ws.close()
                except Exception:
                    pass
    return worker


def churn(port, k):
    def worker(stop, stats):
        nick = "ch%d_%d" % (k, random.randint(0, 10 ** 6))
        ws = wsclient.WS(port, "/ws/%s?nick=%s" % (random.choice(ROOMS), nick), headers={"Origin": "http://127.0.0.1:%d" % port}, timeout=10)
        try:
            first = json.loads(ws.recv_message())
            assert first["t"] == "hello", first
            ws.send_text(json.dumps({"t": "msg", "text": "hi from " + nick}))
            end = time.monotonic() + 3
            while time.monotonic() < end:
                m = json.loads(ws.recv_message())
                if m.get("t") == "msg" and m.get("nick") == nick:
                    break
            else:
                raise RuntimeError("no echo for a short connection")
            stats.ok("churn")
        finally:
            ws.close()
        stop.wait(random.uniform(.1, .5))
    return worker


def malformed(port):
    bad = ["not json", "[1,2]", "{}", json.dumps({"t": "nope"}), json.dumps({"t": "msg"}), json.dumps({"t": "msg", "text": 5}), json.dumps({"t": "msg", "text": "   "}), "{" * 50]

    def worker(stop, stats):
        nick = "bad_%d" % random.randint(0, 10 ** 6)
        ws = wsclient.WS(port, "/ws/%s?nick=%s" % (random.choice(ROOMS), nick), headers={"Origin": "http://127.0.0.1:%d" % port}, timeout=10)
        try:
            json.loads(ws.recv_message())
            for text in random.sample(bad, 3):
                ws.send_text(text)
                end = time.monotonic() + 3
                while True:
                    if time.monotonic() > end:
                        raise RuntimeError("no error frame for %r" % text)
                    m = json.loads(ws.recv_message())
                    if m.get("t") == "error":
                        break
            ws.send_text(json.dumps({"t": "ping"}))
            end = time.monotonic() + 3
            while json.loads(ws.recv_message()).get("t") != "pong":
                if time.monotonic() > end:
                    raise RuntimeError("no pong after malformed frames: the connection should have survived")
            stats.ok("malformed")
        finally:
            ws.close()
        stop.wait(random.uniform(.5, 1.5))
    return worker


def reader(port):
    paths = ["/", "/r/soak-1", "/api/history/soak-0?limit=20", "/api/history/soak-3?before=100000&limit=50", "/api/rooms", "/health", "/metrics"]

    def worker(stop, stats):
        path = random.choice(paths)
        status, body = http_get(port, path)
        if status != 200 or not body:
            raise RuntimeError("%s -> %s" % (path, status))
        stats.ok("http")
        stop.wait(random.uniform(.02, .1))
    return worker


def main():
    def extra(ap):
        ap.add_argument("--clients", type=int, default=40)
    a = C.parse_args(__doc__, extra)
    workdir = a.workdir or tempfile.mkdtemp(prefix="chat_soak_")
    prog = C.Program(a.binary, ["--port", 0, "--db", os.path.join(workdir, "chat.db"), "--keep", 500, "--max-rooms", 50], {})
    port = prog.port
    stats = C.Stats()
    workers = [("chatter%d" % i, long_lived(port, ROOMS[i % len(ROOMS)], "u%02d" % i)) for i in range(a.clients)]
    workers += [("churn%d" % k, churn(port, k)) for k in range(2)] + [("malformed", malformed(port))] + [("reader%d" % k, reader(port)) for k in range(2)]

    def server_view():
        _, body = http_get(port, "/metrics")
        return {"server_metrics": json.loads(body)}

    report, rc = C.soak(prog, stats, a.minutes * 60, a.sample, workers, extra_check=server_view)
    C.finish(report, rc, a.json)


if __name__ == "__main__":
    main()

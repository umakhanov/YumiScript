#!/usr/bin/env python3
"""Hours of work for five programs in YumiScript at once, under a moderate mixed load; memory, open files, threads and answer times once a minute.

    python3 scripts/dev/soak.py run OUT [--hours 8] [--tree TREE] [--compiler FILE] [--tools DIR]     builds, runs, judges; OUT must be new
    python3 scripts/dev/soak.py churn OUT [--hours 1] [--kind texts]      a program that only makes and drops values (tests/load/soak_churn.yus)
    python3 scripts/dev/soak.py judge OUT                                 the verdict again from OUT/samples.jsonl

Start it as a process of its own, at most four cores, behind everybody else, with an end of its own:
    setsid nohup taskset -c 12-15 nice -n 15 timeout 9h python3 scripts/dev/soak.py run OUT >OUT.log 2>&1 &

    booking  a visit to a studio (examples/reference_apps/booking): guests book and cancel, the owner looks, the bot of the site reminds (a second program, the same database)
    chat     rooms on WebSocket (examples/reference_apps/chat): connections that stay, break off without a word and come back for what they missed
    api      a JSON API with accounts (examples/reference_apps/api)
    bot      examples/reference_apps/tgbot, long polling against a small stand-in of Telegram in this file, which fails now and then
    site     tests/load/soak_site.yus in four processes: notes, files that come and go, a session, handlers that fail
    rude     half requests, one byte at a time, broken uploads, garbage, silence, readers that take their time: against all four servers
Everything is on 127.0.0.1, on free ports.  Texts are Russian.  What a client was told is kept in a ledger, and at the end every database has to say the same.

PASS: every program alive and ended by SIGTERM with status 0; no unexpected answer; every database whole and equal to the ledger; and, between the first eighth after the first eighth of
the run and its last eighth: the living bytes (what the collector keeps, class Live; the lowest value of the
eighth) grew by no more than 10 % or 4 MiB; RSS stands in the report but does not decide, because the heap keeps the pages of its largest moment; open files by no more than 8, the median answer is not slower than 1.5
times and 3 ms.  The machine has other work: `spin` in every sample is the time of a fixed piece of work of this script, to tell a slow server from a busy machine.
Only the standard library.  TOOLS holds yumiscript, yumic, yumiscript-vm ... and helpers/ (yumiscript dist DIR)."""
import argparse
import base64
import hashlib
import http.client
import json
import os
import random
import re
import shutil
import signal
import socket
import sqlite3
import statistics
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROGRAMS = HERE.parents[1] / "tests" / "load"        # every program in YumiScript stands in a folder that goes into the release: the recorded lists of sources are checked there too
WORDS = "Привет мир запись стрижка завтра утром чай хлеб ёлка съезд объём щётка дождь «кавычки» — тире 日本 😀 naïve O'Hara <b>жирный</b> & 100%".split()


def words(rng, low=2, high=12):
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(low, high)))


class Book:
    """What was measured in this minute, what went wrong since the beginning."""

    def __init__(self, out):
        self.lock = threading.Lock()
        self.out = out
        self.times = {}
        self.counts = {}
        self.wrong = {}
        self.kept = 0
        self.stop = threading.Event()
        self.asked = False

    def time(self, app, seconds):
        with self.lock:
            self.times.setdefault(app, []).append(seconds)

    def count(self, name, n=1):
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + n

    def fail(self, app, text):
        with self.lock:
            self.wrong[app] = self.wrong.get(app, 0) + 1
            if self.kept < 400:
                self.kept += 1
                with open(self.out / "errors.log", "a", encoding="utf-8") as f:
                    f.write("%s %s: %s\n" % (time.strftime("%H:%M:%S"), app, str(text)[:500]))

    def minute(self):
        with self.lock:
            times, self.times = self.times, {}
            return times, dict(self.counts), dict(self.wrong)

    def wait(self, seconds):
        return self.stop.wait(seconds)


# ------------------------------------------------------------------------------------------ programs
class Live:
    """The living bytes of a running YumiScript program, read from outside.  The collector keeps its counters (rt/mem.yus: st_alloc, st_freed, st_peak_live, mem_boxes, mem_plain, st_peak_mapped,
    st_count, st_gcs) one after the other among the variables of the program; allocated less freed is what lives and what the next collection will take.  The lowest value of a while is what
    lives.  RSS says less: a visitor who sends a large body makes the heap larger once, and the pages stay with the program."""
    def __init__(self, pid):
        self.pid, self.file, self.at = pid, None, 0
        self.find()

    def find(self):
        self.at = 0
        try:
            self.file = self.file or open("/proc/%d/mem" % self.pid, "rb", 0)
            places = []
            for line in open("/proc/%d/maps" % self.pid):
                span, rights = line.split()[:2]
                if "w" in rights:
                    places.append(tuple(int(x, 16) for x in span.split("-")))
            for a, b in places:
                if b - a > 1 << 22:
                    continue
                try:
                    self.file.seek(a)
                    data = self.file.read(b - a)
                except OSError:
                    continue
                w = struct.unpack("<%dq" % (len(data) // 8), data[:len(data) // 8 * 8])
                for i in range(len(w) - 8):
                    # mem_boxes is an address: numbers that only look like the counters have none there
                    if self.counters(w[i:i + 8]) and any(x <= w[i + 3] < y for x, y in places):
                        self.at = a + 8 * i
                        return
        except OSError:
            pass

    @staticmethod
    def counters(w):
        # what lives cannot be more than was ever mapped, and the number of objects that were made is not astronomic
        return w[1] > 0 and 10000 < w[0] - w[1] <= w[5] and w[4] == 1 and 10000 < w[2] <= w[5] < 1 << 32 and 0 < w[7] < w[6] < w[0]

    def now(self):
        for _ in range(2):
            if self.at:
                try:
                    self.file.seek(self.at)
                    w = struct.unpack("<8q", self.file.read(64))
                except (OSError, struct.error):
                    return None
                if self.counters(w):
                    return w[0] - w[1]
            self.find()         # not found yet, or it was something else
        return None


class Program:
    def __init__(self, name, argv, cwd, env, out, ready=r"http://127\.0\.0\.1:(\d+)"):
        self.name = name
        self.log = out / (name + ".log")
        with open(self.log, "wb") as f:
            self.process = subprocess.Popen([str(a) for a in argv], cwd=cwd, env={"PATH": "/usr/bin:/bin", "HOME": str(out), "TMPDIR": str(out / "tmp"), **{k: str(v) for k, v in env.items()}},
                                            stdin=subprocess.DEVNULL, stdout=f, stderr=f, start_new_session=True)
        self.port, self.live = None, {}
        end = time.time() + 180
        while ready and time.time() < end:
            found = re.search(ready, self.log.read_text(encoding="utf-8", errors="replace"))
            if found:
                self.port = int(found[1]) if found.groups() else None
                return
            if self.process.poll() is not None:
                break
            time.sleep(0.1)
        if ready:
            raise SystemExit("%s did not start: %s" % (name, self.log.read_text(encoding="utf-8", errors="replace")[-800:]))

    def family(self):
        """the program and everything that it started"""
        parents = {}
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    parents.setdefault(int(Path("/proc", p, "stat").read_text().rsplit(")", 1)[1].split()[1]), []).append(int(p))
                except (OSError, IndexError):
                    pass
        out, work = [], [self.process.pid]
        while work:
            p = work.pop()
            out.append(p)
            work += parents.get(p, [])
        return out

    def look(self):
        """called often: the lowest number of living bytes of every process since the last sample"""
        for known in self.live.values():
            n = known[0].now()
            if n is not None and (known[1] is None or n < known[1]):
                known[1] = n

    def sample(self):
        rss, fds, threads, each = 0, 0, 0, []
        family = self.family()
        live = [k[1] for pid, k in self.live.items() if pid in family and k[1] is not None]
        # one that is no program in YumiScript, or has not collected yet, is looked at again once a minute
        self.live = {pid: [self.live[pid][0] if pid in self.live and self.live[pid][0].at else Live(pid), None] for pid in family}
        for p in self.family():
            try:
                status = Path("/proc/%d/status" % p).read_text()
                mine = int(re.search(r"VmRSS:\s+(\d+)", status)[1])
                fds += len(os.listdir("/proc/%d/fd" % p))
                threads += int(re.search(r"Threads:\s+(\d+)", status)[1])
                rss += mine
                each.append([re.search(r"Name:\s+(\S+)", status)[1], mine])
            except (OSError, TypeError):
                pass
        return {"alive": self.process.poll() is None, "rss": rss, "live": sum(live) if live else None, "fds": fds, "threads": threads, "each": each}

    def end(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(40)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()
                return "killed: it did not end within 40 s"
        return self.process.returncode


# ------------------------------------------------------------------------------------------ HTTP
class Client:
    """One visitor: a connection that is kept for reading, a new one for everything that changes something (so that nobody has to guess whether it arrived)."""

    def __init__(self, book, app, port):
        self.book, self.app, self.port = book, app, port
        self.kept = None
        self.cookies = {}
        self.headers = {}
        self.location = None

    def ask(self, method, path, expect=(200,), form=None, body=None, raw=None, kind=None):
        headers = dict(self.headers)
        data = raw
        if form is not None:
            data, kind = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
        if body is not None:
            data, kind = json.dumps(body, ensure_ascii=False).encode(), "application/json"
        if kind:
            headers["Content-Type"] = kind
        if self.cookies:
            headers["Cookie"] = "; ".join("%s=%s" % c for c in self.cookies.items())
        if method != "GET":
            headers["Origin"] = "http://127.0.0.1:%d" % self.port
        begin = time.perf_counter()
        for attempt in (1, 2):
            fresh = method != "GET" or self.kept is None
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60) if fresh else self.kept
            try:
                c.request(method, path, body=data, headers=headers)
                answer = c.getresponse()
                text = answer.read()
            except (OSError, http.client.HTTPException) as e:
                c.close()
                self.kept = None
                if not fresh and attempt == 1:
                    continue                                   # the server had closed the kept connection
                self.book.fail(self.app, "%s %s: %r" % (method, path, e))
                return None, b""
            break
        self.book.time(self.app, time.perf_counter() - begin)
        self.book.count(self.app)
        for line in answer.headers.get_all("Set-Cookie") or []:
            name, _, value = line.split(";")[0].partition("=")
            self.cookies[name] = value
        self.location = answer.headers.get("Location")
        if method != "GET" or answer.headers.get("Connection", "").lower() == "close":
            c.close()
            if method == "GET":
                self.kept = None
        else:
            self.kept = c
        if answer.status not in expect:
            self.book.fail(self.app, "%s %s: %d instead of %s, %s" % (method, path, answer.status, expect, text[:200].decode("utf-8", "replace")))
            return None, text
        return answer.status, text


def visitor(book, app, body):
    """runs body() until the end; what it throws is a mistake of the server or of this script, and both have to be seen"""
    def loop():
        while not book.stop.is_set():
            try:
                body()
            except Exception:
                book.fail(app, "client: " + traceback.format_exc()[-400:])
                book.wait(1)
    return loop


# ---- booking
class Booking:
    def __init__(self, book, port, telegram):
        self.book, self.port, self.telegram = book, port, telegram
        self.lock = threading.Lock()
        self.visits = {}               # code -> True when its guest is done with it (only then may another one cancel it)
        self.chats = iter(range(700000, 10 ** 9))

    def guest(self, n):
        rng = random.Random(n)

        def body():
            c = Client(self.book, "booking", self.port)
            c.ask("GET", "/")
            service = rng.choice(["cut", "beard", "colour"])
            _, page = c.ask("GET", "/book/" + service)
            free = re.findall(r"/book/%s/(\d{4}-\d\d-\d\d)/(\d\d:\d\d)" % service, page.decode())
            self.book.wait(rng.uniform(0.3, 2))
            if free and len(self.visits) < 60:
                day, at = rng.choice(free[:30] if rng.random() < 0.5 else free)
                c.ask("GET", "/book/%s/%s/%s" % (service, day, at), expect=(200, 409))
                if rng.random() < 0.15:
                    c.ask("POST", "/book/%s/%s/%s" % (service, day, at), expect=(422, 409), form={"guest": "", "phone": "нет"})
                status, _ = c.ask("POST", "/book/%s/%s/%s" % (service, day, at), expect=(302, 303, 409), form={"guest": words(rng, 1, 3)[:70], "phone": "+7 999 %07d" % rng.randint(0, 9999999)})
                if status in (302, 303):
                    code = c.location.rsplit("/", 1)[1]
                    with self.lock:
                        self.visits[code] = False
                    self.book.count("visits booked")
                    c.ask("GET", "/visit/" + code)
                    if rng.random() < 0.4:
                        chat = next(self.chats)
                        self.telegram.say(chat, "/start " + code)
                        if not self.telegram.heard(chat, 1, 60):
                            self.book.fail("booking bot", "no answer to /start " + code)
                    with self.lock:
                        self.visits[code] = True
            c.ask("GET", "/book/cut/2020-01-01/10:00", expect=(409,))
            with self.lock:
                code = rng.choice([c for c, settled in self.visits.items() if settled] or [None]) if len(self.visits) > 25 else None
                gone = self.visits.pop(code) if code else None
            if gone:
                c.ask("POST", "/visit/%s/cancel" % code)
                c.ask("GET", "/visit/" + code, expect=(404,))
                self.book.count("visits cancelled")
            self.book.wait(rng.uniform(0.5, 4))
        return body

    def owner(self):
        def body():
            c = Client(self.book, "booking", self.port)
            c.ask("GET", "/owner", expect=(302, 303))
            c.ask("POST", "/login", expect=(302, 303), form={"password": "пароль мастера"})
            for _ in range(30):
                _, page = c.ask("GET", "/owner")
                if "My visits" not in page.decode():
                    self.book.fail("booking", "the page of the owner is another one")
                if self.book.wait(10):
                    return
            c.ask("POST", "/logout", expect=(302, 303), form={})
        return body

    def check(self, db):
        rows = db.execute("SELECT code, day, start, minutes, chat, reminded FROM visits ORDER BY day, start").fetchall()
        said = []
        if {r[0] for r in rows} != set(self.visits):
            said.append("visits: %d in the database, %d in the ledger" % (len(rows), len(self.visits)))
        for a, b in zip(rows, rows[1:]):
            if a[1] == b[1] and b[2] < a[2] + a[3]:
                said.append("two visits at one time: %s and %s" % (a, b))
        for chat, texts in self.telegram.texts().items():
            if sum(t.startswith("Tomorrow:") for t in texts) > 1:
                said.append("reminded twice: %d" % chat)
        return said


# ---- api
class Api:
    def __init__(self, book, port):
        self.book, self.port = book, port
        self.users = {}

    def user(self, n):
        rng = random.Random(1000 + n)
        name = "user%d" % n
        mine = self.users[name] = {}
        c = Client(self.book, "api", self.port)
        state = {"n": 0}

        def body():
            if not c.headers:
                c.ask("POST", "/v1/users", expect=(201,), body={"username": name, "password": "длинный пароль " + name})
                _, text = c.ask("POST", "/v1/tokens", expect=(201,), body={"username": name, "password": "длинный пароль " + name})
                c.headers = {"Authorization": "Bearer " + json.loads(text)["token"]}
            x = rng.random()
            if x < 0.3 and len(mine) < 150 or not mine:
                state["n"] += 1
                title = words(rng)[:190]
                status, text = c.ask("POST", "/v1/bookmarks", expect=(201,), body={"url": "https://example.com/%s/%d" % (name, state["n"]), "title": title, "notes": words(rng, 0, 40), "tags": ["tea", "t%d" % rng.randint(0, 9)]})
                if status:
                    mine[json.loads(text)["id"]] = title
            elif x < 0.45:
                i = rng.choice(list(mine))
                if c.ask("DELETE", "/v1/bookmarks/%d" % i, expect=(204,))[0]:
                    del mine[i]
            elif x < 0.6:
                i, title = rng.choice(list(mine)), words(rng)[:190]
                if c.ask("PATCH", "/v1/bookmarks/%d" % i, body={"title": title})[0]:
                    mine[i] = title
            elif x < 0.75:
                i = rng.choice(list(mine))
                _, text = c.ask("GET", "/v1/bookmarks/%d" % i)
                if json.loads(text)["title"] != mine[i]:
                    self.book.fail("api", "bookmark %d has another title" % i)
            elif x < 0.95:
                c.ask("GET", "/v1/bookmarks?" + urllib.parse.urlencode({"q": rng.choice(["", "чай", "ёлка", "100%"]), "limit": 20, "offset": rng.randint(0, 40)}))
                c.ask("GET", "/v1/tags")
            else:
                c.ask("POST", "/v1/bookmarks", expect=(422,), body={"url": "x", "title": ""})
                Client(self.book, "api", self.port).ask("GET", "/v1/me", expect=(401,))
                c.ask("GET", "/openapi.json")
            self.book.wait(rng.uniform(0.2, 1.8))
        return body

    def check(self, db):
        have = {}
        for name, i, title in db.execute("SELECT username, b.id, title FROM bookmarks b JOIN users u ON u.id = b.user_id"):
            have.setdefault(name, {})[i] = title
        return ["bookmarks of %s: the database and the ledger differ" % name for name, mine in self.users.items() if have.get(name, {}) != mine]


# ---- chat
class Chat:
    def __init__(self, book, port):
        self.book, self.port = book, port
        self.sent = {}

    def person(self, n):
        rng = random.Random(2000 + n)
        room, nick = "room%d" % (n % 8), "гость%d" % n
        self.sent[nick] = 0
        state = {"last": -1, "n": 0, "waiting": None}

        def frame(s, text, op=1):
            data, mask = text.encode(), os.urandom(4)
            head = bytes([0x80 | op]) + (bytes([0x80 | len(data)]) if len(data) < 126 else bytes([0x80 | 126]) + struct.pack(">H", len(data)))
            s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

        def body():
            query = {"nick": nick}
            if state["last"] >= 0:
                query["after"] = state["last"]
            begin = time.perf_counter()
            s = socket.create_connection(("127.0.0.1", self.port), timeout=30)
            try:
                s.sendall(("GET /ws/%s?%s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: %s\r\n\r\n"
                           % (room, urllib.parse.urlencode(query), self.port, base64.b64encode(os.urandom(16)).decode())).encode())
                f = s.makefile("rb")
                if b" 101 " not in f.readline():
                    return self.book.fail("chat", "no WebSocket")
                while f.readline() not in (b"\r\n", b""):
                    pass
                buffered = b""
                leave = time.time() + rng.uniform(30, 600)
                next_message = time.time() + rng.uniform(0, 4)
                next_ping = time.time() + 20
                sent_at = 0
                if state["waiting"]:                       # the answer was lost with the connection: the same cid again
                    frame(s, json.dumps(state["waiting"]))
                    sent_at = time.perf_counter()
                s.settimeout(0.5)
                f = None
                while not self.book.stop.is_set():
                    now = time.time()
                    if now > leave and not state["waiting"]:
                        if rng.random() < 0.6:             # without a word
                            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                        else:
                            frame(s, "\x03\xe8", 8)
                        self.book.count("chat left")
                        return self.book.wait(rng.uniform(0.1, 3))
                    if now > next_message and not state["waiting"]:
                        state["n"] += 1
                        state["waiting"] = {"t": "msg", "text": words(rng, 1, 30), "cid": "c%d-%d" % (n, state["n"])}
                        frame(s, json.dumps(state["waiting"], ensure_ascii=False))
                        sent_at = time.perf_counter()
                        next_message = now + rng.uniform(2, 7)
                    if now > next_ping:
                        frame(s, '{"t":"ping"}')
                        next_ping = now + 20
                    if state["waiting"] and sent_at and time.perf_counter() - sent_at > 30:
                        self.book.fail("chat", "%s: a message without an answer for 30 s" % nick)
                        return None
                    try:
                        piece = s.recv(65536)
                    except TimeoutError:
                        continue
                    if not piece:
                        return None                         # closed by the server: "nickname taken" while it does not know yet that the old connection is gone
                    buffered += piece
                    while len(buffered) >= 2:
                        size, at = buffered[1] & 127, 2
                        if size == 126:
                            if len(buffered) < 4:
                                break
                            size, at = struct.unpack(">H", buffered[2:4])[0], 4
                        elif size == 127:
                            if len(buffered) < 10:
                                break
                            size, at = struct.unpack(">Q", buffered[2:10])[0], 10
                        if len(buffered) < at + size:
                            break
                        op, data, buffered = buffered[0] & 15, buffered[at:at + size], buffered[at + size:]
                        if op == 9:
                            frame(s, data.decode("latin-1"), 10)
                        if op == 8:
                            code = struct.unpack(">H", data[:2])[0] if len(data) > 1 else 0
                            if code != 4001:
                                self.book.fail("chat", "closed with %d" % code)
                            self.book.count("chat nickname still taken")
                            return self.book.wait(1)
                        if op != 1:
                            continue
                        m = json.loads(data)
                        if m["t"] == "hello":
                            self.book.time("chat", time.perf_counter() - begin)
                        if m["t"] == "error" and m["code"] == "nick_taken":    # the connection before this one was cut without a word: the server learns it a little later
                            self.book.count("chat nickname still taken")
                        elif m["t"] == "error":
                            self.book.fail("chat", m)
                        for one in m["messages"] if m["t"] == "replay" else [m] if m["t"] == "msg" else []:
                            state["last"] = max(state["last"], one["id"])
                            if state["waiting"] and one["cid"] == state["waiting"]["cid"] and one["nick"] == nick:
                                if one["text"] != state["waiting"]["text"]:
                                    self.book.fail("chat", "another text came back: %r" % one["text"])
                                state["waiting"] = None
                                self.sent[nick] += 1
                                self.book.count("chat")
                                if m["t"] == "msg" and sent_at:
                                    self.book.time("chat", time.perf_counter() - sent_at)
            finally:
                s.close()
        return body

    def check(self, db):
        have = dict(db.execute("SELECT nick, COUNT(*) FROM messages GROUP BY nick"))
        # a message that was on its way when the run ended may be stored without having been counted
        wrong = {k: (have.get(k, 0), n) for k, n in self.sent.items() if have.get(k, 0) - n not in (0, 1)}
        return ["messages (stored, answered): %s" % wrong] if wrong else []


# ---- the site in four processes
class Site:
    def __init__(self, book, port):
        self.book, self.port = book, port
        self.lock = threading.Lock()
        self.notes, self.files = {}, {}

    def person(self, n):
        rng = random.Random(3000 + n)
        c = Client(self.book, "site", self.port)
        state = {"visits": 0}

        def body():
            x = rng.random()
            if x < 0.35:
                c.ask("GET", "/")
            elif x < 0.5:
                author, text = words(rng, 1, 2), words(rng, 1, 60)
                status, answer = c.ask("POST", "/notes", expect=(201,), form={"author": author, "text": text})
                if status:
                    with self.lock:
                        self.notes[json.loads(answer)["id"]] = hashlib.md5((author + "\0" + text).encode()).digest()
            elif x < 0.62 and self.notes:
                with self.lock:
                    i = rng.choice(list(self.notes)) if len(self.notes) < 2000 else rng.randint(min(self.notes), max(self.notes))
                    wanted = self.notes.get(i)
                if wanted:
                    _, answer = c.ask("GET", "/notes/%d" % i)
                    got = json.loads(answer)
                    if hashlib.md5((got["author"] + "\0" + got["text"]).encode()).digest() != wanted:
                        self.book.fail("site", "note %d has another text" % i)
            elif x < 0.72:
                state["visits"] += 1
                _, answer = c.ask("GET", "/visits")
                if json.loads(answer)["n"] != state["visits"]:
                    self.book.fail("site", "session: %s instead of %d" % (answer[:60], state["visits"]))
                    state["visits"] = json.loads(answer)["n"]
            elif x < 0.8:
                data = os.urandom(rng.choice([0, 10, 3000, 70000, 900000]))
                raw = b"--xYz\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\xd1\x84\xd0\xb0\xd0\xb9\xd0\xbb.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n" + data + b"\r\n--xYz--\r\n"
                status, answer = c.ask("POST", "/upload", expect=(201,), raw=raw, kind="multipart/form-data; boundary=xYz")
                if status:
                    got = json.loads(answer)
                    if got["sum"] != hashlib.sha256(data).hexdigest():
                        self.book.fail("site", "a file arrived changed")
                    with self.lock:
                        self.files[got["name"]] = got["sum"]
            elif x < 0.88 and self.files:
                with self.lock:
                    name = rng.choice(list(self.files))
                    wanted = self.files.pop(name) if len(self.files) > 60 else self.files[name]
                    gone = name not in self.files
                if gone:
                    c.ask("POST", "/forget/" + name, form={})
                else:
                    status, data = c.ask("GET", "/kept/" + name, expect=(200, 404))
                    with self.lock:
                        still = name in self.files
                    if still and (status != 200 or hashlib.sha256(data).hexdigest() != wanted):
                        self.book.fail("site", "file %s: %s" % (name, status))
            elif x < 0.97:
                kind = rng.choice(["text", "place", "own", "finally", "thread", "answer", "other"])
                c.ask("GET", "/boom/" + kind, expect=(418,) if kind == "other" else (500,))
            elif x < 0.99:
                c.ask("POST", "/half", expect=(500,), form={})
            else:
                c.ask("GET", "/big")
            self.book.wait(rng.uniform(0.1, 1.2))
        return body

    def check(self, db, folder):
        said = []
        have = {i: hashlib.md5((a + "\0" + t).encode()).digest() for i, a, t in db.execute("SELECT id, author, text FROM notes")}
        if have != self.notes:
            said.append("notes: %d in the database, %d in the ledger, %d different" % (len(have), len(self.notes), len(set(have.items()) ^ set(self.notes.items()))))
        kept = dict(db.execute("SELECT name, sum FROM kept"))
        if kept != self.files:
            said.append("files: %d in the database, %d in the ledger" % (len(kept), len(self.files)))
        disk = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.iterdir()}
        if disk != kept:
            said.append("files: %d in the folder, %d in the database" % (len(disk), len(kept)))
        return said


# ---- a stand-in of Telegram: getUpdates that waits, sendMessage, and "yes" to the rest
class Telegram(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, rng):
        super().__init__(("127.0.0.1", 0), Answer)
        self.cond = threading.Condition()
        self.updates, self.next, self.sent, self.rng, self.message = [], 1, {}, rng, 1
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server_address[1]

    def handle_error(self, request, client_address):
        pass

    def say(self, chat, text):
        with self.cond:
            who = {"id": chat, "is_bot": False, "first_name": "Гость", "language_code": "ru"}
            self.updates.append({"update_id": self.next, "message": {"message_id": self.next, "date": int(time.time()), "chat": {"id": chat, "type": "private"}, "from": who, "text": text}})
            self.next += 1
            self.cond.notify_all()

    def heard(self, chat, more_than_before, seconds):
        """waits until the bot has written that many messages to the chat"""
        end = time.monotonic() + seconds
        with self.cond:
            while len(self.sent.get(chat, [])) < more_than_before:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(left)
        return True

    def forget(self, chat):
        with self.cond:
            self.sent.pop(chat, None)

    def texts(self):
        with self.cond:
            return {k: list(v) for k, v in self.sent.items()}


class Answer(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def reply(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        me, method = self.server, self.path.rsplit("/", 1)[1].split("?")[0]
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        data = json.loads(raw) if raw.startswith("{") else dict(urllib.parse.parse_qsl(raw))
        if method == "getUpdates":
            if me.rng.random() < 0.004:
                return self.reply(500, {"ok": False, "error_code": 500, "description": "Internal Server Error"})
            if me.rng.random() < 0.004:
                self.close_connection = True
                return self.connection.shutdown(socket.SHUT_RDWR)
            offset, end = int(data.get("offset") or 0), time.monotonic() + min(20, float(data.get("timeout") or 0))
            with me.cond:
                me.updates = [u for u in me.updates if u["update_id"] >= offset]
                while not me.updates and time.monotonic() < end:
                    me.cond.wait(max(0.01, end - time.monotonic()))
                return self.reply(200, {"ok": True, "result": me.updates[:100]})
        if method == "getMe":
            return self.reply(200, {"ok": True, "result": {"id": 1, "is_bot": True, "first_name": "Бот", "username": "soak_bot"}})
        if method in ("sendMessage", "editMessageText"):
            if method == "sendMessage" and me.rng.random() < 0.005:
                return self.reply(429, {"ok": False, "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 1}})
            chat = int(data["chat_id"])
            with me.cond:
                me.sent.setdefault(chat, []).append(data["text"])
                me.message += 1
                me.cond.notify_all()
            return self.reply(200, {"ok": True, "result": {"message_id": me.message, "date": 1, "chat": {"id": chat, "type": "private"}, "text": data["text"]}})
        self.reply(200, {"ok": True, "result": True})

    do_GET = do_POST


class Bot:
    LIMIT = 400

    def __init__(self, book, telegram):
        self.book, self.telegram = book, telegram
        self.notes = {}

    def user(self, n):
        rng = random.Random(4000 + n)
        chat = 1000 + n
        self.notes[chat] = 0

        def body():
            text = rng.choice(["/start", "/notes", "/stats", "/ping", "/help", "/counter", "просто слова", "/неизвестно"] + ["/note"] * 5)
            if text == "/note":
                text = "/note " + words(rng, 1, 40)
            self.telegram.forget(chat)
            begin = time.perf_counter()
            self.telegram.say(chat, text)
            if not self.telegram.heard(chat, 1, 60):
                self.book.fail("bot", "no answer within 60 s to " + text[:60])
            else:
                self.book.time("bot", time.perf_counter() - begin)
                self.book.count("bot")
            if text.startswith("/note "):
                self.notes[chat] = min(self.LIMIT, self.notes[chat] + 1)
            self.book.wait(rng.uniform(3, 9))
        return body

    def check(self, db):
        have = dict(db.execute("SELECT user_id, COUNT(*) FROM notes GROUP BY user_id"))
        wrong = {k: (have.get(k, 0), n) for k, n in self.notes.items() if have.get(k, 0) != n}
        return ["notes of the bot (stored, sent): %s" % wrong] if wrong else []


# ---- rude visitors
def rude(book, ports, n):
    rng = random.Random(5000 + n)

    def body():
        port = rng.choice(ports)
        kind = rng.choice(["half", "slow", "reset", "garbage", "silent", "upload", "long", "reader", "gone"])
        book.count("rude " + kind)
        s = socket.create_connection(("127.0.0.1", port), timeout=20)
        s.settimeout(20)
        try:
            if kind == "half":
                s.sendall(b"POST /notes HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 500\r\nContent-Type: application/json\r\n\r\n{\"author\"")
                book.wait(rng.uniform(0, 3))
            elif kind == "slow":
                for b in b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Slow: " + b"a" * 30:
                    s.sendall(bytes([b]))
                    if book.wait(0.4):
                        break
            elif kind == "reset":
                s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % port)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            elif kind == "garbage":
                s.sendall(os.urandom(rng.randint(1, 3000)))
                s.recv(1000)
            elif kind == "silent":
                book.wait(rng.uniform(1, 40))
            elif kind == "upload":
                s.sendall(b"POST /upload HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: multipart/form-data; boundary=q\r\nContent-Length: 3000000\r\n\r\n--q\r\n" % port + b"x" * rng.randint(1000, 1500000))
            elif kind == "long":
                s.sendall(b"GET /" + b"a" * 200000 + b" HTTP/1.1\r\n\r\n")
                s.recv(1000)
            elif kind == "reader":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
                s.sendall(b"GET /big HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n\r\n" % port)
                for _ in range(60):
                    if not s.recv(30000) or book.wait(0.25):
                        break
            else:
                s.sendall(b"GET /big HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % port)
                s.recv(5000)
        except OSError:
            pass
        finally:
            s.close()
        book.wait(rng.uniform(0.2, 2))
    return body


# ------------------------------------------------------------------------------------------ a run
def build(compiler, source, out):
    done = subprocess.run([str(compiler), "build", str(source), "-o", str(out), "--profile=v3"], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("cannot build %s: %s" % (source, done.stdout + done.stderr))
    return out


def spin():
    begin = time.perf_counter()
    n = 0
    for i in range(200000):
        n += i * i
    return round((time.perf_counter() - begin) * 1000, 1)


def middle(times, share):
    return round(sorted(times)[min(len(times) - 1, int(len(times) * share))] * 1000, 2) if times else None


def sampling(out, seconds, programs, book, sizes):
    begin = time.time()
    k = 1
    with open(out / "samples.jsonl", "a") as f:
        while time.time() - begin < seconds:
            while time.time() < min(begin + seconds, begin + 60 * k) and not book.asked:
                time.sleep(0.5)
                for p in programs:
                    p.look()
            if book.asked:
                break
            k += 1
            times, counts, wrong = book.minute()
            row = {"minute": round((time.time() - begin) / 60, 2), "at": time.strftime("%Y-%m-%d %H:%M:%S"), "load": round(os.getloadavg()[0], 1), "spin": spin(), "counts": counts, "wrong": wrong,
                   "programs": {p.name: p.sample() for p in programs}, "ms": {a: [middle(t, 0.5), middle(t, 0.99), len(t)] for a, t in times.items()}, "data": sizes()}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            dead = [p.name for p in programs if p.process.poll() is not None]
            if dead:
                book.fail("run", "ended by themselves: %s" % dead)
                break


def run(a):
    tree, tools, out = Path(a.tree).resolve(), Path(a.tools).resolve(), Path(a.out)
    out.mkdir(parents=True)
    out = out.resolve()
    (out / "tmp").mkdir()
    (out / "files").mkdir()
    compiler = Path(a.compiler).resolve() if a.compiler else tools / "yumic"
    apps = tree / "examples" / "reference_apps"
    helpers = {"YUMI_HELPER_DIR": tools / "helpers"}
    for name, source in (("booking", "booking/src/main.yus"), ("password", "booking/src/password.yus"), ("booking_bot", "booking/src/bot.yus"), ("chat", "chat/src/main.yus"), ("api", "api/src/main.yus"), ("tgbot", "tgbot/src/main.yus")):
        build(compiler, apps / source, out / ("run_" + name))
    (out / "about.json").write_text(json.dumps({"compiler": hashlib.sha256(compiler.read_bytes()).hexdigest()[:16], "hours": a.hours, "began": time.strftime("%Y-%m-%d %H:%M:%S"), "machine": os.uname().release, "cores": sorted(os.sched_getaffinity(0))}))
    book = Book(out)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: setattr(book, "asked", True))  # not stop.set(): this thread may be inside the event's own lock
    with sqlite3.connect(out / "site.sqlite") as db:
        db.executescript("CREATE TABLE notes (id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT NOT NULL, text TEXT NOT NULL); CREATE TABLE kept (name TEXT PRIMARY KEY, size INTEGER NOT NULL, sum TEXT NOT NULL);")
    done = subprocess.run([str(out / "run_password")], cwd=apps / "booking", input="пароль мастера\n", capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "BOOKING_DB": str(out / "booking.sqlite"), **{k: str(v) for k, v in helpers.items()}})
    if "Saved" not in done.stdout:
        raise SystemExit("the password of the owner: " + done.stdout + done.stderr)
    tg, tg2 = Telegram(random.Random(1)), Telegram(random.Random(2))
    programs = []
    try:
        def start(*args, **more):
            programs.append(Program(*args, out, **more))
            return programs[-1]
        p_booking = start("booking", [out / "run_booking"], apps / "booking", {"BOOKING_DB": out / "booking.sqlite", "YUMI_PORT": 0, "BOOKING_BOT": "soak_bot", **helpers})
        start("booking_bot", [out / "run_booking_bot"], apps / "booking", {"BOOKING_DB": out / "booking.sqlite", "TELEGRAM_BOT_TOKEN": "1:soak", "TELEGRAM_API_URL": tg.url, **helpers}, ready=None)
        p_chat = start("chat", [out / "run_chat"], apps / "chat", {"CHAT_PORT": 0, "CHAT_DB": out / "chat.sqlite", "CHAT_KEEP": 1000000, **helpers})
        p_api = start("api", [out / "run_api"], apps / "api", {"DATA_DIR": out / "api", "YUMI_PORT": 0, "RATE_LIMIT": 1000000, "AUTH_LIMIT": 1000000, "PASSWORD_ITERATIONS": 100000, **helpers})
        start("bot", [out / "run_tgbot", "--mode", "polling", "--db", out / "bot.sqlite"], apps / "tgbot", {"TELEGRAM_BOT_TOKEN": "2:soak", "TELEGRAM_API_URL": tg2.url, "BOT_MAX_NOTES": Bot.LIMIT, **helpers}, ready="READY")
        p_site = start("site", [tools / "yumiscript", "run", "--workers", "4", PROGRAMS / "soak_site.yus"], out, {"SOAK_DB": out / "site.sqlite", "SOAK_FILES": out / "files", **helpers})
        booking, api, chat, site, bot = Booking(book, p_booking.port, tg), Api(book, p_api.port), Chat(book, p_chat.port), Site(book, p_site.port), Bot(book, tg2)
        bodies = [("booking", booking.guest(n)) for n in range(8)] + [("booking", booking.owner())] + [("api", api.user(n)) for n in range(15)] + [("chat", chat.person(n)) for n in range(40)]
        bodies += [("site", site.person(n)) for n in range(20)] + [("bot", bot.user(n)) for n in range(25)] + [("rude", rude(book, [p_booking.port, p_chat.port, p_api.port, p_site.port, p_site.port], n)) for n in range(6)]
        threading.stack_size(1 << 20)
        crowd = [threading.Thread(target=visitor(book, app, body), daemon=True) for app, body in bodies]
        for t in crowd:
            t.start()
        print("running for %s hours: %s" % (a.hours, ", ".join("%s %s" % (p.name, p.port or "") for p in programs)), flush=True)
        sampling(out, a.hours * 3600, programs, book, lambda: {f.name: f.stat().st_size // 1024 for f in [*out.glob("*.sqlite*"), *out.glob("*.log"), *(out / "api").glob("*")] if f.is_file()})
        book.stop.set()
        for t in crowd:
            t.join(90)
        time.sleep(3)
        after = {p.name: p.sample() for p in programs}
        ends = {p.name: p.end() for p in reversed(programs)}
    finally:
        for p in programs:
            if p.process.poll() is None:
                os.killpg(p.process.pid, signal.SIGKILL)
    said = []
    for name, file, check in (("booking", out / "booking.sqlite", booking.check), ("api", next((out / "api").glob("*.*[!lm]")), api.check), ("chat", out / "chat.sqlite", chat.check), ("bot", out / "bot.sqlite", bot.check),
                              ("site", out / "site.sqlite", lambda db: site.check(db, out / "files"))):
        with sqlite3.connect(file) as db:
            whole = db.execute("PRAGMA integrity_check").fetchall()
            if whole != [("ok",)]:
                said.append("%s: the database is damaged: %s" % (name, whole[:3]))
            said += ["%s: %s" % (name, x) for x in check(db)]
    (out / "end.json").write_text(json.dumps({"after": after, "ends": ends, "ledger": said, "wrong": book.minute()[2]}, ensure_ascii=False))
    return judge(out)


def churn(a):
    tools, out = Path(a.tools).resolve(), Path(a.out)
    out.mkdir(parents=True)
    out = out.resolve()
    (out / "tmp").mkdir()
    compiler = Path(a.compiler).resolve() if a.compiler else tools / "yumic"
    build(compiler, PROGRAMS / "soak_churn.yus", out / "churn")
    book = Book(out)
    p = Program("churn", [out / "churn", a.hours * 3600 + 30, *a.kind], out, {}, out, ready=None)
    sampling(out, a.hours * 3600, [p], book, dict)
    try:
        p.process.wait(120)
    except subprocess.TimeoutExpired:
        os.killpg(p.process.pid, signal.SIGKILL)
    last = p.log.read_text().splitlines()[-1:]
    (out / "end.json").write_text(json.dumps({"after": {}, "ends": {"churn": p.process.returncode}, "ledger": [] if last and last[0].startswith("done") else ["it did not come to its end: %s" % last], "wrong": book.minute()[2]}))
    return judge(out)


# ------------------------------------------------------------------------------------------ the verdict
def judge(out):
    rows = [json.loads(x) for x in (out / "samples.jsonl").read_text().splitlines()]
    end = json.loads((out / "end.json").read_text()) if (out / "end.json").exists() else None
    bad = list(end["ledger"]) if end else ["the run has not come to its end"]
    total = rows[-1]["minute"]
    part = total / 8
    early = [r for r in rows if part < r["minute"] <= 2 * part] or rows[:1]
    late = [r for r in rows if r["minute"] > total - part] or rows[-1:]
    lines = ["%.2f hours, %d samples, %s" % (total / 60, len(rows), (out / "about.json").read_text() if (out / "about.json").exists() else ""), "",
             "%-12s %26s %26s %17s %11s" % ("program", "living MiB: early, late", "memory MiB: early, late", "most", "files"), ]
    for name in rows[-1]["programs"]:
        mem = [statistics.median(r["programs"][name]["rss"] for r in part_) / 1024 for part_ in (early, late)]
        fds = [statistics.median(r["programs"][name]["fds"] for r in part_) for part_ in (early, late)]
        most = max(r["programs"][name]["rss"] for r in rows) / 1024
        lows = [[r["programs"][name]["live"] for r in part_ if r["programs"][name].get("live")] for part_ in (early, late)]
        live = [min(x) / 1048576 for x in lows] if all(lows) else None
        lines.append("%-12s %12s %13s %12.1f %13.1f %17.1f %5d %5d   threads %d" % (name, *(["%.1f" % x for x in live] if live else ["-", "-"]), mem[0], mem[1], most, fds[0], fds[1],
                                                                              rows[-1]["programs"][name]["threads"]))
        what, seen = ("living bytes", live) if live else ("memory (the living bytes could not be read)", mem)
        if seen[1] > seen[0] * 1.1 and seen[1] > seen[0] + 4:
            bad.append("%s: %s grew from %.1f to %.1f MiB" % (name, what, *seen))
        if fds[1] > fds[0] + 8:
            bad.append("%s: open files grew from %d to %d" % (name, *fds))
        if not all(r["programs"][name]["alive"] for r in rows):
            bad.append("%s ended by itself" % name)
        if end and end["ends"].get(name) != 0:
            bad.append("%s: ended with %s" % (name, end["ends"].get(name)))
    lines += ["", "%-12s %33s %33s %10s" % ("answers, ms", "median: early, late", "99 %: early, late", "number")]
    for name in sorted({n for r in rows for n in r["ms"]}):
        def of(part_, k):
            return statistics.median([r["ms"][name][k] for r in part_ if name in r["ms"]] or [0])
        a, b = of(early, 0), of(late, 0)
        lines.append("%-12s %16.1f %16.1f %16.1f %16.1f %10d" % (name, a, b, of(early, 1), of(late, 1), sum(r["ms"][name][2] for r in rows if name in r["ms"])))
        if b > a * 1.5 and b > a + 3:
            bad.append("%s: the median answer went from %.1f to %.1f ms" % (name, a, b))
    lines += ["", "the machine (spin, ms): early %.1f, late %.1f; load %.1f, %.1f" % tuple(statistics.median(r[k] for r in p) for k in ("spin", "load") for p in (early, late)),
              "counts: " + json.dumps(rows[-1]["counts"], ensure_ascii=False), "data, KiB: " + json.dumps(rows[-1]["data"])]
    wrong = end["wrong"] if end else rows[-1]["wrong"]
    if wrong:
        bad.append("unexpected answers: %s (errors.log)" % wrong)
    lines += ["", "PASS" if not bad else "FAIL", *("  " + b for b in bad)]
    text = "\n".join(lines)
    (out / "report.txt").write_text(text + "\n", encoding="utf-8")
    print(text, flush=True)
    return 1 if bad else 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["run", "churn", "judge"])
    p.add_argument("out")
    p.add_argument("--hours", type=float, default=None)
    p.add_argument("--tree", default=HERE.parents[1])
    p.add_argument("--compiler")
    p.add_argument("--tools", default=os.environ.get("YUMI_TOOLS", "."))
    p.add_argument("--kind", nargs="*", default=[])
    a = p.parse_args()
    if a.what == "judge":
        return judge(Path(a.out))
    if a.hours is None:
        a.hours = 8 if a.what == "run" else 1
    if shutil.which("sqlite3") is None:
        raise SystemExit("needs the program sqlite3, as the databases of YumiScript do")
    return run(a) if a.what == "run" else churn(a)


if __name__ == "__main__":
    sys.exit(main())

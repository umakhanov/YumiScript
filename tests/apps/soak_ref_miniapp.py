#!/usr/bin/env python3
"""Soak test of the Mini App: a mixed load for N minutes against the native program.

    python3 tests/apps/soak_ref_miniapp.py --binary ./miniapp [--minutes 10] [--users 30]

Python plays Telegram: it makes initData the way the documentation says (HMAC-SHA256 with a made-up bot token), no network.  The program runs with --api-rate raised, because every
virtual user comes from 127.0.0.1 and would meet the per-address limit of the default setting (that limit is tested in the protocol tests).
Load: `--users` virtual users, each in a loop: sign in with fresh initData, add 3 tasks, finish them (the reward is paid once and its total is checked against the server's
points), finish them again (nothing more is paid), delete them, claim the daily bonus (paid on the first cycle only: 200 once, then 409), read /api/me, sign out, check that the
revoked token is refused.  Other workers send forged initData (wrong hash, wrong bot, expired, garbage: always 401), calls without a token, bad task bodies (422), unknown ids
(404), and read the page, /health and /metrics.  Reported: operations, errors, memory (VmRSS) and descriptors over time.  Exit code 0 only without errors.
Needs only the standard library."""
import hashlib
import hmac
import http.client
import json
import os
import random
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))             # tests/apps (soak_ref_common)
import soak_ref_common as C  # noqa: E402

TOKEN = "424242:SIMULATOR_TOKEN_NOT_REAL_abc123"
OTHER = "515151:ANOTHER_FAKE_TOKEN_NOT_REAL_xyz789"
SECRET = "session-secret-not-real-0123456789"
REWARD = 10
BONUS = 5


def init_data(token, user, age=0, tamper=False):
    fields = {"auth_date": str(int(time.time()) - age), "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False)}
    check = "\n".join("%s=%s" % (k, fields[k]) for k in sorted(fields))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        fields["hash"] = fields["hash"][:-1] + ("0" if fields["hash"][-1] != "0" else "1")
    return urllib.parse.urlencode(fields)


class Client:
    """One keep-alive HTTP connection to the program (reopened when the server closes it)."""

    def __init__(self, port):
        self.port = port
        self.conn = None

    def call(self, method, path, body=None, auth=None):
        headers = {}
        data = None
        if auth:
            headers["Authorization"] = auth
        if body is not None:
            data = body if isinstance(body, (bytes, str)) else json.dumps(body)
            headers["Content-Type"] = "application/json"
        for attempt in (0, 1):
            if self.conn is None:
                self.conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
            try:
                self.conn.request(method, path, body=data, headers=headers)
                r = self.conn.getresponse()
                raw = r.read()
                break
            except (http.client.HTTPException, OSError):
                self.conn.close()
                self.conn = None
                if attempt:
                    raise
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = raw
        return r.status, parsed


def expect(got, want, what):
    if got != want:
        raise RuntimeError("%s: wanted %r, got %r" % (what, want, got))


def virtual_user(port, uid):
    state = {"points": 0, "bonus_taken": False}
    user = {"id": uid, "first_name": "Soak %d" % uid, "username": "soak%d" % uid}

    def worker(stop, stats):
        c = Client(port)
        status, d = c.call("POST", "/api/session", auth="tma " + init_data(TOKEN, user))
        expect(status, 200, "sign-in")
        auth = "Bearer " + d["token"]
        ids = []
        for i in range(3):
            status, d = c.call("POST", "/api/tasks", {"title": "soak %d #%d" % (uid, random.randint(0, 10 ** 6))}, auth)
            expect(status, 201, "add")
            ids.append(d["task"]["id"])
        for tid in ids:
            status, d = c.call("POST", "/api/tasks/%d/toggle" % tid, None, auth)
            expect((status, d["awarded"]), (200, REWARD), "first finish")
            state["points"] += REWARD
        for tid in ids:
            c.call("POST", "/api/tasks/%d/toggle" % tid, None, auth)                  # reopen
            status, d = c.call("POST", "/api/tasks/%d/toggle" % tid, None, auth)      # finish again: no reward
            expect((status, d["awarded"]), (200, 0), "second finish")
        for tid in ids:
            expect(c.call("DELETE", "/api/tasks/%d" % tid, None, auth)[0], 200, "delete")
        status, d = c.call("POST", "/api/bonus", None, auth)
        if state["bonus_taken"]:
            expect(status, 409, "second bonus")
        else:
            expect((status, d["awarded"]), (200, BONUS), "first bonus")
            state["bonus_taken"] = True
            state["points"] += BONUS
        status, d = c.call("GET", "/api/me", None, auth)
        expect((status, d["points"]), (200, state["points"]), "points")
        status, d = c.call("GET", "/api/tasks", None, auth)
        expect((status, d["tasks"]), (200, []), "list")
        expect(c.call("POST", "/api/logout", None, auth)[0], 200, "logout")
        expect(c.call("GET", "/api/me", None, auth)[0], 401, "revoked token")
        stats.ok("cycles")
        stats.ok("requests", 17 + 3 * 2)
        stop.wait(random.uniform(.05, .4))
    return worker


def hostile(port, k):
    def worker(stop, stats):
        c = Client(port)
        user = {"id": 900000 + k, "first_name": "Evil"}
        cases = [("POST", "/api/session", "tma " + init_data(TOKEN, user, tamper=True), 401, "invalid"),
                 ("POST", "/api/session", "tma " + init_data(OTHER, user), 401, "invalid"),
                 ("POST", "/api/session", "tma " + init_data(TOKEN, user, age=10 * 86400), 401, "expired"),
                 ("POST", "/api/session", "tma garbage=1&hash=00", 401, "invalid"),
                 ("POST", "/api/session", None, 401, "missing"),
                 ("GET", "/api/me", None, 401, "unauthorized"),
                 ("GET", "/api/tasks", "Bearer abc.def", 401, "unauthorized")]
        for method, path, auth, want, code in cases:
            status, d = c.call(method, path, None, auth)
            expect((status, d.get("error") if isinstance(d, dict) else d), (want, code), "%s %s" % (method, path))
            stats.ok("refused")
        # a valid user with bad requests
        good = init_data(TOKEN, {"id": 900500 + k, "first_name": "Odd"})
        status, d = c.call("POST", "/api/session", auth="tma " + good)
        expect(status, 200, "odd sign-in")
        auth = "Bearer " + d["token"]
        for body in ({}, {"title": ""}, {"title": 5}, {"title": "x" * 101}, "not json"):
            status = c.call("POST", "/api/tasks", body, auth)[0]
            if status not in ((400, 415, 422) if body == "not json" else (422,)):
                raise RuntimeError("bad task body %r: status %r" % (body, status))
        for path in ("/api/tasks/999999/toggle", "/api/tasks/abc/toggle", "/api/tasks/0/toggle"):
            expect(c.call("POST", path, None, auth)[0], 404, path)
        stats.ok("bad_requests")
        stop.wait(random.uniform(.2, .8))
    return worker


def reader(port):
    paths = ["/", "/health", "/metrics"]

    def worker(stop, stats):
        c = Client(port)
        for _ in range(20):
            p = random.choice(paths)
            status, body = c.call("GET", p)
            expect(status, 200, p)
            stats.ok("reads")
            if stop.wait(random.uniform(.05, .2)):
                return
    return worker


def main():
    def extra(ap):
        ap.add_argument("--users", type=int, default=30)
    a = C.parse_args(__doc__, extra)
    workdir = a.workdir or tempfile.mkdtemp(prefix="miniapp_soak_")
    env = {"TELEGRAM_BOT_TOKEN": TOKEN, "MINIAPP_SESSION_SECRET": SECRET}
    prog = C.Program(a.binary, ["--port", 0, "--db", os.path.join(workdir, "app.db"), "--api-rate", 1000000, "--max-open", 50], env)
    port = prog.port
    stats = C.Stats()
    workers = [("user%d" % i, virtual_user(port, 100000 + i)) for i in range(a.users)]
    workers += [("hostile%d" % k, hostile(port, k)) for k in range(2)] + [("reader%d" % k, reader(port)) for k in range(2)]

    def server_view():
        status, m = Client(port).call("GET", "/metrics")
        return {"server_metrics": m}

    report, rc = C.soak(prog, stats, a.minutes * 60, a.sample, workers, secrets=(TOKEN, TOKEN.split(":")[1], SECRET), extra_check=server_view)
    C.finish(report, rc, a.json)


if __name__ == "__main__":
    main()

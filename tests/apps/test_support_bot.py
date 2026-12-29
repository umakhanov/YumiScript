"""End-to-end test of examples/apps/support_bot (ONE native ELF: Telegram webhook + SQLite users/tickets/payments + Mini App with initData check + signed session cookies +
admin pages from templates + payment-provider webhook with an HMAC check), driven over HTTP like real clients.

MOCKED here (nothing real is contacted): Telegram (tests/apps/fake_telegram.py, plain HTTP on 127.0.0.1, fake bot token), the Mini App's initData (signed by this file with the fake token,
the documented bot-token method), the payment provider (this file signs the notifications with a made-up shared secret).  Oracles: Python hmac/hashlib, sqlite3 reading the database file.
SKIPPED with a reason without gcc/go (the SQLite helper is built by A.helper_dir).  Run: python3 -m unittest discover -s tests/apps -p test_support_bot.py -v"""
import hashlib
import hmac
import http.client
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

import appsupport as A
from fake_telegram import FakeTelegram

APP = "examples/apps/support_bot/support_bot.yus"
TOKEN_SECRET = "tg-webhook-secret-1"
SESSION_SECRET = "session-secret-0123456789abcdef"
PAY_SECRET = "payment-secret-0123456789abcdef"
ADMIN_PASSWORD = "correct horse battery"


def record(password, iters=20):
    salt = hashlib.sha256(b"salt" + password.encode()).digest()[:16]
    return "pbkdf2-sha256$%d$%s$%s" % (iters, salt.hex(), hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iters).hex())


def init_data(token, user, auth_date=None, extra=None):
    f = {"auth_date": str(int(auth_date if auth_date is not None else time.time())), "query_id": "AAHdF6IQAAAAAN0XohDhrOrc", "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False)}
    f.update(extra or {})
    dcs = "\n".join("%s=%s" % (k, f[k]) for k in sorted(f))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    f["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return "&".join("%s=%s" % (urllib.parse.quote(k, safe=""), urllib.parse.quote(v, safe="")) for k, v in f.items())


class Client:
    """A tiny HTTP client with a cookie jar (a browser would do the same)."""

    def __init__(self, port):
        self.port = port
        self.cookies = {}

    def call(self, method, path, body=None, headers=None, follow=False):
        h = dict(headers or {})
        if self.cookies:
            h["Cookie"] = "; ".join("%s=%s" % kv for kv in self.cookies.items())
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
            for sc in r.headers.get_all("Set-Cookie") or []:
                nv = sc.split(";")[0]
                k, v = nv.split("=", 1)
                if "Max-Age=0" in sc:
                    self.cookies.pop(k, None)
                else:
                    self.cookies[k] = v
            return r.status, dict(r.headers), data
        finally:
            c.close()

    def json(self, method, path, body=None, headers=None):
        st, h, d = self.call(method, path, body, headers)
        try:
            return st, json.loads(d)
        except ValueError:
            return st, d.decode(errors="replace")


class SupportCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helpers = A.helper_dir()
        cls.elf = A.build(APP)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="support_"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.fake = FakeTelegram()
        self.addCleanup(self.fake.close)
        self.db = self.tmp / "support.db"
        self.start()

    def start(self, extra=(), admin_iters=20):
        args = ["--db", self.db, "--token", self.fake.token, "--session-secret", SESSION_SECRET, "--tg-secret", TOKEN_SECRET, "--payment-secret", PAY_SECRET, *extra,
                "--admin", "root=" + record(ADMIN_PASSWORD, admin_iters), "--api", self.fake.base, "--port", 0, "--insecure-cookie", "--price", 500, "--days", 30]
        self.proc = subprocess.Popen(A.delayed([str(self.elf), *map(str, args)]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(self.helpers)})
        self.out = []
        self.port = None
        ready = threading.Event()

        def pump():
            for line in self.proc.stdout:
                line = line.rstrip("\n")
                self.out.append(line)
                if line.startswith("PORT "):
                    self.port = int(line.split()[1])
                if line == "READY":
                    ready.set()

        th = self.reader = threading.Thread(target=pump, daemon=True)         # self.out is complete only when this thread has ended
        th.start()
        self.addCleanup(lambda proc=self.proc, th=th: (proc.kill() if proc.poll() is None else None, proc.wait(), th.join(5), proc.stdout.close(), proc.stderr.close()))
        self.assertTrue(ready.wait(60), self.out)

    rate = 0        # PBKDF2 iterations per second of the program on this computer

    def turns(self, seconds):
        """The iterations with which one login takes about `seconds`.  Measured once, with a program of its own: a processor with SHA instructions does fifteen times as many as one without,
        and the tests below are about a login that LASTS, not about a number of iterations.  The program that runs must have been stopped."""
        if not SupportCase.rate:
            self.start(admin_iters=3000000)
            took = []
            for _ in range(5):          # the best of five: other work on the computer makes some of them slower
                t = time.time()
                self.assertEqual(Client(self.port).call("POST", "/admin/login", form(username="root", password=ADMIN_PASSWORD), FORM)[0], 303)
                took.append(time.time() - t)
            SupportCase.rate = 3000000 / min(took)
            self.proc.terminate()
            self.proc.wait(10)
        return min(100000000, max(1000, int(seconds * SupportCase.rate)))

    def rows(self, sql, *params):
        c = sqlite3.connect(str(self.db), timeout=30)
        try:
            return c.execute(sql, params).fetchall()
        finally:
            c.close()

    def webhook(self, chat, text, name="Ann", uid=None):
        upd = {"update_id": uid or int(time.time() * 1000) % 10**9, "message": {"message_id": 1, "from": {"id": chat, "first_name": name}, "chat": {"id": chat, "type": "private"}, "date": int(time.time()), "text": text}}
        return Client(self.port).json("POST", "/tg/webhook", json.dumps(upd).encode(), {"X-Telegram-Bot-Api-Secret-Token": TOKEN_SECRET, "Content-Type": "application/json"})

    def pay(self, pid, tg_id, amount, status="paid", ts=None, secret=PAY_SECRET, sig=None, currency="RUB"):
        body = json.dumps({"id": pid, "tg_id": tg_id, "amount": amount, "currency": currency, "status": status, "ts": int(ts if ts is not None else time.time())}).encode()
        s = sig if sig is not None else hmac.new(secret.encode(), body, "sha256").hexdigest()
        return Client(self.port).json("POST", "/pay/webhook", body, {"X-Signature": s, "Content-Type": "application/json"})

    def wait_for(self, fn, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            v = fn()
            if v:
                return v
            time.sleep(0.05)
        self.fail("timed out waiting; output: %r" % self.out[-5:])

    def mini_login(self, uid=4242, name="Mini é"):
        c = Client(self.port)
        st, d = c.json("POST", "/api/session", headers={"Authorization": "tma " + init_data(self.fake.token, {"id": uid, "first_name": name})})
        self.assertEqual(st, 200, d)
        return c, d["csrf"]

    def admin_login(self):
        c = Client(self.port)
        st, h, d = c.call("POST", "/admin/login", urllib.parse.urlencode({"username": "root", "password": ADMIN_PASSWORD}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual((st, h["Location"]), (303, "/admin"), d)
        return c


class TestTelegram(SupportCase):
    def test_start_status_and_tickets(self):
        self.assertEqual(self.webhook(11, "/start", "Zed")[0], 200)
        sent = self.fake.wait_sent(1)
        self.assertIn("Welcome", sent[0]["text"])
        self.assertEqual(self.rows("select tg_id, name, plan from users"), [(11, "Zed", "free")])
        self.webhook(11, "/status")
        self.assertIn("No active subscription", self.fake.wait_sent(2)[1]["text"])
        self.webhook(11, "my vpn is slow <script>alert(1)</script>")
        self.assertIn("Ticket #1", self.fake.wait_sent(3)[2]["text"])
        self.assertEqual(self.rows("select tg_id, text, status from tickets"), [(11, "my vpn is slow <script>alert(1)</script>", "open")])
        self.webhook(11, "/help")
        self.assertIn("/status", self.fake.wait_sent(4)[3]["text"])
        self.webhook(12, "/status")
        self.assertIn("not registered", self.fake.wait_sent(5)[4]["text"])

    def test_secret_token_and_garbage(self):
        c = Client(self.port)
        body = json.dumps({"update_id": 1, "message": {"chat": {"id": 1}, "text": "/start"}}).encode()
        for hdr in ({}, {"X-Telegram-Bot-Api-Secret-Token": "nope"}, {"X-Telegram-Bot-Api-Secret-Token": TOKEN_SECRET[:-1]}, {"X-Telegram-Bot-Api-Secret-Token": TOKEN_SECRET + "x"}):
            self.assertEqual(c.json("POST", "/tg/webhook", body, hdr)[0], 401)
        ok = {"X-Telegram-Bot-Api-Secret-Token": TOKEN_SECRET}
        for bad in (b"", b"nope", b"[]", b'{"update_id": "x"}'):
            self.assertEqual(c.json("POST", "/tg/webhook", bad, ok)[0], 400, bad)
        self.assertEqual(c.json("POST", "/tg/webhook", json.dumps({"update_id": 2, "edited_message": {}}).encode(), ok), (200, {}))
        self.assertEqual(c.json("POST", "/tg/webhook", json.dumps({"update_id": 3, "message": {"text": "x"}}).encode(), ok), (200, {}))
        self.assertEqual(self.rows("select count(*) from users"), [(0,)])
        self.assertEqual(self.fake.sent, [])

    def test_slow_bot_api_does_not_stall_anything(self):
        self.fake.delays["sendMessage"] = 1.5
        for i in range(20):
            self.webhook(100 + i, "/start")
        t0 = time.time()
        for i in range(20):
            self.assertEqual(Client(self.port).json("GET", "/health")[0], 200)
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(len(self.fake.wait_sent(20, timeout=30)), 20)


class TestMiniApp(SupportCase):
    def test_page_login_me_tickets_logout(self):
        c = Client(self.port)
        st, h, d = c.call("GET", "/app")
        self.assertEqual(st, 200)
        self.assertIn(b"telegram-web-app.js", d)
        c, csrf = self.mini_login(4242, "Mini <b>é</b>")
        self.assertTrue(set(c.cookies) == {"sid"})
        st, me = c.json("GET", "/api/me")
        self.assertEqual((st, me["name"], me["plan"], me["tickets"]), (200, "Mini <b>é</b>", "free", 0))
        self.webhook(4242, "first ticket")
        self.fake.wait_sent(1)
        self.assertEqual([t["text"] for t in c.json("GET", "/api/tickets")[1]["tickets"]], ["first ticket"])
        self.assertEqual(c.json("GET", "/api/me")[1]["tickets"], 1)
        # logout: CSRF required
        self.assertEqual(c.json("POST", "/api/logout")[0], 403)
        self.assertEqual(c.json("POST", "/api/logout", headers={"X-CSRF-Token": "0" * 64})[0], 403)
        st, _, _ = c.call("POST", "/api/logout", headers={"X-CSRF-Token": csrf})
        self.assertEqual(st, 200)
        self.assertEqual(c.cookies, {})
        self.assertEqual(c.json("GET", "/api/me")[0], 401)

    def test_bad_init_data_is_refused(self):
        tok = self.fake.token
        good = {"id": 5, "first_name": "A"}
        c = Client(self.port)
        cases = {
            "wrong token": init_data("1:other-token", good),
            "expired": init_data(tok, good, auth_date=time.time() - 10 * 86400),
            "future": init_data(tok, good, auth_date=time.time() + 3600),
            "tampered user": init_data(tok, good).replace("%22id%22%3A5", "%22id%22%3A6"),
            "no user": "auth_date=%d&hash=%s" % (int(time.time()), "0" * 64),
            "garbage": "garbage",
        }
        for name, data in cases.items():
            st, d = c.json("POST", "/api/session", headers={"Authorization": "tma " + data})
            self.assertEqual(st, 401, (name, d))
        self.assertEqual(c.json("POST", "/api/session")[0], 401)
        self.assertEqual(c.cookies, {})
        self.assertEqual(self.rows("select count(*) from users"), [(0,)])

    def test_forged_and_cross_kind_cookies(self):
        c, _ = self.mini_login()
        sid = c.cookies["sid"]
        body, mac = sid.split(".")
        other = Client(self.port)
        for forged in (sid + "x", body + ".00", "garbage", body + "." + mac[::-1]):
            other.cookies = {"sid": forged}
            self.assertEqual(other.json("GET", "/api/me")[0], 401, forged)
        # a user session is not an admin session and vice versa
        other.cookies = {"adm": sid}
        self.assertEqual(other.call("GET", "/admin")[0], 303)
        adm = self.admin_login()
        other.cookies = {"sid": adm.cookies["adm"]}
        self.assertEqual(other.json("GET", "/api/me")[0], 401)

    def test_session_survives_a_restart_of_the_service(self):
        c, _ = self.mini_login(777, "Persist")
        self.proc.terminate()
        self.proc.wait(10)
        self.start()
        c.port = self.port
        st, me = c.json("GET", "/api/me")
        self.assertEqual((st, me["name"]), (200, "Persist"))      # same secret, same database file


class TestAdmin(SupportCase):
    def test_login_page_flow_escaping_and_csrf(self):
        c = Client(self.port)
        self.assertEqual(c.call("GET", "/admin")[0:2][0], 303)
        st, h, d = c.call("GET", "/admin/login")
        self.assertEqual(st, 200)
        self.assertIn(b"<form", d)
        form = {"Content-Type": "application/x-www-form-urlencoded"}
        st, h, d = c.call("POST", "/admin/login", urllib.parse.urlencode({"username": "root", "password": "wrong"}).encode(), form)
        self.assertEqual(st, 401)
        self.assertNotIn("adm", c.cookies)
        st2, h2, d2 = c.call("POST", "/admin/login", urllib.parse.urlencode({"username": "nobody", "password": ADMIN_PASSWORD}).encode(), form)
        self.assertEqual((st2, d2.count(b"invalid credentials")), (401, 1))        # the same answer for an unknown user
        self.assertEqual(c.call("POST", "/admin/login", b"nonsense", form)[0], 400)
        # data
        self.webhook(31, "/start", "<img src=x onerror=alert(1)>")
        self.webhook(31, "<script>alert('x')</script> & more")
        self.fake.wait_sent(2)
        self.pay("p-admin-1", 31, 500)
        adm = self.admin_login()
        st, h, page = adm.call("GET", "/admin")
        self.assertEqual(st, 200)
        text = page.decode()
        self.assertNotIn("<script>alert", text)
        self.assertNotIn("<img src=x", text)
        self.assertIn("&lt;script&gt;alert", text)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", text)
        self.assertIn("p-admin-1", text)
        self.assertIn("pro", text)
        self.assertEqual(h["Cache-Control"], "no-store")
        # closing a ticket: CSRF
        import re
        csrf = re.search(r'name="csrf" value="([0-9a-f]{64})"', text).group(1)
        self.assertEqual(adm.call("POST", "/admin/ticket/close", urllib.parse.urlencode({"id": "1"}).encode(), form)[0], 403)
        self.assertEqual(adm.call("POST", "/admin/ticket/close", urllib.parse.urlencode({"id": "1", "csrf": "0" * 64}).encode(), form)[0], 403)
        self.assertEqual(adm.call("POST", "/admin/ticket/close", urllib.parse.urlencode({"id": "x", "csrf": csrf}).encode(), form)[0], 400)
        st, h, _ = adm.call("POST", "/admin/ticket/close", urllib.parse.urlencode({"id": "1", "csrf": csrf}).encode(), form)
        self.assertEqual((st, h["Location"]), (303, "/admin"))
        self.assertEqual(self.rows("select status from tickets"), [("closed",)])
        # a Mini App user's CSRF token does not work for the admin and the other way round
        st, h, _ = adm.call("POST", "/admin/logout", urllib.parse.urlencode({"csrf": csrf}).encode(), form)
        self.assertEqual(st, 303)
        self.assertNotIn("adm", adm.cookies)
        self.assertEqual(adm.call("GET", "/admin")[0], 303)

    def test_admin_without_a_cookie_cannot_post(self):
        c = Client(self.port)
        self.assertEqual(c.call("POST", "/admin/ticket/close", b"id=1&csrf=x", {"Content-Type": "application/x-www-form-urlencoded"})[0], 401)
        self.assertEqual(c.call("POST", "/admin/logout", b"csrf=x", {"Content-Type": "application/x-www-form-urlencoded"})[0], 401)

    def test_login_failure_limit(self):
        c = Client(self.port)
        form = {"Content-Type": "application/x-www-form-urlencoded"}
        for _ in range(5):
            self.assertEqual(c.call("POST", "/admin/login", urllib.parse.urlencode({"username": "root", "password": "bad"}).encode(), form)[0], 401)
        self.assertEqual(c.call("POST", "/admin/login", urllib.parse.urlencode({"username": "root", "password": ADMIN_PASSWORD}).encode(), form)[0], 429)


FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def form(**kw):
    return urllib.parse.urlencode(kw).encode()


class TestRevocation(SupportCase):
    """Sessions are signed cookies AND rows of the sessions table: the row decides."""

    def admin_csrf(self, adm):
        import re
        st, h, page = adm.call("GET", "/admin")
        self.assertEqual(st, 200)
        return re.search(r'name="csrf" value="([0-9a-f]{64})"', page.decode()).group(1), page.decode()

    def test_user_logout_kills_a_copied_cookie(self):
        c, csrf = self.mini_login(5001)
        stolen = Client(self.port)
        stolen.cookies = dict(c.cookies)
        self.assertEqual(stolen.json("GET", "/api/me")[0], 200)
        self.assertEqual(c.call("POST", "/api/logout", headers={"X-CSRF-Token": csrf})[0], 200)
        st, h, d = stolen.call("GET", "/api/me")
        self.assertEqual(st, 401, d)
        self.assertIn(b"revoked", d)
        self.assertEqual(self.rows("select kind, subject, revoked from sessions"), [("user", "5001", 1)])

    def test_admin_logout_kills_a_copied_cookie(self):
        adm = self.admin_login()
        stolen = Client(self.port)
        stolen.cookies = dict(adm.cookies)
        csrf, _ = self.admin_csrf(adm)
        self.assertEqual(stolen.call("GET", "/admin")[0], 200)
        self.assertEqual(adm.call("POST", "/admin/logout", form(csrf=csrf), FORM)[0], 303)
        st, h, _ = stolen.call("GET", "/admin")
        self.assertEqual((st, h["Location"]), (303, "/admin/login"))
        self.assertEqual(stolen.call("POST", "/admin/ticket/close", form(id="1", csrf=csrf), FORM)[0], 401)

    def test_admin_revokes_all_sessions_of_one_user_only(self):
        a1, _ = self.mini_login(6001)
        a2, _ = self.mini_login(6001)
        b, _ = self.mini_login(6002)
        adm = self.admin_login()
        csrf, page = self.admin_csrf(adm)
        self.assertIn("Active sessions (3)", page)          # (user 6001, user 6002, admin root)
        self.assertEqual(adm.call("POST", "/admin/revoke", form(kind="user", subject="6001"), FORM)[0], 403)         # CSRF
        st, h, _ = adm.call("POST", "/admin/revoke", form(kind="user", subject="6001", csrf=csrf), FORM)
        self.assertEqual((st, h["X-Revoked"]), (303, "2"))
        self.assertEqual(a1.json("GET", "/api/me")[0], 401)
        self.assertEqual(a2.json("GET", "/api/me")[0], 401)
        self.assertEqual(b.json("GET", "/api/me")[0], 200)
        self.assertEqual(adm.call("GET", "/admin")[0], 200)
        st, h, _ = adm.call("POST", "/admin/revoke", form(kind="user", subject="6001", csrf=csrf), FORM)
        self.assertEqual(h["X-Revoked"], "0")                # nothing left to revoke
        _, page = self.admin_csrf(adm)
        self.assertIn("Active sessions (2)", page)
        self.assertNotIn("<td>6001</td><td>1</td>", page)
        # a user logs in again after the revocation: a NEW session works
        a3, _ = self.mini_login(6001)
        self.assertEqual(a3.json("GET", "/api/me")[0], 200)
        self.assertEqual(a1.json("GET", "/api/me")[0], 401)

    def test_revoking_admin_sessions_logs_every_admin_out(self):
        one, two = self.admin_login(), self.admin_login()
        csrf, _ = self.admin_csrf(one)
        st, h, _ = one.call("POST", "/admin/revoke", form(kind="admin", subject="root", csrf=csrf), FORM)
        self.assertEqual((st, h["X-Revoked"]), (303, "2"))
        for c in (one, two):
            self.assertEqual(c.call("GET", "/admin")[0], 303)
        three = self.admin_login()
        self.assertEqual(three.call("GET", "/admin")[0], 200)

    def test_revoke_input_is_validated_and_needs_an_admin(self):
        adm = self.admin_login()
        csrf, _ = self.admin_csrf(adm)
        self.assertEqual(adm.call("POST", "/admin/revoke", form(kind="root", subject="x", csrf=csrf), FORM)[0], 400)
        self.assertEqual(adm.call("POST", "/admin/revoke", form(subject="x", csrf=csrf), FORM)[0], 400)
        self.assertEqual(adm.call("POST", "/admin/revoke", form(kind="user", subject="", csrf=csrf), FORM)[0], 400)
        self.assertEqual(adm.call("POST", "/admin/revoke", form(kind="user", subject="x" * 65, csrf=csrf), FORM)[0], 400)
        self.assertEqual(adm.call("GET", "/admin/revoke")[0], 405)
        c, _ = self.mini_login(7001)
        self.assertEqual(Client(self.port).call("POST", "/admin/revoke", form(kind="user", subject="7001", csrf=csrf), FORM)[0], 401)
        stolen_user_cookie = Client(self.port)
        stolen_user_cookie.cookies = {"adm": c.cookies["sid"]}          # a user cookie in the admin slot: wrong kind
        self.assertEqual(stolen_user_cookie.call("POST", "/admin/revoke", form(kind="user", subject="7001", csrf=csrf), FORM)[0], 401)
        self.assertEqual(c.json("GET", "/api/me")[0], 200)

    def test_revocation_survives_a_restart(self):
        c, csrf = self.mini_login(8001)
        keep, _ = self.mini_login(8002)
        c.call("POST", "/api/logout", headers={"X-CSRF-Token": csrf})
        self.proc.terminate()
        self.proc.wait(10)
        self.start()
        keep.port = self.port
        self.assertEqual(keep.json("GET", "/api/me")[0], 200)
        # a session revoked by an admin, then the service restarts: the cookie stays refused
        gone, _ = self.mini_login(8003)
        adm = self.admin_login()
        csrf2, _ = self.admin_csrf(adm)
        adm.call("POST", "/admin/revoke", form(kind="user", subject="8003", csrf=csrf2), FORM)
        self.proc.terminate()
        self.proc.wait(10)
        self.start()
        gone.port = self.port
        self.assertEqual(gone.json("GET", "/api/me")[0], 401)

    def test_expired_or_deleted_rows_refuse_a_validly_signed_cookie(self):
        c, _ = self.mini_login(9001)
        d, _ = self.mini_login(9002)
        con = sqlite3.connect(str(self.db), timeout=30)
        try:
            con.execute("update sessions set expires = 1 where subject = '9001'")
            con.execute("delete from sessions where subject = '9002'")
            con.commit()
        finally:
            con.close()
        self.assertEqual(c.json("GET", "/api/me")[0], 401)
        self.assertEqual(d.json("GET", "/api/me")[0], 401)

    def test_session_rows_have_the_expected_shape(self):
        self.mini_login(9101)
        self.admin_login()
        rows = self.rows("select kind, subject, revoked, expires - created, length(sid) from sessions order by kind")
        self.assertEqual(rows, [("admin", "root", 0, 3600, 32), ("user", "9101", 0, 3600, 32)])


class TestKdfInTheApp(SupportCase):
    """The password derivation runs in worker processes: the loop keeps serving while it runs."""

    def login_status(self, user, password, port=None):
        c = Client(port or self.port)
        t = time.time()
        st, h, d = c.call("POST", "/admin/login", form(username=user, password=password), FORM)
        return st, time.time() - t

    def health_latencies(self, n=6):
        lat = []
        for _ in range(n):
            t = time.time()
            Client(self.port).call("GET", "/health")
            lat.append(time.time() - t)
            time.sleep(0.03)
        return lat

    def stall_during_login(self):
        res = {}
        th = threading.Thread(target=lambda: res.setdefault("r", self.login_status("root", ADMIN_PASSWORD)))
        th.start()
        time.sleep(0.15)
        lat = self.health_latencies()
        th.join()
        self.assertEqual(res["r"][0], 303)
        self.assertGreater(res["r"][1], 0.25, "the derivation must take a while")
        return max(lat)

    def test_loop_keeps_serving_during_an_expensive_login(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.start(admin_iters=self.turns(0.6))
        self.assertLess(self.stall_during_login(), 0.25)

    def test_control_inline_derivation_stalls_the_loop(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.start(extra=["--kdf-workers", "0"], admin_iters=self.turns(1.2))       # the first question comes 0.15 s after the login
        self.assertGreater(self.stall_during_login(), 0.3)

    def test_parallel_guessing_is_limited_by_attempts_started(self):
        out = []
        ts = [threading.Thread(target=lambda: out.append(self.login_status("root", "guess%d" % i)[0])) for i in range(20)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(sorted(out), [401] * 5 + [429] * 15)
        self.assertEqual(self.login_status("root", ADMIN_PASSWORD)[0], 429)         # and the right password is refused while locked

    def test_success_clears_the_failure_count(self):
        for i in range(4):
            self.assertEqual(self.login_status("root", "bad%d" % i)[0], 401)
        self.assertEqual(self.login_status("root", ADMIN_PASSWORD)[0], 303)
        for i in range(4):
            self.assertEqual(self.login_status("root", "bad%d" % i)[0], 401)

    def test_flood_of_logins_is_capped_and_the_service_stays_up(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.start(extra=["--kdf-workers", "1", "--kdf-queue", "3"], admin_iters=self.turns(0.23))
        out = []
        ts = [threading.Thread(target=lambda i=i: out.append(self.login_status("nobody%d" % i, "x")[0])) for i in range(16)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(len(out), 16)
        self.assertTrue(set(out) <= {401, 503}, out)
        self.assertGreaterEqual(out.count(503), 8, out)
        self.assertGreaterEqual(out.count(401), 3, out)
        self.assertEqual(Client(self.port).call("GET", "/health")[0], 200)
        self.assertEqual(self.login_status("root", ADMIN_PASSWORD)[0], 303)          # the queue drained

    def test_unknown_names_cost_as_much_as_wrong_passwords(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.start(admin_iters=self.turns(0.45))
        t_known = min(self.login_status("root", "wrong%d" % i)[1] for i in range(2))
        t_unknown = min(self.login_status("nobody%d" % i, "wrong")[1] for i in range(2))
        self.assertGreater(t_unknown, 0.7 * t_known, (t_known, t_unknown))
        self.assertGreater(t_known, 0.2)

    def test_a_killed_worker_is_an_error_page_and_the_next_login_works(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.start(extra=["--kdf-workers", "1"], admin_iters=self.turns(2.3))
        res = {}
        th = threading.Thread(target=lambda: res.setdefault("r", self.login_status("root", ADMIN_PASSWORD)))
        th.start()
        time.sleep(0.4)
        kids = subprocess.run(["pgrep", "-P", str(self.proc.pid)], capture_output=True, text=True).stdout.split()
        self.assertEqual(len(kids), 2, "the sqlite helper and one kdf worker: %r" % kids)
        for k in kids:
            with open("/proc/%s/cmdline" % k, "rb") as f:
                cmd = f.read()
            if b"kdf-worker" in cmd:
                os.kill(int(k), 9)
        th.join()
        self.assertEqual(res["r"][0], 500)
        self.assertEqual(self.login_status("nobody", "x")[0], 401)          # a new worker answers (the unknown name pays the full cost: slow but correct)
        self.assertEqual(self.proc.poll(), None)

    def test_malformed_admin_records_refuse_to_start(self):
        r = subprocess.run([str(self.elf), "--db", str(self.tmp / "x.db"), "--token", "t", "--session-secret", SESSION_SECRET, "--tg-secret", TOKEN_SECRET,
                            "--payment-secret", PAY_SECRET, "--admin", "root=plain-password"], capture_output=True, text=True, timeout=30,
                           env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(self.helpers)})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("malformed", r.stdout)


class TestPayments(SupportCase):
    def test_signature_replay_idempotency_and_amounts(self):
        t0 = int(time.time())
        self.assertEqual(self.pay("a1", 50, 500, sig="0" * 64)[0], 401)
        self.assertEqual(self.pay("a1", 50, 500, secret="another-secret-0123456789abcdef")[0], 401)
        self.assertEqual(Client(self.port).json("POST", "/pay/webhook", b"{}")[0], 401)
        # a valid signature over a different body does not carry over
        body = json.dumps({"id": "a1", "tg_id": 50, "amount": 500, "currency": "RUB", "status": "paid", "ts": t0}).encode()
        sig = hmac.new(PAY_SECRET.encode(), body, "sha256").hexdigest()
        tampered = body.replace(b"500", b"900")
        self.assertEqual(Client(self.port).json("POST", "/pay/webhook", tampered, {"X-Signature": sig})[0], 401)
        self.assertEqual(self.rows("select count(*) from payments"), [(0,)])
        st, d = self.pay("a1", 50, 500)
        self.assertEqual((st, d["credited"], d["days"]), (200, True, 30))
        exp = self.rows("select plan, expires from users where tg_id = 50")[0]
        self.assertEqual(exp[0], "pro")
        self.assertAlmostEqual(exp[1], t0 + 30 * 86400, delta=30)
        self.assertIn("a1", self.fake.wait_sent(1)[0]["text"])
        # the provider retries the same notification: nothing changes
        self.assertEqual(self.pay("a1", 50, 500), (200, {"ok": True, "duplicate": True}))
        self.assertEqual(self.rows("select expires from users where tg_id = 50")[0][0], exp[1])
        # a second payment extends from the current expiry; 1000 buys two periods
        st, d = self.pay("a2", 50, 1000)
        self.assertEqual(d["days"], 60)
        self.assertEqual(self.rows("select expires from users where tg_id = 50")[0][0], exp[1] + 60 * 86400)
        # underpaid: recorded, not credited; other statuses ignored; stale timestamps refused; bad fields refused
        self.assertEqual(self.pay("a3", 50, 100)[1], {"ok": True, "credited": False, "reason": "amount below the price"})
        self.assertEqual(self.pay("a4", 50, 500, status="failed")[1]["ignored"], "status is not paid")
        self.assertEqual(self.pay("a5", 50, 500, ts=t0 - 4000)[0], 400)
        self.assertEqual(self.pay("a6", 50, 500, ts=t0 + 4000)[0], 400)
        self.assertEqual(self.pay("a7", 50, -5)[0], 400)
        self.assertEqual(self.pay("", 50, 5)[0], 400)
        self.assertEqual(sorted(r[0] for r in self.rows("select id from payments")), ["a1", "a2", "a3"])
        # the user sees it
        self.webhook(50, "/status")
        self.assertIn("Subscription active until", self.fake.wait_sent(3)[2]["text"])      # a1 and a2 each sent a receipt, then the status answer

    def test_payment_for_an_unknown_user_creates_the_account(self):
        self.assertEqual(self.pay("n1", 9999, 500)[1]["credited"], True)
        self.assertEqual(self.rows("select tg_id, plan from users"), [(9999, "pro")])

    def test_concurrent_payments_and_logins_with_a_slow_bot_api(self):
        self.fake.delays["sendMessage"] = 0.3
        results = []
        dups = []
        lock = threading.Lock()

        def payer(i):
            st, d = self.pay("c%d" % i, 1000 + i % 5, 500)
            with lock:
                results.append((st, d.get("credited")))

        def dup(i):
            st, d = self.pay("c%d" % i, 1000 + i % 5, 500)
            with lock:
                dups.append((st, d.get("duplicate")))

        def mini(i):
            st, d = Client(self.port).json("POST", "/api/session", headers={"Authorization": "tma " + init_data(self.fake.token, {"id": 2000 + i, "first_name": "U%d" % i})})
            with lock:
                results.append((st, d.get("ok")))

        ts = [threading.Thread(target=payer, args=(i,)) for i in range(30)] + [threading.Thread(target=mini, args=(i,)) for i in range(20)]
        t0 = time.time()
        for t in ts:
            t.start()
        for t in ts:
            t.join(120)
        ds = [threading.Thread(target=dup, args=(i,)) for i in range(30)]
        for t in ds:
            t.start()
        for t in ds:
            t.join(120)
        self.assertEqual(results.count((200, True)), 30 + 20)       # every payment credited, every Mini App login accepted
        self.assertEqual(dups, [(200, True)] * 30)                 # the provider's retries are recognised as duplicates
        self.assertEqual(self.rows("select count(*), count(distinct id) from payments"), [(30, 30)])
        # 5 users got 6 periods each
        for u in range(5):
            exp = self.rows("select expires from users where tg_id = ?", 1000 + u)[0][0]
            self.assertAlmostEqual(exp, time.time() + 6 * 30 * 86400, delta=300)
        self.assertEqual(self.rows("select count(*) from users"), [(25,)])
        self.assertLess(time.time() - t0, 60)


class TestOperation(SupportCase):
    def test_database_helper_crash_ends_the_service_with_status_1(self):
        kids = subprocess.run(["pgrep", "-P", str(self.proc.pid)], capture_output=True, text=True).stdout.split()
        self.assertEqual(len(kids), 1)
        os.kill(int(kids[0]), signal.SIGKILL)
        self.assertEqual(self.proc.wait(timeout=20), 1)
        self.assertTrue(any("ERROR the database helper ended" in l for l in self.out), self.out)

    def test_routing_and_methods(self):
        c = Client(self.port)
        self.assertEqual(c.json("GET", "/health"), (200, {"ok": True}))
        self.assertEqual(c.call("GET", "/nothing")[0], 404)
        for method, path in (("GET", "/api/session"), ("POST", "/api/me"), ("GET", "/tg/webhook"), ("GET", "/pay/webhook"), ("DELETE", "/admin/login"), ("POST", "/app")):
            self.assertEqual(c.call(method, path, b"" if method == "POST" else None)[0], 405, (method, path))

    def test_missing_secrets_refuse_to_start(self):
        r = subprocess.run([str(self.elf), "--db", str(self.tmp / "x.db"), "--token", "1:x"], capture_output=True, text=True, timeout=30, env={"PATH": "/nonexistent"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("required", r.stdout)


if __name__ == "__main__":
    unittest.main()

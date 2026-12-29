"""The full web application, natively compiled (examples/apps/support_bot: ONE ELF, no Python at run time): Mini App page from templates, initData verification, signed
session cookies backed by SQLite rows, admin login (PBKDF2 in worker processes), static files below /static/, Telegram webhook, payment webhook, over the poll loop.
test_support_bot.py covers each piece; here: the static server added in round 9, one whole journey, and a LOAD test with 200 clients that start at the same instant.

MOCKED (nothing real is contacted): Telegram (tests/apps/fake_telegram.py), the initData signer (the bot-token method, in test_support_bot.init_data), the database file is read back with
Python's sqlite3 as the oracle.  The load test measures and asserts CORRECTNESS under concurrency (every client got every right answer, rows and counts agree, no descriptor leak, bounded
memory); the throughput it prints is one measurement on a shared 2-vCPU machine whose clients are Python threads, not a benchmark.
Run: python3 -m unittest discover -s tests/apps -p test_webapp_e2e.py -v"""
import os
import re
import socket
import statistics
import subprocess
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

import appsupport as A
import test_support_bot as S

CSS = b"body{font-family:sans-serif}/* \xc3\xa9 */\n"
SECRET = b"top secret outside the public directory\n"


class WebCase(S.SupportCase):
    def setUp(self):
        # the public directory must exist before the parent's setUp starts the program
        self.pub_root = Path(__import__("tempfile").mkdtemp(prefix="support_pub_"))
        self.addCleanup(__import__("shutil").rmtree, str(self.pub_root), True)
        self.pub = self.pub_root / "public"
        (self.pub / "css").mkdir(parents=True)
        (self.pub / "css" / "app.css").write_bytes(CSS)
        (self.pub / "index.html").write_text("<h1>index</h1>")
        (self.pub / ".env").write_text("SECRET=1")
        (self.pub_root / "secret.txt").write_bytes(SECRET)
        super().setUp()

    def start(self, extra=(), admin_iters=20):
        opts = [] if "--public" in extra else ["--public", str(self.pub)]
        return super().start(extra=(*opts, "--max-conns", "400", "--access-log", "0", *extra), admin_iters=admin_iters)

    def raw(self, request):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=20)
        s.sendall(request)
        out = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
        s.close()
        head, _, body = out.partition(b"\r\n\r\n")
        return int(head[9:12]), head, body


class TestStatic(WebCase):
    def test_files_index_and_mime(self):
        c = S.Client(self.port)
        st, h, d = c.call("GET", "/static/css/app.css")
        self.assertEqual((st, d, h["Content-Type"].split(";")[0]), (200, CSS, "text/css"))
        self.assertEqual(c.call("GET", "/static/")[2], b"<h1>index</h1>")
        self.assertEqual(c.call("GET", "/static")[2], b"<h1>index</h1>")
        st, h, d = c.call("HEAD", "/static/css/app.css")
        self.assertEqual((st, d), (200, b""))

    def test_traversal_dotfiles_and_methods_are_refused(self):
        for target, want in ((b"/static/../secret.txt", 403), (b"/static/%2e%2e/secret.txt", 403), (b"/static/css/%2e%2e/%2e%2e/secret.txt", 403), (b"/static/%2e%2e%2fsecret.txt", None),
                             (b"/static/..%5csecret.txt", 403), (b"/static/.env", 404), (b"/static/nosuch.css", 404)):
            st, head, body = self.raw(b"GET " + target + b" HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            self.assertNotIn(SECRET, body, target)
            if want is not None:
                self.assertEqual(st, want, (target, head))
            else:
                self.assertIn(st, (400, 403, 404), (target, head))
        st, h, d = S.Client(self.port).call("POST", "/static/css/app.css", b"x")
        self.assertEqual(st, 405)

    def test_static_is_off_without_the_option(self):
        self.proc.kill()
        self.proc.wait()
        self.start(extra=("--public", ""))
        self.assertEqual(S.Client(self.port).call("GET", "/static/css/app.css")[0], 404)


class TestJourney(WebCase):
    def test_page_login_session_ticket_admin_revoke(self):
        c = S.Client(self.port)
        self.assertEqual(c.call("GET", "/static/css/app.css")[2], CSS)
        st, h, page = c.call("GET", "/app")
        self.assertEqual(st, 200)
        self.assertIn(b"telegram-web-app.js", page)
        user, csrf = self.mini_login(9001, "Journey <i>é</i>")
        self.assertEqual(user.json("GET", "/api/me")[1]["name"], "Journey <i>é</i>")
        self.webhook(9001, "help <script>alert(1)</script>")
        self.fake.wait_sent(1)
        admin = self.admin_login()
        st, h, html = admin.call("GET", "/admin")
        self.assertEqual(st, 200)
        self.assertIn(b"Journey &lt;i&gt;\xc3\xa9&lt;/i&gt;", html)                    # escaped, not injected
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn(b"<script>alert(1)", html)
        self.assertEqual(self.rows("select kind, subject, revoked from sessions order by created"), [("user", "9001", 0), ("admin", "root", 0)])
        # revoke all sessions of the user from the admin page (CSRF from the page), the user's cookie stops working at once
        token = re.search(rb'name="csrf" value="([0-9a-f]+)"', html)
        self.assertIsNotNone(token, html[:400])
        st, h, d = admin.call("POST", "/admin/revoke", urllib.parse.urlencode({"kind": "user", "subject": "9001", "csrf": token.group(1).decode()}).encode(),
                              {"Content-Type": "application/x-www-form-urlencoded", "X-CSRF-Token": token.group(1).decode()})
        self.assertIn(st, (200, 303), d)
        self.assertEqual(user.json("GET", "/api/me")[0], 401)
        self.assertEqual(self.rows("select revoked from sessions where kind = 'user'"), [(1,)])


def fd_count(pid):
    return len(os.listdir("/proc/%d/fd" % pid))


def rss_kb(pid):
    for line in Path("/proc/%d/status" % pid).read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return 0


class TestLoad(WebCase):
    N = 200

    def test_200_clients_starting_at_the_same_instant(self):
        n = self.N
        barrier = threading.Barrier(n)
        verdicts = [None] * n
        times = [0.0] * n
        before_fd, before_rss = fd_count(self.proc.pid), rss_kb(self.proc.pid)

        def client(i):
            try:
                uid = 100000 + i
                c = S.Client(self.port)
                barrier.wait(120)
                t0 = time.time()
                ok = []
                st, h, d = c.call("GET", "/static/css/app.css")
                ok.append(("static", st == 200 and d == CSS))
                st, h, d = c.call("GET", "/app")
                ok.append(("page", st == 200 and b"telegram-web-app.js" in d))
                st, j = c.json("POST", "/api/session", headers={"Authorization": "tma " + S.init_data(self.fake.token, {"id": uid, "first_name": "L%d" % i})})
                ok.append(("session", st == 200 and isinstance(j, dict) and "csrf" in j))
                csrf = j["csrf"] if isinstance(j, dict) and "csrf" in j else ""
                st, j = c.json("GET", "/api/me")
                ok.append(("me", st == 200 and isinstance(j, dict) and j.get("name") == "L%d" % i))
                st, h, d = c.call("POST", "/api/logout", headers={"X-CSRF-Token": csrf})
                ok.append(("logout", st == 200))
                st, _ = c.json("GET", "/api/me")
                ok.append(("revoked", st == 401))
                verdicts[i] = ok
                times[i] = time.time() - t0
            except Exception as e:      # a client that failed to connect or timed out is a failure of the server under load, report which
                verdicts[i] = [("exception", repr(e))]

        threads = [threading.Thread(target=client, args=(i,)) for i in range(n)]
        t0 = time.time()
        for t in threads:
            t.start()
        for t in threads:
            t.join(300)
        total = time.time() - t0
        failed = [(i, v) for i, v in enumerate(verdicts) if v is None or not all(flag is True for _, flag in v)]
        self.assertEqual(failed[:5], [], "clients with a wrong answer (first 5 of %d)" % len(failed))
        self.assertIsNone(self.proc.poll(), "the server died under load: %r" % self.out[-5:])
        # state: one user row and one revoked session per client
        self.assertEqual(self.rows("select count(*) from users")[0][0], n)
        self.assertEqual(self.rows("select count(*), sum(revoked) from sessions where kind = 'user'")[0], (n, n))
        # the process is still healthy and has not leaked descriptors or memory
        self.assertEqual(S.Client(self.port).json("GET", "/health"), (200, {"ok": True}))
        time.sleep(1.0)
        after_fd, after_rss = fd_count(self.proc.pid), rss_kb(self.proc.pid)
        self.assertLessEqual(after_fd, before_fd + 3, "descriptors before %d after %d" % (before_fd, after_fd))
        self.assertLess(after_rss - before_rss, 150 * 1024, "RSS grew from %d to %d KiB" % (before_rss, after_rss))
        print("\n  load: %d clients x 6 requests in %.1f s (%.0f requests/s, client side), per-client median %.2f s, max %.2f s, server fds %d -> %d, RSS %d -> %d KiB"
              % (n, total, n * 6 / total, statistics.median(times), max(times), before_fd, after_fd, before_rss, after_rss))

    def test_mixed_traffic_webhook_admin_logins_and_static_together(self):
        n_hooks, n_admin, n_static = 60, 6, 80
        # six DIFFERENT administrators: the failure limit is per name and counts an attempt when it STARTS (parallel guessing is limited too), so six simultaneous
        # logins of one name would legitimately get 429 for some of them (the first version of this test did that and failed by timing)
        self.proc.kill()
        self.proc.wait()
        self.start(extra=tuple(x for i in range(n_admin) for x in ("--admin", "adm%d=%s" % (i, S.record(S.ADMIN_PASSWORD, 20)))))
        errors = []
        barrier = threading.Barrier(n_hooks + n_admin + n_static)

        def hook(i):
            try:
                barrier.wait(120)
                st, d = S.Client(self.port).json("POST", "/tg/webhook", __import__("json").dumps({"update_id": 5000 + i, "message": {"message_id": 1, "from": {"id": 7000 + i, "first_name": "H%d" % i},
                                                 "chat": {"id": 7000 + i, "type": "private"}, "date": int(time.time()), "text": "ticket %d" % i}}).encode(),
                                                 {"X-Telegram-Bot-Api-Secret-Token": S.TOKEN_SECRET, "Content-Type": "application/json"})
                if st != 200:
                    errors.append(("hook", i, st, d))
            except Exception as e:
                errors.append(("hook", i, repr(e)))

        def admin(i):
            try:
                barrier.wait(120)
                st, h, d = S.Client(self.port).call("POST", "/admin/login", urllib.parse.urlencode({"username": "adm%d" % i, "password": S.ADMIN_PASSWORD}).encode(),
                                                    {"Content-Type": "application/x-www-form-urlencoded"})
                if (st, h.get("Location")) != (303, "/admin"):
                    errors.append(("admin", i, st))
            except Exception as e:
                errors.append(("admin", i, repr(e)))

        def static(i):
            try:
                barrier.wait(120)
                st, h, d = S.Client(self.port).call("GET", "/static/css/app.css")
                if (st, d) != (200, CSS):
                    errors.append(("static", i, st))
            except Exception as e:
                errors.append(("static", i, repr(e)))

        threads = [threading.Thread(target=hook, args=(i,)) for i in range(n_hooks)] + [threading.Thread(target=admin, args=(i,)) for i in range(n_admin)] \
            + [threading.Thread(target=static, args=(i,)) for i in range(n_static)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(300)
        self.assertEqual(errors, [])
        self.wait_for(lambda: self.rows("select count(*) from tickets")[0][0] == n_hooks, timeout=60)
        self.assertEqual(self.rows("select count(distinct tg_id) from tickets")[0][0], n_hooks)
        self.assertEqual(self.rows("select count(*) from sessions where kind = 'admin'")[0][0], n_admin)
        self.assertEqual(len(self.fake.wait_sent(n_hooks, timeout=60)), n_hooks)         # one answer per ticket reached the (fake) Bot API


if __name__ == "__main__":
    unittest.main()

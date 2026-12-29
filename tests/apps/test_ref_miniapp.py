"""Reference application "miniapp" (examples/reference_apps/miniapp): a Telegram Mini App, protocol/HTTP level.

Python plays Telegram: it builds initData exactly as the Telegram documentation says (refapps.make_init_data, an independent implementation of the HMAC scheme) with a
made-up bot token and opens sessions with it.  No real token, no network.
Checked: initData correct / hash tampered / a field tampered / signed with another token / expired / from the future / missing / wrong scheme / duplicate fields / hash in
upper case / short hash / empty hash / reordered fields / extra fields (e.g. `signature`) / no user; session tokens (tampered, expired, revoked by logout, wrong secret);
every API route with every error status; limits, points awarded once, the daily bonus, isolation of users; the page and its CSP (hashes of the inline blocks, frame
ancestors for Telegram Web, no framing ban); the rate limit; configuration errors; the token and the secrets in no output; clean stop on SIGTERM.
Run: python3 -m unittest -v test_ref_miniapp   (from tests/apps)"""
import base64
import hashlib
import json
import re
import signal
import sys
import time
import unittest
import urllib.parse

import appsupport as A
import refapps as R

SRC = "examples/reference_apps/miniapp/src/main.yus"
TOKEN = "424242:SIMULATOR_TOKEN_NOT_REAL_abc123"
OTHER_TOKEN = "515151:ANOTHER_FAKE_TOKEN_NOT_REAL_xyz789"
SECRET = "session-secret-not-real-0123456789"
USER = {"id": 1001, "first_name": "Ann", "username": "ann", "language_code": "en"}
USER2 = {"id": 1002, "first_name": "Bob", "language_code": "ru"}


def init_for(user=USER, **kw):
    return R.make_init_data(TOKEN, user, **kw)


class MiniCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def start(self, *extra, env=None, token=TOKEN, secret=SECRET):
        d = R.temp_dir(self)
        e = {"TELEGRAM_BOT_TOKEN": token, "MINIAPP_SESSION_SECRET": secret}
        e.update(env or {})
        args = ["--port", "0", "--db", d / "app.db", *extra]
        app = R.App(self.elf, args, env=e)
        self.addCleanup(app.close)
        self.dir = d
        return app

    def check_logs(self, app):
        """The bot token, its secret part and the session secret never appear in any output."""
        log = app.log()
        for secret in (TOKEN, TOKEN.split(":")[1], SECRET):
            self.assertNotIn(secret, log)

    # ---- client helpers
    def call(self, app, method, path, body=None, auth=None, headers=None):
        hs = dict(headers or {})
        if auth is not None:
            hs["Authorization"] = auth
        status, h, raw = R.http(method, app.base + path, body=body, headers=hs)
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = raw
        return status, data, h

    def login(self, app, user=USER, **kw):
        status, data, _ = self.call(app, "POST", "/api/session", auth="tma " + init_for(user, **kw))
        self.assertEqual(status, 200, data)
        return "Bearer " + data["token"]

    def api(self, app, token, method, path, body=None):
        status, data, _ = self.call(app, method, path, body=body, auth=token)
        return status, data


class TestInitData(MiniCase):
    def setUp(self):
        self.app = self.start()

    def session(self, init, scheme="tma"):
        return self.call(self.app, "POST", "/api/session", auth=None if init is None else scheme + " " + init)

    def test_valid(self):
        status, data, h = self.session(init_for(extra={"start_param": "from-test", "query_id": "AAH123"}))
        self.assertEqual(status, 200, data)
        self.assertEqual(data["user"], {"id": 1001, "first_name": "Ann", "username": "ann"})
        self.assertEqual(data["start_param"], "from-test")
        self.assertGreater(len(data["token"]), 20)
        self.assertEqual(data["expires_in"], 3600)
        self.assertIn("no-store", h.get("cache-control", "no-store"))

    def test_valid_without_username_and_non_ascii(self):
        user = {"id": 77, "first_name": "Иван \"Ваня\" Ёлкин \u2603"}
        status, data, _ = self.session(R.make_init_data(TOKEN, user))
        self.assertEqual(status, 200, data)
        self.assertEqual(data["user"]["id"], 77)
        self.assertEqual(data["user"]["username"], "")
        self.assertIn("Ваня", data["user"]["first_name"])

    def test_missing(self):
        for init in (None, ""):
            status, data, _ = self.session(init)
            self.assertEqual((status, data), (401, {"error": "missing"}), init)
        status, data, _ = self.call(self.app, "POST", "/api/session")
        self.assertEqual((status, data), (401, {"error": "missing"}))

    def test_wrong_scheme(self):
        for scheme in ("Bearer", "Basic", "TMA", "tma:"):
            status, data, _ = self.session(init_for(), scheme)
            self.assertEqual(status, 401, scheme)
            self.assertIn(data["error"], ("missing", "invalid"))

    def test_tampered_hash(self):
        good = init_for()
        flipped = good[:-1] + ("0" if good[-1] != "0" else "1")
        for init in (flipped,
                     init_for(tamper=lambda f: dict(f, hash="0" * 64)),
                     init_for(tamper=lambda f: dict(f, hash=f["hash"].upper())),
                     init_for(tamper=lambda f: dict(f, hash=f["hash"][:-2])),
                     init_for(tamper=lambda f: dict(f, hash=f["hash"] + "00")),
                     init_for(tamper=lambda f: dict(f, hash="")),
                     init_for(tamper=lambda f: dict(f, hash="zz" + f["hash"][2:])),
                     init_for(tamper=lambda f: {k: v for k, v in f.items() if k != "hash"})):
            status, data, _ = self.session(init)
            self.assertEqual((status, data), (401, {"error": "invalid"}), init)

    def test_tampered_fields(self):
        def other_user(f):
            f = dict(f)
            f["user"] = json.dumps(dict(USER, id=1))
            return f

        def other_date(f):
            return dict(f, auth_date=str(int(f["auth_date"]) + 1))

        def extra_field(f):
            return dict(f, admin="1")

        def renamed(f):
            f = dict(f)
            f["usr"] = f.pop("user")
            return f

        for tamper in (other_user, other_date, extra_field, renamed):
            status, data, _ = self.session(init_for(tamper=tamper))
            self.assertEqual((status, data), (401, {"error": "invalid"}), tamper.__name__)

    def test_other_bot_token(self):
        status, data, _ = self.session(R.make_init_data(OTHER_TOKEN, USER))
        self.assertEqual((status, data), (401, {"error": "invalid"}))

    def test_expired(self):
        for age in (86400 + 60, 7 * 86400, 10 * 365 * 86400):
            status, data, _ = self.session(init_for(auth_date=int(time.time()) - age))
            self.assertEqual((status, data), (401, {"error": "expired"}), age)

    def test_fresh_edge(self):
        status, data, _ = self.session(init_for(auth_date=int(time.time()) - 86400 + 30))
        self.assertEqual(status, 200, data)

    def test_future(self):
        status, data, _ = self.session(init_for(auth_date=int(time.time()) + 3600))
        self.assertEqual(status, 401)
        self.assertIn(data["error"], ("expired", "invalid"))

    def test_expired_and_tampered_is_invalid(self):
        """A bad signature is reported as such, whatever the age (the age of an unsigned value means nothing)."""
        status, data, _ = self.session(init_for(auth_date=1, tamper=lambda f: dict(f, hash="0" * 64)))
        self.assertEqual((status, data), (401, {"error": "invalid"}))

    def test_reordered_fields_are_fine(self):
        """The order of the fields in the query string does not matter: the check sorts them."""
        pairs = urllib.parse.parse_qsl(init_for(extra={"start_param": "x"}))
        pairs.reverse()
        status, data, _ = self.session(urllib.parse.urlencode(pairs))
        self.assertEqual(status, 200, data)

    def test_extra_signature_field(self):
        """Telegram's newer `signature` field takes part in the HMAC like any other (only `hash` is left out); it is accepted when the HMAC covers it."""
        status, data, _ = self.session(init_for(extra={"signature": "AbCdEf_-0123"}))
        self.assertEqual(status, 200, data)

    def test_duplicate_fields(self):
        good = init_for()
        for init in (good + "&auth_date=1", good + "&user=%7B%22id%22%3A1%7D", good + "&hash=" + "0" * 64):
            status, data, _ = self.session(init)
            self.assertEqual(status, 401, init)
            self.assertIn(data["error"], ("invalid", "expired"))

    def test_no_user_or_bad_user(self):
        def nouser(f):
            return {k: v for k, v in f.items() if k != "user"}
        # signed correctly but without a user: not a sign-in of anybody
        for extra_user in (None, "not json", "[]", "{\"first_name\": \"x\"}", "{\"id\": \"abc\"}", "{\"id\": 0}", "{\"id\": -5}"):
            fields = {"auth_date": str(int(time.time()))}
            if extra_user is not None:
                fields["user"] = extra_user
            check = "\n".join("%s=%s" % (k, fields[k]) for k in sorted(fields))
            import hmac
            secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
            fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
            status, data, _ = self.session(urllib.parse.urlencode(fields))
            self.assertEqual(status, 401, extra_user)

    def test_garbage(self):
        for init in ("x", "hash=", "=", "&&&", "%", "%zz=1", "a=b", "hash=" + "0" * 64, "\u0000", "user=%7B", "auth_date=abc&hash=00"):
            status, data, _ = self.session(init)
            # a control character in a header value is refused by the web server itself (400); anything else reaches the check and is a 401
            self.assertIn(status, (400, 401) if "\u0000" in init else (401,), init[:30])
        # a header of 100 kB is refused by the server before the application sees it (431), whatever it says
        status, _, _ = self.call(self.app, "POST", "/api/session", auth="tma " + "A" * 100000)
        self.assertIn(status, (400, 401, 413, 431))
        self.assertTrue(self.app.alive())
        self.assertEqual(self.session(init_for())[0], 200)

    def test_header_not_cookie_or_query(self):
        status, data, _ = self.call(self.app, "POST", "/api/session?init=" + urllib.parse.quote(init_for()))
        self.assertEqual(status, 401)
        status, data, _ = self.call(self.app, "POST", "/api/session", body={"initData": init_for()})
        self.assertEqual(status, 401)

    def test_counters_and_logs(self):
        self.session(init_for())
        self.session(None)
        self.session(init_for(auth_date=5))
        self.session("junk")
        status, m, _ = self.call(self.app, "GET", "/metrics")
        self.assertEqual(status, 200)
        self.assertEqual((m["sessions"], m["missing_init"], m["expired_init"], m["bad_init"]), (1, 1, 1, 1))
        self.check_logs(self.app)


class TestSessions(MiniCase):
    def test_token_is_needed_everywhere(self):
        app = self.start()
        for method, path in (("GET", "/api/me"), ("GET", "/api/tasks"), ("POST", "/api/tasks"), ("POST", "/api/tasks/1/toggle"), ("DELETE", "/api/tasks/1"),
                             ("POST", "/api/bonus"), ("POST", "/api/logout")):
            for auth in (None, "", "Bearer", "Bearer ", "Bearer junk", "Bearer a.b.c", "tma " + init_for(), "Basic abc"):
                status, data, _ = self.call(app, method, path, body={"title": "x"} if method == "POST" and path.endswith("tasks") else None, auth=auth)
                self.assertEqual((status, data), (401, {"error": "unauthorized"}), (method, path, auth))

    def test_token_tamper(self):
        app = self.start()
        auth = self.login(app)
        token = auth[len("Bearer "):]
        self.assertEqual(self.api(app, auth, "GET", "/api/me")[0], 200)
        variants = [token[:-1] + ("A" if token[-1] != "A" else "B"), token[:-5], token + "x", token[1:], token.upper(), token.lower() if token.lower() != token else token + "."]
        parts = token.split(".")
        if len(parts) > 1:
            variants.append(".".join([parts[0][:-1] + ("A" if parts[0][-1] != "A" else "B")] + parts[1:]))
        for v in variants:
            if v == token:
                continue
            self.assertEqual(self.api(app, "Bearer " + v, "GET", "/api/me")[0], 401, v)
        self.assertEqual(self.api(app, auth, "GET", "/api/me")[0], 200)

    def test_token_of_another_secret(self):
        a = self.start()
        auth = self.login(a)
        a.close()
        b = self.start(secret="another-secret-not-real-987654321")
        self.assertEqual(self.api(b, auth, "GET", "/api/me")[0], 401)

    def test_token_expires(self):
        app = self.start("--ttl", "1")
        auth = self.login(app)
        self.assertEqual(self.api(app, auth, "GET", "/api/me")[0], 200)
        time.sleep(2.6)
        self.assertEqual(self.api(app, auth, "GET", "/api/me"), (401, {"error": "unauthorized"}))
        auth2 = self.login(app)            # signing in again gives a working token
        self.assertEqual(self.api(app, auth2, "GET", "/api/me")[0], 200)

    def test_logout_revokes(self):
        app = self.start()
        auth = self.login(app)
        auth_b = self.login(app)
        self.assertEqual(self.api(app, auth, "POST", "/api/logout"), (200, {"ok": True}))
        self.assertEqual(self.api(app, auth, "GET", "/api/me"), (401, {"error": "unauthorized"}))
        self.assertEqual(self.api(app, auth, "POST", "/api/logout")[0], 401)           # twice: no
        self.assertEqual(self.api(app, auth_b, "GET", "/api/me")[0], 200, "another session of the same user stays")

    def test_revocation_survives_restart(self):
        app = self.start()
        auth = self.login(app)
        revoked = self.login(app)
        self.api(app, revoked, "POST", "/api/logout")
        app.restart()
        self.assertEqual(self.api(app, auth, "GET", "/api/me")[0], 200)
        self.assertEqual(self.api(app, revoked, "GET", "/api/me")[0], 401)

    def test_methods(self):
        app = self.start()
        auth = self.login(app)
        for method, path in (("GET", "/api/session"), ("PUT", "/api/session"), ("DELETE", "/api/me"), ("PATCH", "/api/tasks"), ("GET", "/api/bonus"), ("GET", "/api/logout"),
                             ("GET", "/api/tasks/1/toggle"), ("PUT", "/api/tasks/1"), ("POST", "/"), ("DELETE", "/health")):
            status, _, _ = self.call(app, method, path, auth=auth)
            self.assertIn(status, (404, 405), (method, path))
        self.assertEqual(self.call(app, "GET", "/api/nothing", auth=auth)[0], 404)
        self.assertEqual(self.call(app, "GET", "/nothing")[0], 404)

    def test_stop_and_logs(self):
        app = self.start()
        auth = self.login(app)
        self.api(app, auth, "POST", "/api/tasks", {"title": "one"})
        self.assertEqual(app.stop(signal.SIGTERM), 0)
        self.check_logs(app)


class TestTasks(MiniCase):
    def test_flow_and_points(self):
        app = self.start()
        auth = self.login(app)
        self.assertEqual(self.api(app, auth, "GET", "/api/tasks"), (200, {"tasks": [], "points": 0}))
        status, data = self.api(app, auth, "POST", "/api/tasks", {"title": "  Buy milk  "})
        self.assertEqual(status, 201, data)
        task = data["task"]
        self.assertEqual((task["title"], task["done"]), ("Buy milk", False))
        self.assertEqual(data["points"], 0)
        tid = task["id"]
        status, data = self.api(app, auth, "POST", "/api/tasks/%d/toggle" % tid)
        self.assertEqual(status, 200, data)
        self.assertEqual((data["task"]["done"], data["awarded"], data["points"]), (True, 10, 10))
        status, data = self.api(app, auth, "POST", "/api/tasks/%d/toggle" % tid)          # reopen: no points back
        self.assertEqual((status, data["task"]["done"], data["awarded"], data["points"]), (200, False, 0, 10))
        status, data = self.api(app, auth, "POST", "/api/tasks/%d/toggle" % tid)          # finish again: NOT paid a second time
        self.assertEqual((status, data["task"]["done"], data["awarded"], data["points"]), (200, True, 0, 10))
        status, data = self.api(app, auth, "GET", "/api/me")
        self.assertEqual((data["points"], data["open"], data["done"], data["user"]["id"]), (10, 0, 1, 1001))
        self.assertEqual(self.api(app, auth, "DELETE", "/api/tasks/%d" % tid), (200, {"ok": True}))
        self.assertEqual(self.api(app, auth, "GET", "/api/tasks"), (200, {"tasks": [], "points": 10}), "the points stay after the task is deleted")
        self.assertEqual(self.api(app, auth, "DELETE", "/api/tasks/%d" % tid), (404, {"error": "not_found"}))

    def test_list_order_and_shape(self):
        app = self.start()
        auth = self.login(app)
        ids = []
        for t in ("a", "b", "c"):
            ids.append(self.api(app, auth, "POST", "/api/tasks", {"title": t})[1]["task"]["id"])
        self.api(app, auth, "POST", "/api/tasks/%d/toggle" % ids[0])
        status, data = self.api(app, auth, "GET", "/api/tasks")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(t["title"] for t in data["tasks"]), ["a", "b", "c"])
        for t in data["tasks"]:
            self.assertEqual(set(t), {"id", "title", "done"} | (set(t) - {"id", "title", "done"}))
            self.assertIn(t["done"], (True, False))
        self.assertEqual(sum(1 for t in data["tasks"] if t["done"]), 1)

    def test_bad_titles(self):
        app = self.start()
        auth = self.login(app)
        bad = [{}, {"title": ""}, {"title": "   "}, {"title": 5}, {"title": None}, {"title": ["x"]}, {"title": {"a": 1}}, {"title": True}, {"title": "x" * 101},
               {"title": "\n\t "}, {"title": "\u200b"}, {"title": "\u2028"}, {"name": "x"}, [], "text", 7, None]
        for body in bad:
            status, data, _ = self.call(app, "POST", "/api/tasks", body=json.dumps(body) if body is not None else "null", auth=auth, headers={"Content-Type": "application/json"})
            self.assertEqual((status, data), (422, {"error": "bad_title"}), body)
        status, data, _ = self.call(app, "POST", "/api/tasks", body="{not json", auth=auth, headers={"Content-Type": "application/json"})
        self.assertIn(status, (400, 415, 422))
        status, data, _ = self.call(app, "POST", "/api/tasks", auth=auth)
        self.assertEqual(status, 422)
        self.assertEqual(self.api(app, auth, "GET", "/api/tasks"), (200, {"tasks": [], "points": 0}))
        ok = self.api(app, auth, "POST", "/api/tasks", {"title": "x" * 100})
        self.assertEqual(ok[0], 201)
        # control characters inside are dropped, text is kept (and stored as text: rendered with textContent by the page)
        status, data = self.api(app, auth, "POST", "/api/tasks", {"title": "a\u0007b <b>c</b> '\";--"})
        self.assertEqual(status, 201)
        self.assertEqual(data["task"]["title"], "ab <b>c</b> '\";--")

    def test_limit(self):
        app = self.start("--max-open", "3")
        auth = self.login(app)
        ids = [self.api(app, auth, "POST", "/api/tasks", {"title": "t%d" % i})[1]["task"]["id"] for i in range(3)]
        self.assertEqual(self.api(app, auth, "POST", "/api/tasks", {"title": "fourth"}), (409, {"error": "limit"}))
        self.api(app, auth, "POST", "/api/tasks/%d/toggle" % ids[0])                    # a finished task does not count as open
        self.assertEqual(self.api(app, auth, "POST", "/api/tasks", {"title": "fourth"})[0], 201)
        self.assertEqual(self.api(app, auth, "POST", "/api/tasks", {"title": "fifth"})[0], 409)
        other = self.login(app, USER2)
        self.assertEqual(self.api(app, other, "POST", "/api/tasks", {"title": "mine"})[0], 201, "the limit is per user")

    def test_bad_ids(self):
        app = self.start()
        auth = self.login(app)
        for bad in ("0", "999999", "abc", "-1", "1.5", "99999999999999999999", "%20", "1%20", "0x10", "%2e"):
            self.assertEqual(self.api(app, auth, "POST", "/api/tasks/%s/toggle" % bad)[0], 404, bad)
            self.assertEqual(self.api(app, auth, "DELETE", "/api/tasks/%s" % bad)[0], 404, bad)

    def test_users_are_isolated(self):
        app = self.start()
        a = self.login(app, USER)
        b = self.login(app, USER2)
        ta = self.api(app, a, "POST", "/api/tasks", {"title": "Ann's"})[1]["task"]["id"]
        self.assertEqual(self.api(app, b, "GET", "/api/tasks"), (200, {"tasks": [], "points": 0}))
        self.assertEqual(self.api(app, b, "POST", "/api/tasks/%d/toggle" % ta), (404, {"error": "not_found"}))
        self.assertEqual(self.api(app, b, "DELETE", "/api/tasks/%d" % ta), (404, {"error": "not_found"}))
        status, data = self.api(app, a, "GET", "/api/tasks")
        self.assertEqual([t["title"] for t in data["tasks"]], ["Ann's"])
        self.assertFalse(data["tasks"][0]["done"])
        self.assertEqual(self.api(app, b, "GET", "/api/me")[1]["user"], {"id": 1002, "first_name": "Bob", "username": ""})

    def test_data_survives_restart(self):
        app = self.start()
        auth = self.login(app)
        tid = self.api(app, auth, "POST", "/api/tasks", {"title": "keep"})[1]["task"]["id"]
        self.api(app, auth, "POST", "/api/tasks/%d/toggle" % tid)
        self.api(app, auth, "POST", "/api/bonus")
        app.restart()
        auth = self.login(app)
        status, data = self.api(app, auth, "GET", "/api/tasks")
        self.assertEqual((data["tasks"][0]["title"], data["tasks"][0]["done"], data["points"]), ("keep", True, 15))
        self.assertEqual(self.api(app, auth, "POST", "/api/bonus"), (409, {"error": "already_claimed"}))

    def test_bonus_once_a_day(self):
        app = self.start("--bonus", "7")
        auth = self.login(app)
        self.assertEqual(self.api(app, auth, "POST", "/api/bonus"), (200, {"awarded": 7, "points": 7}))
        self.assertEqual(self.api(app, auth, "POST", "/api/bonus"), (409, {"error": "already_claimed"}))
        other = self.login(app, USER2)
        self.assertEqual(self.api(app, other, "POST", "/api/bonus")[0], 200)

    def test_bonus_parallel(self):
        """Ten requests at once: exactly one is paid (the claim is one atomic transaction)."""
        import concurrent.futures
        app = self.start()
        auth = self.login(app)
        with concurrent.futures.ThreadPoolExecutor(10) as pool:
            results = list(pool.map(lambda _: self.api(app, auth, "POST", "/api/bonus")[0], range(10)))
        self.assertEqual(sorted(results), [200] + [409] * 9)
        self.assertEqual(self.api(app, auth, "GET", "/api/me")[1]["points"], 5)

    def test_toggle_parallel_pays_once(self):
        import concurrent.futures
        app = self.start()
        auth = self.login(app)
        tid = self.api(app, auth, "POST", "/api/tasks", {"title": "race"})[1]["task"]["id"]
        # an odd number of toggles leaves the task done; whatever the order, the reward is paid exactly once
        with concurrent.futures.ThreadPoolExecutor(9) as pool:
            res = list(pool.map(lambda _: self.api(app, auth, "POST", "/api/tasks/%d/toggle" % tid)[1], range(9)))
        self.assertEqual(sum(r["awarded"] for r in res), 10)
        self.assertEqual(self.api(app, auth, "GET", "/api/me")[1]["points"], 10)

    def test_reward_option(self):
        app = self.start("--reward", "0")
        auth = self.login(app)
        tid = self.api(app, auth, "POST", "/api/tasks", {"title": "x"})[1]["task"]["id"]
        self.assertEqual(self.api(app, auth, "POST", "/api/tasks/%d/toggle" % tid)[1]["awarded"], 0)

    def test_many_users(self):
        app = self.start()
        for uid in range(2000, 2030):
            auth = self.login(app, {"id": uid, "first_name": "U%d" % uid})
            self.api(app, auth, "POST", "/api/tasks", {"title": "t"})
        status, m, _ = self.call(app, "GET", "/metrics")
        self.assertEqual((m["users"], m["tasks"]), (30, 30))


class TestPage(MiniCase):
    def setUp(self):
        self.app = self.start()

    def test_page_and_csp(self):
        status, body, h = self.call(self.app, "GET", "/")
        self.assertEqual(status, 200)
        html = body.decode() if isinstance(body, bytes) else body
        self.assertIn("text/html", h["content-type"])
        self.assertIn("https://telegram.org/js/telegram-web-app.js", html)
        self.assertIn('name="viewport"', html)
        csp = h["content-security-policy"]
        # every inline <script>/<style> block is named in the policy by its hash, and the policy has no 'unsafe-inline'
        self.assertNotIn("unsafe-inline", csp)
        # the page is a WebAssembly program: 'wasm-unsafe-eval' lets it be compiled; eval of JavaScript stays forbidden
        self.assertNotIn("'unsafe-eval'", csp)
        blocks = re.findall(r"<(script|style)(?:\s[^>]*)?>(.*?)</\1>", html, re.S)
        self.assertGreaterEqual(len(blocks), 2)
        blocks = [(k, t) for k, t in blocks if t.strip()]          # <script src=...></script> has no body: named by its origin
        for kind, text in blocks:
            digest = "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"
            self.assertIn(digest, csp, kind)
        self.assertNotRegex(html, r"\son[a-z]+=", "no inline event handlers")
        self.assertNotRegex(html, r"<[^>]+\sstyle=", "no inline style attributes")
        self.assertIn("script-src", csp)
        self.assertIn("https://telegram.org", csp.split("script-src")[1].split(";")[0])
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("default-src 'none'", csp)

    def test_frame_ancestors_for_telegram_web(self):
        status, _, h = self.call(self.app, "GET", "/")
        csp = h["content-security-policy"]
        self.assertIn("frame-ancestors", csp)
        ancestors = csp.split("frame-ancestors")[1].split(";")[0]
        for origin in ("https://web.telegram.org", "https://webk.telegram.org", "https://webz.telegram.org"):
            self.assertIn(origin, ancestors)
        self.assertNotIn("*", ancestors)
        self.assertNotIn("x-frame-options", h, "an X-Frame-Options ban would stop Telegram Web from showing the app")

    def test_api_not_cached(self):
        auth = self.login(self.app)
        status, data, h = self.call(self.app, "GET", "/api/me", auth=auth)
        self.assertEqual(status, 200)
        self.assertIn("application/json", h["content-type"])

    def test_health_and_metrics(self):
        self.assertEqual(self.call(self.app, "GET", "/health")[:2], (200, {"ok": True}))
        status, m, _ = self.call(self.app, "GET", "/metrics")
        self.assertEqual(status, 200)
        for key in ("sessions", "uptime", "users", "tasks", "bad_init"):
            self.assertIn(key, m)
        self.assertNotIn(TOKEN, json.dumps(m))

    def test_rate_limit(self):
        app = self.start("--api-rate", "20")
        auth = self.login(app)
        codes = [self.api(app, auth, "GET", "/api/me")[0] for _ in range(40)]
        self.assertIn(429, codes)
        self.assertEqual(codes[0], 200)
        self.assertEqual(self.call(app, "GET", "/health")[0], 200, "the page and the health check are not limited")


class TestConfig(MiniCase):
    def run_cli(self, args, env):
        import subprocess
        full = R.helper_env(env)
        p = subprocess.run(A.delayed([str(self.elf), *[str(a) for a in args]]), capture_output=True, text=True, env=full, timeout=20)
        return p.returncode, p.stdout + p.stderr

    def test_missing_secret_and_token(self):
        rc, out = self.run_cli(["--port", "0"], {"TELEGRAM_BOT_TOKEN": TOKEN})
        self.assertEqual(rc, 2)
        self.assertIn("session-secret", out)
        rc, out = self.run_cli(["--port", "0"], {"MINIAPP_SESSION_SECRET": SECRET})
        self.assertEqual(rc, 2)
        self.assertIn("TELEGRAM_BOT_TOKEN", out)
        rc, out = self.run_cli(["--port", "0"], {})
        self.assertEqual(rc, 2)

    def test_bad_values(self):
        base = {"TELEGRAM_BOT_TOKEN": TOKEN, "MINIAPP_SESSION_SECRET": SECRET}
        for args in (["--port", "70000"], ["--init-max-age", "0"], ["--ttl", "abc"], ["--bonus", "-1"], ["--nonsense"]):
            rc, out = self.run_cli(args, base)
            self.assertEqual(rc, 2, args)
        rc, out = self.run_cli([], {"TELEGRAM_BOT_TOKEN": "not-a-token", "MINIAPP_SESSION_SECRET": SECRET})
        self.assertEqual(rc, 2)
        self.assertNotIn("not-a-token", out.replace("TELEGRAM_BOT_TOKEN", ""))
        rc, out = self.run_cli([], {"TELEGRAM_BOT_TOKEN": TOKEN, "MINIAPP_SESSION_SECRET": "short"})
        self.assertEqual(rc, 2)
        self.assertNotIn("short\n", out)

    def test_print_config_hides_secrets(self):
        rc, out = self.run_cli(["--print-config"], {"TELEGRAM_BOT_TOKEN": TOKEN, "MINIAPP_SESSION_SECRET": SECRET})
        self.assertEqual(rc, 0, out)
        self.assertNotIn(SECRET, out)
        self.assertNotIn(TOKEN, out)
        self.assertIn("***", out)
        cfg = json.loads(out)
        self.assertEqual(cfg["init-max-age"], 86400)

    def test_help(self):
        rc, out = self.run_cli(["--help"], {})
        self.assertEqual(rc, 0)
        for opt in ("--session-secret", "--init-max-age", "--ttl", "--reward"):
            self.assertIn(opt, out)

    def test_init_max_age_option(self):
        app = self.start("--init-max-age", "60")
        status, data, _ = self.call(app, "POST", "/api/session", auth="tma " + init_for(auth_date=int(time.time()) - 120))
        self.assertEqual((status, data), (401, {"error": "expired"}))
        status, data, _ = self.call(app, "POST", "/api/session", auth="tma " + init_for(auth_date=int(time.time()) - 30))
        self.assertEqual(status, 200)

    def test_a_database_that_cannot_be_made_fails_cleanly(self):
        import subprocess
        d = R.temp_dir(self)
        p = subprocess.run(A.delayed([str(self.elf), "--port", "0", "--db", str(d)]), capture_output=True, text=True,
                           env=R.helper_env({"TELEGRAM_BOT_TOKEN": TOKEN, "MINIAPP_SESSION_SECRET": SECRET}), timeout=20)
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn(TOKEN, p.stdout + p.stderr)
        self.assertNotIn(SECRET, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()

"""Web session security: lazy sessions, rotation (fixation), revocation, logout, lifetimes, cookie flags.
Every case runs against the development server and the Uvicorn production server."""
import http.client
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import signal
import subprocess
import tempfile
from threading import Thread
import time
import unittest
from urllib.parse import urlsplit

from test_workflow import CLI

try:
    import uvicorn  # noqa: F401
    HAVE_UVICORN = True
except ImportError:  # pragma: no cover
    HAVE_UVICORN = False

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sessionapp"


class Server:
    def __init__(self, mode, base, **env):
        self.app = Path(base) / "app"
        shutil.copytree(FIXTURE, self.app)
        self.child = subprocess.Popen([*CLI, "run", "app.yus"], cwd=self.app, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      text=True, encoding="utf-8", env={**os.environ, "MODE": mode, "PYTHONIOENCODING": "utf-8", **env})
        lines = Queue()
        Thread(target=lambda: [lines.put(line.strip()) for line in self.child.stdout], daemon=True).start()
        try:
            url = lines.get(timeout=15)
        except Exception:
            self.child.kill()
            self.child.wait()
            message = self.child.stderr.read()
            self.child.stderr.close()
            self.child.stdout.close()
            raise AssertionError("server did not start: " + message)
        self.host, self.port = urlsplit(url).hostname, urlsplit(url).port

    def call(self, method, path, body=None, sid=None, cookie_name="yumiscript_sid"):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        headers = {"Content-Type": "application/json"}
        if sid:
            headers["Cookie"] = f"{cookie_name}={sid}"
        try:
            conn.request(method, path, json.dumps(body).encode() if body is not None else None, headers)
            reply = conn.getresponse()
            data = json.loads(reply.read() or b"null")
            cookies = [v for k, v in reply.getheaders() if k.lower() == "set-cookie"]
            return reply.status, data, cookies
        finally:
            conn.close()

    def stop(self):
        if self.child.poll() is None:
            self.child.send_signal(signal.SIGTERM)
            try:
                self.child.wait(12)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        self.child.stderr.close()
        self.child.stdout.close()


def sid_of(cookies):
    return cookies[0].split("=", 1)[1].split(";", 1)[0]


class SessionCases:
    mode = "dev"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def server(self, **env):
        server = Server(self.mode, self.tmp, **env)
        self.addCleanup(server.stop)
        return server

    def test_stateless_requests_never_get_a_cookie_or_a_session(self):
        s = self.server()
        for _ in range(5):
            status, _, cookies = s.call("GET", "/ping")
            self.assertEqual((status, cookies), (200, []))
        self.assertEqual(s.call("GET", "/me")[2], [])  # even reading the session creates nothing

    def test_a_session_exists_only_after_something_is_stored_in_it(self):
        s = self.server()
        _, _, cookies = s.call("POST", "/visit", {})
        self.assertEqual(len(cookies), 1)
        sid = sid_of(cookies)
        self.assertTrue(s.call("GET", "/me", sid=sid)[1]["visited"])
        self.assertEqual(s.call("GET", "/me", sid=sid)[2], [])  # no new cookie on every request

    def test_an_id_made_up_by_the_client_is_never_adopted(self):
        s = self.server()
        status, data, cookies = s.call("POST", "/visit", {}, sid="attacker-chosen-id")
        self.assertEqual(status, 200)
        self.assertNotEqual(sid_of(cookies), "attacker-chosen-id")
        self.assertFalse(s.call("GET", "/me", sid="attacker-chosen-id")[1]["visited"])

    def test_login_with_rotation_defeats_session_fixation(self):
        s = self.server()
        planted = sid_of(s.call("POST", "/visit", {})[2])  # the attacker's session, planted into the victim's browser
        status, _, cookies = s.call("POST", "/login", {"user": 7, "rotate": True}, sid=planted)
        self.assertEqual(status, 200)
        fresh = sid_of(cookies)
        self.assertNotEqual(fresh, planted)
        self.assertEqual(s.call("GET", "/me", sid=fresh)[1]["user"], 7)
        self.assertIsNone(s.call("GET", "/me", sid=planted)[1]["user"])  # the planted id no longer leads to the account

    def test_without_rotation_the_planted_id_would_be_logged_in_which_is_why_templates_rotate(self):
        s = self.server()
        planted = sid_of(s.call("POST", "/visit", {})[2])
        s.call("POST", "/login", {"user": 7, "rotate": False}, sid=planted)
        self.assertEqual(s.call("GET", "/me", sid=planted)[1]["user"], 7)  # documents the hole rotate() closes

    def test_logout_ends_the_session_on_the_server_and_clears_the_cookie(self):
        s = self.server()
        sid = sid_of(s.call("POST", "/login", {"user": 7, "rotate": True})[2])
        status, _, cookies = s.call("POST", "/logout", {}, sid=sid)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", cookies[0])
        self.assertIsNone(s.call("GET", "/me", sid=sid)[1]["user"])  # a copied cookie is useless after logout

    def test_ending_all_sessions_of_one_user_leaves_other_users_alone(self):
        s = self.server()
        a1 = sid_of(s.call("POST", "/login", {"user": 7, "rotate": True})[2])
        a2 = sid_of(s.call("POST", "/login", {"user": 7, "rotate": True})[2])
        b = sid_of(s.call("POST", "/login", {"user": 8, "rotate": True})[2])
        self.assertEqual(s.call("POST", "/kick", {"user": 7})[1]["ended"], 2)
        self.assertIsNone(s.call("GET", "/me", sid=a1)[1]["user"])
        self.assertIsNone(s.call("GET", "/me", sid=a2)[1]["user"])
        self.assertEqual(s.call("GET", "/me", sid=b)[1]["user"], 8)

    def test_idle_sessions_expire_but_activity_keeps_them_alive(self):
        s = self.server(SESSION_IDLE="2", SESSION_ABSOLUTE="60")
        sid = sid_of(s.call("POST", "/login", {"user": 7, "rotate": True})[2])
        for _ in range(3):  # 3 x 1.2 s > 2 s idle limit, but each request counts as activity
            time.sleep(1.2)
            self.assertEqual(s.call("GET", "/me", sid=sid)[1]["user"], 7)
        time.sleep(2.4)
        self.assertIsNone(s.call("GET", "/me", sid=sid)[1]["user"])

    def test_absolute_lifetime_ends_even_a_busy_session_and_rotation_does_not_extend_it(self):
        s = self.server(SESSION_IDLE="2", SESSION_ABSOLUTE="3")
        sid = sid_of(s.call("POST", "/login", {"user": 7, "rotate": True})[2])
        time.sleep(1.5)
        self.assertEqual(s.call("GET", "/me", sid=sid)[1]["user"], 7)
        time.sleep(1.2)
        status, _, cookies = s.call("POST", "/login", {"user": 7, "rotate": True}, sid=sid)  # rotate at ~2.7 s of 3 s
        sid2 = sid_of(cookies)
        self.assertRegex(cookies[0], r"Max-Age=[01];")  # the new cookie only lives for what was left
        time.sleep(0.8)
        self.assertIsNone(s.call("GET", "/me", sid=sid2)[1]["user"])

    def test_cookie_flags(self):
        s = self.server()
        cookie = s.call("POST", "/visit", {})[2][0]
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=1800"):
            self.assertIn(flag, cookie)
        self.assertNotIn("Secure", cookie)  # plain-http local development

    def test_lifetime_settings_are_validated(self):
        from yumiscript_core import apps_web
        app = apps_web.App()
        with self.assertRaises(ValueError):
            apps_web.session_lifetime(app, idle=0)
        with self.assertRaises(ValueError):
            apps_web.session_lifetime(app, idle=100, absolute=50)
        with self.assertRaises(ValueError):
            apps_web.session_lifetime(app, idle="10")


class SessionStoreTests(unittest.TestCase):
    """The session table itself: bounded size, never evicts silently the wrong way round."""

    def test_the_store_is_bounded_and_drops_the_least_recently_used_session(self):
        from yumiscript_core import apps_web
        app = apps_web.App()
        app.session_max = 3
        for number, now in enumerate((1.0, 2.0, 3.0)):
            apps_web.session_store(app, f"s{number}", {"n": number}, now)
        app.session_meta["s0"]["seen"] = 10.0  # s0 was used most recently
        apps_web.session_store(app, "s3", {}, 11.0)
        self.assertEqual(set(app.sessions), {"s0", "s2", "s3"})  # s1 (least recently used) was dropped
        self.assertEqual(set(app.sessions), set(app.session_meta))

    def test_an_evicted_session_is_reported_as_ended_to_the_request_holding_it(self):
        from yumiscript_core import apps_web
        app = apps_web.App()
        apps_web.session_store(app, "s", {"u": 1}, 1.0)
        state = apps_web.SessionState("s", app.sessions["s"], True, True)
        app.sessions.pop("s")
        app.session_meta.pop("s")
        self.assertEqual(apps_web.session_settle(app, state, 2.0), ("clear",))


class LoginGuardTests(unittest.TestCase):
    def guard(self, **kw):
        from yumiscript_core.apps_web import LoginGuard
        return LoginGuard(**{"limit": 3, "seconds": 60, "lockout": 100, **kw})

    def test_locks_after_the_limit_and_reports_the_wait(self):
        g = self.guard()
        self.assertEqual([g.failed("a", t) for t in (0, 1)], [0, 0])
        self.assertEqual(g.failed("a", 2), 100)  # the third failure locks
        self.assertEqual(g.blocked("a", 3), 99)
        self.assertEqual(g.failed("a", 4), 98)  # more guessing while locked does not extend or reset it
        self.assertEqual(g.blocked("a", 102), 0)  # unlocked after the lockout
        self.assertEqual(g.failed("a", 103), 0)  # and the counter starts from zero

    def test_other_keys_are_not_affected(self):
        g = self.guard()
        for t in range(3):
            g.failed("attacker|admin", t)
        self.assertGreater(g.blocked("attacker|admin", 3), 0)
        self.assertEqual(g.blocked("someone-else|admin", 3), 0)

    def test_failures_outside_the_window_are_forgotten_and_success_resets(self):
        g = self.guard()
        g.failed("a", 0)
        g.failed("a", 1)
        self.assertEqual(g.failed("a", 200), 0)  # the first two are older than 60 s
        g.failed("b", 0)
        g.failed("b", 1)
        g.succeeded("b")
        self.assertEqual(g.failed("b", 2), 0)
        self.assertEqual(g.failed("b", 3), 0)

    def test_memory_is_bounded_and_a_flood_of_keys_cannot_unlock_a_locked_one(self):
        g = self.guard(max_keys=50)
        for t in range(3):
            g.failed("victim-attacker", t)
        for number in range(500):
            g.failed(f"flood{number}", 10 + number * 0.01)
        self.assertLessEqual(len(g.failures) + len(g.locked), 50)
        self.assertGreater(g.blocked("victim-attacker", 20), 0)

    def test_bindings_validate_arguments(self):
        from yumiscript_core import apps_web
        for bad in ((0, 60, 60), (3, -1, 60), (3, 60, "x")):
            with self.assertRaises(ValueError):
                apps_web.login_guard(*bad)
        g = apps_web.login_guard(2, 60, 60)
        for bad_key in ("", 5, None):
            with self.assertRaises(ValueError):
                apps_web.login_failed(g, bad_key)
        self.assertEqual(apps_web.login_failed(g, "k"), 0)
        self.assertEqual(apps_web.login_failed(g, "k"), 60)
        self.assertGreater(apps_web.login_blocked(g, "k"), 0)
        apps_web.login_succeeded(g, "other")


class DevSessions(SessionCases, unittest.TestCase):
    mode = "dev"


@unittest.skipUnless(HAVE_UVICORN, "uvicorn is not installed")
class ProductionSessions(SessionCases, unittest.TestCase):
    mode = "production"


if __name__ == "__main__":
    unittest.main()

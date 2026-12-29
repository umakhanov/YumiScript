"""Commercial demo service (template `platform`): created through the CLI, used end to end and attacked locally.

Fake bot token, local Telegram simulator, local payment simulator, local servers, no real money.
Not claimed: a real payment provider's signature format, a real Telegram client, a public server.
"""
from contextlib import closing, contextmanager, ExitStack
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time
import unittest
from urllib import error, parse, request

from yumiscript_core.apps_telegram import sign_init_data
from test_browser import chrome_path, free_port, sync_playwright, wait_http
from test_miniapp import Client, TOKEN, init_for
from test_telegram import simulator, sent, msg
from native_cli import cli, native
from pg_server import TempPostgres, available

SECRET = "platform-test-session-secret-0123456789"
HOOK = "webhook-secret-0123456789abcdef"
SIM_KEY = "paysim-key-0123456789abcdef"


def signature(body, stamp=None, secret=HOOK):
    stamp = str(int(time.time()) if stamp is None else stamp)
    return f"t={stamp},v1=" + hmac.new(secret.encode(), f"{stamp}.{body}".encode(), hashlib.sha256).hexdigest()


class Browserless:
    """Cookie-keeping HTTP client for the admin panel (no redirects followed)."""

    class _Stop(request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    def __init__(self, base):
        import http.cookiejar
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = request.build_opener(request.HTTPCookieProcessor(self.jar), self._Stop)

    def go(self, path, form=None):
        data = None if form is None else parse.urlencode(form).encode()
        try:
            with self.opener.open(request.Request(self.base + path, data=data), timeout=10) as reply:
                return reply.status, reply.read().decode(), reply.headers
        except error.HTTPError as exc:
            return exc.code, exc.read().decode(), exc.headers

    def csrf(self, path="/admin"):
        return re.search(r'name="csrf" value="([0-9a-f]+)"', self.go(path)[1]).group(1)


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.project = self.base / "shop"
        cli("init", str(self.project), "--template", "platform", cwd=self.base)
        self.db = self.base / "platform.sqlite"

    def env(self, **extra):
        return {**os.environ, "TELEGRAM_BOT_TOKEN": TOKEN, "YUMI_SESSION_SECRET": SECRET, "YUMI_DB": str(self.db),
                "DATABASE_URL": "", "PAY_WEBHOOK_SECRET": HOOK, "PAYSIM_API_KEY": SIM_KEY, "TELEGRAM_ADMIN_IDS": "1",
                "MINIAPP_URL": "https://shop.example.test/app/", **extra}

    @contextmanager
    def process(self, args, env, ready_url=None):
        with subprocess.Popen([*native(), *args], cwd=self.project, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8") as child:
            try:
                if ready_url:
                    wait_http(ready_url, 90)
                yield child
            finally:
                child.terminate()
                try:
                    child.wait(10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                child.stdout.close()
                child.stderr.close()

    @contextmanager
    def service(self, telegram_url="http://127.0.0.1:9", **extra):
        """Web + payment simulator wired together. Yields (client, base_url, sim_url)."""
        web, sim = free_port(), free_port()
        env = self.env(YUMI_PORT=str(web), PAYSIM_PORT=str(sim), PAYSIM_URL=f"http://127.0.0.1:{sim}",
                       PLATFORM_WEBHOOK_URL=f"http://127.0.0.1:{web}/webhooks/pay", TELEGRAM_API_URL=telegram_url, **extra)
        with ExitStack() as stack:
            stack.enter_context(self.process(["run", "src/paysim.yus"], env))
            stack.enter_context(self.process(["run"], env, f"http://127.0.0.1:{web}/health"))
            time.sleep(0.5)
            yield Client(f"http://127.0.0.1:{web}"), f"http://127.0.0.1:{web}", f"http://127.0.0.1:{sim}"

    def rows(self, sql, *args):
        with closing(sqlite3.connect(self.db)) as con:
            con.row_factory = sqlite3.Row
            return [dict(r) for r in con.execute(sql, args)]

    def sql(self, sql, *args):
        with closing(sqlite3.connect(self.db)) as con:
            con.execute(sql, args)
            con.commit()

    def panel_code(self, user_id, name="Staff"):
        """Ask the bot for /panel exactly as an employee would; returns the message text."""
        updates = [msg(1, user_id, "/start"), msg(2, user_id, "/panel")]
        with simulator(updates) as (url, fake):
            env = self.env(YUMI_ROLE="bot", TELEGRAM_API_URL=url)
            with self.process(["run", "src/bot.yus"], env):
                end = time.monotonic() + 60
                while time.monotonic() < end and len(sent(fake)) < 2:
                    time.sleep(0.05)
                time.sleep(0.3)
            texts = [call["text"] for call in sent(fake)]
        return texts[-1]


def order_for(api, token, plan="basic"):
    status, text, _ = api.call("/api/orders", "POST", {"plan": plan}, token)
    assert status == 201, text
    return json.loads(text)


class TemplateTests(Base):
    def test_files_example_and_own_tests(self):
        for name in ("README.md", "env.example", "src/api.yus", "src/admin.yus", "src/bot.yus", "src/paysim.yus",
                     "src/backup.yus", "src/client.yus", "src/tables.yus", "tests/test_project.yus"):
            self.assertTrue((self.project / name).is_file(), name)
        self.assertEqual([str(p) for p in self.project.rglob("*") if p.suffix in (".sql", ".js", ".css", ".html")], [], "a project is YumiScript only")
        example = (self.project / "env.example").read_text(encoding="utf-8")
        self.assertNotRegex(example, r"\d{6,}:[A-Za-z0-9_-]{20,}")
        self.assertIn("1/1 passed", cli("test", cwd=self.project).stdout)


class FlowTests(Base):
    def test_buy_pay_decline_retry_and_double_delivery(self):
        with simulator() as (tg_url, fake), self.service(tg_url) as (api, _, _):
            token = api.login(7)
            self.assertEqual(json.loads(api.call("/plans")[1])[0]["price_minor"], 49900)
            order = order_for(api, token)
            self.assertEqual((order["status"], order["price"]), ("new", "499.00 RUB"))
            # declined card: order is "failed" and can be retried
            status, text, _ = api.call(f"/api/orders/{order['id']}/pay", "POST", {"card": "4000000000000002"}, token)
            self.assertEqual((status, json.loads(text)["status"]), (200, "failed"))
            # no consent yet: nothing may be sent to the person
            status, text, _ = api.call(f"/api/orders/{order['id']}/pay", "POST", {"deliver_twice": True}, token)
            self.assertEqual(json.loads(text)["status"], "paid")
            self.assertEqual(sent(fake), [])
            self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM payment_events WHERE kind='payment.succeeded'")[0]["n"], 1)
            # a paid order cannot be paid again
            self.assertEqual(api.call(f"/api/orders/{order['id']}/pay", "POST", {}, token)[0], 409)
            # consent on: the next payment produces exactly one message even if delivered twice
            self.assertEqual(api.call("/api/consent", "POST", {"on": True}, token)[0], 200)
            second = order_for(api, token, "pro")
            api.call(f"/api/orders/{second['id']}/pay", "POST", {"deliver_twice": True}, token)
            messages = sent(fake)
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0]["chat_id"], 7)
            self.assertIn("1499.00 RUB", messages[0]["text"])
            # consent off again: silence
            api.call("/api/consent", "POST", {"on": False}, token)
            third = order_for(api, token)
            api.call(f"/api/orders/{third['id']}/pay", "POST", {}, token)
            self.assertEqual(len(sent(fake)), 1)
            self.assertEqual(json.loads(api.call("/api/orders", token=token)[1])[0]["status"], "paid")

    def test_state_survives_restart(self):
        with self.service() as (api, _, _):
            token = api.login(7)
            order = order_for(api, token)
            api.call(f"/api/orders/{order['id']}/pay", "POST", {}, token)
        with self.service() as (api, _, _):
            rows = json.loads(api.call("/api/orders", token=api.login(7))[1])
            self.assertEqual([(r["id"], r["status"]) for r in rows], [(order["id"], "paid")])

    def test_site_and_health(self):
        with self.service() as (api, _, _):
            status, text, headers = api.call("/")
            self.assertEqual(status, 200)
            self.assertIn("499\u00a0₽", text)          # a page for people; the amount of an order stays 499.00 RUB
            self.assertIn("frame-ancestors", headers.get("Content-Security-Policy", ""))
            self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"].split("style-src")[0])


class WebhookAttackTests(Base):
    def paid_order(self, api, token="x"):
        return order_for(api, api.login(7))

    def post(self, api, event, header=None, body=None):
        raw = body if body is not None else json.dumps(event)
        head = {"X-Pay-Signature": header if header is not None else signature(raw)}
        return api.call("/webhooks/pay", "POST", raw=raw.encode(), headers=head)[0:2]

    def event(self, order, **over):
        return {"event_id": "evt_" + os.urandom(6).hex(), "type": "payment.succeeded", "order_id": order["id"],
                "amount_minor": order["amount_minor"], "currency": order["currency"], "payment_ref": "pay_x", **over}

    def status_of(self, order):
        return self.rows("SELECT status FROM orders WHERE id=?", order["id"])[0]["status"]

    def test_forged_old_future_and_tampered_signatures_change_nothing(self):
        with self.service() as (api, _, _):
            order = self.paid_order(api)
            good = self.event(order)
            raw = json.dumps(good)
            cases = {
                "missing": (None, raw, 401), "empty": ("", raw, 401), "garbage": ("hello", raw, 401),
                "wrong secret": (signature(raw, secret="another-secret-0123456789"), raw, 401),
                "old": (signature(raw, time.time() - 400), raw, 401),
                "future": (signature(raw, time.time() + 3600), raw, 401),
                "other body": (signature(raw), raw.replace("pay_x", "pay_y"), 401),
                "short proof": (f"t={int(time.time())},v1=abcd", raw, 401),
                "huge stamp": (f"t={'9' * 40},v1={'a' * 64}", raw, 401),
            }
            for name, (header, body, expected) in cases.items():
                with self.subTest(name):
                    if header is None:
                        status = api.call("/webhooks/pay", "POST", raw=body.encode())[0]
                    else:
                        status = self.post(api, good, header, body)[0]
                    self.assertEqual(status, expected)
            self.assertEqual(self.status_of(order), "new")

    def test_valid_event_idempotency_amount_currency_and_unknown_order(self):
        with self.service() as (api, _, _):
            order = self.paid_order(api)
            self.assertEqual(self.post(api, self.event(order, amount_minor=1))[0], 422)
            self.assertEqual(self.post(api, self.event(order, currency="USD"))[0], 422)
            self.assertEqual(self.post(api, self.event(order, order_id=99999))[0], 404)
            self.assertEqual(self.status_of(order), "new")
            for bad in ({"type": "payment.refunded"}, {"amount_minor": "499"}, {"event_id": ""}, {"currency": "RUBLES"}, {"order_id": None}):
                with self.subTest(bad):
                    self.assertEqual(self.post(api, self.event(order, **bad))[0], 400)
            self.assertEqual(self.post(api, "not json", body="not json")[0], 400)
            good = self.event(order)
            self.assertEqual(self.post(api, good), (200, '{"status": "paid"}'))
            self.assertEqual(self.post(api, good), (200, '{"status": "duplicate"}'))
            # a late "failed" for an already paid order must not undo the payment
            self.assertEqual(self.post(api, self.event(order, type="payment.failed"))[0], 200)
            self.assertEqual(self.status_of(order), "paid")
            self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM payment_events WHERE event_id=?", good["event_id"])[0]["n"], 1)

    def test_concurrent_delivery_of_one_event_applies_once(self):
        from concurrent.futures import ThreadPoolExecutor
        with self.service() as (api, _, _):
            order = self.paid_order(api)
            good = self.event(order)
            with ThreadPoolExecutor(8) as pool:
                results = list(pool.map(lambda _: self.post(api, good)[0], range(8)))
            self.assertEqual(set(results), {200})
            self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM payment_events")[0]["n"], 1)
            self.assertEqual(self.status_of(order), "paid")


class UserApiAttackTests(Base):
    def test_authorization_ownership_and_server_side_price(self):
        with self.service() as (api, _, _):
            alice, mallory = api.login(7), api.login(8)
            order = order_for(api, alice)
            for path, method in ((f"/api/orders/{order['id']}", "GET"), (f"/api/orders/{order['id']}/pay", "POST")):
                self.assertEqual(api.call(path, method, {}, mallory)[0], 404)
                self.assertEqual(api.call(path, method, {}, None)[0], 401)
            self.assertEqual(api.call("/api/orders", token=mallory)[1], "[]")
            # the price comes from the catalogue, never from the request
            status, text, _ = api.call("/api/orders", "POST", {"plan": "pro", "price_minor": 1, "amount_minor": 1, "currency": "USD"}, alice)
            self.assertEqual((status, json.loads(text)["amount_minor"], json.loads(text)["currency"]), (201, 149900, "RUB"))
            self.assertEqual(api.call("/api/orders", "POST", {"plan": "free"}, alice)[0], 404)
            self.assertEqual(api.call("/api/orders", "POST", {"plan": 5}, alice)[0], 400)
            self.assertEqual(api.call("/api/orders", "POST", {}, alice)[0], 400)
            self.assertEqual(api.call("/api/consent", "POST", {"on": "yes"}, alice)[0], 400)
            self.assertEqual(api.call("/api/orders/abc", token=alice)[0], 404)
            self.assertEqual(api.call("/api/orders/" + "9" * 40, token=alice)[0], 404)
            self.assertEqual(api.call("/api/orders/1%20OR%201=1", token=alice)[0], 404)
            # a user cannot grant themselves a role through any API field
            api.call("/api/consent", "POST", {"on": True, "role": "admin"}, alice)
            self.assertEqual(json.loads(api.call("/api/me", token=alice)[1])["role"], "user")
            self.assertEqual(Browserless(api.base).go("/admin")[0], 303)

    def test_card_numbers_and_secrets_never_reach_the_log_or_database(self):
        with self.service() as (api, _, _):
            token = api.login(7)
            order = order_for(api, token)
            api.call(f"/api/orders/{order['id']}/pay", "POST", {"card": "4242424242424242"}, token)
        dump = json.dumps(self.rows("SELECT * FROM orders") + self.rows("SELECT * FROM audit") + self.rows("SELECT * FROM payment_events"))
        for secret in ("4242424242424242", HOOK, SIM_KEY, TOKEN, SECRET):
            self.assertNotIn(secret, dump)

    def test_paysim_rejects_unauthorised_charges(self):
        with self.service() as (api, _, sim):
            raw = json.dumps({"order_id": 1, "amount_minor": 1, "currency": "RUB", "card": "4242"}).encode()
            for header in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}):
                req = request.Request(sim + "/charge", data=raw, method="POST", headers={"Content-Type": "application/json", **header})
                with self.assertRaises(error.HTTPError) as caught:
                    request.urlopen(req, timeout=10)
                self.assertEqual(caught.exception.code, 401)
                caught.exception.close()


class SessionSecurityTests(Base):
    def test_initdata_is_single_use_and_logout_revokes_tokens_in_the_commercial_api(self):
        with self.service() as (api, _, _):
            captured = init_for(7)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": captured})[0], 200)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": captured})[0], 401)  # replay of a captured copy
            phone, laptop = api.login(7), api.login(7)
            order = order_for(api, laptop)
            self.assertEqual(api.call("/api/logout", "POST", {}, phone)[0], 200)
            self.assertEqual(api.call("/api/orders", token=phone)[0], 401)
            self.assertEqual(api.call(f"/api/orders/{order['id']}", token=laptop)[0], 200)
            self.assertEqual(api.call("/api/logout-all", "POST", {}, laptop)[0], 200)
            self.assertEqual(api.call("/api/orders", token=laptop)[0], 401)
            self.assertEqual(api.call("/api/orders", token=api.login(7))[0], 200)  # a new sign-in works again

    def test_tokens_stay_revoked_after_the_service_restarts(self):
        with self.service() as (api, _, _):
            token = api.login(7)
            api.call("/api/logout", "POST", {}, token)
            used = init_for(9)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": used})[0], 200)
        with self.service() as (api, _, _):
            self.assertEqual(api.call("/api/orders", token=token)[0], 401)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": used})[0], 401)


class AdminTests(Base):
    def login_as(self, panel, user_id, code=None):
        code = code or re.search(r": (\w+)", self.panel_code(user_id)).group(1)
        return panel.go("/admin/login", {"user_id": str(user_id), "code": code})

    def test_staff_login_roles_csrf_refund_and_audit(self):
        with self.service() as (api, base, _):
            customer = api.login(7)
            order = order_for(api, customer)
            api.call(f"/api/orders/{order['id']}/pay", "POST", {}, customer)
            api.login(2)  # becomes a manager below
            self.sql("UPDATE users SET role='manager' WHERE id=2")

            anonymous = Browserless(base)
            self.assertEqual(anonymous.go("/admin")[0], 303)
            self.assertEqual(anonymous.go("/admin/orders")[0], 303)
            self.assertEqual(anonymous.go("/admin/refund", {"id": "1"})[0], 401)

            # a plain customer gets no code and cannot log in with a guessed one
            self.assertIn("сотрудников", self.panel_code(7))
            self.assertEqual(self.login_as(anonymous, 7, "00000000")[0], 403)

            manager = Browserless(base)
            self.assertEqual(self.login_as(manager, 2)[0], 303)
            self.assertEqual(manager.go("/admin")[0], 200)
            self.assertIn("RUB", manager.go("/admin")[1])
            token = manager.csrf()
            self.assertEqual(manager.go("/admin/refund", {"id": str(order["id"]), "csrf": token})[0], 403)
            self.assertEqual(manager.go("/admin/role", {"id": "7", "role": "admin", "csrf": token})[0], 403)
            self.assertEqual(manager.go("/admin/settings", {"welcome": "x", "csrf": token})[0], 403)
            self.assertNotIn('action="/admin/refund"', manager.go("/admin/orders")[1])

            admin = Browserless(base)
            self.assertEqual(self.login_as(admin, 1)[0], 303)
            csrf = admin.csrf()
            self.assertEqual(admin.go("/admin/refund", {"id": str(order["id"])})[0], 403)                      # no token
            self.assertEqual(admin.go("/admin/refund", {"id": str(order["id"]), "csrf": "0" * 32})[0], 403)    # wrong token
            self.assertEqual(admin.go("/admin/refund", {"id": "abc", "csrf": csrf})[0], 400)
            self.assertEqual(admin.go("/admin/refund", {"id": str(order["id"]), "csrf": csrf})[0], 303)
            self.assertEqual(admin.go("/admin/refund", {"id": str(order["id"]), "csrf": csrf})[0], 409)        # only paid orders
            self.assertEqual(self.rows("SELECT status FROM orders")[0]["status"], "refunded")
            # roles: valid change works, bad role and the last admin are protected
            self.assertEqual(admin.go("/admin/role", {"id": "7", "role": "manager", "csrf": csrf})[0], 303)
            self.assertEqual(admin.go("/admin/role", {"id": "7", "role": "root", "csrf": csrf})[0], 409)
            self.assertEqual(admin.go("/admin/role", {"id": "1", "role": "user", "csrf": csrf})[0], 409)
            # settings are validated and appear in the bot welcome
            self.assertEqual(admin.go("/admin/settings", {"welcome": "", "csrf": csrf})[0], 400)
            self.assertEqual(admin.go("/admin/settings", {"welcome": "Привет, <b>друг</b>", "csrf": csrf})[0], 303)
            page = admin.go("/admin/settings")[1]
            self.assertIn("&lt;b&gt;", page)
            self.assertNotIn("<b>друг", page)
            log = admin.go("/admin/audit")[1]
            for action in ("login", "refund", "role", "setting"):
                self.assertIn(action, log)
            # logout really ends the session
            self.assertEqual(admin.go("/admin/logout", {"csrf": csrf})[0], 303)
            self.assertEqual(admin.go("/admin")[0], 303)

    def test_login_code_single_use_expiry_and_bruteforce_lockout(self):
        with self.service() as (api, base, _):
            api.login(1)
            real = re.search(r": (\w+)", self.panel_code(1)).group(1)
            for _ in range(5):
                self.assertEqual(Browserless(base).go("/admin/login", {"user_id": "1", "code": "badbadba"})[0], 403)
            # five wrong tries burn the code: even the right one no longer works
            self.assertEqual(Browserless(base).go("/admin/login", {"user_id": "1", "code": real})[0], 403)
            fresh = re.search(r": (\w+)", self.panel_code(1)).group(1)
            panel = Browserless(base)
            self.assertEqual(panel.go("/admin/login", {"user_id": "1", "code": fresh})[0], 303)
            self.assertEqual(Browserless(base).go("/admin/login", {"user_id": "1", "code": fresh})[0], 403)   # single use
            expired = re.search(r": (\w+)", self.panel_code(1)).group(1)
            self.sql("UPDATE login_codes SET expires = 1")
            self.assertEqual(Browserless(base).go("/admin/login", {"user_id": "1", "code": expired})[0], 403)
            self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM login_codes WHERE code_hash=?", expired)[0]["n"], 0)  # only a hash is stored

    @staticmethod
    def sid(panel):
        found = [c.value for c in panel.jar if c.name == "yumiscript_sid"]
        return found[0] if found else None

    def raw_get(self, base, path, sid):
        class Stop(request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        req = request.Request(base + path, headers={"Cookie": f"yumiscript_sid={sid}"})
        try:
            with request.build_opener(Stop).open(req, timeout=10) as reply:
                return reply.status
        except error.HTTPError as exc:
            exc.close()
            return exc.code

    def test_anonymous_visitors_get_no_cookie_and_no_server_session(self):
        with self.service() as (api, base, _):
            for path in ("/admin/login", "/health", "/api/plans"):
                request_ = request.Request(base + path)
                try:
                    with request.urlopen(request_, timeout=10) as reply:
                        headers = reply.headers
                except error.HTTPError as exc:
                    headers = exc.headers
                    exc.close()
                self.assertIsNone(headers.get("Set-Cookie"), path)

    def test_every_login_gets_a_new_session_id_and_the_old_one_dies(self):
        with self.service() as (api, base, _):
            api.login(1)
            panel = Browserless(base)
            self.assertEqual(self.login_as(panel, 1)[0], 303)
            first = self.sid(panel)
            self.assertEqual(self.raw_get(base, "/admin", first), 200)
            self.assertEqual(self.login_as(panel, 1)[0], 303)  # logging in again from the same browser
            second = self.sid(panel)
            self.assertNotEqual(first, second)
            self.assertEqual(self.raw_get(base, "/admin", second), 200)
            self.assertEqual(self.raw_get(base, "/admin", first), 303)  # the id used before login no longer opens the panel

    def test_a_copied_session_cookie_is_useless_after_logout(self):
        with self.service() as (api, base, _):
            api.login(1)
            panel = Browserless(base)
            self.assertEqual(self.login_as(panel, 1)[0], 303)
            stolen = self.sid(panel)
            csrf = panel.csrf()
            self.assertEqual(panel.go("/admin/logout", {"csrf": csrf})[0], 303)
            self.assertEqual(self.raw_get(base, "/admin", stolen), 303)

    def test_demoting_a_staff_member_closes_their_open_sessions_at_once(self):
        with self.service() as (api, base, _):
            api.login(1)
            api.login(2)
            self.sql("UPDATE users SET role='manager' WHERE id=2")
            manager, admin = Browserless(base), Browserless(base)
            self.assertEqual(self.login_as(manager, 2)[0], 303)
            self.assertEqual(manager.go("/admin")[0], 200)
            self.assertEqual(self.login_as(admin, 1)[0], 303)
            self.assertEqual(admin.go("/admin/role", {"id": "2", "role": "user", "csrf": admin.csrf()})[0], 303)
            self.assertEqual(manager.go("/admin")[0], 303)  # the manager is out immediately, not at the end of a 30-minute session

    def test_login_endpoint_is_rate_limited_and_input_is_safe(self):
        with self.service() as (api, base, _):
            panel = Browserless(base)
            codes = [panel.go("/admin/login", {"user_id": "1' OR '1'='1", "code": "x"})[0] for _ in range(14)]
            self.assertEqual(set(codes[:10]), {403})
            self.assertIn(429, codes[10:])
            self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM users")[0]["n"], 0)

    def test_html_in_names_is_escaped_in_the_panel(self):
        with self.service() as (api, base, _):
            api.call("/api/auth", "POST", {"init_data": init_for(7, name="<script>alert(1)</script>")})
            self.sql("UPDATE users SET role='manager' WHERE id=7")
            panel = Browserless(base)
            self.assertEqual(self.login_as(panel, 7)[0], 303)
            page = panel.go("/admin/users")[1]
            self.assertNotIn("<script>alert", page)
            self.assertIn("&lt;script&gt;", page)


class BotTests(Base):
    def test_start_buttons_consent_group_chat_and_idempotent_redelivery(self):
        updates = [msg(1, 5, "/start"), msg(2, 5, "/subscribe"), msg(3, 5, "/subscribe", chat_type="group"),
                   msg(3, 5, "/subscribe", chat_type="group"), msg(4, 5, "/unsubscribe")]
        with simulator(updates) as (url, fake):
            env = self.env(YUMI_ROLE="bot", TELEGRAM_API_URL=url)
            with self.process(["run", "src/bot.yus"], env):
                end = time.monotonic() + 60
                while time.monotonic() < end and len(sent(fake)) < 3:
                    time.sleep(0.05)
                time.sleep(0.5)
            first = sent(fake)[0]
            self.assertEqual(first["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"], "https://shop.example.test/app/")
            texts = [call["text"] for call in sent(fake)]
            self.assertEqual(sum("включены" in t for t in texts), 1)       # the group command is ignored
            self.assertEqual(sum("выключены" in t for t in texts), 1)
        self.assertEqual(self.rows("SELECT consent FROM users WHERE id=5")[0]["consent"], 0)


class BackupTests(Base):
    def test_backup_and_restore_keep_orders(self):
        with self.service() as (api, _, _):
            token = api.login(7)
            order = order_for(api, token)
            api.call(f"/api/orders/{order['id']}/pay", "POST", {}, token)
        folder = self.base / "backups"
        folder.mkdir()
        result = subprocess.run([*native(), "run", "src/backup.yus"], cwd=self.project, env=self.env(BACKUP_DIR=str(folder)),
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        copies = list(folder.glob("platform-*.bak"))
        self.assertEqual(len(copies), 1)
        self.db.unlink()
        copies[0].rename(self.db)
        self.assertEqual(self.rows("SELECT status FROM orders")[0]["status"], "paid")


@unittest.skipIf(sync_playwright is None or chrome_path() is None, "Playwright or Chromium is unavailable")
class MiniAppPageTests(Base):
    """src/client.yus in Chromium with a stand-in for Telegram.WebApp (a real Telegram client is NOT involved)."""

    def test_buy_decline_pay_and_consent_on_the_screen(self):
        with self.service() as (_, base, _), sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox"])
            try:
                context = browser.new_context(viewport={"width": 360, "height": 700})
                context.route("https://telegram.org/**", lambda route: route.fulfill(body="", content_type="application/javascript"))
                data = sign_init_data(TOKEN, {"id": 31, "first_name": "Мария"}, int(time.time()), {"query_id": "AAHpage"})
                context.add_init_script("window.Telegram={WebApp:{initData:%s,colorScheme:'light',themeParams:{},ready(){},expand(){},onEvent(){}}};" % json.dumps(data))
                page = context.new_page()
                problems = []
                page.on("pageerror", lambda e: problems.append(str(e)))
                page.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None)
                page.goto(base + "/app")                                       # goes on to /app/
                page.wait_for_selector(".plan >> text=499\u00a0₽")
                page.click(".plan >> text=Купить")
                page.wait_for_selector(".order >> text=ожидает оплаты")
                page.click("text=Тест: отказ")
                page.wait_for_selector(".order >> text=отклонён")
                page.click("text=Оплатить (тест)")
                page.wait_for_selector(".order >> text=оплачен")
                self.assertEqual(page.locator(".order button").count(), 0)     # a paid order cannot be paid again
                page.click("nav button >> text=Профиль")
                page.wait_for_selector("text=Привет, Мария!")
                page.check("input[type=checkbox]")
                end = time.monotonic() + 10
                while time.monotonic() < end and self.rows("SELECT consent FROM users WHERE id=31")[0]["consent"] != 1:
                    time.sleep(0.05)
                self.assertEqual(self.rows("SELECT consent FROM users WHERE id=31")[0]["consent"], 1)
                page.reload()                                                  # the signed data counts once: the tab kept its token
                page.click("nav button >> text=Заказы")
                page.wait_for_selector(".order >> text=оплачен")
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 360)
                self.assertEqual(problems, [])
            finally:
                browser.close()


@unittest.skipIf(available(), "PostgreSQL is not available")
class PostgresPlatformTests(Base):
    def test_whole_flow_on_real_postgresql(self):
        import psycopg
        with TempPostgres() as server:
            url = server.create_database("platform")
            with self.service(DATABASE_URL=url) as (api, _, _):
                token = api.login(7)
                order = order_for(api, token)
                status, text, _ = api.call(f"/api/orders/{order['id']}/pay", "POST", {"deliver_twice": True}, token)
                self.assertEqual(json.loads(text)["status"], "paid")
                raw = json.dumps({"event_id": "evt_dup", "type": "payment.succeeded", "order_id": order["id"],
                                  "amount_minor": 49900, "currency": "RUB", "payment_ref": "r"})
                for _ in range(2):
                    api.call("/webhooks/pay", "POST", raw=raw.encode(), headers={"X-Pay-Signature": signature(raw)})
            with psycopg.connect(url) as con:
                self.assertEqual(con.execute("SELECT status FROM orders").fetchone()[0], "paid")
                self.assertEqual(con.execute("SELECT COUNT(*) FROM payment_events").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()

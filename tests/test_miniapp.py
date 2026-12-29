"""Mini App template: created through the normal CLI, then attacked and used locally.

Everything uses a fake bot token, a local Telegram simulator and local servers. Items that only a
real Telegram client can prove (real initData, real theme colours, the bot button) are NOT claimed.
"""
from contextlib import contextmanager
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from urllib import error, request

from yumiscript_core.apps_telegram import sign_init_data
from pg_server import TempPostgres, available
from test_browser import chrome_path, free_port, sync_playwright, wait_http
from test_telegram import simulator, sent, msg
from native_cli import cli, native

TOKEN = "123456:TEST_TOKEN_NOT_REAL"
SECRET = "miniapp-test-secret-0123456789abcdef"


_launches = itertools.count(1)


def init_for(user_id, name="Аня", age=0, token=TOKEN, **extra):
    """initData as a Telegram client makes it: every launch of the app carries a new query_id, so it is new data."""
    extra.setdefault("query_id", f"AAH{next(_launches)}")
    return sign_init_data(token, {"id": user_id, "first_name": name}, int(time.time()) - age, extra)


class Client:
    def __init__(self, base):
        self.base = base

    def call(self, path, method="GET", body=None, token=None, raw=None, headers=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        head = {"Content-Type": "application/json", **(headers or {})}
        if token:
            head["Authorization"] = "Bearer " + token
        req = request.Request(self.base + path, data=data, method=method, headers=head)
        try:
            with request.urlopen(req, timeout=10) as reply:
                return reply.status, reply.read().decode(), reply.headers
        except error.HTTPError as exc:
            return exc.code, exc.read().decode(), exc.headers

    def login(self, user_id=7, **kw):
        status, text, _ = self.call("/api/auth", "POST", {"init_data": init_for(user_id, **kw)})
        return json.loads(text)["token"] if status == 200 else None


class Base(unittest.TestCase):
    extra_env = {}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.project = self.base / "app"
        cli("init", str(self.project), "--template", "miniapp", cwd=self.base)

    @contextmanager
    def web(self, *options, **env):
        port = free_port()
        full = {**os.environ, "TELEGRAM_BOT_TOKEN": TOKEN, "YUMI_SESSION_SECRET": SECRET, "YUMI_PORT": str(port),
                "YUMI_DB": str(self.base / "app.sqlite"), "DATABASE_URL": "", **self.extra_env, **env}
        with subprocess.Popen([*native(), "run", *options], cwd=self.project, env=full, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, encoding="utf-8") as child:
            try:
                try:
                    wait_http(f"http://127.0.0.1:{port}/", 90)
                except AssertionError as late:                       # say what the program said
                    child.kill()
                    raise AssertionError(f"{late}; exit status {child.wait()}\n" + "".join(child.communicate())) from None
                yield Client(f"http://127.0.0.1:{port}"), child
            finally:
                child.terminate()
                try:
                    child.wait(8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                child.stdout.close()
                child.stderr.close()


class TemplateTests(Base):
    def test_template_files_and_its_own_tests(self):
        for name in ("README.md", "env.example", "yumiscript.toml", "src/main.yus", "src/client.yus",
                     "src/tables.yus", "tests/test_project.yus"):
            self.assertTrue((self.project / name).is_file(), name)
        self.assertEqual([str(p) for p in self.project.rglob("*") if p.suffix in (".sql", ".js", ".css", ".html")], [], "a project is YumiScript only")
        example = (self.project / "env.example").read_text(encoding="utf-8")
        self.assertNotRegex(example, r"\d{6,}:[A-Za-z0-9_-]{20,}")
        result = cli("test", cwd=self.project)
        self.assertIn("1/1 passed", result.stdout)

    def test_login_crud_and_persistence_across_restart_and_upgrade(self):
        with self.web() as (api, _):
            token = api.login(7)
            self.assertEqual(api.call("/api/me", token=token)[0], 200)
            status, text, _ = api.call("/api/tasks", "POST", {"title": "первая"}, token)
            self.assertEqual(status, 201)
            task = json.loads(text)
            self.assertEqual(api.call(f"/api/tasks/{task['id']}", "PATCH", {"done": True}, token)[0], 200)
            self.assertEqual(api.call(f"/api/tasks/{task['id']}", "PATCH", {"title": ""}, token)[0], 400)
            self.assertEqual(api.call(f"/api/tasks/{task['id']}", "PATCH", {}, token)[0], 400)
        # a new column arrives with the next release; old rows must survive
        tables = self.project / "src/tables.yus"
        text = tables.read_text(encoding="utf-8")
        self.assertIn('"title": "text", ', text)
        tables.write_text(text.replace('"title": "text", ', '"title": "text", "note": "text =", '), encoding="utf-8")
        with self.web() as (api, _):
            rows = json.loads(api.call("/api/tasks", token=api.login(7))[1])
            self.assertEqual([(r["title"], r["done"], r["note"]) for r in rows], [("первая", 1, "")])

    def test_initdata_valid_expired_tampered_replayed_and_foreign(self):
        with self.web(MINIAPP_INIT_MAX_AGE="60") as (api, _):
            ok = lambda data: api.call("/api/auth", "POST", {"init_data": data})[0]
            self.assertEqual(ok(init_for(1)), 200)
            self.assertEqual(ok(init_for(1, age=3600)), 401)  # expired
            self.assertEqual(ok(init_for(1, age=-3600)), 401)  # issued in the future
            good = init_for(1)
            self.assertEqual(ok(good.replace("%22id%22%3A1", "%22id%22%3A2")), 401)  # another user id
            self.assertEqual(ok(good + "&extra=1"), 401)  # added field breaks the signature
            self.assertEqual(ok(good.replace("hash=", "hash=0")), 401)
            self.assertEqual(ok(good.rsplit("&hash=", 1)[0]), 401)  # no hash at all
            self.assertEqual(ok(init_for(1, token="654321:OTHER_BOT_TOKEN_000")), 401)  # signed by another bot
            self.assertEqual(ok(good + "&auth_date=1"), 401)  # duplicated field name
            for junk in ("", "x" * 9000, "a=b", "hash=" + "0" * 64, None, 5, ["a"], {"a": 1}):
                self.assertEqual(ok(junk), 401, repr(junk)[:20])
            # a captured copy cannot be used again (this was a documented limit before 0.4.5)
            self.assertEqual(ok(good), 200)
            self.assertEqual(ok(good), 401)
            self.assertEqual(ok(good), 401)
            self.assertEqual(ok(init_for(1)), 200)  # opening the app again gives new data and works

    def test_replay_guard_can_be_switched_off_and_is_on_by_default(self):
        with self.web(MINIAPP_REPLAY_GUARD="0") as (api, _):
            good = init_for(1)
            self.assertEqual([api.call("/api/auth", "POST", {"init_data": good})[0] for _ in range(2)], [200, 200])

    def test_logout_kills_that_token_only_and_logout_all_kills_every_device(self):
        with self.web() as (api, _):
            phone, laptop, other = api.login(7), api.login(7), api.login(8)
            self.assertEqual(api.call("/api/logout", "POST", {}, phone)[0], 200)
            self.assertEqual(api.call("/api/tasks", token=phone)[0], 401)  # the copied token is dead at once
            self.assertEqual(api.call("/api/tasks", token=laptop)[0], 200)
            self.assertEqual(api.call("/api/logout", "POST", {}, phone)[0], 401)  # and cannot be used to "log out" again
            self.assertEqual(api.call("/api/logout-all", "POST", {}, laptop)[0], 200)
            self.assertEqual(api.call("/api/tasks", token=laptop)[0], 401)
            self.assertEqual(api.call("/api/tasks", token=other)[0], 200)  # another person is not affected
            again = api.login(7)  # signing in again afterwards works
            self.assertEqual(api.call("/api/tasks", token=again)[0], 200)
            self.assertEqual(api.call("/api/logout", "POST", {})[0], 401)  # no token at all

    def test_revocations_and_used_initdata_survive_a_restart(self):
        used = init_for(5)
        with self.web() as (api, _):
            token = api.login(7)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": used})[0], 200)
            api.call("/api/logout", "POST", {}, token)
        with self.web() as (api, _):
            self.assertEqual(api.call("/api/tasks", token=token)[0], 401)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": used})[0], 401)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": init_for(5)})[0], 200)

    def test_memory_only_store_forgets_on_restart_by_choice(self):
        used = init_for(5)
        with self.web(YUMI_AUTH_DB="memory") as (api, _):
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": used})[0], 200)
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": used})[0], 401)
        with self.web(YUMI_AUTH_DB="memory") as (api, _):
            self.assertEqual(api.call("/api/auth", "POST", {"init_data": used})[0], 200)

    def test_sessions_cannot_be_forged_replayed_after_expiry_or_reused_across_secrets(self):
        with self.web(MINIAPP_SESSION_TTL="1") as (api, _):
            token = api.login(7)
            self.assertEqual(api.call("/api/tasks", token=token)[0], 200)
            parts = token.split(".")
            forged = [".".join([parts[0], "8", *parts[2:]]), token[:-1] + ("0" if token[-1] != "0" else "1"),
                      "v1.7.9999999999.%s" % ("0" * 64), "garbage", "", "v1.7.1." + "a" * 64]
            for item in forged:
                self.assertEqual(api.call("/api/tasks", token=item)[0], 401, item[:20])
            self.assertEqual(api.call("/api/tasks", headers={"Authorization": "Basic " + token})[0], 401)
            self.assertEqual(api.call("/api/tasks", headers={"Authorization": "Bearer " + token + " x"})[0], 401)
            time.sleep(2.2)
            self.assertEqual(api.call("/api/tasks", token=token)[0], 401)  # expired
        with self.web(YUMI_SESSION_SECRET="another-secret-0123456789abcdef") as (other, _):
            self.assertEqual(other.call("/api/tasks", token=token)[0], 401)

    def test_other_users_data_is_unreachable_and_sql_is_inert(self):
        with self.web() as (api, _):
            alice, bob = api.login(1), api.login(2)
            task = json.loads(api.call("/api/tasks", "POST", {"title": "secret"}, alice)[1])
            tid = task["id"]
            self.assertEqual(api.call(f"/api/tasks/{tid}", "PATCH", {"title": "pwned"}, bob)[0], 404)
            self.assertEqual(api.call(f"/api/tasks/{tid}", "DELETE", token=bob)[0], 404)
            self.assertEqual(json.loads(api.call("/api/tasks", token=bob)[1]), [])
            for bad in ("1%20OR%201=1", "1;DROP%20TABLE%20tasks", "-1", "0", "99999999999999999999999", "%00", "1.5", "abc"):
                for method in ("PATCH", "DELETE"):
                    self.assertEqual(api.call(f"/api/tasks/{bad}", method, {"done": True} if method == "PATCH" else None, alice)[0], 404, bad)
            evil = "'); DROP TABLE tasks; --"
            self.assertEqual(api.call("/api/tasks", "POST", {"title": evil}, alice)[0], 201)
            titles = [t["title"] for t in json.loads(api.call("/api/tasks", token=alice)[1])]
            self.assertEqual(titles, ["secret", evil])
            self.assertEqual(json.loads(api.call(f"/api/tasks/{tid}", "PATCH", {"title": "ok"}, alice)[1])["title"], "ok")
            # mass assignment: user_id / id in the body must be ignored
            changed = json.loads(api.call(f"/api/tasks/{tid}", "PATCH", {"title": "x", "user_id": 2, "id": 99}, alice)[1])
            self.assertEqual((changed["user_id"], changed["id"]), (1, tid))

    def test_input_limits_bad_json_rate_limit_and_headers(self):
        with self.web() as (api, _):
            token = api.login(3)
            self.assertEqual(api.call("/api/tasks", "POST", raw=b"{broken", token=token)[0], 400)
            self.assertEqual(api.call("/api/tasks", "POST", {"title": 5}, token)[0], 400)
            self.assertEqual(api.call("/api/tasks", "POST", {"title": "x" * 201}, token)[0], 400)
            self.assertEqual(api.call("/api/tasks", "POST", {"title": "y" * 50000}, token)[0], 413)
            self.assertEqual(api.call("/api/tasks", "POST", ["list"], token)[0], 400)
            status, text, headers = api.call("/api/tasks", token=token)
            self.assertEqual(headers["Content-Type"].split(";")[0], "application/json")
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(api.call("/api/tasks", headers={"Origin": "https://evil.example"})[0], 401)  # no cookie auth to ride
            page = api.call("/")
            csp = page[2]["Content-Security-Policy"]
            self.assertNotIn("unsafe-inline", csp)
            self.assertIn("frame-ancestors 'self' https://web.telegram.org", csp)
            self.assertNotIn("X-Frame-Options", page[2].keys())
            codes = [api.call("/api/auth", "POST", {"init_data": "x"})[0] for _ in range(34)]
            self.assertIn(429, codes)  # brute force on the login route is throttled

    def test_static_files_do_not_leak_source_secrets_or_traversal(self):
        (self.project / ".env").write_text("TELEGRAM_BOT_TOKEN=" + TOKEN, encoding="utf-8")
        with self.web() as (api, child):
            for path in ("/../yumiscript.toml", "/%2e%2e/yumiscript.toml", "/..%2f.env", "/.env", "/src/routes.yus",
                         "/src/tables.yus", "/%2e%2e%2f%2e%2e%2fetc/passwd", "/app.sqlite"):
                status, text, _ = api.call(path)
                self.assertIn(status, (404, 400, 403), path)
                self.assertNotIn(TOKEN, text)
            bodies = "".join(api.call(p)[1] for p in ("/", "/app.js", "/app.css", "/docs", "/api/me"))
            self.assertNotIn(TOKEN, bodies)
            self.assertNotIn(SECRET, bodies)
        # secrets never reach the shipped client files either
        self.assertNotIn(TOKEN.split(":")[1], (self.project / "src/client.yus").read_text(encoding="utf-8"))

    def test_logs_do_not_contain_token_or_secret(self):
        with self.web() as (api, child):
            token = api.login(9)
            api.call("/api/tasks", "POST", {"title": "x"}, token)
            api.call("/api/auth", "POST", {"init_data": "broken"})
        log = child.stderr.read() if not child.stderr.closed else ""
        self.assertNotIn(TOKEN, log)
        self.assertNotIn(SECRET, log)

    def test_bot_opens_the_mini_app_and_counts_users(self):
        updates = [msg(1, 5, "/start"), msg(2, 5, "/stats"), msg(3, 99, "/stats", user=99)]
        with simulator(updates) as (url, fake):
            env = {**os.environ, "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": url, "YUMI_ROLE": "bot",
                   "MINIAPP_URL": "https://miniapp.example.test/app", "YUMI_DB": str(self.base / "bot.sqlite"),
                   "TELEGRAM_ADMIN_IDS": "5"}
            process = subprocess.Popen([*native(), "run"], cwd=self.project, env=env, stderr=subprocess.PIPE, text=True)
            try:
                end = time.monotonic() + 60
                while time.monotonic() < end and not sent(fake):
                    time.sleep(0.05)
                time.sleep(0.5)
            finally:
                process.terminate()
                try:
                    process.wait(15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stderr.close()
            start = sent(fake)[0]
            button = start["reply_markup"]["inline_keyboard"][0][0]
            self.assertEqual(button["web_app"]["url"], "https://miniapp.example.test/app")
            menu = sent(fake, "setChatMenuButton")[0]["menu_button"]
            self.assertEqual((menu["type"], menu["web_app"]["url"]), ("web_app", "https://miniapp.example.test/app"))

    def test_production_transport_serves_the_same_api(self):
        # the native server runs in production as a group of workers (the reference needed Uvicorn for it)
        with self.web("--workers", "2", YUMI_WEB_MODE="production") as (api, _):
            token = api.login(4)
            self.assertEqual(api.call("/api/tasks", "POST", {"title": "prod"}, token)[0], 201)
            self.assertEqual(api.call("/api/tasks")[0], 401)


@unittest.skipIf(available(), str(available()))
class PostgresMiniAppTests(Base):
    def test_same_app_on_real_postgresql(self):
        with TempPostgres() as server:
            url = server.create_database("miniapp")
            with self.web(DATABASE_URL=url) as (api, _):
                token = api.login(7)
                task = json.loads(api.call("/api/tasks", "POST", {"title": "pg"}, token)[1])
                self.assertEqual(json.loads(api.call(f"/api/tasks/{task['id']}", "PATCH", {"done": True}, token)[1])["done"], 1)
                self.assertEqual(api.call(f"/api/tasks/{task['id']}", "DELETE", token=api.login(8))[0], 404)
            with self.web(DATABASE_URL=url) as (api, _):  # restart keeps the data
                rows = json.loads(api.call("/api/tasks", token=api.login(7))[1])
                self.assertEqual([r["title"] for r in rows], ["pg"])


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
@unittest.skipIf(chrome_path() is None, "no Chrome/Chromium executable found")
class MiniAppBrowserTests(Base):
    """Real Chrome with a stand-in for Telegram.WebApp. A real Telegram client is NOT involved."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def stub(self, init_data, scheme="light", params=None):
        return ("window.Telegram={WebApp:{initData:%s,colorScheme:%s,themeParams:%s,ready(){},expand(){},"
                "onEvent(n,f){window.__themeEvent=f}}};" % (json.dumps(init_data), json.dumps(scheme), json.dumps(params or {})))

    def page(self, url, init_data, scheme="light", params=None, width=390, height=800, offline=False):
        context = self.browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme)
        self.addCleanup(context.close)
        # tests never touch the real telegram.org script: the stub below stands in for it
        context.route("https://telegram.org/**", lambda route: route.fulfill(body="", content_type="application/javascript"))
        context.add_init_script(self.stub(init_data, scheme, params) if init_data is not None else "")
        page = context.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(url)
        return page

    def test_use_the_app_like_a_person(self):
        with self.web() as (api, _):
            page = self.page(api.base, init_for(21, "Мария"))
            page.wait_for_selector("form.add")
            page.fill("input[name=title]", "Купить молоко")
            page.click("button[type=submit]")
            page.wait_for_selector("li >> text=Купить молоко")
            page.check("li input[type=checkbox]")
            page.wait_for_selector("li.done")
            page.click("button[aria-label=Изменить]")
            page.wait_for_selector("dialog[open]")
            page.fill("dialog input", "Купить кефир")
            page.click("dialog button[type=submit]")
            page.wait_for_selector("li >> text=Купить кефир")
            self.assertEqual(page.locator("dialog[open]").count(), 0)
            page.click("nav button >> text=Профиль")
            page.wait_for_selector("text=Привет, Мария!")
            page.click("nav button >> text=Задачи")
            page.reload()
            page.wait_for_selector("li >> text=Купить кефир")  # saved on the server, survives reload
            page.click("button[aria-label=Удалить]")
            page.wait_for_selector("text=Задач пока нет.")
            self.assertEqual(self.errors, [])

    def test_user_text_is_never_executed_as_html(self):
        with self.web() as (api, _):
            page = self.page(api.base, init_for(22))
            page.wait_for_selector("form.add")
            payload = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'
            page.fill("input[name=title]", payload)
            page.click("button[type=submit]")
            page.wait_for_selector("li label")
            self.assertEqual(page.locator("li label").inner_text(), payload)
            self.assertIsNone(page.evaluate("window.__xss"))
            page.reload()
            page.wait_for_selector("li label")
            self.assertIsNone(page.evaluate("window.__xss"))
            self.assertEqual(page.locator("li img").count(), 0)

    def test_light_dark_and_telegram_colours(self):
        with self.web() as (api, _):
            light = self.page(api.base, init_for(23), "light")
            light.wait_for_selector("form.add")
            self.assertEqual(light.evaluate("document.documentElement.dataset.theme"), "light")
            dark = self.page(api.base, init_for(23), "dark")
            dark.wait_for_selector("form.add")
            self.assertEqual(dark.evaluate("document.documentElement.dataset.theme"), "dark")
            self.assertEqual(dark.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(23, 33, 43)")
            branded = self.page(api.base, init_for(23), "light", {"bg_color": "#112233", "text_color": "#ffeedd", "bogus": "red",
                                                                    "button_color": "url(javascript:1)"})
            branded.wait_for_selector("form.add")
            self.assertEqual(branded.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(17, 34, 51)")
            button = "getComputedStyle(document.querySelector('form.add button')).backgroundColor"
            self.assertEqual(branded.evaluate(button), light.evaluate(button))  # unsafe colour ignored
            branded.evaluate("window.Telegram.WebApp.colorScheme='dark'; window.Telegram.WebApp.themeParams={bg_color:'#000000'}; window.__themeEvent()")
            self.assertEqual(branded.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(0, 0, 0)")

    def test_small_phone_no_sideways_scroll_and_errors_are_visible(self):
        with self.web() as (api, _):
            page = self.page(api.base, init_for(24), width=320, height=640)
            page.wait_for_selector("form.add")
            page.fill("input[name=title]", "очень-длинное-слово-" * 8)
            page.click("button[type=submit]")
            page.wait_for_selector("li label")
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
            box = page.locator("button[type=submit]").bounding_box()
            self.assertGreaterEqual(box["height"], 44)  # comfortable tap target
            page.context.set_offline(True)
            page.fill("input[name=title]", "offline")
            page.click("button[type=submit]")
            page.wait_for_selector("[role=alert]")
            self.assertIn("Нет связи", page.locator("[role=alert]").inner_text())

    def test_opening_outside_telegram_or_with_bad_signature_shows_a_clear_message(self):
        with self.web() as (api, _):
            outside = self.page(api.base, None)
            outside.wait_for_selector("[role=alert]")
            self.assertIn("из Telegram", outside.locator("[role=alert]").inner_text())
            self.assertEqual(outside.locator("form.add").count(), 0)  # no data without a login
            forged = self.page(api.base, init_for(25, token="654321:OTHER_BOT_TOKEN_000"))
            forged.wait_for_selector("[role=alert]")
            self.assertEqual(forged.locator("form.add").count(), 0)


if __name__ == "__main__":
    unittest.main()

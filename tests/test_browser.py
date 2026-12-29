"""Real-browser tests (Chromium/Chrome through Playwright) for installed templates.

The suite is skipped with an explicit reason when Playwright or a browser is
missing; a skip is reported by unittest and is never counted as a pass.
"""
from contextlib import contextmanager
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest

import native_cli
from test_workflow import CLI, cli, serve

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - depends on the environment
    sync_playwright = None

ADMIN = "browser_test_admin_token_123456"


def chrome_path():
    for name in (os.environ.get("YUMI_TEST_CHROME", ""), "google-chrome", "chromium",
                 "chromium-browser", "chrome"):
        found = shutil.which(name) if name else None
        if found:
            return found
    return None


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def dev_server(project, database, port, role=None, command=None):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "YUMI_PORT": str(port),
           "YUMI_NOTES_DB": str(database), "YUMI_DB": str(database)}
    if role:
        env["YUMI_ROLE"] = role
    with subprocess.Popen([*(command or CLI), "dev"], cwd=project, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8") as child:
        lines = Queue()
        def pump():
            for line in child.stdout:
                lines.put(line.strip())
        Thread(target=pump, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{port}", lines
        finally:
            child.terminate()
            try:
                child.wait(7)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def wait_http(url, timeout=10):
    from urllib.request import urlopen
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1):
                return
        except Exception:
            time.sleep(.1)
    raise AssertionError("server did not start: " + url)


def wait_true(page, expression, timeout=30000):
    """page.wait_for_function for a page with a strict content policy, which forbids the eval that Playwright uses for it: the same expression, asked again and again"""
    deadline = time.monotonic() + timeout / 1000
    while True:
        try:
            if page.evaluate(expression):
                return
        except Exception:                            # the document is being replaced by a reload
            if time.monotonic() > deadline:
                raise
        if time.monotonic() > deadline:
            raise AssertionError("not true after %d ms: %s" % (timeout, expression))
        page.wait_for_timeout(50)


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
@unittest.skipIf(chrome_path() is None, "no Chrome/Chromium executable found")
class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def scaffold(self, name):
        # the website is written with std.ui: it is created and run by the native `yumiscript`
        (native_cli.cli if name == "website" else cli)("init", name, "--template", name, cwd=self.base)
        return self.base / name

    @contextmanager
    def page(self, **options):
        context = self.browser.new_context(**options)
        page = context.new_page()
        try:
            yield page
        finally:
            context.close()

    # ---- website -------------------------------------------------------
    def test_responsive_layout_has_no_horizontal_overflow(self):
        project = self.scaffold("website")
        with native_cli.serve(project, self.base / "w.db", "run") as (url, _):
            for width, height in ((320, 640), (375, 667), (768, 1024), (1280, 800), (1920, 1080)):
                with self.subTest(width=width), self.page(viewport={"width": width, "height": height}) as page:
                    page.goto(url)
                    page.wait_for_selector("#idea")
                    metrics = page.evaluate("({sw: document.documentElement.scrollWidth, iw: innerWidth})")
                    self.assertLessEqual(metrics["sw"], metrics["iw"], metrics)
                    for selector in ("h1", "#title", "#idea button", "#list"):
                        box = page.locator(selector).first.bounding_box()
                        self.assertIsNotNone(box, selector)
                        self.assertGreaterEqual(box["x"], -1)
                        self.assertLessEqual(box["x"] + box["width"], width + 1, selector)
            # A real mobile profile (touch, device scale factor).
            with self.page(**self.pw.devices["Pixel 7"]) as page:
                page.goto(url)
                page.tap("#theme")
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "dark")

    def test_form_updates_page_without_reload_and_shows_errors(self):
        project = self.scaffold("website")
        with native_cli.serve(project, self.base / "w.db", "run") as (url, _):
            with self.page() as page:
                page.goto(url)
                page.evaluate("window.__marker = 'same-document'")
                page.fill("#title", "<b>Первая идея</b>")
                page.click("#idea button")
                wait_true(page, "document.querySelector('#status').textContent.includes('записана')")
                self.assertEqual(page.evaluate("window.__marker"), "same-document")
                first = page.locator("#list li").first
                self.assertEqual(first.inner_text(), "<b>Первая идея</b>")
                self.assertEqual(page.locator("#list li b").count(), 0)  # text, not markup
                self.assertEqual(page.input_value("#title"), "")
                # Validation error from the server is shown in the live region.
                page.evaluate("document.querySelector('#title').value = 'x'.repeat(181)")
                page.click("#idea button")
                wait_true(page, "document.querySelector('#status').textContent.includes('180')")
                self.assertEqual(page.locator("#list li").count(), 1)
                # A network failure is also shown, and the list stays intact.
                page.route("**/ideas", lambda route: route.abort())
                page.fill("#title", "offline")
                page.click("#idea button")
                wait_true(page, "document.querySelector('#status').textContent.length > 0 && !document.querySelector('#status').textContent.includes('записана')")
                self.assertEqual(page.locator("#list li").count(), 1)

    def test_light_and_dark_theme(self):
        project = self.scaffold("website")
        with native_cli.serve(project, self.base / "w.db", "run") as (url, _):
            with self.page(color_scheme="light") as page:
                page.goto(url)
                light = page.evaluate("getComputedStyle(document.querySelector('.hero')).backgroundColor")
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "light")
                page.click("#theme")
                dark = page.evaluate("getComputedStyle(document.querySelector('.hero')).backgroundColor")
                self.assertNotEqual(light, dark)
                page.reload()  # choice persists in localStorage
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "dark")
            with self.page(color_scheme="dark") as page:  # OS preference is the default
                page.goto(url)
                self.assertEqual(page.evaluate("document.documentElement.dataset.theme"), "dark")

    def test_records_survive_server_restart(self):
        project = self.scaffold("website")
        database = self.base / "w.db"
        with native_cli.serve(project, database, "run") as (url, _):
            with self.page() as page:
                page.goto(url)
                page.fill("#title", "после перезапуска")
                page.click("#idea button")
                wait_true(page, "document.querySelector('#status').textContent.includes('записана')")
        with native_cli.serve(project, database, "run") as (url, _):
            with self.page() as page:
                page.goto(url)
                self.assertIn("после перезапуска", page.locator("#list").inner_text())

    @unittest.skipIf(os.name == "nt", "SIGTERM watcher teardown requires POSIX")
    def test_hot_reload_reloads_open_page_and_keeps_data(self):
        project = self.scaffold("website")
        database = self.base / "w.db"
        port = free_port()
        with dev_server(project, database, port, command=native_cli.native()) as (url, _):
            wait_http(url, 90)
            with self.page() as page:
                page.goto(url)
                page.fill("#title", "живёт после reload")
                page.click("#idea button")
                wait_true(page, "document.querySelector('#status').textContent.includes('записана')")
                page.evaluate("window.__marker = 'before'")
                routes = project / "src/routes.yus"
                source = routes.read_text(encoding="utf-8")
                routes.write_text(source.replace("Место для идей", "Новая версия сайта"), encoding="utf-8")
                wait_true(page, "document.querySelector('h1').textContent.includes('Новая версия')", timeout=20000)
                self.assertIsNone(page.evaluate("window.__marker"))  # the document really reloaded
                self.assertIn("живёт после reload", page.locator("#list").inner_text())

    # ---- fullstack admin panel ----------------------------------------
    def test_admin_panel_authorization_and_forms(self):
        project = self.scaffold("fullstack")
        database = self.base / "c.db"
        env = {"YUMI_ADMIN_TOKEN": ADMIN}
        with unittest_env(env), native_cli.serve(project, database, "run") as (url, _):
            with self.page() as page:
                response = page.goto(url)
                self.assertEqual(response.status, 401)
                self.assertTrue(page.locator("form[action='/login'] input[type=password]").is_visible())
                page.fill("input[name=token]", "wrong-token")
                with page.expect_response("**/login") as reply:
                    page.click("form[action='/login'] button")
                self.assertEqual(reply.value.status, 403)
                page.goto(url)
                page.fill("input[name=token]", ADMIN)
                page.click("form[action='/login'] button")
                page.wait_for_selector("form[action='/settings']")
                cookies = {c["name"]: c for c in page.context.cookies()}
                self.assertTrue(cookies["yumiscript_sid"]["httpOnly"])
                self.assertEqual(cookies["yumiscript_sid"]["sameSite"], "Strict")
                page.fill("form[action='/settings'] input[name=title]", "Моя панель")
                page.click("form[action='/settings'] button")
                page.wait_for_function("document.querySelector('h1').textContent === 'Моя панель'")
                page.click("form[action='/logout'] button")
                page.wait_for_selector("input[name=token]")
                self.assertEqual(page.goto(url).status, 401)

    def test_admin_panel_on_mobile_viewport(self):
        project = self.scaffold("fullstack")
        with unittest_env({"YUMI_ADMIN_TOKEN": ADMIN}), native_cli.serve(project, self.base / "c.db", "run") as (url, _):
            with self.page(**self.pw.devices["iPhone 13"]) as page:
                page.goto(url)
                page.fill("input[name=token]", ADMIN)
                page.click("form[action='/login'] button")
                page.wait_for_selector("form[action='/notify']")
                metrics = page.evaluate("({sw: document.documentElement.scrollWidth, iw: innerWidth})")
                self.assertLessEqual(metrics["sw"], metrics["iw"], metrics)


@contextmanager
def unittest_env(values):
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


if __name__ == "__main__":
    unittest.main()

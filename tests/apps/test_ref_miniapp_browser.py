"""Reference application "miniapp": Chromium tests (Playwright; Chrome for Testing from the test tools of the tree).

The page needs Telegram's bridge script (https://telegram.org/js/telegram-web-app.js), which only Telegram's clients provide: the real URL stays in the page, and the tests
answer the request for it with the LOCAL stand-in tests/fixtures/telegram_stub.js (window.Telegram.WebApp with initData, themeParams, colorScheme,
MainButton, BackButton, HapticFeedback, onEvent ...).  The initData it carries is made by Python (refapps.make_init_data) with a made-up bot token, so the server really
checks the signature.  So these tests show that the page works in a plain browser; they do NOT show how it looks or behaves inside the real Telegram clients (NOT MEASURED).
Checked on a phone profile (375x667, touch) and a desktop profile (1280x800): sign-in from initData, add a task through the Telegram MainButton (and that the page's own Add
button gives way to it), finish (points and the toast), the statistics view with the Telegram BackButton, the daily bonus once, delete, theme colours from themeParams and a
themeChanged event, no horizontal scroll with long unbroken text, markup in a title shown as text, silent sign-in again after the session token expired, the messages for
expired initData and for a page opened outside Telegram, loading inside a frame of Telegram Web (frame-ancestors) and refusal inside a frame of any other site, and no
console error or Content-Security-Policy violation anywhere.
Without Playwright or a Chromium executable (YUMI_TEST_CHROME) every test is SKIPPED with that reason (a skip is NOT a pass).
Run: python3 -m unittest -v test_ref_miniapp_browser   (from tests/apps)"""
import json
import time
import unittest

import appsupport as A
import refapps as R

try:
    from playwright.sync_api import sync_playwright
except ImportError:      # pragma: no cover
    sync_playwright = None

SRC = "examples/reference_apps/miniapp/src/main.yus"
STUB = (R.ROOT / "tests" / "fixtures" / "telegram_stub.js").read_text()
BRIDGE = "https://telegram.org/js/telegram-web-app.js"
TOKEN = "424242:SIMULATOR_TOKEN_NOT_REAL_abc123"
SECRET = "session-secret-not-real-0123456789"
DESKTOP = {"viewport": {"width": 1280, "height": 800}}
PHONE = {"viewport": {"width": 375, "height": 667}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2}
LIGHT = {"bg_color": "#ffffff", "text_color": "#000000", "hint_color": "#999999", "link_color": "#2481cc", "button_color": "#2481cc", "button_text_color": "#ffffff",
         "secondary_bg_color": "#f0f0f0", "destructive_text_color": "#cc2929"}
DARK = {"bg_color": "#17212b", "text_color": "#f5f5f5", "hint_color": "#708499", "link_color": "#6ab3f3", "button_color": "#5288c1", "button_text_color": "#ffffff",
        "secondary_bg_color": "#232e3c", "destructive_text_color": "#ec3942"}
PROFILES = (("phone", PHONE), ("desktop", DESKTOP))


def rgb(hex_color):
    h = hex_color.lstrip("#")
    return "rgb(%d, %d, %d)" % (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


@R.skip_unless_browser
class TestMiniAppInChromium(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=R.chrome_path(), args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def start(self, *extra):
        d = R.temp_dir(self)
        app = R.App(self.elf, ["--port", 0, "--db", d / "app.db", *extra],
                    env={"TELEGRAM_BOT_TOKEN": TOKEN, "MINIAPP_SESSION_SECRET": SECRET})
        self.addCleanup(app.close)
        self.app = app
        return app

    def page(self, profile, user=None, theme=LIGHT, scheme="light", init=None, bridge="stub", browser=None):
        """A page of a context in which Telegram's script URL is answered with the stub (bridge="stub"), an empty file ("empty") or a network error ("fail")."""
        user = user or {"id": 1001, "first_name": "Ann", "username": "ann"}
        ctx = (browser or self.browser).new_context(**profile)
        self.addCleanup(ctx.close)
        cfg = {"initData": R.make_init_data(TOKEN, user) if init is None else init, "themeParams": theme, "colorScheme": scheme,
               "initDataUnsafe": {"user": user}}
        if bridge == "stub":
            ctx.add_init_script("window.__TG_STUB = %s;" % json.dumps(cfg))
            ctx.route(BRIDGE, lambda route: route.fulfill(status=200, content_type="application/javascript", body=STUB))
        elif bridge == "empty":
            ctx.route(BRIDGE, lambda route: route.fulfill(status=200, content_type="application/javascript", body=""))
        else:
            ctx.route(BRIDGE, lambda route: route.abort())
        page = ctx.new_page()
        page.set_default_timeout(20000)
        page.problems = []
        page.on("pageerror", lambda e: page.problems.append("pageerror: %s" % e))
        page.on("console", lambda m: page.problems.append("console %s: %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
        return page

    def open(self, page):
        page.goto(self.app.base + "/")
        page.wait_for_selector("#list-view:not([hidden])")

    def wa(self, page, expr):
        return page.evaluate("() => { var w = window.Telegram.WebApp; return (%s); }" % expr)

    def type_title(self, page, text):
        page.fill("#title", text)

    def add_with_main_button(self, page, text):
        self.type_title(page, text)
        R.wait_for(lambda: self.wa(page, "w.MainButton.isVisible"), what="MainButton shown")
        page.evaluate("() => window.Telegram.WebApp.__test.clickMain()")
        R.wait_for(lambda: text in self.names(page), what="%r in the list (have %r)" % (text, self.names(page)))

    def names(self, page):
        return page.eval_on_selector_all("#tasks li .name", "els => els.map(e => e.textContent)")

    def points(self, page):
        return int(page.inner_text("#points"))

    def no_hscroll(self, page):
        got = page.evaluate("() => ({doc: document.documentElement.scrollWidth, win: window.innerWidth, body: document.body.scrollWidth})")
        self.assertLessEqual(got["doc"], got["win"], got)
        self.assertLessEqual(got["body"], got["win"], got)

    def clean(self, page, allow=()):
        """No page error, no console error, no CSP violation.  `allow`: parts of messages that are expected, e.g. the browser's own line for an HTTP error status."""
        left = [p for p in page.problems if not any(a in p for a in allow)]
        self.assertEqual(left, [], "console errors / CSP violations")

    # ------------------------------------------------------------------
    def test_sign_in_add_finish_delete_on_both_profiles(self):
        self.start()
        for name, profile in PROFILES:
            with self.subTest(profile=name):
                user = {"id": 1100 + len(name), "first_name": "User " + name}
                page = self.page(profile, user=user)
                self.open(page)
                self.assertEqual(page.inner_text("#hello"), "Signed in as User " + name)
                self.assertEqual(self.wa(page, "w.readyCalls"), 1)
                self.assertTrue(self.wa(page, "w.isExpanded"))
                self.assertEqual(self.points(page), 0)
                self.assertFalse(page.is_hidden("#empty"))
                # the MainButton is Telegram's "Add task": hidden while the field is empty, shown with text; the page's own button gives way to it
                self.assertFalse(self.wa(page, "w.MainButton.isVisible"))
                self.assertEqual(self.wa(page, "w.MainButton.text"), "Add task")
                self.assertTrue(page.is_hidden("#add-btn"))
                self.add_with_main_button(page, "Buy milk")
                self.assertEqual(page.input_value("#title"), "")
                self.assertFalse(self.wa(page, "w.MainButton.isVisible"), "the field is empty again")
                self.assertTrue(page.is_hidden("#empty"))
                self.assertIn("success", self.wa(page, "w.haptics"))
                # Enter in the field adds as well
                page.fill("#title", "Call mum")
                page.press("#title", "Enter")
                R.wait_for(lambda: "Call mum" in self.names(page), what="second task")
                self.assertEqual(self.names(page), ["Call mum", "Buy milk"])
                # finish one: points and a toast
                page.click("#tasks li:has-text('Buy milk') .check")
                R.wait_for(lambda: self.points(page) == 10, what="10 points")
                self.assertIn("+10 points", page.inner_text("#toast"))
                # the points come with the answer to the press, the list with the answer to the request after it
                R.wait_for(lambda: page.get_attribute("#tasks li:has-text('Buy milk')", "data-done") == "true", what="finished")
                # reopen and finish again: no second reward
                page.click("#tasks li:has-text('Buy milk') .check")
                R.wait_for(lambda: page.get_attribute("#tasks li:has-text('Buy milk')", "data-done") == "false", what="reopened")
                page.click("#tasks li:has-text('Buy milk') .check")
                R.wait_for(lambda: page.get_attribute("#tasks li:has-text('Buy milk')", "data-done") == "true", what="finished again")
                time.sleep(.3)
                self.assertEqual(self.points(page), 10)
                # delete the other
                page.click("#tasks li:has-text('Call mum') .del")
                R.wait_for(lambda: self.names(page) == ["Buy milk"], what="deleted")
                # the data is the server's: a reload (a new sign-in) shows the same
                page.reload()
                page.wait_for_selector("#list-view:not([hidden])")
                self.assertEqual(self.names(page), ["Buy milk"])
                self.assertEqual(self.points(page), 10)
                self.no_hscroll(page)
                self.clean(page)

    def test_stats_view_back_button_and_bonus(self):
        self.start()
        for name, profile in PROFILES:
            with self.subTest(profile=name):
                page = self.page(profile, user={"id": 2000 + len(name), "first_name": "B" + name})
                self.open(page)
                self.assertFalse(self.wa(page, "w.BackButton.isVisible"))
                page.click("#to-stats")
                page.wait_for_selector("#stats-view:not([hidden])")
                self.assertTrue(self.wa(page, "w.BackButton.isVisible"), "Telegram's back button shows in the second view")
                self.assertFalse(self.wa(page, "w.MainButton.isVisible"))
                page.click("#bonus")
                R.wait_for(lambda: page.inner_text("#big-points") == "5", what="bonus paid")
                self.assertIn("+5", page.inner_text("#toast"))
                page.click("#bonus")
                R.wait_for(lambda: "Already claimed" in page.inner_text("#toast"), what="second claim refused")
                self.assertEqual(page.inner_text("#big-points"), "5")
                page.evaluate("() => window.Telegram.WebApp.__test.clickBack()")
                page.wait_for_selector("#list-view:not([hidden])")
                self.assertFalse(self.wa(page, "w.BackButton.isVisible"))
                self.assertEqual(self.points(page), 5)
                self.clean(page, allow=("409",))                         # the refused second claim is logged by the browser as a 409
                # the in-page link goes back as well
                page.click("#to-stats")
                page.wait_for_selector("#stats-view:not([hidden])")
                page.click("#back-link")
                page.wait_for_selector("#list-view:not([hidden])")
                self.assertFalse(self.wa(page, "w.BackButton.isVisible"))
                self.clean(page, allow=("409",))

    def test_sign_out(self):
        self.start()
        page = self.page(PHONE, user={"id": 3001, "first_name": "Out"})
        self.open(page)
        page.click("#to-stats")
        page.click("#signout")
        R.wait_for(lambda: "Signed out" in page.inner_text("#state"), what="signed out message")
        self.assertTrue(page.is_hidden("#list-view"))
        self.assertTrue(page.is_hidden("#stats-view"))
        self.clean(page)

    def test_theme_colours_and_theme_change(self):
        self.start()
        for name, profile in PROFILES:
            with self.subTest(profile=name):
                page = self.page(profile, user={"id": 4000 + len(name), "first_name": "T"}, theme=DARK, scheme="dark")
                self.open(page)
                got = page.evaluate("""() => { var cs = getComputedStyle(document.body); var b = getComputedStyle(document.getElementById('to-stats'));
                    return {bg: cs.backgroundColor, text: cs.color, scheme: document.documentElement.getAttribute('data-theme'), pill: b.backgroundColor,
                            btn: document.documentElement.style.getPropertyValue('--accent')}; }""")
                self.assertEqual(got["bg"], rgb(DARK["bg_color"]))
                self.assertEqual(got["text"], rgb(DARK["text_color"]))
                self.assertEqual(got["pill"], rgb(DARK["secondary_bg_color"]))
                self.assertEqual(got["scheme"], "dark")
                self.assertEqual(got["btn"], DARK["button_color"])
                self.assertEqual(self.wa(page, "w.backgroundColor"), DARK["bg_color"])
                self.assertEqual(self.wa(page, "w.headerColor"), DARK["secondary_bg_color"])
                # the user switches the Telegram theme while the app is open
                page.evaluate("(p) => window.Telegram.WebApp.__test.setTheme(p, 'light')", LIGHT)
                R.wait_for(lambda: page.evaluate("() => getComputedStyle(document.body).backgroundColor") == rgb(LIGHT["bg_color"]), what="light background")
                self.assertEqual(page.evaluate("() => getComputedStyle(document.body).color"), rgb(LIGHT["text_color"]))
                self.assertEqual(page.evaluate("() => document.documentElement.getAttribute('data-theme')"), "light")
                self.assertEqual(self.wa(page, "w.headerColor"), LIGHT["secondary_bg_color"])
                # a theme without parameters falls back to the built-in colours of the scheme
                page.evaluate("() => window.Telegram.WebApp.__test.setTheme({}, 'dark')")
                R.wait_for(lambda: page.evaluate("() => getComputedStyle(document.body).backgroundColor") == "rgb(23, 33, 43)", what="built-in dark")
                self.clean(page)

    def test_long_text_and_markup_are_safe_and_fit(self):
        self.start()
        for name, profile in PROFILES:
            with self.subTest(profile=name):
                page = self.page(profile, user={"id": 5000 + len(name), "first_name": "Long"})
                self.open(page)
                long = "x" * 99
                self.add_with_main_button(page, long)
                markup = "<img src=x onerror=\"window.pwned=1\"><b>bold</b>"
                self.add_with_main_button(page, markup)
                self.assertEqual(page.evaluate("() => window.pwned"), None)
                self.assertEqual(page.locator("#tasks img, #tasks b").count(), 0)
                self.assertIn(markup, self.names(page))
                self.no_hscroll(page)
                got = page.evaluate("() => { var li = document.querySelector('#tasks li'); return {w: li.scrollWidth, c: li.clientWidth}; }")
                self.assertLessEqual(got["w"], got["c"], got)
                self.clean(page)

    def test_tap_targets_on_the_phone(self):
        self.start()
        page = self.page(PHONE, user={"id": 6001, "first_name": "Tap"})
        self.open(page)
        self.add_with_main_button(page, "tap me")
        for sel in ("#tasks li .check", "#tasks li .del", "#to-stats"):
            box = page.locator(sel).first.bounding_box()
            self.assertGreaterEqual(box["height"], 40, sel)
            self.assertGreaterEqual(box["width"], 40, sel)
        # the text field is 16px, so iOS does not zoom into it
        self.assertEqual(page.evaluate("() => getComputedStyle(document.getElementById('title')).fontSize"), "16px")
        self.no_hscroll(page)
        self.clean(page)

    def test_session_token_expiry_signs_in_again_silently(self):
        # (the end of a session is a whole second: with 1 the new one, made at x.98, was over before the request was repeated)
        self.start("--ttl", "2")
        page = self.page(PHONE, user={"id": 7001, "first_name": "Ttl"})
        self.open(page)
        first = R.get_json(self.app.base + "/metrics")[1]["sessions"]
        time.sleep(3.6)
        self.add_with_main_button(page, "after expiry")                 # the token is dead: the page signs in again by itself and repeats the request
        self.assertEqual(R.get_json(self.app.base + "/metrics")[1]["sessions"], first + 1, "the server signed the user in once more")
        self.assertEqual(page.locator("#toast:not([hidden])").count(), 0, "no error was shown")
        # the browser logs the 401 of the first attempt as a console error; that is the only message allowed
        self.clean(page, allow=("401",))
        self.clean(page, allow=("401",))

    def test_expired_init_data(self):
        self.start()
        old = R.make_init_data(TOKEN, {"id": 8001, "first_name": "Old"}, auth_date=int(time.time()) - 3 * 86400)
        page = self.page(PHONE, init=old)
        page.goto(self.app.base + "/")
        R.wait_for(lambda: "too old" in page.inner_text("#state"), what="expired message")
        self.assertTrue(page.is_hidden("#list-view"))
        self.assertEqual(self.wa(page, "w.readyCalls"), 1)
        self.clean(page, allow=("401",))

    def test_forged_init_data(self):
        self.start()
        forged = R.make_init_data("999999:SOME_OTHER_BOT_TOKEN_NOT_REAL", {"id": 8002, "first_name": "Fake"})
        page = self.page(DESKTOP, init=forged)
        page.goto(self.app.base + "/")
        R.wait_for(lambda: "Could not sign in" in page.inner_text("#state"), what="sign-in refused")
        self.assertTrue(page.is_hidden("#list-view"))
        self.clean(page, allow=("401",))

    def test_plain_browser_without_telegram(self):
        self.start()
        for bridge in ("empty", "fail"):
            for name, profile in PROFILES:
                with self.subTest(bridge=bridge, profile=name):
                    page = self.page(profile, bridge=bridge)
                    asked = []
                    page.on("request", lambda r: asked.append(r.url))
                    page.goto(self.app.base + "/")
                    R.wait_for(lambda: "Open this page from Telegram" in page.inner_text("#state"), what="hint")
                    self.assertTrue(page.is_hidden("#list-view"))
                    self.assertTrue(page.is_hidden("#stats-view"))
                    self.no_hscroll(page)
                    # nothing was asked of the API
                    page.wait_for_timeout(200)
                    self.assertEqual([u for u in asked if "/api/" in u], [])
                    self.assertIn(self.app.base + "/", asked)
                    if bridge == "empty":
                        self.clean(page)

    def test_frame_in_telegram_web_and_refused_elsewhere(self):
        self.start()
        base = self.app.base
        # Chrome's Local Network Access checks forbid a public https page (the parent) to frame 127.0.0.1 at all; they are switched off for this one browser so that what is
        # tested is the app's own frame-ancestors policy (the positive cases prove that the switch works, the negative case that the policy refuses)
        browser = self.pw.chromium.launch(executable_path=R.chrome_path(), args=["--no-sandbox", "--disable-features=LocalNetworkAccessChecks,BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights"])
        self.addCleanup(browser.close)
        self.browser_for_frames = browser
        for origin, allowed in (("https://web.telegram.org", True), ("https://webk.telegram.org", True), ("https://evil.example", False)):
            with self.subTest(parent=origin):
                page = self.page(DESKTOP, user={"id": 9001, "first_name": "Frame"}, browser=browser)
                ctx = page.context
                ctx.route(origin + "/", lambda route: route.fulfill(status=200, content_type="text/html",
                                                                      body="<!doctype html><title>parent</title><iframe id=f src=\"%s/\" width=400 height=700></iframe>" % base))
                page.goto(origin + "/")
                frame_el = page.wait_for_selector("#f")
                if allowed:
                    frame = frame_el.content_frame()
                    frame.wait_for_selector("#list-view:not([hidden])", timeout=15000)
                    self.assertEqual(frame.inner_text("#hello"), "Signed in as Frame")
                else:
                    time.sleep(1.5)
                    frame = frame_el.content_frame()
                    shown = False
                    try:
                        shown = frame is not None and frame.query_selector("#list-view") is not None and "chrome-error" not in frame.url
                    except Exception:
                        shown = False
                    self.assertFalse(shown, "the app must refuse to be framed by %s" % origin)


if __name__ == "__main__":
    unittest.main()

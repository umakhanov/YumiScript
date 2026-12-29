"""Reference app 1 (examples/reference_apps/site): a public marketing site with templates, a blog, a portfolio and a contact form stored in SQLite.

HTTP level: every route, the error paths, the security headers, static files and their traversal refusals, the contact form (CSRF, validation, honeypot, rate limit, body limit),
robots.txt and sitemap.xml.  Browser level (Chromium, Playwright): every page at 375x667 and 1280x800 (and 360 px wide) without horizontal scroll, the mobile menu, the contact
form end to end.  Without Playwright / Chromium the browser tests are SKIPPED with the reason (NOT MEASURED).
Run: python3 -m unittest -v tests/apps/test_ref_site.py   (from tests/apps; the harness: one_app_test.sh NAME test_ref_site)"""
import concurrent.futures
import re
import unittest
import xml.etree.ElementTree as ET

import appsupport as A
import refsupport as R

PAGES = ["/", "/services", "/work", "/work/harbor-cafe", "/work/field-notes", "/blog", "/blog/why-small-pages", "/blog/own-your-stack", "/about", "/contact", "/privacy", "/thanks"]


QUIET = {"RATE_LIMIT": "1000000", "CONTACT_LIMIT": "1000000"}      # the shared instance of the tests must not meet its own rate limits


class SiteCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = R.App("site", env=QUIET)
        cls.base = cls.app.base

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def setUp(self):
        self.c = self.app.client()


class TestPages(SiteCase):
    def test_every_page_is_complete_html(self):
        for path in PAGES:
            with self.subTest(path=path):
                r = self.c.get(path)
                self.assertEqual(r.status, 200)
                self.assertTrue(r.header("Content-Type").startswith("text/html; charset=utf-8"))
                t = r.text
                self.assertTrue(t.startswith("<!doctype html>"))
                self.assertIn('<html lang="en">', t)
                self.assertIn('<meta name="viewport" content="width=device-width, initial-scale=1">', t)
                self.assertRegex(t, r"<title>[^<]{3,}</title>")
                self.assertRegex(t, r'<meta name="description" content="[^"]{10,}">')
                self.assertEqual(len(re.findall(r"<h1[ >]", t)), 1, "exactly one h1")
                self.assertEqual(len(re.findall(r"<main[ >]", t)), 1)
                self.assertIn('href="#main"', t)                         # skip link
                self.assertNotIn("{{", t)                                # no template markers left over
                self.assertNotIn("{%", t)
                self.assertNotIn("style=", t)                            # the CSP has no 'unsafe-inline': inline styles would be blocked
                self.assertNotIn("<script>", t)

    def test_pages_have_the_content_that_belongs_to_them(self):
        self.assertIn("We build websites people", self.c.get("/").text)
        self.assertIn("Websites that load instantly", self.c.get("/services").text)
        self.assertIn("Harbor Cafe", self.c.get("/work").text)
        r = self.c.get("/work/harbor-cafe").text
        self.assertIn("Reservation requests went up 38 percent", r)
        self.assertIn("Why we keep pages small", self.c.get("/blog").text)
        self.assertIn("Every kilobyte is paid for", self.c.get("/blog/why-small-pages").text)

    def test_navigation_marks_the_current_page(self):
        self.assertIn('href="/services" aria-current="page"', self.c.get("/services").text)
        self.assertNotIn('aria-current="page"', self.c.get("/privacy").text)

    def test_security_headers_on_every_answer(self):
        for path in ["/", "/contact", "/nope", "/static/site.css", "/health"]:
            with self.subTest(path=path):
                r = self.c.get(path)
                self.assertEqual(r.header("X-Content-Type-Options"), "nosniff")
                self.assertEqual(r.header("X-Frame-Options"), "DENY")
                self.assertEqual(r.header("Referrer-Policy"), "same-origin")
                csp = r.header("Content-Security-Policy")
                self.assertIn("default-src 'self'", csp)
                self.assertIn("frame-ancestors 'none'", csp)
                self.assertIn("form-action 'self'", csp)
                self.assertIn("object-src 'none'", csp)
                self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(self.c.get("/").header("Cache-Control"), "no-store")

    def test_unknown_things_are_404_and_the_page_is_helpful(self):
        for path in ["/nope", "/work/no-such-project", "/blog/no-such-post", "/work/UPPER", "/work/a..b", "/work/%2e%2e", "/static/nothing.css", "/index.html"]:
            with self.subTest(path=path):
                r = self.c.get(path)
                self.assertEqual(r.status, 404)
                self.assertIn("text/html", r.header("Content-Type"))
                self.assertIn("Page not found", r.text)
                self.assertIn('<h1>Page not found</h1>', r.text)
        j = self.c.get("/nope", headers={"Accept": "application/json"})
        self.assertEqual((j.status, j.json()), (404, {"error": "Page not found", "status": 404}))
        t = self.c.get("/nope", headers={"Accept": "text/plain"})
        self.assertEqual((t.status, t.text), (404, "Page not found"))

    def test_wrong_methods_405_and_options_head(self):
        for method, path in [("POST", "/"), ("PUT", "/services"), ("DELETE", "/work/harbor-cafe"), ("PATCH", "/contact")]:
            with self.subTest(method=method, path=path):
                self.assertEqual(self.c.request(method, path, body=b"").status, 405)
        r = self.c.request("OPTIONS", "/contact")
        self.assertEqual(r.status, 204)
        self.assertEqual(r.header("Allow"), "GET, HEAD, OPTIONS, POST")
        h = self.c.request("HEAD", "/services")
        self.assertEqual((h.status, h.body), (200, b""))
        self.assertTrue(int(h.header("Content-Length")) > 1000)

    def test_health_is_json(self):
        r = self.c.get("/health")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.json()["status"], "ok")
        self.assertIn("application/json", r.header("Content-Type"))

    def test_host_header_must_be_ours(self):
        self.assertEqual(self.c.get("/", headers={"Host": "evil.example"}).status, 403)

    def test_a_template_never_shows_markup_from_the_url(self):
        r = self.c.get("/work/%3Cscript%3Ealert(1)%3C/script%3E")
        self.assertEqual(r.status, 404)
        self.assertNotIn("<script>alert", r.text)


class TestStaticFiles(SiteCase):
    def test_css_js_and_icon(self):
        css = self.c.get("/static/site.css")
        self.assertEqual((css.status, css.header("Content-Type")), (200, "text/css; charset=utf-8"))
        self.assertIn("prefers-color-scheme", css.text)
        self.assertEqual(self.c.get("/static/site.js").header("Content-Type"), "text/javascript; charset=utf-8")
        self.assertIn("image/svg+xml", self.c.get("/static/favicon.svg").header("Content-Type"))
        self.assertEqual(css.header("Cache-Control"), "public, max-age=300")

    def test_etag_gives_304(self):
        r = self.c.get("/static/site.css")
        again = self.c.get("/static/site.css", headers={"If-None-Match": r.header("ETag")})
        self.assertEqual((again.status, again.body), (304, b""))

    def test_traversal_and_dotfiles_are_refused(self):
        for path in ["/static/../src/main.yus", "/static/%2e%2e/src/main.yus", "/static/..%2fsrc%2fmain.yus", "/static/%2e%2e%2f%2e%2e%2fetc%2fpasswd", "/static/.hidden",
                     "/static//etc/passwd", "/static/site.css%00.png", "/static/..\\src\\main.yus"]:
            with self.subTest(path=path):
                r = self.c.get(path)
                self.assertIn(r.status, (400, 403, 404))
                self.assertNotIn("import", r.text[:200] if r.status == 200 else "")

    def test_robots_and_sitemap(self):
        r = self.c.get("/robots.txt")
        self.assertEqual(r.status, 200)
        self.assertIn("Sitemap: http://localhost:8080/sitemap.xml", r.text)
        s = self.c.get("/sitemap.xml")
        self.assertEqual(s.status, 200)
        self.assertIn("xml", s.header("Content-Type"))
        root = ET.fromstring(s.body)
        locs = [e.text for e in root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
        self.assertEqual(len(locs), 17)
        for p in PAGES:
            if p != "/thanks":
                self.assertIn("http://localhost:8080" + p, locs)
        # every URL of the sitemap is a real page
        for loc in locs:
            self.assertEqual(self.c.get(loc.replace("http://localhost:8080", "")).status, 200, loc)


class TestContactForm(SiteCase):
    def form(self, **over):
        page = self.c.get("/contact")
        data = {"csrf": R.csrf_of(page.text), "name": "Ada Lovelace", "email": "ada@example.org", "topic": "project", "message": "I would like a new website for my shop.", "website": ""}
        data.update(over)
        return data

    def rows(self):
        return self.app.sql("SELECT name, email, topic, message FROM messages ORDER BY id")

    def test_a_valid_message_is_stored_and_the_visitor_is_thanked(self):
        before = len(self.rows())
        r = self.c.post("/contact", self.form())
        self.assertEqual((r.status, r.header("Location")), (303, "/thanks"))
        rows = self.rows()
        self.assertEqual(len(rows), before + 1)
        self.assertEqual(rows[-1], ("Ada Lovelace", "ada@example.org", "project", "I would like a new website for my shop."))
        self.assertIn("Thank you", self.c.get("/thanks").text)

    def test_unicode_and_markup_are_stored_as_text_and_escaped_when_shown_again(self):
        msg = "Привет, <b>мир</b> & \"quotes\" 'single' — 你好"
        r = self.c.post("/contact", self.form(message=msg, name="  Zoë <i>Q</i>  ", email="not-an-email"))
        self.assertEqual(r.status, 422)
        self.assertNotIn("<b>мир</b>", r.text)
        self.assertNotIn("<i>Q</i>", r.text)
        self.assertIn("&lt;b&gt;мир&lt;/b&gt; &amp; &#34;quotes&#34;", r.text.replace("&quot;", "&#34;"))
        ok = self.c.post("/contact", self.form(message=msg, name="Zoë <i>Q</i>"))
        self.assertEqual(ok.status, 303)
        self.assertEqual(self.rows()[-1][3], msg)

    def test_validation_errors_keep_what_was_typed(self):
        for field, value, text in [("name", "A", "at least 2"), ("email", "nope", "email address"), ("message", "short", "at least 10"), ("topic", "bogus", "one of")]:
            with self.subTest(field=field):
                n = len(self.rows())
                r = self.c.post("/contact", self.form(**{field: value}))
                self.assertEqual(r.status, 422)
                self.assertIn(text, r.text)
                self.assertIn('role="alert"', r.text)
                self.assertIn('aria-invalid="true"', r.text)
                self.assertEqual(len(self.rows()), n)
        r = self.c.post("/contact", self.form(name="Grace", email="bad", message="This message is long enough."))
        self.assertIn('value="Grace"', r.text)
        self.assertIn("This message is long enough.</textarea>", r.text)

    def test_missing_fields_and_whitespace_only_values(self):
        r = self.c.post("/contact", {"csrf": R.csrf_of(self.c.get("/contact").text)})
        self.assertEqual(r.status, 422)
        for f in ("name", "email", "message"):
            self.assertIn("is required", r.text)
        r = self.c.post("/contact", self.form(name="   ", message="          "))
        self.assertEqual(r.status, 422)

    def test_csrf_token_is_required(self):
        n = len(self.rows())
        good = self.form()
        for bad in ({"csrf": ""}, {"csrf": "0" * 32}, {"csrf": "x"}):
            data = dict(good)
            data.update(bad)
            self.assertEqual(self.c.post("/contact", data).status, 403)
        data = dict(good)
        del data["csrf"]
        self.assertEqual(self.c.post("/contact", data).status, 403)
        other = self.app.client()                                        # a token of another session
        self.assertEqual(other.post("/contact", good).status, 403)
        self.assertEqual(len(self.rows()), n)

    def test_cross_site_post_is_refused_by_the_origin_check(self):
        data = self.form()
        n = len(self.rows())
        self.assertEqual(self.c.post("/contact", data, origin="http://evil.example").status, 403)
        self.assertEqual(self.c.post("/contact", data, headers={"Sec-Fetch-Site": "cross-site"}, origin=False).status, 403)
        self.assertEqual(len(self.rows()), n)

    def test_honeypot_robots_get_a_fake_success_and_nothing_is_stored(self):
        n = len(self.rows())
        r = self.c.post("/contact", self.form(website="http://spam.example"))
        self.assertEqual((r.status, r.header("Location")), (303, "/thanks"))
        self.assertEqual(len(self.rows()), n)

    def test_limits_of_length_and_body(self):
        n = len(self.rows())
        self.assertEqual(self.c.post("/contact", self.form(message="x" * 2001)).status, 422)
        self.assertEqual(self.c.post("/contact", self.form(name="n" * 81)).status, 422)
        self.assertEqual(self.c.post("/contact", self.form(message="x" * 2000)).status, 303)
        big = self.c.post("/contact", self.form(message="y" * 400000))
        self.assertEqual(big.status, 413)
        self.assertEqual(len(self.rows()), n + 1)

    def test_a_json_post_is_not_a_form(self):
        r = self.c.post("/contact", None, json_body={"name": "Ada", "email": "a@b.co", "message": "hello hello hello"})
        self.assertIn(r.status, (403, 415, 422))
        r = self.c.post("/contact", None, body=b"{broken", headers={"Content-Type": "application/json"})
        self.assertEqual(r.status, 400)
        r = self.c.post("/contact", None, body=b"x", headers={"Content-Type": "text/plain"})
        self.assertEqual(r.status, 415)

    def test_sql_injection_attempts_are_just_text(self):
        evil = "Robert'); DROP TABLE messages;-- and more text"
        self.assertEqual(self.c.post("/contact", self.form(message=evil, name="x' OR '1'='1")).status, 303)
        self.assertEqual(self.rows()[-1][3], evil)
        self.assertEqual(self.c.get("/health").status, 200)


class TestRateLimits(unittest.TestCase):
    def test_the_contact_form_is_limited_per_client(self):
        app = R.App("site", env={"CONTACT_LIMIT": "4"})
        try:
            c = app.client()
            codes = [c.get("/contact").status for _ in range(6)]
            self.assertEqual(codes, [200, 200, 200, 200, 429, 429])
            r = c.get("/contact")
            self.assertEqual(r.status, 429)
            self.assertTrue(int(r.header("Retry-After")) >= 1)
            self.assertEqual(c.get("/services").status, 200)               # other pages are not affected
        finally:
            app.close()

    def test_a_global_limit_for_every_page(self):
        app = R.App("site", env={"RATE_LIMIT": "10"})
        try:
            c = app.client()
            codes = [c.get("/").status for _ in range(13)]
            self.assertEqual(codes[:10], [200] * 10)
            self.assertEqual(set(codes[10:]), {429})
        finally:
            app.close()


class TestRobustness(SiteCase):
    def test_parallel_requests(self):
        def one(i):
            return self.app.client().get(PAGES[i % len(PAGES)]).status
        with concurrent.futures.ThreadPoolExecutor(30) as ex:
            codes = list(ex.map(one, range(300)))
        self.assertEqual(set(codes), {200})
        self.assertTrue(self.app.alive())

    def test_the_server_survives_garbage(self):
        import socket
        for raw in [b"GARBAGE\r\n\r\n", b"GET / HTTP/1.1\r\n\r\n", b"GET //evil.example/ HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % self.app.port, b"\x00\x01\x02" * 100,
                    b"POST /contact HTTP/1.1\r\nHost: x\r\nContent-Length: 99999999\r\n\r\n"]:
            s = socket.create_connection(("127.0.0.1", self.app.port), timeout=5)
            s.sendall(raw)
            try:
                s.recv(4096)
            except OSError:
                pass
            s.close()
        self.assertEqual(self.c.get("/").status, 200)
        self.assertTrue(self.app.alive())


class TestUnits(unittest.TestCase):
    def test_content_checks_in_yumiscript(self):
        r = R.run_unit("site", "examples/reference_apps/site/tests/test_content.yus")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("site content: ok", r.stdout)


@unittest.skipIf(R.sync_playwright is None, "Playwright is not installed: NOT MEASURED")
@unittest.skipIf(R.chrome_path() is None, "no Chromium executable (set YUMI_TEST_CHROME): NOT MEASURED")
class TestBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = R.App("site", env=QUIET)
        cls.b = R.Browser()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.app.close()

    def visit(self, page, path):
        page.goto(self.app.base + path, wait_until="load")

    def scroll_through(self, page):
        h = page.evaluate("document.documentElement.scrollHeight")
        y = 0
        while y < h:
            page.evaluate("window.scrollTo(0, %d)" % y)
            page.wait_for_timeout(40)
            y += 400
        page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        page.wait_for_timeout(700)

    def test_every_page_fits_every_viewport_and_loads_cleanly(self):
        for (w, h, mobile) in [(375, 667, True), (360, 640, True), (1280, 800, False)]:
            page = self.b.page(w, h, mobile=mobile)
            try:
                for path in PAGES:
                    self.visit(page, path)
                    R.assert_no_horizontal_scroll(self, page, "%s @%dx%d" % (path, w, h))
                    self.assertTrue(page.locator("h1").first.is_visible(), path)
                    self.assertTrue(page.locator("footer").is_visible(), path)
                    self.scroll_through(page)
                    R.assert_no_horizontal_scroll(self, page, "%s @%dx%d after scroll" % (path, w, h))
                    hidden = page.evaluate("[...document.querySelectorAll('.reveal')].filter(e => getComputedStyle(e).opacity !== '1').length")
                    self.assertEqual(hidden, 0, "reveal never finished on " + path)
                self.assertEqual(page.problems, [], "browser problems at %dx%d" % (w, h))
            finally:
                page.ctx.close()

    def test_mobile_menu_opens_with_a_tap_and_closes_with_escape(self):
        page = self.b.page(375, 667, mobile=True)
        try:
            self.visit(page, "/")
            toggle = page.locator(".nav-toggle")
            self.assertTrue(toggle.is_visible())
            box = toggle.bounding_box()
            self.assertGreaterEqual(min(box["width"], box["height"]), 44, "tap target")
            self.assertFalse(page.locator("#nav").is_visible())
            self.assertEqual(toggle.get_attribute("aria-expanded"), "false")
            toggle.tap()
            self.assertTrue(page.locator("#nav").is_visible())
            self.assertEqual(toggle.get_attribute("aria-expanded"), "true")
            R.assert_no_horizontal_scroll(self, page, "open menu")
            page.keyboard.press("Escape")
            self.assertFalse(page.locator("#nav").is_visible())
            toggle.tap()
            page.locator("#nav a", has_text="Services").tap()
            page.wait_for_url("**/services")
            self.assertIn("Websites that load instantly", page.content())
            self.assertEqual(page.problems, [])
        finally:
            page.ctx.close()

    def test_desktop_shows_the_menu_inline(self):
        page = self.b.page(1280, 800)
        try:
            self.visit(page, "/")
            self.assertFalse(page.locator(".nav-toggle").is_visible())
            for name in ("Services", "Work", "Journal", "About"):
                self.assertTrue(page.locator("#nav a", has_text=name).is_visible(), name)
            page.locator("#nav a", has_text="Work").click()
            page.wait_for_url("**/work")
            page.locator(".work-card").first.click()
            page.wait_for_url("**/work/harbor-cafe")
            self.assertIn("Harbor Cafe", page.locator("h1").inner_text())
        finally:
            page.ctx.close()

    def test_the_page_is_usable_without_scripts(self):
        ctx = self.b.browser.new_context(viewport={"width": 375, "height": 667}, java_script_enabled=False)
        page = ctx.new_page()
        try:
            page.goto(self.app.base + "/")
            self.assertTrue(page.locator("#nav a", has_text="Services").is_visible())      # the menu is plain links without the script
            self.assertTrue(page.locator(".card").first.is_visible())                      # nothing is hidden waiting for a scroll handler
        finally:
            ctx.close()

    def test_contact_form_end_to_end_on_a_phone(self):
        page = self.b.page(375, 667, mobile=True)
        try:
            self.visit(page, "/contact")
            page.fill("#name", "Browser Tester")
            page.fill("#email", "tester@example.org")
            page.select_option("#topic", "support")
            page.fill("#message", "Hello from a real browser, please call me back.")
            for sel in ("#name", "#email", "#topic", "#message"):
                self.assertGreaterEqual(page.locator(sel).bounding_box()["height"], 44, sel)
            R.assert_no_horizontal_scroll(self, page, "filled form")
            page.locator("button[type=submit]").tap()
            page.wait_for_url("**/thanks")
            self.assertTrue(page.locator("h1", has_text="Thank you").is_visible())
            self.assertEqual(self.app.sql("SELECT name, email, topic, message FROM messages WHERE email = ?", ("tester@example.org",)),
                             [("Browser Tester", "tester@example.org", "support", "Hello from a real browser, please call me back.")])
            self.assertEqual(page.problems, [])
        finally:
            page.ctx.close()

    def test_contact_form_errors_are_shown_next_to_the_fields(self):
        page = self.b.page(375, 667, mobile=True)
        page.expect_errors = True
        try:
            self.visit(page, "/contact")
            page.fill("#name", "X")
            page.fill("#email", "broken")
            page.fill("#message", "too short")
            page.locator("button[type=submit]").tap()
            page.wait_for_selector(".alert")
            self.assertTrue(page.locator("[role=alert]").is_visible())
            self.assertTrue(page.locator("#email-err").is_visible())
            self.assertEqual(page.input_value("#name"), "X")
            self.assertEqual(page.input_value("#email"), "broken")
            R.assert_no_horizontal_scroll(self, page, "form with errors")
            page.fill("#name", "Xavier")
            page.fill("#email", "xavier@example.org")
            page.fill("#message", "Now it is long enough to be sent.")
            page.locator("button[type=submit]").tap()
            page.wait_for_url("**/thanks")
        finally:
            page.ctx.close()

    def test_keyboard_users_reach_the_skip_link_first(self):
        page = self.b.page(1280, 800)
        try:
            self.visit(page, "/about")
            page.keyboard.press("Tab")
            self.assertEqual(page.evaluate("document.activeElement.className"), "skip")
            self.assertTrue(page.locator(".skip").is_visible())
        finally:
            page.ctx.close()

    def test_dark_scheme_keeps_text_readable(self):
        page = self.b.page(375, 667, mobile=True, scheme="dark")
        try:
            self.visit(page, "/")
            bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
            fg = page.evaluate("getComputedStyle(document.body).color")
            self.assertEqual(bg, "rgb(12, 14, 29)")
            self.assertEqual(fg, "rgb(238, 240, 255)")
        finally:
            page.ctx.close()

    def test_unknown_page_in_a_browser_shows_the_styled_404(self):
        page = self.b.page(375, 667, mobile=True)
        page.expect_errors = True
        try:
            r = page.goto(self.app.base + "/no/such/page")
            self.assertEqual(r.status, 404)
            self.assertTrue(page.locator("h1", has_text="Page not found").is_visible())
            R.assert_no_horizontal_scroll(self, page, "404")
        finally:
            page.ctx.close()


if __name__ == "__main__":
    unittest.main()

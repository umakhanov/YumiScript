"""The Mini App pages of examples/apps/miniapp and examples/apps/support_bot in Chromium: written in YumiScript (std.ui, YEP-0005), filled with the user that Telegram signed.

telegram.org is not asked: its script is replaced by a stand-in with WebApp.initData made by the tests' own signer.  Run:  cd tests/apps && python3 -m unittest -v test_miniapp_pages"""
import json
import unittest

import appsupport as A
import refsupport as R
import test_miniapp_native as M
import test_support_bot as S


@unittest.skipIf(R.sync_playwright is None or R.chrome_path() is None, "Playwright or Chromium is not there: NOT MEASURED")
class Pages(S.SupportCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.b = R.Browser()
        cls.addClassCleanup(cls.b.close)

    def telegram(self, data):
        page = self.b.page(375, 667, mobile=True)
        page.expect_errors = True
        self.addCleanup(page.ctx.close)
        page.route("https://telegram.org/**", lambda route: route.fulfill(content_type="text/javascript", body="window.Telegram = {WebApp: {initData: %s, ready() { window.shown = true; }, expand() {}}};" % json.dumps(data)))
        return page

    def test_support_bot_greets_shows_the_plan_and_logs_out(self):
        self.pay("p-1", 4242, 500)
        page = self.telegram(S.init_data(self.fake.token, {"id": 4242, "first_name": "Zoë <b>"}))
        page.goto("http://127.0.0.1:%d/app" % self.port)
        page.wait_for_selector("text=Hello, Zoë <b>!")
        page.wait_for_selector("text=Subscription active until")
        self.assertTrue(page.evaluate("window.shown"))
        self.assertEqual([c["name"] for c in page.context.cookies()], ["sid"])
        page.tap("text=Log out")
        page.wait_for_selector("text=You are logged out")
        self.assertEqual(page.context.cookies(), [])
        self.assertEqual(self.rows("select revoked from sessions"), [(1,)])
        page.reload()
        page.wait_for_selector("text=Subscription active until")                                  # Telegram's data opens a new session
        R.assert_no_horizontal_scroll(self, page)

    def test_support_bot_says_why_a_stranger_is_not_let_in(self):
        for data in ("", S.init_data("1:other", {"id": 1, "first_name": "A"})):
            page = self.telegram(data)
            page.goto("http://127.0.0.1:%d/app" % self.port)
            page.wait_for_selector("text=/Not logged in: ./")
            self.assertEqual(page.locator("text=Log out").count(), 0)
        c = S.Client(self.port)
        self.assertEqual(c.call("GET", "/app/plan")[0], 401)
        self.assertEqual(c.call("POST", "/app/logout", b"csrf=0", {"Content-Type": "application/x-www-form-urlencoded"})[0], 403)
        c, csrf = self.mini_login()
        self.assertEqual(c.call("POST", "/app/logout", b"csrf=" + b"0" * 64, {"Content-Type": "application/x-www-form-urlencoded"})[0], 403)
        self.assertEqual(c.call("POST", "/app/logout", b"csrf=" + csrf.encode(), {"Content-Type": "application/x-www-form-urlencoded"})[0], 200)

    def test_the_skeleton(self):
        server = A.Server(A.build(M.APP), ["--port", 0, "--token", M.TOKEN, "--max-age", 3600])
        self.addCleanup(server.close)
        for data, said in ((M.make_init_data(M.fields(user={"id": 7, "first_name": "Анна"})), "Hello, Анна!"), ("hash=0", "Not logged in: ")):
            page = self.telegram(data)
            page.goto(server.base + "/")
            page.wait_for_selector("text=" + said)
            self.assertEqual(page.locator("li").count(), 2)


if __name__ == "__main__":
    unittest.main()

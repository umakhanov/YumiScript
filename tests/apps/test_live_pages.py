"""The pages of examples/apps/chat_ws.yus and examples/apps/realtime in Chromium: a WebSocket and server-sent events on a page written in YumiScript (std.ui, YEP-0005).
Run:  cd tests/apps && python3 -m unittest -v test_live_pages"""
import re
import subprocess
import unittest

import appsupport as A
import refsupport as R


@unittest.skipIf(R.sync_playwright is None or R.chrome_path() is None, "Playwright or Chromium is not there: NOT MEASURED")
class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = R.Browser()
        cls.addClassCleanup(cls.b.close)

    def page(self):
        page = self.b.page(375, 667)
        page.route("**/favicon.ico", lambda route: route.fulfill(status=204))       # these small servers have no icon
        self.addCleanup(page.ctx.close)
        return page

    def start(self, source, *args):
        p = subprocess.Popen([str(A.build(source)), *args], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        return "http://127.0.0.1:" + re.search(r"(\d+)\s*$", p.stdout.readline())[1]

    def test_two_people_in_the_chat(self):
        base = self.start("examples/apps/chat_ws.yus")
        one, two = self.page(), self.page()
        one.goto(base)
        one.wait_for_selector("text=* you joined (1 here)")
        two.goto(base)
        one.wait_for_selector("text=* you joined (2 here)")
        two.fill("#m", "<b>hello</b>")
        two.keyboard.press("Enter")
        for page in (one, two):
            page.wait_for_selector("text=you: <b>hello</b>")
        self.assertEqual(two.input_value("#m"), "")
        two.goto("about:blank")
        one.wait_for_selector("text=* you left (1 here)")
        self.assertEqual((one.problems, two.problems), ([], []))

    def test_socket_and_events(self):
        page = self.page()
        page.goto(self.start("examples/apps/realtime/realtime.yus", "--port", "0"))
        page.wait_for_selector("#ws >> text=echo: hello")
        page.fill("#text", "again")
        page.click("text=Send")
        page.wait_for_selector("#ws >> text=echo: again")
        page.wait_for_function("document.querySelectorAll('#sse p').length === 3")
        page.wait_for_timeout(2500)                                      # the stream is over: it is not asked for again
        self.assertEqual([t.split("\n")[0].split(" second")[0] for t in page.locator("#sse p").all_inner_texts()], ["counter 1", "counter 2", "counter 3"])
        self.assertEqual(page.problems, [])


if __name__ == "__main__":
    unittest.main()

"""Reference application "chat": Chromium tests (Playwright; Google Chrome for Testing from the test tools of the tree).

Two real browser pages talk through the native chat server: a desktop profile (1280x800) and a phone profile (375x667, touch, device scale 2).  Checked: messages go both
ways, a message with markup is shown as text and never runs, no horizontal scroll and a reachable composer on the phone, history pagination with "Load older messages",
the nickname-taken error, permessage-deflate as Chromium negotiates it, and the reconnect: the server is stopped (SIGTERM, and a second time SIGKILL) and started again on
the same port, the page reconnects with backoff, a message typed while offline is delivered exactly once, history is intact.
Without Playwright or a Chromium executable (YUMI_TEST_CHROME) every test is SKIPPED with that reason (a skip is NOT a pass).
Run: python3 -m unittest -v test_ref_chat_browser   (from tests/apps)"""
import json
import signal
import socket
import threading
import time
import unittest

import appsupport as A
import refapps as R
import wsclient

try:
    from playwright.sync_api import sync_playwright
except ImportError:      # pragma: no cover
    sync_playwright = None

SRC = "examples/reference_apps/chat/src/main.yus"
DESKTOP = {"viewport": {"width": 1280, "height": 800}}
PHONE = {"viewport": {"width": 375, "height": 667}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2}


class Cable:
    """A TCP proxy on 127.0.0.1 between a page and the server: cut() ends every connection and refuses new ones, join() lets them through again.
    deaf = True: what the page sends arrives, what the server answers is lost."""

    def __init__(self, port):
        self.to, self.whole, self.deaf, self.open = port, True, False, []
        self.door = socket.create_server(("127.0.0.1", 0))
        self.port = self.door.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                near, _ = self.door.accept()
            except OSError:
                return
            if not self.whole:
                near.close()
                continue
            far = socket.create_connection(("127.0.0.1", self.to))
            self.open += [near, far]
            for a, b, back in ((near, far, False), (far, near, True)):
                threading.Thread(target=self.pump, args=(a, b, back), daemon=True).start()

    def pump(self, a, b, back):
        try:
            while data := a.recv(65536):
                if not (back and self.deaf):
                    b.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def cut(self):
        self.whole = False
        for s in self.open:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.open = []

    def join(self):
        self.whole = True

    def close(self):
        self.cut()
        self.door.close()


@R.skip_unless_browser
class TestChatInChromium(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=R.chrome_path(), args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def start(self, *extra, port=0):
        d = R.temp_dir(self)
        app = R.App(self.elf, ["--port", port, "--db", d / "chat.db", "--rate", "1000", "--burst", "1000", *extra])
        self.addCleanup(app.close)
        self.app = app
        return app

    def page(self, profile, browser=None):
        ctx = (browser or self.browser).new_context(**profile)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.set_default_timeout(20000)
        page.problems = []
        page.lines = []                                               # every WebSocket that the page opened, as the browser saw it
        page.on("websocket", lambda ws: page.lines.append(ws.url))
        page.on("pageerror", lambda e: page.problems.append("pageerror: %s" % e))
        page.on("console", lambda m: page.problems.append("console %s: %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
        return page

    def join(self, page, nick, room="lobby"):
        page.goto(self.app.base + "/r/" + room)
        page.fill("#nick", nick)
        self.assertEqual(page.input_value("#room"), room)             # the room of the address is in the form
        page.click("#join button[type=submit]")
        page.wait_for_selector("#status[data-state=open]")

    def say(self, page, text):
        page.fill("#text", text)
        page.press("#text", "Enter")

    def texts(self, page):
        return page.eval_on_selector_all("#log li.msg p", "els => els.map(e => e.textContent)")

    def wait_text(self, page, text, count=1):
        R.wait_for(lambda: self.texts(page).count(text) >= count, what="%r in the log (have %r)" % (text, self.texts(page)))

    def no_hscroll(self, page):
        got = page.evaluate("() => ({doc: document.documentElement.scrollWidth, win: window.innerWidth, body: document.body.scrollWidth, log: (document.getElementById('log') || document.body).scrollWidth, logw: (document.getElementById('log') || document.documentElement).clientWidth})")          # the log exists once the visitor is in
        self.assertLessEqual(got["doc"], got["win"], got)
        self.assertLessEqual(got["body"], got["win"], got)
        self.assertLessEqual(got["log"], got["logw"], got)

    # ------------------------------------------------------------------
    def test_two_browsers_talk_desktop_and_phone(self):
        self.start()
        ann = self.page(DESKTOP)
        bob = self.page(PHONE)
        self.join(ann, "ann")
        self.join(bob, "bob")
        R.wait_for(lambda: "2 people" in ann.inner_text("#online"), what="two people online")
        self.assertIn("2 people", bob.inner_text("#online"))
        self.say(ann, "hello from the desktop")
        self.wait_text(bob, "hello from the desktop")
        self.say(bob, "hi from the phone")
        self.wait_text(ann, "hi from the phone")
        self.wait_text(bob, "hi from the phone")
        # own messages are on the right and confirmed (not pending); the other's are on the left
        self.assertEqual(ann.eval_on_selector_all("#log li.me p", "els => els.map(e => e.textContent)"), ["hello from the desktop"])
        self.assertEqual(ann.locator("#log li.pending").count(), 0)
        self.assertEqual(bob.eval_on_selector_all("#log li.me p", "els => els.map(e => e.textContent)"), ["hi from the phone"])
        # the join of the other is announced, the title shows the room
        self.assertIn("bob joined", ann.inner_text("#log"))
        self.assertEqual(ann.inner_text("#title"), "#lobby")
        self.assertEqual(ann.title(), "lobby - YumiScript chat")
        self.assertEqual(ann.url, self.app.base + "/r/lobby")
        self.assertEqual(ann.problems + bob.problems, [])             # no console errors, no Content-Security-Policy violation

    def test_markup_in_messages_is_text_and_never_runs(self):
        self.start()
        ann = self.page(DESKTOP)
        bob = self.page(DESKTOP)
        self.join(ann, "ann")
        self.join(bob, "bob")
        attacks = ["<img src=x onerror=\"window.__xss=1\">", "<script>window.__xss=2</script>", "<b>bold</b> &amp; &lt;", "javascript:window.__xss=3", "\"><svg onload=window.__xss=4>"]
        for a in attacks:
            self.say(ann, a)
        for a in attacks:
            self.wait_text(bob, a)
            self.wait_text(ann, a)
        for p in (ann, bob):
            self.assertIsNone(p.evaluate("window.__xss"))
            self.assertEqual(p.locator("#log img, #log script, #log svg, #log p b, #log p i").count(), 0)
            self.assertEqual(p.locator("#log li.msg p *").count(), 0)         # message text has no child elements at all
        # a nickname with markup is text too
        carl = self.page(DESKTOP)
        carl.goto(self.app.base + "/")
        carl.fill("#nick", "<i>carl</i>")
        carl.click("#join button[type=submit]")
        carl.wait_for_selector("#status[data-state=open]")
        self.say(carl, "markup nick")
        self.wait_text(ann, "markup nick")
        self.assertEqual(ann.eval_on_selector_all("#log li.msg .nick", "els => els.map(e => e.textContent)").count("<i>carl</i>"), 1)
        self.assertEqual(ann.locator("#log i").count(), 0)
        self.assertEqual(ann.problems + bob.problems + carl.problems, [])
        # the same attacks are in the stored history, and a page that loads them from the API shows them as text as well
        dave = self.page(DESKTOP)
        self.join(dave, "dave")
        for a in attacks:
            self.assertIn(a, self.texts(dave))
        self.assertIsNone(dave.evaluate("window.__xss"))

    def test_phone_layout_has_no_horizontal_scroll_and_a_reachable_composer(self):
        self.start()
        bob = self.page(PHONE)
        ann = self.page(DESKTOP)
        self.join(ann, "ann")
        bob.goto(self.app.base + "/")
        self.no_hscroll(bob)                                          # the join form
        bob.fill("#nick", "bob")
        bob.click("#join button[type=submit]")
        bob.wait_for_selector("#status[data-state=open]")
        for text in ("W" * 400, "word " * 80, "\U0001F600" * 60, "https://example.com/" + "a" * 300, "line\n" * 20):
            self.say(ann, text)
        for text in ("W" * 400, "word " * 80):
            self.wait_text(bob, text.strip())
        time.sleep(0.3)
        self.no_hscroll(bob)
        box = bob.locator("#text").bounding_box()
        self.assertGreaterEqual(box["y"], 0)
        self.assertLessEqual(box["y"] + box["height"], 667, box)       # the input is inside the 375x667 screen
        self.assertGreaterEqual(box["height"], 36)
        self.assertGreaterEqual(bob.locator("#go").bounding_box()["height"], 44)          # a finger-sized button
        self.assertEqual(bob.evaluate("parseFloat(getComputedStyle(document.getElementById('text')).fontSize)"), 16)      # iOS does not zoom a 16 px field
        self.assertEqual(bob.evaluate("document.querySelector('meta[name=viewport]').content.indexOf('width=device-width') >= 0"), True)
        # tapping works (touch events) and the newest message is in view
        bob.fill("#text", "tapped")
        bob.tap("#go")
        self.wait_text(bob, "tapped")
        inview = bob.evaluate("() => { const log = document.getElementById('log'); return log.scrollHeight - log.scrollTop - log.clientHeight < 5; }")
        self.assertTrue(inview)
        self.assertEqual(bob.problems + ann.problems, [])

    def test_history_pagination_in_the_page(self):
        app = self.start()
        seed = wsclient.WS(app.port, "/ws/old?nick=seed", timeout=10)
        seed.recv_message()
        for i in range(120):
            seed.send_text(json.dumps({"t": "msg", "text": "old message %03d" % i}))
        got = 0
        while got < 120:
            m = seed.recv_message()
            if isinstance(m, str) and json.loads(m)["t"] == "msg":
                got += 1
        seed.close()
        page = self.page(PHONE)
        self.join(page, "reader", "old")
        R.wait_for(lambda: len(self.texts(page)) == 50, what="50 messages")
        self.assertEqual(self.texts(page)[0], "old message 070")
        self.assertEqual(self.texts(page)[-1], "old message 119")
        self.assertTrue(page.is_visible("#older"))
        page.click("#older")
        R.wait_for(lambda: len(self.texts(page)) == 100, what="100 messages")
        self.assertEqual(self.texts(page)[0], "old message 020")
        page.click("#older")
        R.wait_for(lambda: len(self.texts(page)) == 120, what="120 messages")
        self.assertEqual(self.texts(page), ["old message %03d" % i for i in range(120)])       # in order, no duplicate, no gap
        self.assertFalse(page.is_visible("#older"))
        self.assertEqual(page.problems, [])

    def test_nickname_taken_and_leave(self):
        self.start()
        a = self.page(DESKTOP)
        b = self.page(DESKTOP)
        self.join(a, "ann")
        b.goto(self.app.base + "/r/lobby")
        b.fill("#nick", "ann")
        b.click("#join button[type=submit]")
        R.wait_for(lambda: b.inner_text("#joinerr"), what="the nickname error")
        self.assertIn("already taken", b.inner_text("#joinerr"))
        self.assertTrue(b.is_visible("#join"))
        b.fill("#nick", "   ")
        b.click("#join button[type=submit]")
        self.assertIn("Nickname", b.inner_text("#joinerr"))
        b.fill("#nick", "bob")
        b.fill("#room", "Bad Room")
        b.click("#join button[type=submit]")
        self.assertIn("Room", b.inner_text("#joinerr"))
        b.fill("#room", "lobby")
        b.click("#join button[type=submit]")
        b.wait_for_selector("#status[data-state=open]")
        a.click("#back")
        self.assertTrue(a.is_visible("#join"))
        R.wait_for(lambda: "1 person" in b.inner_text("#online"), what="one person left")
        # the nickname is remembered by the browser
        a.reload()
        self.assertEqual(a.input_value("#nick"), "ann")

    def handshakes(self, page):
        """what the server agreed to in the handshake of every WebSocket of the page, from the browser's own network log"""
        found = []
        log = page.context.new_cdp_session(page)
        log.on("Network.webSocketHandshakeResponseReceived", lambda e: found.append({k.lower(): v for k, v in e["response"]["headers"].items()}.get("sec-websocket-extensions", "")))
        log.send("Network.enable")
        return found

    def test_javascript_eval_stays_forbidden(self):
        """the policy of the page allows WebAssembly ('wasm-unsafe-eval') and still no text that becomes JavaScript"""
        self.start()
        page = self.page(DESKTOP)
        page.goto(self.app.base + "/")
        page.wait_for_selector("#nick")
        got = page.evaluate("""() => new Promise((done) => {
            const out = {};
            document.addEventListener('securitypolicyviolation', (e) => { out.blocked = e.blockedURI; });
            const s = document.createElement('script'); s.textContent = "try { eval('window.__evil = 1'); } catch (e) { window.__refused = e.name; } window.__inline = 1"; document.head.append(s);
            setTimeout(() => done({blocked: out.blocked, evil: window.__evil, inline: window.__inline}), 200);
        })""")
        self.assertEqual(got, {"blocked": "inline", "evil": None, "inline": None})
        self.assertEqual(page.evaluate("() => new Promise((done) => { document.addEventListener('securitypolicyviolation', (e) => done(e.blockedURI)); setTimeout(\"window.__evil = 1\", 0); setTimeout(() => done('ran: ' + window.__evil), 300); })"), "eval")

    def test_permessage_deflate_as_chromium_negotiates_it(self):
        self.start()
        page = self.page(DESKTOP)
        answers = self.handshakes(page)
        self.join(page, "ann")
        self.assertIn("permessage-deflate", answers[-1])
        long_text = "compressible text " * 40
        self.say(page, long_text)
        self.wait_text(page, long_text.strip())
        self.assertEqual(page.problems, [])
        self.app.stop()
        app2 = self.start("--no-deflate")
        page2 = self.page(DESKTOP)
        answers = self.handshakes(page2)
        self.join(page2, "ann")
        self.assertEqual(answers, [""])

    def reconnect_case(self, hard):
        app = self.start(port=R.free_port())
        ann = self.page(DESKTOP)
        bob = self.page(PHONE)
        self.join(ann, "ann")
        self.join(bob, "bob")
        self.say(ann, "before the restart")
        self.wait_text(bob, "before the restart")
        t0 = time.monotonic()
        if hard:
            app.stop(signal.SIGKILL)
        else:
            app.stop()
        ann.wait_for_selector("#status[data-state=reconnecting]")
        before = len(ann.lines)
        bob.wait_for_selector("#status[data-state=reconnecting]")
        # typed while the server is away: shown as pending and kept in the outbox
        self.say(ann, "typed while offline")
        self.assertEqual(ann.locator("#log li.pending").count(), 1)
        ann.wait_for_timeout(1500)                                    # a few failed attempts with the backoff growing
        tries = len(ann.lines) - before
        self.assertGreaterEqual(tries, 1)
        app.start()
        ann.wait_for_selector("#status[data-state=open]", timeout=30000)
        bob.wait_for_selector("#status[data-state=open]", timeout=30000)
        back = time.monotonic() - t0
        self.wait_text(ann, "typed while offline")
        self.wait_text(bob, "typed while offline")
        R.wait_for(lambda: ann.locator("#log li.pending").count() == 0, what="the pending message to be confirmed")
        time.sleep(0.5)
        # exactly once everywhere, in the history too, and the old message is still there
        for p in (ann, bob):
            self.assertEqual(self.texts(p).count("typed while offline"), 1, self.texts(p))
            self.assertEqual(self.texts(p).count("before the restart"), 1)
        h = R.get_json(app.base + "/api/history/lobby")[1]["messages"]
        self.assertEqual([m["text"] for m in h], ["before the restart", "typed while offline"])
        # and the chat works again in both directions
        self.say(bob, "welcome back")
        self.wait_text(ann, "welcome back")
        print("CHAT-RECONNECT %s: both pages online again %.1f s after the stop (backoff attempts of ann: up to %d)" % ("SIGKILL" if hard else "SIGTERM", back, tries))
        problems = [p for p in ann.problems + bob.problems if "WebSocket connection" not in p and "ERR_CONNECTION_REFUSED" not in p]
        self.assertEqual(problems, [])

    def test_reconnect_after_the_server_stops_and_starts_again(self):
        self.reconnect_case(False)

    def test_reconnect_after_the_server_is_killed(self):
        self.reconnect_case(True)

    def behind(self, app, cable):
        browser = self.pw.chromium.launch(executable_path=R.chrome_path(), args=["--no-sandbox", "--host-resolver-rules=MAP 127.0.0.1:%d 127.0.0.1:%d" % (app.port, cable.port)])
        self.addCleanup(browser.close)
        return browser

    def test_a_message_whose_answer_was_lost_is_not_doubled(self):
        """The server got the message, its answer never came: the page sends it again with the same id, and everybody still sees it once."""
        app = self.start()
        cable = Cable(app.port)
        self.addCleanup(cable.close)
        ann = self.page(DESKTOP, browser=self.behind(app, cable))
        bob = self.page(DESKTOP)
        self.join(ann, "ann")
        self.join(bob, "bob")
        cable.deaf = True
        self.say(ann, "sent once")
        self.wait_text(bob, "sent once")                              # it did arrive
        self.assertEqual(ann.locator("#log li.pending").count(), 1)   # ann does not know it
        cable.cut()
        cable.deaf = False
        ann.wait_for_selector("#status[data-state=reconnecting]")
        cable.join()
        ann.wait_for_selector("#status[data-state=open]")
        R.wait_for(lambda: ann.locator("#log li.pending").count() == 0, what="the message to be confirmed")
        time.sleep(0.5)
        for p in (ann, bob):
            self.assertEqual(self.texts(p), ["sent once"])
        self.assertEqual([m["text"] for m in R.get_json(app.base + "/api/history/lobby")[1]["messages"]], ["sent once"])

    def test_replay_fills_the_gap_for_a_page_that_was_offline(self):
        """A page that lost the network (the socket is cut by the test) misses messages that others send meanwhile; on reconnect it gets them by replay."""
        app = self.start()
        cable = Cable(app.port)
        self.addCleanup(cable.close)
        # this browser reaches the server only through the cable; the address stays the server's own, which it insists on
        ann = self.page(DESKTOP, browser=self.behind(app, cable))
        self.join(ann, "ann")
        self.assertGreater(len(cable.open), 0, "the page does not go through the cable")
        cable.cut()
        ann.wait_for_selector("#status[data-state=reconnecting]")
        other = wsclient.WS(app.port, "/ws/lobby?nick=zed", timeout=10)
        other.recv_message()
        for t in ("missed 1", "missed 2", "missed 3"):
            other.send_text(json.dumps({"t": "msg", "text": t}))
            other.recv_message()
        self.assertEqual([t for t in self.texts(ann) if t.startswith("missed")], [])
        cable.join()
        for t in ("missed 1", "missed 2", "missed 3"):
            self.wait_text(ann, t)
        self.assertEqual([t for t in self.texts(ann) if t.startswith("missed")], ["missed 1", "missed 2", "missed 3"])
        other.close()


if __name__ == "__main__":
    unittest.main()

"""examples/reference_apps/booking: the site of a hairdresser, used the way a guest and the owner use it, and its bot against a simulator of Telegram (not Telegram).

Run:  cd tests/apps && python3 -m unittest -v test_ref_booking      (YUMI_TEST_CHROME names a Chromium; without it one test is a skip)"""
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import appsupport as A
import refsupport as R

HERE = A.ROOT / "examples/reference_apps/booking"
PASSWORD = "secret password"


class Booking(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="booking_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "YUMI_HELPER_DIR": str(A.helper_dir())}

    def program(self, name):
        return str(A.build("examples/reference_apps/booking/src/%s.yus" % name))

    def start(self, name, **env):
        with open(self.dir / (name + ".log"), "wb") as log:
            p = subprocess.Popen([self.program(name)], cwd=self.dir, env={**self.env, **env}, stdout=subprocess.PIPE, stderr=log, text=True)
        self.addCleanup(lambda: (p.terminate(), p.wait(20), p.stdout.close()))
        return p

    def site(self, **env):
        done = subprocess.run([self.program("password")], input=PASSWORD + "\n", cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout[-6:]), (0, "Saved\n"), done.stderr)
        self.base = self.start("main", YUMI_PORT="0", **env).stdout.readline().strip()
        self.assertRegex(self.base, r"^http://127\.0\.0\.1:\d+$")

    def times(self, client, service="cut"):
        return re.findall(r'href="(/book/%s/[^"]+)"' % service, client.get("/book/" + service).text)

    def sql(self, text, *values):
        db = sqlite3.connect(self.dir / "booking.sqlite", timeout=20)
        try:
            with db:
                return db.execute(text, values).fetchall()
        finally:
            db.close()

    def test_a_guest(self):
        self.site(BOOKING_BOT="studio_bot")
        ann, bob = R.Client(self.base), R.Client(self.base)
        self.assertEqual(re.findall(r'href="(/book/\w+)"', ann.get("/").text), ["/book/cut", "/book/beard", "/book/colour"])
        first = self.times(ann)[0]
        self.assertTrue(first.endswith("/10:00"))
        self.assertIn("<form", ann.get(first).text)
        for guest, phone in (("Ann", "12"), ("  ", "+1 555 0101"), ("x" * 81, "+1 555 0101")):
            refused = ann.post(first, form={"guest": guest, "phone": phone})
            self.assertEqual(refused.status, 422)
            self.assertIn("A name and a phone number, please", refused.text)
        made = ann.post(first, form={"guest": "Ann <b>", "phone": "+1 555 0101"})
        self.assertEqual(made.status, 303)
        page = ann.get(made.header("Location")).text
        self.assertIn("See you, Ann &lt;b&gt;!", page)
        self.assertIn('href="https://t.me/studio_bot?start=%s"' % made.header("Location").split("/")[-1], page)
        # the time and those that would run into it are gone, for everybody
        self.assertEqual(bob.post(first, form={"guest": "Bob", "phone": "+1 555 0102"}).status, 409)
        self.assertTrue(self.times(bob)[0].endswith("/11:00"))
        self.assertTrue(self.times(bob, "beard")[0].endswith("/11:00"))
        self.assertEqual(bob.post(made.header("Location") + "/cancel", form={}).status, 200)
        self.assertEqual((self.times(bob)[0], ann.get(made.header("Location")).status), (first, 404))
        for path, status in (("/book/nothing", 404), ("/book/cut/2020-01-01/10:00", 409), (first[:-5] + "10:07", 409), (first[:-5] + "ten", 409), ("/visit/0000", 404)):
            self.assertEqual(bob.get(path).status, status, path)

    def test_twenty_guests_want_one_time(self):
        self.site()
        first, answers = self.times(R.Client(self.base))[0], []
        together = [threading.Thread(target=lambda n=n: answers.append(R.Client(self.base).post(first, form={"guest": "Guest %d" % n, "phone": "+1 555 0101"}).status)) for n in range(20)]
        for t in together:
            t.start()
        for t in together:
            t.join()
        self.assertEqual(sorted(answers), [303] + [409] * 19)
        self.assertEqual(self.sql("SELECT count(*) FROM visits"), [(1,)])

    def test_the_owner(self):
        self.site()
        guest, owner = R.Client(self.base), R.Client(self.base)
        first = self.times(guest)[0]
        day = first.split("/")[3]
        guest.post(first, form={"guest": "Ann", "phone": "+1 555 0101"})
        code = self.sql("SELECT code FROM visits")[0][0]
        for path, form in (("/owner", None), ("/owner/cancel/" + code, {}), ("/owner/close", {"day": day}), ("/owner/open", {"day": day})):
            answer = guest.get(path) if form is None else guest.post(path, form=form)
            self.assertEqual((answer.status, answer.header("Location")), (303, "/login"), path)
        self.assertEqual(self.sql("SELECT (SELECT count(*) FROM visits), (SELECT count(*) FROM closed)"), [(1, 0)])
        self.assertEqual(owner.post("/login", form={"password": "wrong"}).status, 401)
        self.assertEqual(owner.post("/login", form={"password": PASSWORD}).header("Location"), "/owner")
        self.assertIn("+1 555 0101", owner.get("/owner").text)
        owner.post("/owner/close", form={"day": day})
        owner.post("/owner/close", form={"day": "yesterday"})
        self.assertEqual(self.sql("SELECT day FROM closed"), [(day,)])
        self.assertNotIn(day, " ".join(self.times(guest)))
        owner.post("/owner/open", form={"day": day})
        self.assertIn(day, " ".join(self.times(guest)))
        owner.post("/owner/cancel/" + code, form={})
        self.assertIn("Nobody yet", owner.get("/owner").text)
        owner.post("/logout", form={})
        self.assertEqual(owner.get("/owner").status, 303)
        for _ in range(5):
            guest.post("/login", form={"password": "wrong"})
        self.assertIn("Too many attempts", guest.post("/login", form={"password": PASSWORD}).text)

    def test_the_bot(self):
        """a simulator of Telegram on this machine, not Telegram"""
        from yumiscript_core import telegram_sim as sim
        self.site()
        client = R.Client(self.base)
        first = self.times(client)[0]
        client.post(first, form={"guest": "Ann", "phone": "+1 555 0101"})
        code = self.sql("SELECT code FROM visits")[0][0]
        self.sql("INSERT INTO visits (code, service, day, start, minutes, guest, phone, chat) VALUES ('b', 'beard', date('now', 'localtime', '+1 day'), 1000, 30, 'Bob', '1', 7)")
        self.sql("INSERT INTO visits (code, service, day, start, minutes, guest, phone, chat) VALUES ('c', 'beard', date('now', 'localtime', '+3 day'), 1000, 30, 'Cy', '1', 8)")
        person = {"id": 5, "is_bot": False, "first_name": "Ann"}
        updates = [{"update_id": n, "message": {"message_id": n, "date": 1797984000, "chat": {"id": 5, "type": "private"}, "from": person, "text": text}} for n, text in enumerate(["/start", "/start " + code], 1)]
        with sim.simulator(updates) as (url, server):
            self.start("bot", TELEGRAM_BOT_TOKEN="123456:SIMULATOR_TOKEN_NOT_REAL", TELEGRAM_API_URL=url)
            self.assertTrue(R.wait_until(lambda: len(sim.sent(server)) >= 3, 30), (self.dir / "bot.log").read_text())
            said = {}
            for m in sim.sent(server):
                said.setdefault(int(m["chat_id"]), []).append(m["text"])
        self.assertEqual(said[5][0], "Open me with the link on the page of your visit.")
        self.assertRegex(said[5][1], r"^I will remind you the day before: Haircut on \d\d\.\d\d at 10:00\.$")
        self.assertRegex(said[7][0], r"^Tomorrow: Beard trim on \d\d\.\d\d at 16:40\. See you!$")
        self.assertNotIn(8, said)
        self.assertEqual(self.sql("SELECT code FROM visits WHERE reminded = 1"), [("b",)])

    def test_its_own_tests(self):
        for name in ("rules", "store"):
            done = subprocess.run([A.build("examples/reference_apps/booking/tests/test_%s.yus" % name)], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_in_a_browser_with_the_size_of_a_phone(self):
        if not (R.chrome_path() and R.sync_playwright):
            self.skipTest("no Chromium: set YUMI_TEST_CHROME")
        self.site()
        browser = R.Browser()
        self.addCleanup(browser.close)
        page = browser.page(375, 667, mobile=True)
        page.expect_errors = True
        page.goto(self.base)
        page.get_by_role("link", name="Choose a time").first.tap()
        page.get_by_role("link", name="12:30").first.wait_for()
        R.assert_no_horizontal_scroll(self, page)
        page.get_by_role("link", name="12:30").first.tap()
        page.get_by_label("Your name").fill("Ann")
        page.get_by_label("Phone").fill("12")
        page.get_by_role("button", name="Book").tap()
        page.get_by_text("A name and a phone number, please").wait_for()
        self.assertEqual(page.get_by_label("Your name").input_value(), "Ann")
        page.get_by_label("Phone").fill("+1 555 0101")
        page.get_by_role("button", name="Book").tap()
        page.get_by_role("heading", name="See you, Ann!").wait_for()
        page.goto(self.base + "/login")
        page.get_by_label("Password").fill(PASSWORD)
        page.get_by_role("button", name="Enter").tap()
        page.get_by_text("+1 555 0101").first.wait_for(timeout=30000)
        R.assert_no_horizontal_scroll(self, page)


if __name__ == "__main__":
    unittest.main()

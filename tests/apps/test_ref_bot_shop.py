"""examples/reference_apps/bot_shop: a shop in Telegram with a cart, a payment and the owner's page, used the way a buyer and the owner use it.

The bot talks to a simulator of Telegram and the money goes through the imitator of a payment service that belongs to the example: neither is the real thing.
Run:  cd tests/apps && python3 -m unittest -v test_ref_bot_shop      (YUMI_TEST_CHROME names a Chromium; without it one test is a skip)"""
import re
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A
import refsupport as R

HERE = A.ROOT / "examples/reference_apps/bot_shop"
PASSWORD, KEY = "secret password", "not-a-real-key-0123456789"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BotShop(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="bot_shop_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        port = free_port()
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "YUMI_HELPER_DIR": str(A.helper_dir()), "PAY_KEY": KEY, "SHOP_URL": f"http://127.0.0.1:{port}"}
        done = subprocess.run([self.program("password")], input=PASSWORD + "\n", cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout[-6:]), (0, "Saved\n"), done.stderr)
        self.shop = self.start("main", YUMI_PORT=str(port)).stdout.readline().strip()
        self.assertEqual(self.shop, self.env["SHOP_URL"])

    def program(self, name):
        return str(A.build("examples/reference_apps/bot_shop/src/%s.yus" % name))

    def start(self, name, **env):
        with open(self.dir / (name + ".log"), "wb") as log:
            p = subprocess.Popen([self.program(name)], cwd=self.dir, env={**self.env, **env}, stdout=subprocess.PIPE, stderr=log, text=True)
        self.addCleanup(lambda: (p.terminate(), p.wait(20), p.stdout.close()))
        return p

    def sql(self, text, *values):
        db = sqlite3.connect(self.dir / "shop.sqlite", timeout=20)
        try:
            with db:
                return db.execute(text, values).fetchall()
        finally:
            db.close()

    def owner(self):
        client = R.Client(self.shop)
        self.assertEqual(client.post("/login", form={"password": PASSWORD}).header("Location"), "/")
        return client

    def test_from_the_first_word_to_the_parcel(self):
        from yumiscript_core import telegram_sim as sim
        pay = self.start("pay", YUMI_PORT="0").stdout.readline().strip()
        ids = dict(self.sql("SELECT name, id FROM products"))
        person = {"id": 5, "is_bot": False, "first_name": "Ann"}
        chat = {"id": 5, "type": "private"}
        words = ["/start", f"add {ids['Cup']}", f"add {ids['Cup']}", f"add {ids['Cup']}", f"add {ids['Honey']}", "/cart", f"less {ids['Honey']}", "order", "order"]
        updates = []
        for n, text in enumerate(words, 1):
            if text[0] == "/":
                updates.append({"update_id": n, "message": {"message_id": n, "date": 1797984000, "chat": chat, "from": person, "text": text}})
            else:
                updates.append({"update_id": n, "callback_query": {"id": str(n), "from": person, "chat_instance": "sim", "data": text, "message": {"message_id": 100, "date": 1797984000, "chat": chat, "text": "x"}}})
        with sim.simulator(updates) as (url, server):
            self.start("bot", TELEGRAM_BOT_TOKEN="123456:SIMULATOR_TOKEN_NOT_REAL", TELEGRAM_API_URL=url, PAY_URL=pay)
            said = lambda: sim.sent(server)
            self.assertTrue(R.wait_until(lambda: len(said()) >= 4, 30), (self.dir / "bot.log").read_text())
            texts = [m["text"] for m in said()]
            self.assertEqual(texts[0], "What would you like?")
            self.assertEqual(texts[1], "Cup × 2 = 24.00 €\nHoney × 1 = 9.00 €\n\nTogether 33.00 €")
            self.assertEqual([m["text"] for m in sim.sent(server, "answerCallbackQuery") if m.get("text")], ["In the cart: 1", "In the cart: 2", "In the cart: 2", "In the cart: 1"])
            self.assertEqual([m["text"] for m in sim.sent(server, "editMessageText")], ["Cup × 2 = 24.00 €\n\nTogether 24.00 €"])
            self.assertRegex(texts[2], r"^Order 1: 24\.00 €\. ")
            self.assertEqual(texts[3], "The cart is empty")
            self.assertEqual(self.sql("SELECT stock FROM products WHERE name = 'Cup'"), [(0,)])
            link = re.search(r"http://127\.0\.0\.1:\d+(/pay/\w+/2400/\w+)", str(said()[2]["reply_markup"]))[1]
            buyer = R.Client(pay)
            self.assertIn("24.00 €", buyer.get(link).text)
            for wrong in (link.replace("/2400/", "/1/"), link[:-1] + ("0" if link[-1] != "0" else "1")):
                self.assertEqual((buyer.get(wrong).status, buyer.post(wrong, form={}).status), (403, 403), wrong)
            self.assertEqual(self.sql("SELECT state FROM orders"), [("new",)])
            for _ in range(2):                                         # the button pressed twice
                self.assertIn("You can go back to Telegram", buyer.post(link, form={}).text)
            self.assertTrue(R.wait_until(lambda: len(said()) >= 5, 30))
            self.assertTrue(said()[4]["text"].startswith("Order 1: Thank you"), said()[4])
            owner = self.owner()
            page = owner.get("/").text
            for text in ("Earned: 24.00 €", "Cup × 2", "paid, to be sent"):
                self.assertIn(text, page)
            self.assertEqual(owner.post("/sent/1", form={}).status, 303)
            self.assertTrue(R.wait_until(lambda: len(said()) >= 6, 30))
            self.assertEqual(said()[5]["text"], "Order 1: Your parcel is on its way!")
            owner.post("/sent/1", form={})
            # nobody pays the next one for 30 minutes: the goods are free again and the buyer hears it
            self.sql("INSERT INTO orders (code, chat, cents, made) VALUES ('old', 5, 900, 1)")
            self.sql("INSERT INTO lines VALUES (2, ?, 'Honey', 900, 1)", ids["Honey"])
            self.assertTrue(R.wait_until(lambda: len(said()) >= 7, 30))
            self.assertIn("Order 2: Nobody paid", said()[6]["text"])
            self.assertEqual(self.sql("SELECT stock FROM products WHERE name = 'Honey'"), [(6,)])
            self.assertEqual(len(said()), 7)

    def test_nobody_else_can_say_that_it_is_paid(self):
        self.sql("INSERT INTO orders (code, chat, cents, made) VALUES ('abc', 5, 900, 1)")
        stranger = R.Client(self.shop)
        self.assertEqual(stranger.post("/paid", json_body={"code": "abc", "cents": 900, "sign": "0" * 64}).status, 403)
        self.assertEqual(stranger.post("/paid", json_body={"code": "abc", "cents": 900}).status, 422)
        self.assertEqual(self.sql("SELECT state FROM orders"), [("new",)])

    def test_the_owner(self):
        stranger, owner = R.Client(self.shop), self.owner()
        for path, form in (("/", None), ("/sent/1", {}), ("/goods", {"name": "x", "price": "1", "stock": "1"})):
            answer = stranger.get(path) if form is None else stranger.post(path, form=form)
            self.assertEqual((answer.status, answer.header("Location")), (303, "/login"), path)
        self.assertEqual(stranger.post("/login", form={"password": "wrong"}).status, 401)
        self.assertEqual(owner.post("/goods", form={"name": "Mug <b>", "price": "7,50", "stock": "3"}).status, 303)
        self.assertIn("Mug &lt;b&gt;", owner.get("/").text)
        for price, stock in (("free", "3"), ("0", "3"), ("2", "-1"), ("2", "many")):
            answer = owner.post("/goods", form={"name": "Honey", "price": price, "stock": stock})
            self.assertEqual(answer.status, 422)
            self.assertIn("A price like 4.50", answer.text)
        self.assertEqual(self.sql("SELECT cents, stock FROM products WHERE name IN ('Honey', 'Mug <b>') ORDER BY name"), [(900, 5), (750, 3)])
        owner.post("/logout", form={})
        self.assertEqual(owner.get("/").status, 303)

    def test_no_key_no_shop(self):
        done = subprocess.run([self.program("bot")], cwd=self.dir, env={**self.env, "PAY_KEY": "short"}, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, "PAY_KEY is missing" in done.stderr), (1, True), done.stderr)

    def test_its_own_tests(self):
        done = subprocess.run([A.build("examples/reference_apps/bot_shop/tests/test_store.yus")], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_owner_with_a_phone(self):
        if not (R.chrome_path() and R.sync_playwright):
            self.skipTest("no Chromium: set YUMI_TEST_CHROME")
        self.sql("INSERT INTO orders (code, chat, cents, made, state) VALUES ('abc', 5, 900, 1, 'paid')")
        self.sql("INSERT INTO lines VALUES (1, 1, 'Honey', 900, 1)")
        browser = R.Browser()
        self.addCleanup(browser.close)
        page = browser.page(375, 667, mobile=True)
        page.goto(self.shop)
        page.get_by_label("Password").fill(PASSWORD)
        page.get_by_role("button", name="Enter").tap()
        page.get_by_text("Honey × 1").first.wait_for()
        R.assert_no_horizontal_scroll(self, page)
        page.get_by_role("button", name="Sent").tap()
        page.get_by_text("sent", exact=True).first.wait_for()
        self.assertEqual(self.sql("SELECT state FROM orders"), [("sent",)])


if __name__ == "__main__":
    unittest.main()

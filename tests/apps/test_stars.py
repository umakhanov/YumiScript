"""Payment with Telegram Stars, albums and the other kinds of updates of std.telegram, against an imitator of the Bot API that is made here (fake_telegram.py).  No real payment is made and
Telegram is not asked.  What is measured: a payment is counted once whatever happens around it, the question before it is answered in time, nothing that was paid is lost.

Run:  cd tests/apps && python3 -m unittest -v test_stars"""
import concurrent.futures
import json
import os
import random
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import appsupport
from fake_telegram import FakeTelegram

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")

SHOP = r'''
import std.telegram as telegram
import std.database as database
import std.files as files
import std.system as system
import std.time as time

let bot = telegram.bot()
let db = database.open(system.getenv("SHOP_DB"))
database.execute(db, "CREATE TABLE IF NOT EXISTS people (id BIGINT PRIMARY KEY, credits BIGINT NOT NULL)")
let trouble = system.getenv("SHOP_TROUBLE", "")
telegram.limits(bot, 0, 3, 0, int(system.getenv("SHOP_WORKERS", "1")))

fn give(person, n) { database.execute(db, "INSERT INTO people VALUES (?, ?) ON CONFLICT (id) DO UPDATE SET credits = people.credits + ?", [person, n, n]) }

fn paid(payment) {
    give(payment["user"], int(payment["order"].split(":")[1]))
    if trouble == "die" and not files.exists("died") {
        files.write_text("died", "1")
        system.exit(9)
    }
    if trouble == "throw" and not files.exists("threw") {
        files.write_text("threw", "1")
        throw "the shop is on fire"
    }
    return f"${payment["stars"]} stars, thank you"
}
telegram.on_paid(bot, db, paid)
telegram.on_refund(bot, fn(payment) {
    give(payment["user"], 0 - int(payment["order"].split(":")[1]))
    return "The stars are back"
})
if trouble == "order" {
    telegram.on_order(bot, fn(order) {
        if order["order"] == "slow:1" { time.sleep(20) }
        if order["order"] == "bad:1" { throw "broken" }
        if order["user"] == 13 { return "Not for you" }
        return true
    })
}
telegram.pay_support(bot, "Write to @shop")
telegram.command(bot, "buy", fn(ctx) => telegram.sell(ctx, "100 credits", 50, "credits:100", text = "For pictures"))
telegram.command(bot, "monthly", fn(ctx) => telegram.sell(ctx, "Every month", 300, "month:1000", monthly = true))
telegram.command(bot, "back", fn(ctx) { telegram.refund(bot, telegram.payments(bot, ctx["user"])[0]["id"]) })
telegram.command(bot, "end", fn(ctx) { telegram.cancel_subscription(bot, telegram.payments(bot, ctx["user"])[0]["id"]) })
telegram.command(bot, "mine", fn(ctx) => telegram.reply(ctx, telegram.payments(bot, ctx["user"]).map(fn(p) => p["order"] + " " + p["state"] + " " + str(p["renewal"])).join("; ") + "."))
telegram.command(bot, "nap", fn(ctx) {
    time.sleep(0.4)
    telegram.reply(ctx, "rested")
})
telegram.command(bot, "think", fn(ctx) {
    time.sleep(5)
    telegram.reply(ctx, "thought")
})
telegram.on(bot, "my_chat_member", fn(ctx) => telegram.send(bot, 1, f"member ${ctx["user"]} ${ctx["chat"]} ${ctx["update"]["my_chat_member"]["new_chat_member"]["status"]}"))
telegram.on_error(bot, fn(ctx, words) { files.append_text("errors.txt", words + "\n") })
if trouble == "webhook" {
    import std.web as web
    let app = web.app()
    web.post(app, "/hook", telegram.webhook(bot, "s3cret"))
    telegram.call(bot, "setWebhook", {"url": "https://example.com/hook"})
    web.run(app, 0)
} else { telegram.run(bot, timeout = 1) }
'''

ALBUM = r'''
import std.telegram as telegram
import std.system as system
import std.database as database
let bot = telegram.bot()
telegram.limits(bot, 0, 3, 0)
let disk = telegram.disk_file
fn show(messages) { print(messages.map(fn(m) => m["message_id"]).join(",")) }
show(telegram.album(bot, 5, ["https://example.com/a.jpg?x=1", disk("b b.png"), {"video": disk("c.mp4"), "caption": "the film"}, "AgACfileid"], "All of it"))
show(telegram.album(bot, 5, range(11).map(fn(i) => "https://example.com/" + str(i) + ".jpg")))
show(telegram.album(bot, 5, [disk("c.mp4")], "one"))
show(telegram.album(bot, 5, [{"document": disk("b b.png")}, {"document": "https://example.com/x.pdf"}]))
telegram.upload(bot, 5, "video", "c.mp4", "alone")
for f in [fn() => telegram.album(bot, 5, []), fn() => telegram.album(bot, 5, [disk("no.jpg")]), fn() => telegram.album(bot, 5, ["https://e.com/a.jpg", "https://e.com/a.pdf"]), fn() => telegram.album(bot, 5, [disk("big.jpg")]),
        fn() => telegram.album(bot, 5, [{"tg_disk": "b b.png"}]), fn() => telegram.album(bot, 5, ["file:///etc/hostname"]), fn() => telegram.album(bot, 5, [{"photo": " FILE:///etc/hostname"}]), fn() => telegram.media(bot, 5, "document", "file:///etc/hostname"), fn() => telegram.album(bot, 5, [disk("c.mp4"), "attach://file0"]), fn() => telegram.album(bot, 7, ["https://e.com/a.jpg", "https://e.com/b.jpg"]), fn() => telegram.sell({"bot": bot, "chat": 5}, "T", 0, "a"), fn() => telegram.sell_link(bot, "T", 5, ""),
        fn() => telegram.sell_link(bot, "T", 5, "ж" * 65), fn() => telegram.sell_link(bot, "refuse", 5, "a"), fn() => telegram.on(bot, "mesage", print), fn() => telegram.on_paid(bot, "x.db", print), fn() => telegram.refund(bot, "a"), fn() => { "x": telegram.on_paid(bot, database.open("p.db"), print), "y": telegram.payments(bot, null) }, fn() => telegram.payments(bot, "5")] {
    try { print("no error", f()) } catch problem { print("!", problem.message) }
}
print(telegram.sell_link(bot, "Credits", 7, "credits:7", picture = "https://example.com/a.jpg"))
'''


class Telegram(FakeTelegram):
    """the part of the Bot API that sells"""
    def __init__(self, **more):
        super().__init__(**more)
        self.star_list, self.asked, self.back, self.albums = [], {}, [], []
        self.more = {"sendInvoice": self.bill, "createInvoiceLink": lambda p: (400, "Bad Request: refused for the test") if p["title"] == "refuse" else "https://t.me/$" + p["payload"], "answerPreCheckoutQuery": self.answered,
                     "getStarTransactions": lambda p: {"transactions": self.star_list[p.get("offset", 0):][:p.get("limit", 100)]}, "refundStarPayment": self.refund, "editUserStarSubscription": lambda p: self.back.append(p) or True,
                     "setWebhook": lambda p: True, "sendMediaGroup": self.group, "sendVideo": self.single, "sendPhoto": self.single}

    def bill(self, p):
        assert p["currency"] == "XTR" and len(p["prices"]) == 1 and p["provider_token"] == ""
        return {"message_id": 1, "invoice": {}}

    def answered(self, p):
        self.asked[p["pre_checkout_query_id"]] = (p, time.monotonic())
        return True

    def refund(self, p):
        if p in self.back:
            return 400, "Bad Request: CHARGE_ALREADY_REFUNDED"
        self.back.append(p)
        return True

    def group(self, p):
        if str(p.get("chat_id")) == "7":
            return 403, "Forbidden: bot was blocked by the user"
        media = p["media"] if isinstance(p["media"], list) else json.loads(p["media"])
        self.albums.append((media, p.get("_files", {})))
        return [{"message_id": 100 * len(self.albums) + i} for i in range(len(media))]

    def single(self, p):
        self.albums.append(({k: v for k, v in p.items() if k != "_files"}, p.get("_files", {})))
        return {"message_id": 100 * len(self.albums)}

    def ask(self, person, order="credits:100", stars=50, name=None):
        name = name or f"q{len(self.asked)}-{time.monotonic_ns()}"
        self.push({"pre_checkout_query": {"id": name, "from": {"id": person, "is_bot": False, "first_name": "T", "language_code": "ru"}, "currency": "XTR", "total_amount": stars, "invoice_payload": order}})
        return name

    def message(self, person, name, body):
        return self.push({"message": {"message_id": 1, "from": {"id": person, "is_bot": False, "first_name": "T"}, "chat": {"id": person, "type": "private"}, "date": int(time.time()), name: body}})

    def pay(self, person, charge, order="credits:100", stars=50, **more):
        return self.message(person, "successful_payment", {"currency": "XTR", "total_amount": stars, "invoice_payload": order, "telegram_payment_charge_id": charge, "provider_payment_charge_id": "", **more})


class Shop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="yumiscript-stars-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        for name, text in (("shop", SHOP), ("album", ALBUM)):
            (cls.work / f"{name}.yus").write_text(text)
            made = subprocess.run([SEED, "build", cls.work / f"{name}.yus", "-o", cls.work / name, "--profile=v3"], capture_output=True, text=True)
            assert made.returncode == 0, made.stdout + made.stderr

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=self.work))
        self.telegram = Telegram()
        self.addCleanup(self.telegram.close)
        self.address = str(self.dir / "shop.db")

    def start(self, trouble="", telegram=None, workers=1, **env):
        telegram = telegram or self.telegram
        log = open(self.dir / "log.txt", "a")
        self.addCleanup(log.close)
        p = subprocess.Popen([self.work / "shop"], cwd=self.dir, stdout=subprocess.PIPE if trouble == "webhook" else log, stderr=log, text=True, env={**os.environ, "YUMI_HELPER_DIR": str(appsupport.helper_dir()), "TELEGRAM_API_URL": telegram.base,
                             "TELEGRAM_BOT_TOKEN": telegram.token, "SHOP_DB": self.address, "SHOP_TROUBLE": trouble, "SHOP_WORKERS": str(workers), **env})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout and p.stdout.close()))
        return p

    def until(self, what, seconds=12):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                got = what()
            except sqlite3.OperationalError:
                got = None
            if got:
                return got
            time.sleep(0.03)
        self.fail("it did not come: " + (self.dir / "log.txt").read_text()[-1500:])

    def rows(self, sql, *values):
        db = sqlite3.connect(self.address, timeout=5)
        try:
            with db:
                return db.execute(sql, values).fetchall()
        finally:
            db.close()

    def credits(self, person):
        return dict(self.rows("SELECT id, credits FROM people")).get(person)

    def texts(self, person):
        return [m["text"] for m in self.telegram.sent if m["chat_id"] == person]

    def test_a_sale_from_the_bill_to_the_refund(self):
        self.start()
        self.telegram.push_text(5, "/buy")
        bill = self.until(lambda: [p for m, p in self.telegram.calls if m == "sendInvoice"])[0]
        self.assertEqual(bill, {"chat_id": 5, "title": "100 credits", "description": "For pictures", "payload": "credits:100", "provider_token": "", "currency": "XTR", "prices": [{"label": "100 credits", "amount": 50}]})
        q = self.telegram.ask(5)
        self.assertEqual(self.until(lambda: self.telegram.asked.get(q))[0], {"pre_checkout_query_id": q, "ok": True})
        self.telegram.pay(5, "charge-1")
        self.until(lambda: self.texts(5) == ["50 stars, thank you"])
        self.assertEqual(self.credits(5), 100)
        for _ in range(3):
            self.telegram.pay(5, "charge-1")                                   # told again under another number
        self.telegram.push_text(5, "/mine")
        self.until(lambda: self.texts(5)[-1] == "credits:100 paid false.")
        self.assertEqual((self.credits(5), self.texts(5).count("50 stars, thank you")), (100, 1))
        self.telegram.push_text(5, "/back")
        self.until(lambda: "The stars are back" in self.texts(5))
        self.telegram.message(5, "refunded_payment", {"currency": "XTR", "total_amount": 50, "invoice_payload": "credits:100", "telegram_payment_charge_id": "charge-1"})
        self.telegram.push_text(5, "/mine")
        self.until(lambda: self.texts(5)[-1] == "credits:100 refunded false.")
        self.assertEqual((self.credits(5), self.telegram.back), (0, [{"user_id": 5, "telegram_payment_charge_id": "charge-1"}]))
        self.telegram.push_text(5, "/paysupport")
        self.until(lambda: self.texts(5)[-1] == "Write to @shop")
        kinds = [p["allowed_updates"] for m, p in self.telegram.calls if m == "getUpdates"][0]
        self.assertEqual(kinds, ["message", "callback_query", "pre_checkout_query", "my_chat_member"])

    def test_the_recipe(self):
        made = subprocess.run([SEED, "build", ROOT / "examples/recipes/stars.yus", "-o", self.dir / "recipe", "--profile=v3"], capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stderr)
        p = subprocess.Popen([self.dir / "recipe"], cwd=self.dir, env={**os.environ, "YUMI_HELPER_DIR": str(appsupport.helper_dir()), "TELEGRAM_API_URL": self.telegram.base, "TELEGRAM_BOT_TOKEN": self.telegram.token})
        self.addCleanup(lambda: (p.kill(), p.wait()))
        for charge in ("a", "b", "a"):
            self.telegram.pay(5, charge)
        self.telegram.push_text(5, "/credits")
        self.until(lambda: "You have 200 credits" in self.texts(5))
        self.telegram.message(5, "refunded_payment", {"currency": "XTR", "total_amount": 50, "invoice_payload": "credits:100", "telegram_payment_charge_id": "a"})
        self.telegram.push_text(5, "/credits")
        self.until(lambda: "You have 100 credits" in self.texts(5))

    def test_a_subscription_and_its_renewals(self):
        self.start()
        self.telegram.push_text(5, "/monthly")
        self.until(lambda: self.telegram.sent)
        made = [p for m, p in self.telegram.calls if m == "createInvoiceLink"][0]
        self.assertEqual((made["subscription_period"], made["prices"]), (2592000, [{"label": "Every month", "amount": 300}]))
        button = [p for m, p in self.telegram.calls if m == "sendMessage"][0]["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(button["url"], "https://t.me/$month:1000")
        until = int(time.time()) + 2592000
        self.telegram.pay(5, "m1", "month:1000", 300, subscription_expiration_date=until, is_recurring=True, is_first_recurring=True)
        self.telegram.pay(5, "m2", "month:1000", 300, subscription_expiration_date=until + 2592000, is_recurring=True)
        self.until(lambda: self.credits(5) == 2000)
        self.assertEqual(self.rows("SELECT id, lasts, renewal FROM telegram_payments ORDER BY id"), [("m1", until, 0), ("m2", until + 2592000, 1)])
        self.telegram.push_text(5, "/end")
        self.until(lambda: self.telegram.back)
        self.assertEqual(self.telegram.back[0]["is_canceled"], True)

    def test_the_program_dies_in_the_middle_of_a_payment(self):
        first = self.start("die")
        self.telegram.pay(5, "c1")
        self.assertEqual(first.wait(15), 9)
        self.assertIsNone(self.credits(5))                                     # neither the credits nor the mark
        self.assertEqual(self.rows("SELECT state FROM telegram_payments"), [("new",)])
        self.start("die")
        self.until(lambda: self.credits(5) == 100)
        time.sleep(1.5)
        self.assertEqual((self.credits(5), self.rows("SELECT state FROM telegram_payments")), (100, [("done",)]))

    def test_a_function_that_fails_is_called_again(self):
        self.start("throw")
        self.telegram.pay(5, "c1")
        self.until(lambda: self.rows("SELECT tries FROM telegram_payments") == [(1,)])
        self.assertIsNone(self.credits(5))
        self.assertIn("the shop is on fire", (self.dir / "errors.txt").read_text())
        self.telegram.pay(6, "c2")                                             # the others go on
        self.until(lambda: self.credits(6) == 100)
        self.rows("UPDATE telegram_payments SET again = 0")                    # half a minute later
        self.until(lambda: self.credits(5) == 100, 30)

    def test_a_payment_that_cannot_be_written_down_is_not_confirmed(self):
        self.start()
        self.telegram.push_text(5, "/mine")
        self.until(lambda: self.telegram.sent)
        db = sqlite3.connect(self.address, isolation_level=None)
        self.addCleanup(db.close)
        db.execute("BEGIN EXCLUSIVE")
        number = self.telegram.pay(5, "c1")
        self.until(lambda: "not written down yet" in (self.dir / "log.txt").read_text(), 40)
        self.assertLessEqual(max(self.telegram.offsets()), number)             # Telegram still has it
        db.execute("COMMIT")
        self.until(lambda: self.credits(5) == 100, 30)

    def test_the_question_before_a_payment_does_not_wait_for_a_long_answer(self):
        for workers in (1, 4):
            with self.subTest(workers=workers):
                p = self.start(workers=workers)
                before = len(self.texts(8)), len(self.texts(9))
                self.telegram.push_text(8, "/think")
                time.sleep(1.2)
                begun = time.monotonic()
                q = self.telegram.ask(5)
                self.telegram.push_text(9, "/mine")
                self.assertLess(self.until(lambda: self.telegram.asked.get(q))[1] - begun, 2.5)
                if workers > 1:
                    self.until(lambda: len(self.texts(9)) > before[1], 2)      # nor does another chat
                    self.assertEqual(len(self.texts(8)), before[0])
                self.until(lambda: len(self.texts(8)) == before[0] + 1 and len(self.texts(9)) == before[1] + 1)
                time.sleep(1.3)
                self.assertEqual((len(self.texts(8)), len(self.texts(9))), (before[0] + 1, before[1] + 1))       # asked twice, handled once
                self.until(lambda: self.telegram.offsets()[-1] == self.telegram.next_update_id + 1)
                p.send_signal(signal.SIGTERM)
                self.assertEqual(p.wait(10), 0)

    def test_more_messages_than_telegram_shows_at_once(self):
        """150 chats wait for a slow bot with two workers: a question before a payment behind all of them is answered in time, a fall in the middle loses nobody"""
        p = self.start(workers=2)
        self.until(self.telegram.offsets)
        for i in range(150):
            self.telegram.push_text(1000 + i, "/nap")
        time.sleep(0.5)
        begun = time.monotonic()
        q = self.telegram.ask(5)
        self.assertLess(self.until(lambda: self.telegram.asked.get(q))[1] - begun, 4)
        self.assertGreater(self.rows("SELECT count(*) FROM telegram_waiting")[0][0], 20)
        p.kill()
        p.wait()
        self.start(workers=16)
        self.until(lambda: len({m["chat_id"] for m in self.telegram.sent if m["text"] == "rested"}) == 150, 60)
        self.until(lambda: self.rows("SELECT count(*) FROM telegram_waiting") == [(0,)])
        self.assertLessEqual(len([m for m in self.telegram.sent if m["text"] == "rested"]), 152)      # the two that were in work when it fell may hear it twice

    def test_the_program_judges_the_order(self):
        self.start("order")
        good, not_him, bad, slow = self.telegram.ask(5), self.telegram.ask(13), self.telegram.ask(5, "bad:1"), self.telegram.ask(5, "slow:1")
        begun = time.monotonic()
        self.until(lambda: len(self.telegram.asked) == 4, 10)
        self.assertLess(self.telegram.asked[slow][1] - begun, 9.5)
        said = {name: self.telegram.asked[name][0] for name in (good, not_him, bad, slow)}
        self.assertEqual([said[n]["ok"] for n in (good, not_him, bad, slow)], [True, False, False, False])
        self.assertEqual(said[not_him]["error_message"], "Not for you")
        self.assertIn("нельзя купить", said[bad]["error_message"])

    def test_payments_that_came_while_the_bot_was_away(self):
        old = {"id": "old", "amount": 50, "date": int(time.time()) - 9000, "source": {"type": "user", "transaction_type": "invoice_payment", "user": {"id": 5}, "invoice_payload": "credits:100"}}
        self.telegram.star_list = [dict(old, id=f"old{i}") for i in range(130)]
        first = self.start()
        self.until(lambda: self.telegram.offsets())
        first.send_signal(signal.SIGTERM)
        first.wait(10)
        self.assertIsNone(self.credits(5))                                     # what was there before the shop is not counted
        now = int(time.time()) + 1
        self.telegram.star_list += [dict(old, id="new1", date=now), dict(old, id="new2", date=now, source={**old["source"], "user": {"id": 6}}), {"id": "new2", "amount": 50, "date": now, "receiver": {"type": "user", "user": {"id": 6}}},
                                    {"id": "gift", "amount": 5, "date": now, "source": {"type": "fragment"}}, dict(old, id="paid-media", date=now, source={"type": "user", "transaction_type": "paid_media_payment", "user": {"id": 7}})]
        self.start()
        self.until(lambda: self.credits(5) == 100)
        self.telegram.pay(5, "new1")                                           # Telegram tells it too
        self.telegram.push_text(5, "/mine")
        self.until(lambda: "credits:100 paid false." in self.texts(5))
        self.assertEqual((self.credits(5), self.credits(6)), (100, None))

    def test_two_programs_and_the_same_payments(self):
        other = Telegram(token=self.telegram.token)
        self.addCleanup(other.close)
        self.start()
        self.start(telegram=other)
        self.until(lambda: self.telegram.offsets() and other.offsets())
        for i in range(25):
            for one in (self.telegram, other):
                one.pay(5, f"c{i}")
        self.until(lambda: self.rows("SELECT count(*) FROM telegram_payments WHERE state = 'done'") == [(25,)], 40)
        time.sleep(1)
        self.assertEqual(self.credits(5), 2500)
        self.assertEqual(len([m for m in self.telegram.sent + other.sent if "thank you" in m["text"]]), 25)

    def test_the_same_with_postgresql(self):
        sys.path.insert(0, str(ROOT / "tests"))
        import pg_server
        if pg_server.bindir() is None:
            self.skipTest("no PostgreSQL here (YUMI_PG_BINDIR)")
        self.address = self.enterContext(pg_server.TempPostgres()).url()
        other = Telegram(token=self.telegram.token)
        self.addCleanup(other.close)
        self.start()
        self.until(self.telegram.offsets)                                      # the table of the program itself is made by one of them
        self.start("throw", telegram=other)
        self.until(other.offsets)
        for i in range(12):
            for one in (self.telegram, other):
                one.pay(5, f"c{i}")
        self.until(lambda: len([m for m in self.telegram.sent + other.sent if "thank you" in m["text"]]) == 12, 60)
        self.telegram.push_text(5, "/back")
        self.until(lambda: "The stars are back" in self.texts(5))
        self.telegram.push_text(5, "/mine")
        self.until(lambda: self.texts(5)[-1].startswith("credits:100"))
        self.assertEqual((self.texts(5)[-1].count("paid"), self.texts(5)[-1].count("refunded")), (11, 1))

    def test_over_a_webhook(self):
        p = self.start("webhook")
        address = re.search(r"http://[\d.:]+", p.stdout.readline())[0] + "/hook"
        self.assertEqual([p["allowed_updates"] for m, p in self.telegram.calls if m == "setWebhook"], [["message", "callback_query", "pre_checkout_query", "my_chat_member"]])
        self.telegram.pay(5, "c1")
        q = self.telegram.ask(5)

        def deliver(update):
            r = urllib.request.Request(address, json.dumps(update).encode(), {"Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "s3cret"})
            with urllib.request.urlopen(r, timeout=20) as answer:
                self.assertEqual(answer.status, 200)
        jobs = [threading.Thread(target=deliver, args=(self.telegram.updates[0],)) for _ in range(8)] + [threading.Thread(target=deliver, args=(self.telegram.updates[1],))]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join()
        self.assertIn(q, self.telegram.asked)
        self.assertEqual((self.credits(5), self.texts(5)), (100, ["50 stars, thank you"]))

    def test_updates_in_any_order(self):
        """Telegram promises no order over a webhook: a refund before its payment, everything twice, many at once, and a stranger who does not know the secret"""
        p = self.start("webhook")
        address = re.search(r"http://[\d.:]+", p.stdout.readline())[0] + "/hook"
        jobs = []
        for n in range(30):
            jobs += [self.telegram.pay(100 + n, f"c{n}")] * 2
            if n % 2:
                jobs += [self.telegram.message(100 + n, "refunded_payment", {"currency": "XTR", "total_amount": 50, "invoice_payload": "credits:100", "telegram_payment_charge_id": f"c{n}"})] * 2
        known = {u["update_id"]: u for u in self.telegram.updates}

        def deliver(number, secret="s3cret"):
            r = urllib.request.Request(address, json.dumps(known[number]).encode(), {"Content-Type": "application/json", **({"X-Telegram-Bot-Api-Secret-Token": secret} if secret is not None else {})})
            try:
                with urllib.request.urlopen(r, timeout=20) as answer:
                    return answer.status
            except urllib.error.HTTPError as e:
                e.close()
                return e.code
        for secret in (None, "", "s3cre", "s3cret ", "S3CRET", "s3crett"):
            self.assertIn(deliver(jobs[0], secret), (401, 403) if secret != "s3cret " else (200, 401, 403))
        self.assertEqual(deliver(jobs[2]), 200)
        first = [j for n, j in enumerate(jobs) if "refunded_payment" in known[j]["message"]][:6]
        self.assertEqual([deliver(j) for j in first], [200] * 6)               # these come before their payments
        random.Random(1).shuffle(jobs)
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            self.assertEqual(set(pool.map(deliver, jobs)), {200})
        self.assertEqual({n: self.credits(100 + n) or 0 for n in range(30)}, {n: 0 if n % 2 else 100 for n in range(30)})
        self.assertEqual(dict(self.rows("SELECT state, count(*) FROM telegram_payments GROUP BY state")), {"done": 15, "refunded": 15})

    def test_other_kinds_of_updates_and_the_place_for_tests(self):
        self.start(TELEGRAM_TEST="1")
        self.telegram.push({"my_chat_member": {"chat": {"id": -7, "type": "group"}, "from": {"id": 44, "is_bot": False, "first_name": "A"}, "date": 1, "new_chat_member": {"status": "kicked"}}})
        self.until(lambda: self.texts(1) == ["member 44 -7 kicked"])
        self.assertTrue(self.telegram.tested)

    def test_albums(self):
        film, picture = os.urandom(6_000_000), b"\x89PNG" + os.urandom(900)
        (self.dir / "c.mp4").write_bytes(film)
        (self.dir / "b b.png").write_bytes(picture)
        (self.dir / "big.jpg").write_bytes(b"x" * 10_500_000)
        done = subprocess.run([self.work / "album"], cwd=self.dir, capture_output=True, text=True, timeout=60, env={**os.environ, "YUMI_HELPER_DIR": str(appsupport.helper_dir()), "TELEGRAM_API_URL": self.telegram.base, "TELEGRAM_BOT_TOKEN": self.telegram.token})
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:4], ["100,101,102,103", ",".join(str(200 + i) for i in range(9)) + ",300,301", "400", "500,501"])
        media, files = self.telegram.albums[0]
        self.assertEqual(media, [{"type": "photo", "media": "https://example.com/a.jpg?x=1", "caption": "All of it"}, {"type": "photo", "media": "attach://file1"}, {"type": "video", "media": "attach://file2", "caption": "the film", "supports_streaming": True},
                                 {"type": "photo", "media": "AgACfileid"}])
        self.assertEqual(files, {"file1": ("b_b.png", picture), "file2": ("c.mp4", film)})
        one, files = self.telegram.albums[3]
        self.assertEqual((one, files["file0"][1] == film), ({"chat_id": "5", "video": "attach://file0", "caption": "one", "supports_streaming": "true"}, True))
        self.assertEqual(self.telegram.albums[5][1]["video"][1], film)
        words = [line[2:] for line in lines[4:-1]]
        for said, want in zip(words, ("a list of 1 to 100 files", '"no.jpg" cannot be read', "documents together with other files", "10 MB for a photo", 'expected {"photo"', "a file ID", "a file ID", "a Telegram file ID", "a file ID", "Forbidden: bot was blocked", "a whole number of stars", "your own text", "up to 128 bytes",
                                      "refused for the test", "there is no kind of update 'mesage'", "expected the database", "comes first", "the number of a person", "the number of a person"), strict=True):
            self.assertIn(want, said)
        self.assertEqual(lines[-1], "https://t.me/$credits:7")


if __name__ == "__main__":
    unittest.main()

"""Bots that people want, written from the documents only, against a stand-in that refuses what Telegram refuses with Telegram's words (fake_telegram.py).  Not Telegram.
Run:  cd tests/apps && python3 -m unittest -v test_telegram_bots"""
import http.client
import http.server
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A
from fake_telegram import FakeTelegram

BASIC = r"""
let bot = telegram.bot(database = system.getenv("DB"))
telegram.limits(bot, 0, 3, 0)
telegram.callback(bot, null, fn(ctx) {
    telegram.answer(ctx, "yes")
    telegram.edit(ctx, "the same")
    telegram.reply(ctx, "came through")
})
telegram.command(bot, "channel", fn(ctx) => telegram.send(bot, "@news", "to the channel"))
telegram.command(bot, "long", fn(ctx) => telegram.reply(ctx, ("word 😀 " * 1500).trim(), telegram.inline([[{"text": "ok", "callback_data": "ok"}]])))
telegram.command(bot, "html", fn(ctx) => telegram.reply(ctx, "<b>bold</b> " + html.escape("a < b & 'c'"), html = true))
telegram.command(bot, "echo", fn(ctx) => telegram.reply(ctx, "<b>You</b>: " + ctx["args"].join(" "), html = true))
telegram.command(bot, "draft", fn(ctx) {
    let place = telegram.reply(ctx, "...")
    for text in ["one", "one two", "one two"] { telegram.edit(ctx, text, message = place) }
})
telegram.command(bot, "one", fn(ctx) => telegram.reply(ctx, "a row", telegram.inline([{"text": "a", "callback_data": "a"}, {"text": "b", "callback_data": "b"}])))
telegram.command(bot, "far", fn(ctx) => telegram.reply(ctx, "too much", telegram.inline([[{"text": "a", "callback_data": "ы" * 40}]])))
telegram.command(bot, "blocked", fn(ctx) => telegram.send(bot, 66, "hello"))
telegram.command(bot, "voice", fn(ctx) => telegram.upload(bot, ctx["chat"], "voice", "in.ogg"))
telegram.command(bot, "fetch", fn(ctx) => telegram.fetch(bot, "file", "kept.txt", 10))
telegram.command(bot, "once", fn(ctx) => telegram.reply(ctx, str([telegram.once(ctx, "a"), telegram.once(ctx, "a")])))
telegram.command(bot, "sleep", fn(ctx) {
    print("asleep")
    time.sleep(int(ctx["args"][0]))
    telegram.reply(ctx, "time!")
})
telegram.on(bot, "edited_message", fn(ctx) => telegram.reply(ctx, "edited: " + ctx["text"]))
telegram.on(bot, "guest_message", fn(ctx) { })
telegram.on_error(bot, fn(ctx, words) => print("ERROR", words))
telegram.text(bot, fn(ctx) => telegram.reply(ctx, "you: " + ctx["text"]))
if system.getenv("WORKERS") != null { telegram.limits(bot, 0, 3, 0, workers = int(system.getenv("WORKERS"))) }
telegram.run(bot, timeout = 1)
"""

HOOK = r"""
let app = web.app()
let bot = telegram.bot(database = system.getenv("DB"))
telegram.limits(bot, 0, 3, 0)
telegram.on_error(bot, fn(ctx, words) => print("ERROR", words))
telegram.text(bot, fn(ctx) {
    telegram.reply(ctx, "you: " + ctx["text"])
    if ctx["text"] == "slow" { time.sleep(2) }
    if ctx["text"] == "bad" { throw "oops" }
})
var tried = 0
telegram.message(bot, fn(ctx) {
    tried = tried + 1
    if tried == 1 { throw "the disk is full" }
    telegram.reply(ctx, "paid")
}, fn(ctx) => "successful_payment" in ctx["message"], group = 1)
web.post(app, "/hook", telegram.webhook(bot, "s3cret"))
web.run(app, port = int(system.getenv("PORT")))
"""

TWO = r"""
let first = telegram.bot(system.getenv("ONE"), system.getenv("ONE_URL"))
let second = telegram.bot(system.getenv("TWO"), system.getenv("TWO_URL"))
telegram.text(first, fn(ctx) => telegram.reply(ctx, "first"))
telegram.text(second, fn(ctx) => telegram.reply(ctx, "second"))
let other = tasks.spawn(fn() => telegram.run(first))
telegram.run(second)
tasks.wait(other)
print("the end")
"""

DIALOGUES = r"""
let bot = telegram.bot()
telegram.limits(bot, 0, 3, 0)
var n = 0
telegram.on(bot, "my_chat_member", fn(ctx) {
    telegram.goto(ctx, "name")
    telegram.set_state(ctx, 1)
    n = n + 1
})
telegram.step_handler(bot, "name", fn(ctx) {
    telegram.finish(ctx)
    telegram.reply(ctx, f"${ctx["text"]} behind $n")
})
telegram.run(bot, timeout = 1)
"""

# a bot as a beginner writes it, nothing said about workers: a slow answer, a number and goods that all chats share, a dialogue
SHARED = r"""
let bot = telegram.bot()
telegram.limits(bot, 0, 3, 0)
let db = database.open("shop.db")
database.model(db, "goods", {"name": "text", "left": "int"})
database.insert(db, "goods", {"name": "tea", "left": 7})
var visits = 0
var seen = {}
telegram.command(bot, "think", fn(ctx) {
    time.sleep(6)
    telegram.reply(ctx, "thought")
})
telegram.command(bot, "visit", fn(ctx) {
    telegram.reply(ctx, "hello")
    visits = visits + 1
    seen[str(ctx["chat"])] = (seen.get(str(ctx["chat"]), 0)) + 1
    telegram.goto(ctx, "name")
})
telegram.command(bot, "buy", fn(ctx) {
    let sold = database.atomic(db, fn(tx) {
        let left = database.get(tx, "goods", {"name": "tea"})["left"]
        if left == 0 { return false }
        database.update(tx, "goods", {"left": left - 1}, {"name": "tea"})
        return true
    })
    telegram.reply(ctx, if sold { "yours" } else { "sold out" })
})
telegram.command(bot, "sum", fn(ctx) => telegram.reply(ctx, f"$visits ${len(seen)} ${sum(seen.values())}"))
telegram.step_handler(bot, "name", fn(ctx) {
    let before = telegram.form(ctx).get("words", "")
    time.sleep(0.02)
    telegram.goto(ctx, "name", {"words": before + ctx["text"]})
    if ctx["text"] == "!" { telegram.reply(ctx, telegram.form(ctx)["words"]) }
})
telegram.run(bot, timeout = 1)
"""

MAILING = r"""
let bot = telegram.bot()
telegram.limits(bot, 0, 3, 1000)
var gone = 0
for person in range(1, 1001) {
    try { telegram.send(bot, person, "News") } catch problem { if "blocked" in str(problem) { gone = gone + 1 } }
}
print("gone", gone)
"""


# the way of every call to the real Telegram: HTTPS through the helper yhp-tls
OVER_TLS = """
import std.signal as signal
import "tree/ecosystem/http/http.yus" as http
let watch = signal.watch(["TERM"])
let began = time.monotonic()
let options = {"timeout_ms": int(system.getenv("WAIT")), "ca": system.getenv("CA"), "interrupt": watch}
print("ready")
try { print(http.request("POST", system.getenv("URL"), {}, "{}", options)["status"]) } catch problem { print(problem) }
print(time.monotonic() - began < 4)
"""


class Bots(unittest.TestCase):
    built = {}

    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="yumiscript-bots-"))
        cls.addClassCleanup(shutil.rmtree, cls.home, True)

    def program(self, text):
        if text not in self.built:
            name = "bot%d" % len(self.built)
            (self.home / (name + ".yus")).write_text(text)
            done = subprocess.run(A.compiler_command(self.home / (name + ".yus"), self.home / name), capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.built[text] = self.home / name
        return self.built[text]

    def fake(self, **more):
        fake = FakeTelegram(**more)
        self.addCleanup(fake.close)
        return fake

    def start(self, text, fake=None, **more):
        self.dir = getattr(self, "dir", None) or Path(tempfile.mkdtemp(dir=self.home))
        env = {"PATH": "/usr/bin:/bin", **{k: v for k, v in os.environ.items() if k == "YUMI_HELPER_DIR"}, **more}
        if fake:
            env.update(TELEGRAM_BOT_TOKEN=fake.token, TELEGRAM_API_URL=fake.base)
        self.log = open(self.dir / "log", "a+")
        self.addCleanup(self.log.close)
        p = subprocess.Popen([self.program(text)], cwd=self.dir, env=env, stdout=self.log, stderr=self.log)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def said(self): return (self.dir / "log").read_text()

    def answer(self, fake, text, n=1, chat=5, timeout=10, **extra):
        before = len(fake.sent)
        fake.push_text(chat, text, **extra)
        return [m["text"] for m in fake.wait_sent(before + n, timeout)[before:]]

    def calls(self, fake, method): return [p for m, p in fake.calls if m == method]

    def press(self, fake, chat=5, **more):
        fake.push({"callback_query": {"id": "77", "from": {"id": chat, "is_bot": False, "first_name": "T"}, "chat_instance": "1", "data": "a", **(more or {"message": {"message_id": 5001, "date": 1, "chat": {"id": chat, "type": "private"}, "text": "the same"}})}})

    def eventually(self, check, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if check(): return
            time.sleep(0.05)
        self.fail("it did not happen; the program said: " + self.said()[-1500:])

    # ---------------------------------------------------------------- what a button does
    def test_a_second_press_and_an_old_press_do_not_end_the_work_of_a_button(self):
        fake = self.fake()
        fake.messages[(5, 5001)] = ["the same", None]           # nothing to change
        fake.pressed = set()                                    # and the press is too old for an answer
        self.start(BASIC, fake)
        self.press(fake)
        self.assertEqual(fake.wait_sent(1)[0]["text"], "came through")
        self.assertNotIn("ERROR", self.said())

    def test_a_button_under_a_message_of_inline_mode(self):
        fake = self.fake()
        self.start(BASIC, fake)
        self.press(fake, inline_message_id="AbC")
        self.eventually(lambda: self.calls(fake, "editMessageText"))
        self.assertEqual(self.calls(fake, "editMessageText")[0], {"inline_message_id": "AbC", "text": "the same"})

    def test_buttons_in_one_row_and_a_button_that_is_too_long(self):
        fake = self.fake()
        self.start(BASIC, fake)
        self.answer(fake, "/one")
        self.assertEqual(self.calls(fake, "sendMessage")[0]["reply_markup"], {"inline_keyboard": [[{"text": "a", "callback_data": "a"}], [{"text": "b", "callback_data": "b"}]]})
        fake.push_text(5, "/far")
        self.eventually(lambda: "ERROR" in self.said())
        self.assertIn("80 bytes", self.said())

    # ---------------------------------------------------------------- texts
    def test_a_long_text_goes_in_parts_and_the_buttons_stand_under_the_last(self):
        fake = self.fake()
        self.start(BASIC, fake)
        parts = self.answer(fake, "/long", 3)
        time.sleep(0.3)
        self.assertEqual(len(fake.sent), 3)
        self.assertEqual(" ".join(parts), ("word \U0001f600 " * 1500).strip())
        self.assertEqual(["reply_markup" in p for p in self.calls(fake, "sendMessage")], [False, False, True])

    def test_html_and_a_message_that_grows(self):
        fake = self.fake()
        self.start(BASIC, fake)
        self.answer(fake, "/html")
        self.assertEqual(self.calls(fake, "sendMessage")[0]["parse_mode"], "HTML")
        self.assertEqual(self.answer(fake, "/echo <b>me</b>"), ["<b>You</b>: <b>me</b>"])
        fake.push_text(5, "/echo look <a href='https://evil.example'>here</a>")
        self.eventually(lambda: "html.escape" in self.said())
        self.assertEqual(len(fake.sent), 2, "no link of a visitor in a message of the bot")
        (self.dir / "log").write_text("")
        self.answer(fake, "/draft")
        self.eventually(lambda: len(self.calls(fake, "editMessageText")) == 3)
        self.assertEqual([m[0] for k, m in fake.messages.items()][-1], "one two")
        self.assertEqual(self.answer(fake, "x"), ["you: x"])
        self.assertNotIn("ERROR", self.said())

    # ---------------------------------------------------------------- groups and channels
    def test_channels_topics_edited_messages_and_a_group_that_got_a_new_number(self):
        fake = self.fake()
        fake.migrated[-7] = -1007
        self.start(BASIC, fake)
        self.answer(fake, "/channel")
        self.assertEqual(fake.sent[-1]["chat_id"], "@news")
        self.answer(fake, "in a topic", chat=-9, message_thread_id=44, is_topic_message=True)
        self.assertEqual(self.calls(fake, "sendMessage")[-1]["message_thread_id"], 44)
        self.answer(fake, "a reply, not a topic", chat=-9, message_thread_id=45)
        self.assertNotIn("message_thread_id", self.calls(fake, "sendMessage")[-1])
        self.assertEqual(self.answer(fake, "hello", chat=-7), ["you: hello"])
        self.assertEqual(fake.sent[-1]["chat_id"], -1007)
        before = len(self.calls(fake, "sendMessage"))
        self.answer(fake, "again", chat=-7)
        self.assertEqual(len(self.calls(fake, "sendMessage")), before + 1, "the new number is known")
        n = len(fake.sent)
        fake.push({"edited_message": {"message_id": 1, "date": 1, "edit_date": 2, "from": {"id": 5}, "chat": {"id": 5, "type": "private"}, "text": "/once"}})
        self.assertEqual(fake.wait_sent(n + 1)[-1]["text"], "edited: /once", "an edited command is no command")
        self.assertIn("guest_message", self.calls(fake, "getUpdates")[0]["allowed_updates"])

    # ---------------------------------------------------------------- what Telegram says
    def test_an_error_says_what_telegram_said(self):
        fake = self.fake()
        fake.blocked.add(66)
        self.start(BASIC, fake)
        fake.push_text(5, "/blocked")
        self.eventually(lambda: "ERROR" in self.said())
        self.assertIn("Telegram API error (403): Forbidden: bot was blocked by the user", self.said())

    def test_a_webhook_in_the_way_is_named(self):
        fake = self.fake()
        fake.webhook = {"url": "https://example.com"}
        p = self.start(BASIC, fake)
        self.assertEqual(p.wait(10), 1)
        self.assertIn("deleteWebhook", self.said())

    def test_the_numbers_of_updates_begin_anew_after_a_quiet_week(self):
        """"If there are no new updates for at least a week, then the identifier of the next update will be chosen randomly": it can be lower"""
        for database in ({}, {"DB": "bot.db"}):
            with self.subTest(database=database):
                self.dir = None
                fake = self.fake()
                fake.next_update_id = 900_000_000
                p = self.start(BASIC, fake, **database)
                self.answer(fake, "before")
                time.sleep(0.3)
                if database:
                    p.terminate()
                    p.wait(10)
                fake.next_update_id = 400
                if database: self.start(BASIC, fake, **database)
                self.assertEqual(self.answer(fake, "after a week"), ["you: after a week"])
                self.assertEqual(self.answer(fake, "and on"), ["you: and on"])
                time.sleep(0.5)
                self.assertEqual(len(fake.sent), 3, "each one once")
                self.assertEqual(fake.offsets()[-1], 403)

    # ---------------------------------------------------------------- files
    def test_a_voice_and_a_file_that_is_too_large_leaves_the_old_one(self):
        fake = self.fake()
        fake.more["getFile"] = lambda p: {"file_id": "file", "file_path": "documents/a.txt"}
        fake.files["documents/a.txt"] = b"x" * 5000
        self.start(BASIC, fake)
        (self.dir / "in.ogg").write_bytes(b"OggS1234")
        (self.dir / "kept.txt").write_bytes(b"old")
        fake.push_text(5, "/voice")
        self.eventually(lambda: self.calls(fake, "sendVoice"))
        self.assertEqual(self.calls(fake, "sendVoice")[0]["_files"]["voice"], ("in.ogg", b"OggS1234"))
        fake.push_text(5, "/fetch")
        self.eventually(lambda: "ERROR" in self.said())
        self.assertEqual((self.dir / "kept.txt").read_bytes(), b"old")
        self.assertEqual(sorted(x.name for x in self.dir.iterdir()), ["in.ogg", "kept.txt", "log"])

    # ---------------------------------------------------------------- the network, slow work
    def test_telegram_is_away_for_a_moment_while_a_bot_answers(self):
        """nobody hears at the port: nothing was sent, so it is said again and not lost"""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        fake = FakeTelegram(port=port)
        self.start(BASIC, fake, WORKERS="4")
        fake.push_text(5, "/sleep 1")
        self.eventually(lambda: "asleep" in self.said())        # it has the message; on a busy computer that takes longer than half a second
        fake.close()
        time.sleep(1.5)
        again = self.fake(token=fake.token, port=port)
        self.assertEqual(again.wait_sent(1, 15)[0]["text"], "time!")

    def test_a_function_that_waits_does_not_stop_the_bot(self):
        """more than a hundred messages behind one that is not finished: Telegram shows no more than a hundred that are not confirmed"""
        fake = self.fake()
        self.start(BASIC, fake, WORKERS="4")
        fake.push_text(6, "/sleep 8")
        for n in range(250): fake.push_text(5, str(n))
        self.assertEqual([m["text"] for m in fake.wait_sent(250, 7)], ["you: %d" % n for n in range(250)])
        self.assertEqual(fake.wait_sent(251, 15)[-1]["text"], "time!")

    def test_ten_thousand_unfinished_dialogues_do_not_lock_the_next_person_out(self):
        fake = self.fake()
        self.start(DIALOGUES, fake)
        for n in range(1, 10_101): fake.push({"my_chat_member": {"from": {"id": n}, "chat": {"id": n, "type": "private"}, "date": 1}})
        self.eventually(lambda: fake.offsets() and fake.offsets()[-1] > fake.next_update_id, 60)
        self.assertEqual(self.answer(fake, "Ann", chat=10_100, timeout=20), ["Ann behind 10100"])
        self.assertNotIn("limit", self.said())

    def test_many_chats_at_once_is_the_default_and_nothing_shared_is_lost(self):
        fake = self.fake()
        self.start(SHARED, fake)
        fake.push_text(1, "/think")
        for n in range(3):
            for chat in range(2, 32): fake.push_text(chat, "/visit")
        began = time.monotonic()
        self.assertEqual({m["text"] for m in fake.wait_sent(90, 10)}, {"hello"})
        self.assertLess(time.monotonic() - began, 5, "nobody waits for the one who thinks")
        for letter in "abc!":
            for chat in range(2, 32): fake.push_text(chat, letter)
        words = [m for m in fake.wait_sent(120, 20) if m["text"] not in ("hello", "thought")]
        self.assertEqual({m["text"] for m in words}, {"abc!"}, "one chat goes in order, its dialogue is its own")
        fake.wait_sent(121, 10)
        self.assertEqual(self.answer(fake, "/sum", chat=1), ["90 30 90"])
        at = len(fake.sent)
        for chat in range(40, 60): fake.push_text(chat, "/buy")
        self.assertEqual(sorted(m["text"] for m in fake.wait_sent(at + 20, 20)[at:]), ["sold out"] * 13 + ["yours"] * 7)

    def test_a_mailing(self):
        fake = self.fake()
        fake.blocked = {7, 8, 9}
        p = self.start(MAILING, fake)
        self.assertEqual(p.wait(60), 0)
        self.assertIn("gone 3", self.said())
        self.assertEqual(len(fake.sent), 997)

    # ---------------------------------------------------------------- webhook
    def hook(self, port, number, text, secret="s3cret", timeout=10, **more):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        body = {"update_id": number, "message": {"message_id": 1, "date": 1, "from": {"id": 5}, "chat": {"id": 5, "type": "private"}, **({"text": text} if text else {}), **more}}
        c.request("POST", "/hook", json.dumps(body), {"Content-Type": "application/json", "X-Telegram-Bot-Api-Secret-Token": secret, "X-Forwarded-For": "203.0.113.9"})
        answer = c.getresponse()
        answer.read()
        return answer.status

    def test_a_webhook_answers_an_update_once(self):
        """Telegram sends an update again when the answer was late or no 2xx: nothing may be done twice, and a fault of the program must not bring the same message for ever"""
        for database in ({}, {"DB": "bot.db"}):
            with self.subTest(database=database):
                self.dir = None
                fake = self.fake()
                with socket.socket() as s:
                    s.bind(("127.0.0.1", 0))
                    port = s.getsockname()[1]
                self.start(HOOK, fake, PORT=str(port), **database)
                self.eventually(lambda: not socket.socket().connect_ex(("127.0.0.1", port)))
                self.assertEqual([self.hook(port, 1, "a"), self.hook(port, 1, "a"), self.hook(port, 2, "bad"), self.hook(port, 2, "bad")], [200] * 4)
                self.assertEqual(self.hook(port, 3, "x", secret="wrong"), 403)
                self.assertEqual([m["text"] for m in fake.sent], ["you: a", "you: bad"])
                self.assertEqual(self.said().count("ERROR"), 1)
                paid = {"successful_payment": {"currency": "XTR", "total_amount": 5, "invoice_payload": "a", "telegram_payment_charge_id": "c"}}
                self.assertEqual([self.hook(port, 9, "", **paid) for _ in range(3)], [503, 200, 200], "a payment that was not written down comes again")
                self.assertEqual(fake.sent.pop()["text"], "paid")
                with self.assertRaises(TimeoutError): self.hook(port, 4, "slow", timeout=0.5)
                self.hook(port, 4, "slow")
                time.sleep(2.2)
                self.assertEqual([m["text"] for m in fake.sent][2:], ["you: slow"])

    # ---------------------------------------------------------------- HTTPS
    def test_a_silent_server_and_a_signal_over_tls(self):
        """the connection of a long poll dies without a word (Wi-Fi, a sleeping laptop): the call ends with its time; and Ctrl+C does not wait for the end of the poll"""
        (self.home / "tree").symlink_to(A.ROOT)
        names = {n: str(self.home / n) for n in ("key.pem", "cert.pem")}
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", names["key.pem"], "-out", names["cert.pem"], "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
        fake = self.fake(tls=(names["cert.pem"], names["key.pem"]))
        env = {"URL": f"https://localhost:{fake.port}/bot{fake.token}/getMe", "CA": names["cert.pem"]}
        self.assertEqual(self.start(OVER_TLS, WAIT="5000", **env).wait(20), 0)
        self.assertEqual(self.said(), "ready\n200\ntrue\n")
        fake.delays["getMe"] = 9
        for wait, stop, words in (("2000", False, "no data within the time-out"), ("30000", True, "interrupted by a signal")):
            self.dir = None
            p = self.start(OVER_TLS, WAIT=wait, **env)
            self.eventually(lambda: len(fake.calls) == (3 if stop else 2))
            if stop: p.send_signal(signal.SIGTERM)
            self.assertEqual(p.wait(8), 0)
            self.assertEqual(self.said(), "ready\nhttp: " + words + "\ntrue\n")

    # ---------------------------------------------------------------- several bots
    def test_two_bots_in_one_program_end_together(self):
        one, two = self.fake(), self.fake()
        p = self.start(TWO, ONE=one.token, ONE_URL=one.base, TWO=two.token, TWO_URL=two.base)
        self.assertEqual(self.answer(one, "x"), ["first"])
        self.assertEqual(self.answer(two, "x"), ["second"])
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(12), 0)
        self.assertIn("the end", self.said())


if __name__ == "__main__":
    unittest.main()

"""Telegram framework tests against a LOCAL simulator (no real Telegram, no real token)."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
import time
import unittest

from yumiscript_core import concurrency
from yumiscript_core.apps_telegram import (Bot, TelegramError, all_of, any_of, from_users, goto, has, is_group, is_private,
                                      limits, match, negate, on_error, once, register, send, step, form, finish)
from yumiscript_core.telegram_sim import Fake, msg, sent, simulator  # the simulator lives in the product, not in the tests
from test_workflow import CLI

TOKEN = "123456:TEST_TOKEN_NOT_REAL"


class FrameworkTests(unittest.TestCase):
    def setUp(self):
        concurrency.reset_shutdown()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def bot(self, endpoint, database=True, **kw):
        bot = Bot(TOKEN, endpoint, str(self.dir / "bot.sqlite") if database else None, **kw)
        limits(bot, per_chat=0, total=0)  # these tests are not about the sender limiter
        return bot

    def test_groups_run_one_handler_each_in_order(self):
        seen = []
        with simulator([msg(1, 5, "/start")]) as (url, fake):
            bot = self.bot(url)
            register(bot, "command", "start", lambda c: seen.append("start"), None)
            register(bot, "command", "start", lambda c: seen.append("start-2"), None)  # same group: shadowed
            register(bot, "message", None, lambda c: seen.append("log"), None, 1)
            register(bot, "message", None, lambda c: seen.append("first"), None, -1)
            bot.run(timeout=0, max_polls=1)
        self.assertEqual(seen, ["first", "start", "log"])

    def test_filters(self):
        updates = [msg(1, 10, "hello world"), msg(2, -20, "hello group", user=3, chat_type="supergroup"),
                   msg(3, 10, "", photo=[{}]), msg(4, 10, "ORDER 42")]
        hits = {}
        with simulator(updates) as (url, fake):
            bot = self.bot(url, admins=[10])
            for index, (name, pred) in enumerate({"private": is_private, "group": is_group, "photo": has("photo"),
                               "order": match(r"order \d+", "i"), "user3": from_users([3]),
                               "private_not_order": all_of([is_private, negate(match("(?i)order"))]),
                               "either": any_of([is_group, has("photo")])}.items()):
                register(bot, "message", None, lambda c, n=name: hits.setdefault(n, []).append(c["update"]["update_id"]), pred, index)
            bot.run(timeout=0, max_polls=1)
        # two chats go side by side: which filter let what through is asked here, not which chat was faster
        self.assertEqual({name: sorted(found) for name, found in hits.items()}, {"private": [1, 3, 4], "group": [2], "photo": [3], "order": [4], "user3": [2],
                                "private_not_order": [1, 3], "either": [2, 3]})
        for bad in ("(", "x" * 501):
            with self.assertRaises(Exception):
                match(bad)

    def test_failing_handler_is_reported_and_never_redelivered_forever(self):
        calls, errors = [], []
        updates = [msg(1, 1, "boom"), msg(2, 1, "fine")]
        with simulator(updates) as (url, fake):
            bot = self.bot(url)
            on_error(bot, lambda ctx, text: errors.append(text))

            def handler(ctx):
                calls.append(ctx["text"])
                if ctx["text"] == "boom":
                    raise ValueError("handler exploded")
            register(bot, "text", None, handler, None)
            bot.run(timeout=0, max_polls=3)
            self.assertEqual(calls, ["boom", "fine"])
            self.assertEqual(errors, ["handler exploded"])
            self.assertEqual(bot.offset, 3)

    def test_redelivery_is_skipped_but_unfinished_updates_are_retried(self):
        counts = []
        updates = [msg(1, 1, "a"), msg(2, 1, "b")]
        with simulator(updates) as (url, fake):
            bot = self.bot(url)
            register(bot, "text", None, lambda c: counts.append(c["text"]), None)
            bot.run(timeout=0, max_polls=1)
            with bot.connect() as db:  # simulate a crash after processing but before the offset was saved
                db.execute("UPDATE telegram_offset SET next = 0")
            again = self.bot(url)
            register(again, "text", None, lambda c: counts.append("DUP " + c["text"]), None)
            again.run(timeout=0, max_polls=1)
            self.assertEqual(counts, ["a", "b"])  # no duplicates
            # a handler that was interrupted mid-way is NOT marked done, so it is processed again
            fake.updates.append(msg(3, 1, "crash"))
            attempts = []

            def flaky(ctx):
                attempts.append(ctx["text"])
                if len(attempts) == 1:
                    raise KeyboardInterrupt  # process stopped in the middle
            third = self.bot(url)
            register(third, "text", None, flaky, None)
            third.run(timeout=0, max_polls=1)
            fourth = self.bot(url)
            register(fourth, "text", None, flaky, None)
            fourth.run(timeout=0, max_polls=1)
            self.assertEqual(attempts, ["crash", "crash"])

    def test_webhook_redelivery_is_idempotent_in_memory_mode(self):
        count = []
        with simulator() as (url, _):
            bot = self.bot(url, database=False)
            register(bot, "text", None, lambda c: count.append(1), None)
            for _ in range(3):
                bot.handle(msg(7, 1))
            self.assertEqual(len(count), 1)

    def test_once_guards_external_side_effects(self):
        with simulator() as (url, _):
            for database in (True, False):
                bot = self.bot(url, database=database)
                ctx = {"bot": bot}
                self.assertEqual([once(ctx, "pay:42"), once(ctx, "pay:42"), once(ctx, "pay:43")], [True, False, True])
            second = self.bot(url)
            self.assertFalse(once({"bot": second}, "pay:42"))  # persisted across restarts
            with self.assertRaises(Exception):
                once(ctx, "")

    def test_different_chats_run_in_parallel_and_one_chat_stays_ordered(self):
        order, lock = {}, threading.Lock()
        updates = [msg(i, 100 + i % 8, f"m{i}") for i in range(1, 25)]
        with simulator(updates) as (url, fake):
            bot = self.bot(url)
            limits(bot, per_chat=0, total=0, workers=8)

            def handler(ctx):
                concurrency.sleep(0.15)
                with lock:
                    order.setdefault(ctx["chat"], []).append(int(ctx["text"][1:]))
            register(bot, "text", None, handler, None)
            started = time.monotonic()
            bot.run(timeout=0, max_polls=1)
            took = time.monotonic() - started
        self.assertEqual(sum(len(v) for v in order.values()), 24)
        for chat, values in order.items():
            self.assertEqual(values, sorted(values), chat)  # per-chat order kept
        self.assertLess(took, 1.4, "24 handlers x 0.15s over 8 chats should take ~0.45s, not 3.6s")

    def test_send_rate_limiter_waits_instead_of_hitting_429(self):
        with simulator() as (url, fake):
            bot = Bot(TOKEN, url, None)
            limits(bot, per_chat=5, burst=1, total=0)
            started = time.monotonic()
            for _ in range(4):
                send(bot, 1, "x")
            same_chat = time.monotonic() - started
            started = time.monotonic()
            for chat in range(2, 6):
                send(bot, chat, "x")
            other_chats = time.monotonic() - started
        self.assertGreater(same_chat, 0.5)  # 3 refills at 5/s
        self.assertLess(other_chats, 0.4)  # different chats do not wait for each other

    def test_retry_policy(self):
        with simulator(failures={"sendMessage": [500, 500], "answerCallbackQuery": [500, "drop"],
                                 "getChat": [429]}) as (url, fake):
            bot = Bot(TOKEN, url, None)
            limits(bot, per_chat=0, total=0)
            with self.assertRaises(TelegramError):  # a message is never re-sent after a server error: no duplicates
                send(bot, 1, "once")
            self.assertEqual(len(sent(fake)), 1)
            self.assertEqual(bot.call("answerCallbackQuery", {"callback_query_id": "1"}) is not None, True)  # safe to repeat
            self.assertEqual(len(sent(fake, "answerCallbackQuery")), 3)
            started = time.monotonic()
            bot.call("getChat", {"chat_id": 1})  # 429 honours retry_after
            self.assertGreater(time.monotonic() - started, 0.9)
            self.assertEqual(len(sent(fake, "getChat")), 2)

    def test_dialogue_steps_memory_and_database(self):
        for database in (False, True):
            replies = []
            updates = [msg(1, 5, "/order"), msg(2, 5, "Tea"), msg(3, 5, "2"), msg(4, 6, "stray text")]
            with simulator(updates) as (url, fake):
                bot = self.bot(url, database=database)

                def start(ctx):
                    goto(ctx, "name")
                    replies.append("what?")

                def got_name(ctx):
                    goto(ctx, "amount", {"item": ctx["text"]})

                def got_amount(ctx):
                    data = {**form(ctx), "amount": int(ctx["text"])}
                    finish(ctx)
                    replies.append(data)
                register(bot, "command", "order", start, None)
                register(bot, "step", "name", got_name, None)
                register(bot, "step", "amount", got_amount, None)
                register(bot, "text", None, lambda c: replies.append("fallback"), None)  # only without an active step
                bot.run(timeout=0, max_polls=1)
                self.assertEqual(replies, ["what?", {"item": "Tea", "amount": 2}, "fallback"])
                self.assertIsNone(step({"bot": bot, "chat": 5, "user": 5}))
        with self.assertRaises(Exception):
            goto({"bot": bot, "chat": 1, "user": 1}, "bad name!")

    def test_stop_before_polling_and_invalid_arguments(self):
        with simulator() as (url, fake):
            bot = self.bot(url)
            bot.stopping.set()
            concurrency.SHUTDOWN.set()
            bot.run(timeout=0)  # returns at once instead of polling
            self.assertEqual(sent(fake, "getUpdates"), [])
        with self.assertRaises(Exception):
            limits(bot, workers=0)
        with self.assertRaises(Exception):
            register(bot, "text", None, lambda c: 1, None, 1000)

    def test_token_never_appears_in_errors(self):
        with simulator(failures={"sendMessage": [403]}) as (url, _):
            bot = Bot(TOKEN, url, None)
            limits(bot, per_chat=0, total=0)
            with self.assertRaises(TelegramError) as caught:
                send(bot, 1, "x")
            self.assertNotIn(TOKEN, str(caught.exception))


SHORT_BOT = '''import std.telegram as tg
tg.serve({
    "start": "Привет! Я эхо-бот.",
    "help": fn(ctx) => tg.reply(ctx, "Напиши что угодно"),
    "*": fn(ctx) => tg.reply(ctx, "Вы сказали: " + ctx["text"])
})
'''

FORM_BOT = '''import std.telegram as tg
import std.time as time
let bot = tg.bot()
tg.limits(bot, 0, 3, 0, 4, 5)
fn begin(ctx) { tg.goto(ctx, "name"); tg.reply(ctx, "Как зовут?") }
fn name(ctx) { tg.goto(ctx, "age", {"name": ctx["text"]}); tg.reply(ctx, "Сколько лет?") }
fn age(ctx) {
    let data = tg.form(ctx)
    tg.finish(ctx)
    tg.reply(ctx, data["name"] + " " + ctx["text"])
}
fn slow(ctx) { time.sleep(1.2); tg.reply(ctx, "slow done") }
tg.command(bot, "form", begin, tg.is_private)
tg.command(bot, "slow", slow)
tg.step_handler(bot, "name", name)
tg.step_handler(bot, "age", age)
tg.run(bot)
'''


class YumiScriptBotTests(unittest.TestCase):
    def run_bot(self, source, updates, expect, flags=(), wait=15, term_when=None):
        with tempfile.TemporaryDirectory() as tmp, simulator(updates) as (url, fake):
            program = Path(tmp) / "bot.yus"
            program.write_text(source, encoding="utf-8")
            env = {**os.environ, "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": url, "YUMI_DB": str(Path(tmp) / "b.sqlite")}
            process = subprocess.Popen([*CLI, "run", *flags, str(program)], env=env, stderr=subprocess.PIPE, text=True)
            try:
                end = time.monotonic() + wait
                while time.monotonic() < end and len(sent(fake)) < expect:
                    time.sleep(0.05)
                if term_when:
                    term_when(fake, process)
                process.send_signal(signal.SIGTERM)
                code = process.wait(15)
                stderr = process.stderr.read()
            finally:
                process.stderr.close()
                if process.poll() is None:
                    process.kill()
                    process.wait()
            return [d["text"] for d in sent(fake)], code, stderr, fake

    def test_five_line_bot_in_ast_and_vm(self):
        updates = [msg(1, 5, "/start"), msg(2, 5, "/help"), msg(3, 5, "привет")]
        for flags in ((), ("--vm",)):
            texts, code, stderr, _ = self.run_bot(SHORT_BOT, updates, 3, flags)
            self.assertEqual(texts, ["Привет! Я эхо-бот.", "Напиши что угодно", "Вы сказали: привет"], stderr)
            self.assertEqual(code, 0, stderr)

    def test_dialogue_in_yumiscript(self):
        updates = [msg(1, 9, "/form"), msg(2, 9, "Аня"), msg(3, 9, "30")]
        texts, code, stderr, _ = self.run_bot(FORM_BOT, updates, 3)
        self.assertEqual(texts, ["Как зовут?", "Сколько лет?", "Аня 30"], stderr)

    def test_sigterm_lets_the_running_handler_finish(self):
        updates = [msg(1, 9, "/slow")]

        started = time.monotonic()
        with tempfile.TemporaryDirectory() as tmp, simulator(updates) as (url, fake):
            program = Path(tmp) / "bot.yus"
            program.write_text(FORM_BOT, encoding="utf-8")
            env = {**os.environ, "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": url, "YUMI_DB": str(Path(tmp) / "b.sqlite")}
            process = subprocess.Popen([*CLI, "run", str(program)], env=env, stderr=subprocess.PIPE, text=True)
            try:
                while not fake.calls and time.monotonic() - started < 10:
                    time.sleep(0.05)
                time.sleep(0.6)  # the first poll delivered /slow; its handler sleeps 1.2 s
                process.send_signal(signal.SIGTERM)
                code = process.wait(15)
                texts = [d["text"] for d in sent(fake)]
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stderr.close()
        self.assertEqual(code, 0)
        self.assertEqual(texts, ["slow done"])  # finished its work, then exited cleanly


if __name__ == "__main__":
    unittest.main()

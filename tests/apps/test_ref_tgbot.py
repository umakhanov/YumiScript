"""Reference application "tgbot" (examples/reference_apps/tgbot): a Telegram bot in both modes, against the project's Bot API simulator.

The simulator is yumiscript_core/telegram_sim.py (the same one `yumiscript telegram-sim` serves): Python plays Telegram on 127.0.0.1, strict mode refuses what the real Bot API
would refuse (empty or long text, callback_data over 64 bytes, ...), failures (429, 5xx, a dropped connection) are injected per method, a webhook can be delivered to the
URL the bot registered with setWebhook, with Telegram's secret header.  No real token and no network: the token below is a made-up one.
Checked for EVERY command and callback; unknown input; non-text messages; group commands addressed to another bot; flood; the dialogue (steps) and the counter
across a restart; getUpdates offset handling and repeated deliveries; Telegram API errors 429 / 5xx / 401; webhook secret (missing, wrong, right); malformed webhook
bodies; the same update twice; 30 parallel webhook deliveries; and in every test that the token and the secret appear in no output of the program.
Run: python3 -m unittest -v test_ref_tgbot   (from tests/apps)"""
import json
import signal
import subprocess
import sys
import threading
import time
import unittest
import urllib.request

import appsupport as A
import refapps as R

sys.path.insert(0, str(R.ROOT))
from yumiscript_core.telegram_sim import Simulator, expand, deliver_webhook  # noqa: E402

SRC = "examples/reference_apps/tgbot/src/main.yus"
TOKEN = "424242:SIMULATOR_TOKEN_NOT_REAL_abc123"
SECRET = "hook_secret-0123456789"
ADMIN = 7
FAST = ["--send-rate", "1000", "--send-burst", "1000", "--flood-limit", "100000"]


class Sim:
    """The simulator in a thread (strict: it refuses what the real API refuses)."""

    def __init__(self, strict=True):
        self.server = Simulator(strict=strict)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        self.thread.start()
        self.url = self.server.url

    def push(self, item, **extra):
        with self.server.lock:
            update = expand(item, self.server.next_id())
            self.server.updates.append(update)
            return update["update_id"]

    def push_full(self, build):
        """build(update_id) -> a complete update."""
        with self.server.lock:
            update = build(self.server.next_id())
            self.server.updates.append(update)
            return update["update_id"]

    def calls(self, method=None):
        with self.server.lock:
            return [(m, d) for m, d, _ in self.server.calls if m != "getUpdates" and (method is None or m == method)]

    def sent(self, method="sendMessage"):
        return [d for m, d in self.calls(method)]

    def texts(self, chat=None):
        return [d["text"] for d in self.sent() if chat is None or d["chat_id"] == chat]

    def offsets(self):
        with self.server.lock:
            return [d.get("offset") for m, d, _ in self.server.calls if m == "getUpdates"]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


class BotCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def setUp(self):
        self.sim = Sim()
        self.addCleanup(self.sim.close)
        self.dir = R.temp_dir(self)
        self.apps = []

    def start(self, mode="polling", *extra, env=None, port=None, args_only=False):
        e = {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": self.sim.url, "TELEGRAM_ADMIN_IDS": str(ADMIN)}
        e.update(env or {})
        args = ["--mode", mode, "--db", self.dir / "bot.db", *extra]
        if mode == "webhook":
            self.port = port or R.free_port()
            args += ["--port", self.port, "--webhook-url", "http://127.0.0.1:%d/webhook" % self.port, "--webhook-secret", SECRET]
            app = R.App(self.elf, args, env=e, ready="url")
        else:
            app = R.App(self.elf, args, env=e, ready="READY")
        self.apps.append(app)
        self.addCleanup(self.check_logs, app)
        self.addCleanup(app.close)
        self.app = app
        return app

    def check_logs(self, app):
        """A secret must not be in anything the program printed (cleanups run last-added first: this runs before app.close, after the test body)."""
        log = app.log()
        self.assertNotIn(TOKEN, log)
        self.assertNotIn(TOKEN.split(":")[1], log)
        self.assertNotIn(SECRET, log)

    # -- driving the bot
    def say(self, text, chat=5, name="Ann", wait=1, **kw):
        """Sends a text as `chat` and waits until `wait` more messages were sent; returns them."""
        before = len(self.sim.sent())
        self.sim.push({"text": text, "chat": chat, "name": name})
        return self.wait_sent(before + wait)[before:]

    def press(self, data, chat=5, message_id=1, wait=1, method="sendMessage"):
        before = len(self.sim.calls())
        self.sim.push({"callback": data, "chat": chat, "message_id": message_id})
        R.wait_for(lambda: len(self.sim.calls()) >= before + wait, what="%d calls after the button %r (have %r)" % (wait, data, [m for m, _ in self.sim.calls()[before:]]))
        time.sleep(0.05)
        return self.sim.calls()[before:]

    def wait_sent(self, n, timeout=15):
        R.wait_for(lambda: len(self.sim.sent()) >= n, timeout=timeout, what="%d sent messages (have %r)" % (n, self.sim.texts()))
        return self.sim.sent()

    def quiet(self, seconds=0.5):
        """Nothing more is sent for a while: the bot did not answer."""
        n = len(self.sim.calls())
        time.sleep(seconds)
        self.assertEqual(len(self.sim.calls()), n, self.sim.calls()[n:])

    def user_update(self, text, user, chat=None, chat_type="private", language_code=None, first_name="Ann"):
        chat = chat if chat is not None else user

        def build(uid):
            sender = {"id": user, "is_bot": False, "first_name": first_name}
            if language_code:
                sender["language_code"] = language_code
            msg = {"message_id": uid, "date": int(time.time()), "chat": {"id": chat, "type": chat_type}, "from": sender, "text": text}
            if text.startswith("/"):
                msg["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
            return {"update_id": uid, "message": msg}
        return self.sim.push_full(build)


def keyboard_of(call):
    return call.get("reply_markup", {}).get("inline_keyboard", [])


def buttons(call):
    return [b for row in keyboard_of(call) for b in row]


class TestCommands(BotCase):
    def setUp(self):
        super().setUp()
        self.start("polling", *FAST)

    def test_startup_calls(self):
        R.wait_for(lambda: self.sim.calls("setMyCommands"), what="setMyCommands")
        methods = [m for m, _ in self.sim.calls()]
        self.assertEqual(methods[:3], ["getMe", "deleteWebhook", "setMyCommands"])
        commands = [c["command"] for c in self.sim.sent("setMyCommands")[0]["commands"]]
        self.assertEqual(commands, ["start", "help", "note", "notes", "counter", "name", "lang", "stats", "cancel", "ping"])
        self.assertIsNone(self.sim.server.webhook)

    def test_start_has_a_menu(self):
        (m,) = self.say("/start", name="Ann")
        self.assertEqual(m["chat_id"], 5)
        self.assertIn("Hello, Ann!", m["text"])
        self.assertEqual([b["callback_data"] for b in buttons(m)], ["m:notes", "m:counter", "m:lang"])
        self.assertTrue(all(len(b["callback_data"].encode()) <= 64 for b in buttons(m)))
        # /start with a payload (a deep link) works as well, and a second /start is fine
        self.say("/start ref123")
        self.say("/start")

    def test_help_lists_every_command(self):
        (m,) = self.say("/help")
        for c in ("/note", "/notes", "/counter", "/name", "/lang", "/stats", "/cancel", "/ping"):
            self.assertIn(c, m["text"])
        (m,) = self.say("/ping")
        self.assertRegex(m["text"], r"^pong, up \d+ s$")

    def test_notes_add_list_delete(self):
        self.assertIn("Write the note", self.say("/note")[0]["text"])
        self.assertIn("Write the note", self.say("/note    ")[0]["text"])
        self.assertEqual(self.say("/note buy milk")[0]["text"], "Saved note #1.")
        self.assertEqual(self.say("/note   walk the dog  today ")[0]["text"], "Saved note #2.")
        (m,) = self.say("/notes")
        self.assertEqual(m["text"], "Your notes (page 1 of 1):\n#2  walk the dog today\n#1  buy milk")
        self.assertEqual([b["callback_data"] for b in buttons(m)], ["n:del:2:1", "n:del:1:1", "n:pg:1"])
        # the delete button edits the same message and answers the callback query
        calls = self.press("n:del:2:1", wait=2)
        self.assertEqual([c[0] for c in calls], ["answerCallbackQuery", "editMessageText"])
        self.assertEqual(calls[0][1]["text"], "Deleted.")
        self.assertEqual(calls[1][1]["message_id"], 1)
        self.assertEqual(calls[1][1]["text"], "Your notes (page 1 of 1):\n#1  buy milk")
        # the same button again: the note is gone, the list is shown anyway
        calls = self.press("n:del:2:1", wait=2)
        self.assertEqual(calls[0][1]["text"], "That note is already gone.")
        calls = self.press("n:del:1:1", wait=2)
        self.assertEqual(calls[1][1]["text"], "You have no notes yet. Add one with /note TEXT.")
        self.assertNotIn("reply_markup", calls[1][1])
        self.assertIn("no notes yet", self.say("/notes")[0]["text"])

    def test_notes_are_private_to_their_owner(self):
        self.say("/note alice's secret", chat=5)
        self.say("/note bob's note", chat=6, name="Bob")
        calls = self.press("n:del:1:1", chat=6, wait=2)                    # Bob presses the id of Alice's note
        self.assertEqual(calls[0][1]["text"], "That note is already gone.")
        self.assertIn("alice's secret", self.say("/notes", chat=5)[0]["text"])
        self.assertNotIn("alice", self.say("/notes", chat=6)[0]["text"])

    def test_note_limits(self):
        self.app.close()
        self.start("polling", *FAST, "--max-notes", "3")
        for i in range(3):
            self.say("/note n%d" % i)
        self.assertIn("already have 3 notes", self.say("/note one more")[0]["text"])
        self.assertIn("too long", self.say("/note " + "x" * 501)[0]["text"])
        self.assertEqual(self.say("/note " + "y" * 500, chat=6)[0]["text"], "Saved note #4.")

    def test_notes_paging(self):
        for i in range(7):
            self.say("/note note-%d" % i)
        (m,) = self.say("/notes")
        self.assertIn("page 1 of 2", m["text"])
        self.assertEqual(m["text"].count("\n#"), 5)
        nav = keyboard_of(m)[-1]
        self.assertEqual([b["text"] for b in nav], ["1/2", ">"])
        calls = self.press("n:pg:2", wait=2)
        self.assertEqual([c[0] for c in calls], ["answerCallbackQuery", "editMessageText"])
        edited = calls[1][1]
        self.assertIn("page 2 of 2", edited["text"])
        self.assertEqual(edited["text"].count("\n#"), 2)
        self.assertEqual([b["text"] for b in keyboard_of(edited)[-1]], ["<", "2/2"])
        # a page number out of range shows the nearest page, a number that is not a number the first
        self.assertIn("page 2 of 2", self.press("n:pg:99", wait=2)[1][1]["text"])
        self.assertIn("page 1 of 2", self.press("n:pg:abc", wait=2)[1][1]["text"])
        # deleting the only note of the last page returns to a valid page
        ids = [int(b["callback_data"].split(":")[2]) for b in buttons(edited) if b["callback_data"].startswith("n:del")]
        self.press("n:del:%d:2" % ids[0], wait=2)
        last = self.press("n:del:%d:2" % ids[1], wait=2)[1][1]
        self.assertIn("page 1 of 1", last["text"])

    def test_counter_buttons_and_state(self):
        (m,) = self.say("/counter")
        self.assertEqual(m["text"], "Counter: 0")
        self.assertEqual([b["callback_data"] for b in buttons(m)], ["c:dec", "c:inc", "c:rst"])
        self.assertEqual(self.press("c:inc", wait=2)[1][1]["text"], "Counter: 1")
        self.assertEqual(self.press("c:inc", wait=2)[1][1]["text"], "Counter: 2")
        self.assertEqual(self.press("c:dec", wait=2)[1][1]["text"], "Counter: 1")
        self.assertIn("Counter: 1", self.say("/stats")[0]["text"])
        self.assertEqual(self.press("c:rst", wait=2)[1][1]["text"], "Counter: 0")
        # a press that changes nothing only answers the callback query (Telegram refuses an edit to the same text)
        calls = self.press("c:rst", wait=1)
        self.assertEqual([c[0] for c in calls], ["answerCallbackQuery"])
        # every user has their own counter
        self.assertEqual(self.say("/counter", chat=6)[0]["text"], "Counter: 0")
        self.assertEqual(self.press("c:dec", chat=6, wait=2)[1][1]["text"], "Counter: -1")
        self.assertIn("Counter: 0", self.say("/stats", chat=5)[0]["text"])

    def test_the_name_dialogue(self):
        self.assertEqual(self.say("/cancel")[0]["text"], "Nothing to cancel.")
        self.assertIn("What is your name?", self.say("/name")[0]["text"])
        self.assertIn("Please send your name", self.say("/notes")[0]["text"])         # a command inside the dialogue does not run
        self.assertIn("Please send your name", self.say("x" * 41)[0]["text"])
        self.sim.push({"photo": True, "chat": 5})
        self.assertIn("Please send your name", self.wait_sent(len(self.sim.sent()) + 1)[-1]["text"])
        self.assertEqual(self.say("/cancel")[0]["text"], "Cancelled.")
        self.assertIn("Send /help", self.say("Zed")[0]["text"])                      # the dialogue is over: ordinary text
        self.say("/name")
        self.assertEqual(self.say("  Alzhan  ")[0]["text"], "Nice to meet you, Alzhan!")
        self.assertIn("Send /help", self.say("again")[0]["text"])
        # another user is not in anybody's dialogue
        self.assertIn("Send /help", self.say("hello", chat=6)[0]["text"])

    def test_language_switch(self):
        (m,) = self.say("/lang")
        self.assertEqual([b["callback_data"] for b in buttons(m)], ["l:en", "l:ru"])
        calls = self.press("l:ru", wait=2)
        self.assertIn("Язык: русский.", calls[1][1]["text"])
        self.assertIn("Команды:", self.say("/help")[0]["text"])
        self.assertIn("Заметок: 0.", self.say("/stats")[0]["text"])
        self.assertEqual(self.say("/note купить молоко 🥛")[0]["text"], "Заметка #1 сохранена.")
        self.assertIn("купить молоко 🥛", self.say("/notes")[0]["text"])
        self.assertIn("Language: English.", self.press("l:en", wait=2)[1][1]["text"])
        self.assertIn("Commands:", self.say("/help")[0]["text"])
        # a user whose Telegram client is Russian starts in Russian
        before = len(self.sim.sent())
        self.user_update("/help", 9, language_code="ru")
        self.assertIn("Команды:", self.wait_sent(before + 1)[-1]["text"])
        self.user_update("/start", 9, language_code="ru")
        self.assertIn("Привет, Ann!", self.wait_sent(before + 2)[-1]["text"])

    def test_admin_command(self):
        self.say("/note a", chat=5)
        self.assertIn("owner only", self.say("/admin", chat=5)[0]["text"])
        self.assertEqual(self.say("/admin", chat=ADMIN)[0]["text"], "Users: 1. Notes: 1.")

    def test_unknown_input(self):
        self.assertIn("do not know that command", self.say("/nonsense")[0]["text"])
        self.assertIn("do not know that command", self.say("/Start2 x")[0]["text"])
        self.assertIn("Send /help", self.say("just words")[0]["text"])
        self.assertIn("Send /help", self.say("\u00e9\u4e2d\U0001F600")[0]["text"])
        self.assertIn("do not know that command", self.say("/")[0]["text"])
        for kind in ({"photo": True, "caption": "c"}, {"document": "a.pdf"}):
            n = len(self.sim.sent())
            self.sim.push(dict(kind, chat=5))
            self.assertIn("text messages only", self.wait_sent(n + 1)[-1]["text"])
        # a button the bot never made, and broken ones
        for data in ("zzz", "m:what", "x", "c:fly", "l:de", "n:del", "n:del:1"):
            calls = self.press(data, wait=1)
            self.assertEqual(calls[0][0], "answerCallbackQuery", data)
            self.assertEqual(calls[0][1]["text"], "Unknown action.", data)
        # an inline query and an edited message are not for this bot: no answer, no crash
        self.sim.push({"inline": "query", "user": 5})
        self.quiet(0.4)
        self.say("/ping")

    def test_menu_buttons_open_the_features(self):
        self.assertIn("no notes yet", self.press("m:notes", wait=2)[1][1]["text"])
        self.assertEqual(self.press("m:counter", wait=2)[1][1]["text"], "Counter: 0")
        self.assertEqual(self.press("m:lang", wait=2)[1][1]["text"], "Choose a language:")

    def test_group_commands_for_another_bot_are_ignored(self):
        self.user_update("/start@test_bot", 5, chat=-100, chat_type="group")
        self.wait_sent(1)
        self.assertEqual(self.sim.sent()[0]["chat_id"], -100)
        self.user_update("/start@some_other_bot", 5, chat=-100, chat_type="group")
        self.quiet(0.6)
        self.assertEqual(len(self.sim.sent()), 1)

    def test_flood_is_limited(self):
        self.app.close()
        self.start("polling", "--send-rate", "1000", "--send-burst", "1000", "--flood-limit", "5", "--flood-window", "60")
        before = len(self.sim.sent())
        for i in range(12):
            self.sim.push({"text": "/ping", "chat": 5})
        R.wait_for(lambda: len(self.sim.sent()) >= before + 6, what="five pongs and a warning")
        time.sleep(0.8)
        texts = self.sim.texts()[before:]
        self.assertEqual(len([t for t in texts if t.startswith("pong")]), 5)
        self.assertEqual(texts.count("Too many messages, please slow down."), 1)            # one warning per window, the rest is silent
        self.assertEqual(len(texts), 6)
        # another user is not affected
        self.assertTrue(self.say("/ping", chat=6)[0]["text"].startswith("pong"))

    def test_handler_errors_are_reported_to_the_user_and_the_bot_goes_on(self):
        # the first sendMessage fails with a 500 (a send is not retried: it might have gone out): the user gets the apology, the next update works
        with self.sim.server.lock:
            self.sim.server.failures["sendMessage"] = [500]
        before = len(self.sim.calls("sendMessage"))
        self.sim.push({"text": "/ping", "chat": 5})
        R.wait_for(lambda: len(self.sim.calls("sendMessage")) >= before + 2, what="the failed send and the apology")
        self.assertEqual(self.sim.texts()[-1], "Something went wrong. Please try again.")
        self.assertTrue(self.say("/ping")[0]["text"].startswith("pong"))
        self.assertIn("handler error", self.app.log())
        self.assertNotIn(TOKEN, self.app.log())
        # the error text names the status only
        self.assertIn("Telegram API error (500)", self.app.log())

    def test_a_429_on_send_is_waited_out_and_delivered_once(self):
        with self.sim.server.lock:
            self.sim.server.failures["sendMessage"] = [429]
        t0 = time.monotonic()
        self.sim.push({"text": "/ping", "chat": 5})
        R.wait_for(lambda: len(self.sim.calls("sendMessage")) >= 2, what="the refused send and its retry")
        took = time.monotonic() - t0
        self.assertGreaterEqual(took, 0.9)                                    # retry_after = 1 s
        self.quiet(0.5)
        self.assertEqual(len(self.sim.calls("sendMessage")), 2)               # the refused one and the retry, nothing more

    def test_sigterm_ends_the_bot_cleanly(self):
        self.say("/ping")
        rc = self.app.stop()
        self.assertEqual(rc, 0, self.app.log())
        self.assertIn("STOPPED", self.app.lines)
        n = len(self.sim.offsets())
        time.sleep(0.5)
        self.assertLessEqual(len(self.sim.offsets()) - n, 1)                  # it no longer polls


class TestPollingAndErrors(BotCase):
    def test_offset_handling_and_a_restart(self):
        app = self.start("polling", *FAST)
        ids = [self.sim.push({"text": "/ping", "chat": 5}) for _ in range(3)]
        self.wait_sent(3)
        R.wait_for(lambda: self.sim.server.max_offset == ids[-1] + 1, what="offset to be confirmed")
        offsets = [o for o in self.sim.offsets() if o is not None]
        self.assertEqual(offsets, sorted(offsets))                              # never goes back
        self.assertEqual(offsets[-1], ids[-1] + 1)
        sent_before = len(self.sim.sent())
        app.restart()
        R.wait_for(lambda: self.sim.offsets()[-1] == ids[-1] + 1, what="the first poll after the restart")
        # the offset came from SQLite: the first getUpdates after the restart does not ask for the old updates
        after_restart = self.sim.offsets()[len(offsets):]
        self.assertTrue(all(o == ids[-1] + 1 for o in after_restart), after_restart)
        self.quiet(0.5)
        self.assertEqual(len(self.sim.sent()), sent_before)
        # an update that comes after the restart is handled once
        self.say("/ping")

    def test_redelivered_updates_do_not_answer_twice(self):
        self.start("polling", *FAST)
        for t in ("/ping", "/note once", "/counter"):
            self.sim.push({"text": t, "chat": 5})
        self.wait_sent(3)
        with self.sim.server.lock:
            self.sim.server.redeliver.extend(self.sim.server.updates)              # Telegram does this when it did not get the offset
        time.sleep(1.0)
        self.assertEqual(len(self.sim.sent()), 3)
        self.assertEqual(self.say("/notes")[0]["text"].count("once"), 1)

    def test_polling_survives_5xx_and_429(self):
        with self.sim.server.lock:
            self.sim.server.failures["getUpdates"] = [500, 429, "drop"]
        self.start("polling", *FAST)
        t0 = time.monotonic()
        self.sim.push({"text": "/ping", "chat": 5})
        self.wait_sent(1, timeout=30)
        self.assertGreaterEqual(time.monotonic() - t0, 2.5)                       # 1 s, then at least the 429's 1 s (growing pauses), then the dropped connection
        self.assertEqual(len(self.sim.texts()), 1)
        self.assertIn("transient", self.app.log())
        self.say("/ping")

    def test_a_rejected_token_ends_the_program_without_printing_it(self):
        with self.sim.server.lock:
            self.sim.server.failures["getMe"] = [401]
        e = {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": self.sim.url}
        p = subprocess.run([str(self.elf), "--db", str(self.dir / "x.db")], capture_output=True, text=True, env=R.helper_env(e), timeout=30)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("did not accept the token", p.stdout)
        self.assertNotIn(TOKEN, p.stdout + p.stderr)
        self.assertNotIn("SIMULATOR_TOKEN", p.stdout + p.stderr)

    def test_a_401_while_polling_is_fatal(self):
        self.start("polling", *FAST)
        with self.sim.server.lock:
            self.sim.server.failures["getUpdates"] = [401]
        R.wait_for(lambda: not self.app.alive(), what="the program to end")
        self.assertEqual(self.app.proc.returncode, 1)
        self.assertIn("polling stopped", self.app.log())

    def test_setting_up_fails_when_telegram_is_unreachable(self):
        dead = "http://127.0.0.1:%d" % R.free_port()                 # nothing listens there
        p = subprocess.run([str(self.elf), "--db", str(self.dir / "x.db")], capture_output=True, text=True,
                           env=R.helper_env({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": dead}), timeout=60)
        self.assertEqual(p.returncode, 1)
        self.assertIn("could not be reached", p.stdout)
        self.assertNotIn(TOKEN, p.stdout + p.stderr)

    def test_the_dialogue_and_the_counter_survive_a_restart(self):
        app = self.start("polling", *FAST)
        self.say("/counter")
        self.press("c:inc", wait=2)
        self.press("c:inc", wait=2)
        self.say("/name")
        app.restart()
        self.assertEqual(self.say("Restarted Ann")[0]["text"], "Nice to meet you, Restarted Ann!")
        self.assertIn("Counter: 2", self.say("/stats")[0]["text"])

    def test_two_users_at_the_same_time(self):
        self.start("polling", *FAST)
        for i in range(10):
            for chat in (5, 6, 7):
                self.sim.push({"text": "/note n%d" % i, "chat": chat})
        self.wait_sent(30)
        for chat in (5, 6, 7):
            self.assertEqual(len([d for d in self.sim.sent() if d["chat_id"] == chat]), 10)
        self.assertIn("page 1 of 2", self.say("/notes", chat=6)[0]["text"])


class TestConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def run_elf(self, *args, env=None):
        return subprocess.run([str(self.elf), *map(str, args)], capture_output=True, text=True, env=R.helper_env(env), timeout=30)

    def test_help_and_print_config_hide_the_secret(self):
        r = self.run_elf("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--webhook-secret", r.stdout)
        r = self.run_elf("--mode", "webhook", "--webhook-url", "https://example.test/hook", "--webhook-secret", SECRET, "--print-config")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cfg = json.loads(r.stdout)
        self.assertEqual(cfg["webhook-secret"], "***")
        self.assertNotIn(SECRET, r.stdout + r.stderr)
        r = self.run_elf("--print-config", env={"BOT_SEND_RATE": "9"})
        self.assertEqual(json.loads(r.stdout)["send-rate"], 9)

    def test_bad_configuration(self):
        r = self.run_elf("--mode", "carrier-pigeon")
        self.assertEqual(r.returncode, 2)
        self.assertIn("mode", r.stdout)
        r = self.run_elf("--mode", "webhook")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--webhook-secret", r.stdout)
        self.assertIn("--webhook-url", r.stdout)
        r = self.run_elf("--poll-timeout", "99")
        self.assertEqual(r.returncode, 2)

    def test_missing_or_bad_token(self):
        d = R.temp_dir(self)
        for env in ({}, {"TELEGRAM_BOT_TOKEN": "not a token"}):
            r = self.run_elf("--db", d / "t.db", env=env)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("TELEGRAM_BOT_TOKEN", r.stdout)
            self.assertNotIn("not a token", r.stdout + r.stderr)

    def test_a_telegram_endpoint_that_is_neither_https_nor_loopback_is_refused(self):
        d = R.temp_dir(self)
        r = self.run_elf("--db", d / "t.db", env={"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": "http://api.example.test"})
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)


class TestWebhook(BotCase):
    def post(self, body, headers=None, path="/webhook", method="POST", raw=None):
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        data = raw if raw is not None else json.dumps(body).encode()
        return R.http(method, "http://127.0.0.1:%d%s" % (self.port, path), body=data, headers=h)

    def update(self, text, chat=5, uid=None):
        uid = uid or self.sim.server.next_id()
        return {"update_id": uid, "message": {"message_id": uid, "date": int(time.time()), "chat": {"id": chat, "type": "private"}, "from": {"id": chat, "is_bot": False, "first_name": "Ann"}, "text": text,
                                               "entities": [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}] if text.startswith("/") else []}}

    def secret(self):
        return {"X-Telegram-Bot-Api-Secret-Token": SECRET}

    def test_set_webhook_at_startup(self):
        self.start("webhook", *FAST)
        hook = self.sim.server.webhook
        self.assertEqual(hook["url"], "http://127.0.0.1:%d/webhook" % self.port)
        self.assertEqual(hook["secret_token"], SECRET)
        call = self.sim.sent("setWebhook")[0]
        self.assertEqual(call["allowed_updates"], ["message", "callback_query"])
        self.assertEqual([m for m, _ in self.sim.calls()][:3], ["getMe", "setMyCommands", "setWebhook"])
        self.assertEqual(R.get_json(self.app.base + "/health"), (200, {"ok": True}))
        self.assertEqual(self.sim.calls("deleteWebhook"), [])

    def test_the_simulator_delivers_a_webhook_with_the_secret_header(self):
        self.start("webhook", *FAST)
        r = deliver_webhook(self.sim.server, expand({"text": "/ping", "chat": 5}, self.sim.server.next_id()))
        self.assertEqual((r["ok"], r["status"]), (True, 200))
        self.assertTrue(self.sim.texts()[0].startswith("pong"))
        r = deliver_webhook(self.sim.server, expand({"text": "/start", "chat": 5, "name": "Ann"}, self.sim.server.next_id()))
        self.assertIn("Hello, Ann!", self.sim.texts()[1])
        r = deliver_webhook(self.sim.server, expand({"callback": "c:inc", "chat": 5}, self.sim.server.next_id()))
        self.assertEqual(self.sim.calls()[-1][0], "editMessageText")
        self.assertEqual(self.sim.calls()[-1][1]["text"], "Counter: 1")

    def test_the_secret_header_is_required(self):
        self.start("webhook", *FAST)
        body = self.update("/ping")
        for headers in ({}, {"X-Telegram-Bot-Api-Secret-Token": ""}, {"X-Telegram-Bot-Api-Secret-Token": "wrong"}, {"X-Telegram-Bot-Api-Secret-Token": SECRET[:-1]},
                        {"X-Telegram-Bot-Api-Secret-Token": SECRET + "x"}, {"X-Telegram-Bot-Api-Secret-Token": SECRET.upper()}):
            st, _, _ = self.post(body, headers)
            self.assertEqual(st, 403, headers)
        self.assertEqual(self.sim.texts(), [])
        st, _, _ = self.post(body, self.secret())
        self.assertEqual(st, 200)
        self.assertEqual(len(self.sim.texts()), 1)
        self.assertEqual(R.get_json(self.app.base + "/metrics")[1]["updates"], 1)     # the refused ones were not handled

    def test_malformed_bodies(self):
        self.start("webhook", *FAST)
        for raw in (b"", b"not json", b"[]", b"{}", b'{"update_id": "7"}', b'{"update_id": 1.5}', b"null"):
            st, _, _ = self.post(None, self.secret(), raw=raw)
            self.assertEqual(st, 400, raw)
        st, _, _ = self.post(None, dict(self.secret(), **{"Content-Type": "text/plain"}), raw=json.dumps(self.update("/ping")).encode())
        self.assertEqual(st, 415)                                           # the body is JSON by the Bot API's rules
        self.assertEqual(self.post(None, self.secret(), raw=b"x" * 300000)[0], 413)
        self.assertEqual(self.post(None, self.secret(), method="GET", raw=b"")[0], 405)
        self.assertEqual(self.post(None, self.secret(), path="/nope")[0], 404)
        st, _, _ = self.post({"update_id": 99, "edited_message": {"message_id": 1}}, self.secret())       # an update kind the bot does not use: acknowledged
        self.assertEqual(st, 200)
        self.assertEqual(self.sim.texts(), [])
        st, _, _ = self.post(self.update("/ping"), self.secret())
        self.assertEqual(st, 200)

    def test_every_command_works_through_the_webhook(self):
        self.start("webhook", *FAST)

        def send(text, chat=5):
            n = len(self.sim.sent())
            st, _, _ = self.post(self.update(text, chat), self.secret())
            self.assertEqual(st, 200)
            return self.sim.sent()[n:]

        self.assertIn("Hello", send("/start")[0]["text"])
        self.assertIn("Commands", send("/help")[0]["text"])
        self.assertEqual(send("/note milk")[0]["text"], "Saved note #1.")
        self.assertIn("#1  milk", send("/notes")[0]["text"])
        self.assertEqual(send("/counter")[0]["text"], "Counter: 0")
        self.assertIn("What is your name", send("/name")[0]["text"])
        self.assertIn("Nice to meet you, Zed", send("Zed")[0]["text"])
        self.assertIn("Notes: 1", send("/stats")[0]["text"])
        self.assertIn("Choose a language", send("/lang")[0]["text"])
        self.assertIn("do not know", send("/xyz")[0]["text"])
        self.assertEqual(send("/admin", ADMIN)[0]["text"], "Users: 1. Notes: 1.")
        self.assertIn("owner only", send("/admin")[0]["text"])

    def test_the_same_update_twice_is_answered_once(self):
        app = self.start("webhook", *FAST)
        u = self.update("/note once")
        self.assertEqual(self.post(u, self.secret())[0], 200)
        self.assertEqual(self.post(u, self.secret())[0], 200)          # Telegram repeats an update it did not get a 200 for
        self.assertEqual(self.sim.texts(), ["Saved note #1."])
        # std.telegram itself lets it through once, also after a restart (telegram_seen in the database of the bot), so the second line of the program, its counter "dups", sees none
        app.restart()
        self.assertEqual(self.post(u, self.secret())[0], 200)
        self.assertEqual(self.sim.texts(), ["Saved note #1."])
        self.assertEqual(R.get_json(self.app.base + "/metrics")[1]["dups"], 0)

    def test_a_telegram_error_inside_a_webhook_is_answered_with_200(self):
        self.start("webhook", *FAST)
        with self.sim.server.lock:
            self.sim.server.failures["sendMessage"] = [500, 500]
        st, _, _ = self.post(self.update("/ping"), self.secret())
        self.assertEqual(st, 200)                                       # a 5xx would make Telegram repeat the update again and again
        self.assertEqual(R.get_json(self.app.base + "/metrics")[1]["errors"], 1)
        self.assertEqual(len(self.sim.calls("sendMessage")), 2)         # the answer (refused) and the apology (refused too)
        st, _, _ = self.post(self.update("/ping"), self.secret())
        self.assertEqual(st, 200)
        self.assertEqual(len(self.sim.calls("sendMessage")), 3)
        self.assertTrue(self.sim.texts()[-1].startswith("pong"))

    def test_thirty_parallel_deliveries(self):
        self.start("webhook", *FAST)
        errors = []

        def one(i):
            try:
                st, _, _ = self.post(self.update("/note n%d" % i, chat=100 + i), self.secret())
                if st != 200:
                    errors.append((i, st))
            except Exception as e:
                errors.append((i, repr(e)))

        ts = [threading.Thread(target=one, args=(i,)) for i in range(30)]
        t0 = time.monotonic()
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(int(t.split("#")[1].rstrip(".")) for t in self.sim.texts()), list(range(1, 31)))
        self.assertLess(time.monotonic() - t0, 30)
        m = R.get_json(self.app.base + "/metrics")[1]
        self.assertEqual((m["updates"], m["errors"]), (30, 0))

    def test_state_survives_a_restart_in_webhook_mode(self):
        app = self.start("webhook", *FAST)
        self.post(self.update("/counter"), self.secret())
        u = {"update_id": self.sim.server.next_id(), "callback_query": {"id": "cb1", "from": {"id": 5, "first_name": "Ann"}, "chat_instance": "x", "data": "c:inc",
                                                                         "message": {"message_id": 3, "date": 0, "chat": {"id": 5, "type": "private"}}}}
        self.assertEqual(self.post(u, self.secret())[0], 200)
        app.restart()
        n = len(self.sim.texts())
        self.assertEqual(self.post(self.update("/stats"), self.secret())[0], 200)
        self.assertIn("Counter: 1", self.sim.texts()[n])

    def test_sigterm_in_webhook_mode(self):
        app = self.start("webhook", *FAST)
        self.assertEqual(self.post(self.update("/ping"), self.secret())[0], 200)
        self.assertEqual(app.stop(), 0, app.log())


if __name__ == "__main__":
    unittest.main()

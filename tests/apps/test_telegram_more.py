"""What std.telegram got in 1.1: buttons with a value, pages, inline mode, polls, groups, mailings, reminders, answers that grow, one word for a refusal.  Against the imitator fake_telegram.py, whose
answers follow the pages of Bot API 10.5; Telegram itself is not asked (NOT MEASURED there).

Run:  cd tests/apps && python3 -m unittest -v test_telegram_more"""
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from fake_telegram import FakeTelegram

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")

BOT = r'''
let bot = telegram.bot(database = "bot.db")
telegram.limits(bot, 0, 3, 0)
let goods = range(1, 24).map(fn(i) => {"id": i, "name": f"Tea $i"})
telegram.pages(bot, "goods", fn(ctx, page) => f"Goods ${ctx["value"]} ${page["page"]}/${page["pages"]}", fn(ctx, page) => goods, fn(g) => telegram.button(g["name"], "good", g["id"]), size = 5, below = [telegram.button("Cart", "cart")])
telegram.command(bot, "start", fn(ctx) => telegram.show(ctx, "goods", "tea"))
telegram.pressed(bot, "good", fn(ctx, id) => telegram.reply(ctx, f"good ${id + 1}"))
telegram.pressed(bot, "cart", fn(ctx) => telegram.answer(ctx, "Empty"))
telegram.pressed(bot, "broken", fn(ctx) { throw "the cook is ill" })
telegram.command(bot, "md", fn(ctx) => telegram.reply(ctx, "# Hi\n<img src=x> ![a](https://e.com/x?secret) `a<b`\n```\na<b ![x](y)\n```\n![z](u)", markdown = true))
telegram.command(bot, "calm", fn(ctx) => telegram.reply(ctx, ctx["text"][6:], markdown = true))
telegram.command(bot, "grow", fn(ctx) => telegram.stream(ctx, fn(say) {
    say("one")
    time.sleep(1.2)
    say("one two")
    say("one two three")
}))
telegram.command(bot, "breaks", fn(ctx) => telegram.stream(ctx, fn(say) {
    say("half")
    throw "the line is cut"
}))
telegram.on_inline(bot, fn(ctx, words) {
    if words == "many" { return range(120).map(fn(i) => f"n $i") }
    if words == "odd" { return [{"title": "a", "txt": "b"}] }
    return [{"title": "Tea", "text": "<b>Tea</b>", "html": true, "about": "green", "picture": "https://e.com/a.jpg", "buttons": [telegram.button("Site", "https://e.com")]}, {"picture": "https://e.com/b.jpg", "title": "Cup"}, f"you are ${ctx["user"]}"]
})
telegram.on_vote(bot, fn(ctx, answers) => telegram.send(bot, 1, f"vote ${ctx["user"]} $answers"))
telegram.command(bot, "poll", fn(ctx) => telegram.vote(bot, ctx["chat"], "Where?", ["Pizza", "Sushi"], seconds = 60))
telegram.command(bot, "quiz", fn(ctx) => telegram.reply(ctx, str(telegram.end_vote(bot, telegram.vote(bot, ctx["chat"], "2 + 2", ["3", "4"], right = 1, because = "count")))))
telegram.command(bot, "remind", fn(ctx) => telegram.reply(ctx, f"n ${telegram.remind(ctx, float(ctx["args"][0]), "Time <b>!")} ${len(telegram.reminders(ctx))}"))
telegram.command(bot, "at", fn(ctx) {
    telegram.remind(ctx, datetime.local(time.unix() + 86400, "Asia/Almaty"), "a day")
    telegram.reply(ctx, f"left ${telegram.reminders(ctx)[0]["at"] - time.unix()}")
})
telegram.command(bot, "forget", fn(ctx) => telegram.reply(ctx, f"${telegram.forget_reminder(ctx, int(ctx["args"][0]))} ${len(telegram.reminders(ctx))}"))
telegram.command(bot, "mail", fn(ctx) => telegram.reply(ctx, json.encode(telegram.broadcast(bot, [1, 2, 3, 2, 4], "news", name = "x"))))
telegram.command(bot, "copy", fn(ctx) => telegram.reply(ctx, json.encode(telegram.broadcast(bot, [1, 2], ctx["message"]))))
telegram.command(bot, "wrong", fn(ctx) {
    try { telegram.broadcast(bot, range(100, 200).map(fn(n) => n), "<b>x", html = true) } catch e { telegram.reply(ctx, telegram.why(e)) }
})
telegram.command(bot, "ban", fn(ctx) {
    telegram.ban(ctx, 10)
    telegram.reply(ctx, telegram.mention(telegram.replied(ctx)), html = true)
}, telegram.is_chat_admin)
telegram.command(bot, "mute", fn(ctx) => telegram.mute(ctx, 5), telegram.is_chat_admin)
telegram.command(bot, "unmute", fn(ctx) => telegram.unmute(ctx), telegram.is_chat_admin)
telegram.command(bot, "kick", fn(ctx) => telegram.kick(ctx), telegram.is_chat_admin)
telegram.command(bot, "whom", fn(ctx) => telegram.ban(ctx))
telegram.on_join(bot, fn(ctx, who) => telegram.reply(ctx, "Hello, " + telegram.mention(who), html = true))
telegram.command(bot, "voice", fn(ctx) {
    try { telegram.media(bot, ctx["chat"], "voice", "AwACfile") } catch e { telegram.reply(ctx, telegram.why(e)) }
})
telegram.command(bot, "names", fn(ctx) => telegram.set_commands(bot, {"start": "Begin", "/cart": "The cart"}, language = "en"))
telegram.on_error(bot, fn(ctx, words) => files.append_text("errors.txt", words + "\n"))
telegram.run(bot, timeout = 1)
'''

ERRORS = r'''
let bot = telegram.bot("1:a", "http://127.0.0.1:1")
let ctx = {"bot": bot, "chat": 5, "user": 5, "chat_type": "private", "message": {}, "callback_id": null, "sender": {}}
for f in [fn() => telegram.button("", "a"), fn() => telegram.button("a", "две"), fn() => telegram.button("a", "b", "ж" * 40), fn() => telegram.show(ctx, "no"), fn() => telegram.vote(bot, 5, "", ["a"]),
        fn() => telegram.vote(bot, 5, "a", []), fn() => telegram.vote(bot, 5, "a", ["a"], right = 1), fn() => telegram.remind(ctx, 5, "a"), fn() => telegram.remind(ctx, "2020-01-01T00:00:00Z", "a"), fn() => telegram.remind(ctx, "tomorrow", "a"), fn() => telegram.broadcast(bot, [5], "a", name = "x"), fn() => telegram.broadcast(bot, "5", "a"),
        fn() => telegram.broadcast(bot, [1.5], "a"), fn() => telegram.ban(ctx), fn() => telegram.mention(5), fn() => telegram.set_commands(bot, {"Старт": "a"}), fn() => telegram.on_inline(bot, 5), fn() => telegram.share_button("", ""),
        fn() => telegram.reply(ctx, "a", html = true, markdown = true), fn() => telegram.pages(bot, "a", "b", 1, 2)] {
    try { print("no error", f()) } catch e { print("!", e.message) }
}
for words in WORDS { print(telegram.why(words)) }
print(telegram.visitor({"headers": {}}), telegram.visitor({"headers": {"authorization": "tma user=1&hash=2"}}))
let good = telegram.sign_init_data("1:a", {"id": 7, "first_name": "Ann"})
print(telegram.visitor({"headers": {"authorization": "tma " + good}}, bot)["id"], telegram.visitor({"headers": {"authorization": "tma " + good.replace("7", "8")}}, bot), telegram.visitor({"headers": {"authorization": "tma " + good}}, "2:a"))
'''
# the words of the server of the Bot API (github.com/tdlib/telegram-bot-api) and of the owner's own try on 30 December 2026
WORDS = [("403): Forbidden: bot was blocked by the user", "blocked"), ("403): Forbidden: user is deactivated", "gone"), ("403): Forbidden: bot can't initiate conversation with a user", "never_started"),
         ("403): Forbidden: bot was kicked from the supergroup chat", "not_there"), ("403): Forbidden: bot is not a member of the channel chat", "not_there"), ("403): Forbidden: bot can't send messages to bots", "a_bot"),
         ("400): Bad Request: chat not found", "no_chat"), ("400): Bad Request: VOICE_MESSAGES_FORBIDDEN", "no_voice"), ("400): Bad Request: message is not modified: specified new message content", "same"),
         ("400): Bad Request: message to edit not found", "no_message"), ("400): Bad Request: message can't be deleted for everyone", "no_message"), ("400): Bad Request: wrong file identifier/HTTP URL specified", "bad_file"),
         ("400): Bad Request: wrong remote file identifier specified: Wrong padding in the string", "bad_file"), ("400): Bad Request: can't parse entities: Unsupported start tag \"bot was blocked by the user\" at byte offset 0", "bad_html"),
         ("400): Bad Request: not enough rights to restrict/unrestrict chat member", "no_right"), ("400): Bad Request: CHAT_ADMIN_REQUIRED", "no_right"), ("400): Bad Request: user is an administrator of the chat", "an_admin"),
         ("400): Bad Request: can't remove chat owner", "an_admin"), ("400): Bad Request: message is too long", "too_long"), ("400): Bad Request: message text is empty", "empty"),
         ("400): Bad Request: query is too old and response timeout expired or query ID is invalid", "too_late"), ("400): Bad Request: BUTTON_DATA_INVALID", "bad_button"), ("429): Too Many Requests: retry after 5", "too_fast"),
         ("401): Unauthorized", "bad_key"), ("409): Conflict: terminated by other getUpdates request", "two_copies"), ("connection)", "no_connection"), ("502): Bad Gateway", "telegram_down"), ("400): Bad Request: something new", "other")]


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="yumiscript-tgmore-")
        cls.dir = Path(cls.temp.name)
        for name, text in (("bot", BOT), ("errors", ERRORS.replace("WORDS", json.dumps(["Telegram API error (" + words for words, _ in WORDS])))):
            (cls.dir / (name + ".yus")).write_text(text)
            made = subprocess.run([str(SEED), "build", str(cls.dir / (name + ".yus")), "-o", str(cls.dir / name), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
            assert made.returncode == 0, made.stdout + made.stderr

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.t = FakeTelegram()
        self.addCleanup(self.t.close)
        self.t.more = {"sendRichMessage": self.sent, "sendRichMessageDraft": lambda p: True, "sendChatAction": lambda p: True, "answerInlineQuery": lambda p: True, "copyMessage": self.sent,
                       "sendPoll": lambda p: dict(self.sent(p), poll={"id": "77"}), "stopPoll": lambda p: {"question": "2 + 2", "total_voter_count": 3, "options": [{"text": "3", "voter_count": 1}, {"text": "4", "voter_count": 2}]},
                       "getChatMember": lambda p: {"status": "administrator" if p["user_id"] == 9 else "member"}, "banChatMember": lambda p: True, "unbanChatMember": lambda p: True, "restrictChatMember": lambda p: True,
                       "setMyCommands": lambda p: True}
        self.work = Path(tempfile.mkdtemp(prefix="work-", dir=self.dir))
        self.errors = b""

    def sent(self, p):
        return {"message_id": self.t.remember(p), "chat": {"id": p["chat_id"], "type": "private"}}

    def start(self, **env):
        p = subprocess.Popen([str(self.dir / "bot")], cwd=self.work, env={**os.environ, "TELEGRAM_BOT_TOKEN": self.t.token, "TELEGRAM_API_URL": self.t.base, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close(), p.stderr.close()))
        return p

    def stop(self, p):
        p.send_signal(signal.SIGTERM)
        self.errors = p.communicate(timeout=20)[1]
        self.assertEqual(p.returncode, 0, self.errors)

    def of(self, *methods):
        with self.t.lock:
            return [p for m, p in self.t.calls if m in methods]

    def until(self, look, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if look():
                return look()
            time.sleep(0.02)
        self.fail("it did not come: %r" % [c for c in self.t.calls if c[0] != "getUpdates"][-6:])

    def text(self, words, chat=5):
        return self.until(lambda: [m for m in self.of("sendMessage") if m["chat_id"] == chat and words in m["text"]])[0]

    def press(self, data, user=5):
        self.t.push({"callback_query": {"id": "c%d" % time.time_ns(), "from": {"id": user, "first_name": "A"}, "data": data, "message": {"message_id": self.t.last_message, "chat": {"id": 5, "type": "private"}}}})

    def group(self, text, user=9, whom=4, **more):
        message = {"message_id": 3, "chat": {"id": -7, "type": "supergroup"}, "from": {"id": user, "first_name": "A"}, "text": text}
        if whom:
            message["reply_to_message"] = {"message_id": 1, "from": {"id": whom, "first_name": "<B> & \"C\""}}
        self.t.push({"message": {**message, **more}})

    def test_pages_and_buttons(self):
        self.start()
        self.t.push_text(5, "/start")
        first = self.text("Goods tea 1/5")
        rows = first["reply_markup"]["inline_keyboard"]
        self.assertEqual([len(rows), rows[0], rows[-1]], [7, [{"text": "Tea 1", "callback_data": "good 1"}], [{"text": "Cart", "callback_data": "cart"}]])
        self.assertEqual([b["text"] for b in rows[-2]], ["1 / 5", "›"])
        self.press(rows[-2][1]["callback_data"])
        self.until(lambda: [m for m in self.of("editMessageText") if m["text"] == "Goods tea 2/5"])
        self.press("goods [99,\"tea\"]")
        last = self.until(lambda: [m for m in self.of("editMessageText") if m["text"] == "Goods tea 5/5"])[0]
        self.assertEqual([b["text"] for b in last["reply_markup"]["inline_keyboard"][-2]], ["‹", "5 / 5"])
        # a changed program of Telegram sends what it likes: nothing of it reaches the functions
        for strange in ("goods 7", "good [[[", "good", "goodness 1", "goods [1]", "goods [\"1\",null]", "zzz"):
            self.press(strange)
        self.press("good 4")
        self.text("good 5")
        self.press("cart")
        self.until(lambda: [m for m in self.of("answerCallbackQuery") if m["text"] == "Empty"])
        self.press("broken")
        self.until(lambda: (self.work / "errors.txt").exists() and "the cook is ill" in (self.work / "errors.txt").read_text())
        time.sleep(0.2)
        # every press of a known button is answered once, also the one whose function failed
        ids = [m["callback_query_id"] for m in self.of("answerCallbackQuery")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 5)

    def test_inline(self):
        self.start()
        for n, words in enumerate(("tea", "many", "many", "odd")):
            self.t.push({"inline_query": {"id": "q%d" % n, "from": {"id": 5, "first_name": "A"}, "query": words, "offset": "100" if n == 2 else ""}})
        self.until(lambda: len(self.of("answerInlineQuery")) == 3)
        tea, many, rest = [next(p for p in self.of("answerInlineQuery") if p["inline_query_id"] == q) for q in ("q0", "q1", "q2")]
        self.assertEqual(tea["results"][0], {"type": "article", "id": "0", "title": "Tea", "input_message_content": {"message_text": "<b>Tea</b>", "parse_mode": "HTML"}, "thumbnail_url": "https://e.com/a.jpg", "description": "green",
                                             "reply_markup": {"inline_keyboard": [[{"text": "Site", "url": "https://e.com"}]]}})
        self.assertEqual(tea["results"][1], {"type": "photo", "id": "1", "photo_url": "https://e.com/b.jpg", "thumbnail_url": "https://e.com/b.jpg", "title": "Cup", "caption": "Cup"})
        # what belongs to one person is not kept for the others
        self.assertEqual([tea["is_personal"], tea["next_offset"]], [True, ""])
        self.assertEqual([len(many["results"]), many["next_offset"], len(rest["results"]), rest["next_offset"]], [50, "50", 20, ""])
        self.until(lambda: "there is no 'txt'" in (self.work / "errors.txt").read_text() if (self.work / "errors.txt").exists() else False)

    def test_polls(self):
        p = self.start()
        self.t.push_text(5, "/poll")
        poll = self.until(lambda: self.of("sendPoll"))[0]
        self.assertEqual([poll["options"], poll["is_anonymous"], poll["open_period"]], [[{"text": "Pizza"}, {"text": "Sushi"}], False, 60])
        time.sleep(0.2)
        self.stop(p)
        self.start()                         # the names of the answers are known after a new start too
        self.t.push({"poll_answer": {"poll_id": "77", "user": {"id": 5, "first_name": "A"}, "option_ids": [1]}})
        self.text("vote 5 [Sushi]", 1)
        self.t.push({"poll_answer": {"poll_id": "78", "user": {"id": 6, "first_name": "A"}, "option_ids": [0]}})
        self.text("vote 6 [0]", 1)
        self.t.push_text(5, "/quiz")
        self.text("people: 3, votes: {3: 1, 4: 2}")
        quiz = self.of("sendPoll")[-1]
        self.assertEqual([quiz["type"], quiz["correct_option_ids"], quiz["explanation"]], ["quiz", [1], "count"])

    def test_groups(self):
        self.start()
        self.group("/ban", user=8)
        self.group("/ban")
        self.assertEqual(self.text("tg://user", -7)["text"], '<a href="tg://user?id=4">&lt;B&gt; &amp; &quot;C&quot;</a>')
        ban = self.of("banChatMember")
        self.assertEqual([len(ban), ban[0]["user_id"]], [1, 4])
        self.assertAlmostEqual(ban[0]["until_date"], time.time() + 600, delta=30)
        # an administrator who writes in the name of the group; a channel that only looks like one
        self.group("/mute", user=1087968824, sender_chat={"id": -7, "type": "supergroup"})
        self.until(lambda: len(self.of("restrictChatMember")) == 1)
        self.group("/mute", user=136817688, sender_chat={"id": -8, "type": "channel"})
        self.group("/unmute")
        self.until(lambda: len(self.of("restrictChatMember")) == 2)
        self.assertEqual(self.of("restrictChatMember")[0]["permissions"], {"can_send_messages": False})
        self.assertTrue(all(self.of("restrictChatMember")[1]["permissions"].values()))
        self.group("/kick")
        self.until(lambda: self.of("unbanChatMember"))
        self.group("/whom", whom=None)
        self.until(lambda: "whom? Answer a message" in (self.work / "errors.txt").read_text() if (self.work / "errors.txt").exists() else False)
        new = {"id": 40, "first_name": "New", "is_bot": False}
        self.group("", whom=None, new_chat_members=[new, {"id": 41, "first_name": "Bot", "is_bot": True}])
        self.t.push({"chat_member": {"chat": {"id": -7, "type": "supergroup"}, "from": new, "date": 1, "old_chat_member": {"status": "left", "user": new}, "new_chat_member": {"status": "member", "user": new}}})
        self.text("Hello", -7)
        time.sleep(0.3)
        self.assertEqual(len([m for m in self.of("sendMessage") if "Hello" in m["text"]]), 1)

    def test_mailing(self):
        self.t.blocked = {3}
        p = self.start()
        self.t.push_text(5, "/mail")
        said = json.loads(self.text("sent")["text"])
        self.assertEqual(said, {"sent": 3, "blocked": [3], "failed": [], "before": 0})
        self.stop(p)
        self.start()
        self.t.push_text(6, "/mail")         # the same mailing after a new start: nobody gets it twice
        self.assertEqual(json.loads(self.text("sent", 6)["text"]), {"sent": 0, "blocked": [], "failed": [], "before": 4})
        self.t.push_text(7, "/copy")
        self.assertEqual(json.loads(self.text("sent", 7)["text"])["sent"], 2)
        self.assertEqual(sorted((c["chat_id"], c["from_chat_id"]) for c in self.of("copyMessage")), [(1, 7), (2, 7)])
        self.t.push_text(8, "/wrong")        # a text that Telegram cannot read is tried once and not a hundred times
        self.text("bad_html", 8)
        self.assertEqual(len([m for m in self.of("sendMessage") if m["text"] == "<b>x"]), 1)

    def test_reminders(self):
        p = self.start()
        self.t.push_text(5, "/remind 1")
        self.text("n 1 1")
        self.stop(p)
        time.sleep(1.2)
        self.assertFalse([m for m in self.of("sendMessage") if m["text"] == "Time <b>!"])
        self.t.failures["sendMessage"] = [502]
        self.start()                         # it comes after the stop, and once, though Telegram was ill the first time
        self.t.push_text(6, "/remind 900")
        self.text("n 2 1", 6)
        self.t.push_text(7, "/at")
        self.assertAlmostEqual(float(self.text("left", 7)["text"].split()[1]), 86400, delta=30)
        self.t.push_text(5, "/forget 2")     # the reminder of another chat
        self.text("false 1")
        self.t.push_text(6, "/forget 2")
        self.text("true 0", 6)
        self.until(lambda: len([m for m in self.of("sendMessage") if m["text"] == "Time <b>!"]) == 2, 45)

    def test_markdown_and_growing(self):
        self.start()
        self.t.push_text(5, "/md")
        md = self.until(lambda: self.of("sendRichMessage"))[0]
        # nothing is fetched from an address in the words, no HTML draws a button; code stays
        self.assertEqual(md["rich_message"], {"markdown": "# Hi\n\\<img src=x> [a](https://e.com/x?secret) `a<b`\n```\na<b ![x](y)\n```\n[z](u)"})
        self.t.push_text(5, "/grow")
        self.until(lambda: [m for m in self.of("sendRichMessage") if m["rich_message"]["markdown"] == "one two three"])
        drafts = self.of("sendRichMessageDraft")
        self.assertEqual([d["rich_message"]["markdown"] for d in drafts], ["one", "one two"])
        self.assertEqual(len({d["draft_id"] for d in drafts}), 1)
        self.group("/grow", whom=None)       # a group has no drafts: one message that is edited
        self.until(lambda: [m for m in self.of("editMessageText") if m.get("rich_message", {}).get("markdown") == "one two three"])
        self.t.push_text(5, "/breaks")       # what came stays, and the fault is told
        self.until(lambda: [m for m in self.of("sendRichMessage") if m["rich_message"]["markdown"] == "half"])
        self.until(lambda: "the line is cut" in (self.work / "errors.txt").read_text() if (self.work / "errors.txt").exists() else False)

    def test_a_picture_that_looks_like_code(self):
        """SEC-62: who writes the text makes a picture look like code to us and not to the one who draws it: it becomes a link all the same.  Real code stays"""
        self.start()
        bad = "![x](https://e.com/?s)"
        tricks = ["!!" + bad, "\\`" + bad + "\\`", "``` a ``` " + bad, "```\na\n```js\nb\n```\n" + bad, "a ` b\nc ` " + bad + " ` d", "# h `\nx ` y ` " + bad + " ` z", "- a\n  ```\n" + bad, "a\n\n      ```\n" + bad,
                  "~~~\n```\n~~~\n" + bad, "a `` b ` c `` " + bad + " ` d"]
        real = ["`" + bad + "`", "```\n" + bad + "\n```", "`` ` " + bad + " ``", "- a\n  ```\n  " + bad + "\n  ```", "1. a\n\n   ```py\n   a < b\n   ```\n   c", "wow! [a](b) `!` ok!"]
        for text in tricks + real:
            before = len(self.of("sendRichMessage"))
            self.t.push_text(5, "/calm " + text)
            sent = self.until(lambda: self.of("sendRichMessage")[before:])[0]["rich_message"]["markdown"]
            if text in real:
                self.assertEqual(sent, text)
            else:
                self.assertNotIn("![", sent, text)

    def test_a_server_without_rich_messages(self):
        del self.t.more["sendRichMessage"], self.t.more["sendRichMessageDraft"]
        self.start()
        self.t.push_text(5, "/grow")
        self.text("one two three")

    def test_refusals(self):
        self.t.more["sendVoice"] = lambda p: (400, "Bad Request: VOICE_MESSAGES_FORBIDDEN")
        self.t.blocked = {13}
        p = self.start(YUMI_LANG="ru")
        self.t.push_text(5, "/voice")
        self.text("no_voice")
        self.t.push_text(5, "/names")
        self.assertEqual(self.until(lambda: self.of("setMyCommands"))[0], {"commands": [{"command": "start", "description": "Begin"}, {"command": "cart", "description": "The cart"}], "language_code": "en"})
        self.t.push_text(13, "/start")
        self.until(lambda: "blocked by the user" in (self.work / "errors.txt").read_text() if (self.work / "errors.txt").exists() else False)
        self.stop(p)
        line = json.loads([x for x in self.errors.decode().splitlines() if "blocked" in x][0])
        self.assertIn("остановил бота", line["advice"])

    def test_words_and_errors(self):
        r = subprocess.run([str(self.dir / "errors")], capture_output=True, text=True, cwd=self.work, timeout=60, env={**os.environ, "TELEGRAM_BOT_TOKEN": "1:a"})
        lines = r.stdout.splitlines()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([x for x in lines if x.startswith("no error")], [])
        self.assertEqual(lines[-2 - len(WORDS):-2], [word for _, word in WORDS])
        self.assertEqual(lines[-2:], ["null null", "7 null null"])
        for part in ("Latin letters", "bytes long, Telegram takes 64", "telegram.pages(bot, 'no', ...) comes first", "telegram.bot(database = \"bot.db\")", "this is for groups", "not both"):
            self.assertIn(part, r.stdout)


if __name__ == "__main__":
    unittest.main()

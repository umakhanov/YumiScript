"""The kit of the services (platform/services_kit): a person at a Terminal, Telegram, an AI service and Google, all of them imitators; and nothing of a key anywhere but in the memory of the
program.  What this does not show: that the real services answer the same, and a Mac.
With YUMI_MAC_ARCHIVE=yumiscript-VERSION-macos-arm64.tar.gz the kit is made of that archive too.
Run:  cd tests/platform && YUMIC=... python3 -m unittest -v test_services_kit"""
import hashlib
import http.server
import io
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "platform"), str(ROOT / "tests" / "apps")]
os.environ.setdefault("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
import appsupport as A  # noqa: E402
import make_services_kit as maker  # noqa: E402
import test_login as google  # noqa: E402
import test_stars as stars  # noqa: E402

AI_KEY, SECRET = "sk-FAKE-ai-key-0123456789abcdef", google.CLIENTS["client one"]
PERSON = {"id": 5551234567, "is_bot": False, "first_name": "Секретарёва", "username": "very_private_name", "language_code": "ru"}


class Ai(http.server.BaseHTTPRequestHandler):
    """/models/NAME and the streams of the three services, as they stand in their documents"""
    seen, allowed, wrong = [], None, False

    def log_message(self, *a): pass

    def answer(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def key_right(self):
        given = self.headers.get("Authorization", "").removeprefix("Bearer ") or self.headers.get("x-api-key") or self.headers.get("x-goog-api-key")
        return given == AI_KEY and not type(self).wrong

    def do_GET(self):
        name = self.path.split("/")[-1]
        if not self.key_right(): return self.answer(401, json.dumps({"error": {"message": "Incorrect API key provided: " + AI_KEY}}).encode())
        self.answer(200 if name in type(self).allowed else 404, b"{}")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append((self.path, body))
        if not self.key_right(): return self.answer(401, b'{"error": {"message": "no"}}')
        words = ["Небо ", "голубое ", "из-за рассеяния."] if "image" not in json.dumps(body) and "inlineData" not in json.dumps(body) else ["Красный ", "круг"]
        if "anthropic-version" in {k.lower() for k in self.headers.keys()}:
            events = [("message_start", {"message": {"id": "m", "role": "assistant", "content": [], "model": "x", "usage": {"input_tokens": 9, "output_tokens": 1}}}), ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}})]
            events += [("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": w}}) for w in words] + [("content_block_stop", {"index": 0}), ("message_delta", {"delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 9}}), ("message_stop", {})]
            text = "".join(f"event: {k}\ndata: {json.dumps({'type': k, **v})}\n\n" for k, v in events)
        elif "streamGenerateContent" in self.path:
            text = "".join("data: " + json.dumps({"candidates": [{"content": {"role": "model", "parts": [{"text": w}]}, "index": 0, **({"finishReason": "STOP"} if w == words[-1] else {})}]}) + "\r\n\r\n" for w in words)
        else:
            text = "".join("data: " + json.dumps({"id": "c", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {"content": w}, "finish_reason": None}]}) + "\n\n" for w in words)
            text += 'data: {"id": "c", "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n'
        self.answer(200, text.encode(), "text/event-stream")


class Telegram(stars.Telegram):
    """the imitator with a person in it, who does what the bot asks for"""
    def __init__(self, star="yes", does=("start", "press", "file", "star"), **more):
        super().__init__(**more)
        self.star, self.does, self.uploaded, self.stopped, self.said = star, does, [], False, 0
        self.pressed, self.blocked = {"qpress", "qstar yes", "qstar no"}, {123456}
        self.more.pop("editMessageText", None)
        self.more.pop("answerCallbackQuery", None)
        self.more.update({"sendVoice": self.spoke, "sendPoll": lambda p: {"message_id": self.remember(p)}, "stopPoll": self.end_poll, "sendDocument": self.single_document, "sendPhoto": self.took, "sendVideo": self.took,
                          "getFile": lambda p: {"file_id": p["file_id"], "file_path": "documents/a.bin", "file_size": 5}, "deleteWebhook": lambda p: True})
        self.files["documents/a.bin"] = b"\0\1own"
        threading.Thread(target=self.live, daemon=True).start()

    def took(self, p):
        self.uploaded.append(p["_files"])
        return {"message_id": 9, "chat": {"id": PERSON["id"]}}

    def single_document(self, p): return self.took(p)

    def spoke(self, p):
        assert p["_files"]["voice"][1][:4] == b"OggS"
        return {**self.took(p), "voice": {"file_id": "V"}}

    def end_poll(self, p):
        self.lock.release()                 # the imitator holds it while it asks us
        try: self.push({"poll": {"id": "1", "is_closed": True}})
        finally: self.lock.acquire()
        return {"id": "1"}

    def message(self, **more): self.push({"message": {"message_id": 7, "from": PERSON, "chat": {"id": PERSON["id"], "type": "private"}, "date": int(time.time()), **more}})

    def press(self, data): self.push({"callback_query": {"id": "q" + data, "from": PERSON, "data": data, "message": {"message_id": self.under(data), "chat": {"id": PERSON["id"], "type": "private"}, "date": 1, "text": "x"}}})

    def under(self, data):
        return [k[1] for k, m in self.messages.items() if data in json.dumps(m[1], ensure_ascii=False)][-1]

    def live(self):
        done = set()

        def once(name, seen, act):
            if (name in self.does or name == "again") and name not in done and seen:
                done.add(name)
                act()
        while not self.stopped:
            time.sleep(0.02)
            with self.lock:
                calls = list(self.calls)
            texts = [str(p.get("text", "")) for _, p in calls]
            once("start", any(m == "getUpdates" for m, _ in calls), lambda: (self.push({"message": {"message_id": 1, "from": {"id": 9, "is_bot": False, "first_name": "Group"}, "chat": {"id": -100, "type": "group"}, "date": 1, "text": "/start"}}), self.message(text="/start")))
            once("press", any("Нажмите кнопку" in t for t in texts), lambda: self.press("press"))
            once("again", "press" in self.does and any("ещё раз" in t for t in texts), lambda: self.press("press"))
            once("file", any("пришлите мне любой" in t for t in texts), lambda: self.message(document={"file_id": "F1", "file_name": "мой паспорт.pdf", "file_size": 5}))
            once("star", any("Заплатить и вернуть" in t for t in texts), lambda: self.press("star " + self.star))
            if any(m == "sendInvoice" for m, _ in calls) and "pay" not in done:
                done.add("pay")
                self.push({"pre_checkout_query": {"id": "p1", "from": PERSON, "currency": "XTR", "total_amount": 1, "invoice_payload": "yumiscript-kit"}})
            if "p1" in self.asked and "paid" not in done:
                done.add("paid")
                self.message(successful_payment={"currency": "XTR", "total_amount": 1, "invoice_payload": "yumiscript-kit", "telegram_payment_charge_id": "CHARGE-77", "provider_payment_charge_id": ""})


class Terminal:
    """the script in a real pseudo terminal; answers: [(what must be on the screen, what is typed then)].  Looks all the time where a key could be seen"""
    def __init__(self, kit, env, secrets, command):
        self.raw, self.screen, self.found, self.secrets, self.kit, self.watched = b"", "", set(), secrets, kit, set()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            signal.signal(signal.SIGINT, signal.SIG_DFL)      # a test run in the background inherits an ignored Ctrl+C, a Terminal does not
            os.execve("/bin/sh", command, env)

    def look(self):
        parent = {}
        for p in Path("/proc").iterdir():
            if p.name.isdigit():
                try: parent[int(p.name)] = int((p / "stat").read_text().rsplit(")", 1)[1].split()[1])
                except OSError: pass
        for one in parent:
            up = one
            while up in parent and up != self.pid: up = parent[up]
            if up != self.pid: continue
            for name in ("cmdline", "environ"):
                try: data = Path(f"/proc/{one}/{name}").read_bytes()
                except OSError: continue
                self.watched.add(data.split(b"\0")[0].decode("utf-8", "replace").split("/")[-1])
                for secret in self.secrets:
                    if secret.encode() in data: self.found.add((name, data[:80]))
        for f in self.kit.rglob("*"):
            try: data = f.read_bytes() if f.is_file() else b""
            except OSError: continue
            for secret in self.secrets:
                if secret.encode() in data: self.found.add(str(f))

    def go(self, answers, seconds=170, stop_at=None):
        end, answers, at = time.monotonic() + seconds, list(answers), 0
        while time.monotonic() < end:
            ready = select.select([self.fd], [], [], 0.05)[0]
            if ready:
                try: data = os.read(self.fd, 65536)
                except OSError: break
                if not data: break
                self.raw += data
                self.screen = self.raw.decode("utf-8", "replace").replace("\r", "")
                continue
            self.look()
            if stop_at and stop_at in self.screen and self.screen.endswith("> "):
                time.sleep(0.3)
                os.write(self.fd, b"\x03")
                stop_at = None
            # typed when the program waits, as a person does
            if answers and answers[0][0] in self.screen[at:] and "\n> " in self.screen[self.screen.index(answers[0][0], at):]:
                words, said = answers.pop(0)
                at = self.screen.index("\n> ", self.screen.index(words, at)) + 3
                os.write(self.fd, said.encode() + b"\n")
        else:
            os.killpg(os.getpgid(self.pid), signal.SIGKILL)
            raise AssertionError("it did not end\n" + self.screen[-1500:])
        self.code = os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])
        self.left = answers
        if os.environ.get("KIT_SHOW"): Path(os.environ["KIT_SHOW"]).write_text(self.screen)
        return self


class Kit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-services-")
        cls.addClassCleanup(held.cleanup)
        cls.kit = maker.make(held.name, None, "x86_64-linux")
        for name in ("yhp-tls", "yhp-sqlite", "yhp-sqlite-lib"):
            if (Path(A.helper_dir()) / name).exists(): shutil.copy(Path(A.helper_dir()) / name, cls.kit / "helpers" / name)
        cls.ai = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ai)
        cls.google = http.server.ThreadingHTTPServer(("127.0.0.1", 0), google.Service)
        for server in (cls.ai, cls.google):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cls.addClassCleanup(server.server_close)
            cls.addClassCleanup(server.shutdown)
        cls.browser = Path(held.name) / "browser"
        cls.browser.write_text("#!/bin/sh\necho \"$1\" >>'%s/opened'\ncase $1 in http://127*) '%s' -c 'import sys, urllib.request, http.cookiejar as c; o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(c.CookieJar())); o.open(sys.argv[1]).read()' \"$1\" >/dev/null 2>&1 </dev/null & ;; esac\n" % (held.name, sys.executable))
        cls.browser.chmod(0o755)

    def setUp(self):
        Ai.seen, Ai.allowed, Ai.wrong = [], ["gpt-6-luna", "claude-haiku-5-5", "gemini-3.1-flash-lite"], False
        S = google.Service
        S.keys, S.lie, S.codes, S.seen, S.person, S.ways, S.first, S.notes = [google.Key(1)], {}, {}, [], {}, [], True, []

    def telegram(self, **more):
        bot = Telegram(**more)
        self.addCleanup(bot.close)
        self.addCleanup(lambda: setattr(bot, "stopped", True))
        return bot

    def terminal(self, bot, wait="30", before=(), more={}):
        env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "TERM": "xterm", "KIT_MODEL": "1", "KIT_WAIT": wait, "KIT_TELEGRAM": bot.base, "KIT_AI": f"http://127.0.0.1:{self.ai.server_port}/v1",
               "KIT_GOOGLE": f"http://localhost:{self.google.server_port}", "KIT_OPEN": str(self.browser), "KIT_OPENSSL": shutil.which("openssl"), **more}
        return Terminal(self.kit, env, [bot.token, AI_KEY, SECRET], [*before, "sh", str(self.kit / "run.sh")])

    def clean(self, run, bot):
        """nothing of the keys, of the person and of what was said"""
        self.assertEqual(run.found, set())
        self.assertTrue(run.watched & {"services", "qemu-aarch64-static"}, run.watched)
        line = (self.kit / "services-result.txt").read_text()
        for word in (bot.token, bot.token.split(":")[1], bot.token.split(":")[0], AI_KEY, SECRET):
            self.assertNotIn(word, run.screen)
            self.assertNotIn(word, line)
        for word in (str(PERSON["id"]), PERSON["first_name"], PERSON["username"], "паспорт", "CHARGE", "fake_bot", "Небо", "client one", "127.0.0.1"):
            self.assertNotIn(word, line)
        self.assertEqual(line.count("\n"), 1)
        self.assertFalse((self.kit / "work").exists())
        for one in (bot.token, AI_KEY, SECRET):
            for f in self.kit.rglob("*"):
                if f.is_file(): self.assertNotIn(one.encode(), f.read_bytes(), f)
        return line

    def test_everything(self):
        for number, name in (("1", "OpenAI"), ("2", "Anthropic"), ("3", "Gemini")):
            with self.subTest(name): self.walk(number, name)

    def walk(self, number, name):
        bot = self.telegram()
        run = self.terminal(bot).go([("Ключ бота:", bot.token), ("Напишите номер", number), (f"Ключ {name}:", AI_KEY), ("меньше половины цента", "y"), ("одну картинку", "y"), ("Проверить вход через Google?", "y"), ("Client ID (он", "client one"), ("Client secret (он", SECRET)])
        line = self.clean(run, bot)
        self.assertEqual((run.code, run.left), (0, []), run.screen)
        self.assertRegex(line, r"^YUMISCRIPT SERVICES test, набор [0-9a-f]{12} \| Linux \| прошло 24, не прошло 0 \| Telegram: всё \| Stars: оплата и возврат \| ИИ: %s, вопрос и картинка \| Google: вход\n$" % name)
        self.assertEqual([p["telegram_payment_charge_id"] for p in bot.back], ["CHARGE-77"], "the star went back once")
        self.assertEqual(len(bot.asked), 1)
        self.assertTrue(any(b"\0\1own" == data for files in bot.uploaded for _, data in files.values()), "his file came back")
        self.assertEqual({p.get("chat_id") for m, p in bot.calls if m.startswith("send")} - {str(PERSON["id"]), PERSON["id"], 123456}, set(), "nobody else is answered; the bot writes to itself to be refused")
        self.assertTrue(all("200" in json.dumps(body) for _, body in Ai.seen))
        self.assertIn("Ответ:  Небо голубое из-за рассеяния.\n", run.screen)
        for words in re.split("\n", run.screen):
            if re.search("[A-Za-z]{3}", words) and not re.search("[А-Яа-я]|https?://|^> |^  [123]  ", words): self.fail("not in Russian: " + words)

    def test_without_a_yes_nothing_is_paid(self):
        bot = self.telegram(star="no")
        run = self.terminal(bot).go([("Ключ бота:", bot.token), ("Напишите номер", "1"), ("Ключ OpenAI:", AI_KEY), ("меньше половины цента", ""), ("Проверить вход через Google?", "")])
        line = self.clean(run, bot)
        self.assertIn("прошло 19, не прошло 0 | Telegram: всё | Stars: ссылка на счёт создана, оплаты не было | ИИ: OpenAI, только ключ | Google: пропущен", line)
        self.assertEqual(([m for m, _ in bot.calls if m in ("sendInvoice", "refundStarPayment")], Ai.seen), ([], []))

    def test_everything_is_skipped(self):
        bot = self.telegram()
        run = self.terminal(bot).go([("Ключ бота:", ""), ("Напишите номер", ""), ("Проверить вход через Google?", "")])
        self.assertIn("прошло 1, не прошло 0 | Telegram: пропущен | Stars: нет | ИИ: пропущен | Google: пропущен", self.clean(run, bot))

    def test_wrong_keys_and_a_silent_person(self):
        bot = self.telegram(does=("start",))
        Ai.wrong = True
        run = self.terminal(bot, "3").go([("Ключ бота:", "123456:wrong-key-typed"), ("Ключ бота:", bot.token), ("Напишите номер", "2"), ("Ключ Anthropic:", AI_KEY), ("Проверить вход через Google?", "")])
        line = self.clean(run, bot)
        self.assertNotIn("wrong-key-typed", run.screen + line)
        self.assertIn("Такой ключ не подошёл", run.screen)
        self.assertIn("кнопка (не дождался ответа в Telegram)", line)
        self.assertIn("альбом (до этого не дошло)", line)
        self.assertIn("ключ ИИ принят (ответ 401)", line)
        self.assertIn("Telegram: не всё", line)

    def test_a_star_that_does_not_come_back_at_once(self):
        bot = self.telegram()
        bot.failures["refundStarPayment"] = [500, 429]
        run = self.terminal(bot).go([("Ключ бота:", bot.token), ("Напишите номер", ""), ("Проверить вход через Google?", "")])
        self.assertIn("Stars: оплата и возврат", self.clean(run, bot))
        bot = self.telegram()
        bot.failures["refundStarPayment"] = [500] * 40
        run = self.terminal(bot).go([("Ключ бота:", bot.token), ("Напишите номер", ""), ("Проверить вход через Google?", "")])
        self.assertIn("Stars: оплата прошла, возврат нет", self.clean(run, bot))
        self.assertIn("запустите набор ещё раз с тем же ботом", run.screen)
        # the second run: Telegram names the payment in its list, and the star goes back though he now says no
        bot.failures["refundStarPayment"] = []
        bot.star_list = [{"id": "CHARGE-77", "amount": 1, "date": int(time.time()), "source": {"type": "user", "transaction_type": "invoice_payment", "user": PERSON, "invoice_payload": "yumiscript-kit"}}]
        bot.star, bot.calls = "no", []
        threading.Thread(target=bot.live, daemon=True).start()
        run = self.terminal(bot).go([("Ключ бота:", bot.token), ("Напишите номер", ""), ("Проверить вход через Google?", "")])
        self.clean(run, bot)
        self.assertEqual([p["telegram_payment_charge_id"] for p in bot.back], ["CHARGE-77"])

    def test_ctrl_c_while_a_key_is_typed(self):
        bot = self.telegram()
        run = self.terminal(bot).go([], stop_at="Ключ бота:")
        self.assertEqual((run.code, run.found), (130, set()), run.screen)
        self.assertIn("Проверка остановлена. Ключи нигде не остались.", run.screen)
        self.assertFalse((self.kit / "work").exists())

    def test_a_mac_whose_openssl_does_not_start(self):
        bot = self.telegram()
        run = self.terminal(bot, more={"KIT_OPENSSL": "/bin/false"}).go([])
        self.assertEqual((run.code, bot.calls), (1, []), "nothing was asked for")
        self.assertIn("openssl не запустился", run.screen)
        self.assertNotIn("Ключ бота", run.screen)

    def test_only_the_files_of_the_archive_and_of_our_list(self):
        def archive(folder, change=None, leave=""):
            files = {name: b"x" + name.encode() for name in maker.HELPERS}
            files["SHA256SUMS"] = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in files.items()).encode()
            if change: files[change] += b"!"
            files.pop(leave, None)
            place = Path(folder) / "yumiscript-9-macos-arm64.tar.gz"
            with tarfile.open(place, "w:gz") as t:
                for name, data in files.items():
                    one = tarfile.TarInfo("yumiscript-9/helpers/" + name)
                    one.size = len(data)
                    t.addfile(one, io.BytesIO(data))
            return place
        with tempfile.TemporaryDirectory() as d:
            for more, why in (({"leave": "openssl"}, "has no helpers/openssl"), ({"change": "yhp-tls"}, "in the list of the archive"), ({"leave": "SHA256SUMS"}, "in the list of the archive"), ({}, "in kits/openssl/SHA256SUMS")):
                with self.assertRaises(SystemExit) as told: maker.helpers(archive(d, **more))
                self.assertIn(why, str(told.exception))

    @unittest.skipUnless(os.environ.get("YUMI_MAC_ARCHIVE"), "YUMI_MAC_ARCHIVE names no archive: NOT MEASURED")
    def test_the_kit_of_a_real_archive(self):
        with tempfile.TemporaryDirectory() as d:
            done = subprocess.run([sys.executable, str(ROOT / "platform/make_services_kit.py"), d, "--archive", os.environ["YUMI_MAC_ARCHIVE"]], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            with zipfile.ZipFile(Path(d) / "yumiscript-services-kit.zip") as z:
                rights = {i.filename.split("/", 1)[1]: i.external_attr >> 16 & 0o777 for i in z.infolist()}
            self.assertEqual({n for n, r in rights.items() if r == 0o755}, {"run.sh", "bin/services", "helpers/openssl", "helpers/yhp-tls", "helpers/yhp-sqlite", "helpers/yhp-sqlite-lib"})
            self.assertEqual({n for n, r in rights.items() if r == 0o644}, {"KIT_ID", "OWNER_RU.md", "film.mp4", "voice.ogg", "services.yus", "helpers/cacert.pem", "helpers/openssl-LICENSE.txt"})

    def test_the_script(self):
        text = (ROOT / "platform/services_kit/run.sh").read_text()
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for word in ("sudo", "xcode-select", "python", "curl", "spctl", "csrutil"): self.assertNotRegex(code, r"\b%s\b" % word)
        for shell in (["sh", "-n"], ["bash", "--posix", "-n"]): self.assertEqual(subprocess.run([*shell, str(ROOT / "platform/services_kit/run.sh")], capture_output=True).returncode, 0)
        done = subprocess.run(["sh", str(ROOT / "platform/services_kit/run.sh")], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual((done.returncode, "только на Mac" in done.stdout), (2, True))


class Model(Kit):
    """the program for a Mac under the model of macOS (tests/platform/programs/machorun.c, with qemu): the same walk once.  Not a Mac"""
    test_wrong_keys_and_a_silent_person = test_a_star_that_does_not_come_back_at_once = test_everything_is_skipped = test_without_a_yes_nothing_is_paid = test_ctrl_c_while_a_key_is_typed = test_the_script = None
    test_a_mac_whose_openssl_does_not_start = test_only_the_files_of_the_archive_and_of_our_list = test_the_kit_of_a_real_archive = None

    @classmethod
    def setUpClass(cls):
        import test_macos_target as mac
        if not (Path(os.environ.get("YUMI_PLATFORM_TOOLS", "/none")) / "bin/qemu-aarch64-static").exists() or not shutil.which("clang"):
            raise unittest.SkipTest("no qemu-aarch64 or clang: NOT MEASURED")
        super().setUpClass()
        cls.machorun = str(mac.model())
        # the helpers of a Mac too: all of the kit runs under the model
        for source, name in (("yhp_tls", "yhp-tls"), ("yhp_sqlite", "yhp-sqlite"), ("yhp_sqlite_lib", "yhp-sqlite-lib")):
            maker.sh([os.environ["YUMIC"], "build", ROOT / f"selfhost/helpers/{source}.yus", "-o", cls.kit / "helpers" / name, "--profile=v3", "--target=aarch64-macos"])
        maker.sh([os.environ["YUMIC"], "build", ROOT / "platform/services_kit/services.yus", "-o", cls.kit / "bin/services", "--profile=v3", "--target=aarch64-macos"])

    def terminal(self, bot, wait="40"):
        return super().terminal(bot, wait, before=["sh", str(ROOT / "platform/with_macho_model.sh")], more={"MACHORUN": self.machorun, "YUMI_PLATFORM_TOOLS": os.environ["YUMI_PLATFORM_TOOLS"]})

    def test_everything(self): self.walk("1", "OpenAI")


if __name__ == "__main__":
    unittest.main()

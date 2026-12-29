"""docs/history/TUTORIAL_BOT_ECOSYSTEM_RU.md: the programs of the tutorial (blocks `yumiscript file=NAME fragment`, which tests/docs only parses) are extracted, built NATIVELY with the compiler of this tree and run
against local clients: the echo bot over its webhook, the SQLite counter bot (answers survive a restart), the Mini App check (initData signed by this file), the password record tool.
Run: python3 -m unittest discover -s tests/apps -p test_tutorial.py -v   (the counter bot needs the SQLite helper: SKIP with a reason without gcc/go)"""
import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

import appsupport as A

sys.path.insert(0, str(A.ROOT / "tests" / "docs"))
import doc_blocks  # noqa: E402

PAGE = "docs/history/TUTORIAL_BOT_ECOSYSTEM_RU.md"


def post(base, path, body, headers=None):
    req = urllib.request.Request(base + path, data=body, headers=headers or {}, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=30)
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def update(uid, chat, text):
    return json.dumps({"update_id": uid, "message": {"message_id": 1, "chat": {"id": chat, "type": "private"}, "text": text}}).encode()


class Tutorial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="tutorial_"))
        os.symlink(A.ROOT / "ecosystem", cls.work / "ecosystem")
        cls.sources = {}
        for b in doc_blocks.blocks(Path(PAGE)):
            if b.is_yumiscript and b.file:
                (cls.work / b.file).write_text(b.text, encoding="utf-8")
                cls.sources[b.file] = b
        cls.elves = {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, True)

    def elf(self, name):
        if name not in self.elves:
            out = self.work / (name + ".elf")
            r = subprocess.run(A.compiler_command(self.work / name, out), capture_output=True, text=True, cwd=self.work, timeout=300)
            self.assertEqual(r.returncode, 0, "compiling %s: %s%s" % (name, r.stdout[-1500:], r.stderr[-1500:]))
            self.elves[name] = out
        return self.elves[name]

    def test_the_page_has_exactly_the_programs_these_tests_know(self):
        self.assertEqual(sorted(self.sources), ["counter_bot.yus", "echo_bot.yus", "make_record.yus", "miniapp_check.yus"])

    def test_echo_bot(self):
        with A.Server(self.elf("echo_bot.yus"), ["0", "my-secret"]) as s:
            h = {"X-Telegram-Bot-Api-Secret-Token": "my-secret", "Content-Type": "application/json"}
            self.assertEqual(post(s.base, "/webhook", update(1, 42, "привет"), h), (200, {"method": "sendMessage", "chat_id": 42, "text": "привет"}))
            self.assertEqual(post(s.base, "/webhook", update(2, 42, "/start"), h)[1]["text"], "Привет! Напиши что угодно, я повторю.")
            self.assertEqual(post(s.base, "/webhook", update(3, 42, "/ping"), h)[1]["text"], "pong")
            self.assertEqual(post(s.base, "/webhook", update(4, 42, ""), h)[1]["text"], "(пусто)")
            no_text = json.dumps({"update_id": 5, "message": {"chat": {"id": 42}, "sticker": {}}}).encode()
            self.assertEqual(post(s.base, "/webhook", no_text, h)[1]["text"], "Я понимаю только текст.")
            self.assertEqual(post(s.base, "/webhook", json.dumps({"update_id": 6}).encode(), h), (200, {}))
            self.assertEqual(post(s.base, "/webhook", b"not json", h)[0], 400)
            self.assertEqual(post(s.base, "/webhook", update(7, 1, "x"), {"X-Telegram-Bot-Api-Secret-Token": "wrong"})[0], 401)
            self.assertEqual(post(s.base, "/webhook", update(8, 1, "x"))[0], 401)
            self.assertEqual(urllib.request.urlopen(s.base + "/health", timeout=10).status, 200)
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(s.base + "/webhook", timeout=10)
            self.assertEqual(e.exception.code, 405)
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(s.base + "/other", timeout=10)
            self.assertEqual(e.exception.code, 404)

    def test_echo_bot_without_a_secret_accepts_everything(self):
        with A.Server(self.elf("echo_bot.yus"), ["0"]) as s:
            self.assertEqual(post(s.base, "/webhook", update(1, 5, "hi"))[1]["text"], "hi")

    def test_counter_bot_counts_in_sqlite_and_remembers_after_a_restart(self):
        helpers = A.helper_dir()
        db = self.work / "counter.db"
        env = {"YUMI_HELPER_DIR": str(helpers)}
        with A.Server(self.elf("counter_bot.yus"), ["0", db], env=env) as s:
            self.assertEqual(post(s.base, "/webhook", update(1, 7, "a"))[1]["text"], "Это ваше сообщение номер 1")
            self.assertEqual(post(s.base, "/webhook", update(2, 7, "b"))[1]["text"], "Это ваше сообщение номер 2")
            self.assertEqual(post(s.base, "/webhook", update(3, 8, "c"))[1]["text"], "Это ваше сообщение номер 1")
            self.assertEqual(post(s.base, "/webhook", b"{broken")[0], 400)
            self.assertEqual(post(s.base, "/webhook", json.dumps({"update_id": 9}).encode()), (200, {}))
            self.assertEqual(urllib.request.urlopen(s.base + "/health", timeout=10).status, 200)
        with A.Server(self.elf("counter_bot.yus"), ["0", db], env=env) as s:
            self.assertEqual(post(s.base, "/webhook", update(4, 7, "d"))[1]["text"], "Это ваше сообщение номер 3")
        con = sqlite3.connect(str(db))
        try:
            self.assertEqual(con.execute("select id, n from chats order by id").fetchall(), [(7, 3), (8, 1)])
        finally:
            con.close()

    def test_counter_bot_sql_injection_through_text_is_just_text(self):
        helpers = A.helper_dir()
        db = self.work / "inj.db"
        with A.Server(self.elf("counter_bot.yus"), ["0", db], env={"YUMI_HELPER_DIR": str(helpers)}) as s:
            self.assertEqual(post(s.base, "/webhook", update(1, 1, "'); drop table chats; --"))[1]["text"], "Это ваше сообщение номер 1")
            self.assertEqual(post(s.base, "/webhook", update(2, 1, "x"))[1]["text"], "Это ваше сообщение номер 2")

    def init_data(self, token, user, auth_date):
        f = {"auth_date": str(auth_date), "query_id": "AAH", "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False)}
        dcs = "\n".join("%s=%s" % (k, f[k]) for k in sorted(f))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        f["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
        return "&".join("%s=%s" % (urllib.parse.quote(k, safe=""), urllib.parse.quote(v, safe="")) for k, v in f.items())

    def run_check(self, init, token, now):
        r = subprocess.run([str(self.elf("miniapp_check.yus")), init, token, str(now)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()

    def test_miniapp_check(self):
        now = int(time.time())
        token = "123456:TUTORIAL-TOKEN"
        good = self.init_data(token, {"id": 777, "first_name": "Аня"}, now)
        self.assertEqual(self.run_check(good, token, now), "ok 777")
        self.assertIn("hash mismatch", self.run_check(good, "123456:OTHER-TOKEN", now))
        self.assertIn("hash mismatch", self.run_check(good.replace("777", "778"), token, now))
        old = self.init_data(token, {"id": 777, "first_name": "x"}, now - 3 * 86400)
        self.assertTrue(self.run_check(old, token, now).startswith("отказ:"))
        self.assertTrue(self.run_check("garbage", token, now).startswith("отказ:"))

    def test_make_record(self):
        r = subprocess.run([str(self.elf("make_record.yus")), "пароль", "321"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        algo, n, salt, h = r.stdout.strip().split("$")
        self.assertEqual((algo, n, len(salt)), ("pbkdf2-sha256", "321", 32))
        self.assertEqual(h, hashlib.pbkdf2_hmac("sha256", "пароль".encode(), bytes.fromhex(salt), 321).hex())


if __name__ == "__main__":
    unittest.main()

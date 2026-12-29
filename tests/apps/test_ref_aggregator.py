"""examples/reference_apps/aggregator ("Pleiada"): several models in one window, credits, payments, pictures and films, the site and the bot with one database.

Every test begins with an empty database.  The AI services are the imitator that belongs to the example (demo/services.yus), Telegram is tests/apps/fake_telegram.py: neither is
the real thing, and no money and no key is involved.
Run:  cd tests/apps && python3 -m unittest -v test_ref_aggregator      (YUMI_TEST_CHROME names a Chromium; without it the walk of the robot is a skip)"""
import hashlib
import hmac
import http.cookiejar
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import appsupport as A
from fake_telegram import FakeTelegram
from refapps import App, free_port

HERE = A.ROOT / "examples/reference_apps/aggregator"
SRC = "examples/reference_apps/aggregator/"
KEY, PAY = "fake-key-0123456789", "not-a-real-pay-key"
PASSWORD = "a long password"


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


class Person:
    """a browser without a screen: cookies, forms, no JavaScript"""
    def __init__(self, base):
        self.base = base
        self.open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), Stay()).open

    def ask(self, path, form=None, data=None, headers=None):
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
        try:
            r = self.open(urllib.request.Request(self.base + path, data=data, headers=headers or {}), timeout=60)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            return r.status, r.headers.get("Location", ""), r.read()

    def join(self, email):
        assert self.ask("/join", {"name": "Ann", "email": email, "password": PASSWORD})[:2] == (303, "/chat") or self.ask("/chat")[0] == 200, email
        return self

    def say(self, text, chat=0, model="swift", key=None):
        return self.ask("/say", {"chat": chat, "model": model, "body": text, "key": key or os.urandom(8).hex()})


class Pleiada(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="pleiada_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.demo = self.program("demo/services.yus", IMITATOR_PORT=str(free_port()), IMITATOR_PACE="0.01", IMITATOR_FILM="2", DEMO_ROOT=str(HERE / "demo"))
        self.port = free_port()
        self.site = self.begin()

    def program(self, source, ready="url", **env):
        app = App(A.build(SRC + source), env={"HOME": str(self.dir), **env}, cwd=self.dir, ready=ready)
        self.addCleanup(app.stop)
        return app

    def begin(self, **more):
        return self.program("src/main.yus", YUMI_PORT=str(self.port), DATA_DIR=str(self.dir / "data"), APP_ROOT=str(HERE), TEST_DESK="1", PAY_KEY=PAY, AI_URL=self.demo.base + "/v1", AI_KEY=KEY, **more)

    def sql(self, text, *values):
        db = sqlite3.connect(self.dir / "data/pleiada.sqlite", timeout=30)
        try:
            with db:
                return db.execute(text, values).fetchall()
        finally:
            db.close()

    def credits(self, email="ann@example.com"):
        n, = self.sql("SELECT credits FROM users WHERE email=?", email)[0]
        self.assertEqual(n, self.sql("SELECT SUM(delta) FROM ledger WHERE user_id=(SELECT id FROM users WHERE email=?)", email)[0][0], "the account and its ledger say different things")
        return n

    def until(self, what, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            got = what()
            if got:
                return got
            time.sleep(0.05)
        self.fail("it did not happen in %s s\n%s" % (seconds, self.site.log()[-1500:] + "".join(x.read_text()[-1500:] for x in self.dir.glob("*.log"))))

    def quiet(self):
        self.until(lambda: self.sql("SELECT COUNT(*) FROM messages WHERE state='wait'") == [(0,)] and self.sql("SELECT COUNT(*) FROM jobs WHERE state IN ('wait','work')") == [(0,)])

    def calls(self):
        with urllib.request.urlopen(self.demo.base + "/calls") as r:
            return json.load(r)

    def together(self, jobs):
        out, gate = [None] * len(jobs), threading.Barrier(len(jobs))

        def one(i, f):
            gate.wait()
            out[i] = f()
        threads = [threading.Thread(target=one, args=x) for x in enumerate(jobs)]
        [t.start() for t in threads], [t.join() for t in threads]
        return out

    # ------------------------------------------------------------------ the charge
    def test_one_press_is_charged_once(self):
        ann = Person(self.site.base).join("ann@example.com")
        self.assertEqual(self.credits(), 50)
        # the same press eight times at once, and once more later: one message, one answer, one credit
        got = self.together([lambda: ann.say("hello", key="press-1")] * 8) + [ann.say("hello", key="press-1")]
        self.assertEqual({x[:2] for x in got}, {(303, "/chat/1")})
        self.quiet()
        self.assertEqual((self.credits(), self.calls()["chat"]), (49, 1))
        got = self.together([lambda: ann.ask("/studio", {"kind": "picture", "prompt": "a lighthouse", "key": "press-2"})] * 8)
        self.assertEqual({x[0] for x in got}, {303})
        self.quiet()
        self.assertEqual((self.credits(), self.calls()["picture"]), (41, 1))

    def test_two_tabs_cannot_spend_the_same_credits(self):
        ann = Person(self.site.base).join("ann@example.com")
        self.sql("UPDATE users SET credits=5")
        self.sql("UPDATE ledger SET delta=5")
        got = self.together([lambda: ann.say("deep question", model="wise") for _ in range(6)])
        self.assertEqual(sorted(x[0] for x in got), [303, 422, 422, 422, 422, 422])
        self.quiet()
        self.assertEqual((self.credits(), self.calls()["chat"]), (1, 1))
        # what was refused has left nothing behind
        self.assertEqual(self.sql("SELECT COUNT(*) FROM messages"), [(2,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM chats"), [(1,)])

    def test_what_did_not_succeed_is_paid_back_once(self):
        ann = Person(self.site.base).join("ann@example.com")
        for text in ("#fail", "#break"):
            ann.say(text)
        ann.ask("/studio", {"kind": "picture", "prompt": "#fail picture", "key": "a"})
        ann.ask("/studio", {"kind": "film", "prompt": "#fail film", "key": "b"})
        self.quiet()
        self.assertEqual(self.credits(), 50)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM ledger WHERE kind='refund'"), [(4,)])
        self.assertEqual({x for x, in self.sql("SELECT state FROM messages WHERE role='assistant'")}, {"failed"})

    def test_a_reader_who_leaves_and_a_program_that_is_killed(self):
        ann = Person(self.site.base).join("ann@example.com")
        # nobody listens to the answer: it is finished all the same and stands in the history
        ann.say("план на неделю")
        self.quiet()
        self.assertIn("Приседания", ann.ask("/chat/1")[2].decode())
        self.assertEqual(self.credits(), 49)
        # the program dies in the middle of an answer and of a film
        self.demo.stop()
        self.demo = self.program("demo/services.yus", IMITATOR_PORT=str(self.demo.port), IMITATOR_PACE="0.2", IMITATOR_FILM="2", DEMO_ROOT=str(HERE / "demo"))
        ann.say("план на месяц", chat=1, model="wise")
        ann.ask("/studio", {"kind": "film", "prompt": "waves", "key": "f"})
        self.until(lambda: self.sql("SELECT state FROM jobs") == [("work",)])
        self.assertEqual(self.credits(), 49 - 4 - 40)
        self.site.kill()
        self.site = self.begin()
        self.quiet()
        self.assertEqual(self.credits(), 9)                 # the answer is paid back, the film was made again and costs what it costs
        self.assertEqual(self.sql("SELECT state FROM jobs"), [("done",)])
        # and she is still signed in
        self.assertEqual(ann.ask("/account")[0], 200)

    # ------------------------------------------------------------------ the payment
    def notice(self, code, amount, payment, key=PAY, currency="RUB"):
        sign = hmac.new(key.encode(), f"{code}|{amount}|{currency}|{payment}".encode(), hashlib.sha256).hexdigest()
        body = json.dumps({"code": code, "amount": amount, "currency": currency, "payment": payment, "sign": sign}).encode()
        return Person(self.site.base).ask("/paid", data=body, headers={"Content-Type": "application/json"})

    def test_one_payment_brings_its_credits_once(self):
        ann = Person(self.site.base).join("ann@example.com")
        code = ann.ask("/buy/small", {})[1].split("/")[-1]
        for bad in (self.notice(code, 19900, "p1", key="guess"), self.notice(code, 1, "p1"), self.notice(code, 19900, "p1", currency="USD"), self.notice("0" * 24, 19900, "p1")):
            self.assertIn(bad[0], (403, 409))
        self.assertEqual(self.credits(), 50)
        got = self.together([lambda: self.notice(code, 19900, "p1")] * 10) + [self.notice(code, 19900, "p1")]
        self.assertEqual([x[0] for x in got], [200] * 11)
        self.assertEqual(sorted(json.loads(x[2])["said"] for x in got), ["again"] * 10 + ["paid"])
        self.assertEqual(self.credits(), 250)
        # the same payment cannot pay a second order, and a paid order not a second time
        other = ann.ask("/buy/small", {})[1].split("/")[-1]
        self.assertEqual((self.notice(other, 19900, "p1")[0], self.notice(code, 19900, "p2")[0], self.credits()), (409, 409, 250))
        # the cash desk of the example: two presses at once, and only by the one whose order it is
        bob = Person(self.site.base).join("bob@example.com")
        self.assertEqual(bob.ask("/desk/" + other, {})[0], 404)
        self.together([lambda: ann.ask("/desk/" + other, {})] * 6)
        self.assertEqual((self.credits(), self.credits("bob@example.com")), (450, 50))

    def test_a_picture_is_opened_before_it_is_kept(self):
        ann = Person(self.site.base).join("ann@example.com")

        def send(data, name="a.png"):
            parts = "".join(f'--b\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in (("chat", 0), ("model", "swift"), ("body", ""), ("key", os.urandom(6).hex()))).encode()
            return ann.ask("/say", data=parts + f'--b\r\nContent-Disposition: form-data; name="photo"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n'.encode() + data + b"\r\n--b--\r\n", headers={"Content-Type": "multipart/form-data; boundary=b"})
        good = (HERE / "demo/photo.png").read_bytes()
        self.assertEqual(send(good)[0], 303)
        self.assertEqual([send(x)[0] for x in (b"<script>alert(1)</script>", good[:3000], b"")], [422, 422, 422])
        self.quiet()
        (file, name), = self.sql("SELECT file, name FROM uploads")
        kept = (self.dir / "data/files" / file).read_bytes()
        self.assertEqual((name, kept[:4], kept[8:12]), ("a.png", b"RIFF", b"WEBP"))
        self.assertEqual(ann.ask("/files/" + file)[2], kept)
        self.assertEqual(len(list((self.dir / "data/files").iterdir())), 1)
        self.assertEqual(self.credits(), 49)

    def test_what_belongs_to_others(self):
        ann, bob, boss = Person(self.site.base).join("ann@example.com"), Person(self.site.base).join("bob@example.com"), Person(self.site.base).join("boss@example.com")
        # the rights come from the server only
        self.assertEqual(boss.ask("/admin")[0], 404)
        def command(*words):
            return subprocess.run([A.build(SRC + "src/main.yus"), *words], cwd=self.dir, env={"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "YUMI_HELPER_DIR": str(A.helper_dir()), "DATA_DIR": str(self.dir / "data"), "ADMIN_EMAIL": "bob@example.com"}, capture_output=True, text=True, timeout=60)
        def code(person):
            person.ask("/link", {})
            return re.search(r"/start ([0-9a-f]{16})", person.ask("/account")[2].decode())[1]
        old = code(ann)
        self.sql("UPDATE links SET at = at - 601")
        self.assertEqual([command(*x).returncode for x in (("admin", "boss@example.com"), ("admin",), ("admin", "0" * 16), ("admin", old))], [1] * 4)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM users WHERE admin=1"), [(0,)])
        mine = code(boss)
        done = command("admin", mine)
        self.assertEqual((done.returncode, done.stdout), (0, "Ann (bo\u2026@example.com) is an admin now\n"), done.stderr)
        self.assertEqual(command("admin", mine).returncode, 1)                       # good for one time
        self.assertEqual(boss.ask("/admin")[0], 200)
        # an address that looks like the owner's gives nothing
        self.assertEqual(self.sql("SELECT email FROM users WHERE admin=1"), [("boss@example.com",)])
        ann.say("my secret")
        ann.ask("/studio", {"kind": "picture", "prompt": "a sea", "key": "a"})
        self.quiet()
        file, = self.sql("SELECT file FROM jobs")[0]
        self.assertEqual(ann.ask("/files/" + file)[2][:4], b"\x89PNG")
        for path in ("/chat/1", "/answer/2", "/works/1", "/files/" + file, "/admin"):
            self.assertEqual(bob.ask(path)[0], 404, path)
            self.assertEqual(Person(self.site.base).ask(path)[:2], (303, "/login"), path)
        self.assertNotEqual(bob.say("I write into it", chat=1)[0], 303)
        bob.ask("/chat/1/forget", {})
        self.assertEqual(ann.ask("/chat/1")[0], 200)
        self.assertEqual((ann.ask("/admin/give", {"user": 1, "amount": 100})[0], boss.ask("/admin/give", {"user": 1, "amount": 100})[0]), (404, 303))
        self.assertEqual(self.credits(), 50 - 1 - 8 + 100)
        for user, amount in ((1, "rubbish"), (1, -5), (1, 0), (1, 100001), (1, "1e3"), (1, ""), ("x", 5), (-1, 5), ("9" * 30, 5), (999, 5)):
            self.assertIn(boss.ask("/admin/give", {"user": user, "amount": amount})[0], (404, 422), (user, amount))
        self.assertEqual(self.credits(), 50 - 1 - 8 + 100)
        # a page of another site cannot press a button here
        self.assertEqual(ann.ask("/buy/small", {}, headers={"Origin": "https://evil.example"})[0], 403)

    # ------------------------------------------------------------------ what an attack tried
    def pictures(self, who, data, many=1, chat=0):
        parts = "".join(f'--b\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in (("chat", chat), ("model", "swift"), ("body", "look"), ("key", os.urandom(6).hex()))).encode()
        one = b'--b\r\nContent-Disposition: form-data; name="photo"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n' + data + b"\r\n"
        return who.ask("/say", data=parts + one * many + b"--b--\r\n", headers={"Content-Type": "multipart/form-data; boundary=b"})[0]

    def test_numbers_that_are_none(self):
        ann = Person(self.site.base).join("ann@example.com")
        for word in ("-1", "1e9", "9" * 23, "abc", "", "1 OR 1=1", "777"):
            self.assertEqual(ann.say("q", chat=word)[0], 404, word)
        for path in ("/chat/-1", "/chat/abc", "/chat/" + "9" * 20, "/works/x", "/answer/x"):
            self.assertEqual(ann.ask(path)[0], 404, path)
        self.assertEqual(self.credits(), 50)

    def test_pictures_that_are_not_paid_or_forgotten_do_not_stay(self):
        ann, good, folder = Person(self.site.base).join("ann@example.com"), (HERE / "demo/photo.png").read_bytes(), self.dir / "data/files"
        self.assertEqual(self.pictures(ann, good, 5), 422)
        self.assertEqual(self.pictures(ann, good, 2), 303)
        self.quiet()
        self.assertEqual(len(list(folder.iterdir())), 2)
        self.assertEqual(ann.ask("/chat/1/forget", {})[0], 303)
        self.assertEqual((list(folder.iterdir()), self.sql("SELECT * FROM uploads")), ([], []), "what a person deletes is deleted")
        self.sql("UPDATE users SET credits=0")
        self.assertEqual((self.pictures(ann, good), list(folder.iterdir())), (422, []))
        self.assertEqual((self.dir / "data").stat().st_mode & 0o777, 0o700)

    def test_how_often(self):
        got = [Person(self.site.base).ask("/join", {"name": "x", "email": f"m{i}@example.com", "password": PASSWORD})[0] for i in range(21)]
        self.assertEqual(got, [303] * 20 + [429])
        got = [Person(self.site.base).ask("/login", {"email": f"m{i}@example.com", "password": "password"})[0] for i in range(31)]
        self.assertEqual(got, [401] * 30 + [429])

    # ------------------------------------------------------------------ the bot
    def test_the_whole_way_in_telegram(self):
        ann = Person(self.site.base).join("ann@example.com")
        ann.ask("/link", {})
        code = re.search(r"/start ([0-9a-f]{16})", ann.ask("/account")[2].decode())[1]
        telegram = FakeTelegram()
        self.addCleanup(telegram.close)
        brought, bills, edits = [], [], []
        def bring(p):
            brought.append((p, p["_files"]))
            return {"message_id": 900}
        telegram.more = {"sendPhoto": bring, "sendDocument": bring, "sendInvoice": lambda p: bills.append(p) or {"message_id": 901}, "answerPreCheckoutQuery": lambda p: edits.append(("asked", p)) or True,
                         "editMessageText": lambda p: edits.append(("edit", p["text"])) or {"message_id": p["message_id"]}, "getStarTransactions": lambda p: {"transactions": []}}
        log = open(self.dir / "bot.log", "w")
        self.addCleanup(log.close)
        bot = subprocess.Popen([A.build(SRC + "src/bot.yus")], cwd=self.dir, stdout=log, stderr=log, env={"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "YUMI_HELPER_DIR": str(A.helper_dir()), "DATA_DIR": str(self.dir / "data"),
                               "AI_URL": self.demo.base + "/v1", "AI_KEY": KEY, "TELEGRAM_BOT_TOKEN": telegram.token, "TELEGRAM_API_URL": telegram.base})
        self.addCleanup(lambda: (bot.terminate(), bot.wait(30)))
        sender = {"id": 77, "is_bot": False, "first_name": "Ann"}

        def message(**what):
            telegram.push({"message": {"message_id": 5, "from": sender, "chat": {"id": 77, "type": "private"}, "date": int(time.time()), **what}})
        texts = lambda: [str(x) for x in telegram.sent]
        def press(data):
            telegram.push({"callback_query": {"id": "c" + data, "from": sender, "chat_instance": "x", "data": data, "message": {"message_id": 6, "date": 1, "chat": {"id": 77, "type": "private"}}}})
        # a link may come from a stranger: nothing is tied before a yes, and the question says whose account it is
        message(text="/start " + code)
        self.until(lambda: "Привязать этот Telegram к счёту «Ann (an…@example.com)»" in " ".join(texts()))
        press("nolink")
        self.until(lambda: any(k == "edit" and "ничего не изменилось" in v for k, v in edits))
        self.assertEqual(self.sql("SELECT telegram FROM users"), [(None,)])
        press("link " + code)
        self.until(lambda: any(k == "edit" and "ваш счёт с сайта" in v for k, v in edits))
        self.assertEqual(self.sql("SELECT telegram FROM users"), [(77,)])
        # the code is good for one time
        message(text="/start " + code)
        self.until(lambda: "Код не подошёл" in " ".join(texts()))
        message(text="Объясни чёрные дыры ребёнку")
        self.until(lambda: any(k == "edit" and "батут" in v and "▍" not in v for k, v in edits))
        self.quiet()
        self.assertEqual(self.credits(), 49)
        # the talk stands on the site too
        self.assertIn("батут", ann.ask("/chat/1")[2].decode())
        # a photo: fetched, opened, written anew, and the model sees it
        telegram.files = {"photos/a.png": (HERE / "demo/photo.png").read_bytes(), "photos/b.png": b"<html>"}
        telegram.more["getFile"] = lambda p: {"file_id": p["file_id"], "file_path": "photos/" + p["file_id"] + ".png"}
        sent = [{"file_id": "small", "width": 90, "height": 90}, {"file_id": "a", "width": 480, "height": 480}]
        message(photo=sent, caption="Кто здесь?")
        self.until(lambda: any(k == "edit" and "картинка: Кто здесь?" in v and "▍" not in v for k, v in edits))
        (file, name), = self.sql("SELECT file, name FROM uploads")
        self.assertEqual((self.dir / "data/files" / file).read_bytes()[8:12], b"WEBP")
        self.assertEqual(ann.ask("/files/" + file)[0], 200)
        message(photo=[{"file_id": "b", "width": 9, "height": 9}])
        self.until(lambda: "не получилось открыть" in " ".join(texts()))
        self.quiet()
        self.assertEqual(self.credits(), 48)
        # nobody without credits makes the server fetch and open pictures, and nothing of it stays
        self.sql("UPDATE users SET credits=0")
        asked = sum(m[0] == "getFile" for m in telegram.meta)
        for _ in range(5):
            message(photo=sent)
        self.until(lambda: " ".join(texts()).count("Кредиты закончились") == 5)
        self.assertEqual(sum(m[0] == "getFile" for m in telegram.meta), asked)
        self.assertEqual([len(list((self.dir / "data/files").iterdir())), self.sql("SELECT COUNT(*) FROM uploads")], [1, [(1,)]])
        self.sql("UPDATE users SET credits=48")
        message(text="/balance")
        message(text="/picture маяк на краю света")
        self.until(lambda: brought)
        self.assertEqual(list(brought[0][1].values())[0][1][:4], b"\x89PNG")
        self.assertEqual(self.credits(), 40)
        self.sql("UPDATE users SET credits=credits+1"), self.sql("INSERT INTO ledger (user_id, delta, kind, ref, balance, at) VALUES (1, 1, 'admin', 'test', 41, 0)")
        message(text="/film волны")
        self.until(lambda: len(brought) == 2)
        self.assertEqual((self.credits(), self.sql("SELECT COUNT(*) FROM jobs WHERE told=1")), (1, [(2,)]))
        # stars
        telegram.push({"callback_query": {"id": "c1", "from": sender, "chat_instance": "x", "data": "buy small", "message": {"message_id": 6, "date": 1, "chat": {"id": 77, "type": "private"}}}})
        self.until(lambda: bills)
        order = bills[0]["payload"]
        self.assertEqual((bills[0]["currency"], bills[0]["prices"][0]["amount"]), ("XTR", 150))
        for n, stars in (("q1", 150), ("q2", 1)):
            telegram.push({"pre_checkout_query": {"id": n, "from": sender, "currency": "XTR", "total_amount": stars, "invoice_payload": order}})
        self.until(lambda: len([1 for k, _ in edits if k == "asked"]) == 2)
        self.assertEqual({p["pre_checkout_query_id"]: p["ok"] for k, p in edits if k == "asked"}, {"q1": True, "q2": False})
        for _ in range(5):
            message(successful_payment={"currency": "XTR", "total_amount": 150, "invoice_payload": order, "telegram_payment_charge_id": "star-1", "provider_payment_charge_id": ""})
        self.until(lambda: self.credits() != 1)
        time.sleep(1.5)
        self.assertEqual(self.credits(), 201)
        self.assertEqual(self.sql("SELECT credits, currency, state FROM orders"), [(200, "XTR", "paid")])

    # ------------------------------------------------------------------ the robot
    def test_the_whole_way_in_a_browser(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("no Playwright")
        chrome = os.environ.get("YUMI_TEST_CHROME", "")
        if not os.path.exists(chrome):
            self.skipTest("YUMI_TEST_CHROME names no Chromium")
        photo = self.dir / "photo.png"
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome)
            for name, size, phone in (("desk", (1280, 800), False), ("phone", (390, 844), True)):
                with self.subTest(name):
                    email = name + "@example.com"
                    c = b.new_context(viewport={"width": size[0], "height": size[1]}, is_mobile=phone, has_touch=phone)
                    g, wrong = c.new_page(), []
                    g.on("pageerror", lambda e: wrong.append(str(e)))
                    g.on("console", lambda m: wrong.append(m.text) if m.type == "error" else None)
                    fits = lambda: self.assertLessEqual(g.evaluate("document.documentElement.scrollWidth"), size[0], g.url)
                    g.goto(self.site.base + "/")
                    fits()
                    g.click("text=Начать бесплатно")
                    g.fill("[name=name]", "Ann"), g.fill("[name=email]", email), g.fill("[name=password]", PASSWORD), g.click("text=Создать >> visible=true")
                    g.wait_for_url("**/chat")
                    fits()
                    # a question, the answer grows, the credits go down by themselves
                    g.fill("textarea", "Придумай название для кофейни у моря"), g.click("text=Отправить")
                    g.wait_for_url(re.compile(r"/chat/\d+$"))
                    g.wait_for_selector("text=Прилив")
                    g.wait_for_selector("[data-copy]")
                    self.assertEqual(self.credits(email), 49)
                    g.wait_for_selector("text=/^49$/ >> visible=true", timeout=9000)
                    # a second one in the same page, with a picture that is seen before it is sent
                    shutil.copy(HERE / "demo/photo.png", photo)
                    g.set_input_files("[name=photo]", str(photo))
                    g.wait_for_selector(".previews img")
                    g.select_option("[name=model]", "wise"), g.fill("textarea", "Что здесь?"), g.click("text=Отправить")
                    g.locator("text=Понял вопрос: «картинка: Что здесь?»").wait_for()
                    g.locator("[data-copy]").nth(1).wait_for()
                    self.assertEqual((self.credits(email), g.input_value("textarea"), g.locator(".previews img").count()), (45, "", 0))
                    self.assertTrue(g.evaluate("[...document.querySelectorAll('img')].some(x => x.src.includes('/files/') && x.naturalWidth > 0)"))
                    file = self.sql("SELECT u.file FROM uploads u JOIN users p ON p.id=u.user_id WHERE p.email=?", email)[0][0]
                    self.assertEqual((self.dir / "data/files" / file).read_bytes()[8:12], b"WEBP")
                    # two quick presses of the third question: one message
                    g.fill("textarea", "Составь план"), g.evaluate("(() => { const b = [...document.querySelectorAll('form[data-into] [type=submit]')].pop(); b.click(); b.click(); })()")
                    g.locator("[data-copy]").nth(2).wait_for()
                    self.quiet()
                    self.assertEqual(self.credits(email), 41)
                    fits()
                    # the test cash desk
                    g.goto(self.site.base + "/account")
                    fits()
                    g.click("button:has-text('Пополнить') >> nth=0"), g.click("text=Оплатить 199"), g.wait_for_url("**/account")
                    self.assertEqual(self.credits(email), 241)
                    # a picture and a film appear in the open page
                    g.goto(self.site.base + "/studio")
                    g.fill("textarea", "Маяк"), g.click("text=Создать")
                    g.wait_for_selector("img[src*='/files/']")
                    g.select_option("[name=kind]", "film"), g.fill("textarea", "Волны"), g.click("text=Создать")
                    g.wait_for_selector("text=/Снимаем/")
                    g.wait_for_selector("video[src*='/files/']")
                    self.assertEqual(self.credits(email), 193)
                    fits()
                    g.goto(self.site.base + "/gallery")
                    self.assertEqual(g.locator(".lb").count(), 2)
                    g.locator(".lb").nth(1).click()
                    g.wait_for_selector(".lb-box:popover-open img")
                    fits()
                    # out and in again: everything is still there
                    c.clear_cookies()
                    g.goto(self.site.base + "/chat")
                    self.assertTrue(g.url.endswith("/login"))
                    g.fill("[name=email]", email), g.fill("[name=password]", PASSWORD), g.click("button:has-text('Войти')"), g.wait_for_url("**/chat")
                    if phone:
                        g.click("text=История")
                    g.click("a:has-text('Придумай название') >> visible=true")
                    g.wait_for_selector("text=Прилив")
                    self.assertEqual(g.locator("[data-copy]").count(), 3)
                    self.assertEqual(wrong, [])
                    c.close()
            b.close()


if __name__ == "__main__":
    unittest.main()

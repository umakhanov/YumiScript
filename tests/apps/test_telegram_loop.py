"""examples/apps/telegram_echo with long polling AND the webhook server on ONE poll loop (non-blocking getUpdates / sendMessage through http.fetch), against the LOCAL fake Bot API.
A slow Bot API must not stall webhook clients; many concurrent sendMessage calls; retries; fatal errors.  NOT PROVEN: the real Telegram (TLS, real token, public network).
Run: python3 -m unittest discover -s tests/apps -p test_telegram_loop.py -v"""
import http.client
import json
import subprocess
import threading
import time
import unittest

import appsupport as A
from fake_telegram import FakeTelegram

BOT = "examples/apps/telegram_echo/telegram_echo.yus"


def post(port, body, timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    c.request("POST", "/webhook", body=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, json.loads(data)


def upd(uid, chat, text):
    return {"update_id": uid, "message": {"message_id": uid, "chat": {"id": chat, "type": "private"}, "date": 1700000000, "text": text}}


class Loop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(BOT)

    def fake(self):
        f = FakeTelegram()
        self.addCleanup(f.close)
        return f

    def start(self, fake, *args):
        proc = subprocess.Popen(A.delayed([str(self.elf), "--api", fake.base, "--token", fake.token, "--webhook-port", "0", "--poll-timeout", "1", *map(str, args)]),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
        self.out = []
        self.port = None
        ready = threading.Event()

        def pump():
            for line in proc.stdout:
                line = line.rstrip("\n")
                self.out.append(line)
                if line.startswith("PORT "):
                    self.port = int(line.split()[1])
                if line == "READY":
                    ready.set()

        th = threading.Thread(target=pump, daemon=True)
        th.start()
        self.addCleanup(lambda: (proc.kill() if proc.poll() is None else None, proc.wait(), proc.stdout.close(), proc.stderr.close(), th.join(5)))
        self.assertTrue(ready.wait(30), self.out)
        return proc


class TestLoop(Loop):
    def test_polling_and_webhook_in_one_process(self):
        fake = self.fake()
        proc = self.start(fake)
        for i in range(5):
            fake.push_text(100 + i, "polled %d" % i)
        for i in range(10):
            st, d = post(self.port, upd(i, 7, "hook %d" % i))
            self.assertEqual((st, d["text"]), (200, "hook %d" % i))
        sent = fake.wait_sent(5)
        self.assertEqual(sorted((m["chat_id"], m["text"]) for m in sent), [(100 + i, "polled %d" % i) for i in range(5)])
        self.assertTrue(proc.poll() is None)

    def test_a_slow_bot_api_does_not_stall_the_webhook(self):
        fake = self.fake()
        fake.delays["sendMessage"] = 2.0
        self.start(fake)
        for i in range(10):
            fake.push_text(200 + i, "slow %d" % i)
        time.sleep(0.5)
        t0 = time.time()
        for i in range(30):
            self.assertEqual(post(self.port, upd(i, 1, "x"))[0], 200)
        self.assertLess(time.time() - t0, 1.5)          # the ten sendMessage calls are still waiting for the slow API
        sent = fake.wait_sent(10, timeout=20)
        self.assertEqual(len(sent), 10)

    def test_fifty_concurrent_send_messages(self):
        fake = self.fake()
        fake.delays["sendMessage"] = 0.5
        self.start(fake)
        for i in range(50):
            fake.push_text(300 + i, "m%d" % i)
        t0 = time.time()
        sent = fake.wait_sent(50, timeout=30)
        self.assertLess(time.time() - t0, 8)             # one after another would take 25 s
        self.assertEqual(sorted(m["chat_id"] for m in sent), [300 + i for i in range(50)])

    def test_retries_and_recovery(self):
        fake = self.fake()
        fake.failures["getUpdates"] = ["drop", 500, "garbage", 429]
        self.start(fake)
        fake.push_text(5, "after the storm")
        sent = fake.wait_sent(1, timeout=30)
        self.assertEqual(sent[0]["text"], "after the storm")
        retries = [l for l in self.out if l.startswith("RETRY")]
        self.assertEqual(len(retries), 4, self.out)
        self.assertEqual(sum(1 for l in self.out if l.startswith("UPDATE")), 1)

    def test_a_failing_send_is_logged_and_the_loop_goes_on(self):
        fake = self.fake()
        fake.blocked.add(66)
        self.start(fake)
        fake.push_text(66, "blocked chat")
        fake.push_text(67, "fine")
        fake.wait_sent(1)
        deadline = time.time() + 10
        while time.time() < deadline and not any(l.startswith("ERROR") for l in self.out):
            time.sleep(0.1)
        self.assertTrue(any("403" in l for l in self.out if l.startswith("ERROR")), self.out)
        self.assertEqual(post(self.port, upd(1, 1, "still serving"))[0], 200)

    def test_wrong_token_is_fatal(self):
        fake = self.fake()
        proc = subprocess.Popen(A.delayed([str(self.elf), "--api", fake.base, "--token", "1:wrong", "--webhook-port", "0", "--poll-timeout", "1"]),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 1, (out, err))
        self.assertIn("ERROR fatal", out)

    def test_max_updates_drains_the_answers_and_exits(self):
        fake = self.fake()
        fake.delays["sendMessage"] = 0.5
        proc = self.start(fake, "--max-updates", 3)
        for i in range(3):
            fake.push_text(400 + i, "bye %d" % i)
        fake.wait_sent(3, timeout=20)
        proc.wait(timeout=20)
        self.assertEqual(proc.returncode, 0)
        time.sleep(0.2)
        self.assertIn("DONE 3", self.out)

    def test_bot_api_down_then_up(self):
        fake = self.fake()
        self.start(fake)
        fake.push_text(9, "one")
        fake.wait_sent(1)
        fake.failures["getUpdates"] = ["drop"] * 3
        fake.push_text(9, "two")
        sent = fake.wait_sent(2, timeout=30)
        self.assertEqual([m["text"] for m in sent], ["one", "two"])


if __name__ == "__main__":
    unittest.main()

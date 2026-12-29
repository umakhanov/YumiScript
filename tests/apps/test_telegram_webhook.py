"""examples/apps/telegram_echo in WEBHOOK mode (HTTP server on the poll loop, native ELF); Python plays Telegram and posts Updates.
Covers parallel deliveries (60 senders), the secret-token check, malformed updates, slow/silent senders that must not block deliveries, keep-alive.
NOT PROVEN: the real Telegram (needs HTTPS in front of the port, a real token, the public network).
Run: YUMIC=/path/to/yumic python3 -m unittest discover -s tests/apps -p test_telegram_webhook.py -v"""
import http.client
import json
import socket
import subprocess
import threading
import time
import unittest

import appsupport as A

BOT = "examples/apps/telegram_echo/telegram_echo.yus"
SECRET = "s3cret-token_ABC"


def update(uid, chat, text=None, **extra):
    m = {"message_id": uid, "chat": {"id": chat, "type": "private"}, "date": 1700000000}
    if text is not None:
        m["text"] = text
    m.update(extra)
    return {"update_id": uid, "message": m}


def post(port, body, headers=None, path="/webhook", timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    c.request("POST", path, body=body if isinstance(body, bytes) else json.dumps(body).encode(), headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


class Webhook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(BOT)

    def start(self, *args):
        srv = A.Server(self.elf, ["--webhook-port", 0, *args])
        self.addCleanup(srv.close)
        return srv


class TestWebhook(Webhook):
    def test_answers_inside_the_http_response(self):
        srv = self.start()
        for text, want in (("hello", "hello"), ("/ping", "pong"), ("/start", "Hello! Send me any text and I will repeat it."), ("é中\U0001F600", "é中\U0001F600"), ("", "(empty)")):
            st, data = post(srv.port, update(5, 777, text))
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(data), {"method": "sendMessage", "chat_id": 777, "text": want})
        st, data = post(srv.port, update(6, 777, None, photo=[]))
        self.assertEqual(json.loads(data)["text"], "I only understand text messages.")
        self.assertEqual(json.loads(post(srv.port, {"update_id": 7, "edited_message": {}})[1]), {})       # nothing to answer
        self.assertEqual(json.loads(post(srv.port, {"update_id": 8, "message": {"text": "x"}})[1]), {})   # no chat id

    def test_sixty_parallel_senders(self):
        srv = self.start()
        errors = []
        done = []

        def sender(i):
            try:
                c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=60)
                for k in range(10):
                    uid = i * 100 + k
                    c.request("POST", "/webhook", body=json.dumps(update(uid, i, "msg %d-%d" % (i, k))).encode(), headers={"Content-Type": "application/json"})
                    r = c.getresponse()
                    d = json.loads(r.read())
                    if r.status != 200 or d != {"method": "sendMessage", "chat_id": i, "text": "msg %d-%d" % (i, k)}:
                        errors.append((i, k, r.status, d))
                c.close()
                done.append(i)
            except Exception as e:
                errors.append((i, repr(e)))

        ts = [threading.Thread(target=sender, args=(i,)) for i in range(60)]
        t0 = time.time()
        for t in ts:
            t.start()
        for t in ts:
            t.join(120)
        self.assertEqual(errors, [])
        self.assertEqual(len(done), 60)
        self.assertLess(time.time() - t0, 60)
        st, data = post(srv.port, {}, path="/health")
        self.assertEqual(json.loads(data)["handled"], 600)

    def test_secret_token(self):
        srv = self.start("--secret-token", SECRET)
        body = update(1, 1, "x")
        self.assertEqual(post(srv.port, body)[0], 401)
        self.assertEqual(post(srv.port, body, {"X-Telegram-Bot-Api-Secret-Token": "wrong"})[0], 401)
        self.assertEqual(post(srv.port, body, {"X-Telegram-Bot-Api-Secret-Token": SECRET[:-1]})[0], 401)
        self.assertEqual(post(srv.port, body, {"X-Telegram-Bot-Api-Secret-Token": SECRET + "x"})[0], 401)
        self.assertEqual(post(srv.port, body, {"X-Telegram-Bot-Api-Secret-Token": SECRET})[0], 200)
        self.assertEqual(json.loads(post(srv.port, {}, path="/health")[1])["handled"], 1)       # the rejected ones were not handled

    def test_malformed_requests(self):
        srv = self.start()
        for body in (b"", b"not json", b"[]", b'{"update_id": "7"}', b"{}", b'{"message": {}}'):
            self.assertEqual(post(srv.port, body)[0], 400, body)
        self.assertEqual(post(srv.port, b"x" * 70000)[0], 413)
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        c.request("GET", "/webhook")
        self.assertEqual(c.getresponse().status, 405)
        c.close()
        self.assertEqual(post(srv.port, {}, path="/other")[0], 404)
        self.assertEqual(post(srv.port, update(1, 1, "x"))[0], 200)       # still alive

    def test_slow_and_silent_senders_do_not_block_deliveries(self):
        srv = self.start()
        silent = [socket.create_connection(("127.0.0.1", srv.port)) for _ in range(30)]
        body = json.dumps(update(9, 9, "dribble")).encode()
        head = b"POST /webhook HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body)
        slow = []
        for _ in range(20):
            s = socket.create_connection(("127.0.0.1", srv.port))
            s.send(head + body[:5])                     # the rest never comes
            slow.append(s)
        t0 = time.time()
        for i in range(30):
            self.assertEqual(post(srv.port, update(i, i, "while others hang"))[0], 200)
        self.assertLess(time.time() - t0, 5)
        for s in silent + slow:
            s.close()

    def test_max_updates_ends_the_process(self):
        srv = self.start("--max-updates", 3)
        for i in range(3):
            self.assertEqual(post(srv.port, update(i, 1, "x"))[0], 200)
        srv.proc.wait(timeout=15)
        out = srv.proc.stdout.read()
        self.assertIn("DONE 3", out)
        self.assertEqual(srv.proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()

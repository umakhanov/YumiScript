"""Tests of examples/apps/telegram_echo (long-polling bot, native ELF) against a LOCAL FAKE Bot API (tests/apps/fake_telegram.py, plain HTTP).

Run:  YUMI_NATIVE_VM=/path/to/rust/yumiscript python3 -m unittest discover -s tests/apps -p 'test_telegram_echo.py' -v
NOT PROVEN by any test here: the real Telegram API (api.telegram.org needs TLS through the yhp-tls helper, a real token and the public network).
The TLS path is exercised only against a local self-signed HTTPS server (class TestTlsPath; skipped with a reason without gcc/go/openssl)."""
import http.server
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

import appsupport as A
from fake_telegram import FakeTelegram

BOT = "examples/apps/telegram_echo/telegram_echo.yus"


class Bot:
    """A bot process.  Its stdout and stderr are read by two threads from the start (every line is kept), never by readline() followed by
    communicate(): communicate() reads the file descriptors directly and silently drops whatever readline() had already buffered, which lost the
    bot's first RETRY line whenever the test process was scheduled a few milliseconds late (the 'unstable' failure of tests/apps, see docs/stages/h.md)."""

    def __init__(self, elf, api, token, *args):
        self.proc = subprocess.Popen(A.delayed([str(elf), "--api", api, "--token", token, *map(str, args)]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
        self.out, self.err = [], []
        self._got_first = threading.Event()
        self._threads = [threading.Thread(target=self._pump, args=(self.proc.stdout, self.out, True), daemon=True),
                         threading.Thread(target=self._pump, args=(self.proc.stderr, self.err, False), daemon=True)]
        for th in self._threads:
            th.start()
        if os.environ.get("APPS_TEST_READ_DELAY"):
            time.sleep(float(os.environ["APPS_TEST_READ_DELAY"]))    # a late-scheduled test process: with the old readline+communicate this lost lines
        self._got_first.wait(60)
        self.first = self.out[0] if self.out else ""

    def _pump(self, stream, sink, first):
        for line in stream:
            sink.append(line.rstrip("\n"))
            if first:
                self._got_first.set()
        if first:
            self._got_first.set()          # end of stream without a line: unblock __init__

    def finish(self, timeout=20):
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            raise AssertionError("bot did not stop: %r %r" % (self.out, self.err))
        for th in self._threads:
            th.join(10)
        for f in (self.proc.stdout, self.proc.stderr):
            f.close()
        return self.proc.returncode, list(self.out[1:]), "\n".join(self.err)

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        for th in self._threads:
            th.join(10)
        for f in (self.proc.stdout, self.proc.stderr):
            f.close()


class BotCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(BOT)

    def setUp(self):
        self.fake = FakeTelegram()
        self.bots = []

    def tearDown(self):
        for b in self.bots:
            b.kill()
        self.fake.close()

    def start(self, *args, token=None, base=None):
        b = Bot(self.elf, base or self.fake.base, token or self.fake.token, *args)
        self.bots.append(b)
        self.assertEqual(b.first, "READY")
        return b


class TestEcho(BotCase):
    def test_echo_commands_unicode_and_order(self):
        texts = ["hello", "Привет, мир! 😀 中", "line1\nline2 \"q\" \\ <b>", "/start", "/ping", "/start payload"]
        for i, t in enumerate(texts):
            self.fake.push_text(500 + i, t)
        bot = self.start("--poll-timeout", 1, "--max-updates", len(texts))
        code, lines, err = bot.finish()
        self.assertEqual(code, 0, (lines, err))
        sent = self.fake.wait_sent(len(texts))
        self.assertEqual([s["chat_id"] for s in sent], [500 + i for i in range(len(texts))])
        expect = ["hello", texts[1], texts[2], "Hello! Send me any text and I will repeat it.", "pong", "Hello! Send me any text and I will repeat it."]
        self.assertEqual([s["text"] for s in sent], expect)
        self.assertEqual(lines[-1], "DONE %d" % len(texts))

    def test_non_text_and_unrelated_updates(self):
        self.fake.push({"message": {"message_id": 1, "chat": {"id": 9, "type": "private"}, "date": 1, "sticker": {"file_id": "x"}}})
        self.fake.push({"edited_message": {"message_id": 1, "chat": {"id": 9, "type": "private"}, "date": 1, "text": "edit"}})
        self.fake.push_text(-100123456789, "group chat id")
        bot = self.start("--poll-timeout", 1, "--max-updates", 3)
        code, lines, err = bot.finish()
        self.assertEqual(code, 0, (lines, err))
        sent = self.fake.wait_sent(2)
        self.assertEqual(sent[0], {"chat_id": 9, "text": "I only understand text messages."})
        self.assertEqual(sent[1], {"chat_id": -100123456789, "text": "group chat id"})
        self.assertEqual(len(self.fake.sent), 2)

    def test_long_text_is_cut_at_4096(self):
        self.fake.push_text(1, "x" * 5000)
        self.fake.push_text(1, "y" * 4096)
        bot = self.start("--poll-timeout", 1, "--max-updates", 2)
        self.assertEqual(bot.finish()[0], 0)
        sent = self.fake.wait_sent(2)
        self.assertEqual([len(s["text"]) for s in sent], [4096, 4096])

    def test_offset_confirms_handled_updates(self):
        ids = [self.fake.push_text(7, "m%d" % i) for i in range(3)]
        bot = self.start("--poll-timeout", 1, "--max-updates", 3)
        self.assertEqual(bot.finish()[0], 0)
        self.assertEqual(self.fake.offsets()[0], None)  # the first call has no offset
        # a second bot run starting without offset would get the unconfirmed ones again: confirm by one more poll with offset = last + 1
        bot2 = self.start("--poll-timeout", 1, "--max-updates", 1)
        self.fake.push_text(7, "after")
        self.assertEqual(bot2.finish()[0], 0)
        sent = [s["text"] for s in self.fake.sent]
        self.assertEqual(sent[:3], ["m0", "m1", "m2"])
        # the fake keeps unconfirmed updates: bot2 saw m0 first (no memory between runs), which proves the offset logic is the bot's own
        self.assertEqual(sent[3], "m0")

    def test_long_polling_waits_for_a_late_update(self):
        bot = self.start("--poll-timeout", 3, "--max-updates", 1)
        end = time.time() + 20
        while time.time() < end and not any(m == "getUpdates" for m, _ in list(self.fake.calls)):
            time.sleep(0.02)                       # wait for the first poll instead of assuming it started within a fixed time (a loaded machine is slow)
        time.sleep(0.8)
        self.assertEqual(len([m for m, _ in list(self.fake.calls) if m == "getUpdates"]), 1)  # still inside the first long poll
        self.fake.push_text(42, "late")
        code, lines, err = bot.finish()
        self.assertEqual(code, 0, (lines, err))
        self.assertEqual(self.fake.wait_sent(1), [{"chat_id": 42, "text": "late"}])

    def test_several_polls_advance_the_offset(self):
        bot = self.start("--poll-timeout", 1, "--max-updates", 3)
        a = self.fake.push_text(1, "a")
        self.fake.wait_sent(1)
        b = self.fake.push_text(1, "b")
        self.fake.wait_sent(2)
        c = self.fake.push_text(1, "c")
        code, lines, err = bot.finish()
        self.assertEqual(code, 0, (lines, err))
        offs = [o for o in self.fake.offsets() if o is not None]
        self.assertIn(a + 1, offs)
        self.assertIn(b + 1, offs)
        self.assertEqual([s["text"] for s in self.fake.sent], ["a", "b", "c"])


class TestErrors(BotCase):
    def test_wrong_token_is_fatal_and_reported(self):
        bot = self.start("--poll-timeout", 1, token="999:WRONG")
        code, lines, err = bot.finish()
        self.assertEqual(code, 1)
        self.assertTrue(any(l.startswith("ERROR fatal telegram error 401") for l in lines), lines)

    def test_unknown_base_path_is_fatal(self):
        bot = self.start("--poll-timeout", 1)
        bot.kill()
        # a server that answers 404 for everything
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = b'{"ok": false, "error_code": 404, "description": "Not Found"}'
                self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            b = self.start("--poll-timeout", 1, base="http://127.0.0.1:%d" % httpd.server_address[1])
            code, lines, err = b.finish()
            self.assertEqual(code, 1)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_rate_limit_429_waits_retry_after(self):
        self.fake.failures["getUpdates"] = [429]
        self.fake.push_text(5, "after limit")
        t0 = time.time()
        bot = self.start("--poll-timeout", 1, "--max-updates", 1)
        code, lines, err = bot.finish()
        self.assertEqual(code, 0, (lines, err))
        self.assertGreaterEqual(time.time() - t0, 0.95)
        self.assertTrue(any(l.startswith("RETRY telegram error 429") for l in lines), (lines, self.fake.calls, self.fake.failures, self.fake.meta, A.stray_processes()))
        self.assertEqual(self.fake.wait_sent(1)[0]["text"], "after limit")

    def test_dropped_connections_and_garbage_are_retried(self):
        self.fake.failures["getUpdates"] = ["drop", "garbage", 500, "drop"]
        self.fake.push_text(6, "survivor")
        bot = self.start("--poll-timeout", 1, "--max-updates", 1)
        code, lines, err = bot.finish(timeout=30)
        self.assertEqual(code, 0, (lines, err))
        self.assertEqual(len([l for l in lines if l.startswith("RETRY")]), 4, (lines, self.fake.calls, self.fake.meta, A.stray_processes()))
        self.assertEqual(self.fake.wait_sent(1)[0]["text"], "survivor")

    def test_server_down_is_retried_until_it_comes_back(self):
        port_holder = FakeTelegram()
        base = port_holder.base
        port_holder.close()  # nothing listens there now
        bot = self.start("--poll-timeout", 1, base=base)
        time.sleep(1.0)
        self.assertIsNone(bot.proc.poll())  # still retrying, not crashed
        bot.kill()

    def test_failing_send_does_not_stop_the_loop(self):
        self.fake.blocked.add(11)
        self.fake.push_text(11, "to a blocking user")
        self.fake.push_text(12, "to a normal user")
        self.fake.failures["sendMessage"] = []
        bot = self.start("--poll-timeout", 1, "--max-updates", 2)
        code, lines, err = bot.finish()
        self.assertEqual(code, 0, (lines, err))
        self.assertTrue(any(l.startswith("ERROR telegram error 403") for l in lines), lines)
        self.assertEqual(self.fake.sent, [{"chat_id": 12, "text": "to a normal user"}])

    def test_bad_arguments(self):
        for args in ([], ["--api", "http://127.0.0.1:1"], ["--bogus", "1"], ["--api"]):
            r = subprocess.run([str(self.elf), *args], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 2, (args, r.stdout))


class TestTlsPath(unittest.TestCase):
    """The bot over HTTPS through the yhp-tls helper to a LOCAL self-signed server (one certificate for localhost).  Not the real Telegram."""

    @classmethod
    def setUpClass(cls):
        cls.helpers = A.helper_dir()
        if not shutil.which("openssl"):
            raise unittest.SkipTest("openssl not found")
        cls.elf = A.build(BOT)
        cls.tmp = Path(tempfile.mkdtemp(prefix="tg_tls_"))
        r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(cls.tmp / "k.pem"), "-out", str(cls.tmp / "c.pem"), "-days", "2",
                            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], capture_output=True, text=True)
        if r.returncode != 0:
            raise unittest.SkipTest("openssl could not make a certificate: " + r.stderr[-300:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_echo_over_tls(self):
        fake = FakeTelegram()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(self.tmp / "c.pem"), str(self.tmp / "k.pem"))
        fake.httpd.socket = ctx.wrap_socket(fake.httpd.socket, server_side=True)
        try:
            fake.push_text(77, "over tls é")
            b = Bot(self.elf, "https://localhost:%d" % fake.port, fake.token, "--poll-timeout", 1, "--max-updates", 1, "--tls-helper", self.helpers / "yhp-tls", "--ca", self.tmp / "c.pem")
            self.assertEqual(b.first, "READY")
            code, lines, err = b.finish(timeout=30)
            self.assertEqual(code, 0, (lines, err))
            self.assertEqual(fake.wait_sent(1), [{"chat_id": 77, "text": "over tls é"}])
            # without the CA the certificate is rejected and the bot keeps retrying: no message is ever sent
            fake.push_text(78, "must not arrive")
            b2 = Bot(self.elf, "https://localhost:%d" % fake.port, fake.token, "--poll-timeout", 1, "--tls-helper", self.helpers / "yhp-tls")
            time.sleep(2.0)
            self.assertEqual(len(fake.sent), 1)
            b2.kill()
        finally:
            fake.close()


if __name__ == "__main__":
    unittest.main()

"""The two Telegram/API corpus programs that the native std.http made buildable, run UNCHANGED against local fakes:
  * tests/fixtures/older_ways/bot_api.yus  and examples/recipes/bot_api.yus   (std.http.request GET to $RECIPE_API)          -> a local HTTP server
  * tests/fixtures/older_ways/telegram.yus and examples/apps/telegram.yus     (POST getUpdates / sendMessage / ack to https://api.telegram.org, token from $TELEGRAM_BOT_TOKEN)
      -> a CHROOT whose /etc/hosts maps api.telegram.org to 127.0.0.1 and a fake Bot API (tests/apps/fake_telegram.py) behind TLS on 127.0.0.1:443 with a throw-away
         certificate for that name (trusted through $SSL_CERT_FILE, which the yhp-tls helper inherits).  The program text is not touched, nothing leaves the machine.
The root holds only the program, the helper, openssl with its libraries, /etc/hosts, the CA file and two device nodes.  SKIPPED with the reason where chroot, binding port 443, openssl or the helper
build are not available (a skip is not a pass).  NOT proven: the real Telegram, a real token, real DNS.
KNOWN GAP recorded as a test: std.http looks for yhp-tls in $YUMI_HELPER_DIR, next to the executable and ./helpers, but NOT in helpers/ below the executable
(the layout `yumiscript dist` writes); ecosystem/http and ecosystem/sqlite do (round 8).  See docs/stages/h.md, round 9, request to G2.
Run: python3 -m unittest discover -s tests/apps -p test_corpus_programs.py -v"""
import http.server
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import appsupport as A
from fake_telegram import FakeTelegram

# as they were before 1.0: std.http.request goes on working; the classes with "Now" run the examples of today, which ask with std.api
OLDER = "tests/fixtures/older_ways/"
CHROOT = shutil.which("chroot") or "chroot"
TOKEN = "424242:CORPUS-FAKE-TOKEN"


class TestBotApi(unittest.TestCase):
    PROGRAM = OLDER + "bot_api.yus"
    UNREACHABLE = "std.http.request"

    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(cls.PROGRAM)

    def serve(self, status, body):
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen.append((self.path, dict(self.headers)))
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))
        return "http://127.0.0.1:%d/hello/bot" % httpd.server_address[1], seen

    def run_bot(self, url):
        return subprocess.run([str(self.elf)], capture_output=True, text=True, timeout=60, env={"PATH": "/nonexistent", "RECIPE_API": url})

    def test_prints_the_greeting_of_the_api(self):
        url, seen = self.serve(200, json.dumps({"hello": "wörld 中"}))
        r = self.run_bot(url)
        self.assertEqual((r.returncode, r.stdout), (0, "wörld 中\n"), r.stderr)
        self.assertEqual(seen[0][0], "/hello/bot")
        self.assertEqual(seen[0][1].get("Accept-Encoding"), "identity")          # written like urllib does

    def test_api_failure_is_an_error_exit(self):
        url, _ = self.serve(500, "{}")
        r = self.run_bot(url)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("API request failed", r.stdout + r.stderr)

    def test_unreachable_api_is_an_error_exit_not_a_hang(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        r = self.run_bot("http://127.0.0.1:%d/hello/bot" % port)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(self.UNREACHABLE, r.stdout + r.stderr)


def can_bind_443():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 443))
        return None
    except OSError as e:
        return "cannot bind 127.0.0.1:443 (%s)" % e
    finally:
        s.close()


class TestBotApiNow(TestBotApi):
    PROGRAM = "examples/recipes/bot_api.yus"
    UNREACHABLE = "no connection to 127.0.0.1"


class TestTelegramProgram(unittest.TestCase):
    PROGRAM = OLDER + "telegram.yus"

    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0 or not shutil.which("chroot"):
            raise unittest.SkipTest("chroot needs root and the chroot command")
        if not shutil.which("openssl"):
            raise unittest.SkipTest("openssl not found")
        reason = can_bind_443()
        if reason:
            raise unittest.SkipTest(reason)
        cls.helpers = A.helper_dir()
        cls.elf = A.build(cls.PROGRAM)
        cls.tmp = Path(tempfile.mkdtemp(prefix="corpus_tg_"))
        key, cert = cls.tmp / "key.pem", cls.tmp / "cert.pem"
        r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "2", "-subj", "/CN=api.telegram.org",
                            "-addext", "subjectAltName=DNS:api.telegram.org"], capture_output=True, text=True)
        if r.returncode != 0:
            raise unittest.SkipTest("openssl could not make a certificate: " + r.stderr[-300:])
        cls.key, cls.cert = key, cert

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def rootfs(self, name, helper_next_to_program=True):
        root = self.tmp / name
        for sub in ("srv", "dev", "etc"):
            (root / sub).mkdir(parents=True)
        shutil.copy(self.elf, root / "srv" / "telegram")
        if helper_next_to_program:
            shutil.copy(self.helpers / "yhp-tls", root / "srv" / "yhp-tls")
        else:
            (root / "srv" / "helpers").mkdir()
            shutil.copy(self.helpers / "yhp-tls", root / "srv" / "helpers" / "yhp-tls")      # the layout of `yumiscript dist`
        (root / "etc" / "hosts").write_text("127.0.0.1 api.telegram.org\n")
        shutil.copy(self.cert, root / "etc" / "ca.pem")
        if os.environ.get("YUMI_TEST_HELPERS", "") != "c":                                  # yhp-tls of YumiScript asks the program openssl of the system (the old one brought its own TLS)
            program = os.path.realpath(shutil.which("openssl"))
            said = subprocess.run(["ldd", program], capture_output=True, text=True).stdout
            for file, to in [(program, "/usr/bin/openssl")] + [(w, w) for line in said.splitlines() for w in line.split() if w.startswith("/")]:
                (root / to[1:]).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(os.path.realpath(file), root / to[1:])
        for node in ("null", "urandom"):
            subprocess.run(["cp", "-a", "/dev/" + node, str(root / "dev" / node)], check=True)
        return root

    def run_program(self, root, token=TOKEN):
        env = {"PATH": "/usr/bin", "SSL_CERT_FILE": "/etc/ca.pem"}
        if token is not None:
            env["TELEGRAM_BOT_TOKEN"] = token
        return subprocess.run([CHROOT, str(root), "/srv/telegram"], capture_output=True, text=True, timeout=60, env=env)

    def test_start_message_gets_the_greeting_and_the_update_is_acknowledged(self):
        fake = FakeTelegram(token=TOKEN, tls=(str(self.cert), str(self.key)), port=443)
        self.addCleanup(fake.close)
        uid = fake.push_text(777, "/start")
        fake.push_text(778, "not a command")
        r = self.run_program(self.rootfs("ok"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Reply status 200", r.stdout)
        self.assertEqual(fake.sent, [{"chat_id": 777, "text": "Hello from YumiScript!"}])
        offsets = fake.offsets()
        self.assertIn(uid + 1, offsets)                                                  # the acknowledgement of the first update
        self.assertEqual(len([m for m, _ in fake.calls if m == "sendMessage"]), 1)

    def test_wrong_token_is_reported_by_the_program(self):
        fake = FakeTelegram(token=TOKEN, tls=(str(self.cert), str(self.key)), port=443)
        self.addCleanup(fake.close)
        fake.push_text(1, "/start")
        r = self.run_program(self.rootfs("badtoken"), token="1:WRONG")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Telegram API rejected the request", r.stdout)
        self.assertEqual(fake.sent, [])

    def test_without_a_token_nothing_is_contacted(self):
        fake = FakeTelegram(token=TOKEN, tls=(str(self.cert), str(self.key)), port=443)
        self.addCleanup(fake.close)
        r = self.run_program(self.rootfs("notoken"), token=None)
        self.assertEqual((r.returncode, r.stdout), (0, "Set TELEGRAM_BOT_TOKEN to poll once.\n"))
        self.assertEqual(fake.calls, [])

    def test_untrusted_certificate_is_an_error_not_a_fallback(self):
        fake = FakeTelegram(token=TOKEN, tls=(str(self.cert), str(self.key)), port=443)
        self.addCleanup(fake.close)
        fake.push_text(1, "/start")
        root = self.rootfs("untrusted")
        other = self.tmp / "other.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(self.tmp / "o.key"), "-out", str(other), "-days", "2", "-subj", "/CN=other"],
                       check=True, capture_output=True)
        shutil.copy(other, root / "etc" / "ca.pem")
        r = self.run_program(root)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(fake.sent, [])

    def test_dist_layout_is_found_by_std_http(self):
        fake = FakeTelegram(token=TOKEN, tls=(str(self.cert), str(self.key)), port=443)
        self.addCleanup(fake.close)
        fake.push_text(1, "/start")
        r = self.run_program(self.rootfs("distlayout", helper_next_to_program=False))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(fake.sent, [{"chat_id": 1, "text": "Hello from YumiScript!"}])


class TestTelegramProgramNow(TestTelegramProgram):
    PROGRAM = "examples/apps/telegram.yus"


if __name__ == "__main__":
    unittest.main()

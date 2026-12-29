"""crypto.hash_password inside std.web: a hash takes a second or two of one core, and the other requests are answered meanwhile (the derivation gives way to the other green threads).

Judged by what came first, not by milliseconds: a machine that is busy makes everything slower, but the order stays.

Run: python3 -m unittest discover -s tests/apps -p test_std_web_passwords.py -v"""
import base64
import hashlib
import http.client
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import appsupport as A

PROGRAM = '''let app = web.app()
web.get(app, "/quick", fn() => "ok")
web.post(app, "/hash", fn(password: str) => crypto.hash_password(password))
web.post(app, "/check", fn(password: str, hashed: str) => {"ok": crypto.check_password(password, hashed)})
web.serve(app, 0)
'''


class Passwords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="std_web_passwords_")
        cls.addClassCleanup(cls.tmp.cleanup)
        source = Path(cls.tmp.name) / "app.yus"
        source.write_text(PROGRAM, encoding="utf-8")
        done = subprocess.run(A.compiler_command(source, source.with_suffix("")), capture_output=True, text=True, cwd=A.ROOT, timeout=900)
        assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]
        cls.server = subprocess.Popen([str(source.with_suffix(""))], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={"PATH": os.environ["PATH"]})
        cls.addClassCleanup(lambda: (cls.server.kill(), cls.server.wait(), cls.server.stdout.close()))
        cls.port = int(cls.server.stdout.readline().strip().rstrip("/").rsplit(":", 1)[1])

    def ask(self, method, path, **form):
        from urllib.parse import urlencode
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        try:
            c.request(method, path, urlencode(form) if form else None, {"Content-Type": "application/x-www-form-urlencoded"} if form else {})
            answer = c.getresponse()
            return answer.status, answer.read().decode()
        finally:
            c.close()

    def test_quick_requests_do_not_wait_for_three_hashes(self):
        passwords = ["correct horse", "пароль 2", "correct horse"]
        hashed, first = [None] * 3, threading.Event()

        # with SHA instructions a new hash takes only 0.07 s: three checks of stored hashes with the most rounds that are allowed (2000000) are what has to last
        costly = "pbkdf2_sha256$2000000$s$" + base64.b64encode(hashlib.pbkdf2_hmac("sha256", b"costly", b"s", 2000000)).decode()
        checked = [None] * 3

        def work(i):
            checked[i] = self.ask("POST", "/check", password="costly", hashed=costly)
            first.set()
        threads = [threading.Thread(target=work, args=(i,)) for i in range(3)]
        for t in threads:
            t.start()
        # three visitors ask at the same time: a hash that did not give way would let through one answer for each of them at most
        answers = []

        def visit():
            while not first.is_set():
                answer = self.ask("GET", "/quick")
                answers.append((answer, first.is_set()))
        visitors = [threading.Thread(target=visit) for _ in range(3)]
        for t in visitors:
            t.start()
        for t in visitors:
            t.join()
        self.assertEqual({answer for answer, _ in answers}, {(200, "ok")})
        quick = sum(not late for _, late in answers)
        for t in threads:
            t.join()
        self.assertGreater(quick, 10, "quick answers before the first hash was finished")
        self.assertEqual([status for status, _ in checked], [200] * 3)
        self.assertEqual([json.loads(text) for _, text in checked], [{"ok": True}] * 3)

        def make(i):
            hashed[i] = self.ask("POST", "/hash", password=passwords[i])
        threads = [threading.Thread(target=make, args=(i,)) for i in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for password, (status, text) in zip(passwords, hashed):
            name, rounds, salt, digest = text.split("$")
            self.assertEqual((status, name), (200, "pbkdf2_sha256"))
            self.assertEqual(base64.b64decode(digest), hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)), password)
        self.assertEqual(len({text for _, text in hashed}), 3, "every hash has a salt of its own")

    def test_two_passwords_checked_at_once(self):
        old = {p: "pbkdf2_sha256$50000$%s$%s" % (s, base64.b64encode(hashlib.pbkdf2_hmac("sha256", p.encode(), s.encode(), 50000)).decode()) for p, s in (("one", "a"), ("two", "b"))}
        cases, seen = [("one", "one", True), ("two", "two", True), ("one", "two", False), ("two", "one", False)] * 3, {}
        threads = [threading.Thread(target=lambda i=i, p=p, h=h: seen.__setitem__(i, self.ask("POST", "/check", password=p, hashed=old[h]))) for i, (p, h, _) in enumerate(cases)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([seen[i][1] for i in range(len(cases))], ['{"ok": true}' if ok else '{"ok": false}' for _, _, ok in cases])


if __name__ == "__main__":
    unittest.main()

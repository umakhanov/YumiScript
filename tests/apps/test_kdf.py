"""ecosystem/session/kdf.yus: PBKDF2 in worker processes driven from the poll loop.  Oracle: Python hashlib.pbkdf2_hmac.
Run: python3 -m unittest discover -s tests/apps -p test_kdf.py -v"""
import hashlib
import os
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.request

import appsupport as A

SRC = "tests/apps/yus/kdf_server.yus"
SALT = bytes(range(16))


def record(password, iterations, salt=SALT):
    return "pbkdf2-sha256$%d$%s$%s" % (iterations, salt.hex(), hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations).hex())


def call(base, path, data=None, timeout=60):
    t = time.time()
    try:
        r = urllib.request.urlopen(urllib.request.Request(base + path, data=data), timeout=timeout)
        return r.status, r.read().decode(), time.time() - t
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), time.time() - t


def running(pid):
    try:
        with open("/proc/%s/stat" % pid) as f:
            state = f.read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state != "Z"


class TestKdf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def test_check_accepts_and_rejects(self):
        with A.Server(self.elf, ["0", record("secret", 1000)]) as s:
            self.assertEqual(call(s.base, "/check", b"secret")[:2], (200, "yes"))
            self.assertEqual(call(s.base, "/check", b"Secret")[:2], (200, "no"))
            self.assertEqual(call(s.base, "/check", b"")[:2], (200, "no"))

    def test_passwords_with_tabs_newlines_and_unicode_survive_the_pipe(self):
        for pw in ("a\tb", "line1\nline2", "пароль-密码-🔑", " lead and trail ", "x" * 5000):
            with A.Server(self.elf, ["0", record(pw, 50)]) as s:
                self.assertEqual(call(s.base, "/check", pw.encode())[:2], (200, "yes"), repr(pw[:20]))
                self.assertEqual(call(s.base, "/check", (pw + "!").encode())[:2], (200, "no"))

    def test_new_records_use_the_requested_iterations_and_a_fresh_salt(self):
        with A.Server(self.elf, ["0", record("x", 1)]) as s:
            seen = set()
            for _ in range(3):
                code, rec, _ = call(s.base, "/hash?iter=777", "пароль".encode())
                self.assertEqual(code, 200)
                algo, n, salt, h = rec.split("$")
                self.assertEqual((algo, n, len(salt)), ("pbkdf2-sha256", "777", 32))
                self.assertEqual(h, hashlib.pbkdf2_hmac("sha256", "пароль".encode(), bytes.fromhex(salt), 777).hex())
                seen.add(salt)
            self.assertEqual(len(seen), 3, "salts must differ")

    def test_malformed_record_is_refused_without_a_worker(self):
        with A.Server(self.elf, ["0", "pbkdf2-sha256$0$zz$yy"]) as s:
            self.assertEqual(call(s.base, "/check", b"x")[:2], (500, "bad record"))

    rate = 0        # iterations per second of the program on this computer

    def turns(self, seconds):
        """the iterations that take about `seconds` here: the best of five measurements, because SHA instructions make fifteen times as many as the plain code (see SupportCase.turns)"""
        if not TestKdf.rate:
            with A.Server(self.elf, ["0", record("secret", 1000000)]) as s:
                TestKdf.rate = 1000000 / min(call(s.base, "/check", b"secret")[2] for _ in range(5))
        return min(100000000, max(1000, int(seconds * TestKdf.rate)))

    def test_other_clients_are_not_stalled_while_a_password_is_derived(self):
        iters = self.turns(1.2)      # longer than the 0.15 s before the first question and the 0.3 s of the control
        with A.Server(self.elf, ["0", record("secret", iters)]) as s:
            worst = {}
            for mode in ("check", "sync"):
                res = {}
                th = threading.Thread(target=lambda: res.setdefault("r", call(s.base, "/" + mode, b"secret")))
                th.start()
                time.sleep(0.15)
                lat = []
                for _ in range(6):
                    lat.append(call(s.base, "/ok")[2])
                    time.sleep(0.03)
                th.join()
                self.assertEqual(res["r"][:2], (200, "yes"), mode)
                self.assertGreater(res["r"][2], 0.2, "the derivation itself must take a while (%s)" % mode)
                worst[mode] = max(lat)
            self.assertLess(worst["check"], 0.25, "a worker keeps the loop free: worst /ok latency %.3f" % worst["check"])
            self.assertGreater(worst["sync"], 0.3, "control: the inline derivation does stall the loop (%.3f)" % worst["sync"])

    def test_concurrent_checks_all_answer_correctly(self):
        with A.Server(self.elf, ["0", record("secret", 20000), "2"]) as s:
            out = []

            def one(i):
                pw = b"secret" if i % 2 == 0 else b"nope%d" % i
                out.append((i, call(s.base, "/check", pw)[:2]))
            ts = [threading.Thread(target=one, args=(i,)) for i in range(12)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertEqual(len(out), 12)
            for i, r in out:
                self.assertEqual(r, (200, "yes" if i % 2 == 0 else "no"), i)

    def test_a_killed_worker_fails_its_request_and_the_next_one_starts_a_new_worker(self):
        with A.Server(self.elf, ["0", record("secret", self.turns(3)), "1"]) as s:
            res = {}
            th = threading.Thread(target=lambda: res.setdefault("r", call(s.base, "/check", b"secret")))
            th.start()
            time.sleep(0.4)
            kids = subprocess.run(["pgrep", "-P", str(s.proc.pid)], capture_output=True, text=True).stdout.split()
            self.assertEqual(len(kids), 1, "one worker expected")
            os.kill(int(kids[0]), 9)
            th.join()
            self.assertEqual(res["r"][0], 502, res)
            self.assertTrue(s.alive())
            # the next derivation starts a new worker (small count: use a fresh record through /hash)
            code, rec, _ = call(s.base, "/hash?iter=10", b"pw")
            self.assertEqual(code, 200, rec)
            kids2 = subprocess.run(["pgrep", "-P", str(s.proc.pid)], capture_output=True, text=True).stdout.split()
            self.assertEqual(len(kids2), 1)
            self.assertNotEqual(kids2[0], kids[0])

    def test_workers_do_not_outlive_the_server(self):
        s = A.Server(self.elf, ["0", record("secret", 1000)])
        try:
            self.assertEqual(call(s.base, "/check", b"secret")[:2], (200, "yes"))
            kids = subprocess.run(["pgrep", "-P", str(s.proc.pid)], capture_output=True, text=True).stdout.split()
            self.assertGreaterEqual(len(kids), 1)
        finally:
            s.proc.kill()
            s.proc.wait()
            s.close()
        deadline = time.time() + 5
        while time.time() < deadline and any(running(k) for k in kids):
            time.sleep(0.1)
        for k in kids:
            self.assertFalse(running(k), "worker %s still running" % k)


if __name__ == "__main__":
    unittest.main()

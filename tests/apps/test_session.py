"""ecosystem/session (signed cookies, password records) and examples/apps/login, native ELFs.  Oracle: Python hmac / hashlib / base64 (the login records are produced by hashlib.pbkdf2_hmac).
Run: python3 -m unittest discover -s tests/apps -p test_session.py -v"""
import base64
import hashlib
import hmac
import json
import subprocess
import time
import unittest
import urllib.error
import urllib.request

import appsupport as A

SECRET = "test-secret-0123456789abcdef"
NOW = 1_700_000_000


def record(password, iters=20, salt=None):
    salt = salt or hashlib.sha256(password.encode()).digest()[:16]
    return "pbkdf2-sha256$%d$%s$%s" % (iters, salt.hex(), hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iters).hex())


def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class TestSessionLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = A.build("tests/apps/yus/session_tool.yus")

    def run_tool(self, *args, timeout=120):
        r = subprocess.run([str(self.tool), *map(str, args)], capture_output=True, text=True, timeout=timeout)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()

    def sign(self, data=None, ttl=3600, now=NOW, secret=SECRET):
        return self.run_tool("sign", secret, now, ttl, json.dumps(data or {"user": "ann"}))

    def verify(self, value, now=NOW, secret=SECRET):
        return json.loads(self.run_tool("verify", secret, now, value))

    def test_python_can_verify_what_yumiscript_signed(self):
        value = self.sign({"user": "ann", "role": "xé中"})
        body, mac = value.split(".")
        self.assertEqual(mac, hmac.new(SECRET.encode(), b"yumiscript-session-v1." + body.encode(), "sha256").hexdigest())
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        self.assertEqual((data["user"], data["role"], data["iat"], data["exp"]), ("ann", "xé中", NOW, NOW + 3600))
        self.assertEqual(len(data["sid"]), 32)
        self.assertNotIn("=", body)
        self.assertNotEqual(self.sign(), self.sign())            # fresh random session id every time

    def test_yumiscript_verifies_what_python_signed(self):
        body = b64u(json.dumps({"user": "bob", "iat": NOW, "exp": NOW + 10, "sid": "ab" * 16}).encode())
        value = body + "." + hmac.new(SECRET.encode(), b"yumiscript-session-v1." + body.encode(), "sha256").hexdigest()
        self.assertEqual(self.verify(value)["user"], "bob")

    def test_expiry_and_clock(self):
        value = self.sign(ttl=100)
        self.assertEqual(self.verify(value, NOW + 99)["user"], "ann")
        self.assertIsNone(self.verify(value, NOW + 100))
        self.assertIsNone(self.verify(value, NOW + 10**6))
        self.assertEqual(self.verify(value, NOW - 300)["user"], "ann")      # small clock skew is tolerated
        self.assertIsNone(self.verify(value, NOW - 301))

    def test_tampering_is_refused(self):
        value = self.sign()
        body, mac = value.split(".")
        forged_data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        forged_data["user"] = "admin"
        forged_body = b64u(json.dumps(forged_data).encode())
        cases = {
            "forged payload, old mac": forged_body + "." + mac,
            "flipped mac char": body + "." + ("0" if mac[0] != "0" else "1") + mac[1:],
            "uppercase mac": body + "." + mac.upper(),
            "short mac": body + "." + mac[:-2],
            "no mac": body,
            "extra part": value + ".x",
            "empty": "",
            "dot only": ".",
            "other secret": self.sign(secret="another-secret-0123456789"),
            "mac of the body without the prefix": body + "." + hmac.new(SECRET.encode(), body.encode(), "sha256").hexdigest(),
        }
        for name, v in cases.items():
            self.assertIsNone(self.verify(v), name)
        for bad in ("", "short"):
            self.assertIsNone(self.verify(value, secret=bad) if bad else None)

    def test_signed_but_malformed_payloads_are_refused(self):
        for name, payload in (("not json", b"{{{"), ("list", b"[1,2]"), ("no exp", b'{"iat":%d,"sid":"x"}' % NOW), ("exp text", b'{"iat":1,"exp":"never","sid":"x"}'),
                              ("no sid", b'{"iat":%d,"exp":%d}' % (NOW, NOW + 5))):
            body = b64u(payload)
            value = body + "." + hmac.new(SECRET.encode(), b"yumiscript-session-v1." + body.encode(), "sha256").hexdigest()
            self.assertIsNone(self.verify(value), name)

    def test_short_secret_and_bad_ttl_are_rejected(self):
        r = subprocess.run([str(self.tool), "sign", "short", str(NOW), "10", "{}"], capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        r = subprocess.run([str(self.tool), "sign", SECRET, str(NOW), "0", "{}"], capture_output=True, text=True, timeout=60)
        self.assertNotEqual(r.returncode, 0)

    def test_cookie_flags_and_refusals(self):
        c = self.run_tool("cookie", "sid", "abc.def", "{}")
        self.assertEqual(c, "sid=abc.def; Path=/; HttpOnly; SameSite=Lax; Secure")
        c = self.run_tool("cookie", "sid", "abc.def", '{"max_age": 60, "secure": false, "same_site": "Strict", "path": "/app"}')
        self.assertEqual(c, "sid=abc.def; Path=/app; HttpOnly; SameSite=Strict; Max-Age=60")
        self.assertEqual(self.run_tool("clear", "sid"), "sid=deleted; Path=/; HttpOnly; SameSite=Lax; Secure; Max-Age=0")
        for args in (("sid", "a;b", "{}"), ("sid", "a b", "{}"), ("sid", "a\r\nSet-Cookie: x=1", "{}"), ("si d", "v", "{}"), ("", "v", "{}"), ("sid", "v", '{"path": "/x; Domain=evil"}'),
                     ("sid", "v", '{"same_site": "Bogus"}'), ("sid", "v", '{"same_site": "None", "secure": false}')):
            self.assertTrue(self.run_tool("cookie", *args).startswith("ERROR session:"), args)

    def test_cookie_header_parsing(self):
        self.assertEqual(json.loads(self.run_tool("cookies", "a=1; b=two;c=3 ;  d =4")), {"a": "1", "b": "two", "c": "3", "d ": "4"})
        self.assertEqual(json.loads(self.run_tool("cookies", "sid=first; sid=second")), {"sid": "first"})       # first one wins
        self.assertEqual(json.loads(self.run_tool("cookies", 'q="quoted"; =novalue; junk; e=')), {"q": "quoted", "e": ""})
        self.assertEqual(json.loads(self.run_tool("cookies", "")), {})

    def test_csrf_token_is_bound_to_the_session(self):
        v1, v2 = self.sign(), self.sign()
        t1, t2 = self.run_tool("csrf", SECRET, v1, NOW), self.run_tool("csrf", SECRET, v2, NOW)
        sid1 = self.verify(v1)["sid"]
        self.assertEqual(t1, hmac.new(SECRET.encode(), b"yumiscript-csrf-v1." + sid1.encode(), "sha256").hexdigest())
        self.assertNotEqual(t1, t2)

    def test_password_records_interoperate_with_hashlib(self):
        rec = self.run_tool("hash", "correct horse é中", 30)
        kind, iters, salt, h = rec.split("$")
        self.assertEqual((kind, iters, len(salt)), ("pbkdf2-sha256", "30", 32))
        self.assertEqual(h, hashlib.pbkdf2_hmac("sha256", "correct horse é中".encode(), bytes.fromhex(salt), 30).hex())
        self.assertNotEqual(rec, self.run_tool("hash", "correct horse é中", 30))      # random salt
        self.assertEqual(self.run_tool("check", "correct horse é中", rec), "true")
        self.assertEqual(self.run_tool("check", "correct horse", rec), "false")
        self.assertEqual(self.run_tool("check", "x", record("x", 25)), "true")
        self.assertEqual(self.run_tool("rehash", rec, 30), "false")
        self.assertEqual(self.run_tool("rehash", rec, 31), "true")
        self.assertEqual(self.run_tool("rehash", "garbage", 1), "true")

    def test_malformed_records_never_match(self):
        good = record("x", 5)
        k, i, s, h = good.split("$")
        for bad in ("", "x", "$$$", "md5$5$%s$%s" % (s, h), "pbkdf2-sha256$0$%s$%s" % (s, h), "pbkdf2-sha256$abc$%s$%s" % (s, h), "pbkdf2-sha256$5$%s$%s" % (s[:-2], h),
                    "pbkdf2-sha256$5$%s$%s" % (s, h[:-2]), "pbkdf2-sha256$5$%s$%s" % ("zz" * 16, h), "pbkdf2-sha256$5$%s$%s" % (s, "XY" * 32), good + "$extra",
                    "pbkdf2-sha256$999999999$%s$%s" % (s, h)):
            self.assertEqual(self.run_tool("check", "x", bad), "false", bad)


class TestLoginExample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build("examples/apps/login/login.yus")
        cls.users = ["ann=" + record("ann-password"), "bob=" + record("bob-password")]

    def server(self, *extra, ttl="3600"):
        args = ["--secret", SECRET, "--ttl", ttl, "--insecure-cookie", "--max-failures", "3"]
        for u in self.users:
            args += ["--user", u]
        return A.Server(self.elf, args + list(extra))

    def call(self, srv, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (srv.port, path), data=data, method=method, headers=headers or {})
        def parse(raw):
            try:
                return json.loads(raw or b"null")
            except ValueError:
                return raw.decode()          # 404 / 405 answers are plain text
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, dict(r.headers), parse(r.read())
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), parse(e.read())

    def login(self, srv, name="ann", password="ann-password"):
        return self.call(srv, "POST", "/login", {"username": name, "password": password})

    def test_login_me_logout_flow(self):
        with self.server() as srv:
            self.assertEqual(self.call(srv, "GET", "/me")[0], 401)
            st, h, b = self.login(srv)
            self.assertEqual(st, 200, b)
            self.assertEqual(b["user"], "ann")
            cookie = h["Set-Cookie"]
            self.assertTrue(cookie.startswith("sid="))
            for flag in ("HttpOnly", "SameSite=Lax", "Path=/", "Max-Age=3600"):
                self.assertIn(flag, cookie)
            self.assertNotIn("Secure", cookie)               # --insecure-cookie for the plain-HTTP test
            sid = cookie.split(";")[0]
            st, _, me = self.call(srv, "GET", "/me", headers={"Cookie": sid})
            self.assertEqual((st, me["user"], me["csrf"]), (200, "ann", b["csrf"]))
            # logout needs the CSRF token
            st, _, e = self.call(srv, "POST", "/logout", headers={"Cookie": sid})
            self.assertEqual(st, 403)
            st, _, e = self.call(srv, "POST", "/logout", headers={"Cookie": sid, "X-CSRF-Token": "0" * 64})
            self.assertEqual(st, 403)
            st, h2, _ = self.call(srv, "POST", "/logout", headers={"Cookie": sid, "X-CSRF-Token": b["csrf"]})
            self.assertEqual(st, 200)
            self.assertIn("Max-Age=0", h2["Set-Cookie"])

    def test_secure_flag_is_the_default(self):
        args = ["--secret", SECRET, "--user", self.users[0]]
        with A.Server(self.elf, args) as srv:
            st, h, _ = self.login(srv)
            self.assertEqual(st, 200)
            self.assertIn("; Secure", h["Set-Cookie"])

    def test_wrong_credentials_are_indistinguishable(self):
        with self.server() as srv:
            a = self.login(srv, "ann", "wrong")
            b = self.login(srv, "nobody", "ann-password")
            self.assertEqual((a[0], b[0]), (401, 401))
            self.assertEqual(a[2], b[2])
            self.assertNotIn("Set-Cookie", a[1])
            self.assertEqual(self.login(srv, "bob", "ann-password")[0], 401)       # another user's password
        # nor by the time: a password record with many rounds, so that the difference cannot hide in the noise
        slow = "ann=" + record("ann-password", 2_000_000)
        with A.Server(self.elf, ["--secret", SECRET, "--insecure-cookie", "--max-failures", "100", "--user", slow]) as srv:
            def least(name):
                times = []
                for _ in range(3):
                    start = time.monotonic()
                    self.login(srv, name, "wrong")
                    times.append(time.monotonic() - start)
                return min(times)
            known, unknown = least("ann"), least("nobody")
            self.assertGreater(unknown, known / 3, "an unknown name is answered faster: %.3f s, a known one %.3f s" % (unknown, known))

    def test_bad_requests(self):
        with self.server() as srv:
            for body in (None, {}, {"username": "ann"}, {"password": "x"}, {"username": 1, "password": 2}, [1]):
                st, _, b = self.call(srv, "POST", "/login", body)
                self.assertEqual(st, 400, body)
            self.assertEqual(self.call(srv, "GET", "/login")[0], 405)
            self.assertEqual(self.call(srv, "GET", "/nothing")[0], 404)

    def test_forged_tampered_and_expired_cookies(self):
        with self.server() as srv:
            _, h, b = self.login(srv)
            sid = h["Set-Cookie"].split(";")[0]
            body, mac = sid[4:].split(".")
            data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            data["user"] = "admin"
            forged = "sid=" + b64u(json.dumps(data).encode()) + "." + mac
            for c in (forged, "sid=" + body + ".00", "sid=garbage", "sid=", "other=1", sid + "x"):
                self.assertEqual(self.call(srv, "GET", "/me", headers={"Cookie": c})[0], 401, c)
            self.assertEqual(self.call(srv, "GET", "/me", headers={"Cookie": sid})[0], 200)
        with self.server(ttl="2") as srv:                   # a real expiry
            _, h, _ = self.login(srv)
            sid = h["Set-Cookie"].split(";")[0]
            self.assertEqual(self.call(srv, "GET", "/me", headers={"Cookie": sid})[0], 200)
            time.sleep(3)
            self.assertEqual(self.call(srv, "GET", "/me", headers={"Cookie": sid})[0], 401)

    def test_a_cookie_of_another_server_secret_is_refused(self):
        with self.server() as srv:
            _, h, _ = self.login(srv)
            sid = h["Set-Cookie"].split(";")[0]
        with A.Server(self.elf, ["--secret", "a-completely-different-secret", "--user", self.users[0], "--insecure-cookie"]) as other:
            self.assertEqual(self.call(other, "GET", "/me", headers={"Cookie": sid})[0], 401)

    def test_failure_limit_returns_429_and_is_per_user(self):
        with self.server() as srv:
            for _ in range(3):
                self.assertEqual(self.login(srv, "ann", "wrong")[0], 401)
            st, h, _ = self.login(srv, "ann", "ann-password")           # even the right password is refused while locked
            self.assertEqual((st, h.get("Retry-After")), (429, "60"))
            self.assertEqual(self.login(srv, "bob", "bob-password")[0], 200)

    def test_hash_subcommand_makes_records_python_accepts(self):
        r = subprocess.run([str(self.elf), "hash", "s3cret", "40"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        kind, it, salt, h = r.stdout.strip().split("$")
        self.assertEqual(h, hashlib.pbkdf2_hmac("sha256", b"s3cret", bytes.fromhex(salt), int(it)).hex())

    def test_startup_requires_a_secret(self):
        r = subprocess.run([str(self.elf), "--port", "0"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--secret", r.stdout)


if __name__ == "__main__":
    unittest.main()

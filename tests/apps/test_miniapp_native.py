"""Tests of examples/apps/miniapp (Telegram Mini App skeleton: page + initData validation) as a native ELF.

The expected values come from Python's hmac/hashlib implementing the documented algorithm (secret_key = HMAC_SHA256("WebAppData", bot_token),
hash = hex(HMAC_SHA256(secret_key, data_check_string))) - the vectors are computed here, not copied from the YumiScript code.  The token is a fake.
Run: python3 -m unittest discover -s tests/apps -p test_miniapp_native.py -v"""
import hashlib
import hmac
import json
import random
import socket
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

import appsupport as A

APP = "examples/apps/miniapp/miniapp.yus"
TOKEN = "1234567890:AAFAKE_tokenForTestsOnly_not_a_secret"
USER = {"id": 279058397, "first_name": "Ann", "last_name": "Lee", "username": "ann", "language_code": "en"}


def make_init_data(fields, token=TOKEN, quote=urllib.parse.quote, order=None):
    items = dict(fields)
    dcs = "\n".join("%s=%s" % (k, items[k]) for k in sorted(items))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    items["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    keys = list(items) if order is None else order(list(items))
    return "&".join("%s=%s" % (quote(k, safe=""), quote(str(items[k]), safe="")) for k in keys)


def fields(now=None, user=USER, **extra):
    f = {"auth_date": str(int(now if now is not None else time.time())), "query_id": "AAHdF6IQAAAAAN0XohDhrOrc", "chat_type": "private", "chat_instance": "-1234567890"}
    if user is not None:
        f["user"] = user if isinstance(user, str) else json.dumps(user, separators=(",", ":"), ensure_ascii=False)
    f.update(extra)
    return f


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(APP)
        cls.srv = A.Server(cls.elf, ["--port", 0, "--token", TOKEN, "--max-age", 3600, "--timeout-ms", 1500])
        cls.base = cls.srv.base

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def auth(self, init_data, method="POST", path="/api/auth", header=None):
        req = urllib.request.Request(self.base + path, method=method, headers={"Authorization": header if header is not None else "tma " + init_data})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw or b"null")
            except ValueError:
                return e.code, raw.decode()

    def ok(self, init_data, **kw):
        st, body = self.auth(init_data, **kw)
        self.assertEqual(st, 200, body)
        self.assertTrue(body["ok"])
        return body

    def rejected(self, init_data, error=None, **kw):
        st, body = self.auth(init_data, **kw)
        self.assertEqual(st, 401, (init_data[:100], body))
        self.assertFalse(body["ok"])
        if error:
            self.assertIn(error, body["error"], init_data[:100])


class TestValidation(Base):
    def test_valid_data(self):
        now = int(time.time())
        body = self.ok(make_init_data(fields(now)))
        self.assertEqual(body["user"], USER)
        self.assertEqual(body["auth_date"], now)

    def test_both_url_encodings_and_any_field_order(self):
        f = fields(user=dict(USER, first_name="Анна Ли+1 & co = x"))
        for quote in (urllib.parse.quote, urllib.parse.quote_plus):
            self.assertEqual(self.ok(make_init_data(f, quote=quote))["user"]["first_name"], "Анна Ли+1 & co = x")
        rng = random.Random(3)
        for _ in range(5):
            self.ok(make_init_data(f, order=lambda ks: rng.sample(ks, len(ks))))

    def test_ascii_escaped_json_and_other_fields(self):
        user = dict(USER, first_name="Zoë \u4e2d", is_premium=True, photo_url="https://t.me/i/userpic/320/x.svg")
        for ensure_ascii in (True, False):
            u = json.dumps(user, ensure_ascii=ensure_ascii)
            body = self.ok(make_init_data(fields(user=u, start_param="ref-42", signature="c2lnbmF0dXJlLWJ5dGVz", can_send_after="10")))
            self.assertEqual(body["user"], user)

    def test_data_without_user_is_valid(self):
        body = self.ok(make_init_data(fields(user=None)))
        self.assertIsNone(body["user"])

    def test_get_me_endpoint(self):
        body = self.ok(make_init_data(fields()), method="GET", path="/api/me")
        self.assertEqual(body["user"]["id"], USER["id"])

    def test_tampering_is_rejected(self):
        now = int(time.time())
        good = fields(now)
        base = make_init_data(good)
        # every field changed after signing
        for k in good:
            parts = dict(urllib.parse.parse_qsl(base))
            parts[k] = parts[k] + "x"
            self.rejected(urllib.parse.urlencode(parts, quote_via=urllib.parse.quote), "hash mismatch")
        # a field removed, a field added
        parts = dict(urllib.parse.parse_qsl(base))
        del parts["chat_type"]
        self.rejected(urllib.parse.urlencode(parts), "hash mismatch")
        parts = dict(urllib.parse.parse_qsl(base))
        parts["is_admin"] = "1"
        self.rejected(urllib.parse.urlencode(parts), "hash mismatch")
        # signed with another token
        self.rejected(make_init_data(good, token="999:OTHER"), "hash mismatch")
        # user id swapped for another user, hash kept
        parts = dict(urllib.parse.parse_qsl(base))
        parts["user"] = json.dumps(dict(USER, id=1))
        self.rejected(urllib.parse.urlencode(parts), "hash mismatch")

    def test_hash_format_problems(self):
        base = make_init_data(fields())
        h = dict(urllib.parse.parse_qsl(base))["hash"]
        parts = [p for p in base.split("&") if not p.startswith("hash=")]
        join = lambda extra: "&".join(parts + extra)
        self.rejected(join([]), "no hash")
        self.rejected(join(["hash=" + h.upper()]), "malformed hash")
        self.rejected(join(["hash=" + h[:-1]]), "malformed hash")
        self.rejected(join(["hash=" + h + "0"]), "malformed hash")
        self.rejected(join(["hash="]), "malformed hash")
        self.rejected(join(["hash=" + "g" * 64]), "malformed hash")
        self.rejected(join(["hash=" + h, "hash=" + h]), "duplicate field hash")

    def test_malformed_data(self):
        self.rejected("", "send Authorization")      # "tma " is trimmed to nothing by the HTTP parser: no initData at all
        for bad in ("novalue", "a=b&c", "=v", "a=b&&c=d", "a=%zz", "a=%", "a=b&a=c", "hash=" + "0" * 64, "&", "a=\u00e9"):
            self.rejected(bad)
        self.rejected("x=" + "y" * 9000, "too long")

    def test_freshness(self):
        now = int(time.time())
        self.ok(make_init_data(fields(now - 3000)))                         # inside the 3600 s window
        self.rejected(make_init_data(fields(now - 3700)), "expired")
        self.rejected(make_init_data(fields(now - 10 ** 6)), "expired")
        self.rejected(make_init_data(fields(now + 1000)), "future")
        self.ok(make_init_data(fields(now + 100)))                           # small clock skew is tolerated
        self.rejected(make_init_data({k: v for k, v in fields(now).items() if k != "auth_date"}), "no auth_date")
        for bad in ("abc", "-5", "1.5", "", "9" * 20, "0x10"):
            self.rejected(make_init_data(fields(auth_date=bad)), "auth_date")

    def test_user_shape(self):
        self.rejected(make_init_data(fields(user="not json")), "user is not valid JSON")
        self.rejected(make_init_data(fields(user="[1,2]")), "integer id")
        self.rejected(make_init_data(fields(user={"first_name": "x"})), "integer id")
        self.rejected(make_init_data(fields(user={"id": "123"})), "integer id")
        self.rejected(make_init_data(fields(user={"id": 1.5})), "integer id")

    def test_authorization_header_forms(self):
        good = make_init_data(fields())
        self.rejected(good, header="Bearer " + good)
        self.rejected(good, header="tma")
        self.rejected(good, header="TMA " + good)
        self.rejected(good, header="tma ")
        st, body = self.auth(good, header="tma " + good)
        self.assertEqual(st, 200)
        # no header at all
        req = urllib.request.Request(self.base + "/api/auth", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 401)

    def test_methods_and_paths(self):
        good = make_init_data(fields())
        st, _ = self.auth(good, method="GET", path="/api/auth")
        self.assertEqual(st, 405)
        st, _ = self.auth(good, method="POST", path="/api/me")
        self.assertEqual(st, 405)
        st, _ = self.auth(good, path="/api/nothing")
        self.assertEqual(st, 404)

    def test_random_vectors_validate_and_single_byte_mutations_do_not(self):
        rng = random.Random(2026)
        alphabet = "abcXYZ019 _-+&=%/\u00e9\u4e2d\U0001F600\"'\\<>\n\t"
        for i in range(25):
            f = fields(user=dict(USER, first_name="".join(rng.choice(alphabet) for _ in range(rng.randrange(1, 12))), id=rng.randrange(1, 10 ** 12)))
            for _ in range(rng.randrange(0, 4)):
                f["f%d" % rng.randrange(100)] = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 15)))
            data = make_init_data(f, quote=urllib.parse.quote if i % 2 else urllib.parse.quote_plus)
            self.ok(data)
            # flip one character of the encoded string: unless it still decodes to the same fields, it must be refused
            pos = rng.randrange(len(data))
            mutated = data[:pos] + rng.choice("0123456789abcdefg%&=+") + data[pos + 1:]
            try:
                same = urllib.parse.parse_qsl(mutated, strict_parsing=True, keep_blank_values=True) == urllib.parse.parse_qsl(data, strict_parsing=True, keep_blank_values=True)
            except ValueError:
                same = False
            if not same:
                st, _ = self.auth(mutated)
                self.assertEqual(st, 401, mutated)


class TestPage(Base):
    def test_page_is_served_with_escaped_values_and_no_secret(self):
        with urllib.request.urlopen(self.base + "/", timeout=10) as r:
            body = r.read().decode()
            self.assertEqual(r.headers["Content-Type"], "text/html; charset=utf-8")
        self.assertIn("<title>Mini App skeleton</title>", body)
        self.assertIn("telegram-web-app.js", body)
        self.assertIn("data-load=\"/api/me\"", body)
        self.assertIn("<li>Server-side initData validation</li>", body)
        self.assertNotIn(TOKEN, body)
        self.assertNotIn("{{", body)
        self.assertNotIn("{%", body)

    def test_oversize_authorization_header_is_431_and_server_survives(self):
        s = socket.create_connection(("127.0.0.1", self.srv.port), timeout=5)
        s.sendall(b"POST /api/auth HTTP/1.1\r\nHost: x\r\nAuthorization: tma " + b"a" * 20000 + b"\r\n\r\n")
        out = b""
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
        s.close()
        self.assertTrue(out.startswith(b"HTTP/1.1 431"), out[:50])
        self.assertEqual(urllib.request.urlopen(self.base + "/health", timeout=10).status, 200)

    def test_token_is_required(self):
        import subprocess
        r = subprocess.run([str(self.elf)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--token is required", r.stdout)


if __name__ == "__main__":
    unittest.main()

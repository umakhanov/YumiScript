"""web.login_with: login with Google, Telegram and Apple (all OpenID Connect), against an imitator that runs here.  Google and Telegram themselves were never asked: NOT MEASURED.
The imitator checks what a service checks (the address of the way back, PKCE, the secret) and tells every kind of lie; nobody gets in with one of them.
Run:  cd tests/apps && python3 -m unittest test_login       (the last test wants Chromium and Playwright; a skip is not a pass)"""
import base64
import hashlib
import hmac
import html
import http.client
import http.server
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, unquote, urlencode, urlsplit

import appsupport as A

CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
# id -> secret; the number is the "bot" of Telegram
CLIENTS = {"client one": "s&cret", "7700": "t:g/+ secret", "com.example.shop": None}
SITE = '''let app = web.app()
let own = cli.args()[0]
web.csp(app, "default-src 'self'")
fn told(work) {
    try {
        work()
        return "taken"
    } catch e { return e.message }
}
print(told(fn() => web.login_with(app, "google", "a", "b", fn(req, p) => null)))
web.about(app, own)
print(told(fn() => web.login_with(app, "google", "", "b", fn(req, p) => null)))
print(told(fn() => web.login_with(app, "other", "a", "b", fn(req, p) => null)))
print(told(fn() => web.login_with(app, "other", "a", "b", fn(req, p) => null, options = {"issuer": "http://id.example"})))
print(told(fn() => web.login_with(app, "telegram", "@my_bot", "b", fn(req, p) => null)))
print(told(fn() => web.login_with(app, "telegram", "1", "b", fn(req, p) => null, options = {"scope": "openid phone"})))
fn enter(req, person) {
    web.session_set(req, "who", person)
    if person["name"] == "Picky" { return web.redirect("/picky") }
    if person["name"] == "Page" { return web.text("a page of its own") }
}
web.login_with(app, "google", id = "client one", secret = secrets.secret("s&cret"), done = enter, options = {"issuer": cli.args()[1]})
web.login_with(app, "telegram", id = "7700", secret = cli.args()[2], done = enter, failed = fn(req, why) => web.text("my page: " + why, 401), options = {"issuer": cli.args()[1], "scope": "openid profile phone"})
print(told(fn() => web.login_with(app, "apple", "com.example.shop", "words", fn(req, p) => null)))
print(told(fn() => web.apple_secret("TEAM", "KEY1234567", cli.args()[4])))
print(told(fn() => web.apple_secret("TEAM123456", "KEY1234567", "no-such-file.p8")))
print(told(fn() => web.apple_secret("TEAM123456", "KEY1234567", "-----BEGIN PRIVATE KEY-----\\nAAAA\\n-----END PRIVATE KEY-----")))
print(web.apple_secret("TEAM123456", "KEY1234567", cli.args()[4]))
web.login_with(app, "apple", id = "com.example.shop", secret = web.apple_secret("TEAM123456", "KEY1234567", cli.args()[4]), done = enter, options = {"issuer": cli.args()[1]})
web.get(app, "/", fn(req) => web.json({"who": web.session_get(req, "who")}))
web.get(app, "/picky", fn(req) => web.json({"picky": web.session_get(req, "who")}))
web.get(app, "/cart", fn(req) => web.json({"cart": web.session_get(req, "who")}))
web.get(app, "/before", fn(req) {
    web.session_set(req, "old", 1)
    return web.text("ok")
})
web.run(app, int(cli.args()[3]))
'''
b64 = lambda data: base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def prime(rng, bits):
    while True:
        n = rng.getrandbits(bits) | 1 | 3 << (bits - 2)
        if all(n % p for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31)) and n % 65537 != 1 and all(pow(a, n - 1, n) == 1 for a in (2, 3, 5)): return n


class Key:
    def __init__(self, seed, bits=2048):
        rng = random.Random(seed)
        p, q = prime(rng, bits // 2), prime(rng, bits // 2)
        self.n, self.d, self.size, self.kid = p * q, pow(65537, -1, (p - 1) * (q - 1)), bits // 8, f"key{seed}"

    def block(self, text, prefix=bytes.fromhex("3031300d060960864801650304020105000420")):
        tail = prefix + hashlib.sha256(text).digest()
        return b"\0\1" + b"\xff" * (self.size - 3 - len(tail)) + b"\0" + tail

    def sign(self, text, block=None): return pow(int.from_bytes(block or self.block(text), "big"), self.d, self.n).to_bytes(self.size, "big")

    def public(self): return {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": self.kid, "n": b64(self.n.to_bytes(self.size, "big")), "e": "AQAB"}


CURVE = 2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
BASE = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296, 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def plus(a, b):
    if a is None or b is None: return a or b
    if a[0] == b[0] and (a[1] + b[1]) % CURVE == 0: return None
    slope = ((3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, CURVE) if a == b else (b[1] - a[1]) * pow(b[0] - a[0], -1, CURVE)) % CURVE
    x = (slope * slope - a[0] - b[0]) % CURVE
    return x, (slope * (a[0] - x) - a[1]) % CURVE


def times(k, p):
    out = None
    while k:
        if k & 1: out = plus(out, p)
        p, k = plus(p, p), k >> 1
    return out


class Curve:
    """a key of P-256 in plain numbers: what Apple's developer has, and what a service with ES256 has"""
    def __init__(self, seed):
        self.secret, self.kid = random.Random(seed).randrange(1, ORDER), f"curve{seed}"
        self.point = times(self.secret, BASE)

    def public(self): return {"kty": "EC", "crv": "P-256", "use": "sig", "alg": "ES256", "kid": self.kid, "x": b64(self.point[0].to_bytes(32, "big")), "y": b64(self.point[1].to_bytes(32, "big"))}

    def sign(self, text):
        k = random.randrange(1, ORDER)
        r_ = times(k, BASE)[0] % ORDER
        return r_.to_bytes(32, "big") + (pow(k, -1, ORDER) * (int(hashlib.sha256(text).hexdigest(), 16) + r_ * self.secret) % ORDER).to_bytes(32, "big")

    def right(self, text, mark):
        r_, v = int.from_bytes(mark[:32], "big"), pow(int.from_bytes(mark[32:], "big"), -1, ORDER)
        return plus(times(int(hashlib.sha256(text).hexdigest(), 16) * v % ORDER, BASE), times(r_ * v % ORDER, self.point))[0] % ORDER == r_

    def pem(self):
        inner = bytes.fromhex("30250201010420") + self.secret.to_bytes(32, "big")
        return "-----BEGIN PRIVATE KEY-----\n" + base64.encodebytes(bytes.fromhex("3041020100301306072a8648ce3d020106082a8648ce3d0301070427") + inner).decode() + "-----END PRIVATE KEY-----"


def unb64(text): return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Service(http.server.BaseHTTPRequestHandler):
    keys, lie, codes, seen, person, ways, first, notes = [], {}, {}, [], {}, [], True, []

    def log_message(self, *a): pass

    def send(self, data, status=200, **headers):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        for k, v in headers.items(): self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    @property
    def issuer(self): return f"http://localhost:{self.server.server_port}"

    def do_GET(self):
        place, S = urlsplit(self.path), type(self)
        S.seen.append(place.path)
        if place.path == "/.well-known/openid-configuration":
            self.send({"issuer": self.issuer, "authorization_endpoint": self.issuer + "/auth", "token_endpoint": self.issuer + "/token", "jwks_uri": self.issuer + "/keys", "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"], **S.lie.get("facts", {})})
        elif place.path == "/keys": self.send({"keys": [k.public() for k in S.keys]})
        elif place.path == "/auth":
            q = dict(parse_qsl(place.query, strict_parsing=True))
            assert q["response_type"] == "code" and q["code_challenge_method"] == "S256" and q["scope"] == {"client one": "openid email profile", "7700": "openid profile phone", "com.example.shop": "openid name email"}[q["client_id"]] and len(q["state"]) >= 32 and len(q["nonce"]) >= 32, q
            code = f"c{len(S.codes)}/+ &"
            S.codes[code] = q
            if q["client_id"] == "com.example.shop":
                # Apple sends a page with a form that sends itself, and the name only the first time
                assert q["response_mode"] == "form_post", q
                form = {"state": q["state"], "code": code, **({"user": json.dumps({"name": {"firstName": "Анна", "lastName": "O'Neil & <b>"}, "email": "mine@other.example"})} if S.first else {})}
                hidden = "".join('<input type="hidden" name="%s" value="%s">' % (k, html.escape(v)) for k, v in form.items())
                return self.send(f'<!doctype html><meta charset="utf-8"><form method="post" action="{q["redirect_uri"]}">{hidden}</form><script>document.forms[0].submit()</script>'.encode(), **{"Content-Type": "text/html"})
            self.send(b"", 302, Location=q["redirect_uri"] + "?" + urlencode({"state": q["state"], "code": code}))
        else: self.send({}, 404)

    def do_POST(self):
        S = type(self)
        form = dict(parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        q = S.codes.pop(form["code"], None)
        who = [form.get("client_id"), form.get("client_secret")]
        if self.headers["Authorization"]:
            assert "client_secret" not in form, "one way only"
            who = [unquote(x) for x in base64.b64decode(self.headers["Authorization"].removeprefix("Basic ")).decode().split(":")]
        if who[0] == "com.example.shop":
            # the secret is a note signed by the developer
            head, body, mark = who[1].split(".")
            note = json.loads(unb64(head)), json.loads(unb64(body))
            S.notes.append(note)
            who[1] = None if self.server.developer.right(f"{head}.{body}".encode(), unb64(mark)) else "forged"
        S.ways.append("header" if self.headers["Authorization"] else "form")
        good = q and form["grant_type"] == "authorization_code" and form["redirect_uri"] == q["redirect_uri"] and who == [q["client_id"], CLIENTS[q["client_id"]]] \
            and b64(hashlib.sha256(form["code_verifier"].encode()).digest()) == q["code_challenge"] and len(form["code_verifier"]) >= 43
        if not good: return self.send({"error": "invalid_grant"}, 400)
        now = int(time.time())
        claims = {"iss": self.issuer, "aud": q["client_id"], "sub": "42", "iat": now, "exp": now + 3600, "nonce": q["nonce"], "name": "Ann", "email": "a@b.c", "email_verified": True, "picture": "https://x.y/a.png", **S.person, **S.lie.get("claims", {})}
        claims = {k: v for k, v in claims.items() if v is not None}
        head = {"alg": "RS256", "kid": S.keys[0].kid, **S.lie.get("head", {})}
        text = b64(json.dumps(head).encode()) + "." + b64(json.dumps(claims).encode())
        token = S.lie["token"](text) if "token" in S.lie else text + "." + b64(S.keys[0].sign(text.encode()))
        self.send({"access_token": "x", "id_token": token} if token is not None else {"access_token": "x"})


class Login(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-login-")
        cls.addClassCleanup(held.cleanup)
        cls.first, cls.other = Key(1), Key(2)
        cls.service = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Service)
        threading.Thread(target=cls.service.serve_forever, daemon=True).start()
        cls.addClassCleanup(lambda: (cls.service.shutdown(), cls.service.server_close()))
        cls.curve, cls.service.developer = Curve(3), Curve(4)
        cls.key_file = Path(held.name) / "AuthKey_KEY1234567.p8"
        cls.key_file.write_text(cls.service.developer.pem())
        source = Path(held.name) / "site.yus"
        source.write_text(SITE, encoding="utf-8")
        done = subprocess.run(A.compiler_command(source, source.with_suffix("")), capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.program = source.with_suffix("")

    def setUp(self):
        Service.keys, Service.lie, Service.codes, Service.seen, Service.person, Service.ways, Service.first, Service.notes = [self.first], {}, {}, [], {}, [], True, []
        with http.server.socketserver.TCPServer(("127.0.0.1", 0), None) as free: self.port = free.server_address[1]
        self.site = f"http://127.0.0.1:{self.port}"
        self.log = tempfile.TemporaryFile("w+")
        self.addCleanup(self.log.close)
        self.process = subprocess.Popen([self.program, self.site, f"http://localhost:{self.service.server_port}", CLIENTS["7700"], str(self.port), str(self.key_file)], stdout=subprocess.PIPE, stderr=self.log, text=True)
        self.addCleanup(lambda one=self.process: (one.kill(), one.communicate()))
        self.said = [self.process.stdout.readline().strip() for _ in range(12)]
        self.jar = {}

    def ask(self, url, jar=None, port=None):
        """a request with the cookies of a browser that came from another site: only those that are Lax"""
        jar = self.jar if jar is None else jar
        place = urlsplit(url)
        c = http.client.HTTPConnection("127.0.0.1", place.port or self.port, timeout=20)
        own = (place.port or self.port) == self.port
        c.request("GET", (place.path or "/") + ("?" + place.query if place.query else ""), headers={"Cookie": "; ".join(f"{k}={v}" for k, v in jar.items())} if own and jar else {})
        answer = c.getresponse()
        body = answer.read().decode()
        for line in answer.headers.get_all("Set-Cookie") or []:
            k, v = line.split(";")[0].split("=", 1)
            if "Max-Age=0" in line: jar.pop(k, None)
            else: jar[k] = v
        c.close()
        return answer.status, answer.headers, body

    def login(self, start="/login/google", change=lambda url: url):
        status, headers, _ = self.ask(start)
        self.assertEqual(status, 303)
        status, headers, _ = self.ask(headers["Location"])
        return self.ask(change(headers["Location"]))

    def who(self): return json.loads(self.ask("/")[2])["who"]

    def words(self):
        self.log.seek(0)
        return self.log.read()

    def refused(self, why, **lie):
        Service.lie = lie
        self.jar = {}
        status, headers, body = self.login()
        self.assertEqual(status, 403, body)
        self.assertIn(why, self.words().splitlines()[-1])
        self.assertNotIn(why, body)
        self.assertIsNone(self.who())
        self.assertNotIn("s&cret", self.words() + body)

    def test_mistakes_are_said_at_the_start(self):
        self.assertEqual(self.said[:6], ['say the address of the site first: web.about(app, "https://example.com")', "id and secret are empty: google gives them to you",
                                         'for other say who it is: options = {"issuer": "https://..."}', 'for other say who it is: options = {"issuer": "https://..."}',
                                         "for telegram id is the number that @BotFather shows under Login Widget, and secret stands beside it", "the scope of telegram needs openid and profile"])
        self.assertIn("for apple secret is web.apple_secret(", self.said[6])
        self.assertIn("ten letters and digits", self.said[7])
        self.assertIn("there is no file no-such-file.p8", self.said[8])
        self.assertIn("this is not the key that Apple gives", self.said[9])
        self.assertNotIn("PRIVATE", self.said[10])
        self.assertNotIn("apple", self.said[10])

    def test_somebody_comes_in(self):
        self.ask("/before")
        before = dict(self.jar)
        status, headers, body = self.login("/login/google?to=/cart")
        self.assertEqual(status, 200)
        self.assertIn('content="0;url=/cart"', body)
        self.assertNotIn("yumiscript_login", self.jar)
        self.assertNotEqual(self.jar["yumiscript_sid"], before["yumiscript_sid"], "a new session")
        self.assertEqual(self.who(), {"id": "42", "name": "Ann", "email": "a@b.c", "picture": "https://x.y/a.png", "service": "google"})
        self.assertIsNone(json.loads(self.ask("/", before)[2])["who"], "the old session does not know")

    def test_the_answer_of_the_program(self):
        Service.person = {"name": "Picky"}
        self.assertIn('content="0;url=/picky"', self.login()[2])
        Service.person = {"name": "Page"}
        self.assertEqual(self.login()[2], "a page of its own")

    def test_only_places_of_this_site(self):
        for to in ("//evil.example", "https://evil.example", "/%2f/evil", "/\\evil", "javascript:x", "/a\"><script>", ""):
            with self.subTest(to): self.assertRegex(self.login("/login/google?" + urlencode({"to": to}))[2], r'content="0;url=/">|content="0;url=/a&quot;')

    def test_an_address_nobody_proved(self):
        for told in (False, None, "no"):
            Service.person = {"email_verified": told, "picture": "javascript:x"}
            self.login()
            self.assertEqual((self.who()["email"], self.who()["picture"]), ("", ""))

    def test_lies_of_a_token(self):
        now = int(time.time())
        first, other = self.first, self.other
        secret = lambda text: text + "." + b64(hmac.new(json.dumps(first.public()).encode(), text.encode(), hashlib.sha256).digest())
        for why, lie in (("no ID token", {"token": lambda t: None}), ("cannot be read", {"token": lambda t: t}), ("cannot be read", {"token": lambda t: "a.b.c"}), ("not signed with RS256", {"head": {"alg": "none"}, "token": lambda t: t + "."}),
                         ("not signed with RS256", {"head": {"alg": "HS256"}, "token": secret}), ("not signed with RS256", {"head": {"crit": ["b64"]}}), ("does not have", {"head": {"kid": "nobody"}}),
                         ("signature", {"token": lambda t: t + "." + b64(other.sign(t.encode()))}), ("signature", {"token": lambda t: t + "." + b64(b"\0" * 256)}), ("signature", {"token": lambda t: t + "." + b64(first.sign(b"other"))}),
                         ("signature", {"token": lambda t: t + "." + b64(b"\0" + first.sign(t.encode()))}), ("signature", {"token": lambda t: t + "." + b64((int.from_bytes(first.sign(t.encode()), "big") + first.n).to_bytes(257, "big"))}),
                         ("signature", {"token": lambda t: t + "." + b64(first.sign(b"", b"\0\1\xff\xff\xff\xff\xff\xff\xff\xff\0" + first.block(t.encode())[-51:] + b"\7" * 194))}),
                         ("somebody else", {"claims": {"iss": "http://localhost:1"}}), ("somebody else", {"claims": {"iss": None}}), ("another program", {"claims": {"aud": "client two"}}), ("another program", {"claims": {"aud": None}}),
                         ("another program", {"claims": {"aud": ["client one", "client two"]}}), ("another program", {"claims": {"azp": "client two"}}), ("too old", {"claims": {"exp": now - 100}}), ("too old", {"claims": {"exp": None}}),
                         ("time of", {"claims": {"iat": now + 1000}}), ("time of", {"claims": {"iat": now - 9000}}), ("this login", {"claims": {"nonce": "x"}}), ("this login", {"claims": {"nonce": None}}), ("nobody", {"claims": {"sub": None}}),
                         ("nobody", {"claims": {"sub": 42}})):
            with self.subTest(why, lie=str(lie)[:80]): self.refused(why, **lie)
        self.assertLessEqual(Service.seen.count("/keys"), 5, "strange keys do not make it ask for ever")

    def test_a_token_for_several(self):
        Service.lie = {"claims": {"aud": ["client one", "x"], "azp": "client one"}}
        self.login()
        self.assertEqual(self.who()["id"], "42")

    def test_new_keys_of_the_service(self):
        self.login()
        Service.keys, self.jar = [self.other], {}
        time.sleep(10)
        self.login()
        self.assertEqual(self.who()["id"], "42")

    def test_a_service_that_is_not_itself(self):
        for facts, why in (({"issuer": "https://accounts.google.com"}, "somebody else"), ({"token_endpoint": "http://evil.example/token"}, "no safe address"), ({"jwks_uri": None}, "no safe address")):
            Service.lie = {"facts": facts}
            status, _, body = self.ask("/login/google")
            self.assertEqual(status, 502)
            self.assertIn(why, self.words().splitlines()[-1])

    def test_answers_of_another_login(self):
        state = lambda url: re.sub(r"state=[^&]*", "state=" + "A" * 32, url)
        for change in (state, lambda url: re.sub(r"state=[^&]*&?", "", url), lambda url: re.sub(r"code=[^&]*", "code=other", url), lambda url: re.sub(r"code=[^&]*", "error=access_denied", url), lambda url: url + "&iss=http://evil.example",
                       lambda url: re.sub(r"code=[^&]*", "", url)):
            with self.subTest(change("state=1&code=2")):
                self.jar = {}
                self.assertEqual(self.login(change=change)[0], 403)
                self.assertIsNone(self.who())
        # the victim has no cookie of the login that the attacker began, or one that he made himself
        mine, theirs = {}, {}
        place = self.ask(self.ask("/login/google", mine)[1]["Location"])[1]["Location"]
        self.assertEqual(self.ask(place, theirs)[0], 403)
        packed, mac = mine["yumiscript_login"].split(".")
        for bad in (packed + "." + "0" * 64, packed[:-4] + "AAAA." + mac, packed, "", "."): self.assertEqual(self.ask(place, {"yumiscript_login": bad})[0], 403)
        self.assertEqual(self.ask(place, mine)[0], 200)
        self.assertEqual(self.ask(place, mine)[0], 403, "once only")

    def test_where_the_secret_goes(self):
        """into the form when the service says so, else into the header: that is what a service has to take when it says nothing"""
        for ways, right in ((["client_secret_post"], "form"), (None, "header"), (["client_secret_basic"], "header")):
            with self.subTest(ways):
                self.setUp()                                        # another site: the facts of a service are remembered
                Service.lie = {"facts": {"token_endpoint_auth_methods_supported": ways}}
                for service in ("google", "telegram"):
                    self.jar = {}
                    Service.person = {"id": 7}
                    self.assertEqual(self.login("/login/" + service)[0], 200)
                self.assertEqual(Service.ways, [right, right])

    def test_telegram(self):
        ann = {"id": 7000000000, "sub": "another number", "name": "Анна & Co", "preferred_username": "ann", "picture": "https://t.me/i/a.jpg", "phone_number": "+100", "email": None, "email_verified": None}
        right = {"id": "7000000000", "name": "Анна & Co", "email": "", "picture": "https://t.me/i/a.jpg", "username": "ann", "phone": "+100", "service": "telegram"}
        for change in ({}, {"id": "7000000000"}, {"nonce": None}):          # the page of Telegram does not speak of a nonce
            with self.subTest(change):
                Service.person, self.jar = {**ann, **change}, {}
                self.assertEqual(self.login("/login/telegram")[0], 200)
                self.assertEqual(self.who(), right)
        Service.person, self.jar = {**ann, "preferred_username": None, "phone_number": None, "picture": None}, {}
        self.login("/login/telegram")
        self.assertEqual(self.who(), {**right, "username": "", "phone": "", "picture": ""})
        Service.person = ann
        for why, lie in (("number of the person", {"claims": {"id": None}}), ("number of the person", {"claims": {"id": True}}), ("number of the person", {"claims": {"id": ""}}), ("this login", {"claims": {"nonce": "x"}}), ("this login", {"claims": {"nonce": 5}}),
                         ("another program", {"claims": {"aud": "client one"}}), ("somebody else", {"claims": {"iss": "https://oauth.telegram.org.evil.example"}}), ("not signed with RS256", {"head": {"alg": "ES256"}}),
                         ("signature", {"token": lambda t: t + "." + b64(self.other.sign(t.encode()))}), ("too old", {"claims": {"exp": 1}})):
            with self.subTest(why, lie=str(lie)[:60]):
                Service.lie, self.jar = lie, {}
                status, _, body = self.login("/login/telegram")
                self.assertEqual(status, 401)
                self.assertRegex(body, "^my page: .*" + why)
                self.assertIsNone(self.who())

    def apple(self, origin=None, site="cross-site", **change):
        status, headers, _ = self.ask("/login/apple")
        self.assertEqual(status, 303)
        page = self.ask(headers["Location"])[2]
        form = {k: html.unescape(v) for k, v in re.findall(r'name="(\w+)" value="([^"]*)"', page)}
        form.update(change)
        # the browser comes from the page of Apple: no cookie goes with the form
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request("POST", "/login/apple/back", urlencode({k: v for k, v in form.items() if v is not None}), {"Content-Type": "application/x-www-form-urlencoded", "Origin": origin or f"http://localhost:{self.service.server_port}", "Sec-Fetch-Site": site})
        answer = c.getresponse()
        answer.read()
        c.close()
        self.assertIsNone(answer.headers["Set-Cookie"])
        if answer.status != 303: return answer.status, ""
        self.assertTrue(answer.headers["Location"].startswith("/login/apple/back?"))
        status, _, body = self.ask(answer.headers["Location"])
        return status, body

    def test_apple(self):
        Service.person = {"name": None, "email_verified": "true", "picture": None}
        self.assertEqual(self.apple()[0], 200)
        self.assertEqual(self.who(), {"id": "42", "name": "Анна O'Neil & <b>", "email": "a@b.c", "picture": "", "service": "apple"})
        head, body = Service.notes[0]
        self.assertEqual((head, body["iss"], body["sub"], body["aud"], body["exp"] - body["iat"]), ({"kid": "KEY1234567", "alg": "ES256"}, "TEAM123456", "com.example.shop", "https://appleid.apple.com", 300))
        self.assertLess(abs(body["iat"] - time.time()), 20)
        Service.first, self.jar = False, {}
        self.assertEqual(self.apple()[0], 200)
        self.assertEqual(self.who()["name"], "")
        for user in ("{", "[]", '{"name": 5}', '{"name": {"firstName": 7, "lastName": null}}', "x" * 5000):
            with self.subTest(user=user[:20]):
                self.jar = {}
                self.assertEqual(self.apple(user=user)[0], 200)
                self.assertIn(self.who()["name"], ("", "7"))

    def test_a_form_that_is_not_apples(self):
        for origin in ("https://evil.example", "null", f"http://localhost:{self.service.server_port}.evil.example"): self.assertEqual(self.apple(origin)[0], 403)
        self.assertEqual(self.apple(state="A" * 32)[0], 403)
        self.assertEqual(self.apple(code=None)[0], 403)
        self.assertEqual(self.apple(code=None, error="user_cancelled_authorize")[0], 403)
        self.assertIsNone(self.who())
        # the open door is one address of one site: everywhere else a form of another site is refused as before
        for path, method in (("/login/google/back", "POST"), ("/login/apple", "POST"), ("/", "POST"), ("/login/apple/back", "PUT")):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            c.request(method, path, "a=b", {"Content-Type": "application/x-www-form-urlencoded", "Origin": f"http://localhost:{self.service.server_port}", "Sec-Fetch-Site": "cross-site"})
            self.assertEqual(c.getresponse().status, 403, path)
            c.close()

    def test_es256(self):
        """a service that declares it may sign with P-256; one that does not may not, whatever its token says"""
        curve = self.curve
        ec = {"head": {"alg": "ES256", "kid": curve.kid}, "token": lambda t: t + "." + b64(curve.sign(t.encode()))}
        Service.keys = [self.first, curve]
        self.refused("not signed with RS256", **ec)
        declared = {"facts": {"id_token_signing_alg_values_supported": ["RS256", "ES256"]}}
        self.setUp()
        Service.keys, Service.lie = [self.first, curve], {**ec, **declared}
        self.assertEqual(self.login()[0], 200)
        self.assertEqual(self.who()["id"], "42")
        der = lambda m: bytes([0x30, 68, 2, 32]) + m[:32] + bytes([2, 32]) + m[32:]
        for why, lie in (("signature", {"token": lambda t: t + "." + b64(Curve(9).sign(t.encode()))}), ("signature", {"token": lambda t: t + "." + b64(curve.sign(b"other"))}), ("signature", {"token": lambda t: t + "." + b64(bytes(64))}), ("signature", {"token": lambda t: t + "."}),
                         ("signature", {"token": lambda t: t + "." + b64(der(curve.sign(t.encode())))}), ("signature", {"token": lambda t: t + "." + b64(curve.sign(t.encode()) + b"\0")}), ("does not have", {"head": {"alg": "ES256", "kid": self.first.kid}}),
                         ("does not have", {"head": {"alg": "RS256", "kid": curve.kid}}), ("not signed with RS256 or ES256", {"head": {"alg": "ES384", "kid": curve.kid}}), ("not signed with RS256 or ES256", {"head": {"alg": "none", "kid": curve.kid}}),
                         ("this login", {"claims": {"nonce": "x"}})):
            with self.subTest(why, lie=str(lie)[:60]): self.refused(why, **{**ec, **declared, **lie})
        Service.lie, self.jar = declared, {}
        self.assertEqual(self.login()[0], 200, "RS256 is still taken")

    def test_a_login_of_one_service_is_not_one_of_the_other(self):
        """both services are one imitator here: the cookie of the first is neither sent to the second (its path) nor taken there (its key)"""
        Service.person = {"id": 7}
        place = self.ask(self.ask("/login/google")[1]["Location"])[1]["Location"]
        self.assertEqual(self.ask(place.replace("/login/google/", "/login/telegram/"))[0], 401)

    def test_a_browser(self):
        """the service is another site for the browser (localhost, 127.0.0.1): the cookie of the session has to be there afterwards"""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError: self.skipTest("Playwright is not installed")
        if not CHROME: self.skipTest("no Chromium")
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
            page = browser.new_page()
            page.goto(self.site + "/login/google?to=/cart")
            page.wait_for_url(self.site + "/cart")
            self.assertEqual(json.loads(page.inner_text("body"))["cart"]["name"], "Ann")
            # Apple's way: the page of the other site sends a form
            Service.person = {"name": None}
            page = browser.new_context().new_page()
            page.goto(self.site + "/login/apple?to=/cart")
            page.wait_for_url(self.site + "/cart")
            self.assertEqual(json.loads(page.inner_text("body"))["cart"]["service"], "apple")
            browser.close()


if __name__ == "__main__":
    unittest.main()

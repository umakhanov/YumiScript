"""Messages of a site that come when it is closed: web.notices, web.notice, ui.notices_button (Web Push: RFC 8030, 8188, 8291, 8292).

The service that carries them (Google, Apple, Mozilla) is an imitator here: it checks the name of the sender (VAPID, ES256) and opens the message as the browser would, with an implementation
of P-256, HKDF and AES-GCM in plain Python below, independent of the one in YumiScript.  In Chromium the button, the question of the browser, the worker and the notice are the real ones; only the
way through Google is not: Chromium's own test entrance hands the opened message to the worker.  NOT measured: the real services, a real iPhone.

Run:  cd tests/apps && python3 -m unittest -v test_notices"""
import base64
import hashlib
import hmac
import http.server
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import appsupport

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

SITE = r'''
import std.web as web
import std.ui as ui
import std.database as database
import std.system as system
let app = web.app()
let db = database.open("site.db")
web.csp(app, "default-src 'self'")
fn user(req) {
    let name = req["headers"].get("cookie", "").split("user=")[1:].join("")
    return if name == "" { null } else { name }
}
web.installable(app, "The shop")
web.notices(app, db, "me@example.com", who = user, services = [system.getenv("CARRIER")])
web.get(app, "/", fn(req) => web.page(ui.html("The shop", [ui.title("Shop"), ui.notices_button("Tell me about my order", "No more notices")], {"language": "en", "app": "/app.webmanifest"})))
web.get(app, "/orders/7", fn(req) => web.page(ui.html("Order", ui.text("Order seven"))))
web.get(app, "/say", fn(to = "", text = "Come until 20:00", address = "/orders/7") => web.json({"sent": if to == "" { web.notice_all("Your order is ready", text, address) } else { web.notice(if to == "nobody" { null } else { to }, "Your order is ready", text, address) }}))
web.run(app, 0)
'''

VECTOR = r'''import "selfhost/std/_push.yus" as push
import std.encoding as encoding
fn b(s) { return encoding.unbase64url(s) }
print(encoding.base64url(push.encrypt("When I grow up, I want to be a watermelon", b("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"), b("BTBZMqHH6r4Tts7J_aSIgg"),
    b("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), b("DGv6ra1nlYgDCS1FRnbzlw"))))
'''

# ---- the other side, in plain Python
P = 2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296, 0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def add(p, q):
    if p is None or q is None:
        return p or q
    if p[0] == q[0] and (p[1] + q[1]) % P == 0:
        return None
    k = (3 * p[0] ** 2 - 3) * pow(2 * p[1], -1, P) if p == q else (q[1] - p[1]) * pow(q[0] - p[0], -1, P)
    x = (k * k - p[0] - q[0]) % P
    return x, (k * (p[0] - x) - p[1]) % P


def times(k, p):
    out = None
    while k:
        if k & 1:
            out = add(out, p)
        p, k = add(p, p), k >> 1
    return out


def code(p):
    return b"\x04" + p[0].to_bytes(32, "big") + p[1].to_bytes(32, "big")


def spot(b):
    return int.from_bytes(b[1:33], "big"), int.from_bytes(b[33:], "big")


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def un64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def xtime(a):
    return (a << 1 ^ (0x1B if a & 128 else 0)) & 255


def field(a, b):
    r = 0
    while b:
        r, a, b = r ^ (a if b & 1 else 0), xtime(a), b >> 1
    return r


BOX = []
for i in range(256):
    v = next((x for x in range(256) if field(i, x) == 1), 0)
    BOX.append(v ^ (v << 1 | v >> 7) & 255 ^ (v << 2 | v >> 6) & 255 ^ (v << 3 | v >> 5) & 255 ^ (v << 4 | v >> 4) & 255 ^ 99)


def aes(key, block):
    words, r = [list(key[i:i + 4]) for i in range(0, 16, 4)], 1
    for i in range(4, 44):
        w = words[i - 1]
        if i % 4 == 0:
            w = [BOX[x] for x in w[1:] + w[:1]]
            w[0], r = w[0] ^ r, xtime(r)
        words.append([a ^ b for a, b in zip(words[i - 4], w)])
    s = [a ^ b for a, b in zip(block, sum(words[:4], []))]
    for n in range(1, 11):
        s = [BOX[s[(i + 4 * (i % 4)) % 16]] for i in range(16)]
        if n < 10:
            s = sum([[xtime(c[i]) ^ xtime(c[(i + 1) % 4]) ^ c[(i + 1) % 4] ^ c[(i + 2) % 4] ^ c[(i + 3) % 4] for i in range(4)] for c in (s[j:j + 4] for j in range(0, 16, 4))], [])
        s = [a ^ b for a, b in zip(s, sum(words[4 * n:4 * n + 4], []))]
    return bytes(s)


def gcm_open(key, nonce, sealed):
    data, tag = sealed[:-16], sealed[-16:]
    h, y = int.from_bytes(aes(key, bytes(16)), "big"), 0
    for block in [data[i:i + 16].ljust(16, b"\0") for i in range(0, len(data), 16)] + [bytes(8) + (len(data) * 8).to_bytes(8, "big")]:
        x, v, z = y ^ int.from_bytes(block, "big"), h, 0
        for bit in range(127, -1, -1):
            z ^= v if x >> bit & 1 else 0
            v = v >> 1 ^ (0xE1 << 120 if v & 1 else 0)
        y = z
    assert (y ^ int.from_bytes(aes(key, nonce + b"\0\0\0\1"), "big")).to_bytes(16, "big") == tag, "the tag is wrong"
    return b"".join(bytes(a ^ b for a, b in zip(data[i:i + 16], aes(key, nonce + (i // 16 + 2).to_bytes(4, "big")))) for i in range(0, len(data), 16))


def mac(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def opened(body, secret, auth):
    """what the browser with this secret number reads"""
    salt, size, own, sealed = body[:16], int.from_bytes(body[16:20], "big"), body[21:86], body[86:]
    assert body[20] == 65 and size == 4096 and len(body) <= 4096
    common = times(secret, spot(own))[0].to_bytes(32, "big")
    base = mac(salt, mac(mac(auth, common), b"WebPush: info\0" + code(times(secret, G)) + own + b"\1"))
    words = gcm_open(mac(base, b"Content-Encoding: aes128gcm\0\1")[:16], mac(base, b"Content-Encoding: nonce\0\1")[:12], sealed)
    assert words[-1:] == b"\2"
    return words[:-1]


class Carrier:
    """the service: /p/NAME takes a message for the browser NAME"""
    def __init__(self):
        self.browsers, self.got, self.answers, self.errors = {}, [], {}, []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                name = self.path.rsplit("/", 1)[1]
                waiting = outer.answers.get(name) or []
                status = waiting.pop(0) if waiting else 201
                try:
                    if status == 201:
                        outer.take(name, self.headers, body)
                except Exception as e:
                    outer.errors.append(repr(e))
                    status = 400
                self.send_response(status)
                if status == 429:
                    self.send_header("Retry-After", "1")
                self.send_header("Content-Length", "0")
                self.end_headers()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def browser(self, name, secret):
        self.browsers[name] = secret, hashlib.sha256(name.encode()).digest()[:16]
        return {"endpoint": f"{self.address}/p/{name}", "expirationTime": None, "keys": {"p256dh": b64(code(times(secret, G))), "auth": b64(self.browsers[name][1])}}

    def take(self, name, head, body):
        t, k = re.fullmatch(r"vapid t=([\w.-]+), k=([\w-]+)", head["Authorization"]).groups()
        signed, sign = t.rsplit(".", 1)
        top, claims = [json.loads(un64(x)) for x in signed.split(".")]
        assert top == {"typ": "JWT", "alg": "ES256"}, top
        assert claims["aud"] == self.address and claims["sub"] == "mailto:me@example.com" and 0 < claims["exp"] - time.time() < 86400, claims
        r, s, z = int.from_bytes(un64(sign)[:32], "big"), int.from_bytes(un64(sign)[32:], "big"), int.from_bytes(hashlib.sha256(signed.encode()).digest(), "big")
        i = pow(s, -1, N)
        assert add(times(z * i % N, G), times(r * i % N, spot(un64(k))))[0] % N == r, "the signature is wrong"
        assert head["Content-Encoding"] == "aes128gcm" and int(head["TTL"]) == 86400
        self.key = k
        self.got.append((name, json.loads(opened(body, *self.browsers[name]))))

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Notices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="yumiscript-notices-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, True)
        cls.program = cls.build("site", SITE)

    @classmethod
    def build(cls, name, text):
        (cls.work / f"{name}.yus").write_text(text)
        made = subprocess.run([SEED, "build", cls.work / f"{name}.yus", "-o", cls.work / name, "--profile=v3"], capture_output=True, text=True)
        assert made.returncode == 0, made.stdout + made.stderr
        return cls.work / name

    def setUp(self):
        self.carrier = Carrier()
        self.addCleanup(self.carrier.close)
        self.dir = Path(tempfile.mkdtemp(dir=self.work))
        self.start()

    def start(self):
        errors = open(self.dir / "errors.txt", "a")
        self.addCleanup(errors.close)
        p = subprocess.Popen([self.program], cwd=self.dir, stdout=subprocess.PIPE, stderr=errors, text=True, env={**os.environ, "CARRIER": self.carrier.address, "YUMI_HELPER_DIR": str(appsupport.helper_dir())})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.address = re.search(r"http://[\d.:]+", p.stdout.readline())[0]
        return p

    def post(self, path, body, **head):
        r = urllib.request.Request(self.address + path, json.dumps(body).encode(), {"Content-Type": "application/json", "Origin": self.address, **{k.replace("_", "-"): v for k, v in head.items()}})
        try:
            with urllib.request.urlopen(r, timeout=10) as answer:
                return answer.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    def say(self, query=""):
        with urllib.request.urlopen(self.address + "/say" + query, timeout=30) as answer:
            return json.load(answer)["sent"]

    def test_the_vector_of_the_standard(self):
        for part in ("selfhost/std", "ecosystem"):                             # std._push is not a name for programs
            shutil.copytree(ROOT / part, self.work / "tree" / part, ignore=shutil.ignore_patterns("__pycache__", "*.py"))
        done = subprocess.run([self.build("tree/vector", VECTOR)], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.stdout.strip(), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN", done.stderr)
        self.assertEqual(opened(un64(done.stdout.strip()), int.from_bytes(un64("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"), "big"), un64("BTBZMqHH6r4Tts7J_aSIgg")), b"When I grow up, I want to be a watermelon")

    def test_the_example(self):
        text = (ROOT / "examples/without_javascript/notices.yus").read_text().replace("web.run(app, 8000)", "web.run(app, 0)")
        self.program = self.build("example", text)
        self.start()
        with urllib.request.urlopen(self.address + "/") as answer:
            self.assertIn('data-label="Tell me"', answer.read().decode())
        with urllib.request.urlopen(self.address + "/say") as answer:
            self.assertEqual(answer.read(), b"Sent to 0 browsers")
        with urllib.request.urlopen(self.address + "/service-worker.js") as answer:
            worker = answer.read().decode()
        self.assertTrue("notificationclick" in worker and "caches.open" in worker)      # one worker for both

    def test_who_gets_what(self):
        for name, secret, user in (("ann1", 111, "ann"), ("ann2", 222, "ann"), ("bob", 333, "bob"), ("nobody", 444, "")):
            self.assertEqual(self.post("/_notices", self.carrier.browser(name, secret), Cookie=f"user={user}" if user else "a=b"), 200)
        self.assertEqual(self.say("?to=ann"), 2)
        message = {"title": "Your order is ready", "text": "Come until 20:00", "address": "/orders/7", "picture": ""}
        self.assertEqual((sorted(self.carrier.got, key=str), self.carrier.errors), ([("ann1", message), ("ann2", message)], []))
        self.assertEqual(self.say("?text=" + "%D0%B6" * 1000), 4)              # everybody, also in Russian
        self.assertEqual({m["text"] for _, m in self.carrier.got[2:]}, {"ж" * 1000})
        # a browser that has forgotten the site, one that is asked to wait, one that fails
        self.carrier.answers = {"ann1": [410], "ann2": [429], "bob": [500, 500, 500]}
        self.assertEqual(self.say(), 2)
        self.assertEqual(self.say("?to=ann"), 1)
        self.assertIn("status 500", (self.dir / "errors.txt").read_text())
        self.assertEqual(self.post("/_notices/off", self.carrier.browser("ann2", 222)), 200)
        self.assertEqual(self.say("?to=ann"), 0)
        self.assertEqual(self.carrier.errors, [])

    def test_the_keys_stay(self):
        self.post("/_notices", self.carrier.browser("a", 5))
        self.say()
        before = self.carrier.key
        self.start()
        self.assertEqual((self.say(), self.carrier.key), (1, before))
        with urllib.request.urlopen(self.address + "/_notices") as answer:
            self.assertEqual(json.load(answer), {"key": before})

    def test_what_is_refused(self):
        good = self.carrier.browser("a", 5)
        self.assertEqual(self.post("/_notices", good, Origin="https://evil.example"), 403)
        self.assertEqual(self.post("/_notices", good, Sec_Fetch_Site="cross-site"), 403)
        self.assertEqual(self.post("/_notices", good, Origin="null"), 403)
        for place in ("http://127.0.0.1:22/x", "https://127.0.0.1/x", "https://metadata.internal/x", "https://fcm.googleapis.com.evil.example/x", "https://evil.example/fcm.googleapis.com", "https://fcm.googleapis.com@evil.example/x", "http://fcm.googleapis.com/x",
                      "https://evilpush.apple.com.x/", "ftp://a/x", "https://fcm.googleapis.com/x\n", "https://fcm.googleapis.com/x\nX: y", "", None, 5, "https://fcm.googleapis.com/" + "x" * 1000):
            self.assertEqual(self.post("/_notices", {**good, "endpoint": place}), 400, place)
        for keys in ({}, {"p256dh": good["keys"]["p256dh"]}, {"p256dh": b64(b"\4" + bytes(64)), "auth": good["keys"]["auth"]}, {"p256dh": good["keys"]["p256dh"], "auth": b64(b"short")}, "x"):
            self.assertEqual(self.post("/_notices", {**good, "keys": keys}), 400, keys)
        self.assertEqual(self.post("/_notices", []), 400)
        for place in ("https://fcm.googleapis.com/fcm/send/abc:DEF", "https://updates.push.services.mozilla.com/wpush/v2/abc", "https://web.push.apple.com/abc", "https://db5p.notify.windows.com/w/?token=a%2b"):
            self.assertEqual(self.post("/_notices", {**good, "endpoint": place}), 200, place)
        db = sqlite3.connect(self.dir / "site.db")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT count(*) FROM web_notices").fetchone(), (4,))
        for query in ("?to=nobody", "?to=%20", "?address=//evil.example", "?address=https://evil.example", "?text=" + "a" * 4000):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.say(query)
            caught.exception.close()
        for i in range(30):                                                    # one person does not fill the table
            self.post("/_notices", {**good, "endpoint": f"{self.carrier.address}/p/{i}"}, Cookie="user=ann")
        self.assertEqual(db.execute("SELECT count(*) FROM web_notices WHERE person = 'ann'").fetchone(), (20,))

    def test_guests_do_not_fill_the_table(self):
        good = self.carrier.browser("a", 5)
        self.assertEqual(self.post("/_notices", {**good, "endpoint": "https://ok.push.apple.com/first"}), 200)
        said = [self.post("/_notices", {**good, "endpoint": f"https://fcm.googleapis.com/{i}"}) for i in range(320)]
        self.assertEqual(said, [200] * 299 + [429] * 21)
        self.assertEqual(self.post("/_notices", {**good, "endpoint": "https://ok.push.apple.com/first"}), 200)       # a browser that is known comes again
        self.assertEqual(self.post("/_notices", good, Cookie="user=ann"), 200)                                        # and who is known comes too

    @unittest.skipUnless(CHROME and sync_playwright, "needs Playwright and Chromium")
    def test_in_the_browser(self):
        keys = self.carrier.browser("chrome", 777)
        with tempfile.TemporaryDirectory(dir=self.work) as profile, sync_playwright() as play:
            context = play.chromium.launch_persistent_context(profile, executable_path=CHROME, args=["--no-sandbox"], headless=True)
            context.add_init_script("""window.asked = 0; const ask = Notification.requestPermission.bind(Notification); Notification.requestPermission = () => { window.asked++; return ask(); };
                let mine = JSON.parse(localStorage.getItem("test-sub") || "null"); const wrap = (s) => s && { ...s, toJSON: () => s, unsubscribe: async () => { localStorage.removeItem("test-sub"); mine = null; return true; } };
                PushManager.prototype.getSubscription = async () => wrap(mine);
                PushManager.prototype.subscribe = async (o) => { if (!o.userVisibleOnly || o.applicationServerKey.length !== 65 || o.applicationServerKey[0] !== 4) throw new Error("wrong options"); mine = %s; localStorage.setItem("test-sub", JSON.stringify(mine)); return wrap(mine); };""" % json.dumps(keys))
            page = context.new_page()
            problems = []
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
            page.goto(self.address + "/")
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("window.asked"), 0)                 # nobody is asked before the press
            page.click("text=Tell me about my order")                          # and who says no hears where to change it
            page.wait_for_selector("text=Notices are forbidden for this site")
            context.grant_permissions(["notifications"], origin=self.address)
            page.reload()
            page.click("text=Tell me about my order")
            page.wait_for_selector("button:text('No more notices')")
            self.assertEqual(page.get_attribute(".notices button", "aria-pressed"), "true")
            self.assertEqual(self.say(), 1)
            # the message as the browser opened it goes to the real worker of the site
            cdp = context.new_cdp_session(page)
            found = []
            cdp.on("ServiceWorker.workerRegistrationUpdated", lambda e: found.extend(e["registrations"]))
            cdp.send("ServiceWorker.enable")
            page.wait_for_timeout(500)
            cdp.send("ServiceWorker.deliverPushMessage", {"origin": self.address, "registrationId": found[0]["registrationId"], "data": json.dumps(self.carrier.got[-1][1])})
            shown = "async () => (await (await navigator.serviceWorker.getRegistration()).getNotifications()).map((n) => [n.title, n.body, n.data])"
            for _ in range(50):
                if page.evaluate(shown):
                    break
                page.wait_for_timeout(100)
            self.assertEqual(page.evaluate(shown), [["Your order is ready", "Come until 20:00", "/orders/7"]])
            page.reload()                                                      # it knows that it was agreed
            page.click("button:text('No more notices')")
            page.wait_for_selector("text=Tell me about my order")
            self.assertEqual(self.say(), 0)
            self.assertEqual(problems, [])
            # an iPhone whose site is not on the home screen has no PushManager
            phone = play.chromium.launch(executable_path=CHROME, args=["--no-sandbox"]).new_context(user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1", locale="en-US")
            phone.add_init_script("delete window.PushManager")
            page = phone.new_page()
            page.goto(self.address + "/")
            page.click("text=Tell me about my order")
            page.wait_for_selector("text=Add to Home Screen")


if __name__ == "__main__":
    unittest.main()

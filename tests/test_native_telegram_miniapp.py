"""Stage G, phase 11: native std.telegram, the rest of the reference: sign_init_data / verify_init_data, signed session tokens (session_token, check_session), auth_store (memory and SQLite file),
revoke_session, revoke_user_sessions, web_app_button, set_menu_button, upload (multipart) -- against the Python reference (yumiscript_core/apps_telegram.py, auth_store.py).

API programs run by the reference and natively (normal, GC stress, --no-opt) must print the same lines (source positions removed).  Tokens that carry a random id or the time are checked
through their effects (check_session of a fresh token, revocation); the fixed v1 / v2 tokens in the program are computed here, in Python, with hmac/hashlib, so the oracle is independent of both
implementations.  The upload and the menu button go to the local Bot API simulator (yumiscript_core/telegram_sim.py): every call and every multipart file (name, size) must be equal.
Only 127.0.0.1 and a fake token are used.

Known difference (documented in telegram.yus): int() of the auth_date field accepts the digits, a sign and blanks (Python also accepts underscores and non-ASCII digits).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/..:$PWD python3 -m unittest test_native_telegram_miniapp
"""
import hashlib
import hmac
import os
import re
import subprocess
import sys
import time
import unittest

from test_native_backend import EMPTY_ENV
from test_native_sqlite import SqliteCase
from test_native_v3 import same_text, strip_positions
from test_native_web import ROOT

sys.path.insert(0, str(ROOT))
from yumiscript_core.telegram_sim import msg, simulator  # noqa: E402

SECRET = "0123456789abcdef0123"
FAR = 4102444800  # 2100-01-01


def mac(body, secret=SECRET):
    key = hashlib.sha256(b"yumiscript-miniapp-session-v1:" + secret.encode()).digest()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def fixed_tokens():
    out = {}
    for name, body in (("v2", "v2.7.%d.1700000000000001.0123456789abcdef" % FAR), ("v2b", "v2.7.%d.1700000000000002.fedcba9876543210" % FAR),
                       ("v1", "v1.7.%d" % FAR), ("expired", "v2.7.1000.1700000000000003.0123456789abcdef"), ("negative", "v2.-7.%d.5.0123456789abcdef" % FAR)):
        out[name] = body + "." + mac(body)
    out["badmac"] = out["v2"][:-1] + ("0" if out["v2"][-1] != "0" else "1")
    out["wrongsecret"] = "v2.7.%d.5.0123456789abcdef" % FAR + "." + mac("v2.7.%d.5.0123456789abcdef" % FAR, "another secret value!!")
    return out


API = r'''import std.telegram as tg
import std.time as time
import std.system as sys
import std.string as string
let TOKEN = "123456:TEST_TOKEN_NOT_REAL"
let SECRET = "%(secret)s"
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn rep(text, n) {
    var out = ""
    var i = 0
    while i < n {
        out = out + text
        i = i + 1
    }
    return out
}
let now = int(time.unix())
// ---- sign_init_data: fixed date, so the text is the same everywhere
tryit("sign basic", fn() => tg.sign_init_data(TOKEN, {"id": 5, "first_name": "Ann"}, 1700000000))
tryit("sign unicode", fn() => tg.sign_init_data(TOKEN, {"id": 5, "first_name": "é \"q\" \\ \n\t 日本"}, 1700000000))
tryit("sign nested", fn() => tg.sign_init_data(TOKEN, {"id": 5, "tags": ["a", 1, 2.5, null, true, false], "inner": {"x": 1, "y": []}}, 1700000000))
tryit("sign extra", fn() => tg.sign_init_data(TOKEN, {"id": 5}, 1700000000, {"start_param": "a b&c=d", "query_id": "Q+1", "chat_type": "private"}))
tryit("sign extra override", fn() => tg.sign_init_data(TOKEN, {"id": 5}, 1700000000, {"auth_date": 5, "user": "x"}))
tryit("sign extra hash", fn() => tg.sign_init_data(TOKEN, {"id": 5}, 1700000000, {"hash": "abc"}))
tryit("sign extra int key", fn() => tg.sign_init_data(TOKEN, {"id": 5}, 1700000000, {7: "x"}))
tryit("sign date text", fn() => tg.sign_init_data(TOKEN, {"id": 5}, "soon"))
tryit("sign bad token", fn() => tg.sign_init_data("abc", {"id": 5}))
tryit("sign no user id", fn() => tg.sign_init_data(TOKEN, {"name": "x"}))
tryit("sign user text id", fn() => tg.sign_init_data(TOKEN, {"id": "5"}))
tryit("sign user not map", fn() => tg.sign_init_data(TOKEN, 5))
tryit("sign token number", fn() => tg.sign_init_data(5, {"id": 5}))
// ---- verify_init_data
let good = tg.sign_init_data(TOKEN, {"id": 5, "first_name": "Ann", "username": "ann_x"}, now, {"start_param": "ref-1", "query_id": "AAH", "chat_type": "sender"})
fn verified(init) {
    let r = tg.verify_init_data(init, TOKEN)
    return [r["user"], r["start_param"], r["query_id"], r["chat_type"], r["auth_date"] == now]
}
tryit("verify good", fn() => verified(good))
tryit("verify bare", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 9}, now), TOKEN)["user"])
tryit("verify bot object", fn() => tg.verify_init_data(good, tg.bot(TOKEN, "http://127.0.0.1:9", null, null))["user"]["id"])
tryit("verify max_age 60", fn() => tg.verify_init_data(good, TOKEN, 60)["user"]["id"])
tryit("verify old", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now - 7200), TOKEN))
tryit("verify old with long max_age", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now - 7200), TOKEN, 86400)["user"]["id"])
tryit("verify future", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now + 600), TOKEN))
tryit("verify slightly future", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now + 20), TOKEN)["user"]["id"])
tryit("verify fixed old", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, 1700000000), TOKEN))
tryit("verify wrong token", fn() => tg.verify_init_data(good, "654321:OTHER_TOKEN_NOT_REAL"))
tryit("verify bad token", fn() => tg.verify_init_data(good, "abc"))
tryit("verify token number", fn() => tg.verify_init_data(good, 5))
tryit("verify max_age 0", fn() => tg.verify_init_data(good, TOKEN, 0))
tryit("verify max_age big", fn() => tg.verify_init_data(good, TOKEN, 604801))
tryit("verify max_age text", fn() => tg.verify_init_data(good, TOKEN, "5"))
tryit("verify max_age bool", fn() => tg.verify_init_data(good, TOKEN, true))
tryit("verify max_age float", fn() => tg.verify_init_data(good, TOKEN, 5.0))
tryit("verify empty", fn() => tg.verify_init_data("", TOKEN))
tryit("verify number", fn() => tg.verify_init_data(5, TOKEN))
tryit("verify null", fn() => tg.verify_init_data(null, TOKEN))
tryit("verify too long", fn() => tg.verify_init_data(rep("a", 8193), TOKEN))
tryit("verify no equals", fn() => tg.verify_init_data("abc", TOKEN))
tryit("verify trailing amp", fn() => tg.verify_init_data(good + "&", TOKEN))
tryit("verify double amp", fn() => tg.verify_init_data(string.replace(good, "&user", "&&user"), TOKEN))
tryit("verify duplicate", fn() => tg.verify_init_data(good + "&start_param=other", TOKEN))
tryit("verify duplicate hash", fn() => tg.verify_init_data(good + "&hash=" + rep("0", 64), TOKEN))
tryit("verify no hash", fn() => tg.verify_init_data("auth_date=5&user=%%7B%%7D", TOKEN))
tryit("verify uppercase hash", fn() => tg.verify_init_data(string.replace(good, "hash=", "hash=0000"), TOKEN))
tryit("verify tampered", fn() => tg.verify_init_data(string.replace(good, "Ann", "Bob"), TOKEN))
tryit("verify hash not hex", fn() => tg.verify_init_data("auth_date=5&hash=" + rep("z", 64), TOKEN))
tryit("verify 41 fields", fn() => tg.verify_init_data(rep("a=1&", 40) + "b=2", TOKEN))
// signed by hand-made fields: bad auth_date, bad user
tryit("verify auth_date text", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, "12x"), TOKEN))
tryit("verify auth_date blanks", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, " " + str(now) + " "), TOKEN)["user"]["id"])
tryit("verify auth_date signed", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, "+" + str(now)), TOKEN)["user"]["id"])
tryit("verify user not json", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now, {"user": "{not json"}), TOKEN))
tryit("verify user not map", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now, {"user": "[1]"}), TOKEN))
tryit("verify user no id", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now, {"user": "{\"name\": \"x\"}"}), TOKEN))
tryit("verify user string id", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now, {"user": "{\"id\": \"5\"}"}), TOKEN))
tryit("verify user bool id", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now, {"user": "{\"id\": true}"}), TOKEN))
tryit("verify blank value", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now, {"start_param": ""}), TOKEN)["start_param"])
tryit("verify percent text", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now, {"start_param": "é+%%&=#日 本"}), TOKEN)["start_param"])
// ---- replay guard
let mem = tg.auth_store()
tryit("replay first", fn() => tg.verify_init_data(good, TOKEN, 3600, mem)["user"]["id"])
tryit("replay second", fn() => tg.verify_init_data(good, TOKEN, 3600, mem))
tryit("replay other data", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 6}, now), TOKEN, 3600, mem)["user"]["id"])
tryit("replay bad data is not remembered", fn() => tg.verify_init_data(string.replace(good, "Ann", "Bob"), TOKEN, 3600, mem))
tryit("replay bad store", fn() => tg.verify_init_data(good, TOKEN, 3600, 5))
tryit("replay store map", fn() => tg.verify_init_data(good, TOKEN, 3600, {"path": null}))
tryit("store bad path", fn() => tg.auth_store(5))
tryit("store empty path", fn() => tg.auth_store(""))
// ---- sessions
let T = {"v2": "%(v2)s", "v2b": "%(v2b)s", "v1": "%(v1)s", "expired": "%(expired)s", "negative": "%(negative)s", "badmac": "%(badmac)s", "wrongsecret": "%(wrongsecret)s"}
tryit("check v2", fn() => tg.check_session(SECRET, T["v2"]))
tryit("check v1", fn() => tg.check_session(SECRET, T["v1"]))
tryit("check negative user", fn() => tg.check_session(SECRET, T["negative"]))
tryit("check expired", fn() => tg.check_session(SECRET, T["expired"]))
tryit("check bad mac", fn() => tg.check_session(SECRET, T["badmac"]))
tryit("check wrong secret", fn() => tg.check_session(SECRET, T["wrongsecret"]))
tryit("check short secret", fn() => tg.check_session("short", T["v2"]))
tryit("check secret number", fn() => tg.check_session(5, T["v2"]))
tryit("check token number", fn() => tg.check_session(SECRET, 5))
tryit("check token long", fn() => tg.check_session(SECRET, rep("a", 201)))
tryit("check token junk", fn() => tg.check_session(SECRET, "v2.1.2"))
tryit("check token v3", fn() => tg.check_session(SECRET, "v3.1.2.3.4.5"))
tryit("check token empty", fn() => tg.check_session(SECRET, ""))
tryit("check token dots", fn() => tg.check_session(SECRET, "....."))
tryit("check bad store", fn() => tg.check_session(SECRET, T["v2"], 5))
let fresh = tg.session_token(SECRET, 9)
tryit("fresh check", fn() => tg.check_session(SECRET, fresh))
tryit("fresh shape", fn() => [string.starts_with(fresh, "v2.9."), len(string.split(fresh, ".")), len(fresh) > 90])
tryit("fresh ttl", fn() => tg.check_session(SECRET, tg.session_token(SECRET, 11, 60)))
tryit("fresh negative user", fn() => tg.check_session(SECRET, tg.session_token(SECRET, -11)))
tryit("fresh differ", fn() => tg.session_token(SECRET, 9) != tg.session_token(SECRET, 9))
tryit("token bad user", fn() => tg.session_token(SECRET, "9"))
tryit("token bool user", fn() => tg.session_token(SECRET, true))
tryit("token ttl 0", fn() => tg.session_token(SECRET, 9, 0))
tryit("token ttl big", fn() => tg.session_token(SECRET, 9, 2592001))
tryit("token ttl float", fn() => tg.session_token(SECRET, 9, 5.0))
tryit("token short secret", fn() => tg.session_token("short", 9))
// ---- revocation
let rs = tg.auth_store()
tryit("revoke check before", fn() => tg.check_session(SECRET, T["v2"], rs))
tryit("revoke v1 with store", fn() => tg.check_session(SECRET, T["v1"], rs))
tryit("revoke v1", fn() => tg.revoke_session(SECRET, rs, T["v1"]))
tryit("revoke v2", fn() => tg.revoke_session(SECRET, rs, T["v2"]))
tryit("revoke again", fn() => tg.revoke_session(SECRET, rs, T["v2"]))
tryit("revoked check", fn() => tg.check_session(SECRET, T["v2"], rs))
tryit("other not revoked", fn() => tg.check_session(SECRET, T["v2b"], rs))
tryit("revoke junk", fn() => tg.revoke_session(SECRET, rs, "junk"))
tryit("revoke short secret", fn() => tg.revoke_session("short", rs, T["v2"]))
tryit("revoke expired", fn() => tg.revoke_session(SECRET, rs, T["expired"]))
tryit("revoke bad store", fn() => tg.revoke_session(SECRET, 5, T["v2"]))
tryit("revoke without store check", fn() => tg.check_session(SECRET, T["v2b"]))
let before = tg.session_token(SECRET, 21)
tryit("user before", fn() => tg.check_session(SECRET, before, rs))
tryit("user revoke", fn() => tg.revoke_user_sessions(rs, 21))
tryit("user revoked", fn() => tg.check_session(SECRET, before, rs))
let after = tg.session_token(SECRET, 21)
tryit("user new login", fn() => tg.check_session(SECRET, after, rs))
tryit("user other", fn() => tg.check_session(SECRET, tg.session_token(SECRET, 22), rs))
tryit("user revoke bad store", fn() => tg.revoke_user_sessions(5, 21))
tryit("user revoke bad id", fn() => tg.revoke_user_sessions(rs, "21"))
tryit("user revoke bool", fn() => tg.revoke_user_sessions(rs, true))
tryit("store limit", fn() => tg.revoke_session(SECRET, tg.auth_store(null, 1), tg.session_token(SECRET, 5)))
let tiny = tg.auth_store(null, 1)
tryit("tiny first", fn() => tg.revoke_session(SECRET, tiny, T["v2"]))
tryit("tiny full", fn() => tg.revoke_session(SECRET, tiny, T["v2b"]))
tryit("tiny replay", fn() => tg.verify_init_data(tg.sign_init_data(TOKEN, {"id": 5}, now), TOKEN, 3600, tg.auth_store(null, 0)))
// ---- the same with a SQLite file (a second store on the same file sees the first one's data)
let path = sys.getenv("TEST_STORE")
let fs = tg.auth_store(path)
tryit("file revoke v2", fn() => tg.revoke_session(SECRET, fs, T["v2"]))
tryit("file revoked", fn() => tg.check_session(SECRET, T["v2"], fs))
tryit("file other", fn() => tg.check_session(SECRET, T["v2b"], fs))
let fs2 = tg.auth_store(path)
tryit("file second store", fn() => tg.check_session(SECRET, T["v2"], fs2))
let fbefore = tg.session_token(SECRET, 31)
tryit("file user revoke", fn() => tg.revoke_user_sessions(fs, 31))
tryit("file user revoked", fn() => tg.check_session(SECRET, fbefore, fs2))
tryit("file user new", fn() => tg.check_session(SECRET, tg.session_token(SECRET, 31), fs2))
let replay = tg.sign_init_data(TOKEN, {"id": 5}, now, {"query_id": "file-replay"})
tryit("file replay first", fn() => tg.verify_init_data(replay, TOKEN, 3600, fs)["query_id"])
tryit("file replay second", fn() => tg.verify_init_data(replay, TOKEN, 3600, fs2))
// ---- buttons
tryit("button", fn() => tg.web_app_button("Open", "https://app.example.test/x?y=1"))
tryit("button loopback", fn() => tg.web_app_button("Open", "http://127.0.0.1:8000/"))
tryit("button localhost", fn() => tg.web_app_button("Open", "http://localhost/app"))
tryit("button ipv6", fn() => tg.web_app_button("Open", "http://[::1]:8000/"))
tryit("button http public", fn() => tg.web_app_button("Open", "http://app.example.test/"))
tryit("button ftp", fn() => tg.web_app_button("Open", "ftp://app.example.test/"))
tryit("button no host", fn() => tg.web_app_button("Open", "https://"))
tryit("button no scheme", fn() => tg.web_app_button("Open", "app.example.test"))
tryit("button credentials", fn() => tg.web_app_button("Open", "https://u:p@app.example.test/"))
tryit("button user only", fn() => tg.web_app_button("Open", "https://u@app.example.test/"))
tryit("button empty text", fn() => tg.web_app_button("", "https://app.example.test/"))
tryit("button long text", fn() => tg.web_app_button(rep("a", 65), "https://app.example.test/"))
tryit("button max text", fn() => tg.web_app_button(rep("a", 64), "https://app.example.test/")["text"] == rep("a", 64))
tryit("button long url", fn() => tg.web_app_button("Open", "https://app.example.test/" + rep("a", 1000)))
tryit("button text number", fn() => tg.web_app_button(5, "https://app.example.test/"))
tryit("button url number", fn() => tg.web_app_button("Open", 5))
tryit("button upper scheme", fn() => tg.web_app_button("Open", "HTTPS://APP.example.test/"))
'''


def program(secret=SECRET):
    tokens = fixed_tokens()
    return API % dict(secret=secret, **tokens)


class MiniAppCase(SqliteCase):
    def test_api_matches_the_reference(self):
        text = program()
        source = self.snippet(text, "tg_miniapp")
        # the reference needs TEST_STORE too: a file of its own
        reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], capture_output=True, text=True, timeout=300,
                                   env=dict(os.environ, TEST_STORE=self.path("store_reference")), cwd="/")
        self.assertEqual(reference.returncode, 0, reference.stderr[:600])
        binary = self.build_v3(source, "tg_miniapp")
        for label, stress, options in (("normal", None, ()), ("stress", "3", ())):
            env = dict(EMPTY_ENV, TEST_STORE=self.path("store_native_" + label))
            if stress:
                env["YUMI_GC_STRESS"] = stress
            native = subprocess.run([str(binary)], capture_output=True, text=True, timeout=600, env=env, cwd="/")
            self.assertEqual(native.returncode, 0, native.stderr[:600])
            self.assertEqual(same_text(native.stdout).split("\n"), same_text(reference.stdout).split("\n"), label)
        unoptimised = self.build_v3(source, "tg_miniapp_o0", ("--no-opt",))
        native = subprocess.run([str(unoptimised)], capture_output=True, text=True, timeout=600, env=dict(EMPTY_ENV, TEST_STORE=self.path("store_native_o0")), cwd="/")
        self.assertEqual(same_text(native.stdout).split("\n"), same_text(reference.stdout).split("\n"), "no-opt")
        out = reference.stdout
        self.assertGreaterEqual(out.count("\n"), 130)
        self.assertIn("verify good [{id: 5, first_name: Ann, username: ann_x}, ref-1, AAH, sender, true]", out)
        self.assertIn("replay second ERR", out)
        self.assertIn("initData was already used", out)
        self.assertIn("file second store ERR", out)

    def test_sign_init_data_is_a_valid_input_for_the_other_side(self):
        # a text signed natively is accepted by the reference's verify_init_data and the other way round
        sign = 'import std.telegram as tg\nimport std.time as time\nprint(tg.sign_init_data("123456:TEST_TOKEN_NOT_REAL", {"id": 5, "first_name": "Zoë"}, int(time.unix()), {"start_param": "x y"}))\n'
        verify = 'import std.telegram as tg\nimport std.system as sys\nlet r = tg.verify_init_data(sys.getenv("INIT"), "123456:TEST_TOKEN_NOT_REAL")\nprint(r["user"]["first_name"], r["start_param"])\n'
        sign_source, verify_source = self.snippet(sign, "tg_sign"), self.snippet(verify, "tg_verify")
        sign_native, verify_native = self.build_v3(sign_source, "tg_sign"), self.build_v3(verify_source, "tg_verify")
        for signer, verifier in (([str(sign_native)], [sys.executable, str(ROOT / "yumiscript.py"), "run", str(verify_source)]),
                                 ([sys.executable, str(ROOT / "yumiscript.py"), "run", str(sign_source)], [str(verify_native)])):
            data = subprocess.run(signer, capture_output=True, text=True, timeout=300, env=dict(EMPTY_ENV), cwd="/").stdout.strip()
            self.assertTrue(data.startswith("auth_date="), data)
            done = subprocess.run(verifier, capture_output=True, text=True, timeout=300, env=dict(EMPTY_ENV, INIT=data), cwd="/")
            self.assertEqual(done.stdout.strip(), "Zoë x y", done.stderr[:400])

    def test_a_token_made_natively_is_accepted_by_the_reference_and_back(self):
        make = 'import std.telegram as tg\nprint(tg.session_token("%s", 77, 600))\n' % SECRET
        check = 'import std.telegram as tg\nimport std.system as sys\nprint(tg.check_session("%s", sys.getenv("TOKEN")))\n' % SECRET
        make_source, check_source = self.snippet(make, "tg_make"), self.snippet(check, "tg_check")
        make_native, check_native = self.build_v3(make_source, "tg_make"), self.build_v3(check_source, "tg_check")
        for maker, checker in (([str(make_native)], [sys.executable, str(ROOT / "yumiscript.py"), "run", str(check_source)]),
                               ([sys.executable, str(ROOT / "yumiscript.py"), "run", str(make_source)], [str(check_native)])):
            token = subprocess.run(maker, capture_output=True, text=True, timeout=300, env=dict(EMPTY_ENV), cwd="/").stdout.strip()
            self.assertTrue(token.startswith("v2.77."), token)
            done = subprocess.run(checker, capture_output=True, text=True, timeout=300, env=dict(EMPTY_ENV, TOKEN=token), cwd="/")
            self.assertEqual(done.stdout.strip(), "77", done.stderr[:400])


UPLOAD = r'''import std.telegram as tg
import std.system as sys
let URL = sys.getenv("TELEGRAM_API_URL")
let DIR = sys.getenv("TEST_DIR")
let b = tg.bot("123456:TEST_TOKEN_NOT_REAL", URL, null, null)
tg.limits(b, 0, 3, 0)
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn id(r) { return r["message_id"] }
tryit("photo", fn() => id(tg.upload(b, 5, "photo", DIR + "/pic.png", "a picture")))
tryit("document", fn() => id(tg.upload(b, 5, "document", DIR + "/notes.txt")))
tryit("video", fn() => id(tg.upload(b, 6, "video", DIR + "/weird name (1).mp4", "v")))
tryit("long name", fn() => id(tg.upload(b, 5, "document", DIR + "/long.bin")))
tryit("empty file", fn() => id(tg.upload(b, 5, "document", DIR + "/empty.bin")))
tryit("bytes", fn() => id(tg.upload(b, 5, "document", DIR + "/bytes.bin")))
tryit("missing", fn() => tg.upload(b, 5, "photo", DIR + "/missing.png"))
tryit("directory", fn() => tg.upload(b, 5, "photo", DIR))
tryit("too large", fn() => tg.upload(b, 5, "document", DIR + "/big.bin"))
tryit("audio", fn() => id(tg.upload(b, 5, "audio", DIR + "/pic.png", "a sound")))
tryit("bad kind", fn() => tg.upload(b, 5, "gif", DIR + "/pic.png"))
tryit("chat text", fn() => tg.upload(b, "5", "photo", DIR + "/pic.png"))
tryit("caption number", fn() => tg.upload(b, 5, "photo", DIR + "/pic.png", 5))
tryit("menu", fn() => tg.set_menu_button(b, "Open", "https://app.example.test/x"))
tryit("menu chat", fn() => tg.set_menu_button(b, "Open", "https://app.example.test/x", 5))
tryit("menu bad chat", fn() => tg.set_menu_button(b, "Open", "https://app.example.test/x", "5"))
tryit("menu bad url", fn() => tg.set_menu_button(b, "Open", "http://app.example.test/x"))
tryit("menu loopback", fn() => tg.set_menu_button(b, "Open", "http://127.0.0.1:8080/x", 7))
'''


class UploadCase(SqliteCase):
    def test_upload_and_menu_button_match_the_reference(self):
        folder = self.tmp / "files"
        folder.mkdir()
        (folder / "pic.png").write_bytes(bytes(range(256)) * 4)
        (folder / "notes.txt").write_text("hello\nworld\n")
        (folder / "weird name (1).mp4").write_bytes(b"video\x00data")
        (folder / ("x" * 150 + ".bin")).write_bytes(b"long")
        (folder / "long.bin").write_bytes(b"x")
        (folder / "empty.bin").write_bytes(b"")
        (folder / "bytes.bin").write_bytes(bytes([0, 255, 13, 10, 45, 45, 128]))
        (folder / "big.bin").write_bytes(b"\0" * (50 * 1024 * 1024 + 1))
        source = self.snippet(UPLOAD, "tg_upload")
        binary = self.build_v3(source, "tg_upload")
        results = {}
        for label, command, base in (("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], dict(os.environ)), ("native", [str(binary)], dict(EMPTY_ENV))):
            with simulator([], None, False) as (url, fake):
                env = dict(base, TELEGRAM_API_URL=url, TEST_DIR=str(folder))
                done = subprocess.run(command, capture_output=True, text=True, env=env, timeout=300, cwd="/")
                results[label] = (done.returncode, re.sub(r"date: \d+", "date: T", strip_positions(done.stdout)), [(m, d) for m, d, _ in fake.calls],
                                  [(h["method"], sorted((f["field"], f["filename"], f["bytes"]) for f in h["files"])) for h in fake.history if h["files"]])
        ref, nat = results["reference"], results["native"]
        self.assertEqual(ref[0], 0)
        self.assertEqual(nat[0], 0)
        self.assertEqual(nat[1].split("\n"), ref[1].split("\n"))
        self.assertEqual(nat[2], ref[2])
        self.assertEqual(nat[3], ref[3])
        self.assertEqual(len(ref[3]), 7)  # the number of uploads that reached the simulator, as the reference sends them (native equality is asserted above)
        self.assertIn("exceeds size limit", ref[1])


if __name__ == "__main__":
    unittest.main()

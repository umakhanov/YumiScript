"""Stage G, phase 10: native std.telegram (selfhost/std/telegram.yus) against the Python reference (yumiscript_core/apps_telegram.py).

The same YumiScript program is run by the reference (`yumiscript.py run`) and natively against the local Bot API simulator (yumiscript_core/telegram_sim.py, loopback only, fake token); each run gets
its own simulator with the same updates.  What must be equal: the program's output (source positions removed) and every Bot API call the simulator received, in order
(method and parameters: getUpdates offsets, sendMessage / editMessageText / answerCallbackQuery / sendPhoto bodies).  One run keeps its state in memory, one in a SQLite file
(telegram_state / telegram_offset / telegram_seen / telegram_once / telegram_fsm), and the second start of the same database must skip the updates it already finished.
Failure injection (429, 500, a dropped connection, a 400) and the argument checks of every public function are compared as well.

Known differences (documented in telegram.yus): the updates of a batch are handled one after another also with limits(workers = N); SIGTERM ends the process at once; Python's own TypeError
texts for arguments of a wrong type.  The Mini App helpers (verify_init_data, sign_init_data, session_token, check_session, web_app_button, set_menu_button) are checked in test_native_telegram_miniapp;
upload, auth_store, revoke_session and revoke_user_sessions are refused at compile time.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/..:$PWD python3 -m unittest test_native_telegram
"""
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from test_native_backend import EMPTY_ENV
from test_native_sqlite import SqliteCase
from test_native_v3 import strip_positions
from test_native_web import ROOT

sys.path.insert(0, str(ROOT))
from yumiscript_core import telegram_sim  # noqa: E402
from yumiscript_core.telegram_sim import msg, simulator  # noqa: E402

TOKEN = "123456:TEST_TOKEN_NOT_REAL"

PROGRAM = r'''import std.telegram as tg
import std.system as sys
import std.string as string
import std.collections as collections
let LOG = collections.list_builder()
let URL = sys.getenv("TELEGRAM_API_URL")
fn pick_path() {
    let p = sys.getenv("TEST_DB")
    if p == null or p == "" { return null }
    return p
}
let TOKEN = "123456:TEST_TOKEN_NOT_REAL"
let b = tg.bot(TOKEN, URL, pick_path(), [7])
tg.limits(b, 0, 3, 0)
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn show(label, f) {
    try { f(); print(label, "ok") } catch e { print(label, "ERR", e) }
}

// ---- handlers
fn gate(ctx) {
    LOG.push("gate " + ctx["text"])
    if ctx["text"] == "blocked" { return false }
}
tg.before(b, gate)
fn on_start(ctx) { tg.reply(ctx, "hello " + str(ctx["user"]) + " in " + ctx["chat_type"]) }
tg.command(b, "start", on_start)
fn on_echo(ctx) { tg.reply(ctx, "args=" + string.join(",", ctx["args"]) + " cmd=" + ctx["command"]) }
tg.command(b, "Echo", on_echo)
fn admin_ok(ctx) { tg.reply(ctx, "admin ok") }
fn admin_no(ctx) { tg.reply(ctx, "not admin") }
tg.command(b, "admin", admin_ok, tg.is_admin)
tg.command(b, "admin", admin_no)
fn who_group(ctx) { tg.reply(ctx, "group chat") }
tg.command(b, "who", who_group, tg.is_group)
fn combo(ctx) { tg.reply(ctx, "combo") }
tg.command(b, "combo", combo, tg.all_of([tg.is_private, tg.negate(tg.is_admin), tg.any_of([tg.from_users([5, 6]), tg.has("photo")])]))
fn on_count(ctx) {
    var n = tg.state(ctx)
    if n == null { n = 0 }
    tg.set_state(ctx, n + 1)
    tg.reply(ctx, "n=" + str(n + 1))
}
tg.command(b, "count", on_count)
fn on_reset(ctx) {
    tg.set_state(ctx, null)
    tg.reply(ctx, "reset " + str(tg.state(ctx)))
}
tg.command(b, "reset", on_reset)
fn on_form(ctx) {
    tg.goto(ctx, "name")
    tg.reply(ctx, "name?")
}
tg.command(b, "form", on_form)
fn got_name(ctx) {
    tg.goto(ctx, "age", {"name": ctx["text"]})
    tg.reply(ctx, "age?")
}
fn got_age(ctx) {
    let f = tg.form(ctx)
    tg.finish(ctx)
    tg.reply(ctx, f["name"] + " is " + ctx["text"] + " step=" + str(tg.step(ctx)) + " form=" + str(tg.form(ctx)))
}
tg.step_handler(b, "name", got_name)
tg.step_handler(b, "age", got_age)
fn on_buy(ctx) {
    tg.answer(ctx, "ok")
    tg.edit(ctx, "bought " + ctx["data"], tg.inline([[{"text": "again", "callback_data": "buy:1"}]]))
}
tg.callback(b, "buy:1", on_buy)
fn on_any_callback(ctx) {
    tg.answer(ctx)
    tg.delete(ctx)
}
tg.callback(b, null, on_any_callback)
fn on_photo(ctx) { tg.reply(ctx, "photo " + str(tg.is_private(ctx))) }
tg.message(b, on_photo, tg.has("photo"), 2)
fn on_order(ctx) { tg.reply(ctx, "order matched") }
tg.text(b, on_order, tg.match("^order (\\d+)", "i"))
fn on_boom(ctx) { throw "boom" }
tg.text(b, on_boom, tg.match("^boom$"))
fn on_once(ctx) { tg.reply(ctx, str(tg.once(ctx, "k")) + " " + str(tg.once(ctx, "k")) + " " + str(tg.once(ctx, "other"))) }
tg.text(b, on_once, tg.match("^once$"))
fn on_sendfail(ctx) {
    try { tg.reply(ctx, "x") } catch e { LOG.push("failed: " + e) }
    tg.reply(ctx, "second")
}
tg.text(b, on_sendfail, tg.match("^sendfail$"))
fn on_text(ctx) { tg.reply(ctx, "text:" + ctx["text"]) }
tg.text(b, on_text)
fn on_error(ctx, m) {
    LOG.push("on_error")
    tg.reply(ctx, "oops")
}
tg.on_error(b, on_error)

// ---- API checks before the run
tryit("getMe", fn() => tg.call(b, "getMe"))
tryit("send id", fn() => tg.send(b, 5, "direct")["message_id"])
tryit("send markup", fn() => tg.send(b, 5, "kb", tg.keyboard([["a", "b"], ["c"]]))["message_id"])
tryit("send inline", fn() => tg.send(b, 5, "il", tg.inline([[{"text": "t", "callback_data": "d"}]]))["message_id"])
tryit("media photo", fn() => tg.media(b, 5, "photo", "FILE-ID", "cap")["message_id"])
tryit("media document", fn() => tg.media(b, 5, "document", "FILE-ID")["message_id"])
tryit("media video", fn() => tg.media(b, 5, "video", "https://example.test/v.mp4", "v")["message_id"])
tryit("call send", fn() => tg.call(b, "sendMessage", {"chat_id": 6, "text": "via call"})["message_id"])
tryit("call timeout float", fn() => tg.call(b, "getMe", null, 2.5)["username"])
tryit("send bad chat", fn() => tg.send(b, "5", "x"))
tryit("send bool chat", fn() => tg.send(b, true, "x"))
tryit("media bad kind", fn() => tg.media(b, 5, "gif", "x"))
tryit("media bad file", fn() => tg.media(b, 5, "photo", 5))
tryit("call bad name", fn() => tg.call(b, "1bad"))
tryit("call name with slash", fn() => tg.call(b, "get/Me"))
tryit("call empty name", fn() => tg.call(b, ""))
tryit("call bad params", fn() => tg.call(b, "getMe", 5))
tryit("call timeout 0", fn() => tg.call(b, "getMe", null, 0))
tryit("call timeout 121", fn() => tg.call(b, "getMe", null, 121))
tryit("call timeout text", fn() => tg.call(b, "getMe", null, "5"))
tryit("poll bad timeout", fn() => tg.poll(b, 51))
tryit("poll negative", fn() => tg.poll(b, -1))
tryit("poll float", fn() => tg.poll(b, 1.5))
tryit("run bad polls", fn() => tg.run(b, 0, 0))
tryit("run bad polls text", fn() => tg.run(b, 0, "2"))
tryit("keyboard", fn() => tg.keyboard([["a"]]))
tryit("inline", fn() => tg.inline([[{"text": "x"}]]))
tryit("limits bad rate", fn() => tg.limits(b, -1))
tryit("limits rate text", fn() => tg.limits(b, "1"))
tryit("limits total 1001", fn() => tg.limits(b, 1, 3, 1001))
tryit("limits burst 0", fn() => tg.limits(b, 1, 0))
tryit("limits burst 1001", fn() => tg.limits(b, 1, 1001))
tryit("limits burst float", fn() => tg.limits(b, 1, 2.0))
tryit("limits workers 0", fn() => tg.limits(b, 0, 3, 0, 0))
tryit("limits workers 65", fn() => tg.limits(b, 0, 3, 0, 65))
tryit("limits grace -1", fn() => tg.limits(b, 0, 3, 0, null, -1))
tryit("limits grace 301", fn() => tg.limits(b, 0, 3, 0, null, 301))
tryit("limits ok", fn() => tg.limits(b, 0, 3, 0, 4, 2.5))
tryit("limits ok again", fn() => tg.limits(b, 0, 3, 0, 1, 10))
tryit("command bad group", fn() => tg.command(b, "x", on_start, null, 101))
tryit("command group text", fn() => tg.command(b, "x", on_start, null, "1"))
tryit("command bad handler", fn() => tg.command(b, "x", 5))
tryit("command bad filter", fn() => tg.command(b, "x", on_start, 5))
tryit("text bad handler", fn() => tg.text(b, "x"))
tryit("message bad group", fn() => tg.message(b, on_start, null, -101))
tryit("callback bad handler", fn() => tg.callback(b, "k", null))
tryit("step bad name", fn() => tg.step_handler(b, "1x", on_start))
tryit("step name text", fn() => tg.step_handler(b, 5, on_start))
tryit("before bad", fn() => tg.before(b, 5))
tryit("on_error bad", fn() => tg.on_error(b, 5))
tryit("match bad pattern", fn() => tg.match("("))
tryit("match too long", fn() => tg.match(string.join("", ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]) * 60))
tryit("match number", fn() => tg.match(5))
tryit("has bad", fn() => tg.has("gif"))
tryit("from_users bad", fn() => tg.from_users("a"))
tryit("from_users bad item", fn() => tg.from_users([1, "2"]))
tryit("all_of bad", fn() => tg.all_of(5))
tryit("all_of bad item", fn() => tg.all_of([tg.is_private, 5]))
tryit("any_of bad", fn() => tg.any_of("x"))
tryit("negate bad", fn() => tg.negate(5))
tryit("webhook bad secret", fn() => tg.webhook(b, ""))
tryit("webhook bad secret chars", fn() => tg.webhook(b, "a b"))
tryit("webhook secret number", fn() => tg.webhook(b, 5))
tryit("serve bad", fn() => tg.serve({}))
tryit("serve bad route", fn() => tg.serve({"a": 5}, TOKEN))
fn make_bot(token, endpoint, path, admins) {
    tg.bot(token, endpoint, path, admins)
    return "made"
}
tryit("bot bad token", fn() => make_bot("abc", URL, null, null))
tryit("bot token no colon digits", fn() => make_bot("12a:XX", URL, null, null))
tryit("bot token empty secret", fn() => make_bot("123:", URL, null, null))
tryit("bot token chars", fn() => make_bot("123:a b", URL, null, null))
tryit("bot endpoint public", fn() => make_bot(TOKEN, "http://example.test", null, null))
tryit("bot endpoint https other", fn() => make_bot(TOKEN, "https://example.test", null, null))
tryit("bot endpoint credentials", fn() => make_bot(TOKEN, "http://u:p@127.0.0.1:9", null, null))
tryit("bot endpoint path", fn() => make_bot(TOKEN, "http://127.0.0.1:9/x", null, null))
tryit("bot endpoint query", fn() => make_bot(TOKEN, "http://127.0.0.1:9?x=1", null, null))
tryit("bot endpoint slash path ok", fn() => make_bot(TOKEN, "http://127.0.0.1:9/", null, null))
tryit("bot endpoint ipv6", fn() => make_bot(TOKEN, "http://[::1]:9", null, null))
tryit("bot endpoint localhost", fn() => make_bot(TOKEN, "http://localhost:9", null, null))
tryit("bot endpoint official", fn() => make_bot(TOKEN, "https://api.telegram.org/", null, null))
tryit("bot admins bad", fn() => make_bot(TOKEN, URL, null, "7"))
tryit("bot admins bad item", fn() => make_bot(TOKEN, URL, null, [1, "2"]))
tryit("bot admins bool", fn() => make_bot(TOKEN, URL, null, [true]))
tryit("bot no token env", fn() => make_bot("", URL, null, null))
tryit("direct dispatch ctx", fn() => tg.is_admin({"admin": true}))
tryit("filters on a context", fn() => tg.is_group({"chat_type": "supergroup"}))
tryit("has on a context", fn() => tg.has("photo")({"message": {"photo": [1]}}))
tryit("match on a context", fn() => tg.match("a+b", "i")({"text": "xAAb"}))
tryit("match flags other", fn() => tg.match("a+b", "x")({"text": "xAAb"}))

// ---- the run: two polls
tg.run(b, 0, 2)
print("log", LOG.to_list())
tryit("offset after run", fn() => tg.poll(b, 0))
'''


def clean(text):
    return strip_positions(text)


class TelegramCase(SqliteCase):
    maxDiff = None

    def updates(self):
        return [
            msg(1, 5, "/start"),
            msg(2, 5, "/echo a b  c"),
            msg(3, 6, "hello"),
            msg(4, 7, "/admin", chat_type="private"),
            msg(5, 5, "/admin"),
            msg(6, -20, "/who", user=3, chat_type="supergroup"),
            msg(7, 5, "/who"),
            msg(8, 5, "/combo"),
            msg(9, 8, "/combo"),
            msg(10, 5, "/count"),
            msg(11, 5, "/count"),
            msg(12, 6, "/count"),
            msg(13, 5, "/reset"),
            msg(14, 5, "/count"),
            msg(15, 5, "/form"),
            msg(16, 5, "Ann"),
            msg(17, 5, "31"),
            msg(18, 5, "after the form"),
            {"update_id": 19, "callback_query": {"id": "c19", "from": {"id": 5}, "data": "buy:1", "message": {"message_id": 99, "chat": {"id": 5, "type": "private"}}}},
            {"update_id": 20, "callback_query": {"id": "c20", "from": {"id": 5}, "data": "other", "message": {"message_id": 98, "chat": {"id": 5, "type": "private"}}}},
            msg(21, 5, "", photo=[{"file_id": "p"}]),
            msg(22, 5, "ORDER 42"),
            msg(23, 5, "order x"),
            msg(24, 5, "boom"),
            msg(25, 5, "once"),
            msg(26, 6, "once"),
            msg(27, 5, "blocked"),
            msg(28, 5, "/start@test_bot"),
            msg(29, 5, "/start@other_bot"),
            msg(30, 5, "/unknown thing"),
            msg(31, 5, "/START"),
            msg(32, 5, "/Echo"),
            msg(33, 5, "  leading space"),
            msg(34, 5, "é ü 日本"),
            msg(35, 5, "/echo one", user=9),
            msg(36, 5, "x", photo=[{"file_id": "p2"}], caption="c"),
        ]

    def collect(self, label, command, env, updates, failures=None, redeliver=None, hold=False):
        with simulator(updates, failures, hold) as (url, fake):
            if redeliver:
                fake.redeliver.extend(u for u in fake.updates if u["update_id"] in redeliver)
            environment = dict(env)
            environment["TELEGRAM_API_URL"] = url
            done = subprocess.run(command, capture_output=True, text=True, env=environment, timeout=240, cwd="/")
            calls = [(m, d) for m, d, _ in fake.calls]
        return {"code": done.returncode, "out": clean(done.stdout.replace(url, "URL")), "err": done.stderr, "calls": calls}

    def compare(self, text, name, updates, db=False, failures=None, redeliver=None, stress=None, status=0):
        source = self.snippet(text, name)
        binary = self.build_v3(source, name)
        results = {}
        for label, command, base in (("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], dict(os.environ)), ("native", [str(binary)], dict(EMPTY_ENV))):
            env = dict(base)
            env["TEST_DB"] = self.path("db_" + label) if db else ""
            if stress and label == "native":
                env["YUMI_GC_STRESS"] = str(stress)
            fails = {k: list(v) for k, v in failures.items()} if failures else None
            results[label] = self.collect(label, command, env, self.updates_for(updates), fails, redeliver)
        ref, nat = results["reference"], results["native"]
        self.assertEqual(nat["code"], ref["code"], nat["err"][:600])
        self.assertEqual(status, ref["code"], ref["err"][:600])
        self.assertEqual(nat["out"].split("\n"), ref["out"].split("\n"))
        self.assertEqual(len(nat["calls"]), len(ref["calls"]))
        for i, (a, b) in enumerate(zip(ref["calls"], nat["calls"])):
            self.assertEqual(b, a, "call %d" % i)
        return ref, nat

    def updates_for(self, updates):
        return updates() if callable(updates) else updates

    def test_conversation_in_memory(self):
        ref, nat = self.compare(PROGRAM, "tg_memory", self.updates, redeliver={1, 3})
        sends = [d for m, d in nat["calls"] if m == "sendMessage"]
        self.assertGreaterEqual(len(sends), 30)
        self.assertIn("oops", [d["text"] for d in sends])  # the failing handler reached on_error
        self.assertIn("Ann is 31 step=null form={}", [d["text"] for d in sends])
        self.assertIn("true false true", [d["text"] for d in sends])  # once(): first time, again, another key
        self.assertIn("on_error", nat["out"])
        self.assertIn("bot endpoint ipv6 made", nat["out"])

    def test_conversation_in_a_database_and_a_second_start(self):
        source = self.snippet(PROGRAM, "tg_db")
        binary = self.build_v3(source, "tg_db")
        results = {}
        for label, command, base in (("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], dict(os.environ)), ("native", [str(binary)], dict(EMPTY_ENV))):
            env = dict(base)
            env["TEST_DB"] = self.path("persist_" + label)
            runs = []
            for round_ in range(2):  # the second start finds the offset, the seen table, the once keys and the dialogue state of the first
                runs.append(self.collect(label, command, env, self.updates()))
            results[label] = runs
        for round_ in range(2):
            ref, nat = results["reference"][round_], results["native"][round_]
            self.assertEqual(nat["code"], ref["code"], nat["err"][:600])
            self.assertEqual(nat["out"], ref["out"], "start %d" % round_)
            self.assertEqual([c for c in nat["calls"]], [c for c in ref["calls"]], "start %d" % round_)
        second = results["native"][1]
        # the offset was stored: the second start asked for update 37 onward and handled nothing
        polls = [d for m, d in second["calls"] if m == "getUpdates"]
        self.assertEqual(polls[0]["offset"], 37)

    def test_conversation_in_memory_under_gc_stress(self):
        self.compare(PROGRAM, "tg_stress", self.updates, stress=3)


FAILING = r'''import std.telegram as tg
import std.system as sys
import std.string as string
import std.collections as collections
let LOG = collections.list_builder()
let URL = sys.getenv("TELEGRAM_API_URL")
let b = tg.bot("123456:TEST_TOKEN_NOT_REAL", URL, null, null)
tg.limits(b, 0, 3, 0)
fn on_text(ctx) {
    try { tg.reply(ctx, "first " + ctx["text"]) } catch e { LOG.push("caught " + e) }
    try { tg.send(b, 5, "again") } catch e { LOG.push("caught2 " + e) }
}
tg.text(b, on_text)
fn on_error(ctx, m) { LOG.push("on_error " + str(string.ends_with(m, "bad handler"))) }
tg.on_error(b, on_error)
tg.run(b, 0, 3)
print("log", LOG.to_list())
tryit_done()
'''.replace("tryit_done()\n", "")


class TelegramFailureCase(SqliteCase):
    def run_both(self, text, name, updates, failures):
        source = self.snippet(text, name)
        binary = self.build_v3(source, name)
        out = {}
        for label, command, base in (("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], dict(os.environ)), ("native", [str(binary)], dict(EMPTY_ENV))):
            with simulator(updates, {k: list(v) for k, v in failures.items()}, False) as (url, fake):
                env = dict(base)
                env["TELEGRAM_API_URL"] = url
                done = subprocess.run(command, capture_output=True, text=True, env=env, timeout=240, cwd="/")
                out[label] = (done.returncode, clean(done.stdout), [(m, d) for m, d, _ in fake.calls], done.stderr)
        self.assertEqual(out["native"][:3], out["reference"][:3])
        return out

    def test_a_failure_in_a_send_is_the_telegram_error_text(self):
        out = self.run_both(FAILING, "tg_fail400", [msg(1, 5, "a"), msg(2, 5, "b")], {"sendMessage": [400, 403]})
        self.assertIn("Telegram API error (400)", out["native"][1])
        self.assertIn("Telegram API error (403)", out["native"][1])

    def test_a_dropped_connection_on_send_is_not_repeated(self):
        out = self.run_both(FAILING, "tg_drop", [msg(1, 5, "a")], {"sendMessage": ["drop"]})
        self.assertIn("Telegram API error (connection)", out["native"][1])

    def test_429_waits_and_repeats_the_send(self):
        # one after another: else the native bot asks for updates once more while the send waits its second, and the order of the calls is another
        out = self.run_both(FAILING.replace("tg.limits(b, 0, 3, 0)", "tg.limits(b, 0, 3, 0, 1)"), "tg_429", [msg(1, 5, "a")], {"sendMessage": [429]})
        sends = [c[1] for c in out["native"][2] if c[0] == "sendMessage"]
        self.assertEqual(len(sends), 3)  # the rejected one, its repetition, and the second send

    def test_a_transient_server_error_while_polling_is_retried(self):
        out = self.run_both(FAILING, "tg_500", [msg(1, 5, "a")], {"getUpdates": [500]})
        self.assertIn("transient API error", out["native"][3])

    def test_a_permanent_failure_ends_run_with_the_error(self):
        text = FAILING.replace("tg.run(b, 0, 3)", "tg.run(b, 0, 3)  // 404 is not transient")
        out = self.run_both(text, "tg_404", [msg(1, 5, "a")], {"getUpdates": [404]})
        self.assertEqual(out["reference"][0], 1)
        self.assertEqual(out["native"][0], 1)

    def test_failing_handler_is_reported_and_marked_failed_not_repeated(self):
        text = FAILING.replace("tg.text(b, on_text)", "fn bad(ctx) { throw \"bad handler\" }\ntg.text(b, bad)")
        out = self.run_both(text, "tg_badhandler", [msg(1, 5, "a"), msg(2, 5, "b")], {})
        self.assertEqual(out["native"][1], "log [on_error true, on_error true]\n")  # the text handed to on_error ends with the handler's own text
        self.assertEqual(out["native"][1], out["reference"][1])


SERVE = r'''import std.telegram as tg
fn on_help(ctx) { tg.reply(ctx, "help for " + str(ctx["user"])) }
fn on_any(ctx) { tg.reply(ctx, "any: " + ctx["text"]) }
tg.serve({"start": "Hello!", "/Help": on_help, "*": on_any}, "123456:TEST_TOKEN_NOT_REAL")
'''


class TelegramServeCase(SqliteCase):
    def test_serve_handles_a_batch_then_stops_at_a_permanent_error(self):
        # the first getUpdates is answered, the second one fails with 404 (not transient): run() ends with the error
        source = self.snippet(SERVE, "tg_serve")
        binary = self.build_v3(source, "tg_serve")
        # the third answer takes 1.5 s: the native bot asks for updates again after one second, so the refusal always comes while the chat still has a message to be handled, never at the same moment
        # as the fourth message (one a second in a chat), whose place would be chance
        checked = telegram_sim.check_call

        def slowly(method, data, files):
            if data.get("text") == "any: plain words":
                time.sleep(1.5)
            return checked(method, data, files)

        patch = mock.patch.object(telegram_sim, "check_call", slowly)
        patch.start()
        self.addCleanup(patch.stop)
        out = {}
        for label, command, base in (("reference", [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], dict(os.environ)), ("native", [str(binary)], dict(EMPTY_ENV))):
            with simulator([msg(1, 5, "/start"), msg(2, 5, "/help"), msg(3, 5, "plain words"), msg(4, 5, "/START now")], {"getUpdates": [0, 404]}, False) as (url, fake):
                env = dict(base)
                env["TELEGRAM_API_URL"] = url
                done = subprocess.run(command, capture_output=True, text=True, env=env, timeout=240, cwd="/")
                out[label] = (done.returncode, clean(done.stdout), [(m, d) for m, d, _ in fake.calls], clean(done.stderr))
        self.assertEqual(out["native"][0], out["reference"][0])
        # the native bot asks for updates once more while a chat is answered, so the place of the second getUpdates differs; everything else is the same
        for label in ("reference", "native"):
            self.assertEqual([c[0] for c in out[label][2]].count("getUpdates"), 2, label)
        self.assertEqual(out["native"][2][0], out["reference"][2][0])
        self.assertEqual([c for c in out["native"][2] if c[0] != "getUpdates"], [c for c in out["reference"][2] if c[0] != "getUpdates"])
        self.assertEqual(out["reference"][0], 1)
        self.assertIn("Telegram API error (404)", out["reference"][3])
        self.assertIn("Telegram API error (404)", out["native"][3])
        sends = [c[1]["text"] for c in out["native"][2] if c[0] == "sendMessage"]
        self.assertEqual(sends, ["Hello!", "help for 5", "any: plain words", "Hello!"])


class TelegramRefusedCase(SqliteCase):
    def test_a_name_the_reference_does_not_have_is_refused_and_the_phase_10_refusals_are_gone(self):
        # phase 10 refused upload, auth_store, revoke_session, revoke_user_sessions (and the Mini App helpers); phase 11 provides them (test_native_telegram_miniapp)
        self.refuses('import std.telegram as tg\nlet b = tg.bot("123456:TEST_TOKEN_NOT_REAL", "http://127.0.0.1:9", null, null)\nprint(tg.nosuch(b, 1))\n', "tg_refuse_nosuch", "unknown public module member: nosuch")
        for name, call in (("upload", 'tg.upload(b, 1, "photo", "x")'), ("auth_store", "tg.auth_store()"), ("revoke_session", 'tg.revoke_session("0123456789abcdef", tg.auth_store(), "x")'),
                           ("revoke_user_sessions", "tg.revoke_user_sessions(tg.auth_store(), 1)")):
            text = 'import std.telegram as tg\nlet b = tg.bot("123456:TEST_TOKEN_NOT_REAL", "http://127.0.0.1:9", null, null)\nprint(%s)\n' % call
            binary = self.build_v3(self.snippet(text, "tg_provided_" + name), "tg_provided_" + name)
            self.assertTrue(binary.exists(), name)


if __name__ == "__main__":
    unittest.main()

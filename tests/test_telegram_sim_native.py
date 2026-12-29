"""`yumiscript telegram-sim` written in YumiScript (selfhost/cli/sim.yus, the tool `yumiscript-sim`) against the Python simulator (yumiscript_core/telegram_sim.py, the oracle).

Both simulators are started on loopback ports and driven by the same HTTP requests (Bot API calls, control endpoints, JSON / urlencoded / multipart
bodies, injected failures, a webhook delivery); the answers (dates masked) and the lines each one prints must be equal.  `--run` is checked with two bots
that do the same thing: a Python one (std.telegram, runs on the reference) and a native one (ecosystem/telegram, built by yumiscript-sim); the conversation
and the verdict printed by the two simulators must be equal.  Only 127.0.0.1 and fake tokens are used.

All tools are built from this tree by the bootstrap seed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_telegram_sim_native
"""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PROGRAMS = ROOT / "tests" / "g2_programs"
_tmp = None
TOOLS = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-sim-test-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    build(stage, ROOT / "selfhost" / "cli" / "sim.yus", TOOLS / "yumiscript-sim")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")


def tearDownModule():
    _tmp.cleanup()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


ENV = {"PATH": "/usr/bin:/bin", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def command(kind, args):
    if kind == "python":
        return [sys.executable, str(ROOT / "yumiscript.py"), "telegram-sim", *args]
    return [str(TOOLS / "yumiscript"), "telegram-sim", *args]


class Running:
    """a simulator in serve mode, in its own process group (the `yumiscript` front end starts the tool as a child)"""

    def __init__(self, kind, scenario=None, cwd=None):
        self.port = free_port()
        args = ["--port", str(self.port)] + ([scenario] if scenario else [])
        self.process = subprocess.Popen(command(kind, args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=ENV, text=True,
                                        start_new_session=True, cwd=cwd)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), 0.2).close()
                return
            except OSError:
                time.sleep(0.1)
        self.stop()
        raise RuntimeError("the simulator did not listen")

    def call(self, method, path, body=None, ctype="application/json", raw=None, timeout=20):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method,
                                         headers={"Content-Type": ctype} if data is not None else {})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()
        except (OSError, ValueError) as exc:
            return -1, type(exc).__name__.encode()

    def stop(self):
        time.sleep(0.3)
        try:
            os.killpg(self.process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            text = self.process.communicate(timeout=10)[0]
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            text = self.process.communicate()[0]
        return text.replace(str(self.port), "<P>")


def masked(value):
    if isinstance(value, dict):
        return {k: ("<t>" if k in ("date", "at") else masked(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [masked(v) for v in value]
    return value


def seen(status, raw):
    try:
        return status, masked(json.loads(raw))
    except ValueError:
        return status, raw


STEPS = [
    ("POST", "/bot1:T/getMe", {}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "hello"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "   "}),
    ("POST", "/bot1:T/sendMessage", {"text": "x"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "it's"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "tab\there \"q\" é \\ \x01"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "x" * 5000}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "\U0001f600" * 2049}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "<b>a</b> &lt; <a href='x'>b</a>", "parse_mode": "HTML"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "a < b", "parse_mode": "HTML"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "<b><i>a</b></i>", "parse_mode": "HTML"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "<p>a</p><b>", "parse_mode": "html"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "x", "reply_markup": {"inline_keyboard": [{"text": "A", "callback_data": "a"}, [{"text": "A", "callback_data": ""}]]}}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "menu", "reply_markup": {"inline_keyboard": [[{"text": "A", "callback_data": "a"}, {"text": "B", "callback_data": "x" * 70}]]}}),
    ("POST", "/bot1:T/editMessageText", {"chat_id": 5}),
    ("POST", "/_sim/updates", {"text": "/start", "chat": 5}),
    ("POST", "/_sim/updates", [{"callback": "buy:1", "chat": 6}, {"photo": True, "chat": 5, "caption": "c"}, {"document": "a.pdf", "chat": 5}, {"inline": "q", "user": 5},
                               {"text": "in group", "chat": -100, "user": 7, "type": "group", "name": "Ann"}]),
    ("POST", "/_sim/updates", {"chat": 5}),
    ("POST", "/_sim/updates", {"text": "x"}),
    ("POST", "/_sim/updates", {"update_id": 99, "message": {"text": "full"}}),
    ("POST", "/_sim/updates", 5),
    ("POST", "/bot1:T/getUpdates", {"offset": 0, "timeout": 1}),
    ("POST", "/bot1:T/getUpdates", {"offset": 3}),
    ("POST", "/bot1:T/getUpdates", {"offset": 1000}),
    ("POST", "/bot1:T/getUpdates", {"offset": "x"}),
    ("POST", "/_sim/redeliver", {"update_ids": [1]}),
    ("POST", "/bot1:T/getUpdates", {"offset": 1000}),
    ("POST", "/_sim/redeliver", {}),
    ("POST", "/bot1:T/getUpdates", {"offset": 1000}),
    ("POST", "/_sim/failures", {"sendMessage": [429, 500], "getMe": 502}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "f1"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "f2"}),
    ("POST", "/bot1:T/sendMessage", {"chat_id": 5, "text": "ok"}),
    ("POST", "/bot1:T/getMe", {}),
    ("POST", "/bot1:T/getMe", {}),
    ("POST", "/bot1:T/getFile", {"file_id": "f"}),
    ("POST", "/bot1:T/deleteWebhook", {}),
    ("POST", "/bot1:T/sendPhoto", {"chat_id": 5}),
    ("POST", "/bot1:T/sendPhoto", {"chat_id": 5, "photo": "id123", "caption": "c" * 1100}),
    ("POST", "/bot1:T/sendDocument", {"chat_id": 5, "document": "d"}),
    ("POST", "/bot1:T/sendMediaGroup", {"chat_id": 5, "media": []}),
    ("POST", "/bot1:T/anyOtherMethod", {"chat_id": 5, "k": [1, 2]}),
    ("GET", "/file/bot1:T/documents/file.bin", None),
    ("GET", "/nothing", None),
    ("GET", "/_sim/history", None),
    ("GET", "/_sim/updates", None),
    ("GET", "/_sim/unknown", None),
    ("POST", "/_sim/unknown", {}),
]


def multipart(boundary, parts):
    out = b""
    for name, filename, content in parts:
        out += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"" % (boundary, name)).encode()
        if filename is not None:
            out += ("; filename=\"%s\"\r\nContent-Type: application/octet-stream" % filename).encode()
        out += b"\r\n\r\n" + content + b"\r\n"
    return out + ("--%s--\r\n" % boundary).encode()


def drive(kind):
    sim = Running(kind)
    results = []
    try:
        for method, path, body in STEPS:
            results.append(seen(*sim.call(method, path, body)))
        results.append(seen(*sim.call("POST", "/bot1:T/sendMessage", raw=b"not json")))
        results.append(seen(*sim.call("POST", "/bot1:T/sendMessage", raw=b"")))
        boundary = "XBOUNDARYX"
        ctype = "multipart/form-data; boundary=" + boundary
        for parts in ([("chat_id", None, b"5"), ("caption", None, b"hello"), ("photo", "p.png", b"\x89PNG\x00\x01\x02")],
                      [("chat_id", None, b"5"), ("photo", "empty.png", b"")],
                      [("chat_id", None, b"5"), ("reply_markup", None, b'{"inline_keyboard": [[{"text": "Z", "callback_data": "z"}]]}'), ("document", "d.bin", b"x" * 3000)],
                      [("text", None, b"no chat")]):
            results.append(seen(*sim.call("POST", "/bot1:T/sendPhoto", raw=multipart(boundary, parts), ctype=ctype)))
        results.append(seen(*sim.call("POST", "/bot1:T/sendMessage", raw=b"chat_id=5&text=hello+world%21&n=-3&empty=", ctype="application/x-www-form-urlencoded")))
        results.append(seen(*sim.call("GET", "/_sim/history")))
    finally:
        printed = sim.stop()
    return results, printed.splitlines()


class ServerTests(unittest.TestCase):
    def test_bot_api_and_control_endpoints_answer_like_the_python_simulator(self):
        ref, ref_lines = drive("python")
        mine, mine_lines = drive("native")
        self.assertEqual(len(ref), len(mine))
        for index, (a, b) in enumerate(zip(ref, mine)):
            self.assertEqual(b, a, "request %d" % index)
        self.assertEqual(mine_lines, ref_lines)
        self.assertGreater(len(ref_lines), 25)

    def test_dropped_and_hanging_calls_and_the_scenario_file(self):
        scenario = Path(_tmp.name) / "s.json"
        scenario.write_text(json.dumps({"updates": [{"text": "a", "chat": 1}, {"text": "/b", "chat": 2}],
                                        "failures": {"sendMessage": ["drop", 429, "hang"], "getMe": [503]}}))
        outcomes = []
        for kind in ("python", "native"):
            sim = Running(kind, str(scenario))
            try:
                got = []
                got.append(sim.call("POST", "/bot1:T/sendMessage", {"chat_id": 1, "text": "x"})[0])
                got.append(seen(*sim.call("POST", "/bot1:T/sendMessage", {"chat_id": 1, "text": "y"})))
                got.append(sim.call("POST", "/bot1:T/sendMessage", {"chat_id": 1, "text": "z"}, timeout=1)[0])
                got.append(seen(*sim.call("POST", "/bot1:T/sendMessage", {"chat_id": 1, "text": "w"})))
                got.append(seen(*sim.call("POST", "/bot1:T/getMe", {})))
                got.append(seen(*sim.call("POST", "/bot1:T/getUpdates", {"offset": 2})))
            finally:
                printed = sim.stop()
            outcomes.append((got, printed.splitlines()))
        self.assertEqual(outcomes[1], outcomes[0])
        self.assertEqual(outcomes[0][0][0], -1)
        self.assertEqual(outcomes[0][0][1][0], 429)
        self.assertEqual(outcomes[0][0][2], -1)

    def test_webhook_delivery_with_the_secret_header(self):
        received = []

        class Hook(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                received.append((self.path, self.headers.get("X-Telegram-Bot-Api-Secret-Token"), json.loads(body)))
                self.send_response(200 if len(received) % 2 else 503)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Hook)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            outcomes = []
            for kind in ("python", "native"):
                del received[:]
                sim = Running(kind)
                try:
                    got = [seen(*sim.call("POST", "/_sim/webhook", {"text": "early", "chat": 1}))]
                    url = "http://127.0.0.1:%d/hook" % server.server_port
                    got.append(seen(*sim.call("POST", "/bot1:T/setWebhook", {"url": url, "secret_token": "s3cret"})))
                    got.append(seen(*sim.call("POST", "/_sim/webhook", {"text": "hi", "chat": 1})))
                    got.append(seen(*sim.call("POST", "/_sim/webhook", {"callback": "x", "user": 2})))
                    got.append(seen(*sim.call("GET", "/_sim/history")))
                    got.append(seen(*sim.call("POST", "/bot1:T/deleteWebhook", {})))
                    got.append(seen(*sim.call("POST", "/_sim/webhook", {"text": "late", "chat": 1})))
                finally:
                    sim.stop()
                outcomes.append((got, [(r[0], r[1], masked(r[2])) for r in received]))
            self.assertEqual(outcomes[1], outcomes[0])
            self.assertEqual([r[1] for r in outcomes[0][1]], ["s3cret", "s3cret"])
            self.assertEqual(outcomes[0][0][2][1]["status"], 200)
            self.assertEqual(outcomes[0][0][3][1]["status"], 503)
        finally:
            server.shutdown()
            server.server_close()


class CommandLineTests(unittest.TestCase):
    def both(self, *args, cwd=None):
        out = []
        for kind in ("python", "native"):
            r = subprocess.run(command(kind, list(args)), capture_output=True, text=True, timeout=30, env=ENV, cwd=cwd or _tmp.name, stdin=subprocess.DEVNULL)
            out.append((r.returncode, re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:P", r.stdout), r.stderr))
        return out

    def test_scenario_and_argument_errors_have_the_references_texts(self):
        d = Path(_tmp.name)
        for name, text in {"bad.json": "not json", "t5.json": '{"updates": [{"text": 5}]}', "noc.json": '{"updates": [{"chat": 1}]}', "empty.json": '{"updates": [{"chat": 1, "x": 2}]}',
                           "dup.json": '{"updates": [{"text":"a","chat":1},{"update_id":1,"message":{}}]}', "badf.json": '{"failures": {"sendMessage": [200]}}',
                           "badf2.json": '{"failures": {"sendMessage": "drop"}}', "upd.json": '{"updates": 5}', "five.json": "5", "item.json": '{"updates": [5]}'}.items():
            (d / name).write_text(text)
            ref, mine = self.both(name)
            self.assertEqual(mine, ref, name)
            self.assertEqual(ref[0], 1, name)
        for args in (["missing.json"], ["--port", "x"], ["--port"], ["--bogus"], ["a", "b"], ["--timeout", "x", "--run"], ["--run", "nothere.yus", "bad.json"],
                     ["--port=x"], ["--timeout"]):
            ref, mine = self.both(*args)
            self.assertEqual(mine, ref, args)
        self.assertEqual(self.both("--port", "x")[0][0], 2)

    def test_help(self):
        # the words are those of selfhost/cli/help.yus, the options are the reference's
        ref, mine = self.both("--help")
        self.assertEqual((ref[0], mine[0], mine[2]), (0, 0, ""))
        self.assertEqual(set(re.findall(r"--[a-z]+", ref[1])) - {"--help"}, set(re.findall(r"--[a-z]+", mine[1])))


class RunTests(unittest.TestCase):
    def conversation(self, scenario, *options, redeliver=False):
        d = Path(tempfile.mkdtemp(prefix="run-", dir=_tmp.name))
        (d / "s.json").write_text(json.dumps(scenario))
        outs = []
        for kind, bot in (("python", PROGRAMS / "sim_echo_python.yus"), ("native", PROGRAMS / "sim_echo_native.yus")):
            args = ["s.json", "--run", str(bot), *options]
            r = subprocess.run(command(kind, args), capture_output=True, text=True, timeout=120, env=ENV, cwd=d, stdin=subprocess.DEVNULL)
            text = re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:P", r.stdout).replace(str(bot), "<BOT>")
            outs.append((r.returncode, text, r.stderr))
        return outs

    def test_passing_conversation_prints_the_same_lines_and_verdict(self):
        ref, mine = self.conversation({"updates": [{"text": "hello", "chat": 5}, {"text": "bye", "chat": 6}],
                                       "expect": [{"reply_contains": "echo: hello", "chat": 5}, {"reply_count": 1, "chat": 6}, {"no_reply_to": 7}, {"reply_contains": "bye"}]})
        self.assertEqual(mine, ref)
        self.assertEqual(ref[0], 0)
        self.assertIn("all 4 checks passed", ref[1])
        self.assertIn("  bot -> sendMessage chat=5 'echo: hello'", ref[1])

    def test_failing_expectations_and_unknown_rules_exit_1(self):
        ref, mine = self.conversation({"updates": [{"text": "hello", "chat": 5}],
                                       "expect": [{"reply_contains": "nope"}, {"reply_count": 2}, {"no_reply_to": 5}, {"colour": "red"}]})
        self.assertEqual(mine, ref)
        self.assertEqual(ref[0], 1)
        self.assertEqual(ref[1].count("FAIL  "), 4)

    def test_no_expectations_and_no_updates(self):
        ref, mine = self.conversation({"updates": [{"text": "x", "chat": 1}]})
        self.assertEqual(mine, ref)
        self.assertIn("no checks were defined", ref[1])

    def test_a_failure_injected_into_the_bots_calls(self):
        ref, mine = self.conversation({"updates": [{"text": "a", "chat": 1}], "failures": {"sendMessage": [500]}, "expect": [{"reply_count": 1}]})
        self.assertEqual(mine, ref)

    def test_a_bot_that_uses_modules_only_the_reference_has_is_refused_with_status_3(self):
        d = Path(tempfile.mkdtemp(prefix="run-", dir=_tmp.name))
        (d / "s.json").write_text('{"updates": []}')
        # std.telegram, std.sqlite, std.game and std.ai are native: a bot is refused only for what the native build lacks, here a contract of five kinds (a call of a
        # function that does not exist is the program's own error since 1.0: status 1, tests/test_beginner_errors.py)
        (d / "game_bot.yus").write_text('import std.telegram as telegram\nlet x: int | str | bool | float | list[int] = 1\nprint(x, telegram)\n')
        r = subprocess.run(command("native", ["s.json", "--run", str(d / "game_bot.yus")]), capture_output=True, text=True, timeout=120, env=ENV, cwd=d)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("not available", r.stderr)
        self.assertIn("more than four members", r.stderr, "the reason names what the native build lacks")
        self.assertNotIn("a bot that uses std.telegram or std.sqlite", r.stderr, "round 20: std.telegram and std.sqlite are native; the text no longer says otherwise")
        self.assertEqual(r.stdout, "")

    def test_a_bot_that_uses_std_telegram_is_built_natively_and_converses_like_on_the_reference(self):
        # since phase 10 std.telegram is native: the bot written for the reference builds with the native compiler and `--run` gives the reference's conversation
        from test_native_sqlite import helper_dir  # the bot keeps its state in SQLite: the native std.sqlite needs the yhp-sqlite helper
        helper, problem = helper_dir()
        if problem:
            self.skipTest(problem)
        d = Path(tempfile.mkdtemp(prefix="run-", dir=_tmp.name))
        (d / "s.json").write_text(json.dumps({"updates": [{"text": "hello", "chat": 5}, {"text": "bye", "chat": 6}],
                                              "expect": [{"reply_contains": "echo: hello", "chat": 5}, {"reply_count": 1, "chat": 6}, {"no_reply_to": 7}]}))
        outs = []
        for kind in ("python", "native"):
            r = subprocess.run(command(kind, ["s.json", "--run", str(PROGRAMS / "sim_echo_python.yus")]), capture_output=True, text=True, timeout=240,
                               env=dict(ENV, YUMI_HELPER_DIR=str(helper)), cwd=d, stdin=subprocess.DEVNULL)
            outs.append((r.returncode, re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:P", r.stdout).replace(str(PROGRAMS / "sim_echo_python.yus"), "<BOT>")))
        self.assertEqual(outs[1], outs[0])
        self.assertEqual(outs[0][0], 0)
        self.assertIn("all 3 checks passed", outs[0][1])


def processes_with(marker):
    found = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                cmd = Path("/proc/%s/cmdline" % pid).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            if marker in cmd:
                found.append(int(pid))
    return found


def default_signals():
    """a test run started by `nohup` or from a background job inherits SIGHUP/SIGINT as ignored, and an ignored signal never reaches the program:
    the front end under test gets the default dispositions"""
    for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, signal.SIG_DFL)


class FrontEndSignals(unittest.TestCase):
    """killing the `yumiscript` command line must stop the yumiscript-sim it started: SIGTERM, SIGINT and SIGHUP are passed on, and SIGKILL (which cannot be caught)
    is noticed by the simulator, which watches its parent through YUMI_FRONT_PID"""

    def test_no_simulator_is_left_behind(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGKILL):
            with self.subTest(sig.name):
                port = free_port()
                marker = "telegram-sim --port %d" % port
                front = subprocess.Popen([str(TOOLS / "yumiscript"), "telegram-sim", "--port", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         env=ENV, start_new_session=True, preexec_fn=default_signals)
                try:
                    deadline = time.time() + 20
                    while time.time() < deadline and not [p for p in processes_with(marker) if p != front.pid]:
                        time.sleep(0.05)
                    children = [p for p in processes_with(marker) if p != front.pid]
                    self.assertEqual(len(children), 1, children)
                    os.kill(front.pid, sig)
                    front.wait(timeout=20)
                    deadline = time.time() + 10
                    while time.time() < deadline and processes_with(marker):
                        time.sleep(0.05)
                    self.assertEqual(processes_with(marker), [])
                finally:
                    for p in processes_with(marker):
                        os.kill(p, signal.SIGKILL)
                    if front.poll() is None:
                        front.kill()
                        front.wait()


if __name__ == "__main__":
    unittest.main()

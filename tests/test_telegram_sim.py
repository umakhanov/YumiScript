"""`yumiscript telegram-sim`: the user-facing Telegram simulator (everything local, no real token)."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from urllib import error, request

from yumiscript_core.telegram_sim import check_call, check_expectations, expand, load_scenario, msg, parse_body, sent, simulator
from test_workflow import CLI, cli


def post(url, method, body=None, raw=None, headers=None, token="1:T"):
    data = raw if raw is not None else json.dumps(body or {}).encode()
    req = request.Request(f"{url}/bot{token}/{method}" if not method.startswith("/") else url + method, data,
                          headers or {"Content-Type": "application/json"}, method="POST")
    try:
        with request.urlopen(req, timeout=10) as reply:
            return reply.status, json.loads(reply.read())
    except error.HTTPError as exc:
        with exc:
            return exc.code, json.loads(exc.read())


def multipart(fields, files):
    boundary = "XBOUNDARYX"
    out = b""
    for name, value in fields.items():
        out += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    for name, filename, content in files:
        out += (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f'Content-Type: application/octet-stream\r\n\r\n').encode() + content + b"\r\n"
    return out + f"--{boundary}--\r\n".encode(), {"Content-Type": f"multipart/form-data; boundary={boundary}"}


class ScenarioTests(unittest.TestCase):
    def test_shorthand_updates_become_real_telegram_updates(self):
        command = expand({"text": "/start now", "chat": 5}, 1)
        self.assertEqual(command["message"]["entities"], [{"type": "bot_command", "offset": 0, "length": 6}])
        self.assertEqual(command["message"]["from"]["id"], 5)
        callback = expand({"callback": "buy:1", "chat": 5, "user": 7}, 2)["callback_query"]
        self.assertEqual((callback["data"], callback["from"]["id"], callback["message"]["chat"]["id"]), ("buy:1", 7, 5))
        self.assertEqual(expand({"inline": "cats", "user": 5}, 3)["inline_query"]["query"], "cats")
        photo = expand({"photo": True, "chat": 5, "caption": "hi"}, 4)["message"]
        self.assertTrue(photo["photo"] and photo["caption"] == "hi")
        self.assertEqual(expand({"document": "a.pdf", "chat": 5}, 5)["message"]["document"]["file_name"], "a.pdf")
        full = msg(9, 5, "x")
        self.assertIs(expand(full, 1), full)  # a complete update is passed through untouched

    def test_bad_updates_are_rejected_with_a_clear_message(self):
        for bad, word in (({"text": "hi"}, "chat"), ({"chat": 5}, "needs"), ("text", "object"), ({"chat": "5", "text": "x"}, "chat")):
            with self.assertRaises(ValueError) as caught:
                expand(bad, 1)
            self.assertIn(word, str(caught.exception))

    def test_load_scenario_validates_the_file(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "s.json"
            path.write_text('[{"text": "/start", "chat": 5}, {"text": "hi", "chat": 5}]')
            scenario = load_scenario(path)
            self.assertEqual([u["update_id"] for u in scenario["updates"]], [1, 2])
            for text, word in (("not json", "cannot read"), ('{"updates": 5}', "scenario is"),
                               ('{"updates": [], "failures": {"sendMessage": [200]}}', "failures"),
                               ('{"updates": [], "failures": {"sendMessage": ["boom"]}}', "failures"),
                               ('[{"update_id": 1, "message": {}}, {"update_id": 1, "message": {}}]', "unique")):
                path.write_text(text)
                with self.assertRaises(ValueError) as caught:
                    load_scenario(path)
                self.assertIn(word, str(caught.exception))
            with self.assertRaises(ValueError):
                load_scenario(Path(temp) / "missing.json")

    def test_expectations_pass_and_fail(self):
        calls = [("sendMessage", {"chat_id": 5, "text": "Hello Ann"}, 0), ("sendMessage", {"chat_id": 6, "text": "Bye"}, 0)]
        rules = [{"reply_contains": "Hello", "chat": 5}, {"reply_contains": "Bye", "chat": 5}, {"reply_count": 1, "chat": 6},
                 {"no_reply_to": 7}, {"no_reply_to": 6}, {"surprise": 1}]
        self.assertEqual([ok for _, ok in check_expectations(rules, calls)], [True, False, True, True, False, False])


class SimulatorServerTests(unittest.TestCase):
    def test_strict_mode_reports_what_real_telegram_would_reject(self):
        self.assertIn("message text is empty", check_call("sendMessage", {"chat_id": 1, "text": "  "}, []))
        self.assertIn("message is too long (limit 4096 characters)", check_call("sendMessage", {"chat_id": 1, "text": "x" * 4097}, []))
        self.assertIn("chat_id is required", check_call("sendMessage", {"text": "x"}, []))
        self.assertIn("caption is too long (limit 1024 characters)", check_call("sendPhoto", {"chat_id": 1, "photo": "id", "caption": "c" * 1025}, []))
        self.assertIn("callback_data is longer than 64 bytes", check_call(
            "sendMessage", {"chat_id": 1, "text": "x", "reply_markup": {"inline_keyboard": [[{"text": "b", "callback_data": "я" * 40}]]}}, []))
        self.assertEqual(check_call("sendMessage", {"chat_id": 1, "text": "ok"}, []), [])
        self.assertIn("message is too long (limit 4096 characters)", check_call("sendMessage", {"chat_id": 1, "text": "\U0001f600" * 2049}, []))       # counted in UTF-16
        self.assertEqual(check_call("sendMessage", {"chat_id": 1, "text": "\U0001f600" * 2048}, []), [])
        self.assertIn("callback_data is empty", check_call("sendMessage", {"chat_id": 1, "text": "x", "reply_markup": {"inline_keyboard": [[{"text": "a", "callback_data": ""}]]}}, []))
        self.assertIn("inline_keyboard is a list of rows, and a row is a list of buttons", check_call("sendMessage", {"chat_id": 1, "text": "x", "reply_markup": {"inline_keyboard": [{"text": "a", "callback_data": "a"}]}}, []))
        for text, wrong in (("<b>a</b> &lt; <a href='x'>b</a>", ""), ("a < b", "&lt;"), ("<p>a</p>", "<p>"), ("<b>a", "no end tag"), ("<b><i>a</b></i>", "unexpected")):
            self.assertIn(wrong, " ".join(check_call("sendMessage", {"chat_id": 1, "text": text, "parse_mode": "HTML"}, [])), text)
            self.assertEqual(bool(wrong), bool(check_call("sendMessage", {"chat_id": 1, "text": text, "parse_mode": "HTML"}, [])), text)
        with simulator(strict=True) as (url, fake):
            status, body = post(url, "sendMessage", {"chat_id": 1, "text": ""})
            self.assertEqual((status, body["ok"]), (400, False))
            self.assertIn("empty", body["description"])
            self.assertEqual(post(url, "sendMessage", {"chat_id": 1, "text": "fine"})[0], 200)
        with simulator() as (url, fake):  # tests keep the old permissive behaviour
            self.assertEqual(post(url, "sendMessage", {"chat_id": 1, "text": ""})[0], 200)

    def test_failures_are_injected_in_order_then_service_recovers(self):
        with simulator(failures={"sendMessage": [429, 502, "drop"]}) as (url, fake):
            statuses = []
            for _ in range(4):
                try:
                    statuses.append(post(url, "sendMessage", {"chat_id": 1, "text": "x"})[0])
                except (error.URLError, ConnectionError, OSError):
                    statuses.append("drop")
            self.assertEqual(statuses, [429, 502, "drop", 200])
            status, body = post(url, "sendMessage", {"chat_id": 1, "text": "x"})
            self.assertEqual(status, 200)
            failed = [post(url, "getMe")][0]
            self.assertTrue(failed[1]["result"]["is_bot"])
        with simulator(failures={"sendMessage": [429]}) as (url, fake):
            status, body = post(url, "sendMessage", {"chat_id": 1, "text": "x"})
            self.assertEqual(body["parameters"]["retry_after"], 1)

    def test_control_endpoints_queue_updates_and_show_history(self):
        with simulator() as (url, fake):
            self.assertEqual(post(url, "/_sim/updates", [{"text": "/start", "chat": 5}, {"callback": "x", "chat": 5}])[1]["queued"], 2)
            ids = [u["update_id"] for u in post(url, "getUpdates", {"offset": 0})[1]["result"]]
            self.assertEqual(ids, [1, 2])
            self.assertEqual(post(url, "getUpdates", {"offset": 3})[1]["result"], [])
            post(url, "sendMessage", {"chat_id": 5, "text": "hello"})
            with request.urlopen(url + "/_sim/history", timeout=10) as reply:
                history = json.loads(reply.read())
            self.assertEqual([c["method"] for c in history["calls"]], ["sendMessage"])
            self.assertEqual(post(url, "/_sim/failures", {"sendMessage": [503]})[0], 200)
            self.assertEqual(post(url, "sendMessage", {"chat_id": 5, "text": "x"})[0], 503)
            self.assertEqual(post(url, "/_sim/updates", {"chat": 5})[0], 400)  # nothing to say -> clear 400, not a crash
            self.assertEqual(post(url, "/_sim/nope", {})[0], 404)

    def test_redelivery_returns_the_same_updates_again_even_after_they_were_acknowledged(self):
        with simulator([msg(1, 5, "a"), msg(2, 5, "b")]) as (url, fake):
            self.assertEqual(len(post(url, "getUpdates", {"offset": 3})[1]["result"]), 0)
            self.assertEqual(post(url, "/_sim/redeliver", {"update_ids": [2]})[1]["queued"], 1)
            again = post(url, "getUpdates", {"offset": 3})[1]["result"]
            self.assertEqual([u["update_id"] for u in again], [2])
            self.assertEqual(post(url, "getUpdates", {"offset": 3})[1]["result"], [])  # delivered once per request

    def test_media_requests_are_parsed_and_checked(self):
        body, headers = multipart({"chat_id": "5", "caption": "c"}, [("photo", "cat.png", b"PNGDATA")])
        fields, files = parse_body(headers["Content-Type"], body)
        self.assertEqual((fields["chat_id"], files), (5, [{"field": "photo", "filename": "cat.png", "bytes": 7}]))
        with simulator(strict=True) as (url, fake):
            self.assertEqual(post(url, "sendPhoto", raw=body, headers=headers)[0], 200)
            empty, headers2 = multipart({"chat_id": "5"}, [("document", "e.txt", b"")])
            status, answer = post(url, "sendDocument", raw=empty, headers=headers2)
            self.assertEqual(status, 400)
            self.assertIn("is empty", answer["description"])
            huge, headers3 = multipart({"chat_id": "5"}, [("photo", "big.png", b"x" * (10 * 1024 * 1024 + 1))])
            self.assertIn("over the 10 MB limit", post(url, "sendPhoto", raw=huge, headers=headers3)[1]["description"])
            no_file = post(url, "sendPhoto", {"chat_id": 5})
            self.assertIn("no file", no_file[1]["description"])
            with request.urlopen(url + "/file/bot1:T/documents/file.bin", timeout=10) as reply:
                self.assertTrue(reply.read())

    def test_invalid_json_gets_400_not_a_hang(self):
        with simulator() as (url, fake):
            self.assertEqual(post(url, "sendMessage", raw=b"{broken")[0], 400)

    def test_webhook_updates_are_forwarded_with_the_secret_header(self):
        received = []

        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                received.append((self.headers.get("X-Telegram-Bot-Api-Secret-Token"), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

        hook = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=hook.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (hook.shutdown(), hook.server_close()))
        with simulator() as (url, fake):
            self.assertFalse(post(url, "/_sim/webhook", {"text": "hi", "chat": 5})[1]["ok"])  # not registered yet
            post(url, "setWebhook", {"url": f"http://127.0.0.1:{hook.server_port}/hook", "secret_token": "s3cret"})
            answer = post(url, "/_sim/webhook", {"text": "hi", "chat": 5})[1]
            self.assertEqual((answer["ok"], answer["status"]), (True, 200))
            self.assertEqual(received[0][0], "s3cret")
            self.assertEqual(received[0][1]["message"]["text"], "hi")
            post(url, "deleteWebhook", {})
            self.assertFalse(post(url, "/_sim/webhook", {"text": "hi", "chat": 5})[1]["ok"])


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        cli("init", "bot", "--template", "telegram", cwd=self.dir)
        self.bot = self.dir / "bot"

    def sim(self, scenario, *args):
        path = self.bot / "scenario.json"
        path.write_text(json.dumps(scenario), encoding="utf-8")
        return subprocess.run([*CLI, "telegram-sim", "scenario.json", "--run", *args], cwd=self.bot, capture_output=True, text=True,
                              encoding="utf-8", timeout=90)

    def test_run_prints_the_conversation_and_passes_expectations_and_idempotency(self):
        result = self.sim({"updates": [{"text": "/start", "chat": 5}, {"callback": "name", "chat": 5}, {"text": "Аня", "chat": 5}],
                           "expect": [{"reply_contains": "Привет", "chat": 5}, {"reply_contains": "Как тебя зовут", "chat": 5}]},
                          "--redeliver")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("bot -> sendMessage chat=5", result.stdout)
        self.assertIn("PASS  idempotency", result.stdout)
        self.assertNotIn("FAIL", result.stdout)
        self.assertNotIn("SIMULATOR_TOKEN", result.stderr)

    def test_run_fails_with_exit_code_1_when_an_expectation_is_not_met(self):
        result = self.sim({"updates": [{"text": "/start", "chat": 5}], "expect": [{"reply_contains": "this text is never sent"}]})
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL  a reply contains 'this text is never sent'", result.stdout)

    def test_run_survives_injected_429_and_502_from_the_bot_api(self):
        result = self.sim({"updates": [{"text": "/start", "chat": 5}], "failures": {"sendMessage": [429, 502]},
                           "expect": [{"reply_contains": "Привет", "chat": 5}]})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_bad_scenario_file_is_a_readable_error_not_a_traceback(self):
        path = self.bot / "bad.json"
        path.write_text("{oops")
        result = subprocess.run([*CLI, "telegram-sim", "bad.json", "--run"], cwd=self.bot, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot read scenario", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_a_bot_that_never_answers_fails_the_run(self):
        (self.bot / "silent").mkdir()
        (self.bot / "silent" / "main.yus").write_text("import std.telegram as tg\nlet bot = tg.bot()\ntg.run(bot)\n", encoding="utf-8")
        path = self.bot / "s.json"
        path.write_text('[{"text": "hello", "chat": 5}]')
        result = subprocess.run([*CLI, "telegram-sim", "s.json", "--run", "silent/main.yus", "--timeout", "20"], cwd=self.bot,
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL  the bot answered at least once", result.stdout)


if __name__ == "__main__":
    unittest.main()

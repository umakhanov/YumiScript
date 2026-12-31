"""Local Telegram Bot API simulator: lets a bot be checked completely before a real token is connected.

Used by the test-suite (`simulator`, `msg`, `sent`) and by the user command `yumiscript telegram-sim`.
No real Telegram server, token or network beyond 127.0.0.1 is involved. Not simulated: Telegram's own
rate limits (only what a scenario injects), file storage (downloads return a fixed dummy file), message
edit history, and anything a real Telegram client would render.
"""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib import error, request

MEDIA_METHODS = {"sendPhoto": 10, "sendDocument": 50, "sendVideo": 50, "sendAudio": 50, "sendVoice": 50, "sendAnimation": 50,
                 "sendMediaGroup": 50, "sendSticker": 50}
ADMIN_PREFIX = "/_sim/"
DUMMY_FILE = b"simulated file content"


# ------------------------------------------------------------------ request parsing
def parse_body(content_type, raw):
    """JSON, urlencoded or multipart/form-data -> (fields, files). files: list of {field, filename, bytes}."""
    files = []
    if "multipart/form-data" in content_type and "boundary=" in content_type:
        boundary = content_type.split("boundary=")[1].strip('"').encode()
        fields = {}
        for part in raw.split(b"--" + boundary):
            if b'name="' not in part:
                continue
            head, _, value = part.partition(b"\r\n\r\n")
            if value.endswith(b"\r\n"):
                value = value[:-2]
            name = head.split(b'name="')[1].split(b'"')[0].decode("utf-8", "replace")
            if b'filename="' in head:
                files.append({"field": name, "filename": head.split(b'filename="')[1].split(b'"')[0].decode("utf-8", "replace"),
                              "bytes": len(value)})
            else:
                text = value.decode("utf-8", "replace")
                try:
                    fields[name] = json.loads(text) if text[:1] in "[{" else (int(text) if text.lstrip("-").isdigit() else text)
                except ValueError:
                    fields[name] = text
        return fields, files
    if "x-www-form-urlencoded" in content_type:
        from urllib.parse import parse_qsl
        return {k: int(v) if v.lstrip("-").isdigit() else v for k, v in parse_qsl(raw.decode("utf-8", "replace"))}, files
    return json.loads(raw or b"{}"), files


HTML_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "span", "tg-spoiler", "a", "tg-emoji", "tg-time", "code", "pre", "blockquote"}


def utf16(text):
    """Telegram counts so: a letter behind U+FFFF, most of the emoji, is two"""
    return len(text) + sum(1 for c in text if ord(c) > 0xFFFF)


def html_problem(text):
    """"" or why Telegram cannot read the marks of parse_mode HTML"""
    still_open = []
    for piece in text.split("<")[1:]:
        tag, end, _ = piece.partition(">")
        if not end:
            return "can't parse entities: a < that begins no tag is written &lt;"
        name = (tag.split() or [""])[0].lower()
        if name.startswith("/"):
            if not still_open or still_open.pop() != name[1:]:
                return f"can't parse entities: unexpected end tag <{name}>"
        elif name not in HTML_TAGS:
            return f"can't parse entities: unsupported start tag <{name}>"
        else:
            still_open.append(name)
    return f"can't parse entities: no end tag for <{still_open[-1]}>" if still_open else ""


def check_call(method, data, files):
    """What real Telegram would complain about; returns a list of problems (empty = fine)."""
    problems = []
    chat = data.get("chat_id")
    if method in ("sendMessage", "editMessageText") and not isinstance(data.get("text"), str):
        problems.append("text is required")
    elif method in ("sendMessage", "editMessageText"):
        if not data["text"].strip():
            problems.append("message text is empty")
        if utf16(data["text"]) > 4096:
            problems.append("message is too long (limit 4096 characters)")
    if isinstance(data.get("parse_mode"), str) and data["parse_mode"].upper() == "HTML":
        for name in ("text", "caption"):
            if isinstance(data.get(name), str) and html_problem(data[name]):
                problems.append(html_problem(data[name]))
    if method.startswith("send") and chat in (None, ""):
        problems.append("chat_id is required")
    if method in MEDIA_METHODS:
        if not files and not any(isinstance(data.get(k), str) and data.get(k) for k in
                                 ("photo", "document", "video", "audio", "voice", "animation", "sticker", "media")) and method != "sendMediaGroup":
            problems.append("no file or file_id was sent")
        for item in files:
            if item["bytes"] == 0:
                problems.append(f"file {item['filename']!r} is empty")
            if item["bytes"] > MEDIA_METHODS[method] * 1024 * 1024:
                problems.append(f"file {item['filename']!r} is over the {MEDIA_METHODS[method]} MB limit for {method}")
        if isinstance(data.get("caption"), str) and utf16(data["caption"]) > 1024:
            problems.append("caption is too long (limit 1024 characters)")
    markup = data.get("reply_markup")
    if isinstance(markup, dict):
        for row in markup.get("inline_keyboard", []):
            if not isinstance(row, list):
                problems.append("inline_keyboard is a list of rows, and a row is a list of buttons")
                continue
            for button in row:
                if isinstance(button, dict) and button.get("callback_data") == "":
                    problems.append("callback_data is empty")
                if isinstance(button, dict) and isinstance(button.get("callback_data"), str) and len(button["callback_data"].encode()) > 64:
                    problems.append("callback_data is longer than 64 bytes")
    return problems


# ------------------------------------------------------------------ the HTTP handler
class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def reply(self, status, payload, raw=None):
        raw = raw if raw is not None else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.path.startswith(ADMIN_PREFIX):
            return self.admin("GET", b"")
        if self.path.startswith("/file/bot"):
            return self.reply(200, None, DUMMY_FILE)
        self.reply(404, {"ok": False, "description": "not found"})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.startswith(ADMIN_PREFIX):
            return self.admin("POST", raw)
        method = self.path.rsplit("/", 1)[-1]
        try:
            data, files = parse_body(self.headers.get("Content-Type", ""), raw)
        except ValueError:
            return self.reply(400, {"ok": False, "error_code": 400, "description": "bad request: invalid JSON"})
        server = self.server
        with server.lock:
            server.calls.append((method, data, time.monotonic()))
            failure = server.failures.get(method, []) and server.failures[method].pop(0)
            number = len(server.calls)
        problems = check_call(method, data, files) if method != "getUpdates" else []
        if method in MEDIA_METHODS or problems:
            with server.lock:
                server.history.append({"method": method, "files": files, "problems": problems, "at": time.time()})
        elif method != "getUpdates":
            with server.lock:
                server.history.append({"method": method, "files": [], "problems": [], "at": time.time()})
        if method != "getUpdates" and server.on_call:
            server.on_call(method, data, files, problems)
        if method == "getUpdates":
            time.sleep(0.01)
            offset = data.get("offset", 0) if isinstance(data.get("offset"), int) else 0
            with server.lock:
                server.max_offset = max(server.max_offset, offset)
                result = [u for u in server.updates if u["update_id"] >= offset]
                if server.redeliver:
                    result = result + server.redeliver
                    server.redeliver = []
            if not result and server.hold:
                time.sleep(0.15)
        elif method == "getMe":
            result = {"id": 123456, "is_bot": True, "first_name": "Simulator", "username": "test_bot"}
        elif method in ("setWebhook", "deleteWebhook"):
            with server.lock:
                server.webhook = ({"url": data.get("url"), "secret_token": data.get("secret_token")} if method == "setWebhook" else None)
            result = True
        elif method == "getFile":
            result = {"file_id": data.get("file_id"), "file_path": "documents/file.bin", "file_size": len(DUMMY_FILE)}
        elif method == "getChatMember":
            result = {"status": "administrator" if data.get("user_id") in server.admins else "member", "user": {"id": data.get("user_id"), "is_bot": False, "first_name": "Tester"}}
        elif method == "stopPoll":
            last = server.polls[-1] if server.polls else {"question": "", "options": []}
            result = {"id": f"poll-{len(server.polls)}", "question": last["question"], "options": [{"text": one, "voter_count": 0} for one in last["options"]], "total_voter_count": 0, "is_closed": True}
        else:
            result = {"message_id": number, "username": "test_bot", "date": int(time.time()),
                      "chat": {"id": data.get("chat_id"), "type": "supergroup" if type(data.get("chat_id")) is int and data["chat_id"] < 0 else "private"}}
            if method == "sendPoll":
                options = data["options"] if isinstance(data.get("options"), list) else []
                server.polls.append({"question": str(data.get("question", "")), "options": [str(one.get("text", "")) if isinstance(one, dict) else str(one) for one in options]})
                result["poll"] = {"id": f"poll-{len(server.polls)}"}
        if failure == "drop":
            self.close_connection = True
            return
        if failure == "hang":
            time.sleep(server.hang_seconds)
            self.close_connection = True
            return
        if not failure and server.strict and problems:
            return self.reply(400, {"ok": False, "error_code": 400, "description": "Bad Request: " + "; ".join(problems)})
        status = failure or 200
        payload = {"ok": True, "result": result} if status == 200 else {
            "ok": False, "error_code": status, "description": "simulated failure", "parameters": {"retry_after": 1}}
        self.reply(status, payload)

    # control endpoints for the user: /_sim/history, /_sim/updates, /_sim/failures, /_sim/redeliver, /_sim/webhook
    def admin(self, verb, raw):
        server, action = self.server, self.path[len(ADMIN_PREFIX):].split("?")[0]
        try:
            body = json.loads(raw or b"{}") if verb == "POST" else {}
            if action == "history" and verb == "GET":
                with server.lock:
                    out = [{"method": m, "data": d} for m, d, _ in server.calls if m != "getUpdates"]
                return self.reply(200, {"ok": True, "calls": out, "media": [h for h in server.history if h["files"] or h["problems"]],
                                        "webhook": server.webhook})
            if action == "updates" and verb == "POST":
                items = body if isinstance(body, list) else [body]
                with server.lock:
                    for item in items:
                        server.updates.append(expand(item, server.next_id()))
                return self.reply(200, {"ok": True, "queued": len(items)})
            if action == "failures" and verb == "POST":
                with server.lock:
                    for method, statuses in body.items():
                        server.failures.setdefault(method, []).extend(statuses if isinstance(statuses, list) else [statuses])
                return self.reply(200, {"ok": True})
            if action == "redeliver" and verb == "POST":
                with server.lock:
                    wanted = body.get("update_ids")
                    server.redeliver.extend(u for u in server.updates if wanted is None or u["update_id"] in wanted)
                return self.reply(200, {"ok": True, "queued": len(server.redeliver)})
            if action == "webhook" and verb == "POST":
                return self.reply(200, deliver_webhook(server, expand(body, server.next_id())))
        except (ValueError, KeyError, TypeError) as exc:
            return self.reply(400, {"ok": False, "description": f"bad control request: {exc}"})
        self.reply(404, {"ok": False, "description": "unknown control endpoint"})


def deliver_webhook(server, update):
    """POST an update to the URL the bot registered with setWebhook, with Telegram's secret header."""
    hook = server.webhook
    if not hook or not hook.get("url"):
        return {"ok": False, "description": "the bot has not called setWebhook"}
    headers = {"Content-Type": "application/json"}
    if hook.get("secret_token"):
        headers["X-Telegram-Bot-Api-Secret-Token"] = hook["secret_token"]
    req = request.Request(hook["url"], json.dumps(update).encode(), headers, method="POST")
    try:
        with request.urlopen(req, timeout=10) as reply:
            return {"ok": True, "status": reply.status, "update_id": update["update_id"]}
    except error.HTTPError as exc:
        exc.close()
        return {"ok": exc.code < 400, "status": exc.code, "update_id": update["update_id"]}
    except OSError as exc:
        return {"ok": False, "description": f"webhook unreachable: {exc}"}


# ------------------------------------------------------------------ building updates
def msg(update_id, chat, text="hi", user=None, chat_type="private", **extra):
    out = {"update_id": update_id, "message": {"message_id": update_id, "chat": {"id": chat, "type": chat_type},
                                               "from": {"id": user or chat}, "text": text, **extra}}
    return out


def expand(item, update_id):
    """Scenario shorthand -> a full Telegram update. Full updates (with update_id) pass through unchanged.

    {"text": "/start", "chat": 5}   {"callback": "buy:1", "chat": 5}   {"photo": true, "chat": 5, "caption": "x"}
    {"document": "a.pdf", "chat": 5}   {"inline": "query text", "user": 5}   optional: user, type, name, message_id
    {"join": "Ann", "chat": -7}   {"vote": [1], "user": 5, "poll": "poll-1"}   "to": 4 makes it an answer to a message of person 4"""
    if not isinstance(item, dict):
        raise ValueError("an update must be an object")
    if "update_id" in item:
        return item
    chat = item.get("chat", item.get("user"))
    user = item.get("user", chat)
    if type(user) is not int:
        raise ValueError('"chat" or "user" (an integer id) is required')
    sender = {"id": user, "is_bot": False, "first_name": item.get("name", "Tester")}
    place = {"id": chat if type(chat) is int else user}
    place["type"] = item.get("type", "supergroup" if place["id"] < 0 else "private")
    if "inline" in item:
        return {"update_id": update_id, "inline_query": {"id": str(update_id), "from": sender, "query": str(item["inline"]), "offset": ""}}
    if "callback" in item:
        return {"update_id": update_id, "callback_query": {"id": str(update_id), "from": sender, "chat_instance": "sim", "data": str(item["callback"]),
                                                           "message": {"message_id": item.get("message_id", 1), "date": 0, "chat": place}}}
    if "vote" in item:
        return {"update_id": update_id, "poll_answer": {"poll_id": str(item.get("poll", "poll-1")), "user": sender, "option_ids": item["vote"] if isinstance(item["vote"], list) else [item["vote"]]}}
    message = {"message_id": update_id, "date": int(time.time()), "chat": place, "from": sender}
    if "join" in item:
        names = item["join"] if isinstance(item["join"], list) else [item["join"]]
        message["new_chat_members"] = [{"id": user + n, "is_bot": False, "first_name": str(name)} for n, name in enumerate(names)]
    if "to" in item:
        if type(item["to"]) is not int:
            raise ValueError('"to" is the id of the person whose message this one answers')
        message["reply_to_message"] = {"message_id": 1, "date": 0, "chat": place, "from": {"id": item["to"], "is_bot": False, "first_name": f"Tester {item['to']}"}, "text": "..."}
    if "photo" in item:
        message["photo"] = [{"file_id": f"photo-{update_id}", "file_unique_id": f"u{update_id}", "width": 640, "height": 480}]
    if "document" in item:
        message["document"] = {"file_id": f"doc-{update_id}", "file_unique_id": f"d{update_id}", "file_name": str(item["document"])}
    if "caption" in item:
        message["caption"] = str(item["caption"])
    if "text" in item:
        text = str(item["text"])
        message["text"] = text
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    if not any(k in message for k in ("text", "photo", "document", "caption", "new_chat_members")):
        raise ValueError('an update needs "text", "callback", "photo", "document", "inline", "join" or "vote"')
    return {"update_id": update_id, "message": message}


class Simulator(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, updates=(), failures=None, hold=True, port=0, strict=False, on_call=None):
        super().__init__(("127.0.0.1", port), Fake)
        self.updates, self.failures, self.calls, self.history = list(updates), failures or {}, [], []
        self.lock, self.hold, self.strict, self.on_call = threading.Lock(), hold, strict, on_call
        self.redeliver, self.webhook, self.max_offset, self.hang_seconds = [], None, 0, 30
        self.admins, self.polls = [], []
        self.counter = max([u["update_id"] for u in self.updates], default=0)

    def next_id(self):
        self.counter += 1
        return self.counter

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"


@contextmanager
def simulator(updates=(), failures=None, hold=True, strict=False):
    """Context manager used by the tests: yields (url, server) with `server.calls` as (method, data, time)."""
    server = Simulator(updates, failures, hold, 0, strict)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
    thread.start()
    try:
        yield server.url, server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def sent(fake, method="sendMessage"):
    return [data for name, data, _ in fake.calls if name == method]


# ------------------------------------------------------------------ scenarios and the checking run
def load_scenario(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read scenario {path}: {exc}") from None
    if isinstance(data, list):
        data = {"updates": data}
    if not isinstance(data, dict) or not isinstance(data.get("updates", []), list):
        raise ValueError('a scenario is a list of updates or {"updates": [...], "failures": {...}, "expect": [...]}')
    updates = [expand(item, number) for number, item in enumerate(data.get("updates", []), 1)]
    ids = [u["update_id"] for u in updates]
    if len(set(ids)) != len(ids):
        raise ValueError("update_id values must be unique")
    failures = data.get("failures", {})
    if not isinstance(failures, dict) or not all(isinstance(v, list) and all(x in ("drop", "hang") or (type(x) is int and 400 <= x <= 599) for x in v)
                                                 for v in failures.values()):
        raise ValueError('"failures" maps a Bot API method to a list of 429, 5xx, "drop" or "hang"')
    return {"updates": updates, "failures": {k: list(v) for k, v in failures.items()}, "expect": data.get("expect", []),
            "redeliver": bool(data.get("redeliver", False)), "admins": _admins(data.get("admins", []))}


def _admins(ids):
    if not isinstance(ids, list):
        raise ValueError('"admins" is a list of ids: the administrators of the groups')
    return ids


def words_of(data):
    """the words of a call that a person reads: a text, the words under a picture, a rich message, a question with its answers, the answers of the inline mode"""
    if "text" in data or "caption" in data:
        return str(data.get("text", data.get("caption", "")))
    if isinstance(data.get("rich_message"), dict):
        return str(data["rich_message"].get("markdown", data["rich_message"].get("html", "")))
    if "question" in data and isinstance(data.get("options"), list):
        return str(data["question"]) + ": " + ", ".join(str(one.get("text", "")) if isinstance(one, dict) else str(one) for one in data["options"])
    if isinstance(data.get("results"), list):
        return ", ".join(str(one.get("title", one.get("id", ""))) if isinstance(one, dict) else "" for one in data["results"])
    return ""


def describe(method, data, files, problems):
    chat = data.get("chat_id", "")
    text = words_of(data)
    line = f"  bot -> {method}" + (f" chat={chat}" if chat != "" else "") + (f" {text!r}" if text else "")
    markup = data.get("reply_markup")
    if isinstance(markup, dict) and markup.get("inline_keyboard"):
        line += " buttons=" + ",".join(str(b.get("text")) for row in markup["inline_keyboard"] for b in row if isinstance(b, dict))
    for item in files:
        line += f" file={item['filename']}({item['bytes']}B)"
    if problems:
        line += "  PROBLEM: " + "; ".join(problems)
    return line


def check_expectations(expect, calls):
    """Each expectation: {"reply_contains": text, "chat": id?}, {"reply_count": n, "chat": id?}, {"no_reply_to": chat}."""
    results = []
    messages = [(d.get("chat_id"), str(d.get("text", ""))) for m, d, _ in calls if m == "sendMessage"]
    for rule in expect:
        chat = rule.get("chat")
        pool = [t for c, t in messages if chat is None or c == chat]
        if "reply_contains" in rule:
            results.append((f"a reply contains {rule['reply_contains']!r}" + (f" (chat {chat})" if chat is not None else ""),
                            any(str(rule["reply_contains"]) in t for t in pool)))
        elif "shows" in rule:
            results.append((f"the bot shows {rule['shows']!r}" + (f" (chat {chat})" if chat is not None else ""),
                            any(str(rule["shows"]) in words_of(d) for m, d, _ in calls if m != "getUpdates" and (chat is None or d.get("chat_id") == chat))))
        elif "reply_count" in rule:
            results.append((f"{rule['reply_count']} reply(ies)" + (f" in chat {chat}" if chat is not None else ""), len(pool) == rule["reply_count"]))
        elif "no_reply_to" in rule:
            results.append((f"no reply to chat {rule['no_reply_to']}", not [t for c, t in messages if c == rule["no_reply_to"]]))
        else:
            results.append((f"unknown expectation {rule!r}", False))
    return results


def run_checked(scenario, bot_file, project, redeliver=False, timeout=30.0, out=print, extra_env=None):
    """Start the bot against the simulator, feed the scenario, print the conversation, run checks. Returns an exit code."""
    state_dir = tempfile.mkdtemp(prefix="yumiscript-sim-")
    server = Simulator(scenario["updates"], scenario["failures"], True, 0, True,
                       on_call=lambda m, d, f, p: out(describe(m, d, f, p)))
    server.admins = scenario.get("admins", [])
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
    root = str(Path(__file__).resolve().parent.parent)
    env = {**os.environ, "TELEGRAM_BOT_TOKEN": "123456:SIMULATOR_TOKEN_NOT_REAL", "TELEGRAM_API_URL": server.url,
           "YUMI_DB": os.path.join(state_dir, "bot.sqlite"), "PYTHONPATH": root + os.pathsep + os.environ.get("PYTHONPATH", ""),
           **(extra_env or {})}
    out(f"simulator on {server.url}; starting the bot ({bot_file})")
    last = max((u["update_id"] for u in scenario["updates"]), default=0)
    child = subprocess.Popen([sys.executable, "-c", "import sys; from yumiscript import main; sys.exit(main(sys.argv[1:]))", "run", str(bot_file)],
                             cwd=project, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    log = []
    threading.Thread(target=lambda: [log.append(line) for line in child.stdout], daemon=True).start()
    problems_found = []
    try:
        end, quiet_since, seen = time.monotonic() + timeout, None, 0
        while time.monotonic() < end and child.poll() is None:
            with server.lock:
                consumed = server.max_offset > last
                calls = sum(1 for m, _, _ in server.calls if m != "getUpdates")  # polling itself is not activity
            if consumed and calls == seen:
                quiet_since = quiet_since or time.monotonic()
                if time.monotonic() - quiet_since > 1.5:
                    break
            else:
                quiet_since = None
            seen = calls
            time.sleep(0.05)
        if child.poll() is not None and not any(m != "getUpdates" for m, _, _ in server.calls):
            out("the bot exited before answering:\n" + "".join(log)[-1500:])
            return 1
        with server.lock:
            first = [(m, d, t) for m, d, t in server.calls]
        replies_before = len([1 for m, _, _ in first if m == "sendMessage"])
        if redeliver:
            out("redelivering every update (Telegram does this after a timeout)...")
            with server.lock:
                server.redeliver.extend(server.updates)
            time.sleep(2.0)
            replies_after = len([1 for m, _, _ in server.calls if m == "sendMessage"])
            ok = replies_after == replies_before
            problems_found.append(("idempotency: redelivered updates produce no new replies", ok))
        for label, ok in check_expectations(scenario["expect"], first):
            problems_found.append((label, ok))
        for item in server.history:
            for problem in item["problems"]:
                problems_found.append((f"{item['method']}: {problem}", False))
        if not any(m != "getUpdates" for m, _, _ in server.calls):
            problems_found.append(("the bot answered at least once", False))
    finally:
        child.terminate()
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        if child.stdout:
            child.stdout.close()
        server.shutdown()
        server.server_close()
    out("")
    for label, ok in problems_found:
        out(("PASS  " if ok else "FAIL  ") + label)
    if any(not ok for _, ok in problems_found):
        output = "".join(log).strip()
        if output:
            out("\nbot output:\n" + output[-1500:])
        return 1
    out(f"\nall {len(problems_found)} checks passed" if problems_found else "\nno checks were defined; the conversation above is what the bot did")
    return 0


def serve_forever(scenario, port, out=print):
    server = Simulator(scenario["updates"], scenario["failures"], True, port, True,
                       on_call=lambda m, d, f, p: out(describe(m, d, f, p)))
    server.admins = scenario.get("admins", [])
    out(f"Telegram simulator: {server.url}")
    out(f"In another terminal run your bot with:  TELEGRAM_API_URL={server.url} TELEGRAM_BOT_TOKEN=123456:SIMULATOR_TOKEN_NOT_REAL yumiscript run")
    out(f"Send a message to it:  curl -s {server.url}/_sim/updates -d '{{\"text\": \"/start\", \"chat\": 5}}'")
    out(f"See everything the bot did:  curl -s {server.url}/_sim/history        Stop: Ctrl+C")
    try:
        server.serve_forever(poll_interval=.05)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0

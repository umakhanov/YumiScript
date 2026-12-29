"""A LOCAL fake of the Telegram Bot API (plain HTTP on 127.0.0.1) for testing native bots.  Not Telegram: it implements only what the tests need.

  * POST /bot<TOKEN>/getUpdates  {offset, timeout}: updates with update_id >= offset (older ones are confirmed and dropped), long polling up to `timeout`
    seconds (capped at 3 s here) until something is queued
  * POST /bot<TOKEN>/sendMessage {chat_id, text}: records the message; 400 for an empty text or a missing chat_id; 403 for chats listed in `blocked`
  * POST /bot<TOKEN>/getMe
  * a wrong token -> 401 {"ok": false, "error_code": 401, "description": "Unauthorized"}, an unknown method -> 404
  * failure injection: `failures[method]` is a list consumed one call at a time: an int = that HTTP status (429 carries parameters.retry_after=1),
    "drop" = close the connection without answering, "garbage" = a body that is not JSON, "badutf8" = a 200 answer holding bytes that are not UTF-8
  * it refuses what Telegram refuses, with Telegram's words (`refuse`): lengths are counted in UTF-16, HTML is parsed, a message that is edited to what it says already is "not modified", a button has
    64 bytes, an unknown or old press of a button cannot be answered, a group that became a supergroup names its new number, a second getUpdates ends the first one with 409
Real Telegram needs TLS (api.telegram.org): this fake is offered over plain HTTP, TLS is tested separately with a self-signed local server."""
import html
import http.server
import json
import os
import re
import secrets
import threading
import time


def form_parts(raw, kind):
    """the fields and the files of multipart/form-data"""
    fields, files = {}, {}
    for one in raw.split(b"--" + kind.split("boundary=")[1].encode())[1:-1]:
        head, body = one[2:-2].split(b"\r\n\r\n", 1)
        name, file = re.search(rb'[ ;]name="([^"]*)"', head)[1].decode(), re.search(rb'filename="([^"]*)"', head)
        if file:
            files[name] = (file[1].decode(), body)
        else:
            fields[name] = body.decode()
    return fields, files


TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "span", "tg-spoiler", "a", "tg-emoji", "tg-time", "code", "pre", "blockquote"}
MODIFIED = "Bad Request: message is not modified: specified new message content and reply markup are exactly the same as a current content and reply markup of the message"


def utf16(text):
    return len(text.encode("utf-16-le")) // 2


def shown(text, mode):
    """the text behind the marks of parse_mode, or a tuple (code, words)"""
    if (mode or "").upper() != "HTML":
        return text
    out, open_tags, at = "", [], 0
    while at < len(text):
        if text[at] == "<":
            m = re.match(r"<(/?)([a-zA-Z0-9-]*)([^>]*)>", text[at:])
            place = len(text[:at].encode())
            if not m:
                return 400, "Bad Request: can't parse entities: Unclosed start tag at byte offset %d" % place
            if m[1]:
                if not open_tags or open_tags.pop() != m[2].lower():
                    return 400, "Bad Request: can't parse entities: Unexpected end tag at byte offset %d" % place
            elif m[2].lower() not in TAGS:
                return 400, "Bad Request: can't parse entities: Unsupported start tag \"%s\" at byte offset %d" % (m[2], place)
            else:
                open_tags.append(m[2].lower())
            at += len(m[0])
        elif text[at] == "&":
            m = re.match(r"&(lt|gt|amp|quot|#[0-9]+|#x[0-9a-fA-F]+);", text[at:])
            out += html.unescape(m[0]) if m else "&"
            at += len(m[0]) if m else 1
        else:
            out += text[at]
            at += 1
    if open_tags:
        return 400, "Bad Request: can't parse entities: Can't find end tag corresponding to start tag \"%s\"" % open_tags[-1]
    return out


def bad_markup(markup):
    if isinstance(markup, str):
        try:
            markup = json.loads(markup)
        except ValueError:
            return "Bad Request: can't parse reply keyboard markup JSON object"
    if markup is None:
        return None
    if not isinstance(markup, dict):
        return "Bad Request: object expected as reply markup"
    for name in ("inline_keyboard", "keyboard"):
        rows = markup.get(name, [])
        if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
            return "Bad Request: field \"%s\" of the %s must be an Array of Arrays" % (name, "InlineKeyboardMarkup" if name == "inline_keyboard" else "ReplyKeyboardMarkup")
        for button in [b for row in rows for b in row]:
            if name == "keyboard" and isinstance(button, str):
                continue
            if not isinstance(button, dict) or not isinstance(button.get("text"), str) or not button["text"]:
                return "Bad Request: can't parse %s: Field \"text\" must be of type String" % ("inline keyboard button" if name == "inline_keyboard" else "keyboard button")
            data = button.get("callback_data")
            if data is not None and not isinstance(data, str):
                return "Bad Request: can't parse inline keyboard button: Field \"callback_data\" must be of type String"
            if data is not None and not 1 <= len(data.encode()) <= 64:
                return "Bad Request: BUTTON_DATA_INVALID"
            if name == "inline_keyboard" and len(button) < 2:
                return "Bad Request: can't parse inline keyboard button: Text buttons are unallowed in the inline keyboard"
    return None


class FakeTelegram:
    def __init__(self, token=None, tls=None, port=0):
        """tls = (certificate PEM, key PEM): serve HTTPS (a test certificate for the host name the program under test uses); port: a fixed port (443 in a chroot test)."""
        # a fresh random token per fake: a stray client of an earlier test that still polls a re-used port gets 401 and cannot consume the
        # failures / updates of this test (the one unexplained failure of the first integration run looked exactly like that)
        self.token = token or "%d:%s" % (100000 + secrets.randbelow(900000), secrets.token_hex(8))
        if os.environ.get("APPS_TEST_FIXED_TOKEN") and token is None:
            self.token = "123456:TEST-TOKEN"      # the pre-fix behaviour, kept as a switch so that tests/apps/stress_suite.py can measure the failure rate before the fix
        self.meta = []                            # (method, client address, monotonic time) of every call, for diagnostics
        self.lock = threading.Condition()
        self.updates = []
        self.next_update_id = 1000
        self.sent = []
        self.calls = []          # (method, params)
        self.failures = {}
        self.blocked = set()
        self.files = {}          # path -> bytes: what GET /file/bot<TOKEN>/PATH gives
        self.more = {}           # method -> f(params) for what a test adds: the result, or (code, words) for an error.  The files of a form stand in params["_files"]
        self.tested = False      # was it asked under /bot<TOKEN>/test/METHOD, the test environment
        self.delays = {}         # method -> seconds to wait before answering (a slow Bot API)
        self.migrated = {}       # the number of an old group -> its number as a supergroup
        self.last_message = 5000
        self.pressed = None      # a set: the presses of buttons (callback_query ids) that can be answered; None: every one
        self.messages = {}       # (chat, message_id) -> [text, markup] of what the bot has sent
        self.webhook = None
        self.asked_last = None, 0.0
        self.polling = 0         # the number of the getUpdates that is waited for now
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def reply(self, status, payload, raw=None):
                body = raw if raw is not None else json.dumps(payload).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                self.close_connection = True

            def do_GET(self):
                start = "/file/bot%s/" % outer.token
                data = outer.files.get(self.path[len(start):]) if self.path.startswith(start) else None
                self.send_response(404 if data is None else 200)
                self.send_header("Content-Length", str(len(data or b"")))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data or b"")
                self.close_connection = True

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                parts = self.path.split("/")
                if len(parts) == 4 and parts[2] == "test":
                    outer.tested = True
                    parts = [parts[0], parts[1], parts[3]]
                if len(parts) != 3 or not parts[1].startswith("bot"):
                    return self.reply(404, {"ok": False, "error_code": 404, "description": "Not Found"})
                if parts[1][3:] != outer.token:
                    return self.reply(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
                method = parts[2]
                try:
                    if "multipart" in (self.headers.get("Content-Type") or ""):
                        fields, files = form_parts(raw, self.headers["Content-Type"])
                        params = {**fields, "_files": files}
                    else:
                        params = json.loads(raw or b"{}")
                except ValueError:
                    return self.reply(400, {"ok": False, "error_code": 400, "description": "Bad Request: invalid JSON"})
                with outer.lock:
                    outer.calls.append((method, params))
                    outer.meta.append((method, self.client_address, round(time.monotonic(), 3)))
                    queue = outer.failures.get(method) or []
                    pause = outer.delays.get(method, 0)
                    failure = queue.pop(0) if queue else None
                if pause:
                    time.sleep(pause)
                if failure == "drop":
                    self.close_connection = True
                    self.connection.close()
                    return
                if failure == "garbage":
                    return self.reply(200, None, b"<html>not json</html>")
                if failure == "badutf8":
                    # HTTP 200 and well-formed JSON except for bytes that are not UTF-8 (in a field the client ignores, and in the description)
                    return self.reply(200, None, b'{"ok": true, "result": [], "note": "\xff\xfe\xc0\x80", "description": "bad \xed\xa0\x80 bytes"}')
                if isinstance(failure, int):
                    payload = {"ok": False, "error_code": failure, "description": "Too Many Requests: retry after 1" if failure == 429 else "injected failure"}
                    if failure == 429:
                        payload["parameters"] = {"retry_after": 1}
                    return self.reply(failure, payload)
                if method == "setWebhook":
                    outer.webhook = params if params.get("url") else None
                    return self.reply(200, {"ok": True, "result": True})
                if method == "deleteWebhook":
                    outer.webhook = None
                    return self.reply(200, {"ok": True, "result": True})
                refused = outer.refuse(method, params)
                if refused:
                    payload = {"ok": False, "error_code": refused[0], "description": refused[1]}
                    if len(refused) > 2:
                        payload["parameters"] = refused[2]
                    return self.reply(refused[0], payload)
                if method == "getUpdates":
                    if outer.webhook:
                        return self.reply(409, {"ok": False, "error_code": 409, "description": "Conflict: can't use getUpdates method while webhook is active; use deleteWebhook to delete the webhook first"})
                    with outer.lock:
                        outer.polling += 1
                        mine = outer.polling
                        outer.lock.notify_all()
                    offset, limit = params.get("offset", 0), params.get("limit", 100)
                    with outer.lock:
                        if offset == outer.asked_last[0] and time.monotonic() < outer.asked_last[1] + 0.5:
                            limit = 1           # Client::process_get_updates_query: the same question at once again gets one update
                        outer.asked_last = offset, time.monotonic()

                    def confirm():
                        # as the server of the Bot API does it (TQueue::get): a number more than ten behind the end is "in the future", it confirms nothing and the queue is given from its beginning
                        if offset <= outer.next_update_id + 11:
                            outer.updates = [u for u in outer.updates if u["update_id"] >= offset]
                    wait = min(float(params.get("timeout", 0)), 3.0)
                    deadline = time.monotonic() + wait
                    with outer.lock:
                        confirm()
                        while not outer.updates and time.monotonic() < deadline:
                            outer.lock.wait(timeout=max(0.0, min(0.1, deadline - time.monotonic())))
                            if outer.polling != mine:
                                break
                            confirm()
                        result = outer.updates[:min(100, limit)]
                        late = outer.polling != mine
                    if late:
                        return self.reply(409, {"ok": False, "error_code": 409, "description": "Conflict: terminated by other getUpdates request; make sure that only one bot instance is running"})
                    return self.reply(200, {"ok": True, "result": result})
                if method == "sendMessage":
                    chat_id, text = params.get("chat_id"), params.get("text")
                    marks = {}
                    if params.get("parse_mode"):
                        kinds = {"b": "bold", "i": "italic", "a": "text_link", "code": "code", "pre": "pre"}
                        marks["entities"] = [{"type": kinds[tag], "offset": 0, "length": 1} for tag in re.findall(r"<(b|i|a|code|pre)[ >]", text)]
                    with outer.lock:
                        outer.sent.append({"chat_id": chat_id, "text": text})
                        mid = outer.remember(params)
                    return self.reply(200, {"ok": True, "result": {"message_id": mid, "chat": {"id": chat_id, "type": "private"}, "date": int(time.time()), "text": shown(text, params.get("parse_mode")), **marks}})
                if method == "getMe":
                    return self.reply(200, {"ok": True, "result": {"id": 123456, "is_bot": True, "first_name": "Fake", "username": "fake_bot"}})
                if method == "editMessageText" and method not in outer.more:
                    key = (params["chat_id"], params["message_id"]) if "chat_id" in params else (None, params["inline_message_id"])
                    outer.messages[key] = [params["text"], params.get("reply_markup")]
                    return self.reply(200, {"ok": True, "result": {"message_id": key[1], "text": params["text"], "chat": {"id": key[0], "type": "private"}, "date": 1} if "chat_id" in params else True})
                if method in ("answerCallbackQuery", "deleteMessage") and method not in outer.more:
                    if method == "deleteMessage":
                        outer.messages.pop((params.get("chat_id"), params.get("message_id")), None)
                    return self.reply(200, {"ok": True, "result": True})
                if method in ("sendPhoto", "sendVideo", "sendDocument", "sendVoice", "sendAudio", "sendAnimation", "sendVideoNote", "sendSticker") and method not in outer.more:
                    return self.reply(200, {"ok": True, "result": {"message_id": outer.remember(params), "date": 1, "chat": {"id": params["chat_id"], "type": "private"}}})
                if method in outer.more:
                    with outer.lock:
                        result = outer.more[method](params)
                    if isinstance(result, tuple):
                        return self.reply(result[0], {"ok": False, "error_code": result[0], "description": result[1]})
                    return self.reply(200, {"ok": True, "result": result})
                return self.reply(404, {"ok": False, "error_code": 404, "description": "Not Found"})

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self.httpd.server_address[1]
        self.base = "http://127.0.0.1:%d" % self.port
        if tls:
            import ssl
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*tls)
            self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
            self.base = "https://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def remember(self, params):
        self.last_message += 1
        self.messages[(params.get("chat_id"), self.last_message)] = [params.get("text"), params.get("reply_markup")]
        return self.last_message

    def refuse(self, method, params):
        """(code, words) or (code, words, parameters) of what Telegram does not take; None when it is right"""
        chat = params.get("chat_id")
        writes = method.startswith("send") or method.startswith("editMessage")
        if writes and "inline_message_id" not in params:
            if chat is None or chat == "":
                return 400, "Bad Request: chat_id is empty"
            if chat in self.migrated:
                return 400, "Bad Request: group chat was upgraded to a supergroup chat", {"migrate_to_chat_id": self.migrated[chat]}
            if chat in self.blocked:
                return 403, "Forbidden: bot was blocked by the user"
        if method in ("sendMessage", "editMessageText"):
            text = params.get("text")
            if isinstance(text, (int, float)):
                text = str(text)
            if not isinstance(text, str) or text.strip() == "":
                return 400, "Bad Request: message text is empty"
            text = shown(text, params.get("parse_mode"))
            if isinstance(text, tuple):
                return text
            if utf16(text) > 4096:
                return 400, "Bad Request: message is too long" if method == "sendMessage" else "Bad Request: MESSAGE_TOO_LONG"
        if isinstance(params.get("caption"), str):
            text = shown(params["caption"], params.get("parse_mode"))
            if isinstance(text, tuple):
                return text
            if utf16(text) > 1024:
                return 400, "Bad Request: message caption is too long"
        if "reply_markup" in params and (words := bad_markup(params["reply_markup"])):
            return 400, words
        if method == "editMessageText" and method not in self.more:
            key = (chat, params.get("message_id")) if "inline_message_id" not in params else (None, params["inline_message_id"])
            known = self.messages.get(key)
            if known is None and key[0] is not None:
                return 400, "Bad Request: message can't be edited" if isinstance(key[1], int) and key[1] < 5000 else "Bad Request: message to edit not found"
            if known == [params["text"], params.get("reply_markup")]:
                return 400, MODIFIED
        if method == "deleteMessage" and method not in self.more and isinstance(params.get("message_id"), int) and params["message_id"] > 5000 and (chat, params["message_id"]) not in self.messages:
            return 400, "Bad Request: message to delete not found"
        if method == "answerCallbackQuery":
            if self.pressed is not None and params.get("callback_query_id") not in self.pressed:
                return 400, "Bad Request: query is too old and response timeout expired or query ID is invalid"
            if utf16(params.get("text") or "") > 200:
                return 400, "Bad Request: MESSAGE_TOO_LONG"
        return None

    def push_text(self, chat_id, text, **extra):
        return self.push({"message": dict({"message_id": 1, "from": {"id": chat_id, "is_bot": False, "first_name": "T"}, "chat": {"id": chat_id, "type": "private"}, "date": int(time.time()), "text": text}, **extra)})

    def push(self, update):
        with self.lock:
            self.next_update_id += 1
            u = dict(update, update_id=self.next_update_id)
            self.updates.append(u)
            self.lock.notify_all()
            return u["update_id"]

    def wait_sent(self, n, timeout=15):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                if len(self.sent) >= n:
                    return list(self.sent)
            time.sleep(0.02)
        raise AssertionError("expected %d sent messages, got %r" % (n, self.sent))

    def offsets(self):
        with self.lock:
            return [p.get("offset") for m, p in self.calls if m == "getUpdates"]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

"""Synchronous Telegram Bot API adapter with ordered, durable polling."""
from contextlib import closing, contextmanager
import hashlib
import hmac
import http.client
import json
import re
import os
import secrets
from pathlib import Path
import signal
import sqlite3
import sys
import threading
import time
from collections import OrderedDict
from threading import current_thread, main_thread
from urllib import error, request
from urllib.parse import parse_qsl, urlencode, urlsplit

from . import concurrency, workers
from .auth_store import AuthStore, stamp
from .frontend import YumiScriptError
from .stdlib_io import NoRedirect
from . import fsprobe

MAX_BODY = 4 * 1024 * 1024
TOKEN = re.compile(r"[0-9]+:[A-Za-z0-9_-]+\Z")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")
SECRET = re.compile(r"[A-Za-z0-9_-]{1,256}\Z")
# Methods that can be repeated after a network failure without a visible duplicate.
SAFE_RETRY = frozenset({"getMe", "getFile", "getChat", "getChatMember", "getWebhookInfo", "setWebhook",
                        "deleteWebhook", "answerCallbackQuery", "deleteMessage", "editMessageText",
                        "editMessageReplyMarkup", "setMyCommands", "sendChatAction"})
# Methods that are not subject to the outgoing-message limiter.
UNLIMITED = frozenset({"getMe", "getUpdates", "getFile", "getChat", "getChatMember", "getWebhookInfo",
                       "setWebhook", "deleteWebhook", "answerCallbackQuery", "setMyCommands"})
FSM_TTL = 24 * 3600
FSM_MAX = 16 * 1024
SEEN_KEEP = 7 * 24 * 3600
MEMORY_SEEN = 20000


class TelegramError(YumiScriptError):
    def __init__(self, code, retry=0, words=""):
        self.code, self.retry = code, retry
        super().__init__(f"Telegram API error ({code})" + (f": {words}" if words else ""))


class Bucket:
    """Token bucket; `take()` returns how many seconds the caller must wait."""
    def __init__(self, rate, burst):
        self.rate, self.burst, self.tokens, self.stamp = rate, burst, burst, time.monotonic()

    def take(self):
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.stamp) * self.rate)
        self.stamp = now
        self.tokens -= 1
        return 0.0 if self.tokens >= 0 else -self.tokens / self.rate


class SendLimiter:
    """Telegram allows ~1 message/s per chat and ~30/s overall; waiting beats a 429 ban."""
    def __init__(self, per_chat=1.0, burst=3, total=30.0):
        self.configure(per_chat, burst, total)
        self.lock = threading.Lock()
        self.chats = {}

    def configure(self, per_chat, burst, total):
        self.per_chat, self.burst, self.total = per_chat, burst, total
        self.overall = Bucket(total, max(1, int(total))) if total else None
        self.chats = {}

    def wait_time(self, chat):
        with self.lock:
            delay = self.overall.take() if self.overall else 0.0
            if self.per_chat and chat is not None:
                if len(self.chats) > 10000:
                    now = time.monotonic()
                    self.chats = {k: b for k, b in self.chats.items() if now - b.stamp < 60}
                bucket = self.chats.setdefault(chat, Bucket(self.per_chat, self.burst))
                delay = max(delay, bucket.take())
            return delay

    def acquire(self, chat):
        delay = self.wait_time(chat)
        if delay > 0:
            concurrency.sleep(min(delay, 60))


class Bot:
    def __init__(self, token=None, endpoint=None, database=None, admins=None):
        endpoint = endpoint or os.environ.get("TELEGRAM_API_URL") or "https://api.telegram.org"
        if token is None or token == "":
            token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise YumiScriptError("set a valid TELEGRAM_BOT_TOKEN")
        url = urlsplit(endpoint)
        if endpoint.rstrip("/") != "https://api.telegram.org" and not (
            url.scheme == "http" and url.hostname in ("127.0.0.1", "::1", "localhost")
            and not (url.username or url.password or url.path.strip("/") or url.query or url.fragment)
        ):
            raise YumiScriptError("Telegram API endpoint must be official HTTPS or loopback HTTP")
        if admins is None and os.environ.get("TELEGRAM_ADMIN_IDS"):
            try:
                admins = [int(x) for x in os.environ["TELEGRAM_ADMIN_IDS"].split(",") if x.strip()]
            except ValueError:
                raise YumiScriptError("TELEGRAM_ADMIN_IDS must be comma-separated integers") from None
        if admins is not None and (not isinstance(admins, list) or any(type(x) is not int for x in admins)):
            raise YumiScriptError("admin IDs must be a list of integers")
        self.token, self.endpoint, self.database = token, endpoint.rstrip("/"), database
        self.admins = frozenset(admins or [])
        self.handlers, self.middleware, self.states = [], [], {}
        self.fsm, self.seen, self.onces = {}, OrderedDict(), OrderedDict()
        self.limiter = SendLimiter()
        self.workers, self.grace, self.error_handler = 16, 10, None
        self.stopping, self.busy = threading.Event(), False
        self.pending, self.lock = [], threading.Lock()
        self.offset = 0
        self.identity = token.split(":", 1)[0]
        self.running = False
        opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
        self.open = opener.open
        if database is not None:
            with self.connect() as db:
                db.execute("CREATE TABLE IF NOT EXISTS telegram_state (bot TEXT, chat INTEGER, user INTEGER, value TEXT, PRIMARY KEY(bot,chat,user))")
                db.execute("CREATE TABLE IF NOT EXISTS telegram_offset (bot TEXT PRIMARY KEY, next INTEGER)")
                db.execute("CREATE TABLE IF NOT EXISTS telegram_seen (bot TEXT, update_id INTEGER, status TEXT, at REAL, PRIMARY KEY(bot,update_id))")
                db.execute("CREATE TABLE IF NOT EXISTS telegram_once (bot TEXT, key TEXT, at REAL, PRIMARY KEY(bot,key))")
                db.execute("CREATE TABLE IF NOT EXISTS telegram_fsm (bot TEXT, chat INTEGER, user INTEGER, value TEXT, at REAL, PRIMARY KEY(bot,chat,user))")
                db.execute("DELETE FROM telegram_seen WHERE at < ?", [time.time() - SEEN_KEEP])
                row = db.execute("SELECT next FROM telegram_offset WHERE bot=?", [self.identity]).fetchone()
                self.offset = row[0] if row else 0

    @contextmanager
    def connect(self):
        try:
            with closing(sqlite3.connect(self.database, timeout=5)) as db, db:
                yield db
        except sqlite3.Error:
            raise YumiScriptError("Telegram state database operation failed") from None

    def request_once(self, method, data, timeout, upload=None):
        try:
            content_type = "application/json"
            if upload is None:
                body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
            else:
                boundary = secrets.token_hex(24)
                content_type = "multipart/form-data; boundary=" + boundary
                field, filename, content = upload
                sections = []
                for key, value in data.items():
                    sections.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
                sections.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
                body = b"".join([*sections, content, f'\r\n--{boundary}--\r\n'.encode()])
            if len(body) > MAX_BODY:
                raise YumiScriptError("Telegram request exceeds size limit")
            req = request.Request(f"{self.endpoint}/bot{self.token}/{method}", body,
                                  {"Content-Type": content_type}, method="POST")
            with concurrency.waiting():  # other handlers run while this one waits for Telegram
                try:
                    reply = self.open(req, timeout=timeout)
                except error.HTTPError as exc:
                    reply = exc
                with reply:
                    code = reply.status
                    raw = reply.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise TelegramError("response too large")
            try:
                payload = json.loads(raw)
            except (ValueError, RecursionError):
                raise TelegramError(code if code >= 400 else "invalid response") from None
        except (OSError, EOFError, http.client.HTTPException):
            raise TelegramError("connection") from None
        if not isinstance(payload, dict):
            raise TelegramError("invalid response")
        if code < 400 and payload.get("ok") is True and "result" in payload:
            return payload["result"]
        parameters = payload.get("parameters")
        retry = parameters.get("retry_after", 1) if isinstance(parameters, dict) else 1
        delay = max(1, retry) if type(retry) is int else 1
        failure = payload.get("error_code", code)
        words = payload.get("description")
        words = words.replace(self.token, "***").replace(self.endpoint, "***").replace("\n", " ").strip()[:300] if isinstance(words, str) else ""
        raise TelegramError(failure if type(failure) is int else code, delay, words)

    def call(self, method, params=None, timeout=15, *, upload=None):
        if not isinstance(method, str) or not NAME.fullmatch(method):
            raise YumiScriptError("invalid Telegram method name")
        if params is not None and not isinstance(params, dict):
            raise YumiScriptError("Telegram parameters must be a map")
        if type(timeout) not in (int, float) or not 1 <= timeout <= 120:
            raise YumiScriptError("Telegram HTTP timeout must be 1–120 seconds")
        if method not in UNLIMITED:
            chat = (params or {}).get("chat_id")
            self.limiter.acquire(chat if isinstance(chat, (int, str)) else None)
        for attempt in range(3):
            try:
                return self.request_once(method, params or {}, timeout, upload)
            except TelegramError as exc:
                last = attempt == 2
                if exc.code == 429 and exc.retry <= 60 and not last:
                    concurrency.sleep(exc.retry)  # the request was rejected, so repeating it is safe
                elif method in SAFE_RETRY and not last and (exc.code == "connection" or (type(exc.code) is int and 500 <= exc.code <= 599)):
                    concurrency.sleep(0.5 * (attempt + 1))
                else:
                    raise

    def context(self, update):
        callback = update.get("callback_query") or {}
        message = update.get("message") or callback.get("message") or {}
        sender = callback.get("from") or message.get("from") or {}
        chat = (message.get("chat") or {}).get("id")
        user = sender.get("id")
        text = message.get("text") or ""
        command = text.split(maxsplit=1)[0][1:].lower() if text.startswith("/") else ""
        if "@" in command:
            command, mentioned = command.split("@", 1)
            if not getattr(self, "username", None):
                self.username = self.call("getMe")["username"].lower()
            if mentioned != self.username:
                return None
        return {"bot": self, "update": update, "chat": chat, "user": user, "text": text,
                "message_id": message.get("message_id"), "command": command,
                "callback_id": callback.get("id"), "data": callback.get("data"),
                "admin": user in self.admins, "sender": sender, "message": message,
                "chat_type": (message.get("chat") or {}).get("type", ""),
                "args": text.split()[1:] if command else []}

    def dispatch(self, update):
        """Run middleware and handlers. One handler runs per group; groups run in ascending order."""
        if not isinstance(update, dict) or type(update.get("update_id")) is not int:
            raise YumiScriptError("invalid Telegram update")
        ctx = self.context(update)
        if ctx is None:
            return
        callback = update.get("callback_query")
        for fn in self.middleware:
            if fn(ctx) is False:
                return
        text, command = ctx["text"], ctx["command"]
        step = None
        for group in sorted({h[4] for h in self.handlers}):
            for kind, key, fn, predicate, level in self.handlers:
                if level != group:
                    continue
                if kind == "step":
                    if callback or not ctx["message"]:
                        continue
                    if step is None:
                        step = (fsm_load(ctx) or {}).get("step") or ""
                    matches = step == key
                else:
                    matches = ((kind == "command" and not callback and command == key)
                               or (kind == "callback" and bool(callback) and (key is None or ctx["data"] == key))
                               or (kind == "text" and not callback and bool(text))
                               or (kind == "message" and not callback and bool(ctx["message"])))
                if matches and (predicate is None or predicate(ctx)):
                    fn(ctx)
                    break

    # -- idempotent delivery: a redelivered update that already finished is skipped
    def claim(self, update_id):
        """True when this update must be processed (first delivery, or an earlier attempt never finished)."""
        if self.database is None:
            with self.lock:
                return self.seen.get(update_id) not in ("done", "failed")
        with self.connect() as db:
            row = db.execute("SELECT status FROM telegram_seen WHERE bot=? AND update_id=?", [self.identity, update_id]).fetchone()
            if row and row[0] in ("done", "failed"):
                return False
            db.execute("INSERT INTO telegram_seen VALUES (?,?,?,?) ON CONFLICT(bot,update_id) DO UPDATE SET status='processing'",
                       [self.identity, update_id, "processing", time.time()])
        return True

    def finish(self, update_id, status):
        if self.database is None:
            with self.lock:
                self.seen[update_id] = status
                self.seen.move_to_end(update_id)
                while len(self.seen) > MEMORY_SEEN:
                    self.seen.popitem(last=False)
            return
        with self.connect() as db:
            db.execute("UPDATE telegram_seen SET status=?, at=? WHERE bot=? AND update_id=?",
                       [status, time.time(), self.identity, update_id])

    def handle(self, update):
        """Dispatch once; a failing handler is reported and does not stop the bot or loop forever."""
        update_id = update["update_id"]
        if not self.claim(update_id):
            return False
        try:
            self.dispatch(update)
        except (concurrency.Cancelled, KeyboardInterrupt):
            raise  # not finished: the update will be delivered again
        except BaseException as exc:
            self.finish(update_id, "failed")
            self.report(update, exc)
            return True
        self.finish(update_id, "done")
        return True

    def report(self, update, exc):
        concurrency.log_error("telegram update %s" % update.get("update_id"), exc)
        if self.error_handler is not None:
            try:
                self.error_handler(self.context(update) or {"bot": self, "update": update}, str(exc) or type(exc).__name__)
            except Exception as inner:
                concurrency.log_error("telegram on_error", inner)

    def commit_offset(self, next_offset):
        if next_offset <= self.offset:
            return
        if self.database is not None:
            with self.connect() as db:
                db.execute("INSERT INTO telegram_offset VALUES (?,?) ON CONFLICT(bot) DO UPDATE SET next=excluded.next",
                           [self.identity, next_offset])
        self.offset = next_offset

    def poll(self, timeout=25):
        if type(timeout) is not int or not 0 <= timeout <= 50:
            raise YumiScriptError("long polling timeout must be 0–50 seconds")
        updates = self.call("getUpdates", {"offset": self.offset, "timeout": timeout,
                            "allowed_updates": ["message", "callback_query"]}, timeout + 10)
        if not isinstance(updates, list) or any(not isinstance(x, dict) or type(x.get("update_id")) is not int for x in updates):
            raise TelegramError("invalid update batch")
        fresh = sorted((u for u in updates if u["update_id"] >= self.offset), key=lambda x: x["update_id"])
        if self.workers == 1 or len(fresh) < 2:
            for update in fresh:
                self.busy = True  # a stop request now waits for this handler instead of interrupting it
                try:
                    self.handle(update)
                finally:
                    self.busy = False
                self.commit_offset(update["update_id"] + 1)
                if self.stopping.is_set():
                    break
        else:
            self.handle_parallel(fresh)
        return len(updates)

    def handle_parallel(self, updates):
        """Different chats run at the same time; one chat is always processed in order."""
        chains = OrderedDict()
        for update in updates:
            ctx_chat = ((update.get("message") or (update.get("callback_query") or {}).get("message") or {}).get("chat") or {}).get("id")
            chains.setdefault(ctx_chat if ctx_chat is not None else ("u", update["update_id"]), []).append(update)
        slots = threading.Semaphore(self.workers)

        def chain(items):
            with concurrency.waiting():
                slots.acquire()
            try:
                for update in items:
                    self.handle(update)
            finally:
                slots.release()
        concurrency.enter()
        tasks = [concurrency.Task(chain, "telegram-chat", (items,)) for items in chains.values()]
        with self.lock:
            self.pending = tasks
        try:
            for task in tasks:
                with concurrency.waiting():
                    task.finished.wait()
        except BaseException:
            self.drain(self.grace)  # let in-flight handlers finish before the process leaves
            raise
        finally:
            with self.lock:
                self.pending = []
        for task in tasks:
            if task.cancelled or (task.error is not None and not isinstance(task.error, Exception)):
                return  # a handler did not finish: keep the offset so Telegram redelivers it
        self.commit_offset(updates[-1]["update_id"] + 1)

    def drain(self, grace):
        """Wait for running handlers, then cancel whatever is still going."""
        with self.lock:
            tasks = list(self.pending)
        end = time.monotonic() + grace
        for task in tasks:
            with concurrency.waiting():
                task.finished.wait(max(0, end - time.monotonic()))
        for task in tasks:
            if not task.finished.is_set():
                task.cancel()

    def run(self, timeout=25, max_polls=None):
        if max_polls is not None and (type(max_polls) is not int or max_polls < 1):
            raise YumiScriptError("max_polls must be a positive integer")
        if self.running:
            raise YumiScriptError("Telegram poller already running")
        workers.refuse_in_worker("bot.run (Telegram long polling)")
        self.running = True
        self.stopping.clear()
        previous = None
        def stop(*_):
            self.stopping.set()
            if not self.busy:
                raise KeyboardInterrupt
        if current_thread() is main_thread():
            previous = signal.signal(signal.SIGTERM, stop)
        delay = 1
        try:
            polls = 0
            while (max_polls is None or polls < max_polls) and not self.stopping.is_set() and not concurrency.SHUTDOWN.is_set():
                try:
                    self.poll(timeout)
                except TelegramError as exc:
                    if exc.code not in ("connection", 429) and not (type(exc.code) is int and 500 <= exc.code <= 599):
                        raise
                    if exc.code == 429 and exc.retry > 3600:
                        raise
                    pause = max(delay, exc.retry) if exc.code == 429 else delay
                    print("Telegram: transient API error; retrying", file=sys.stderr, flush=True)
                    concurrency.sleep(pause)
                    delay = min(delay * 2, 60)
                else:
                    delay = 1
                    polls += 1
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            self.drain(self.grace)
            if previous is not None:
                signal.signal(signal.SIGTERM, previous)


def register(bot, kind, key, fn, predicate, group=0):
    if not callable(fn) or (predicate is not None and not callable(predicate)):
        raise YumiScriptError("expected a Telegram handler and optional filter")
    if type(group) is not int or not -100 <= group <= 100:
        raise YumiScriptError("handler group must be an integer from -100 to 100")
    bot.handlers.append((kind, key, fn, predicate, group))


def before(bot, handler):
    if not callable(handler):
        raise YumiScriptError("expected Telegram middleware")
    bot.middleware.append(handler)


# ---------------------------------------------------------------- filters (predicates over ctx)
MEDIA_KINDS = {"photo", "document", "video", "voice", "audio", "sticker", "location", "contact", "animation"}


def is_private(ctx):
    return ctx.get("chat_type") == "private"


def is_group(ctx):
    return ctx.get("chat_type") in ("group", "supergroup")


def is_admin(ctx):
    return bool(ctx.get("admin"))


def match(pattern, flags=""):
    if not isinstance(pattern, str) or len(pattern) > 500:
        raise YumiScriptError("expected a regular expression up to 500 characters")
    try:
        rx = re.compile(pattern, re.I if "i" in flags else 0)
    except re.error:
        raise YumiScriptError("invalid regular expression") from None
    return lambda ctx: rx.search(ctx.get("text") or "") is not None


def has(kind):
    if kind not in MEDIA_KINDS:
        raise YumiScriptError("filter has() expects one of: " + ", ".join(sorted(MEDIA_KINDS)))
    return lambda ctx: kind in (ctx.get("message") or {})


def from_users(ids):
    if not isinstance(ids, list) or any(type(x) is not int for x in ids):
        raise YumiScriptError("expected a list of user IDs")
    allowed = frozenset(ids)
    return lambda ctx: ctx.get("user") in allowed


def all_of(filters):
    if not isinstance(filters, list) or not all(callable(f) for f in filters):
        raise YumiScriptError("expected a list of filters")
    return lambda ctx: all(f(ctx) for f in filters)


def any_of(filters):
    if not isinstance(filters, list) or not all(callable(f) for f in filters):
        raise YumiScriptError("expected a list of filters")
    return lambda ctx: any(f(ctx) for f in filters)


def negate(f):
    if not callable(f):
        raise YumiScriptError("expected a filter")
    return lambda ctx: not f(ctx)


# ---------------------------------------------------------------- limits, errors, shutdown
def limits(bot, per_chat=1.0, burst=3, total=30.0, workers=None, grace=None):
    """Outgoing rate (messages/s per chat, burst, messages/s overall; 0 disables) and handler workers."""
    for name, value in (("per_chat", per_chat), ("total", total)):
        if type(value) not in (int, float) or not 0 <= value <= 1000:
            raise YumiScriptError(f"{name} must be a rate from 0 to 1000")
    if type(burst) is not int or not 1 <= burst <= 1000:
        raise YumiScriptError("burst must be 1..1000")
    bot.limiter.configure(float(per_chat), burst, float(total))
    if workers is not None:
        if type(workers) is not int or not 1 <= workers <= 64:
            raise YumiScriptError("workers must be 1..64")
        bot.workers = workers
    if grace is not None:
        if type(grace) not in (int, float) or not 0 <= grace <= 300:
            raise YumiScriptError("grace must be 0..300 seconds")
        bot.grace = grace


def on_error(bot, fn):
    if not callable(fn):
        raise YumiScriptError("expected an error handler fn(ctx, message)")
    bot.error_handler = fn


def stop(bot):
    bot.stopping.set()


def once(ctx, key):
    """True the first time `key` is seen for this bot, false afterwards (survives restarts with a database)."""
    bot = ctx["bot"]
    if not isinstance(key, str) or not 1 <= len(key) <= 200:
        raise YumiScriptError("once() needs a text key up to 200 characters")
    if bot.database is None:
        with bot.lock:
            if key in bot.onces:
                return False
            bot.onces[key] = True
            while len(bot.onces) > MEMORY_SEEN:
                bot.onces.popitem(last=False)
            return True
    with bot.connect() as db:
        cursor = db.execute("INSERT OR IGNORE INTO telegram_once VALUES (?,?,?)", [bot.identity, key, time.time()])
        return cursor.rowcount == 1


# ---------------------------------------------------------------- dialogue steps (FSM)
def fsm_key(ctx):
    key = ctx["chat"], ctx["user"]
    if not all(type(x) is int for x in key):
        raise YumiScriptError("dialogue steps need a chat and sender")
    return key


def fsm_load(ctx):
    bot, key = ctx["bot"], fsm_key(ctx)
    if bot.database is None:
        with bot.lock:
            entry = bot.fsm.get(key)
    else:
        with bot.connect() as db:
            row = db.execute("SELECT value, at FROM telegram_fsm WHERE bot=? AND chat=? AND user=?", [bot.identity, *key]).fetchone()
        entry = {**json.loads(row[0]), "at": row[1]} if row else None
    if entry and time.time() - entry.get("at", 0) > FSM_TTL:
        fsm_clear(ctx)
        return None
    return entry


def fsm_store(ctx, entry):
    bot, key = ctx["bot"], fsm_key(ctx)
    payload = json.dumps({"step": entry["step"], "data": entry["data"]}, allow_nan=False)
    if len(payload) > FSM_MAX:
        raise YumiScriptError("dialogue data is too large")
    if bot.database is None:
        with bot.lock:
            if len(bot.fsm) >= 10000 and key not in bot.fsm:
                raise YumiScriptError("Telegram in-memory dialogue limit reached")
            bot.fsm[key] = {**entry, "at": time.time()}
        return
    with bot.connect() as db:
        db.execute("INSERT INTO telegram_fsm VALUES (?,?,?,?,?) ON CONFLICT(bot,chat,user) DO UPDATE SET value=excluded.value, at=excluded.at",
                   [bot.identity, *key, payload, time.time()])


def fsm_clear(ctx):
    bot, key = ctx["bot"], fsm_key(ctx)
    if bot.database is None:
        with bot.lock:
            bot.fsm.pop(key, None)
    else:
        with bot.connect() as db:
            db.execute("DELETE FROM telegram_fsm WHERE bot=? AND chat=? AND user=?", [bot.identity, *key])


def step(ctx):
    entry = fsm_load(ctx)
    return entry["step"] if entry else None


def goto(ctx, name, data=None):
    """Move the dialogue to step `name`; `data` (a map) is merged into the collected answers."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise YumiScriptError("step name must be letters, digits and _")
    if data is not None and not isinstance(data, dict):
        raise YumiScriptError("step data must be a map")
    entry = fsm_load(ctx) or {"step": "", "data": {}}
    entry["step"] = name
    entry["data"] = {**entry.get("data", {}), **(data or {})}
    fsm_store(ctx, entry)


def form(ctx):
    entry = fsm_load(ctx)
    return dict(entry["data"]) if entry else {}


def finish(ctx):
    fsm_clear(ctx)
    return None


def step_handler(bot, name, fn, pred=None, group=0):
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise YumiScriptError("step name must be letters, digits and _")
    register(bot, "step", name, fn, pred, group)


def state(ctx, value=None, *, write=False):
    bot = ctx["bot"]
    key = ctx["chat"], ctx["user"]
    if not all(type(x) is int for x in key):
        raise YumiScriptError("state requires a chat and sender")
    if bot.database is None:
        if write and value is None:
            bot.states.pop(key, None)
        elif write:
            if len(bot.states) >= 10000 and key not in bot.states:
                raise YumiScriptError("Telegram in-memory state limit reached")
            bot.states[key] = value
        else:
            return bot.states.get(key)
    else:
        query = [bot.identity, *key]
        with bot.connect() as db:
            if write and value is None:
                db.execute("DELETE FROM telegram_state WHERE bot=? AND chat=? AND user=?", query)
            elif write:
                db.execute("INSERT INTO telegram_state VALUES (?,?,?,?) ON CONFLICT(bot,chat,user) DO UPDATE SET value=excluded.value",
                           [*query, json.dumps(value, allow_nan=False)])
            else:
                row = db.execute("SELECT value FROM telegram_state WHERE bot=? AND chat=? AND user=?", query).fetchone()
                return json.loads(row[0]) if row else None


def send(bot, chat, text, markup=None):
    if type(chat) is not int:
        raise YumiScriptError("Telegram reply requires a chat ID")
    data = {"chat_id": chat, "text": text}
    if markup is not None:
        data["reply_markup"] = markup
    return bot.call("sendMessage", data)


def edit(ctx, text, markup=None):
    data = {"chat_id": ctx["chat"], "message_id": ctx["message_id"], "text": text}
    if markup is not None:
        data["reply_markup"] = markup
    return ctx["bot"].call("editMessageText", data)


def media(bot, chat, kind, file, caption=""):
    methods = {"photo": "sendPhoto", "video": "sendVideo", "document": "sendDocument"}
    if kind not in methods or not isinstance(file, str):
        raise YumiScriptError("expected photo, video or document with a Telegram file ID or URL")
    return bot.call(methods[kind], {"chat_id": chat, kind: file, "caption": caption})


def upload(bot, chat, kind, path, caption=""):
    methods = {"photo": "sendPhoto", "video": "sendVideo", "document": "sendDocument", "audio": "sendAudio"}
    if kind not in methods or type(chat) is not int or not isinstance(caption, str):
        raise YumiScriptError("expected chat id, media kind, local file and caption")
    path = Path(path)
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", path.name)[:120]
    try:
        if not fsprobe.is_file(path):
            raise OSError()
        with path.open("rb") as stream:
            content = stream.read(MAX_BODY + 1)
    except OSError:
        raise YumiScriptError("unable to open Telegram upload file") from None
    if len(content) > MAX_BODY:
        raise YumiScriptError("Telegram upload exceeds size limit")
    return bot.call(methods[kind], {"chat_id":chat, "caption":caption}, 60,
                    upload=(kind, filename, content))


def webhook(bot, secret):
    from .apps_web import text_response
    if not isinstance(secret, str) or not SECRET.fullmatch(secret):
        raise YumiScriptError("expected a Telegram webhook secret, 1–256 ASCII letters/digits/_/-")
    def handle(req):
        value = req.get("headers", {}).get("x-telegram-bot-api-secret-token", "")
        if not hmac.compare_digest(value.encode("utf-8"), secret.encode("ascii")):
            return text_response("Forbidden", 403)
        if not isinstance(req["body"], dict) or type(req["body"].get("update_id")) is not int:
            return text_response("Expected a Telegram update", 400)
        bot.dispatch(req["body"])
        return text_response("OK")
    return handle


# ---------------------------------------------------------------- Mini App: initData and sessions
INIT_MAX = 8192
SESSION_MIN_SECRET = 16


def verify_init_data(init_data, token=None, max_age=3600, store=None):
    """Check `Telegram.WebApp.initData` on the server; return {"user", "auth_date", "start_param", ...}.

    HMAC key = HMAC_SHA256("WebAppData", bot_token); the signed text is every field except `hash`,
    sorted by name, as `name=value` lines. Data older than `max_age` seconds is refused, so a captured
    value cannot be replayed for long. With a `store` (see `auth_store`) each initData is also accepted only ONCE:
    a copy captured from a log or a proxy cannot be used again, even within `max_age`. Exchange the verified
    data for a session token on the first call and use the token afterwards. A real Telegram client is still
    needed to produce genuine data."""
    if isinstance(token, Bot):
        token = token.token
    if token in (None, ""):
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise YumiScriptError("a valid bot token is required to verify initData")
    if type(max_age) is not int or not 1 <= max_age <= 7 * 86400:
        raise YumiScriptError("max_age must be 1..604800 seconds")
    bad = YumiScriptError("invalid initData")
    if not isinstance(init_data, str) or not 0 < len(init_data) <= INIT_MAX:
        raise bad
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, max_num_fields=40)
    except ValueError:
        raise bad from None
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise bad  # duplicated names are ambiguous
        fields[key] = value
    given = fields.pop("hash", "")
    if not re.fullmatch(r"[0-9a-f]{64}", given):
        raise bad
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, given):
        raise bad
    try:
        issued = int(fields["auth_date"])
    except (KeyError, ValueError):
        raise bad from None
    now = time.time()
    if issued > now + 60 or now - issued > max_age:
        raise YumiScriptError("initData expired; reopen the Mini App")
    try:
        user = json.loads(fields["user"])
    except (KeyError, ValueError, RecursionError):
        raise bad from None
    if not isinstance(user, dict) or type(user.get("id")) is not int:
        raise bad
    if store is not None:  # only data that passed every check above is remembered, so junk cannot fill the store
        if not isinstance(store, AuthStore):
            raise YumiScriptError("store must come from auth_store()")
        if not store.claim_once("init:" + given, issued + max_age + 61):
            raise YumiScriptError("initData was already used; reopen the Mini App")
    return {"user": user, "auth_date": issued, "start_param": fields.get("start_param", ""),
            "query_id": fields.get("query_id", ""), "chat_type": fields.get("chat_type", "")}


def sign_init_data(token, user, auth_date=None, extra=None):
    """LOCAL TESTING ONLY: build initData signed with a bot token you hold, like a Telegram client would."""
    if not isinstance(token, str) or not TOKEN.fullmatch(token) or not isinstance(user, dict) or type(user.get("id")) is not int:
        raise YumiScriptError("expected a bot token and a user map with an integer id")
    fields = {"auth_date": str(int(time.time()) if auth_date is None else auth_date),
              "user": json.dumps(user, ensure_ascii=False, separators=(",", ":"), allow_nan=False)}
    for key, value in (extra or {}).items():
        fields[str(key)] = str(value)
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def _session_key(secret):
    if not isinstance(secret, str) or len(secret) < SESSION_MIN_SECRET:
        raise YumiScriptError(f"session secret must be at least {SESSION_MIN_SECRET} characters")
    return hashlib.sha256(b"yumiscript-miniapp-session-v1:" + secret.encode()).digest()


def session_token(secret, user_id, ttl=3600):
    """Signed bearer token `v2.<user>.<expiry>.<issued µs>.<id>.<mac>` for API calls after initData was verified.

    The unique id and issue time let a server-side `auth_store` revoke one token or every token of one user."""
    if type(user_id) is not int or type(ttl) is not int or not 1 <= ttl <= 30 * 86400:
        raise YumiScriptError("expected an integer user id and a ttl of 1..2592000 seconds")
    body = f"v2.{user_id}.{int(time.time()) + ttl}.{stamp()}.{secrets.token_hex(8)}"
    mac = hmac.new(_session_key(secret), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{mac}"


def parse_session(secret, token):
    """Validate the signature and expiry of a v1 or v2 token; return (user, expiry, issued stamp, jti or None)."""
    bad = YumiScriptError("invalid or expired session")
    key = _session_key(secret)
    if not isinstance(token, str) or len(token) > 200:
        raise bad
    parts = token.split(".")
    shape = {"v1": 4, "v2": 6}.get(parts[0])
    if shape != len(parts) or not re.fullmatch(r"-?[0-9]{1,18}", parts[1]) or not re.fullmatch(r"[0-9]{1,12}", parts[2]) \
            or not re.fullmatch(r"[0-9a-f]{64}", parts[-1]):
        raise bad
    if parts[0] == "v2" and (not re.fullmatch(r"[0-9]{1,18}", parts[3]) or not re.fullmatch(r"[0-9a-f]{16}", parts[4])):
        raise bad
    expected = hmac.new(key, ".".join(parts[:-1]).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, parts[-1]) or int(parts[2]) < time.time():
        raise bad
    if parts[0] == "v1":
        return int(parts[1]), int(parts[2]), 0, None
    return int(parts[1]), int(parts[2]), int(parts[3]), parts[4]


def check_session(secret, token, store=None):
    """Return the user id inside a valid, unexpired, not revoked token; raise otherwise.

    With a `store`, tokens that were revoked are refused, and old v1 tokens (which carry no id and so can never
    be revoked) are refused too."""
    user, _, issued, jti = parse_session(secret, token)
    if store is not None:
        if not isinstance(store, AuthStore):
            raise YumiScriptError("store must come from auth_store()")
        if jti is None or store.is_revoked(jti, user, issued):
            raise YumiScriptError("invalid or expired session")
    return user


def revoke_session(secret, token, store):
    """Log out one token: it stops working at once, everywhere. Returns false if it was not valid anyway.  (secret, store, token) is the order before 1.0."""
    if isinstance(token, AuthStore) and not isinstance(store, AuthStore):
        token, store = store, token
    if not isinstance(store, AuthStore):
        raise YumiScriptError("store must come from auth_store()")
    try:
        _, expiry, _, jti = parse_session(secret, token)
    except YumiScriptError:
        return False
    if jti is None:
        raise YumiScriptError("v1 tokens cannot be revoked; issue v2 tokens with session_token")
    store.revoke_token(jti, expiry + 1)
    return True


def revoke_user_sessions(store, user_id):
    """End every session of one user (all devices): all tokens issued up to now stop working. New logins work."""
    if not isinstance(store, AuthStore) or type(user_id) is not int:
        raise YumiScriptError("expected an auth_store() and an integer user id")
    store.revoke_user(user_id, stamp())


def web_app_button(text, url):
    """Inline-keyboard button that opens a Mini App (Telegram requires https)."""
    parsed = urlsplit(url) if isinstance(url, str) else None
    loopback = parsed is not None and parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")
    if not isinstance(text, str) or not 1 <= len(text) <= 64 or parsed is None or not (parsed.scheme == "https" or loopback) \
            or not parsed.hostname or parsed.username or parsed.password or len(url) > 1024:
        raise YumiScriptError("a Mini App button needs a short text and an https URL")
    return {"text": text, "web_app": {"url": url}}


def set_menu_button(bot, text, url, chat=None):
    data = {"menu_button": {"type": "web_app", **web_app_button(text, url)}}
    if chat is not None:
        if type(chat) is not int:
            raise YumiScriptError("chat must be an integer ID")
        data["chat_id"] = chat
    return bot.call("setChatMenuButton", data)


def serve(routes, token=None, database=None, workers=16):
    """A whole bot in a few lines: serve({"start": "Hello!", "help": fn, "*": fn_for_other_text})."""
    if not isinstance(routes, dict) or not routes:
        raise YumiScriptError("serve expects a map of commands to texts or functions")
    bot = Bot(token, None, database or os.environ.get("YUMI_DB") or None)
    limits(bot, workers=workers)
    for key, action in routes.items():
        handler = action if callable(action) else (lambda ctx, text=action: send(ctx["bot"], ctx["chat"], text))
        if not isinstance(action, str) and not callable(action):
            raise YumiScriptError("a route must be a text or a function")
        if key == "*":
            register(bot, "text", None, handler, None)
        else:
            register(bot, "command", str(key).lstrip("/").lower(), handler, None)
    bot.run()
    return bot


BINDINGS = {
    "bot": Bot,
    "command": lambda b, key, fn, pred=None, group=0: register(b, "command", key.lower(), fn, pred, group),
    "text": lambda b, fn, pred=None, group=0: register(b, "text", None, fn, pred, group),
    "message": lambda b, fn, pred=None, group=0: register(b, "message", None, fn, pred, group),
    "callback": lambda b, key, fn, pred=None, group=0: register(b, "callback", key, fn, pred, group),
    "step_handler": step_handler, "step": step, "goto": goto, "form": form, "finish": finish,
    "is_private": is_private, "is_group": is_group, "match": match, "has": has,
    "from_users": from_users, "all_of": all_of, "any_of": any_of, "negate": negate,
    "verify_init_data": verify_init_data, "session_token": session_token, "check_session": check_session, "auth_store": AuthStore,
    "revoke_session": revoke_session, "revoke_user_sessions": revoke_user_sessions,
    "sign_init_data": sign_init_data, "web_app_button": web_app_button, "set_menu_button": set_menu_button,
    "limits": limits, "on_error": on_error, "stop": stop, "once": once, "serve": serve,
    "before": before, "run": Bot.run, "poll": Bot.poll, "call": Bot.call, "send": send,
    "reply": lambda ctx, text, markup=None: send(ctx["bot"], ctx["chat"], text, markup),
    "edit": edit, "delete": lambda c: c["bot"].call("deleteMessage", {"chat_id":c["chat"], "message_id":c["message_id"]}),
    "answer": lambda c, text="": c["bot"].call("answerCallbackQuery", {"callback_query_id":c["callback_id"], "text":text}),
    "media": media, "upload": upload, "inline": lambda rows: {"inline_keyboard": rows},
    "keyboard": lambda rows: {"keyboard": rows, "resize_keyboard": True},
    "state": state, "set_state": lambda c, v: state(c, v, write=True),
    "is_admin": lambda c: c["admin"], "webhook": webhook,
}

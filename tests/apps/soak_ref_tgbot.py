#!/usr/bin/env python3
"""Soak test of the Telegram bot: a mixed load for N minutes against the native program, in BOTH modes at once.

    python3 tests/apps/soak_ref_tgbot.py --binary ./tgbot [--minutes 10] [--users 60]

Telegram is the project's Bot API simulator (yumiscript_core/telegram_sim.py, in this process): no token, no network.  Two instances of the bot run side by side, each with its own
simulator and database: one long-polling, one webhook (updates are POSTed to the URL it registered, with Telegram's secret header).
Load: `--users` virtual users on the polling instance and half as many on the webhook one; each does a random action every 3-6 s (a command, a note, a page of notes, an inline
button, the name dialogue, a language switch, unknown text, a photo) and waits for the bot's answer; the webhook side also redelivers a quarter of its updates (the repeat must be absorbed without a
failure; that it is answered once is proved in the protocol tests, not here), sends requests with a wrong or missing secret (403) and with garbage bodies (400/415).  Every 45 s the simulator makes the next getUpdates fail
(500, then a dropped connection), every 70 s the next sendMessage answers 429 and the next one 500, so retry and backoff are exercised under load.
Errors: no answer in 20 s, a wrong status, a secret in the output, a program that died.  Exit code 0 only without errors.
Needs the repository checkout (it borrows the simulator)."""
import json
import os
import random
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))                                  # tests/apps (soak_ref_common)
sys.path.insert(0, str(HERE.parents[1]))                       # the repository root (yumiscript_core)
import soak_ref_common as C                                        # noqa: E402
from yumiscript_core.telegram_sim import Simulator, expand, deliver_webhook  # noqa: E402

TOKEN = "424242:SIMULATOR_TOKEN_NOT_REAL_abc123"
SECRET = "hook_secret-0123456789"
ANSWERING = ("sendMessage", "editMessageText", "sendPhoto")


class Sim:
    """A simulator in a thread plus a collector that counts the bot's calls per chat and per answered callback."""

    def __init__(self):
        self.server = Simulator(strict=True)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        self.url = self.server.url
        self.cond = threading.Condition()
        self.per_chat = {}
        self.answered = set()
        self.cursor = 0
        self.stopped = False
        threading.Thread(target=self.collect, daemon=True).start()

    def collect(self):
        while not self.stopped:
            with self.server.lock:
                new = self.server.calls[self.cursor:]
                self.cursor += len(new)
            if new:
                with self.cond:
                    for method, data, _ in new:
                        if method in ANSWERING and "chat_id" in data:
                            self.per_chat[data["chat_id"]] = self.per_chat.get(data["chat_id"], 0) + 1
                        elif method == "answerCallbackQuery":
                            self.answered.add(str(data.get("callback_query_id")))
                    self.cond.notify_all()
            time.sleep(.05)

    def count(self, chat):
        with self.cond:
            return self.per_chat.get(chat, 0)

    def wait_chat(self, chat, more_than, seconds=20, wanted=1):
        end = time.monotonic() + seconds
        with self.cond:
            while self.per_chat.get(chat, 0) < more_than + wanted:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(left)
        return True

    def wait_answered(self, update_id, seconds=20):
        end = time.monotonic() + seconds
        with self.cond:
            while str(update_id) not in self.answered:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cond.wait(left)
        return True

    def push(self, item):
        with self.server.lock:
            update = expand(item, self.server.next_id())
            self.server.updates.append(update)
            return update

    def make(self, item):
        with self.server.lock:
            return expand(item, self.server.next_id())

    def close(self):
        self.stopped = True
        self.server.shutdown()
        self.server.server_close()


ACTIONS = ["/ping", "/start", "/help", "/note soak note %d", "/notes", "/counter", "/stats", "/lang", "/name", "plain text", "/unknown", "photo", "/cancel"]
CALLBACKS = ["m:notes", "m:counter", "m:lang", "n:pg:1", "c:inc", "c:dec", "l:ru", "l:en", "m:nonsense", "zzz"]


def one_step(sim, user, deliver, stats, tag):
    """One random action of `user`; `deliver(update)` pushes it (polling queue or webhook POST)."""
    r = random.random()
    chat = user
    if r < .25:
        data = random.choice(CALLBACKS)
        update = sim.make({"callback": data, "chat": chat, "name": "U%d" % user, "message_id": 1})
        deliver(update)
        if not sim.wait_answered(update["update_id"]):
            raise RuntimeError("%s: no answer to the button %r of user %d" % (tag, data, user))
        stats.ok(tag + ".buttons")
        return
    text = random.choice(ACTIONS)
    if "%d" in text:
        text = text % random.randint(0, 10 ** 6)
    before = sim.count(chat)
    item = {"photo": True, "chat": chat, "name": "U%d" % user} if text == "photo" else {"text": text, "chat": chat, "name": "U%d" % user}
    update = sim.make(item)
    deliver(update)
    if not sim.wait_chat(chat, before):
        raise RuntimeError("%s: no answer to %r of user %d" % (tag, text, user))
    stats.ok(tag + ".messages")
    if text == "/name":                       # the dialogue: the next text is the answer to the question
        before = sim.count(chat)
        deliver(sim.make({"text": "Name%d" % user, "chat": chat, "name": "U%d" % user}))
        if not sim.wait_chat(chat, before):
            raise RuntimeError("%s: no answer in the name dialogue of user %d" % (tag, user))
        stats.ok(tag + ".dialogues")


def virtual_user(sim, user, deliver, tag):
    def worker(stop, stats):
        while not stop.is_set():
            one_step(sim, user, deliver, stats, tag)
            stop.wait(random.uniform(3, 6))
    return worker


def queue_deliver(sim):
    def deliver(update):
        with sim.server.lock:
            sim.server.updates.append(update)
    return deliver


def hook_deliver(sim, stats):
    def deliver(update):
        r = deliver_webhook(sim.server, update)
        if not r.get("ok"):
            raise RuntimeError("webhook delivery failed: %r" % (r,))
        if random.random() < .25:              # Telegram may deliver the same update again: the bot must not answer twice
            deliver_webhook(sim.server, update)
            stats.ok("webhook.redelivered")
    return deliver


def hostile_webhook(sim, base, stats):
    """Wrong or missing secret, garbage bodies: refused every time, the program stays up."""
    url = base + "/webhook"

    def post(body, headers):
        req = urllib.request.Request(url, body, headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    def worker(stop, stats):
        good = json.dumps({"update_id": 1, "message": {"message_id": 1, "date": 0, "chat": {"id": 1, "type": "private"}, "from": {"id": 1, "is_bot": False, "first_name": "x"}, "text": "/ping"}}).encode()
        j = {"Content-Type": "application/json"}
        cases = [(good, j, 403), (good, dict(j, **{"X-Telegram-Bot-Api-Secret-Token": "wrong"}), 403), (b"{not json", dict(j, **{"X-Telegram-Bot-Api-Secret-Token": SECRET}), 400),
                 (good, {"Content-Type": "text/plain", "X-Telegram-Bot-Api-Secret-Token": SECRET}, 415)]
        for body, headers, want in cases:
            got = post(body, headers)
            if got != want:
                raise RuntimeError("webhook hostile case: wanted %d, got %d" % (want, got))
            stats.ok("webhook.refused")
        stop.wait(2)
    return worker


def inject(sim, method, failures):
    """Queues failures for the next calls of `method`.  The list is REPLACED, never extended in place: the simulator keeps a reference to the (empty) list of a call that
    is in flight and reads it again after it released its lock, so growing that very list makes it answer with a list as the HTTP status (a flaw of the simulator, see
    docs/stages/H8B_REPORT.md)."""
    with sim.server.lock:
        sim.server.failures[method] = list(sim.server.failures.get(method, [])) + failures


def chaos(sims):
    def worker(stop, stats):
        stop.wait(45)
        for s in sims:
            inject(s, "getUpdates", [500, "drop"])
        stats.ok("chaos.getUpdates")
        stop.wait(25)
        for s in sims:
            inject(s, "sendMessage", [429, 500])
        stats.ok("chaos.sendMessage")
    return worker


def main():
    def extra(ap):
        ap.add_argument("--users", type=int, default=60)
    a = C.parse_args(__doc__, extra)
    workdir = a.workdir or tempfile.mkdtemp(prefix="tgbot_soak_")
    poll_sim, hook_sim = Sim(), Sim()
    env1 = {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": poll_sim.url, "TELEGRAM_ADMIN_IDS": "7"}
    env2 = {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": hook_sim.url, "TELEGRAM_ADMIN_IDS": "7"}
    prog = C.Program(a.binary, ["--mode", "polling", "--db", os.path.join(workdir, "poll.db")], env1, ready="READY")
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    hook_port = s.getsockname()[1]
    s.close()
    hook = C.Program(a.binary, ["--mode", "webhook", "--db", os.path.join(workdir, "hook.db"), "--port", hook_port,
                                "--webhook-url", "http://127.0.0.1:%d/webhook" % hook_port, "--webhook-secret", SECRET], env2)
    stats = C.Stats()
    deliver_q = queue_deliver(poll_sim)
    deliver_h = hook_deliver(hook_sim, stats)
    workers = [("poll_user%d" % i, virtual_user(poll_sim, 1000 + i, deliver_q, "polling")) for i in range(a.users)]
    workers += [("hook_user%d" % i, virtual_user(hook_sim, 5000 + i, deliver_h, "webhook")) for i in range(max(1, a.users // 2))]
    workers += [("hostile", hostile_webhook(hook_sim, "http://127.0.0.1:%d" % hook.port, stats)), ("chaos", chaos([poll_sim, hook_sim]))]

    def finish_hook():
        view = {"webhook_instance": {"rss_kb": hook.rss_kb(), "fds": hook.fds(), "alive": hook.alive()}}
        rc = hook.stop()
        log = "\n".join(hook.lines)
        view["webhook_instance"]["exit_code_on_sigterm"] = rc
        view["webhook_instance"]["secret_in_output"] = TOKEN in log or SECRET in log or TOKEN.split(":")[1] in log
        view["webhook_instance"]["output_lines"] = len(hook.lines)
        if rc != 0 or view["webhook_instance"]["secret_in_output"] or not view["webhook_instance"]["alive"]:
            stats.fail("webhook_instance", view)
        return view

    # log lines that report what the injected failures do (retries after 429 / 5xx and the dropped connection) are expected
    expected = r"429|5\d\d|retry|backoff|dropped|connection|getUpdates|sendMessage"
    report, rc = C.soak(prog, stats, a.minutes * 60, a.sample, workers, secrets=(TOKEN, TOKEN.split(":")[1], SECRET), extra_check=finish_hook, allowed_log=expected)
    if report["errors"] and rc == 0:
        rc = 1
    poll_sim.close()
    hook_sim.close()
    C.finish(report, rc, a.json)


if __name__ == "__main__":
    main()

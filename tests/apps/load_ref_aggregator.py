"""The load on examples/reference_apps/aggregator: chats whose answers stream, uploads, pictures and films, the bot and payments, all at once, on one database.

    cd tests/apps && python3 load_ref_aggregator.py --seconds 60 --people 40 --senders 6 --photo 3 --makers 6 --chats 40 [--kill] [--postgres]

The models and Telegram are the imitators of tests/apps; what is measured is YumiScript, not them.  At the end the books are checked: the credits of everybody are the sum of their ledger, every
payment was given once, no answer is left in the middle, no request ended with a 5xx.  --kill kills the site with SIGKILL in the middle and starts it again; what broke off is paid back.

What to look at (a plan for a site of its own, on its own machine):
  1. smoke    --people 5  --chats 5  --seconds 20     everything is 0 errors
  2. evening  --people 40 --chats 40 --seconds 120    the first word within a second, the question before a payment within three (Telegram gives ten)
  3. too much --people 300 --chats 200 --seconds 60   it becomes slow, not wrong: refusals (429, 503) are right, 500 and wrong books are not
  4. --kill, and 2 again with --postgres when the site will have several processes
  5. soak     --people 20 --chats 20 --seconds 7200   the memory at the end is that of the tenth minute
"""
import argparse
import http.client
import json
import os
import random
import shutil
import statistics
import struct
import tempfile
import threading
import time
import traceback
import urllib.parse
import zlib
from pathlib import Path

import appsupport as A
import test_ref_aggregator as T
from fake_telegram import FakeTelegram
from refapps import App, free_port

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
for name, value in (("seconds", 60), ("people", 40), ("senders", 6), ("makers", 6), ("chats", 40), ("photo", 3)):
    parser.add_argument("--" + name, type=int, default=value)
parser.add_argument("--kill", action="store_true")
parser.add_argument("--postgres", action="store_true")
a = parser.parse_args()

times, errors, refused, lock = {}, [], {}, threading.Lock()


def note(what, seconds):
    with lock:
        times.setdefault(what, []).append(seconds)


def wrong(what):
    with lock:
        errors.append(what)


class Telegram(FakeTelegram):
    def __init__(self):
        super().__init__()
        self.waiting, self.asked, self.message, self.thanks = {}, {}, 10 ** 6, []
        self.more = {"editMessageText": self.edited, "answerPreCheckoutQuery": self.answered, "getStarTransactions": lambda p: {"transactions": []}, "sendInvoice": lambda p: {"message_id": 1}, "sendPhoto": lambda p: {"message_id": 1},
                     "sendVideo": lambda p: {"message_id": 1}, "sendDocument": lambda p: {"message_id": 1}, "answerCallbackQuery": lambda p: True}

    def edited(self, p):
        if "▍" not in p["text"] and p["chat_id"] in self.waiting:
            self.waiting.pop(p["chat_id"]).set()
        return True

    def answered(self, p):
        self.asked[p["pre_checkout_query_id"]].append(time.monotonic())
        return True


class Browser:
    """one person with a cookie and one connection for a request, as a site behind a proxy sees them"""
    def __init__(self, port, cookie=""):
        self.port, self.cookie = port, cookie

    def ask(self, method, path, body=None, kind="application/x-www-form-urlencoded", head=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=90)
        c.request(method, path, body, {"Cookie": self.cookie, **({"Content-Type": kind} if body is not None else {}), **(head or {})})
        r = c.getresponse()
        if r.getheader("Set-Cookie"):
            self.cookie = r.getheader("Set-Cookie").split(";")[0]
        return c, r

    def whole(self, *args, **more):
        c, r = self.ask(*args, **more)
        data = r.read()
        c.close()
        if r.status >= 500 and r.status != 503:
            wrong(f"{args[:2]} answered {r.status}")
        if r.status in (429, 503):
            with lock:
                refused[r.status] = refused.get(r.status, 0) + 1
        return r.status, r.getheader("Location") or "", data

    def form(self, path, **fields):
        return self.whole("POST", path, urllib.parse.urlencode(fields))


def form_data(fields, name, file, data):
    mark = b"yumiscript" + os.urandom(8).hex().encode()
    out = b"".join(b"--" + mark + b'\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (k.encode(), str(v).encode()) for k, v in fields.items())
    return out + b"--" + mark + b'\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: image/png\r\n\r\n' % (name.encode(), file.encode()) + data + b"\r\n--" + mark + b"--\r\n", "multipart/form-data; boundary=" + mark.decode()


work = Path(tempfile.mkdtemp(prefix="pleiada_load_"))
started = []
stopping = threading.Event()
down = threading.Event()            # the site is being killed: what breaks off then is no error
telegram = Telegram()


class Silent(App):
    """the bot says nothing when it is ready; it is when it has asked Telegram for the first time"""
    def start(self):
        threading.Timer(0.5, lambda: self._ready.set()).start()
        super().start()


def program(source, ready="url", **env):
    app = (App if ready else Silent)(A.build(T.SRC + source), env={"HOME": str(work), **env}, cwd=work, ready=ready)
    started.append(app)
    return app


def rss(app):
    try:
        text = Path(f"/proc/{app.proc.pid}/status").read_text()
        return int(text.split("VmRSS:")[1].split()[0]) / 1024
    except (OSError, IndexError):
        return 0.0


def cpu(app):
    try:
        f = Path(f"/proc/{app.proc.pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    except OSError:
        return 0.0


def again(f):
    """one kind of visitor: does its thing until the end"""
    def run(*args):
        while not stopping.is_set():
            try:
                f(*args)
            except (BrokenPipeError, ConnectionResetError):          # too many visitors: 503 and the connection is closed before the body has come
                with lock:
                    refused["closed"] = refused.get("closed", 0) + (0 if down.is_set() else 1)
                time.sleep(0.3)
            except Exception:
                if not down.is_set():
                    wrong(traceback.format_exc(limit=2)[-300:])
                time.sleep(0.3)
    return run


def noise(side):
    """a real PNG that cannot be packed smaller: the site opens every picture and writes it anew"""
    part = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    rows = b"".join(b"\0" + os.urandom(3 * side) for _ in range(side))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows, 0)) + part(b"IEND", b"")


@again
def talk(who, model="swift", photo=None):
    begun = time.monotonic()
    fields = {"chat": 0, "model": model, "body": f"question {random.random()}", "key": os.urandom(12).hex()}
    if photo:
        body, kind = form_data(fields, "photo", "photo.png", photo)
        status, place, _ = who.whole("POST", "/say", body, kind)
        note(f"upload of a photo of {a.photo} MB", time.monotonic() - begun)
    else:
        status, place, _ = who.form("/say", **fields)
    if status != 303:
        if status not in (429, 503):
            wrong(f"/say answered {status}")
        time.sleep(1)
        return
    page = who.whole("GET", place)[2].decode()
    if "/answer/" not in page:
        return                                                                  # the answer was quicker than the page
    c, r = who.ask("GET", "/answer/" + page.split("/answer/")[1].split('"')[0])
    first = None
    while line := r.readline():
        if first is None and line.startswith(b"data:") and len(line) > 60:
            first = time.monotonic() - begun
            note("first words of an answer", first)
    c.close()
    note("a whole answer", time.monotonic() - begun)
    time.sleep(random.random() * 0.5)


@again
def make(who):
    begun = time.monotonic()
    status, _, _ = who.form("/studio", kind=random.choice(["picture", "film"]), prompt="a lighthouse", key=os.urandom(12).hex())
    note("order of a picture or a film", time.monotonic() - begun)
    if status not in (303, 429, 503):
        wrong(f"/studio answered {status}")
    time.sleep(2)


@again
def look(who):
    for path in ("/", "/chat", "/account"):
        begun = time.monotonic()
        who.whole("GET", path)
        note("page " + path, time.monotonic() - begun)
    time.sleep(0.2)


@again
def chat(person):
    done = threading.Event()
    telegram.waiting[person] = done
    begun = time.monotonic()
    telegram.push_text(person, f"question {random.random()}")
    if not done.wait(60):
        wrong(f"the bot did not answer {person} in a minute")
    note("the bot: a whole answer", time.monotonic() - begun)
    time.sleep(random.random())


payments = []


@again
def pay(person):
    begun, name = time.monotonic(), os.urandom(6).hex()
    user = numbers[person]
    order = f"credits:{user}:{pack['id']}"
    telegram.asked[name] = []
    telegram.push({"pre_checkout_query": {"id": name, "from": {"id": person, "is_bot": False, "first_name": "T"}, "currency": "XTR", "total_amount": pack["stars"], "invoice_payload": order}})
    while not telegram.asked[name]:
        if time.monotonic() - begun > 30:
            wrong("no answer before a payment in 30 seconds")
            return
        time.sleep(0.01)
    note("the bot: the question before a payment", telegram.asked[name][0] - begun)
    for _ in range(random.choice([1, 1, 2])):                                   # Telegram says some of them twice
        telegram.push({"message": {"message_id": 5, "from": {"id": person, "is_bot": False, "first_name": "T"}, "chat": {"id": person, "type": "private"}, "date": int(time.time()),
                                   "successful_payment": {"currency": "XTR", "total_amount": pack["stars"], "invoice_payload": order, "telegram_payment_charge_id": "load-" + name, "provider_payment_charge_id": ""}}})
    payments.append(name)
    time.sleep(random.random() * 2)


def main():
    global numbers, pack
    demo = program("demo/services.yus", IMITATOR_PORT=str(free_port()), IMITATOR_PACE="0.02", IMITATOR_FILM="3", DEMO_ROOT=str(T.HERE / "demo"))
    port = free_port()
    shared = {"JOINS_AN_HOUR": "100000", "DATA_DIR": str(work / "data"), "AI_URL": demo.base + "/v1", "AI_KEY": T.KEY}
    server = None
    if a.postgres:
        import sys
        sys.path.insert(0, str(A.ROOT / "tests"))
        import pg_server
        server = pg_server.TempPostgres()
        server.__enter__()
        shared["DATABASE_URL"] = server.url()

    def begin():
        return program("src/main.yus", YUMI_PORT=str(port), APP_ROOT=str(T.HERE), PAY_KEY=T.PAY, **shared)

    def sql(text, *values):
        if server:
            import psycopg
            with psycopg.connect(server.url()) as db:
                cursor = db.execute(text.replace("?", "%s"), values)
                return cursor.fetchall() if cursor.description else []
        import sqlite3
        db = sqlite3.connect(work / "data/pleiada.sqlite", timeout=60)
        try:
            with db:
                return db.execute(text, values).fetchall()
        finally:
            db.close()

    site = begin()
    bot = program("src/bot.yus", ready=None, TELEGRAM_API_URL=telegram.base, TELEGRAM_BOT_TOKEN=telegram.token, **shared)
    web = []
    for i in range(a.people + a.senders + a.makers + 1):
        one = Browser(port)
        assert one.form("/join", name="P", email=f"p{i}@example.com", password=T.PASSWORD)[0] == 303
        web.append(one)
    chats = [5000 + i for i in range(a.chats)]
    for person in chats + [9001, 9002]:
        telegram.push_text(person, "/balance")
    late = time.monotonic() + 60
    while len(telegram.sent) < len(chats) + 2:
        time.sleep(0.05)
        assert time.monotonic() < late, f"{len(telegram.sent)} answers to {len(chats) + 2} messages\n" + bot.log()[-2000:]
    numbers = {t: n for n, t in sql("SELECT id, telegram FROM users WHERE telegram IS NOT NULL")}
    sql("INSERT INTO ledger (user_id, delta, kind, ref, balance, at) SELECT id, 1000000, 'admin', 'load:' || id, credits + 1000000, 0 FROM users")
    sql("UPDATE users SET credits = credits + 1000000")
    # the packs are said by the program; one of them is read from its text
    import re
    found = re.search(r'"id": "(\w+)"[^}]*"credits": (\d+)[^}]*"stars": (\d+)', (T.HERE / "src/brains.yus").read_text())
    pack = {"id": found[1], "credits": int(found[2]), "stars": int(found[3])}
    photo = noise(int((a.photo * 1_000_000 / 3) ** 0.5))
    jobs = [(talk, one) for one in web[:a.people]] + [(talk, one, "swift", photo) for one in web[a.people:a.people + a.senders]] + [(make, one) for one in web[a.people + a.senders:-1]] + [(look, web[-1])]
    jobs += [(chat, person) for person in chats] + [(pay, 9001), (pay, 9002)]
    before = cpu(site), cpu(bot)
    memory = [(rss(site), rss(bot))]
    threads = [threading.Thread(target=f, args=args, daemon=True) for f, *args in jobs]
    begun = time.monotonic()
    for t in threads:
        t.start()
    killed = False
    used = [0.0, 0.0]
    while time.monotonic() - begun < a.seconds:
        time.sleep(1)
        memory.append((rss(site), rss(bot)))
        if a.kill and not killed and time.monotonic() - begun > a.seconds / 2:
            killed = True
            down.set()
            used[0] += cpu(site) - before[0]
            site.proc.kill()
            site.proc.wait()
            site = begin()
            before = 0.0, before[1]
            time.sleep(2)
            down.clear()
        for app, name in ((site, "site"), (bot, "bot")):
            if app.proc.poll() is not None:
                wrong(f"the {name} ended: " + app.log()[-500:])
                stopping.set()
                break
        if stopping.is_set():
            break
    length = time.monotonic() - begun
    used = used[0] + cpu(site) - before[0], cpu(bot) - before[1]
    stopping.set()
    for t in threads:
        t.join(90)
    end = time.monotonic() + 60 + 3 * len(times.get("order of a picture or a film", []))      # three are made at once, a film takes three seconds and more
    while time.monotonic() < end and (sql("SELECT COUNT(*) FROM messages WHERE state = 'wait'")[0][0] or sql("SELECT COUNT(*) FROM jobs WHERE state IN ('wait', 'work')")[0][0] or
                                      sql("SELECT COUNT(*) FROM telegram_payments WHERE state = 'done'")[0][0] < len(payments)):
        time.sleep(0.2)
    print(f"\n{a.people} people, {a.senders} with photos, {a.makers} in the studio, {a.chats} chats of the bot, {length:.0f} s, {'PostgreSQL' if server else 'SQLite'}{', killed once' if a.kill else ''}\n")
    print(f"{'what':42}{'times':>7}{'middle':>9}{'95 of 100':>11}{'the worst':>11}   seconds")
    for what, all_ in sorted(times.items()):
        all_.sort()
        print(f"{what:42}{len(all_):7}{statistics.median(all_):9.3f}{all_[int(len(all_) * 0.95)]:11.3f}{all_[-1]:11.3f}")
    third = max(1, len(memory) // 3)
    for i, name in enumerate(("site", "bot")):
        print(f"{name}: {used[i] / length * 100:.0f} % of a core; memory {memory[third][i]:.0f} MB after a third, {memory[-1][i]:.0f} MB at the end, {max(m[i] for m in memory):.0f} MB at most")
    print("refusals:", refused or "none")
    # the books
    for user, credits, total in sql("SELECT u.id, u.credits, (SELECT SUM(delta) FROM ledger l WHERE l.user_id = u.id) FROM users u"):
        if credits != total:
            wrong(f"user {user}: {credits} credits, the ledger says {total}")
    given = sql("SELECT COUNT(*), COUNT(DISTINCT ref) FROM ledger WHERE kind = 'pay'")[0]
    if tuple(given) != (len(payments), len(payments)):
        wrong(f"{len(payments)} payments, given {given}")
    for table, states in (("messages", "'wait'"), ("jobs", "'wait', 'work'")):
        left = sql(f"SELECT COUNT(*) FROM {table} WHERE state IN ({states})")[0][0]
        if left:
            wrong(f"{left} of {table} never came to an end")
    failed = sql("SELECT COUNT(*) FROM messages WHERE state = 'failed'")[0][0]
    print(f"answers: {sql('SELECT COUNT(*) FROM messages WHERE state = ?', 'done')[0][0]} written, {failed} failed and paid back; payments: {len(payments)}, given {given[0]}")
    print(f"errors: {len(errors)}")
    for text in list(dict.fromkeys(errors))[:10]:
        print("  " + text.replace("\n", " | "))
    for app in started:
        app.stop()
    if server:
        server.__exit__(None, None, None)
    telegram.close()
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for app in started:
            app.stop()
        shutil.rmtree(work, True)
    raise SystemExit(code)

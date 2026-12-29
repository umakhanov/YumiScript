"""Several worker processes behind one port (`yumiscript run --workers N`), plus the state they must share.

Design: the supervisor starts worker 0 first; it binds the port (SO_REUSEPORT) and reports it; the others then bind the
same port and the kernel spreads new connections across them. Because workers are separate processes, anything kept in
a worker's memory is NOT shared. YumiScript therefore moves the security-relevant state to one SQLite file in a private
directory: web sessions, `web.login_guard` and `web.rate_limit` counters (and `auth_store`, which is a file already).
Session writes are merged key by key under a write lock, so two workers changing different keys of one session both win.
Not shared, and documented as such: your own global variables and periodic tasks.
Telegram long-polling refuses to start in a worker: two pollers on one token would fight over updates.
"""
from contextlib import closing
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

from .frontend import YumiScriptError

MAX_WORKERS = 32


def info():
    """None for a normal single process, otherwise {"count", "index", "dir", "port"} of this worker."""
    count = int(os.environ.get("YUMI_WORKERS", "1") or "1")
    if count <= 1:
        return None
    return {"count": count, "index": int(os.environ.get("YUMI_WORKER_INDEX", "0")),
            "dir": os.environ.get("YUMI_SHARED_DIR", ""), "port": int(os.environ.get("YUMI_FORCE_PORT", "0") or "0")}


def refuse_in_worker(what):
    if info() is not None:
        raise YumiScriptError(f"{what} cannot run inside --workers: several copies would compete for the same Telegram updates. "
                          "Run the bot as its own process (for example YUMI_ROLE=bot) and keep only web code in the workers.")


def shared_path(name):
    state = info()
    return os.path.join(state["dir"], name) if state and state["dir"] else None


def connect(path):
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.execute("PRAGMA busy_timeout=5000")
    return db


def prepare(path):
    with closing(connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, data TEXT NOT NULL, created REAL, seen REAL, issued REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS guard_fail (name TEXT, at REAL)")
        db.execute("CREATE INDEX IF NOT EXISTS guard_fail_name ON guard_fail (name, at)")
        db.execute("CREATE TABLE IF NOT EXISTS guard_lock (name TEXT PRIMARY KEY, until REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS rate_hits (name TEXT PRIMARY KEY, start REAL NOT NULL, count INTEGER NOT NULL)")
    if os.name == "posix":
        os.chmod(path, 0o600)


class SharedSessions:
    """Session table in SQLite, used by every worker. Values must be JSON (text, numbers, true/false, null, lists, maps)."""

    def __init__(self, path, limit=10000):
        self.path, self.limit = path, limit
        prepare(path)

    def load(self, sid):
        with closing(connect(self.path)) as db:
            row = db.execute("SELECT data, created, seen, issued FROM sessions WHERE sid=?", [sid]).fetchone()
        if not row:
            return None
        return json.loads(row[0]), {"created": row[1], "seen": row[2], "issued": row[3]}, row[0]

    @staticmethod
    def encode(data):
        try:
            return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True)
        except (TypeError, ValueError):
            raise ValueError("session values must be JSON-compatible (text, numbers, true/false, null, lists, maps) when running with workers") from None

    def insert(self, sid, data, meta, now, idle, absolute):
        text = self.encode(data)
        with closing(connect(self.path)) as db:
            db.execute("DELETE FROM sessions WHERE seen < ? OR created < ?", [now - idle, now - absolute])
            count = db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            if count >= self.limit:
                db.execute("DELETE FROM sessions WHERE sid IN (SELECT sid FROM sessions ORDER BY seen LIMIT ?)", [count - self.limit + 1])
            db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?,?,?,?)", [sid, text, meta["created"], meta["seen"], meta["issued"]])

    def update(self, sid, data, meta, snapshot):
        """Merge this request's changes into the stored session. False when the session no longer exists (ended by another
        worker): never resurrect it. The merge works per top-level key against the text this request started from, so
        concurrent requests that touch different keys both keep their changes; on the same key the later writer wins."""
        before = json.loads(snapshot) if snapshot else {}
        text = self.encode(data)
        after = json.loads(text)
        added = {k: v for k, v in after.items() if k not in before or before[k] != v}
        removed = [k for k in before if k not in after]
        with closing(connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")  # one writer at a time: read-merge-write cannot interleave with another worker's
            try:
                row = db.execute("SELECT data FROM sessions WHERE sid=?", [sid]).fetchone()
                if row is None:
                    db.execute("COMMIT")
                    return False
                if added or removed:
                    current = json.loads(row[0])
                    current.update(added)
                    for key in removed:
                        current.pop(key, None)
                    merged = self.encode(current)
                else:
                    merged = row[0]
                db.execute("UPDATE sessions SET data=?, seen=?, issued=? WHERE sid=?", [merged, meta["seen"], meta["issued"], sid])
                db.execute("COMMIT")
                return True
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def delete(self, sid):
        with closing(connect(self.path)) as db:
            db.execute("DELETE FROM sessions WHERE sid=?", [sid])

    def end_all(self, key, value):
        ended = []
        with closing(connect(self.path)) as db:
            for sid, text in db.execute("SELECT sid, data FROM sessions").fetchall():
                data = json.loads(text)
                if key in data and data[key] == value:
                    ended.append(sid)
            for sid in ended:
                db.execute("DELETE FROM sessions WHERE sid=?", [sid])
        return len(ended)


class SharedLoginGuard:
    """Same behaviour as web.LoginGuard but the counters live in the shared SQLite file (one limit for all workers)."""
    sequence = 0

    def __init__(self, path, limit, seconds, lockout):
        SharedLoginGuard.sequence += 1
        self.prefix = f"g{SharedLoginGuard.sequence}:"
        self.path, self.limit, self.seconds, self.lockout = path, limit, seconds, lockout
        prepare(path)

    def blocked(self, key, now=None):
        now = time.time() if now is None else now
        with closing(connect(self.path)) as db:
            row = db.execute("SELECT until FROM guard_lock WHERE name=?", [self.prefix + key]).fetchone()
            if row and row[0] > now:
                return max(1, int(row[0] - now + .999))
            if row:
                db.execute("DELETE FROM guard_lock WHERE name=? AND until <= ?", [self.prefix + key, now])
        return 0

    def failed(self, key, now=None):
        now, name = (time.time() if now is None else now), self.prefix + key
        with closing(connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")  # one writer at a time: two workers cannot both count the "last free" attempt
            try:
                row = db.execute("SELECT until FROM guard_lock WHERE name=?", [name]).fetchone()
                if row and row[0] > now:
                    db.execute("COMMIT")
                    return max(1, int(row[0] - now + .999))
                db.execute("DELETE FROM guard_fail WHERE name >= ? AND name < ? AND at < ?", [self.prefix, self.prefix[:-1] + ";", now - max(self.seconds, 1)])  # its own only
                db.execute("INSERT INTO guard_fail VALUES (?,?)", [name, now])
                recent = db.execute("SELECT COUNT(*) FROM guard_fail WHERE name=? AND at > ?", [name, now - self.seconds]).fetchone()[0]
                result = 0
                if recent >= self.limit:
                    db.execute("DELETE FROM guard_fail WHERE name=?", [name])
                    db.execute("INSERT OR REPLACE INTO guard_lock VALUES (?,?)", [name, now + self.lockout])
                    result = self.lockout
                db.execute("COMMIT")
                return result
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def succeeded(self, key):
        with closing(connect(self.path)) as db:
            db.execute("DELETE FROM guard_fail WHERE name=?", [self.prefix + key])


class SharedLimiter:
    """Same behaviour as web_ext.Limiter (fixed window per client) with the counters in the shared SQLite file, so the
    limit is one number for the whole server instead of one per worker."""
    sequence = 0

    def __init__(self, path, limit, window, key):
        if type(limit) is not int or limit < 1 or type(window) not in (int, float) or window <= 0:
            raise ValueError("rate limit needs a positive count and window seconds")
        SharedLimiter.sequence += 1
        self.prefix = f"r{SharedLimiter.sequence}:{limit}:{window}:"
        self.path, self.limit, self.window, self.key = path, limit, float(window), key
        prepare(path)

    def check(self, identity, now=None):
        """Return 0 when allowed, otherwise seconds to wait."""
        now = time.time() if now is None else now
        name = self.prefix + str(identity)[:256]
        with closing(connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT start, count FROM rate_hits WHERE name=?", [name]).fetchone()
                start, count = row if row else (now, 0)
                if start + self.window <= now:
                    start, count = now, 0
                count += 1
                db.execute("INSERT OR REPLACE INTO rate_hits VALUES (?,?,?)", [name, start, count])
                if count == 1 and now % 7 < 1:  # now and then drop windows that have ended (all limiters, bounded work)
                    db.execute("DELETE FROM rate_hits WHERE rowid IN (SELECT rowid FROM rate_hits WHERE start < ? LIMIT 500)", [now - 86400])
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return max(1, int(start + self.window - now) + 1) if count > self.limit else 0


# ------------------------------------------------------------------ supervisor
def _say(*parts):
    print(*parts, flush=True)  # a plain print is block-buffered when stdout is a pipe or file: the address would reach a reader only when the supervisor exits


def run_supervised(count, argv, out=_say, err=sys.stderr):
    """Start `count` workers running `argv` (the same program, without --workers) and keep them alive."""
    if type(count) is not int or not 2 <= count <= MAX_WORKERS:
        raise YumiScriptError(f"--workers must be a whole number from 1 to {MAX_WORKERS}")
    if not hasattr(__import__("socket"), "SO_REUSEPORT"):
        raise YumiScriptError("--workers needs SO_REUSEPORT (Linux or macOS); it is not available on this system")
    shared = tempfile.mkdtemp(prefix="yumiscript-workers-")
    os.chmod(shared, 0o700)
    prepare(os.path.join(shared, "state.sqlite"))
    stopping = threading.Event()
    children, lock, port_box = {}, threading.Lock(), {}
    first_line = threading.Event()
    ready = set()

    def start(index):
        env = {**os.environ, "YUMI_WORKERS": str(count), "YUMI_WORKER_INDEX": str(index), "YUMI_SHARED_DIR": shared}
        if port_box.get("port"):
            env["YUMI_FORCE_PORT"] = str(port_box["port"])
        child = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=None, text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=pump, args=(child, index), daemon=True).start()
        with lock:
            children[index] = child
        return child

    def pump(child, index):
        for line in child.stdout:
            text = line.strip()
            if text.startswith("http://127.0.0.1:"):
                if index == 0 and not port_box.get("port"):
                    port_box["port"] = int(text.rsplit(":", 1)[1])
                    port_box["url"] = text
                    first_line.set()
                ready.add(index)
            else:
                out(text)
        child.stdout.close()

    def stop_all(signum=None, frame=None):
        stopping.set()

    previous = {s: signal.signal(s, stop_all) for s in (signal.SIGINT, signal.SIGTERM)}
    crashes = []
    try:
        start(0)
        deadline = time.monotonic() + 60
        while not first_line.is_set():
            if stopping.is_set() or children[0].poll() is not None or time.monotonic() > deadline:
                raise YumiScriptError("worker 0 did not start serving; see its messages above")
            time.sleep(0.05)
        for index in range(1, count):
            start(index)
        while len(ready) < count:  # report the address once every worker is listening
            if stopping.is_set() or time.monotonic() > deadline + 60 or any(c.poll() is not None for c in children.values()):
                raise YumiScriptError("a worker did not start serving; see its messages above")
            time.sleep(0.05)
        out(port_box["url"])
        while not stopping.is_set():
            time.sleep(0.2)
            for index, child in list(children.items()):
                if child.poll() is not None and not stopping.is_set():
                    now = time.monotonic()
                    crashes = [t for t in crashes if now - t < 30] + [now]
                    print(f"worker {index} exited with code {child.returncode}; restarting", file=err, flush=True)
                    if len(crashes) > 5:
                        raise YumiScriptError("workers keep crashing (more than 5 restarts in 30 s); stopping")
                    start(index)
        return 0
    finally:
        stopping.set()
        with lock:
            running = list(children.values())
        for child in running:
            if child.poll() is None:
                child.terminate()
        end = time.monotonic() + 15
        for child in running:
            try:
                child.wait(max(0.1, end - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        import shutil
        shutil.rmtree(shared, ignore_errors=True)

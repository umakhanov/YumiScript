"""Stage H2: the connection pool, LISTEN / NOTIFY and the recovery of std.database over PostgreSQL in the native program, against a REAL throw-away PostgreSQL.

Like tests/test_native_database_pg.py (same base class, same servers from tests/pg_server.py): without the PostgreSQL server binaries and psycopg every test is SKIPPED with the
reason, and a skip is not a pass.  What is checked here (all of it native; the one program that the Python reference can run as well is compared with it):

  * pool: the limit holds under concurrent green threads with nested transactions, a caller waits (and times out with a clear error) when the limit is reached, a transaction keeps
    one connection, the connection of an `atomic` is the one that nested calls use;
  * recovery: an idle pooled connection killed by pg_terminate_backend is replaced transparently (no error, no repeated statement), the same after `pg_ctl restart` (fast and
    immediate), a statement that is running when its connection dies FAILS and is not sent again (a sequence shows it ran once);
  * no leaks: the number of backends of the database before / during / after, the descriptors of the program, the helper processes of TLS;
  * LISTEN / NOTIFY: payloads, several channels, a notification from another connection, from inside a transaction (delivered after commit only), the order, the timeout,
    a dead listener connection, a payload near 8000 bytes, notifications that arrive while a statement is running on the connection;
  * TLS: a pool and a listener over TLS with a self-signed server certificate (sslrootcert = that certificate), reconnect over TLS after the server kills the connections.

Programs that need the test to act in the middle (kill a backend, restart the server, send a notification) print `STEP name` and wait for a line on standard input.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_database_pool
"""
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "apps"))
import pg_server  # noqa: E402
from test_native_database_pg import PgCase  # noqa: E402

PRELUDE = r'''import std.database as database
import std.string as string
import std.time as time
import std.io as io
import std.files as files
import std.threading as threading
import std.async as async
fn step(name) {
    print("STEP " + name)
    return io.read_line()
}
fn pid(h) { return database.query(h, "SELECT pg_backend_pid() AS p")[0]["p"] }
fn fds() { return len(files.list_dir("/proc/self/fd")) }
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
fn repeat(c, n) {
    var s = c
    while len(s) < n { s = s + s }
    return string.slice(s, 0, n)
}
fn distinct(items) {
    var seen = []
    for x in items {
        var known = false
        for y in seen {
            if y == x { known = true }
        }
        if not known { seen = seen + [x] }
    }
    return seen
}
fn overlap(a, b) {
    var n = 0
    for x in a {
        for y in b {
            if x == y { n = n + 1 }
        }
    }
    return n
}
'''

# the same program for the Python reference and the native build: concurrent transactions with savepoints on a pool of 4 (the reference of THIS machine has no psycopg_pool
# installed and connects for every call; the number of connections is therefore checked on the native build only, see LIMIT)
CONCURRENT = PRELUDE + r'''
let db = database.open("@URL@", 4)
database.execute(db, "CREATE TABLE c (id SERIAL PRIMARY KEY, w INTEGER, note TEXT)")
database.execute(db, "CREATE TABLE seen (p INTEGER)")
fn worker(w) {
    fn body(tx) {
        database.insert(tx, "c", {"w": w, "note": "outer"})
        database.execute(tx, "INSERT INTO seen VALUES (?)", [pid(tx)])
        fn inner(tx2) {
            database.insert(tx2, "c", {"w": w, "note": "inner"})
            if w % 5 == 0 { throw "boom " + str(w) }
        }
        try { database.atomic(tx, inner) } catch e { }
        time.sleep(0.01)
        return database.count(tx, "c", {"w": w})
    }
    return database.atomic(db, body)
}
var items = []
var i = 1
while i <= 24 {
    items = items + [i]
    i = i + 1
}
let results = threading.map(worker, items, 12)
print("results", results)
print("rows", database.count(db, "c"), database.count(db, "c", {"note": "inner"}))
let n = database.query(db, "SELECT count(DISTINCT p) AS n FROM seen")[0]["n"]
print("connections were used:", n >= 1)
fn failing(tx) {
    database.insert(tx, "c", {"w": 100, "note": "x"})
    database.execute(tx, "INSERT INTO nope VALUES (1)")
}
show("failing", fn() => database.atomic(db, failing))
print("after failing", database.count(db, "c", {"w": 100}), database.query(db, "SELECT 1 AS a"))
database.close(db)
show("closed", fn() => database.query(db, "SELECT 1"))
'''

# limit, waiting, connection pinned by a transaction
LIMIT = PRELUDE + r'''
let before = fds()
let db = database.open("@URL@", 2)
var seen_max = 0
var pids = []
fn work(w) {
    fn body(tx) {
        let mine = database.query(tx, "SELECT count(*) AS n FROM pg_stat_activity WHERE datname = current_database()")[0]["n"]
        if mine > seen_max { seen_max = mine }
        pids = pids + [pid(tx)]
        time.sleep(0.2)
        // a call with the HANDLE inside the transaction of this thread joins the transaction's connection
        if pid(db) != pid(tx) { throw "the handle did not join the transaction" }
        return w
    }
    return database.atomic(db, body)
}
let t0 = time.monotonic()
let r = threading.map(work, [1, 2, 3, 4, 5, 6], 6)
let elapsed = time.monotonic() - t0
print("results", r)
print("backends seen at most", seen_max)
print("distinct connections", len(distinct(pids)))
print("took at least 0.55 s (6 x 0.2 s on 2 connections)", elapsed >= 0.55)
// plain calls of several threads (each takes a connection for its statement only)
fn plain(w) {
    let a = pid(db)
    time.sleep(0.05)
    return a
}
print("plain calls", len(threading.map(plain, [1, 2, 3, 4], 4)))
// transaction(): one connection for all statements
print("transaction", database.transaction(db, [["CREATE TABLE t (a INTEGER)", []], ["INSERT INTO t VALUES (?)", [1]], ["INSERT INTO t VALUES (?)", [2]]]))
// a transaction handle used by another green thread is refused (it would run outside the transaction)
fn other_thread(tx) {
    fn stranger() {
        try { database.query(tx, "SELECT 1 AS a") } catch e { return "refused: " + str(e) }
        return "not refused"
    }
    let ids = async.gather([stranger])
    return ids[0]
}
print("stranger", database.atomic(db, other_thread))
database.close(db)
print("fds equal", fds() == before)
'''

TIMEOUT = PRELUDE + r'''
let db = database.open("@URL@", 1)
fn holder() {
    fn body(tx) {
        time.sleep(11.5)
        return "holder done"
    }
    return database.atomic(db, body)
}
fn waiter() {
    time.sleep(0.3)
    let t0 = time.monotonic()
    try {
        database.query(db, "SELECT 1 AS a")
    } catch e {
        print("waiter ERR", e)
    }
    let waited = time.monotonic() - t0
    print("waited between 9.5 and 12 s", waited >= 9.5 and waited < 12.0)
    return "waiter done"
}
print(async.gather([holder, waiter]))
print("afterwards", database.query(db, "SELECT 1 AS a"))
database.close(db)
'''

# the connections of a pooled handle die while idle: killed from the test, or the server restarts
RECOVER = PRELUDE + r'''
let before = fds()
let db = database.open("@URL@", 3)
fn hold(i) {
    fn body(tx) {
        time.sleep(0.1)
        return pid(tx)
    }
    return database.atomic(db, body)
}
let first = distinct(threading.map(hold, [1, 2, 3], 3))
print("first pids", len(first))
var errors = 0
step("@STEP@")
var after = []
var i = 0
while i < 6 {
    try { after = after + [pid(db)] } catch e { errors = errors + 1 }
    i = i + 1
}
print("errors", errors)
print("old connections reused", overlap(first, after))
let second = distinct(threading.map(hold, [1, 2, 3], 3))
print("second pids", len(second), "overlap", overlap(first, second))
print("create", database.execute(db, "CREATE TABLE r (a INTEGER)"))
database.close(db)
print("fds equal", fds() == before)
'''

INFLIGHT = PRELUDE + r'''
let db = database.open("@URL@", 2)
database.execute(db, "CREATE SEQUENCE s")
fn slow() { return database.query(db, "SELECT nextval('s') AS n, pg_sleep(4)") }
show("inflight", slow)
print("sequence", database.query(db, "SELECT last_value, is_called FROM s"))
print("next call", database.query(db, "SELECT 1 AS x"))
// the same inside a transaction: the error is raised, the transaction is gone, the handle works
fn in_tx(tx) {
    database.execute(tx, "CREATE TABLE gone (a INTEGER)")
    return database.query(tx, "SELECT nextval('s') AS n, pg_sleep(4)")
}
show("inflight in atomic", fn() => database.atomic(db, in_tx))
print("table rolled back", database.query(db, "SELECT to_regclass('gone') IS NULL AS missing"))
print("sequence 2", database.query(db, "SELECT last_value FROM s"))
database.close(db)
'''

LEAKS = PRELUDE + r'''
let url = "@URL@"
let before = fds()
let db = database.open(url, 4)
let admin = database.open(url, 1)
var errors = 0
var i = 0
while i < 120 {
    try { pid(db) } catch e { errors = errors + 1 }
    database.execute(admin, "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")
    i = i + 1
}
print("errors", errors)
print("alive", pid(db) > 0)
print("fds grew by at most 0", fds() - before - 2 <= 0)
step("idle")
database.close(db)
database.close(admin)
step("closed")
print("fds equal", fds() == before)
'''

# a transaction that a plain call leaves open: the connection is rolled back and reused, not leaked and not reused dirty
DIRTY = PRELUDE + r'''
let db = database.open("@URL@", 1)
database.execute(db, "CREATE TABLE d (a INTEGER)")
let p1 = pid(db)
database.execute(db, "BEGIN; INSERT INTO d VALUES (1)")
print("same connection", pid(db) == p1)
print("rolled back", database.count(db, "d"))
show("failed transaction", fn() => database.execute(db, "BEGIN; SELECT 1/0"))
print("usable", database.query(db, "SELECT 2 AS a"), "same", pid(db) == p1)
database.close(db)
'''

LISTEN_BASICS = PRELUDE + r'''
let db = database.open("@URL@", 2)
let l = database.listen(db, ["alpha", "Beta Gamma", "gam\"ma"])
fn next(sec) { return database.next_notification(l, sec) }
let me = pid(db)
database.notify(db, "alpha", "p1")
let n1 = next(5)
print("n1", n1["channel"], n1["payload"], n1["pid"] == me)
database.notify(db, "Beta Gamma")
print("n2", next(5))
database.notify(db, "gam\"ma", "")
print("n3", next(5))
database.notify(db, "alpha", "café € 😀")
print("n3u", next(5))
let t0 = time.monotonic()
print("timeout", next(0.3))
let waited = time.monotonic() - t0
print("timeout waited", waited >= 0.29, waited < 3.0)
print("zero timeout", next(0))
print("WAITING")
print("from another connection", next(30))
fn tx_body(tx) {
    database.notify(tx, "alpha", "t1")
    database.notify(tx, "alpha", "t2")
    print("inside the transaction", next(0.3))
}
database.atomic(db, tx_body)
print("after commit 1", next(5))
print("after commit 2", next(5))
fn tx_bad(tx) {
    database.notify(tx, "alpha", "r1")
    throw "rollback please"
}
try { database.atomic(db, tx_bad) } catch e { }
print("after rollback", next(0.5))
fn many(tx) {
    var i = 0
    while i < 50 {
        database.notify(tx, "alpha", "m" + str(i))
        i = i + 1
    }
}
database.atomic(db, many)
var got = []
var n = next(5)
while n != null {
    got = got + [n["payload"]]
    n = next(0.3)
}
var in_order = len(got) == 50
var k = 0
while k < len(got) {
    if got[k] != "m" + str(k) { in_order = false }
    k = k + 1
}
print("order", len(got), got[0], got[49], in_order)
database.unlisten(l, "alpha")
database.notify(db, "alpha", "after unlisten")
print("after unlisten", next(0.4))
database.notify(db, "Beta Gamma", "still listening")
print("other channel", next(5))
show("empty channel", fn() => database.notify(db, "", "x"))
show("long channel", fn() => database.notify(db, repeat("c", 64), "x"))
show("channel not text", fn() => database.notify(db, 5, "x"))
show("payload not text", fn() => database.notify(db, "alpha", 5))
show("no channels", fn() => database.listen(db, []))
show("bad timeout", fn() => next(-1))
show("not a listener", fn() => database.next_notification(db, 1))
show("a path", fn() => database.listen("x.db", ["a"]))
let lite = database.open("@DIR@/lite.db")
show("sqlite listen", fn() => database.listen(lite, ["a"]))
show("sqlite notify", fn() => database.notify(lite, "a", "b"))
database.close(lite)
database.close_listener(l)
show("closed listener", fn() => next(0.1))
database.close_listener(l)
let l2 = database.listen(db, "alpha")
database.close(db)
show("closed handle", fn() => database.listen(db, "a"))
show("listener closed with the handle", fn() => database.next_notification(l2, 0.1))
'''

LISTEN_LARGE = PRELUDE + r'''
let db = database.open("@URL@", 2)
let l = database.listen(db, ["big"])
fn one(n) {
    let text = repeat("0123456789", n)
    try {
        database.notify(db, "big", text)
        let got = database.next_notification(l, 10)
        print("payload", n, "ok", got["payload"] == text and len(got["payload"]) == n)
    } catch e {
        print("payload", n, "ERR", e)
    }
}
one(7500)
one(7990)
one(7999)
one(8000)
print("listener still works")
database.notify(db, "big", "small")
print(database.next_notification(l, 5)["payload"])
database.close(db)
'''

LISTEN_DEAD = PRELUDE + r'''
let before = fds()
let db = database.open("@URL@", 2)
let l = database.listen(db, ["k"])
database.notify(db, "k", "before the kill")
time.sleep(0.3)
step("kill the listener")
show("queued is still delivered", fn() => database.next_notification(l, 2))
show("then the error", fn() => database.next_notification(l, 2))
show("and again", fn() => database.next_notification(l, 0.1))
show("unlisten on a dead listener", fn() => database.unlisten(l, "k"))
database.close_listener(l)
let l2 = database.listen(db, ["k"])
database.notify(db, "k", "after re-listen")
print("re-listened", database.next_notification(l2, 5)["payload"])
print("pool unaffected", database.query(db, "SELECT 1 AS a"))
database.close_listener(l2)
database.close(db)
print("fds equal", fds() == before)
'''

# notifications that arrive while another message is read, on the listener's connection and on pooled connections
LISTEN_BUSY = PRELUDE + r'''
let url = "@URL@"
let db = database.open(url, 2)
let other = database.open(url, 1)
let l = database.listen(db, ["a", "b"])
database.notify(other, "a", "x1")
database.notify(other, "a", "x2")
database.notify(other, "b", "x3")
time.sleep(0.3)
// the three are in the socket; UNLISTEN reads them on its way to ReadyForQuery and they are kept
database.unlisten(l, "b")
print("1", database.next_notification(l, 2)["payload"])
print("2", database.next_notification(l, 2)["payload"])
print("3", database.next_notification(l, 2)["payload"])
print("4", database.next_notification(l, 0.3))
// pooled connections: LISTEN through a plain call puts notifications on a pooled connection; they never break a query (nobody can read them, the queue is bounded)
database.execute(db, "LISTEN raw")
database.execute(other, "SELECT pg_notify('raw', i::text) FROM generate_series(1, 1500) AS i")
print("query 1", database.query(db, "SELECT 1 AS a"))
database.execute(other, "SELECT pg_notify('raw', i::text) FROM generate_series(1, 1500) AS i")
print("query 2", database.query(db, "SELECT 2 AS a"))
fn in_tx(tx) {
    database.execute(other, "SELECT pg_notify('raw', 'z')")
    return database.query(tx, "SELECT 3 AS a")
}
print("query 3", database.atomic(db, in_tx))
// a notification arrives while a pooled statement is running
fn slow() { return database.query(db, "SELECT pg_sleep(0.5), 4 AS a") }
fn poke() {
    time.sleep(0.2)
    database.notify(other, "a", "while a statement runs")
    return "poked"
}
let both = async.gather([slow, poke])
print("gather", both[1])
print("listener got it", database.next_notification(l, 2)["payload"])
database.close(db)
database.close(other)
'''

TLS_POOL = PRELUDE + r'''
let url = "@SELFURL@?sslmode=require&sslrootcert=@SELFCA@"
let db = database.open(url, 2)
fn tls_of(h) { return database.query(h, "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")[0]["ssl"] }
fn hold(i) {
    fn body(tx) {
        time.sleep(0.1)
        return [pid(tx), tls_of(tx)]
    }
    return database.atomic(db, body)
}
fn pids_of(rows) {
    var out = []
    for r in rows { out = out + [r[0]] }
    return distinct(out)
}
fn all_tls(rows) {
    for r in rows {
        if not r[1] { return false }
    }
    return true
}
let first = threading.map(hold, [1, 2], 2)
print("first", len(pids_of(first)), all_tls(first))
let l = database.listen(db, ["tls"])
database.notify(db, "tls", "over tls")
print("listener", database.next_notification(l, 5)["payload"])
step("kill all")
var errors = 0
var after = []
var i = 0
while i < 4 {
    try { after = after + [pid(db)] } catch e { errors = errors + 1 }
    i = i + 1
}
print("errors", errors, "reused", overlap(pids_of(first), after))
let second = threading.map(hold, [1, 2], 2)
print("second", len(pids_of(second)), all_tls(second), "overlap", overlap(pids_of(first), pids_of(second)))
show("listener after the kill", fn() => database.next_notification(l, 1))
database.close_listener(l)
let l2 = database.listen(db, ["tls"])
database.notify(db, "tls", "again over tls")
print("listener 2", database.next_notification(l2, 5)["payload"])
step("two pool connections and one listener")
database.close_listener(l2)
database.close(db)
step("closed")
'''


COPY_PROGRAM = PRELUDE + r'''import std.collections as collections
let db = database.open("@URL@", 2)
database.execute(db, "CREATE TABLE cp (id INTEGER, name TEXT, note TEXT)")
let first = pid(db)
print("copied", database.copy_from(db, "COPY cp FROM STDIN", "1\tann\tx\n2\tbob\t\\N\n3\tcaf\u00e9 \u20ac\ttab\\there\n"))
print("rows", database.query(db, "SELECT id, name, note FROM cp ORDER BY id"))
print("out", database.copy_to(db, "COPY cp TO STDOUT") == "1\tann\tx\n2\tbob\t\\N\n3\tcaf\u00e9 \u20ac\ttab\\there\n")
print("select", database.copy_to(db, "COPY (SELECT id, name FROM cp ORDER BY id DESC) TO STDOUT WITH (FORMAT csv, HEADER)"))
let csv = "10,\"quoted, comma\",\"two\nlines\"\n11,\"say \"\"hi\"\"\",\n"
print("csv", database.copy_from(db, "COPY cp FROM STDIN WITH (FORMAT csv)", csv))
print("csv rows", database.query(db, "SELECT id, name, note FROM cp WHERE id > 9 ORDER BY id"))
print("csv back", database.copy_to(db, "COPY (SELECT * FROM cp WHERE id > 9 ORDER BY id) TO STDOUT WITH (FORMAT csv)") == csv)
// a bad row: nothing of this COPY is kept, the connection goes on
show("bad row", fn() => database.copy_from(db, "COPY cp FROM STDIN", "20\ta\tb\nxx\tc\td\n"))
print("after the bad row", database.count(db, "cp"), pid(db) == first)
// inside a transaction the rows belong to it
fn rolled(tx) {
    database.copy_from(tx, "COPY cp FROM STDIN", "30\tr\tr\n31\tr\tr\n")
    print("inside", database.count(tx, "cp", {"name": "r"}))
    throw "undo"
}
try { database.atomic(db, rolled) } catch e { }
print("after rollback", database.count(db, "cp", {"name": "r"}))
fn kept(tx) { return database.copy_from(tx, "COPY cp FROM STDIN", "40\tk\tk\n41\tk\tk\n") }
print("committed", database.atomic(db, kept), database.count(db, "cp", {"name": "k"}))
// a large copy, with multi-byte characters across the 64 KiB pieces
let lines = collections.list_builder()
var i = 0
while i < 40000 {
    lines.push(str(1000 + i) + "\tname \u00e9\u20ac " + str(i) + "\tnote " + repeat("x", i % 40))
    i = i + 1
}
let big = string.join("\n", lines.to_list()) + "\n"
print("big size over 1 MiB", len(big) > 1048576)
print("big copied", database.copy_from(db, "COPY cp FROM STDIN", big))
print("big count", database.count(db, "cp", {"id": database.at_least(1000)}))
print("big back equal", database.copy_to(db, "COPY (SELECT * FROM cp WHERE id >= 1000 ORDER BY id) TO STDOUT") == big)
show("wrong direction in", fn() => database.copy_from(db, "COPY cp TO STDOUT", ""))
show("wrong direction out", fn() => database.copy_to(db, "COPY cp FROM STDIN"))
show("not a copy", fn() => database.copy_from(db, "SELECT 1", ""))
show("two statements", fn() => database.copy_to(db, "COPY cp TO STDOUT; SELECT 1"))
show("data not text", fn() => database.copy_from(db, "COPY cp FROM STDIN", [1, 2]))
show("sql not text", fn() => database.copy_to(db, 5))
let lite = database.open("@DIR@/lite.db")
show("sqlite", fn() => database.copy_to(lite, "COPY cp TO STDOUT"))
database.close(lite)
print("still usable", database.query(db, "SELECT 1 AS ok"), pid(db) == first)
database.close(db)
'''


class Session:
    """A running native program with a line-based conversation: expect(prefix) waits for an output line, send() answers a `STEP`."""

    def __init__(self, binary, env, args=()):
        self.p = subprocess.Popen([str(binary), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd="/", bufsize=1)
        self.lines = []
        self.q = queue.Queue()
        self.err = []
        self.readers = [threading.Thread(target=self._read, daemon=True), threading.Thread(target=lambda: self.err.extend(self.p.stderr), daemon=True)]
        for t in self.readers:
            t.start()

    def _read(self):
        for line in self.p.stdout:
            self.lines.append(line.rstrip("\n"))
            self.q.put(line.rstrip("\n"))
        self.q.put(None)

    def expect(self, prefix, timeout=240):
        end = time.time() + timeout
        while True:
            try:
                line = self.q.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                raise AssertionError("no line %r within %ds; output so far:\n%s\nstderr:\n%s" % (prefix, timeout, "\n".join(self.lines), "".join(self.err)[-800:]))
            if line is None:
                raise AssertionError("the program ended before %r:\n%s\nstderr:\n%s" % (prefix, "\n".join(self.lines), "".join(self.err)[-800:]))
            if line.startswith(prefix):
                return line

    def send(self, text="go"):
        self.p.stdin.write(text + "\n")
        self.p.stdin.flush()

    def children(self):
        path = "/proc/%d/task/%d/children" % (self.p.pid, self.p.pid)
        try:
            with open(path) as f:
                return [int(x) for x in f.read().split()]
        except OSError:
            return []

    def finish(self, timeout=300):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        self.p.wait(timeout=timeout)
        for t in self.readers:
            t.join(10)
        return "\n".join(self.lines)

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait()


class PoolCase(PgCase):
    def setUp(self):
        super().setUp()
        self.sessions = []

    def tearDown(self):
        for s in self.sessions:
            s.kill()
        super().tearDown()

    # ---- helpers
    def start(self, text, name, server=None, extra=None, step=None):
        server = server or self.plain
        directory = self.fresh(server, name)
        text = text.replace("@STEP@", step or "step")
        for k, v in (extra or {}).items():
            text = text.replace(k, v)
        source = self.snippet(self.fill(text, server, name, directory), name)
        binary = self.build_v3(source, name)
        s = Session(binary, self.native_env())
        self.sessions.append(s)
        return s

    def admin(self, server=None, database="postgres"):
        import psycopg
        return psycopg.connect((server or self.plain).url(database), autocommit=True)

    def live_pids(self, name, server=None):
        with self.admin(server) as c:
            return [r[0] for r in c.execute("SELECT pid FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()", (name,)).fetchall()]

    def backends(self, name, server=None):
        return len(self.live_pids(name, server))

    def no_backends(self, name, server=None):
        """PostgreSQL ends the process of a closed connection by itself, a moment after the program closed it; one that leaked stays"""
        self.wait_for(lambda: self.backends(name, server) == 0, "the end of the backends of " + name)

    def kill_backends(self, name, server=None, only=None):
        """terminates the backends of the database (those matching the extra condition `only`) and waits until they are gone; returns their pids"""
        with self.admin(server) as c:
            sql = "SELECT pid, pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()"
            if only:
                sql += " AND " + only
            killed = [p for p, _ in c.execute(sql, (name,)).fetchall()]
        deadline = time.time() + 10
        while killed and time.time() < deadline:
            if not set(killed) & set(self.live_pids(name, server)):
                break
            time.sleep(0.05)
        return killed

    def wait_for(self, check, what, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            value = check()
            if value:
                return value
            time.sleep(0.1)
        self.fail("timed out waiting for " + what)

    def run_to_end(self, session):
        out = session.finish()
        self.assertEqual(session.p.returncode, 0, out + "\n" + "".join(session.err))
        return out


class NativePoolTests(PoolCase):
    def test_concurrent_transactions_match_the_reference(self):
        done = self.same(CONCURRENT, "pool_concurrent")
        out = done.stdout
        # 24 outer rows and 20 inner ones: the savepoints of the 4 multiples of 5 were rolled back
        self.assertIn("rows 44 20", out)
        self.assertIn("connections were used: true", out)
        self.assertIn("after failing 0 [{a: 1}]", out)

    def test_limit_is_held_and_a_transaction_keeps_its_connection(self):
        s = self.start(LIMIT, "pool_limit")
        out = self.run_to_end(s)
        self.assertIn("results [1, 2, 3, 4, 5, 6]", out)
        self.assertIn("backends seen at most 2", out)
        self.assertIn("distinct connections 2", out)
        self.assertIn("took at least 0.55 s (6 x 0.2 s on 2 connections) true", out)
        self.assertIn("plain calls 4", out)
        self.assertIn("transaction [-1, 1, 1]", out)
        self.assertIn("stranger refused: ", out)
        self.assertIn("a transaction can only be used by the green thread that started it", out)
        self.assertIn("fds equal true", out)
        self.no_backends("pool_limit")

    def test_a_caller_waits_for_a_connection_and_times_out_with_a_clear_error(self):
        s = self.start(TIMEOUT, "pool_timeout")
        out = self.run_to_end(s)
        self.assertIn("waiter ERR", out)
        self.assertIn("std.database.query: database error: couldn't get a connection after 10.00 sec", out)
        self.assertIn("waited between 9.5 and 12 s true", out)
        self.assertIn("[holder done, waiter done]", out)
        self.assertIn("afterwards [{a: 1}]", out)

    def test_a_connection_left_in_a_transaction_is_rolled_back_not_reused_dirty(self):
        s = self.start(DIRTY, "pool_dirty")
        out = self.run_to_end(s)
        self.assertIn("same connection true", out)
        self.assertIn("rolled back 0", out)
        self.assertIn("failed transaction ERR", out)
        self.assertIn("database error 22012: division by zero", out)
        self.assertIn("usable [{a: 2}] same true", out)

    def test_idle_connections_killed_by_the_server_are_replaced_transparently(self):
        s = self.start(RECOVER, "pool_kill", step="killed")
        s.expect("first pids 3")
        s.expect("STEP killed")
        killed = self.kill_backends("pool_kill")
        self.assertEqual(len(killed), 3)
        self.no_backends("pool_kill")
        s.send()
        out = self.run_to_end(s)
        self.assertIn("errors 0", out)
        self.assertIn("old connections reused 0", out)
        self.assertIn("second pids 3 overlap 0", out)
        self.assertIn("fds equal true", out)
        self.no_backends("pool_kill")

    def _restart_case(self, mode):
        with pg_server.TempPostgres() as server:
            name = "pool_restart_" + mode
            s = self.start(RECOVER, name, server=server, step="restart")
            s.expect("first pids 3")
            s.expect("STEP restart")
            server.run("pg_ctl", "-D", str(Path(server.tmp) / "data"), "-m", mode, "-w", "-l", str(Path(server.tmp) / "log"), "restart")  # -l: the new postmaster must not keep our pipes
            s.send()
            out = self.run_to_end(s)
            self.assertIn("errors 0", out)
            self.assertIn("old connections reused 0", out)
            self.assertIn("second pids 3 overlap 0", out)
            self.assertIn("fds equal true", out)
            self.no_backends(name, server)

    def test_pool_recovers_after_a_fast_server_restart(self):
        self._restart_case("fast")

    def test_pool_recovers_after_an_immediate_server_restart(self):
        self._restart_case("immediate")

    def test_a_statement_that_is_running_when_its_connection_dies_fails_and_is_not_sent_again(self):
        s = self.start(INFLIGHT, "pool_inflight")
        for _ in range(2):
            self.wait_for(lambda: self.kill_backends("pool_inflight", only="query ILIKE '%%pg_sleep%%' AND state = 'active'"), "the slow statement")
            time.sleep(0.5)
        out = self.run_to_end(s)
        self.assertIn("inflight ERR", out)
        self.assertIn("database error 57P01: terminating connection due to administrator command", out)
        self.assertIn("sequence [{last_value: 1, is_called: true}]", out)
        self.assertIn("next call [{x: 1}]", out)
        self.assertIn("inflight in atomic ERR", out)
        self.assertIn("table rolled back [{missing: true}]", out)
        self.assertIn("sequence 2 [{last_value: 2}]", out)

    def test_no_connections_descriptors_or_processes_leak(self):
        s = self.start(LEAKS, "pool_leaks")
        s.expect("STEP idle")
        self.assertEqual(self.backends("pool_leaks"), 2)  # the one live connection of the pool and the admin handle's
        self.assertEqual(s.children(), [])
        s.send()
        s.expect("STEP closed")
        self.no_backends("pool_leaks")
        s.send()
        out = self.run_to_end(s)
        self.assertIn("errors 0", out)
        self.assertIn("alive true", out)
        self.assertIn("fds grew by at most 0 true", out)
        self.assertIn("fds equal true", out)


class NativeListenTests(PoolCase):
    def test_listen_notify(self):
        s = self.start(LISTEN_BASICS, "listen_basics")
        s.expect("WAITING")
        time.sleep(0.5)
        with self.admin(database="listen_basics") as c:  # notifications are per database
            c.execute("SELECT pg_notify('alpha', 'from the test')")
            other_pid = c.execute("SELECT pg_backend_pid()").fetchone()[0]
        out = self.run_to_end(s)
        self.assertIn("n1 alpha p1 true", out)
        self.assertIn("n2 {channel: Beta Gamma, payload: , pid: ", out)
        self.assertIn("n3 {channel: gam\"ma, payload: , pid: ", out)
        self.assertIn("n3u {channel: alpha, payload: caf\u00e9 \u20ac \U0001f600, pid: ", out)
        self.assertIn("timeout null", out)
        self.assertIn("timeout waited true true", out)
        self.assertIn("zero timeout null", out)
        self.assertIn("from another connection {channel: alpha, payload: from the test, pid: %d}" % other_pid, out)
        self.assertIn("inside the transaction null", out)
        self.assertRegex(out, r"after commit 1 \{channel: alpha, payload: t1, pid: \d+\}")
        self.assertRegex(out, r"after commit 2 \{channel: alpha, payload: t2, pid: \d+\}")
        self.assertIn("after rollback null", out)
        self.assertIn("order 50 m0 m49 true", out)
        self.assertIn("after unlisten null", out)
        self.assertIn("other channel {channel: Beta Gamma, payload: still listening", out)
        self.assertEqual(out.count("std.database.notify: the channel name must be 1..63 bytes"), 2, out)
        self.assertIn("channel not text ERR", out)
        self.assertIn("std.database.notify: the channel name must be text", out)
        self.assertIn("std.database.notify: the payload must be text or null", out)
        self.assertIn("std.database.listen: listen needs at least one channel", out)
        self.assertIn("std.database.next_notification: timeout must be 0..31536000 seconds or null", out)
        self.assertIn("std.database.next_notification: expected a listener (database.listen)", out)
        self.assertIn("a path ERR", out)
        self.assertIn("std.database.listen: expected a database handle or transaction", out)
        self.assertIn("std.database.listen: listen needs a PostgreSQL database", out)
        self.assertIn("std.database.notify: notify needs a PostgreSQL database", out)
        self.assertIn("std.database.next_notification: the listener is closed", out)
        self.assertIn("closed handle ERR", out)
        self.assertIn("std.database.listen: database is closed", out)
        self.assertEqual(out.count("the listener is closed"), 2, out)  # closed by close_listener, and by close(db)

    def test_large_payloads(self):
        s = self.start(LISTEN_LARGE, "listen_large")
        out = self.run_to_end(s)
        self.assertIn("payload 7500 ok true", out)
        self.assertIn("payload 7990 ok true", out)
        self.assertIn("payload 7999 ok true", out)
        self.assertIn("payload 8000 ERR", out)
        self.assertIn("database error 22023: payload string too long", out)
        self.assertIn("small", out)

    def test_a_dead_listener_connection_is_a_clear_error_and_the_program_can_listen_again(self):
        s = self.start(LISTEN_DEAD, "listen_dead")
        s.expect("STEP kill the listener")
        killed = self.kill_backends("listen_dead", only="query ILIKE 'LISTEN%%'")
        self.assertEqual(len(killed), 1)
        s.send()
        out = self.run_to_end(s)
        self.assertIn("queued is still delivered {channel: k, payload: before the kill, pid: ", out)
        self.assertIn("then the error ERR", out)
        self.assertIn("std.database.next_notification: database error: the listener's connection was lost (57P01: terminating connection due to administrator command); "
                      "open a new listener with database.listen", out)
        self.assertIn("and again ERR", out)
        self.assertIn("unlisten on a dead listener ERR", out)
        self.assertIn("re-listened after re-listen", out)
        self.assertIn("pool unaffected [{a: 1}]", out)
        self.assertIn("fds equal true", out)
        self.no_backends("listen_dead")

    def test_notifications_that_arrive_while_other_messages_are_read_are_not_lost(self):
        s = self.start(LISTEN_BUSY, "listen_busy")
        out = self.run_to_end(s)
        self.assertIn("1 x1", out)
        self.assertIn("2 x2", out)
        self.assertIn("3 x3", out)
        self.assertIn("4 null", out)
        self.assertIn("query 1 [{a: 1}]", out)
        self.assertIn("query 2 [{a: 2}]", out)
        self.assertIn("query 3 [{a: 3}]", out)
        self.assertIn("gather poked", out)
        self.assertIn("listener got it while a statement runs", out)


class NativeCopyTests(PoolCase):
    def test_copy_from_stdin_and_to_stdout(self):
        s = self.start(COPY_PROGRAM, "copy_text")
        out = self.run_to_end(s)
        self.assertIn("copied 3", out)
        self.assertIn("rows [{id: 1, name: ann, note: x}, {id: 2, name: bob, note: null}, {id: 3, name: caf\u00e9 \u20ac, note: tab\there}]", out)
        self.assertIn("out true", out)
        self.assertIn("select id,name\n3,caf\u00e9 \u20ac\n2,bob\n1,ann", out)
        self.assertIn("csv 2", out)
        self.assertIn("csv back true", out)
        self.assertIn("bad row ERR", out)
        self.assertIn("std.database.copy_from: database error 22P02: invalid input syntax for type integer: \"xx\"", out)
        self.assertIn("after the bad row 5 true", out)
        self.assertIn("inside 2", out)
        self.assertIn("after rollback 0", out)
        self.assertIn("committed 2 2", out)
        self.assertIn("big size over 1 MiB true", out)
        self.assertIn("big copied 40000", out)
        self.assertIn("big count 40000", out)
        self.assertIn("big back equal true", out)
        self.assertIn("std.database.copy_from: database error: the statement is not a COPY ... FROM STDIN", out)
        self.assertIn("std.database.copy_to: database error: the statement is not a COPY ... TO STDOUT", out)
        self.assertIn("std.database.copy_from: copy_from takes a COPY ... FROM STDIN statement", out)
        self.assertIn("std.database.copy_to: copy_to takes exactly one COPY statement", out)
        self.assertIn("std.database.copy_from: the data must be text", out)
        self.assertIn("std.database.copy_to: expected SQL text", out)
        self.assertIn("std.database.copy_to: copy_to needs a PostgreSQL database", out)
        self.assertIn("still usable [{ok: 1}] true", out)
        self.no_backends("copy_text")


class NativeTlsPoolTests(PoolCase):
    """a pool and a listener over TLS: self-signed server certificate, trusted through sslrootcert"""

    def setUp(self):
        super().setUp()
        if self.skip_reason:
            self.skipTest(self.skip_reason)
        if shutil.which("openssl") is None:
            self.skipTest("openssl is not installed (needed to make the test certificate)")

    def make_self_signed_server(self):
        import psycopg
        import pwd
        server = pg_server.TempPostgres().__enter__()
        self.addCleanup(server.__exit__, None, None, None)
        certs = Path(server.tmp) / "selfcert"
        certs.mkdir()
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.crt", "-days", "2", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost"], check=True, capture_output=True, cwd=certs)
        data = Path(server.tmp) / "data"
        for name in ("server.crt", "server.key"):
            target = data / name
            shutil.copy(certs / name, target)
            if os.geteuid() == 0:
                os.chown(target, pwd.getpwnam(pg_server.os_user()).pw_uid, pwd.getpwnam(pg_server.os_user()).pw_gid)
            os.chmod(target, 0o600)
        with psycopg.connect(server.url("postgres"), autocommit=True) as conn:
            conn.execute("ALTER SYSTEM SET ssl_cert_file = 'server.crt'")
            conn.execute("ALTER SYSTEM SET ssl_key_file = 'server.key'")
            conn.execute("ALTER SYSTEM SET ssl = 'on'")
            conn.execute("SELECT pg_reload_conf()")
        deadline = time.time() + 10
        while time.time() < deadline:
            with psycopg.connect(server.url("postgres") + "?sslmode=require") as conn:
                if conn.execute("SELECT current_setting('ssl')").fetchone()[0] == "on":
                    return server, str(certs / "server.crt")
            time.sleep(0.2)
        self.fail("the test server did not turn TLS on")

    def tls_backends(self, server, name):
        with self.admin(server) as c:
            return c.execute("SELECT a.pid, a.query, s.ssl FROM pg_stat_activity a JOIN pg_stat_ssl s USING (pid) WHERE a.datname = %s", (name,)).fetchall()

    def test_pool_and_listener_over_tls_reconnect_after_the_server_kills_the_connections(self):
        server, crt = self.make_self_signed_server()
        base = "postgresql://postgres@127.0.0.1:%d/pool_tls" % server.port
        s = self.start(TLS_POOL, "pool_tls", server=server, extra={"@SELFURL@": base, "@SELFCA@": crt})
        s.expect("listener over tls")
        s.expect("STEP kill all")
        live = self.tls_backends(server, "pool_tls")
        self.assertEqual(len(live), 3, live)  # two pool connections and the listener's
        self.assertTrue(all(row[2] for row in live), live)
        self.assertEqual(len(s.children()), 3, s.children())  # one yhp-tls helper per connection
        self.assertEqual(len(self.kill_backends("pool_tls", server=server)), 3)
        s.send()
        s.expect("STEP two pool connections and one listener")
        live = self.tls_backends(server, "pool_tls")
        self.assertEqual(len(live), 3, live)
        self.assertEqual(len([row for row in live if row[1].startswith("LISTEN")]), 1, live)
        self.assertTrue(all(row[2] for row in live), live)
        # the helpers of the killed connections were reaped: one per live connection, not one per connection ever made
        self.assertEqual(len(s.children()), 3, s.children())
        s.send()
        s.expect("STEP closed")
        self.no_backends("pool_tls", server)
        self.wait_for(lambda: s.children() == [], "the helpers to end")
        s.send()
        out = self.run_to_end(s)
        self.assertIn("first 2 true", out)
        self.assertIn("listener over tls", out)
        self.assertIn("errors 0 reused 0", out)
        self.assertIn("second 2 true overlap 0", out)
        self.assertIn("listener after the kill ERR", out)
        self.assertIn("57P01: terminating connection due to administrator command", out)
        self.assertIn("listener 2 again over tls", out)


if __name__ == "__main__":
    unittest.main()

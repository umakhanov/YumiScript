"""Stage H2: reliability of std.database over SQLite in the native program (selfhost/std/database.yus, helper selfhost/helpers/yhp_sqlite.yus over the sqlite3 shell).

Found by reading the code and by experiments, each with a test here:
  * several programs opening and writing the same NEW file at once: `PRAGMA journal_mode=WAL` was run before `busy_timeout` was set and the switch to WAL is not waited for
    by the busy timeout when another connection switches at the same moment, so most of the programs failed in `open` with SQLITE_BUSY (measured: 7 of 8);
  * a helper process that ended (killed, out of memory): the handle was dead for good ("Broken pipe" for every call); now the next call (outside a transaction) opens a new
    helper, a transaction in progress is reported as lost with a clear error, and nothing is ever sent twice;
  * no helper is left behind, also when the program is killed;
  * a writer that holds the lock for longer than the busy timeout: the other program gets SQLITE_BUSY after 10 seconds (the reference's timeout), the handle stays usable.

Needs the sqlite3 shell and the helper builds like tests/test_native_database.py; without them the tests are SKIPPED with the reason (a skip is not a pass).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_database_sqlite_h2
"""
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "apps"))
import appsupport  # noqa: E402
from test_native_classes import ClassCase  # noqa: E402
from test_native_database_pool import Session, PRELUDE  # noqa: E402

WRITER = PRELUDE + r'''import std.cli as cli
let args = cli.args()
let path = args[0]
let who = args[1]
let n = int(args[2])
var errors = 0
var first = ""
// A machine under load can keep one writer from its turn for all ten seconds of the busy timeout (sqlite3 of Python too): such an error waited, and the step is taken again.
// A lock error that comes sooner did not wait: that is the fault looked for here.
fn patient(step) {
    var tries = 0
    while true {
        let begun = time.monotonic()
        try { return step() } catch e {
            tries = tries + 1
            if tries > 8 or time.monotonic() - begun < 9.5 or not ("SQLITE_BUSY" in str(e)) { throw e }
        }
    }
}
try {
    let db = patient(fn() => database.open(path))
    patient(fn() => database.execute(db, "CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, who TEXT, n INTEGER)"))
    var i = 0
    while i < n {
        let row = {"who": who, "n": i}
        try {
            patient(fn() => database.insert(db, "t", row))
        } catch e {
            errors = errors + 1
            if first == "" { first = str(e) }
        }
        i = i + 1
    }
    database.close(db)
} catch e {
    errors = errors + 1000
    first = "OPEN: " + str(e)
}
print(who, "errors", errors, first)
'''

HELPER_DIES = PRELUDE + r'''
let db = database.open("@DIR@/h.db")
database.execute(db, "CREATE TABLE t (a INTEGER)")
print("opened")
step("kill 1")
show("after kill", fn() => database.query(db, "SELECT 1 AS a"))
database.execute(db, "INSERT INTO t VALUES (1)")
fn in_tx(tx) {
    database.execute(tx, "INSERT INTO t VALUES (2)")
    step("kill 2")
    database.execute(tx, "INSERT INTO t VALUES (3)")
}
show("kill in a transaction", fn() => database.atomic(db, in_tx))
print("rows", database.query(db, "SELECT a FROM t ORDER BY a"))
show("usable", fn() => database.execute(db, "INSERT INTO t VALUES (4)"))
print("rows again", database.query(db, "SELECT a FROM t ORDER BY a"))
database.close(db)
print("closed")
'''

OPEN_ONLY = PRELUDE + r'''
let db = database.open("@DIR@/o.db")
database.execute(db, "CREATE TABLE t (a INTEGER)")
print("opened")
step("hold")
'''

BUSY = PRELUDE + r'''import std.cli as cli
let args = cli.args()
let db = database.open("@DIR@/b.db")
database.execute(db, "CREATE TABLE IF NOT EXISTS t (a INTEGER)")
if args[0] == "hold" {
    fn body(tx) {
        database.execute(tx, "INSERT INTO t VALUES (1)")
        print("holding")
        time.sleep(int(args[1]))
    }
    database.atomic(db, body)
    print("hold done")
} else {
    let t0 = time.monotonic()
    try { database.execute(db, "INSERT INTO t VALUES (2)") } catch e { print("B ERR", e) }
    let waited = time.monotonic() - t0
    print("B waited about", int(waited / 10 + 0.5) * 10)
    print("B waits for the holder", step("holder done"))
    print("B later", database.execute(db, "INSERT INTO t VALUES (4)"), database.query(db, "SELECT count(*) AS n FROM t"))
}
'''


class SqliteCase(ClassCase):
    helpers = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.helpers = appsupport.helper_dir()  # SkipTest with the reason when the helpers cannot be built

    def setUp(self):
        super().setUp()
        self.sessions = []

    def tearDown(self):
        for s in self.sessions:
            s.kill()
        super().tearDown()

    def env(self):
        return {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(self.helpers)}

    def build(self, text, name):
        directory = self.tmp / ("dir_" + name)
        directory.mkdir(exist_ok=True)
        self.directory = directory
        source = self.snippet(text.replace("@DIR@", str(directory)), name)
        return self.build_v3(source, name)

    def start(self, binary, *args):
        from test_native_database_pool import Session as S
        s = S(binary, self.env(), args)
        self.sessions.append(s)
        return s

    def alive(self, pid):
        try:
            with open("/proc/%d/stat" % pid) as f:
                return f.read().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return False


class SqliteReliabilityTests(SqliteCase):
    def test_programs_that_open_and_write_the_same_new_file_at_once(self):
        binary = self.build(WRITER, "lite_writer")
        for round_number in range(3):
            path = self.directory / ("shared%d.db" % round_number)
            sessions = [self.start(binary, str(path), "w%d" % i, "100") for i in range(8)]
            outs = [s.finish() for s in sessions]
            for out, s in zip(outs, sessions):
                self.assertEqual(s.p.returncode, 0, out + "".join(s.err))
                self.assertRegex(out, r"^w\d errors 0 ?$", "round %d: %s" % (round_number, out))
            count = subprocess.run(["sqlite3", str(path), "select count(*) from t; pragma journal_mode;"], capture_output=True, text=True).stdout.split()
            self.assertEqual(count, ["800", "wal"], count)

    def test_a_helper_that_ended_is_replaced_and_a_lost_transaction_is_reported(self):
        binary = self.build(HELPER_DIES, "lite_helper_dies")
        s = self.start(binary)
        s.expect("opened")
        s.expect("STEP kill 1")
        helpers = s.children()
        self.assertEqual(len(helpers), 1, helpers)
        os.kill(helpers[0], 9)
        deadline = time.time() + 5
        while self.alive(helpers[0]) and time.time() < deadline:
            time.sleep(0.05)
        s.send()
        s.expect("STEP kill 2")
        helpers2 = s.children()
        self.assertEqual(len(helpers2), 1, helpers2)
        self.assertNotEqual(helpers2, helpers)
        os.kill(helpers2[0], 9)
        deadline = time.time() + 5
        while self.alive(helpers2[0]) and time.time() < deadline:
            time.sleep(0.05)
        s.send()
        out = s.finish()
        self.assertEqual(s.p.returncode, 0, out + "".join(s.err))
        self.assertIn("after kill [{a: 1}]", out)
        self.assertIn("kill in a transaction ERR", out)
        self.assertIn("std.database.execute: database error: the SQLite helper process ended during the transaction; the transaction is lost", out)
        self.assertIn("rows [{a: 1}]", out)  # the rows of the lost transaction are gone, the earlier one is there
        self.assertIn("usable 1", out)
        self.assertIn("rows again [{a: 1}, {a: 4}]", out)
        self.assertIn("closed", out)
        self.assertEqual(s.children(), [])

    def test_no_helper_is_left_behind_when_the_program_is_killed(self):
        binary = self.build(OPEN_ONLY, "lite_killed")
        s = self.start(binary)
        s.expect("STEP hold")
        helpers = s.children()
        self.assertEqual(len(helpers), 1, helpers)
        self.assertTrue(self.alive(helpers[0]))
        s.p.kill()  # this test's own child, by its pid
        s.p.wait()
        deadline = time.time() + 10
        while self.alive(helpers[0]) and time.time() < deadline:
            time.sleep(0.1)
        self.assertFalse(self.alive(helpers[0]), "the sqlite helper outlived its program")

    def test_a_writer_that_holds_the_lock_longer_than_the_busy_timeout(self):
        # since 1.1 a statement outside of a transaction is asked again for half a minute (before: SQLITE_BUSY after ten seconds): twelve seconds are waited through ...
        binary = self.build(BUSY, "lite_busy")
        holder = self.start(binary, "hold", "12")
        holder.expect("holding")
        waiter = self.start(binary, "wait")
        waiter.expect("B waited about 10")
        self.assertFalse([line for line in waiter.lines if "B ERR" in line], waiter.lines)
        for one in (holder, waiter):
            one.kill()
            one.p.wait()
        for file in self.directory.glob("b.db*"):  # the second half begins with an empty base
            file.unlink()
        # ... and who holds the lock longer than that still gives the error, with the same words
        holder = self.start(binary, "hold", "50")
        holder.expect("holding")
        waiter = self.start(binary, "wait")
        waiter.expect("B ERR")
        waiter.expect("B waited about 30")
        waiter.expect("STEP holder done")
        holder.expect("hold done")
        waiter.send()
        out = waiter.finish()
        holder_out = holder.finish()
        self.assertEqual(waiter.p.returncode, 0, out + "".join(waiter.err))
        self.assertEqual(holder.p.returncode, 0, holder_out + "".join(holder.err))
        self.assertIn("std.database.execute: database error SQLITE_BUSY: database is locked", out)
        self.assertIn("B later 1 [{n: 2}]", out)  # the holder's row and the waiter's later one; the refused insert is not there


if __name__ == "__main__":
    unittest.main()

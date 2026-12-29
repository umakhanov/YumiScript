"""Stage G, phase 7: native std.sqlite (selfhost/std/sqlite.yus over the yhp-sqlite helper and the ecosystem/sqlite client carried by the bundle).

The same program is run by the Python reference and by the native build (normal, GC stress, --no-opt): results of execute / query / transaction,
rowcounts (-1 for non-DML), argument checks and error texts must agree.  The helper is built here with gcc and libsqlite3.a (as experiments/syslib/helpers/build.sh does);
without them the tests are SKIPPED with that reason (a skip is not a pass).  Not provided natively: backup (explicit compile error), named parameters (explicit error).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_sqlite
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import syshelpers
from test_native_classes import ClassCase

ROOT = Path(__file__).resolve().parent.parent
HELPER_SOURCE = ROOT / "experiments" / "syslib" / "helpers" / "sqlite_helper.c"
BUILT = {}


def helper_dir():
    """The directory with yhp-sqlite, or (None, reason): the YumiScript program over the system sqlite3 (tests/syshelpers.py) unless YUMI_TEST_HELPERS=c
    asks for the legacy C helper (gcc + libsqlite3.a)."""
    if "dir" not in BUILT and not syshelpers.legacy():
        BUILT["dir"] = syshelpers.build_dir()
    if "dir" not in BUILT:
        out = Path(tempfile.mkdtemp(prefix="yhp_sqlite_test_"))
        problem = None
        if shutil.which("gcc") is None:
            problem = "gcc is needed to build the sqlite helper"
        elif not any((Path(d) / "libsqlite3.a").exists() for d in ["/usr/lib/x86_64-linux-gnu", *os.environ.get("LIBRARY_PATH", "").split(":")] if d):
            problem = "libsqlite3.a is not installed"
        else:
            done = subprocess.run(["gcc", "-O2", "-static", "-o", str(out / "yhp-sqlite"), str(HELPER_SOURCE), "-lsqlite3", "-lm", "-ldl", "-lpthread"],
                                  capture_output=True, text=True)
            if done.returncode:
                problem = "helper build failed: " + done.stderr[-300:]
        BUILT["dir"] = (out, problem)
    return BUILT["dir"]


PREFIX = '''import std.sqlite as db
let P = "%(path)s"
db.execute(P, "DROP TABLE IF EXISTS t")
db.execute(P, "DROP TABLE IF EXISTS u")
'''

BODY = r'''print(db.execute(P, "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, v REAL, b BLOB)"))
print(db.execute(P, "INSERT INTO t (name, v, b) VALUES (?, ?, ?)", ["x", 1.5, null]))
print(db.execute(P, "INSERT INTO t (name) VALUES (?), (?)", ["y", "z"]))
print(db.execute(P, "UPDATE t SET name = 'q' WHERE id > 1"))
print(db.execute(P, "DELETE FROM t WHERE id = 99"))
print(db.query(P, "SELECT * FROM t"))
print(db.query(P, "SELECT id FROM t WHERE id > ?", [1]))
print(db.query(P, "SELECT 1 AS a, null AS b, 'é' AS c"))
print(db.transaction(P, [["INSERT INTO t (name) VALUES (?)", ["tt"]], ["DELETE FROM t WHERE name = ?", ["tt"]]]))
for sql in ["SELECT * FROM nope", "INSERT INTO t (id) VALUES (1)", "BEGIN", "SELECT 1 AS a, 2 AS a", "ATTACH 'x.db' AS y", "CREATE TABL x", "SELECT ?", "PRAGMA user_version", "INSERT INTO t (name) VALUES ('a'); SELECT 1"] {
    try { print(db.query(P, sql)) } catch e { print("Q", e) }
    try { print(db.execute(P, sql)) } catch e { print("E", e) }
}
try { db.execute(P, "SELECT ?", [1, 2]) } catch e { print("P", e) }
try { db.execute(P, 5) } catch e { print("S", e) }
try { db.execute(P, "SELECT ?", "x") } catch e { print("L", e) }
try { db.execute(P, "SELECT ?", [{}]) } catch e { print("M", e) }
try { db.transaction(P, [["SELECT 1"]]) } catch e { print("T1", e) }
try { db.transaction(P, "x") } catch e { print("T2", e) }
try { db.transaction(P, [["INSERT INTO t (name) VALUES ('r')", []], ["bad", []]]) } catch e { print("T3", e) }
print(db.query(P, "SELECT count(*) AS n FROM t"))
for p in [5, null, [1]] {
    try { print(db.execute(p, "SELECT 1")) } catch e { print("P", e) }
}
try { print(db.execute(P, "SELECT ?", [2 ** 70])) } catch e { print("B", e) }
try { print(db.execute(P, "SELECT ?", [(1, 2)])) } catch e { print("T", e) }
try { print(db.execute(P, "SELECT ?", [fn(x) => x])) } catch e { print("F", e) }
print(db.query(P, "SELECT ? AS a, ? AS b, ? AS c, ? AS d", [0.1, float("1e300"), 3.0, true]))
print(db.query(P, "SELECT 1e-5 AS a, 123456789.123456789 AS b, -0.0 AS c, 1.0/3 AS d, 9007199254740993 AS e, 1e22 AS f, 5e-324 AS g"))
try { print(db.query(P, "SELECT t1.id, t2.id FROM t t1 JOIN t t2 WHERE 0")) } catch e { print("E", e) }
print(db.query(P, "SELECT id, name FROM t WHERE 0"))
print(db.query(P, "SELECT id AS x FROM t WHERE id = ? AND 0", [1]))
try { print(db.query(P, "SELECT name FROM t ORDER BY nonexistent_column")) } catch e { print("E2", e) }
print(db.query(P, "SELECT x'0102' AS a, 'a\\tb' || char(10) || 'c' AS b, '' AS c, 'x\\\\y' AS d"))
print(db.query(P, "select * from t where name = ? and id > ?", ["q", 1]))
print(db.execute(P, "  -- hi\\n insert into t (name) values ('k') "))
print(db.execute(P, "replace into t (id, name) values (1, 'rr')"))
print(db.execute(P, "WITH x AS (SELECT 1) INSERT INTO t (name) SELECT 'w'"))
print(db.execute(P, "SELECT 1; "))
print(db.execute(P, "SELECT 1; -- c\\n /* d */"))
print(db.execute(P, "INSERT INTO t (name) VALUES ('a;b'); "))
print(db.execute(P, ""))
print(db.query(P, ""))
print(db.query(P, "SELECT 1 /* ; x */"))
print(db.execute(P, "CREATE TABLE IF NOT EXISTS u (a); "))
print(db.execute(P, "CREATE TRIGGER tr AFTER INSERT ON u BEGIN UPDATE u SET a = 1; END"))
'''


class SqliteCase(ClassCase):
    def setUp(self):
        super().setUp()
        out, problem = helper_dir()
        if problem:
            self.skipTest(problem)
        # the programs run with an empty environment: the helper is found next to the executable
        # replace atomically: a helper still exiting from the previous test keeps the old file busy (ETXTBSY on an in-place copy)
        staged = self.tmp / ("yhp-sqlite.%d.tmp" % os.getpid())
        shutil.copy(out / "yhp-sqlite", staged)
        os.replace(staged, self.tmp / "yhp-sqlite")

    def path(self, name):
        return str(self.tmp / (name + ".db"))


class NativeSqliteTests(SqliteCase):
    def test_execute_query_transaction_match_the_reference(self):
        body = BODY
        text = PREFIX % {"path": self.path("main")} + body
        done = self.same(text, "sqlite_main")
        # the program really ran (a stale reference answer would not show these)
        self.assertIn("duplicate SQL column names; use aliases", done.stdout)
        self.assertIn("not authorized", done.stdout)

    def test_uncaught_failure_is_reported_like_the_reference(self):
        text = 'import std.sqlite as db\nlet P = "%s"\nprint(db.execute(P, "CREATE TABLE IF NOT EXISTS z (a)"))\ndb.query(P, "SELECT * FROM nope")\n' % self.path("fail")
        self.same(text, "sqlite_uncaught", status=1)

    def test_file_database_persists_between_calls_and_programs(self):
        db = self.path("persist")
        text = 'import std.sqlite as db\nlet P = "%s"\ndb.execute(P, "CREATE TABLE IF NOT EXISTS k (n INTEGER)")\ndb.execute(P, "DELETE FROM k")\nvar i = 0\nwhile i < 30 { db.execute(P, "INSERT INTO k VALUES (?)", [i]); i = i + 1 }\nprint(db.query(P, "SELECT count(*) AS c, sum(n) AS s FROM k"))\nprint(db.transaction(P, [["UPDATE k SET n = n + 1", []], ["DELETE FROM k WHERE n > ?", [20]]]))\nprint(db.query(P, "SELECT max(n) AS m FROM k"))\n' % db
        self.same(text, "sqlite_persist")

    def test_missing_helper_and_named_parameters_are_explicit_errors(self):
        # named parameters (:name) are supported like the reference since 2026-12-11 (they were refused before): the reference prints [{:n: 3}]
        text = 'import std.sqlite as db\ntry { print(db.query("%s", "SELECT :n", {"n": 3})) } catch e { print(e) }\ntry { db.execute("%s", "SELECT 1") } catch e { print(e) }\n' % (self.path("named"), self.path("named"))
        binary = self.build_v3(self.snippet(text, "sqlite_named"), "sqlite_named")
        done = self.run_with_stress(binary, None)
        self.assertEqual(done.returncode, 0)
        self.assertIn("[{:n: 3}]", done.stdout)
        self.assertNotIn("named parameters are not supported", done.stdout)
        self.assertNotIn("not found", done.stdout)
        (self.tmp / "nowhere").mkdir()
        moved = shutil.copy(binary, self.tmp / "nowhere" / "prog")
        empty = self.run_with_stress(moved, None)
        self.assertIn("std.sqlite.execute: helper yhp-sqlite not found; looked in: ", empty.stdout)
        self.assertEqual(empty.returncode, 0)

    def test_nul_bytes_in_text_parameters_are_kept(self):
        """KL-43 (round 7 K/L): text parameters used to stop at the first NUL (the helper bound them as C strings): "x\\u0000y" was stored as "x"."""
        text = 'import std.sqlite as db\nlet P = "%s"\n' % self.path("nul") + r'''db.execute(P, "DROP TABLE IF EXISTS t")
db.execute(P, "CREATE TABLE t (name TEXT)")
for v in ["x\u0000y", "\u0000", "a\u0000", "\u0000\u0000b", "plain", "t\tab\u0000n\nl"] {
    db.execute(P, "INSERT INTO t (name) VALUES (?)", [v])
}
for row in db.query(P, "SELECT name, hex(name) AS h, typeof(name) AS t FROM t ORDER BY rowid") {
    print(len(row["name"]), row["h"], row["t"])
}
print(db.query(P, "SELECT ? AS x, hex(?) AS h", ["q\u0000r", "q\u0000r"]))
print(db.query(P, "SELECT name, name || 'z' AS z, 1 AS one, -0.0 AS neg FROM t ORDER BY rowid"))
print(db.query(P, "WITH w(v) AS (SELECT name FROM t) SELECT v FROM w ORDER BY v DESC LIMIT 3"))
'''
        done = self.same(text, "sqlite_nul")
        self.assertIn("780079 text", done.stdout)

    def test_backup_matches_the_reference(self):
        """std.sqlite.backup (G.4): a logical copy by VACUUM INTO.  Same rows, same refusals and texts; PARTIAL: not page for page, and an empty source path
        says "unable to open database file" (the reference: "disk I/O error"), so that case is not in this program."""
        src, junk, d = self.path("bk_src"), str(self.tmp / "bk_junk.txt"), str(self.tmp) + "/"
        Path(junk).write_text("hello\n")
        text = """import std.sqlite as db
import std.files as files
import std.time as time
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
let S = "%(src)s"
let D = "%(dir)s"
db.execute(S, "DROP TABLE IF EXISTS t")
db.execute(S, "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, v REAL)")
db.execute(S, "INSERT INTO t (name, v) VALUES ('a', 1.5), ('\u00e9\u00e8', null), ('q''uote', 3)")
var serial = 0
fn away(name) {
    serial = serial + 1
    if files.exists(D + name) { files.rename(D + name, D + "old/" + str(serial) + "_" + str(int(time.unix() * 1000000)) + "_" + name) }
}
for n in ["c1.db", "c2.db", "c3.db", "c4.db", "c5.db", "c6.db", "c'7.db"] { away(n) }
tryit("backup", fn() => db.backup(S, D + "c1.db"))
print(db.query(D + "c1.db", "SELECT * FROM t ORDER BY id"))
tryit("again", fn() => db.backup(S, D + "c1.db"))
tryit("missing source", fn() => db.backup(D + "nope.db", D + "c2.db"))
print(files.exists(D + "c2.db"), files.exists(D + "nope.db"))
tryit("not a database", fn() => db.backup("%(junk)s", D + "c3.db"))
print(files.exists(D + "c3.db"))
tryit("source int", fn() => db.backup(5, D + "c4.db"))
tryit("destination int", fn() => db.backup(S, 5))
tryit("null", fn() => db.backup(null, null))
tryit("no directory", fn() => db.backup(S, D + "nodir/x.db"))
tryit("same file", fn() => db.backup(S, S))
tryit("quote in name", fn() => db.backup(S, D + "c'7.db"))
print(db.query(D + "c'7.db", "SELECT count(*) AS n FROM t"))
db.execute(S, "INSERT INTO t (name) VALUES ('later')")
tryit("second backup", fn() => db.backup(S, D + "c5.db"))
print(db.query(D + "c5.db", "SELECT count(*) AS n FROM t"), db.query(D + "c1.db", "SELECT count(*) AS n FROM t"))
for i in [1, 2, 3, 4, 5] {
    tryit("repeat", fn() => db.backup(S, D + "c6.db"))
    away("c6.db")
}
""" % {"src": src, "junk": junk, "dir": d}
        (self.tmp / "old").mkdir(exist_ok=True)
        done = self.same(text, "sqlite_backup")
        self.assertIn("File exists", done.stdout)
        self.assertIn("file is not a database", done.stdout)
        self.assertIn("unable to open database file", done.stdout)
        self.assertEqual(done.stdout.count("repeat null"), 5)


if __name__ == "__main__":
    unittest.main()

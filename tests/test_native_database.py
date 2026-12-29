"""Stage G, phase 9: native std.database (selfhost/std/database.yus: SQLite only, over the yhp-sqlite helper and the ecosystem/sqlite client carried by the bundle).

Two comparisons against the Python reference (yumiscript_core/db.py):
  * API: one program (open, query, execute, transaction, atomic with nesting and rollback, find / get / count / insert / update / delete with every operator, ordering,
    limit and offset, argument checks and the error texts of SQLite and of the helpers) is run by the reference and natively (normal, GC stress, --no-opt): the printed
    values and caught error texts must be the same;
  * server: tests/fixtures/schemaapp/app.yus (the reference's own fixture: std.web over std.database) is started by the reference (`yumiscript run`) and natively with the same file
    database and the same requests: status, headers and body must be equal.
Known differences (explicit, documented in database.yus): PostgreSQL is refused here (round 10 adds it in tests/test_native_database_pg.py); the rest of the reference (named parameters, blob, model, migrations, backup) is compared in tests/test_native_database_full.py.
The helper is built with gcc and libsqlite3.a (as in test_native_sqlite); without them the tests are SKIPPED with that reason (a skip is not a pass).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_database
"""
import os
import shutil
import sys
import unittest

from test_native_sqlite import SqliteCase
from test_native_backend import EMPTY_ENV
from test_native_web import ROOT, start, stop, host_diverges
from test_native_web_tier2 import exchange, JSON

PREFIX = '''import std.database as database
let P = "%(path)s"
let raw = database.open(P)
database.execute(raw, "DROP TABLE IF EXISTS t")
database.execute(raw, "DROP TABLE IF EXISTS u")
database.execute(raw, "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL, n INTEGER, f REAL, note TEXT UNIQUE)")
database.execute(raw, "CREATE TABLE u (id INTEGER PRIMARY KEY, t_id INTEGER REFERENCES t(id))")
fn show(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
'''

BODY = r'''let db = raw
show("insert", fn() => database.insert(db, "t", {"name": "a", "n": 1, "f": 1.5}))
show("insert2", fn() => database.insert(db, "t", {"name": "b", "n": 2, "note": "x"}))
show("insert3", fn() => database.insert(db, "t", {"name": "c", "n": null}))
show("insert returning null", fn() => database.insert(db, "t", {"name": "d", "n": 4}, null))
show("insert dup", fn() => database.insert(db, "t", {"name": "e", "note": "x"}))
show("insert notnull", fn() => database.insert(db, "t", {"n": 5}))
show("insert empty", fn() => database.insert(db, "t", {}))
show("insert not map", fn() => database.insert(db, "t", [1]))
show("insert bad column", fn() => database.insert(db, "t", {"na me": 1}))
show("insert bad table", fn() => database.insert(db, "t; drop", {"name": "x"}))
show("insert unknown table", fn() => database.insert(db, "nope", {"name": "x"}))
show("insert unknown column", fn() => database.insert(db, "t", {"zzz": 1}))
show("find all", fn() => database.find(db, "t"))
show("find where", fn() => database.find(db, "t", {"name": "a"}))
show("find null", fn() => database.find(db, "t", {"n": null}))
show("find ops", fn() => database.find(db, "t", {"n": database.more(1)}))
show("find two", fn() => database.find(db, "t", {"n": database.at_least(1), "name": database.is_not("b")}))
show("find like", fn() => database.find(db, "t", {"name": database.like("%a%")}))
show("find in", fn() => database.find(db, "t", {"id": database.any_of([1, 3, 99])}))
show("find not in", fn() => database.find(db, "t", {"id": database.none_of([1, 3])}))
show("find in empty", fn() => database.find(db, "t", {"id": database.any_of([])}))
show("find in not list", fn() => database.find(db, "t", {"id": database.any_of(5)}))
show("find is not null", fn() => database.find(db, "t", {"n": database.is_not(null)}))
show("find is not 1", fn() => database.find(db, "t", {"n": ["is not", 1]}))
show("find ilike", fn() => database.find(db, "t", {"name": database.ilike("A")}))
show("find bad op", fn() => database.find(db, "t", {"n": ["~", 1]}))
show("find upper op", fn() => database.find(db, "t", {"n": database.less(3)}))
show("find at most", fn() => database.find(db, "t", {"n": database.at_most(1)}))
show("find bad where", fn() => database.find(db, "t", 5))
show("find empty where", fn() => database.find(db, "t", {}))
show("find bad column", fn() => database.find(db, "t", {"a-b": 1}))
show("find order", fn() => database.find(db, "t", null, "name"))
show("find order desc", fn() => database.find(db, "t", null, "-name"))
show("find order list", fn() => database.find(db, "t", null, ["-n", "name"]))
show("find order bad", fn() => database.find(db, "t", null, 5))
show("find order bad col", fn() => database.find(db, "t", null, "x y"))
show("find order dashes", fn() => database.find(db, "t", null, "--name"))
show("find limit", fn() => database.find(db, "t", null, "id", 2))
show("find limit offset", fn() => database.find(db, "t", null, "id", 2, 1))
show("find limit zero", fn() => database.find(db, "t", null, "id", 0))
show("find limit bad", fn() => database.find(db, "t", null, "id", -1))
show("find limit big", fn() => database.find(db, "t", null, "id", 100001))
show("find limit str", fn() => database.find(db, "t", null, "id", "2"))
show("find offset only", fn() => database.find(db, "t", null, "id", null, 1))
show("find offset neg", fn() => database.find(db, "t", null, "id", 1, -1))
show("find offset falsy", fn() => database.find(db, "t", null, "id", null, null))
show("find columns", fn() => database.find(db, "t", null, "id", null, 0, ["id", "name"]))
show("find columns bad", fn() => database.find(db, "t", null, "id", null, 0, ["id", "x y"]))
show("find dotted", fn() => database.find(db, "main.t", {"t.id": 1}))
show("find unknown", fn() => database.find(db, "t", {"zzz": 1}))
show("find bad table", fn() => database.find(db, 5))
show("get", fn() => database.get(db, "t", {"id": 2}))
show("get none", fn() => database.get(db, "t", {"id": 99}))
show("get ordered", fn() => database.get(db, "t", {}))
show("count", fn() => database.count(db, "t"))
show("count where", fn() => database.count(db, "t", {"n": database.more(1)}))
show("count bad", fn() => database.count(db, "t", {"q q": 1}))
show("update", fn() => database.update(db, "t", {"n": 10}, {"name": "a"}))
show("update none", fn() => database.update(db, "t", {"n": 10}, {"name": "zz"}))
show("update no where", fn() => database.update(db, "t", {"n": 10}, {}))
show("update no where null", fn() => database.update(db, "t", {"n": 10}, null))
show("update empty values", fn() => database.update(db, "t", {}, {"id": 1}))
show("update bad col", fn() => database.update(db, "t", {"n n": 1}, {"id": 1}))
show("update unique", fn() => database.update(db, "t", {"note": "x"}, {"name": "a"}))
show("delete", fn() => database.delete(db, "t", {"name": "c"}))
show("delete no where", fn() => database.delete(db, "t", {}))
show("delete none", fn() => database.delete(db, "t", {"name": "zz"}))
show("query", fn() => database.query(db, "SELECT id, name FROM t ORDER BY id"))
show("query params", fn() => database.query(db, "SELECT id FROM t WHERE n > ? AND name <> ?", [1, "b"]))
show("query null params", fn() => database.query(db, "SELECT 1 AS a", null))
show("query literal types", fn() => database.query(db, "SELECT 1 AS i, 2.5 AS f, 'é' AS s, null AS z, x'0102' AS b, 1e22 AS big, 9007199254740993 AS bigint"))
show("query dup cols", fn() => database.query(db, "SELECT 1 AS a, 2 AS a"))
show("query bad sql", fn() => database.query(db, "SELEC 1"))
show("query no table", fn() => database.query(db, "SELECT * FROM nope"))
show("query two", fn() => database.query(db, "SELECT 1; SELECT 2"))
show("query trailing", fn() => database.query(db, "SELECT 1 AS a; "))
show("query count mismatch", fn() => database.query(db, "SELECT ?", []))
show("query too many", fn() => database.query(db, "SELECT 1", [1]))
show("query bad params", fn() => database.query(db, "SELECT ?", "x"))
show("query bad params int", fn() => database.query(db, "SELECT ?", 5))
show("query bad sql type", fn() => database.query(db, 5))
show("query param list", fn() => database.query(db, "SELECT ?", [[1]]))
show("query param map", fn() => database.query(db, "SELECT ?", [{}]))
show("query param bool", fn() => database.query(db, "SELECT ? AS a, ? AS b", [true, false]))
show("query big int", fn() => database.query(db, "SELECT ?", [2 ** 70]))
show("query empty", fn() => database.query(db, ""))
show("query non-select", fn() => database.query(db, "UPDATE t SET n = n WHERE id = 1"))
show("execute ddl", fn() => database.execute(db, "CREATE INDEX IF NOT EXISTS ti ON t (n)"))
show("execute insert", fn() => database.execute(db, "INSERT INTO t (name) VALUES (?), (?)", ["p", "q"]))
show("execute update", fn() => database.execute(db, "UPDATE t SET n = 0 WHERE name IN ('p', 'q')"))
show("execute delete none", fn() => database.execute(db, "DELETE FROM t WHERE id = -1"))
show("execute select", fn() => database.execute(db, "SELECT 1"))
show("execute replace", fn() => database.execute(db, "REPLACE INTO t (id, name) VALUES (1, 'rep')"))
show("execute with", fn() => database.execute(db, "WITH x AS (SELECT 1) INSERT INTO t (name) SELECT 'w'"))
show("execute fk", fn() => database.execute(db, "INSERT INTO u (t_id) VALUES (12345)"))
show("execute check type", fn() => database.execute(db, 7))
show("execute pragma", fn() => database.query(db, "PRAGMA foreign_keys"))
show("transaction", fn() => database.transaction(db, [["INSERT INTO t (name) VALUES (?)", ["tx1"]], ["UPDATE t SET n = 7 WHERE name = ?", ["tx1"]], ["SELECT 1", []], ["CREATE TABLE IF NOT EXISTS z (a)", []]]))
show("transaction rolls back", fn() => database.transaction(db, [["INSERT INTO t (name) VALUES ('tx2')", []], ["INSERT INTO t (name) VALUES (NULL)", []]]))
show("tx2 absent", fn() => database.count(db, "t", {"name": "tx2"}))
show("transaction shape", fn() => database.transaction(db, [["SELECT 1"]]))
show("transaction shape2", fn() => database.transaction(db, [[1, []]]))
show("transaction shape3", fn() => database.transaction(db, "x"))
show("transaction params none", fn() => database.transaction(db, [["SELECT 1", null]]))
show("transaction empty", fn() => database.transaction(db, []))
fn good(tx) {
    database.execute(tx, "INSERT INTO t (name) VALUES ('at1')")
    return database.count(tx, "t", {"name": "at1"})
}
fn bad(tx) {
    database.execute(tx, "INSERT INTO t (name) VALUES ('at2')")
    throw "boom"
}
fn nested(tx) {
    database.insert(tx, "t", {"name": "n1"})
    try {
        database.atomic(tx, fn(inner) => bad(inner))
    } catch e { print("inner failed", e) }
    database.atomic(db, fn(inner) => database.insert(inner, "t", {"name": "n2"}))
    return database.find(tx, "t", {"name": database.any_of(["n1", "n2", "at2"])}, "name")
}
fn leak(tx) { return tx }
show("atomic good", fn() => database.atomic(db, fn(tx) => good(tx)))
show("atomic present", fn() => database.count(db, "t", {"name": "at1"}))
show("atomic bad", fn() => database.atomic(db, fn(tx) => bad(tx)))
show("atomic rolled back", fn() => database.count(db, "t", {"name": "at2"}))
show("atomic nested", fn() => database.atomic(db, fn(tx) => nested(tx)))
show("atomic not callable", fn() => database.atomic(db, 5))
show("atomic not db", fn() => database.atomic(5, fn(tx) => 1))
let kept = database.atomic(db, fn(tx) => leak(tx))
show("finished tx", fn() => database.query(kept, "SELECT 1"))
show("finished tx atomic", fn() => database.atomic(kept, fn(tx) => 1))
show("sql error in atomic", fn() => database.atomic(db, fn(tx) => database.execute(tx, "INSERT INTO nope VALUES (1)")))
show("plain call in atomic joins", fn() => database.atomic(db, fn(tx) => database.execute(db, "INSERT INTO t (name) VALUES ('joined')")))
show("kind", fn() => database.kind(db))
show("kind bad", fn() => database.kind(5))
show("open bad", fn() => database.open(5))
show("open empty", fn() => database.open(""))
show("open pool", fn() => database.open(P, 0))
show("open pool big", fn() => database.open(P, 65))
show("open pool str", fn() => database.open(P, "8"))
show("open memory", fn() => database.open(":memory:"))
show("open scheme", fn() => database.open("mysql://x/y"))
show("open sqlite scheme bad", fn() => database.open("sqlite://x"))
show("query not db", fn() => database.query(5, "SELECT 1"))
show("query null db", fn() => database.query(null, "SELECT 1"))
show("second handle", fn() => database.count(database.open(P), "t"))
database.close(db)
show("closed", fn() => database.query(db, "SELECT 1"))
show("closed find", fn() => database.find(db, "t"))
show("close twice", fn() => database.close(db))
show("close junk", fn() => database.close(5))
show("reopen", fn() => database.count(database.open(P), "t", {"name": "joined"}))
'''


class DatabaseCase(SqliteCase):
    def test_api_matches_the_reference(self):
        text = PREFIX % {"path": self.path("api")} + BODY
        done = self.same(text, "database_api")
        self.assertIn("database error SQLITE_CONSTRAINT_UNIQUE: UNIQUE constraint failed: t.note", done.stdout)
        self.assertIn("database error SQLITE_CONSTRAINT_NOTNULL", done.stdout)
        self.assertGreaterEqual(done.stdout.count("\n"), 130)

    def test_uncaught_failure_is_reported_like_the_reference(self):
        text = 'import std.database as database\nlet db = database.open("%s")\nprint(database.execute(db, "CREATE TABLE IF NOT EXISTS z (a)"))\ndatabase.query(db, "SELECT * FROM nope")\n' % self.path("fail")
        self.same(text, "database_uncaught", status=1)
        self.same('import std.database as database\nlet db = database.open("%s")\ndatabase.find(db, "t", {"a b": 1})\n' % self.path("fail2"), "database_uncaught2", status=1)

    def test_postgres_url_without_a_server_is_an_explicit_error(self):
        text = ('import std.database as database\n'
                'try { database.open("postgresql://u@127.0.0.1:1/d") } catch e { print(e) }\n')
        binary = self.build_v3(self.snippet(text, "database_pg_refused"), "database_pg_refused")
        done = self.run_with_stress(binary, None)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("std.database.open:", done.stdout)

    def serve(self, binary_or_source, env, requests, native):
        command = [str(binary_or_source)] if native else [sys.executable, str(ROOT / "yumiscript.py"), "run", str(binary_or_source)]
        process, port = start(command, env)
        try:
            out = []
            for request in requests:
                answer, _ = exchange(port, *request)
                out.append(answer)
            return out
        finally:
            stop(process)

    def test_schema_app_matches_the_reference(self):
        text = (ROOT / "tests" / "fixtures" / "schemaapp" / "app.yus").read_text().replace("web.run(app, 8123)", "web.serve(app, 0)")
        source = self.snippet(text, "database_schemaapp")
        binary = self.build_v3(source, "database_schemaapp")
        form = {"Content-Type": "application/x-www-form-urlencoded"}
        requests = [("GET", "/items", {}, None), ("POST", "/items", JSON, '{"title": "first"}'), ("POST", "/items", JSON, '{"title": "é second"}'), ("GET", "/items", {}, None),
                    ("GET", "/items/1", {}, None), ("GET", "/items/2", {}, None), ("GET", "/items/99", {}, None), ("GET", "/items/0", {}, None), ("GET", "/items/x", {}, None),
                    ("POST", "/items", JSON, '{"title": ""}'), ("POST", "/items", JSON, '{"title": 5}'), ("POST", "/items", JSON, '{"other": "x"}'), ("POST", "/items", JSON, "{bad"),
                    ("POST", "/form", form, "count=3&name=bob"), ("POST", "/form", form, "count=x&name=bob"), ("GET", "/items", {"Accept": "application/json"}, None)]
        env_ref = dict(os.environ)
        env_ref["YUMI_DB"] = str(self.tmp / "schema_ref.sqlite")
        env_nat = dict(EMPTY_ENV)
        env_nat["YUMI_DB"] = str(self.tmp / "schema_nat.sqlite")
        expected = self.serve(source, env_ref, requests, False)
        actual = self.serve(binary, env_nat, requests, True)
        problems = []
        for request, want, got in zip(requests, expected, actual):
            want = (want[0], want[1], host_diverges(want[2]))
            if want != got:
                problems.append("%s\n  reference %s\n  native    %s" % (request, str(want)[:500], str(got)[:500]))
        self.assertEqual(problems, [], "\n".join(problems[:5]))
        self.assertEqual(actual[1][0], 201)
        self.assertIn("é second", actual[3][2])

    def test_database_survives_many_requests_under_gc_stress(self):
        text = (ROOT / "tests" / "fixtures" / "schemaapp" / "app.yus").read_text().replace("web.run(app, 8123)", "web.serve(app, 0)")
        binary = self.build_v3(self.snippet(text, "database_stress"), "database_stress")
        env = dict(EMPTY_ENV)
        env["YUMI_DB"] = str(self.tmp / "schema_stress.sqlite")
        env["YUMI_GC_STRESS"] = "3"
        requests = [("POST", "/items", JSON, '{"title": "t%d"}' % i) for i in range(25)] + [("GET", "/items", {}, None), ("GET", "/items/25", {}, None)]
        done = self.serve(binary, env, requests, True)
        self.assertTrue(all(d[0] == 201 for d in done[:25]))
        self.assertIn("t24", done[25][2])
        self.assertEqual(done[26][0], 200)


if __name__ == "__main__":
    unittest.main()

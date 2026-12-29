"""std.database tests: SQLite always; PostgreSQL against a REAL throw-away server
(skipped with a reason when no server binaries exist, never faked)."""
import concurrent.futures
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from yumiscript_core import db as D
from pg_server import TempPostgres, available
from test_workflow import CLI, cli

PG_SKIP = available()
MIGRATIONS = {
    "001_init.sql": "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n"
                    "INSERT INTO users (id, name) VALUES (1, 'semi;colon');",
    "001_init.down.sql": "DROP TABLE users;",
    "002_age.sql": "ALTER TABLE users ADD COLUMN age INTEGER NOT NULL DEFAULT 18;\n-- comment; with semicolon\n"
                   "CREATE INDEX users_name ON users (name);",
    "002_age.down.sql": "DROP INDEX users_name;\nALTER TABLE users DROP COLUMN age;",
}


class Cases:
    """Behaviour every backend must share. Subclasses provide self.open()."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.db = self.open()
        self.addCleanup(D.close, self.db)
        self.pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if self.db.kind == "sqlite" else "BIGSERIAL PRIMARY KEY"

    def table(self):
        D.execute(self.db, f"CREATE TABLE t (id {self.pk}, name TEXT NOT NULL UNIQUE, n INTEGER NOT NULL DEFAULT 0)")

    def migrations(self, files=None):
        folder = self.dir / "migrations"
        folder.mkdir(exist_ok=True)
        for name, text in (files or MIGRATIONS).items():
            (folder / name).write_text(text, encoding="utf-8")
        return str(folder)

    def test_sql_with_placeholders_and_injection_safety(self):
        self.table()
        evil = "x'); DROP TABLE t; --"
        D.execute(self.db, "INSERT INTO t (name, n) VALUES (?, ?)", [evil, 5])
        D.execute(self.db, "INSERT INTO t (name, n) VALUES (:name, :n)", {"name": "100% ok ?", "n": 7})
        rows = D.query(self.db, "SELECT name, n FROM t WHERE n >= ? AND name LIKE '%' ORDER BY n", [0])
        self.assertEqual([r["name"] for r in rows], [evil, "100% ok ?"])
        self.assertEqual(D.query(self.db, "SELECT name FROM t WHERE name = ?", ["100% ok ?"])[0]["name"], "100% ok ?")
        self.assertEqual(D.count(self.db, "t"), 2)
        for bad in ('t; DROP TABLE t', 't" --', "a b", "1t", ""):
            with self.assertRaises(ValueError):
                D.find(self.db, bad)
        with self.assertRaises(ValueError):
            D.find(self.db, "t", {"name; DROP": 1})
        with self.assertRaises(ValueError):
            D.find(self.db, "t", {"n": ["; DROP TABLE t; --", 1]})

    def test_builder_and_simple_orm(self):
        self.table()
        first = D.insert(self.db, "t", {"name": "a", "n": 1})
        D.insert(self.db, "t", {"name": "b", "n": 2})
        D.insert(self.db, "t", {"name": "c", "n": 3})
        self.assertEqual(D.get(self.db, "t", {"id": first})["name"], "a")
        self.assertEqual([r["name"] for r in D.find(self.db, "t", {"n": D.CONDITIONS["at_least"](2)}, order="-n")], ["c", "b"])
        self.assertEqual([r["name"] for r in D.find(self.db, "t", {"name": D.CONDITIONS["any_of"](["a", "c"])}, order="id", limit=1, offset=1)], ["c"])
        self.assertEqual(D.update(self.db, "t", {"n": 9}, {"name": "a"}), 1)
        self.assertEqual(D.delete(self.db, "t", {"name": "b"}), 1)
        with self.assertRaises(ValueError):
            D.delete(self.db, "t", {})  # a whole-table delete must be explicit SQL
        with self.assertRaises(ValueError):
            D.update(self.db, "t", {"n": 1}, None)
        note = D.model(self.db, "notes", {"title": "text", "done": "bool", "meta": "json?", "score": "float?"})
        note_id = D.save(note, {"title": "write", "done": False, "meta": {"tags": ["x"]}})
        self.assertEqual(D.load(note, note_id)["meta"], {"tags": ["x"]})
        D.save(note, {"id": note_id, "done": True})
        self.assertIs(D.load(note, note_id)["done"], True)
        self.assertEqual(len(D.all_rows(note)), 1)
        D.remove(note, note_id)
        self.assertIsNone(D.load(note, note_id))

    def test_transactions_commit_rollback_and_savepoints(self):
        self.table()
        D.atomic(self.db, lambda tx: (D.execute(tx, "INSERT INTO t (name) VALUES ('kept')"),
                                      D.execute(self.db, "INSERT INTO t (name) VALUES ('joined')")))  # plain handle joins the tx
        self.assertEqual(D.count(self.db, "t"), 2)

        def failing(tx):
            D.execute(tx, "INSERT INTO t (name) VALUES ('lost')")
            raise KeyError("boom")
        with self.assertRaises(KeyError):
            D.atomic(self.db, failing)
        self.assertEqual(D.count(self.db, "t", {"name": "lost"}), 0)

        def nested(tx):
            D.execute(tx, "INSERT INTO t (name) VALUES ('outer')")
            try:
                D.atomic(tx, lambda inner: (D.execute(inner, "INSERT INTO t (name) VALUES ('inner')"), 1 / 0))
            except ZeroDivisionError:
                pass
            return D.count(tx, "t")
        self.assertEqual(D.atomic(self.db, nested), 3)  # savepoint undid only 'inner'
        self.assertEqual(D.count(self.db, "t", {"name": "inner"}), 0)
        before = D.count(self.db, "t")
        with self.assertRaises(ValueError):  # unique violation rolls back the whole batch
            D.transaction(self.db, [["INSERT INTO t (name) VALUES (?)", ["batch"]],
                                    ["INSERT INTO t (name) VALUES (?)", ["kept"]]])
        self.assertEqual(D.count(self.db, "t"), before)
        self.assertEqual(D.transaction(self.db, [["UPDATE t SET n = n + 1", []]]), [before])

    def test_errors_do_not_leak_connection_details(self):
        self.table()
        D.execute(self.db, "INSERT INTO t (name) VALUES ('dup')")
        with self.assertRaises(ValueError) as caught:
            D.execute(self.db, "INSERT INTO t (name) VALUES (?)", ["dup"])
        message = str(caught.exception)
        self.assertIn("database error", message)
        for secret in (str(self.dir), "postgresql://", "password"):
            self.assertNotIn(secret, message)
        with self.assertRaises(ValueError):
            D.query(self.db, "SELEKT 1")

    def test_migrations_apply_verify_roll_back_and_keep_data(self):
        folder = self.migrations()
        self.assertEqual(D.migrate(self.db, folder, to=1), [1])
        D.execute(self.db, "INSERT INTO users (id, name) VALUES (2, 'second')")
        self.assertEqual(D.schema_version(self.db), 1)
        self.assertEqual(D.migrate(self.db, folder), [2])  # the app update keeps rows and adds the column
        self.assertEqual(D.query(self.db, "SELECT name, age FROM users ORDER BY id"),
                         [{"name": "semi;colon", "age": 18}, {"name": "second", "age": 18}])
        self.assertEqual(D.migrate(self.db, folder), [])  # idempotent
        self.assertEqual([m["applied"] for m in D.migration_status(self.db, folder)], [True, True])
        self.assertEqual(D.rollback(self.db, folder), [2])
        self.assertEqual(D.schema_version(self.db), 1)
        self.assertEqual(D.query(self.db, "SELECT name FROM users WHERE id = 2"), [{"name": "second"}])
        with self.assertRaises(ValueError):
            D.query(self.db, "SELECT age FROM users")
        D.migrate(self.db, folder)
        (Path(folder) / "001_init.sql").write_text("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT);", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after it was applied"):
            D.migrate(self.db, folder)

    def test_failed_migration_leaves_no_trace_and_order_is_enforced(self):
        folder = self.migrations({"001_a.sql": "CREATE TABLE a (id INTEGER PRIMARY KEY);",
                                  "002_bad.sql": "CREATE TABLE b (id INTEGER PRIMARY KEY);\nINSERT INTO nowhere VALUES (1);"})
        with self.assertRaises(ValueError):
            D.migrate(self.db, folder)
        self.assertEqual(D.schema_version(self.db), 1)  # 001 applied, 002 rolled back entirely
        self.assertEqual(D.query(self.db, "SELECT COUNT(*) AS n FROM a"), [{"n": 0}])
        with self.assertRaises(ValueError):
            D.query(self.db, "SELECT * FROM b")  # DDL from the failed migration was rolled back too
        (Path(folder) / "002_bad.sql").unlink()
        (Path(folder) / "000_late.sql").write_text("SELECT 1;", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "older than applied"):
            D.migrate(self.db, folder)

    def test_concurrent_migrators_apply_each_version_once(self):
        folder = self.migrations({"001_a.sql": "CREATE TABLE a (id INTEGER PRIMARY KEY);\nINSERT INTO a VALUES (1);"})
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _: D.migrate(self.db, folder), range(6)))
        self.assertEqual(sorted(sum(results, [])), [1])
        self.assertEqual(D.query(self.db, "SELECT COUNT(*) AS n FROM a"), [{"n": 1}])

    def test_concurrent_transactions_do_not_lose_updates(self):
        self.table()
        D.execute(self.db, "INSERT INTO t (name, n) VALUES ('c', 0)")

        def bump(_):
            def work(tx):
                value = D.query(tx, "SELECT n FROM t WHERE name = 'c'" + (" FOR UPDATE" if self.db.kind == "postgres" else ""))[0]["n"]
                D.execute(tx, "UPDATE t SET n = ? WHERE name = 'c'", [value + 1])
            D.atomic(self.db, work)
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            list(pool.map(bump, range(60)))
        self.assertEqual(D.query(self.db, "SELECT n FROM t WHERE name = 'c'")[0]["n"], 60)

    def test_backup_and_restore_round_trip(self):
        self.table()
        for name in ("a", "b", "c"):
            D.insert(self.db, "t", {"name": name})
        snapshot = self.dir / "snapshot.bak"
        D.backup(self.db, snapshot)
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)
        D.execute(self.db, "DELETE FROM t WHERE name <> 'a'")
        D.execute(self.db, "INSERT INTO t (name) VALUES ('after')")
        with self.assertRaises(ValueError):
            D.restore(self.db, snapshot)  # destructive restores must be explicit
        D.restore(self.db, snapshot, replace=True)
        names = [r["name"] for r in D.query(self.reopen(), "SELECT name FROM t ORDER BY name")]
        self.assertEqual(names, ["a", "b", "c"])
        with self.assertRaises(ValueError):
            D.backup(self.db, snapshot)  # never overwrite an existing backup


class SQLiteTests(Cases, unittest.TestCase):
    def open(self):
        return D.open_database(str(self.dir / "app.sqlite"))

    def reopen(self):
        return D.open_database(str(self.dir / "app.sqlite"))

    def test_legacy_path_api_is_unchanged(self):
        path = str(self.dir / "legacy.sqlite")
        D.transaction(path, [["CREATE TABLE x (a INTEGER)", []], ["INSERT INTO x VALUES (?)", [4]]])
        self.assertEqual(D.query(path, "SELECT a FROM x"), [{"a": 4}])
        self.assertEqual(D.execute(path, "UPDATE x SET a = 5"), 1)

    def test_restore_rejects_corrupt_backup(self):
        bad = self.dir / "bad.bak"
        bad.write_bytes(b"not a database" * 100)
        with self.assertRaises(Exception):
            D.restore(self.db, bad, replace=True)

    def test_url_forms_and_unsupported_values(self):
        self.assertEqual(D.open_database("sqlite:///" + str(self.dir / "u.sqlite")).kind, "sqlite")
        with self.assertRaises(ValueError):
            D.open_database(":memory:")
        with self.assertRaises(ValueError):
            D.open_database("mysql://x/y")


@unittest.skipIf(PG_SKIP, str(PG_SKIP))
class PostgresTests(Cases, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = TempPostgres().__enter__()
        cls.count = 0

    @classmethod
    def tearDownClass(cls):
        cls.server.__exit__(None, None, None)

    def open(self):
        type(self).count += 1
        self.url = self.server.create_database(f"t{type(self).count}")
        return D.open_database(self.url, pool=6)

    def reopen(self):
        return self.db

    def test_pool_reconnects_and_reports_server_version(self):
        self.assertRegex(D.query(self.db, "SELECT version() AS v")[0]["v"], r"^PostgreSQL \d+")      # the server of the machine, whatever its major version
        D.execute(self.db, "CREATE TABLE j (id SERIAL PRIMARY KEY, doc JSONB, at TIMESTAMPTZ DEFAULT now(), amount NUMERIC(10,2))")
        D.execute(self.db, "INSERT INTO j (doc, amount) VALUES (?::jsonb, ?)", ['{"a": [1, 2]}', "12.50"])
        row = D.query(self.db, "SELECT doc, amount, at FROM j")[0]
        self.assertEqual((row["doc"], row["amount"]), ({"a": [1, 2]}, "12.50"))
        self.assertIsInstance(row["at"], str)  # timestamps come back as ISO text
        self.assertEqual(D.query(self.db, "SELECT doc ->> 'a' AS x FROM j WHERE amount > ?", ["1"]), [{"x": '[1, 2]'}])
        self.assertEqual(D.query(self.db, "SELECT doc ?? 'a' AS has FROM j"), [{"has": True}])

    def test_bad_url_error_has_no_password(self):
        with self.assertRaises(ValueError) as caught:
            D.open_database("postgresql://user:hunter2secret@127.0.0.1:1/none", pool=1)
        self.assertNotIn("hunter2secret", str(caught.exception))


class YumiScriptProgramTests(unittest.TestCase):
    """The same API from real YumiScript source, in the AST interpreter and in the VM."""
    SOURCE = '''
import std.database as database
import std.system as sys
let db = database.open(sys.getenv("DB_FILE"))
database.migrate(db, sys.getenv("MIG_DIR"))
database.execute(db, "INSERT INTO users (name) VALUES (?)", ["yumiscript"])
fn move(tx) {
    database.execute(tx, "UPDATE users SET age = age + 1 WHERE name = ?", ["yumiscript"])
    throw "abort"
}
try { database.atomic(db, move) } catch e { print("caught " + e) }
print(database.get(db, "users", {"name": "yumiscript"})["age"])
print(database.schema_version(db))
'''

    def test_ast_and_vm_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            migrations = base / "m"
            migrations.mkdir()
            (migrations / "001_users.sql").write_text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, age INTEGER NOT NULL DEFAULT 20);",
                encoding="utf-8")
            program = base / "main.yus"
            program.write_text(self.SOURCE, encoding="utf-8")
            outputs = []
            for flags in ([], ["--vm"]):
                env = {**os.environ, "DB_FILE": str(base / f"{len(outputs)}.sqlite"), "MIG_DIR": str(migrations)}
                result = subprocess.run([*CLI, "run", *flags, str(program)], capture_output=True, text=True, env=env, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                outputs.append(result.stdout)
            self.assertEqual(outputs[0], outputs[1])
            self.assertEqual(outputs[0].split("\n")[:3], ["caught abort", "20", "1"])


if __name__ == "__main__":
    unittest.main()

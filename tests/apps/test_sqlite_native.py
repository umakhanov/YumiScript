"""Tests of ecosystem/sqlite (client of the yhp-sqlite helper) as a native ELF.

Run:  YUMI_NATIVE_VM=/path/to/rust/yumiscript python3 -m unittest discover -s tests/apps -p 'test_sqlite_native.py' -v
The helper is built with experiments/syslib/helpers/build.sh (gcc + libsqlite3.a + libc.a and go); without them these tests are SKIPPED
with the reason (a skip is not a pass).  Oracle: Python's sqlite3 module reads the database file the native program wrote."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

import appsupport as A

SCENARIO = "tests/apps/yus/sqlite_scenario.yus"


def run(elf, args, env=None, cwd=None):
    full = {"PATH": "/nonexistent"}
    full.update(env or {})
    return subprocess.run([str(elf), *args], capture_output=True, text=True, env=full, cwd=cwd, timeout=120)


RIGHTS = '''
import std.database as database
import std.sqlite as sqlite
import std.files as files
import std.web as web
let db = database.open("new.db")
database.execute(db, "PRAGMA journal_mode=WAL")
database.execute(db, "CREATE TABLE t (a)")
database.execute(db, "INSERT INTO t VALUES (1)")
sqlite.execute("batch.db", "CREATE TABLE t (a)", [])
let old = database.open("old.db")
database.execute(old, "PRAGMA journal_mode=WAL")
database.execute(old, "CREATE TABLE t (a)")
database.backup(db, "copy.db")
sqlite.backup("batch.db", "copy2.db")
let app = web.app()
web.count_visits(app, "visits.db")
for name in files.list_dir(".").sort() { if ".db" in name { print(name, files.stat(name)["mode"]) } }
try { sqlite.execute("nowhere/x.db", "CREATE TABLE t (a)", []) } catch problem { print(problem.message) }
web.keep_sessions(app, "sessions.db")
web.get(app, "/", fn(req) { web.session_set(req, "user", 5); return "in" })
web.run(app, 0)
'''


class Rights(unittest.TestCase):
    """a new database is for its owner only, whichever helper makes it; one that is there keeps its rights"""
    def test_a_new_file_is_for_its_owner(self):
        with tempfile.TemporaryDirectory(prefix="sqlite_rights_") as tmp:
            (Path(tmp) / "rights.yus").write_text(RIGHTS)
            elf = A.build(str(Path(tmp) / "rights.yus"))
            for more in ({}, {"YUMI_SQLITE": shutil.which("sqlite3")}):
                if None in more.values():
                    self.skipTest("no program sqlite3: only the library was tried")
                with self.subTest(more), tempfile.TemporaryDirectory(dir=tmp) as work:
                    (Path(work) / "old.db").touch()
                    (Path(work) / "old.db").chmod(0o644)
                    p = subprocess.Popen([str(elf)], cwd=work, stdout=subprocess.PIPE, text=True, umask=0o022, env={"PATH": "/nonexistent", "YUMI_HELPER_DIR": str(A.helper_dir()), **more})
                    try:
                        lines = [p.stdout.readline().strip()]
                        while lines[-1] and "http://" not in lines[-1]:
                            lines.append(p.stdout.readline().strip())
                        *files, wrong, address = lines
                        with urllib.request.urlopen(re.search(r"http://[\d.:]+", address)[0], timeout=20) as answer:
                            self.assertEqual(answer.read(), b"in")
                        kept = {f.name: oct(f.stat().st_mode & 0o777) for f in Path(work).glob("sessions.db*")}
                        self.assertEqual(kept, {"sessions.db": "0o600", "sessions.db-wal": "0o600", "sessions.db-shm": "0o600"})
                    finally:
                        p.kill()
                        p.wait()
                        p.stdout.close()
                    rights = {name: oct(int(mode)) for name, mode in (line.split() for line in files)}
                    self.assertLessEqual({"new.db", "new.db-wal", "new.db-shm", "batch.db", "copy.db", "copy2.db", "old.db", "old.db-wal", "visits.db"}, set(rights))
                    self.assertEqual({name: mode for name, mode in rights.items() if mode != ("0o644" if name.startswith("old.db") else "0o600")}, {})
                    self.assertRegex(wrong, "unable to open database file|the sqlite3 process ended unexpectedly")   # the library, the program


class TestSqliteClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helpers = A.helper_dir()
        cls.elf = A.build(SCENARIO)
        cls.tmp = Path(tempfile.mkdtemp(prefix="sqlite_apps_"))
        cls.db = cls.tmp / "scenario.db"
        r = run(cls.elf, [cls.db], env={"YUMI_HELPER_DIR": str(cls.helpers)})
        assert r.returncode == 0, r.stdout + r.stderr
        cls.steps = {}
        for line in r.stdout.splitlines():
            d = json.loads(line)
            cls.steps[d["step"]] = d["value"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_helper_greeting(self):
        self.assertTrue(self.steps["version"].startswith("sqlite 3."), self.steps["version"])

    def test_inserts_report_changes_and_rowids(self):
        self.assertEqual(self.steps["insert1"], {"changes": 1, "rowid": 1})
        self.assertEqual(self.steps["insert_weird"], {"changes": 1, "rowid": 2})
        self.assertEqual(self.steps["insert_bool_null"], {"changes": 1, "rowid": 3})

    def test_select_values_round_trip(self):
        rows = self.steps["select_all"]["rows"]
        self.assertEqual(self.steps["select_all"]["columns"], ["id", "name", "qty", "price", "note"])
        self.assertEqual(rows[0], [1, "apple", 3, 1.5, None])
        self.assertEqual(rows[1], [2, "tab\there\nnew\\slash\r é中😀", 7, 2.25, [0, 255, 16, 10, 9]])
        self.assertEqual(rows[2], [3, "flags", 1, None, None])
        self.assertEqual(rows[3][1], "x'); drop table items; --")

    def test_helpers_of_the_api(self):
        self.assertEqual(self.steps["select_maps"], [{"id": 1, "name": "apple"}, {"id": 2, "name": "tab\there\nnew\\slash\r é中😀"}])
        self.assertEqual(self.steps["select_one"], {"n": 4, "total": 11})
        self.assertIsNone(self.steps["select_none"])
        self.assertEqual(self.steps["update"]["changes"], 3)
        self.assertEqual(self.steps["empty_text"]["rows"], [[""]])
        self.assertEqual(self.steps["many_params"], {"s": 15})

    def test_errors_are_thrown_with_codes_and_session_survives(self):
        self.assertEqual(self.steps["unique"]["code"], 2067)
        self.assertIn("UNIQUE constraint failed: items.name", self.steps["unique"]["error"])
        self.assertEqual(self.steps["notnull"]["code"], 1299)
        self.assertEqual(self.steps["no_table"]["code"], 1)
        self.assertIn("no such table: nosuch", self.steps["no_table"]["error"])
        self.assertEqual(self.steps["syntax"]["code"], 1)
        self.assertEqual(self.steps["bad_param"]["code"], 0)
        self.assertIn("unsupported parameter type", self.steps["bad_param"]["error"])
        self.assertEqual(self.steps["still_alive"], {"n": 4})

    def test_transactions(self):
        self.assertEqual(self.steps["after_rollback"], {"n": 0})
        self.assertEqual(self.steps["after_commit"], {"n": 1})
        self.assertEqual(self.steps["tx_unique"]["code"], 2067)
        self.assertEqual(self.steps["tx_rows"], [{"name": "tx1"}, {"name": "tx2"}])

    def test_bulk_and_numbers(self):
        self.assertEqual(self.steps["bulk"], {"n": 1000, "s": 499500})
        self.assertEqual(self.steps["big_rows"], 4 + 1 + 2 + 1000)
        cols = self.steps["floats"]["rows"][0]
        self.assertEqual(cols[:2], [0.1, 1.0 / 3])
        self.assertEqual(cols[3], 1e20)
        self.assertEqual(cols[4:], [9223372036854775807, -9223372036854775807])

    def test_close_exits_helper_cleanly(self):
        self.assertEqual(self.steps["close"], 0)

    def test_python_sqlite_reads_the_file_as_oracle(self):
        con = sqlite3.connect(self.db)
        try:
            self.assertEqual(con.execute("pragma integrity_check").fetchone()[0], "ok")
            self.assertEqual(con.execute("select count(*) from items").fetchone()[0], 4 + 1 + 2 + 1000)
            name, qty, price, note = con.execute("select name, qty, price, note from items where id = 2").fetchone()
            self.assertEqual(name, "tab\there\nnew\\slash\r é中😀")
            self.assertEqual((qty, price, note), (8, 2.25, bytes([0, 255, 16, 10, 9])))
            self.assertEqual(con.execute("select count(*) from items where name = 'rolled back'").fetchone()[0], 0)
            self.assertEqual(con.execute("select name from items where id = 4").fetchone()[0], "x'); drop table items; --")
            self.assertEqual(con.execute("select typeof(qty), typeof(price) from items where id = 3").fetchone(), ("integer", "null"))
        finally:
            con.close()

    def test_data_written_by_python_is_read_by_native(self):
        path = self.tmp / "py.db"
        con = sqlite3.connect(path)
        con.execute("create table items (id integer primary key, name text not null, qty integer, price real, note blob)")
        con.execute("insert into items (name, qty, price, note) values ('from python \u00e9 \u4e2d', 5, 0.5, x'00ff')")
        con.execute("insert into items (name) values ('o''neil; drop')")
        con.commit()
        con.close()
        reader = A.build("tests/apps/yus/sqlite_reader.yus")
        r = run(reader, [path, "select name, qty, price, note from items where name = ?", "from python \u00e9 \u4e2d"], env={"YUMI_HELPER_DIR": str(self.helpers)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout), {"columns": ["name", "qty", "price", "note"], "rows": [["from python \u00e9 \u4e2d", 5, 0.5, [0, 255]]]})
        r = run(reader, [path, "select name from items where qty is null"], env={"YUMI_HELPER_DIR": str(self.helpers)})
        self.assertEqual(json.loads(r.stdout)["rows"], [["o'neil; drop"]])

    def test_persistence_across_runs(self):
        path = self.tmp / "twice.db"
        r1 = run(self.elf, [path], env={"YUMI_HELPER_DIR": str(self.helpers)})
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        con = sqlite3.connect(path)
        try:
            self.assertEqual(con.execute("select count(*) from items").fetchone()[0], 1007)
        finally:
            con.close()


class TestHelperDiscovery(unittest.TestCase):
    """PROPOSAL of docs/stages/h.md: $YUMI_HELPER_DIR, then the directory of the executable, then ./helpers."""

    @classmethod
    def setUpClass(cls):
        cls.helpers = A.helper_dir()
        cls.elf = A.build(SCENARIO)
        cls.tmp = Path(tempfile.mkdtemp(prefix="sqlite_disc_"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def fresh(self, name):
        d = self.tmp / name
        d.mkdir()
        return d

    def test_env_var_wins(self):
        d = self.fresh("env")
        r = run(self.elf, [d / "a.db"], env={"YUMI_HELPER_DIR": str(self.helpers)}, cwd=d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_next_to_the_executable(self):
        d = self.fresh("exe")
        shutil.copy(self.elf, d / "prog")
        shutil.copy(self.helpers / "yhp-sqlite", d / "yhp-sqlite")
        other = self.fresh("exe_cwd")
        r = subprocess.run([str(d / "prog"), str(other / "a.db")], capture_output=True, text=True, cwd=other, env={"PATH": "/nonexistent"}, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_helpers_subdirectory_of_cwd(self):
        d = self.fresh("cwd")
        (d / "helpers").mkdir()
        shutil.copy(self.helpers / "yhp-sqlite", d / "helpers" / "yhp-sqlite")
        shutil.copy(self.elf, self.tmp / "prog_cwd")
        r = subprocess.run([str(self.tmp / "prog_cwd"), str(d / "a.db")], capture_output=True, text=True, cwd=d, env={"PATH": "/nonexistent"}, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_env_var_beats_executable_directory(self):
        d = self.fresh("prio")
        shutil.copy(self.elf, d / "prog")
        (d / "yhp-sqlite").write_text("#!/bin/sh\necho broken\n")
        os.chmod(d / "yhp-sqlite", 0o755)
        r = subprocess.run([str(d / "prog"), str(d / "a.db")], capture_output=True, text=True, cwd=d, env={"PATH": "/nonexistent", "YUMI_HELPER_DIR": str(self.helpers)}, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([str(d / "prog"), str(d / "b.db")], capture_output=True, text=True, cwd=d, env={"PATH": "/nonexistent"}, timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unexpected greeting", r.stdout + r.stderr)

    def test_missing_helper_is_a_clear_error(self):
        d = self.fresh("none")
        shutil.copy(self.elf, d / "prog")
        r = subprocess.run([str(d / "prog"), str(d / "a.db")], capture_output=True, text=True, cwd=d, env={"PATH": "/nonexistent"}, timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("helper yhp-sqlite not found", r.stdout + r.stderr)
        self.assertIn("YUMI_HELPER_DIR", r.stdout + r.stderr)

    def test_bad_database_path_is_a_sqlite_error_not_a_hang(self):
        d = self.fresh("badpath")
        r = run(self.elf, ["/nonexistent_dir/x/a.db"], env={"YUMI_HELPER_DIR": str(self.helpers)}, cwd=d)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sqlite error", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

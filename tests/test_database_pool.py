"""The SQLite connection pool of std.database: it must be invisible apart from speed.
Per-connection state may not leak between calls, durability and WAL mode stay, a restore replaces the file for
connections that are already open, a forked child never touches the parent's connections, and threads can share a handle."""
import concurrent.futures
import contextlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest

from yumiscript_core import db as D

ROOT = Path(__file__).resolve().parents[1]


class PoolCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.path = self.dir / "pool.sqlite"
        self.db = D.open_database(str(self.path))
        self.addCleanup(D.close, self.db)
        D.execute(self.db, "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")

    def test_connections_are_reused_and_wal_stays_on_disk(self):
        for index in range(30):
            D.insert(self.db, "t", {"name": f"n{index}"})
        self.assertEqual(len(self.db.idle), 1, "sequential calls share one connection")
        self.assertTrue(Path(str(self.path) + "-wal").exists(), "the WAL file lives while a connection is open")
        self.assertEqual(D.count(self.db, "t"), 30)
        with contextlib.closing(sqlite3.connect(self.path)) as other:
            self.assertEqual(other.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(other.execute("select count(*) from t").fetchone()[0], 30)

    def test_commits_are_synced(self):
        D.insert(self.db, "t", {"name": "x"})
        conn = self.db.checkout()
        try:
            self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 2, "FULL: every commit is synced")
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        finally:
            self.db.release(conn)

    def test_a_committed_row_survives_a_killed_process(self):
        script = textwrap.dedent(f"""
            import os, sys
            sys.path.insert(0, {str(ROOT)!r})
            from yumiscript_core import db as D
            db = D.open_database({str(self.dir / 'kill.sqlite')!r})
            D.execute(db, "CREATE TABLE k (id INTEGER PRIMARY KEY, v TEXT)")
            for i in range(20):
                D.insert(db, "k", {{"v": str(i)}})
            print("committed", flush=True)
            os.kill(os.getpid(), 9)
        """)
        done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)
        self.assertIn("committed", done.stdout)
        with contextlib.closing(sqlite3.connect(self.dir / "kill.sqlite")) as conn:
            self.assertEqual(conn.execute("select count(*) from k").fetchone()[0], 20)

    def test_state_does_not_leak_between_calls(self):
        D.execute(self.db, "CREATE TEMP TABLE scratch (x INTEGER)")
        with self.assertRaises(Exception):
            D.query(self.db, "SELECT * FROM scratch")  # the temp table died with its connection
        D.execute(self.db, "PRAGMA foreign_keys=OFF")
        conn = self.db.checkout()
        try:
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        finally:
            self.db.release(conn)
        other = self.dir / "other.sqlite"
        sqlite3.connect(other).close()
        D.execute(self.db, f"ATTACH DATABASE '{other}' AS extra")
        with self.assertRaises(Exception):
            D.query(self.db, "SELECT * FROM extra.sqlite_master")

    def test_a_failed_transaction_leaves_nothing_open(self):
        with self.assertRaises(Exception):
            D.atomic(self.db, lambda tx: (D.insert(tx, "t", {"name": "a"}), 1 / 0))
        self.assertEqual(D.count(self.db, "t"), 0)
        D.insert(self.db, "t", {"name": "b"})
        self.assertEqual(D.count(self.db, "t"), 1)
        for conn in self.db.idle:
            self.assertFalse(conn.in_transaction)

    def test_a_constraint_error_does_not_poison_the_pool(self):
        D.execute(self.db, "CREATE UNIQUE INDEX t_name ON t (name)")
        D.insert(self.db, "t", {"name": "same"})
        with self.assertRaises(Exception):
            D.insert(self.db, "t", {"name": "same"})
        self.assertEqual(D.insert(self.db, "t", {"name": "other"}) > 0, True)
        self.assertEqual(D.count(self.db, "t"), 2)

    def test_threads_share_one_handle(self):
        def work(worker):
            for index in range(25):
                D.insert(self.db, "t", {"name": f"{worker}-{index}"})
                D.get(self.db, "t", {"name": f"{worker}-{index}"})
            return worker
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            self.assertEqual(sorted(pool.map(work, range(8))), list(range(8)))
        self.assertEqual(D.count(self.db, "t"), 200)
        self.assertLessEqual(len(self.db.idle), D.SQLiteDB.MAX_IDLE)

    def test_restore_replaces_the_file_under_open_connections(self):
        D.insert(self.db, "t", {"name": "before"})
        backup = self.dir / "backup.sqlite"
        D.backup(self.db, str(backup))
        D.insert(self.db, "t", {"name": "after"})
        self.assertEqual(D.count(self.db, "t"), 2)
        D.restore(self.db, str(backup), replace=True)
        self.assertEqual([r["name"] for r in D.find(self.db, "t")], ["before"])

    def test_close_closes_idle_connections_and_blocks_further_use(self):
        D.insert(self.db, "t", {"name": "x"})
        self.assertTrue(self.db.idle)
        D.close(self.db)
        self.assertEqual(self.db.idle, [])
        with self.assertRaises(Exception):
            D.insert(self.db, "t", {"name": "y"})

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_a_forked_child_uses_its_own_connections(self):
        D.insert(self.db, "t", {"name": "parent"})
        parent_conn = self.db.idle[0]
        read, write = os.pipe()
        pid = os.fork()
        if pid == 0:  # child: must open its own connection, never touch the inherited one
            try:
                D.insert(self.db, "t", {"name": "child"})
                fresh = self.db.idle and self.db.idle[0] is not parent_conn
                os.write(write, b"ok" if fresh and parent_conn in self.db.graveyard else b"shared")
            except BaseException as exc:  # noqa: BLE001
                os.write(write, repr(exc).encode())
            finally:
                os._exit(0)
        os.close(write)
        report = os.read(read, 200)
        os.waitpid(pid, 0)
        self.assertEqual(report, b"ok")
        self.assertEqual(sorted(r["name"] for r in D.find(self.db, "t")), ["child", "parent"])


if __name__ == "__main__":
    unittest.main()

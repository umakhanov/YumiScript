"""ecosystem/postgres/postgres_async.yus: PostgreSQL on the poll loop (stream job of ecosystem/http + protocol state machine), against a throw-away PostgreSQL server
(tests/pg_server.py TempPostgres, localhost only).  Oracle: psycopg.  The server under test (tests/apps/yus/pg_async_server.yus) is ONE native ELF that answers HTTP on the same loop.
SKIPPED with the reason when PostgreSQL 16 binaries, psycopg or the postgres OS user are missing.
Run: python3 -m unittest discover -s tests/apps -p test_postgres_async.py -v"""
import http.client
import json
import os
import threading
import time
import unittest
from pathlib import Path

import appsupport as A
from test_postgres_native import PgCase

SRC = "tests/apps/yus/pg_async_server.yus"


class Svc:
    """The native server plus a tiny JSON client."""

    def __init__(self, elf, pg_port, user="postgres", password="", db="appdb", conns=1, qt=30000, wait_ready=True):
        self.server = A.Server(elf, [pg_port, user, password, db, conns, qt])
        self.port = self.server.port
        self.ready = False
        self.lines = []
        self.pump = threading.Thread(target=self._pump, daemon=True)
        self._ready = threading.Event()
        self.pump.start()
        if wait_ready:
            assert self._ready.wait(30), self.lines

    def _pump(self):
        try:
            for line in self.server.proc.stdout:
                self.lines.append(line.rstrip("\n"))
                if line.strip() == "READY":
                    self._ready.set()
        except ValueError:
            pass

    def call(self, method, path, body=None, timeout=60):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path, body=json.dumps(body).encode() if body is not None else None)
            r = c.getresponse()
            data = r.read()
            return r.status, (json.loads(data) if data[:1] in b"{[" else data.decode())
        finally:
            c.close()

    def q(self, sql, params=None, **kw):
        body = {"sql": sql, "params": params or []}
        body.update(kw)
        st, d = self.call("POST", "/query", body)
        return d

    def status(self):
        return self.call("GET", "/status")[1]

    def close(self):
        self.server.close()


class AsyncCase(PgCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.async_elf = A.build(SRC)
        with cls.psycopg.connect(cls.pg.url("appdb"), autocommit=True) as c:
            c.execute("create table if not exists items (id int primary key, name text not null)")

    def svc(self, **kw):
        s = Svc(self.async_elf, self.pg.port, **kw)
        self.addCleanup(s.close)
        return s


class TestAsyncPostgres(AsyncCase):
    def wait_closed(self, s, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            st = s.status()
            if st["closed"]:
                return st
            time.sleep(0.05)
        self.fail("no pg_closed: %r" % s.lines[-5:])

    def test_all_authentication_methods(self):
        for user, pw in (("postgres", ""), ("trust_user", "x"), ("clear_user", "clear-secret"), ("md5_user", "md5-secret"), ("scram_user", "scram-secret"), ("scram_unicode", "päss wörd")):
            s = self.svc(user=user, password=pw)
            d = s.q("select current_user::text as u, 6 * 7 as n")
            self.assertTrue(d["ok"], (user, d))
            self.assertEqual(d["results"][0]["rows"], [[user, 42]], user)
            s.close()

    def test_wrong_password_and_unknown_database_end_in_pg_closed(self):
        for user, pw, db, code in (("scram_user", "wrong", "appdb", "28P01"), ("md5_user", "wrong", "appdb", "28P01"), ("clear_user", "wrong", "appdb", "28P01"), ("postgres", "", "no_such_db", "3D000"), ("reject_user", "x", "appdb", "28000")):
            s = self.svc(user=user, password=pw, db=db, wait_ready=False)
            st = self.wait_closed(s)
            self.assertIn(code, st["closed"][0], (user, st))
            self.assertEqual(st["alive"], 0)
            st, d = s.call("POST", "/query", {"sql": "select 1", "params": []})
            self.assertEqual(st, 503)
            s.close()

    def test_connection_refused_is_an_event_and_the_loop_keeps_serving(self):
        s = Svc(self.async_elf, 1, wait_ready=False)
        self.addCleanup(s.close)
        st = self.wait_closed(s)
        self.assertIn("Connection refused", st["closed"][0])
        self.assertEqual(s.call("GET", "/ok")[1], "ok")

    def test_types_parameters_and_nulls(self):
        s = self.svc()
        d = s.q("select $1::int as i, $2::bool as b, $3::float8 as f, $4::text as t, $5::bytea as y, null::int as n, $6::numeric as num",
                [-7, True, 1.5, "héllo ✓", [0, 1, 255], "12345678901234567890.5"])
        self.assertTrue(d["ok"], d)
        r = d["results"][0]
        self.assertEqual(r["columns"], ["i", "b", "f", "t", "y", "n", "num"])
        self.assertEqual(r["rows"], [[-7, True, 1.5, "héllo ✓", [0, 1, 255], None, "12345678901234567890.5"]])
        self.assertEqual(r["tag"], "SELECT 1")

    def test_errors_keep_the_connection_usable_and_transaction_status_is_reported(self):
        s = self.svc()
        bad = s.q("selec 1")
        self.assertEqual((bad["ok"], bad["code"]), (False, "42601"))
        self.assertTrue(s.q("select 1")["ok"])
        s.q("delete from items")
        self.assertTrue(s.q("insert into items values ($1, $2)", [1, "a"])["ok"])
        dup = s.q("insert into items values ($1, $2)", [1, "b"])
        self.assertEqual((dup["ok"], dup["code"]), (False, "23505"))
        self.assertIn("duplicate key", dup["error"])
        self.assertEqual(s.q("begin", simple=True)["status"], "T")
        self.assertEqual(s.q("select 1/0", simple=True)["code"], "22012")
        self.assertEqual(s.q("select 1", simple=True)["code"], "25P02")          # a failed transaction refuses commands
        self.assertEqual(s.q("rollback", simple=True)["status"], "I")
        d = s.q("select count(*) from items")
        self.assertEqual(d["results"][0]["rows"], [[1]])
        self.assertEqual(s.status()["closed"], [])

    def test_simple_protocol_runs_several_statements(self):
        s = self.svc()
        d = s.q("delete from items; insert into items values (10, 'x'), (11, 'y'); select id, name from items order by id", simple=True)
        self.assertTrue(d["ok"], d)
        self.assertEqual(d["results"][0]["tag"][:6], "DELETE")
        self.assertEqual(d["results"][-1]["rows"], [[10, "x"], [11, "y"]])
        self.assertEqual(len(d["results"]), 3)
        self.assertEqual(d["results"][1]["tag"], "INSERT 0 2")
        with self.psycopg.connect(self.pg.url("appdb")) as c:
            self.assertEqual(c.execute("select count(*) from items").fetchone()[0], 2)

    def test_a_slow_query_does_not_stall_other_clients(self):
        s = self.svc()
        res = {}
        th = threading.Thread(target=lambda: res.setdefault("r", (time.time(), s.q("select pg_sleep(1.2), 7 as seven"), time.time())))
        t0 = time.time()
        th.start()
        time.sleep(0.2)
        lat = []
        for _ in range(20):
            t = time.time()
            self.assertEqual(s.call("GET", "/ok")[1], "ok")
            lat.append(time.time() - t)
        th.join()
        self.assertLess(max(lat), 0.15, lat)
        self.assertEqual(res["r"][1]["results"][0]["rows"], [["", 7]])
        self.assertGreater(res["r"][2] - t0, 1.1)

    def test_requests_on_one_connection_are_answered_in_order_and_correctly(self):
        s = self.svc()
        out = {}

        def one(i):
            out[i] = s.q("select $1::int * 2 as v, pg_sleep(0.02)", [i])
        ts = [threading.Thread(target=one, args=(i,)) for i in range(25)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        for i in range(25):
            self.assertEqual(out[i]["results"][0]["rows"][0][0], i * 2, i)
        self.assertEqual(s.status()["pending"], [0])

    def test_several_connections_run_in_parallel(self):
        s = self.svc(conns=3)
        self.assertEqual(s.status()["alive"], 3)
        t0 = time.time()
        ts = [threading.Thread(target=lambda: s.q("select pg_sleep(0.6)")) for _ in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        took = time.time() - t0
        self.assertLess(took, 1.4, "three 0.6 s queries on three connections: %.2f s" % took)
        self.assertGreater(took, 0.55)

    def test_query_timeout_closes_the_connection_and_fails_the_request(self):
        s = self.svc()
        t0 = time.time()
        d = s.q("select pg_sleep(5)", timeout_ms=300)
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(d["ok"], False)
        self.assertIn("timed out", d["error"])
        st = self.wait_closed(s)
        self.assertEqual(st["alive"], 0)
        self.assertEqual(s.call("POST", "/query", {"sql": "select 1", "params": []})[0], 503)
        s.call("POST", "/reconnect")
        time.sleep(0.5)
        self.assertTrue(s.q("select 1")["ok"])
        # the backend of the abandoned query is gone on the server too (no leak of busy sessions)
        with self.psycopg.connect(self.pg.url("appdb"), autocommit=True) as c:
            end = time.time() + 10
            while time.time() < end:
                n = c.execute("select count(*) from pg_stat_activity where datname = 'appdb' and query like 'select pg_sleep(5)%' and state = 'active'").fetchone()[0]
                if n == 0:
                    break
                time.sleep(0.2)
            self.assertEqual(n, 0)

    def test_queued_requests_fail_when_the_connection_dies(self):
        s = self.svc()
        pid = s.q("select pg_backend_pid() as pid")["results"][0]["rows"][0][0]
        out = {}
        ts = [threading.Thread(target=lambda i=i: out.setdefault(i, s.q("select pg_sleep(3)"))) for i in range(3)]
        for t in ts:
            t.start()
        time.sleep(0.4)
        with self.psycopg.connect(self.pg.url("appdb"), autocommit=True) as c:
            c.execute("select pg_terminate_backend(%s)", (pid,))
        for t in ts:
            t.join()
        self.assertEqual([out[i]["ok"] for i in range(3)], [False] * 3)
        self.assertTrue(any("57P01" in out[i]["error"] or "terminating" in out[i]["error"] for i in range(3)), out)
        self.wait_closed(s)
        self.assertEqual(s.call("GET", "/ok")[1], "ok")
        s.call("POST", "/reconnect")
        time.sleep(0.5)
        self.assertEqual(s.q("select 1")["results"][0]["rows"], [[1]])

    def test_large_results_and_big_parameters(self):
        s = self.svc()
        d = s.q("select g, 'row ' || g from generate_series(1, 20000) g")
        rows = d["results"][0]["rows"]
        self.assertEqual((len(rows), rows[0], rows[-1]), (20000, [1, "row 1"], [20000, "row 20000"]))
        big = "x" * 300000
        d = s.q("select length($1::text) as n", [big])
        self.assertEqual(d["results"][0]["rows"], [[300000]])

    def test_close_sends_terminate_and_leaks_nothing(self):
        s = self.svc(conns=2)
        pid = s.server.proc.pid
        base = len(os.listdir("/proc/%d/fd" % pid))
        for _ in range(10):
            s.call("POST", "/drop")
            s.call("POST", "/reconnect")
            time.sleep(0.15)
        self.assertEqual(s.status()["alive"], 2)
        self.assertTrue(s.q("select 1")["ok"])
        self.assertLessEqual(len(os.listdir("/proc/%d/fd" % pid)), base + 1)
        s.call("POST", "/drop")
        with self.psycopg.connect(self.pg.url("appdb"), autocommit=True) as c:
            end = time.time() + 10
            while time.time() < end:
                n = c.execute("select count(*) from pg_stat_activity where datname = 'appdb' and pid <> pg_backend_pid() and backend_type = 'client backend'").fetchone()[0]
                if n == 0:
                    break
                time.sleep(0.2)
            self.assertEqual(n, 0)

    def test_the_loop_serves_many_http_clients_while_queries_run(self):
        s = self.svc(conns=2)
        results = []

        def client(i):
            if i % 3 == 0:
                d = s.q("select $1::int + 1000 as v", [i])
                results.append(d["results"][0]["rows"][0][0] == i + 1000)
            else:
                results.append(s.call("GET", "/ok")[1] == "ok")
        ts = [threading.Thread(target=client, args=(i,)) for i in range(60)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(results.count(True), 60)


if __name__ == "__main__":
    unittest.main()

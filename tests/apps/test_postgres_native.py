"""Tests of ecosystem/postgres (PostgreSQL protocol 3.0 client in YumiScript, a native ELF) against a throw-away PostgreSQL server (tests/pg_server.py TempPostgres,
localhost only).  Oracle: psycopg reads the data back; authentication methods are configured in pg_hba.conf per role.
SKIPPED with the reason when PostgreSQL 16 binaries, psycopg or the postgres OS user are missing (pg_server.available()).  Run:
  python3 -m unittest discover -s tests/apps -p test_postgres_native.py -v"""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

import appsupport as A

sys.path.append(str(A.ROOT / "tests"))      # append: tests/test_templates.py must not shadow tests/apps/test_templates.py
import pg_server  # noqa: E402

TOOL = "tests/apps/yus/pg_scenario.yus"
HBA = """local all all trust
host all postgres 127.0.0.1/32 trust
host all scram_user 127.0.0.1/32 scram-sha-256
host all md5_user 127.0.0.1/32 md5
host all clear_user 127.0.0.1/32 password
host all trust_user 127.0.0.1/32 trust
host all reject_user 127.0.0.1/32 reject
"""


def run_tool(elf, port, user, password, db, mode, timeout=120):
    return subprocess.run([str(elf), str(port), user, password, db, mode], capture_output=True, text=True, timeout=timeout, env={"PATH": "/usr/bin:/bin"})


class PgCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reason = pg_server.available()
        if reason:
            raise unittest.SkipTest("PostgreSQL not available: " + reason)
        cls.elf = A.build(TOOL)
        cls.pg = pg_server.TempPostgres().__enter__()
        import psycopg
        cls.psycopg = psycopg
        with psycopg.connect(cls.pg.url(), autocommit=True) as c:
            c.execute("set password_encryption = 'scram-sha-256'")
            c.execute("create role scram_user login password 'scram-secret'")
            c.execute("create role scram_unicode login password 'päss wörd'")
            c.execute("create role clear_user login password 'clear-secret'")
            c.execute("set password_encryption = 'md5'")
            c.execute("create role md5_user login password 'md5-secret'")
            c.execute("create role trust_user login")
            c.execute("create role reject_user login")
            c.execute("create database appdb owner postgres")
            for r in ("scram_user", "scram_unicode", "clear_user", "md5_user", "trust_user"):
                c.execute('grant all on database appdb to "%s"' % r)
        hba = Path(cls.pg.tmp) / "data" / "pg_hba.conf"
        hba.write_text(HBA + "host all scram_unicode 127.0.0.1/32 scram-sha-256\n")
        if os.geteuid() == 0:
            import pwd
            os.chown(hba, pwd.getpwnam(pg_server.os_user()).pw_uid, pwd.getpwnam(pg_server.os_user()).pw_gid)
        cls.pg.run("pg_ctl", "-D", str(Path(cls.pg.tmp) / "data"), "reload")
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.pg.__exit__(None, None, None)


class TestAuth(PgCase):
    def ping(self, user, password, db="appdb"):
        return run_tool(self.elf, self.pg.port, user, password, db, "ping")

    def test_trust(self):
        r = self.ping("postgres", "")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"^OK \d+\.\d+", r.stdout)  # any PostgreSQL major version: the server on the dev machine is 18.6
        self.assertIn("[[42]]", r.stdout)
        self.assertEqual(self.ping("trust_user", "ignored").returncode, 0)

    def test_cleartext_password(self):
        self.assertEqual(self.ping("clear_user", "clear-secret").returncode, 0)
        r = self.ping("clear_user", "wrong")
        self.assertEqual(r.returncode, 1)
        self.assertIn("28P01", r.stdout)

    def test_md5(self):
        r = self.ping("md5_user", "md5-secret")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.ping("md5_user", "nope")
        self.assertEqual(r.returncode, 1)
        self.assertIn("28P01", r.stdout)

    def test_scram_sha_256(self):
        t0 = time.time()
        r = self.ping("scram_user", "scram-secret")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertLess(time.time() - t0, 60)
        r = self.ping("scram_user", "wrong-secret")
        self.assertEqual(r.returncode, 1)
        self.assertIn("28P01", r.stdout)
        self.assertIn("password authentication failed", r.stdout)

    def test_scram_with_a_non_ascii_password(self):
        # SASLprep leaves these characters alone (precomposed letters, an ASCII space), so raw UTF-8 is what the server expects
        r = self.ping("scram_unicode", "päss wörd")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_rejected_and_unknown_users_and_databases(self):
        r = self.ping("reject_user", "x")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERROR postgres error 28000", r.stdout)
        r = self.ping("nobody", "x")
        self.assertEqual(r.returncode, 1)
        r = self.ping("postgres", "", db="no_such_db")
        self.assertEqual(r.returncode, 1)
        self.assertIn("3D000", r.stdout)

    def test_connection_refused_is_an_error_not_a_hang(self):
        r = run_tool(self.elf, 1, "postgres", "", "appdb", "ping", timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Connection refused", r.stdout)


class TestProtocol(PgCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        r = run_tool(cls.elf, cls.pg.port, "postgres", "", "appdb", "scenario")
        assert r.returncode == 0, r.stdout + r.stderr
        cls.steps = {}
        for line in r.stdout.splitlines():
            d = json.loads(line)
            cls.steps[d["step"]] = d["value"]

    def test_connection_parameters(self):
        self.assertEqual(self.steps["params"], {"encoding": "UTF8", "client": "UTF8"})

    def test_simple_protocol_with_several_statements(self):
        r = self.steps["simple_multi"]
        self.assertEqual([x["tag"] for x in r], ["CREATE TABLE", "INSERT 0 2", "SELECT 2"])
        self.assertEqual(r[2]["columns"], ["id", "name"])
        self.assertEqual(r[2]["rows"], [[1, "one"], [2, "two"]])
        self.assertEqual(self.steps["empty_query"], [])

    def test_exec_and_typed_results(self):
        self.assertEqual(self.steps["exec"], {"tag": "INSERT 0 1", "affected": 1})
        r = self.steps["typed"]
        self.assertEqual(r["columns"], ["id", "name", "price", "ok", "data", "big", "n", "j"])
        self.assertEqual(r["tag"], "SELECT 2")
        row3, row4 = r["rows"]
        self.assertEqual(row3[:4], [3, "tab\there\nnew\\slash 'quote' \"dq\" é中\U0001F600", 0.1, True])
        self.assertEqual(row3[4], [0, 255, 16, 10])
        self.assertEqual(row3[5], 9223372036854775807)
        self.assertEqual(row3[6], "12345678901234567890.123456789")            # numeric stays text
        self.assertEqual(json.loads(row3[7]), {"a": [1, 2, {"b": None}]})        # jsonb arrives as text
        self.assertEqual(row4, [4, None, None, None, None, None, None, None])

    def test_helpers(self):
        self.assertEqual(self.steps["maps"], [{"id": 1, "name": "one"}, {"id": 2, "name": "two"}])
        self.assertIsNone(self.steps["one_none"])
        self.assertEqual(self.steps["one"], {"n": 4, "m": 4})
        self.assertEqual(self.steps["update"], {"tag": "UPDATE 2", "affected": 2})
        self.assertEqual(self.steps["delete_none"], {"tag": "DELETE 0", "affected": 0})
        self.assertEqual(self.steps["empty_select"], {"columns": ["id"], "rows": [], "tag": "SELECT 0"})
        self.assertEqual(self.steps["no_columns_ddl"], {"tag": "CREATE INDEX", "affected": 0})
        self.assertEqual(self.steps["text_param_in_int_context"]["rows"], [[42]])
        self.assertEqual(self.steps["injection"]["rows"], [[0]])

    def test_errors_carry_sqlstate_and_leave_the_connection_usable(self):
        for step, code in (("unique", "23505"), ("syntax", "42601"), ("no_table", "42P01"), ("div0", "22012"), ("multi_error", "22012"), ("bad_cast", "22P02")):
            self.assertEqual(self.steps[step]["code"], code, (step, self.steps[step]))
        self.assertIn("duplicate key value violates unique constraint", self.steps["unique"]["error"])
        self.assertEqual(self.steps["bad_param"]["code"], "")
        self.assertIn("unsupported parameter type", self.steps["bad_param"]["error"])
        self.assertEqual(self.steps["after_errors"], {"n": 4})

    def test_transactions_and_status(self):
        self.assertEqual(self.steps["status_in_tx"], "T")
        self.assertEqual(self.steps["after_rollback"], {"n": 0})
        self.assertEqual(self.steps["after_commit"], {"n": 1})
        self.assertEqual(self.steps["tx_error"]["code"], "23505")
        self.assertEqual(self.steps["status_failed_tx"], "E")
        self.assertEqual(self.steps["in_failed_tx"]["code"], "25P02")         # current transaction is aborted
        self.assertEqual(self.steps["status_idle"], "I")

    def test_bulk_large_and_many_parameters(self):
        self.assertEqual(self.steps["bulk"], {"n": 300, "s": sum(1000 + i for i in range(300))})
        self.assertEqual(self.steps["series"], [3000, 3000, 100, "SELECT 3000"])
        self.assertEqual(self.steps["big_param"], 200000)
        self.assertEqual(self.steps["many_params"], {"s": 5050})
        r = self.steps["floats_bools"]["rows"][0]
        self.assertEqual(r, [1.5, True, True, False, None, 2147483647, -32768])

    def test_close(self):
        self.assertIsNone(self.steps["close"])

    def test_psycopg_reads_what_the_native_client_wrote(self):
        with self.psycopg.connect(self.pg.url("appdb")) as c:
            rows = c.execute("select id, name, price, ok, data, big, n::text, j::text from t where id in (3, 4) order by id").fetchall()
            self.assertEqual(rows[0][:4], (3, "tab\there\nnew\\slash 'quote' \"dq\" é中\U0001F600", 0.1, True))
            self.assertEqual(bytes(rows[0][4]), bytes([0, 255, 16, 10]))
            self.assertEqual(rows[0][5], 9223372036854775807)
            self.assertEqual(rows[0][6], "12345678901234567890.123456789")
            self.assertEqual(rows[1], (4, None, None, None, None, None, None, None))
            self.assertEqual(c.execute("select count(*) from t where id = 100").fetchone()[0], 0)      # rolled back
            self.assertEqual(c.execute("select count(*) from t where id >= 1000").fetchone()[0], 300)
            self.assertEqual(c.execute("select name from t where id = 101").fetchone()[0], "committed")


class TestHostileServer(unittest.TestCase):
    """A fake server that violates the protocol: the client must fail with an error, never hang or crash."""

    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(TOOL)

    def serve_once(self, payload, read_first=True):
        import socket
        import threading
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(1)
        port = ls.getsockname()[1]

        def run():
            c, _ = ls.accept()
            if read_first:
                c.recv(4096)
            try:
                c.sendall(payload)
                time.sleep(0.3)
            except OSError:
                pass
            c.close()
            ls.close()

        th = threading.Thread(target=run, daemon=True)
        th.start()
        r = run_tool(self.elf, port, "u", "p", "d", "ping", timeout=60)
        th.join(5)
        return r

    def test_garbage_and_truncations(self):
        for name, payload in (("garbage", b"\xff" * 64), ("short length", b"R\x00\x00\x00\x02"), ("closed inside", b"R\x00\x00\x00\x08\x00\x00"),
                              ("huge length", b"R\x7f\xff\xff\xff"), ("unknown auth", b"R\x00\x00\x00\x08\x00\x00\x00\x63"), ("nothing", b"")):
            r = self.serve_once(payload)
            self.assertEqual(r.returncode, 1, (name, r.stdout, r.stderr))
            self.assertIn("ERROR postgres", r.stdout, name)

    def test_scram_with_a_wrong_server_signature_is_refused(self):
        import base64
        import socket
        import threading
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(1)
        port = ls.getsockname()[1]

        def msg(t, body):
            return t + (len(body) + 4).to_bytes(4, "big") + body

        def run():
            c, _ = ls.accept()
            c.recv(4096)
            c.sendall(msg(b"R", (10).to_bytes(4, "big") + b"SCRAM-SHA-256\0\0"))
            data = c.recv(4096)                                  # SASLInitialResponse
            cnonce = data.split(b"r=")[1][:24].decode()
            server_first = "r=%sSERVERNONCE,s=%s,i=4096" % (cnonce, base64.b64encode(b"saltsaltsalt").decode())
            c.sendall(msg(b"R", (11).to_bytes(4, "big") + server_first.encode()))
            c.recv(4096)                                          # client final
            c.sendall(msg(b"R", (12).to_bytes(4, "big") + b"v=" + base64.b64encode(b"x" * 32)))
            c.sendall(msg(b"R", (0).to_bytes(4, "big")) + msg(b"Z", b"I"))
            time.sleep(0.5)
            c.close()
            ls.close()

        th = threading.Thread(target=run, daemon=True)
        th.start()
        r = run_tool(self.elf, port, "u", "p", "d", "ping", timeout=120)
        th.join(5)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SCRAM signature is wrong", r.stdout)

    def test_scram_server_nonce_must_extend_the_client_nonce(self):
        import base64
        import socket
        import threading
        ls = socket.socket()
        ls.bind(("127.0.0.1", 0))
        ls.listen(1)
        port = ls.getsockname()[1]

        def msg(t, body):
            return t + (len(body) + 4).to_bytes(4, "big") + body

        def run():
            c, _ = ls.accept()
            c.recv(4096)
            c.sendall(msg(b"R", (10).to_bytes(4, "big") + b"SCRAM-SHA-256\0\0"))
            c.recv(4096)
            c.sendall(msg(b"R", (11).to_bytes(4, "big") + ("r=totally-other-nonce,s=%s,i=4096" % base64.b64encode(b"saltsaltsalt").decode()).encode()))
            time.sleep(0.5)
            c.close()
            ls.close()

        th = threading.Thread(target=run, daemon=True)
        th.start()
        r = run_tool(self.elf, port, "u", "p", "d", "ping", timeout=60)
        th.join(5)
        self.assertEqual(r.returncode, 1)
        self.assertIn("nonce", r.stdout)


if __name__ == "__main__":
    unittest.main()

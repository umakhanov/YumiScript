"""Outbound calls on the event loop (http.fetch, yhp-tls and yhp-sqlite helper processes driven by net.poll): a slow upstream or database must not stall anybody.
Driven through tests/apps/yus/async_gateway.yus (native ELF); Python plays the clients, the upstream servers (slow, hanging, truncating, garbage, HTTPS) and the SQLite oracle.
Helper-based tests SKIP with a reason without gcc/go (A.helper_dir).  Everything on 127.0.0.1.
Run: python3 -m unittest discover -s tests/apps -p test_async_outbound.py -v"""
import http.client
import http.server
import json
import os
import shutil
import signal
import socket
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

import appsupport as A

GATEWAY = "tests/apps/yus/async_gateway.yus"


class Upstream:
    """A threading HTTP server with misbehaving endpoints."""

    def __init__(self, tls=None):
        outer = self
        self.hits = 0

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.hits += 1
                u = urllib.parse.urlparse(self.path)
                q = urllib.parse.parse_qs(u.query)
                if u.path == "/slow":
                    time.sleep(int(q["ms"][0]) / 1000)
                    self.send_text(b"slow done")
                elif u.path == "/ok":
                    self.send_text(b"upstream ok")
                elif u.path == "/big":
                    n = int(q["n"][0])
                    self.send_text((b"abcdefghij" * (n // 10 + 1))[:n])
                elif u.path == "/chunked":
                    self.send_response(200)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    for i in range(50):
                        piece = (b"chunk%d;" % i)
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                    self.wfile.write(b"0\r\n\r\n")
                elif u.path == "/hang":
                    time.sleep(30)
                elif u.path == "/truncated":
                    self.send_response(200)
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b"only a part")
                    self.close_connection = True
                elif u.path == "/garbage":
                    self.wfile.write(b"this is not http\r\n\r\n")
                    self.close_connection = True
                elif u.path == "/noclen":
                    self.send_response(200)
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(b"until the end")
                    self.close_connection = True
                else:
                    self.send_text(b"nf", 404)

            def send_text(self, data, code=200):
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        class S(http.server.ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 128

        self.httpd = S(("127.0.0.1", 0), H)
        if tls:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(*tls)
            self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def url(self, path, scheme="http", host="127.0.0.1"):
        return "%s://%s:%d%s" % (scheme, host, self.port, path)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def get(port, path, timeout=60):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request("GET", path)
        r = c.getresponse()
        data = r.read()
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data.decode()
    finally:
        c.close()


def q(**kw):
    return urllib.parse.urlencode(kw)


class Base(unittest.TestCase):
    helpers = None

    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(GATEWAY)

    def gateway(self, *args, env=None):
        srv = A.Server(self.elf, [0, *args], env=env)
        self.addCleanup(srv.close)
        return srv

    def upstream(self, **kw):
        up = Upstream(**kw)
        self.addCleanup(up.close)
        return up


class TestFetch(Base):
    def test_basic_and_error_statuses(self):
        up = self.upstream()
        gw = self.gateway()
        self.assertEqual(get(gw.port, "/proxy?" + q(u=up.url("/ok"))), (200, {"status": 200, "body": "upstream ok", "len": 11}))
        st, d = get(gw.port, "/proxy?" + q(u=up.url("/missing")))
        self.assertEqual((st, d["status"], d["body"]), (200, 404, "nf"))

    def test_a_slow_upstream_does_not_stall_other_clients(self):
        up = self.upstream()
        gw = self.gateway()
        out = {}
        th = threading.Thread(target=lambda: out.update(r=get(gw.port, "/proxy?" + q(u=up.url("/slow?ms=2500")))))
        th.start()
        time.sleep(0.3)
        t0 = time.time()
        for _ in range(30):
            self.assertEqual(get(gw.port, "/ok")[1], "ok")
        self.assertLess(time.time() - t0, 1.5)
        th.join(30)
        self.assertEqual(out["r"][1]["body"], "slow done")

    def test_sixty_concurrent_outbound_calls(self):
        up = self.upstream()
        gw = self.gateway()
        results = []
        lock = threading.Lock()

        def worker(i):
            st, d = get(gw.port, "/proxy?" + q(u=up.url("/slow?ms=400")))
            with lock:
                results.append((st, d["body"]))

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(60)]
        t0 = time.time()
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        elapsed = time.time() - t0
        self.assertEqual(results, [(200, "slow done")] * 60)
        self.assertLess(elapsed, 6)             # 60 x 0.4 s one after another would be 24 s
        self.assertEqual(get(gw.port, "/jobs")[1]["jobs"], 0)

    def test_timeouts(self):
        up = self.upstream()
        gw = self.gateway()
        t0 = time.time()
        st, d = get(gw.port, "/proxy?" + q(u=up.url("/hang"), t=700))
        self.assertEqual(st, 502)
        self.assertIn("timed out", d["error"])
        self.assertLess(time.time() - t0, 3)
        st, d = get(gw.port, "/proxy?" + q(u=up.url("/slow?ms=3000"), t=500))
        self.assertEqual(st, 502)
        self.assertEqual(get(gw.port, "/jobs")[1]["jobs"], 0)

    def test_failures_are_reported_not_fatal(self):
        up = self.upstream()
        gw = self.gateway()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        dead = s.getsockname()[1]
        s.close()
        st, d = get(gw.port, "/proxy?" + q(u="http://127.0.0.1:%d/x" % dead))
        self.assertEqual(st, 502)
        self.assertIn("onnect", d["error"])
        for path, needle in (("/truncated", "closed inside the body"), ("/garbage", "bad"),):
            st, d = get(gw.port, "/proxy?" + q(u=up.url(path)))
            self.assertEqual(st, 502, path)
            self.assertIn(needle, d["error"], path)
        st, d = get(gw.port, "/proxy?" + q(u="ftp://x/y"))
        self.assertEqual(st, 500)
        self.assertEqual(get(gw.port, "/ok")[1], "ok")

    def test_bodies_chunked_big_and_until_close(self):
        up = self.upstream()
        gw = self.gateway()
        st, d = get(gw.port, "/proxy?" + q(u=up.url("/chunked")))
        self.assertEqual(d["body"], "".join("chunk%d;" % i for i in range(50)))
        st, d = get(gw.port, "/proxy?" + q(u=up.url("/big?n=3000000")))
        self.assertEqual((st, d["len"]), (200, 3000000))
        st, d = get(gw.port, "/proxy?" + q(u=up.url("/noclen")))
        self.assertEqual(d["body"], "until the end")

    def test_no_descriptor_leak(self):
        up = self.upstream()
        gw = self.gateway()
        base = len(os.listdir("/proc/%d/fd" % gw.proc.pid))
        for _ in range(30):
            get(gw.port, "/proxy?" + q(u=up.url("/ok")))
        get(gw.port, "/proxy?" + q(u=up.url("/hang"), t=300))
        time.sleep(0.5)
        self.assertLessEqual(len(os.listdir("/proc/%d/fd" % gw.proc.pid)), base + 1)


class TestTls(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.helpers = A.helper_dir()
        if not shutil.which("openssl"):
            raise unittest.SkipTest("openssl not found")
        cls.tmp = Path(tempfile.mkdtemp(prefix="async_tls_"))
        r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(cls.tmp / "k.pem"), "-out", str(cls.tmp / "c.pem"), "-days", "2",
                            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], capture_output=True, text=True)
        if r.returncode != 0:
            raise unittest.SkipTest("openssl could not make a certificate: " + r.stderr[-300:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def tls_gateway(self):
        return self.gateway(self.helpers / "yhp-tls", self.tmp / "c.pem")

    def test_https_through_the_helper_without_blocking(self):
        up = self.upstream(tls=(str(self.tmp / "c.pem"), str(self.tmp / "k.pem")))
        gw = self.tls_gateway()
        out = {}
        th = threading.Thread(target=lambda: out.update(r=get(gw.port, "/tls?" + q(u=up.url("/slow?ms=1500", "https", "localhost")))))
        th.start()
        time.sleep(0.3)
        t0 = time.time()
        for _ in range(20):
            self.assertEqual(get(gw.port, "/ok")[1], "ok")
        self.assertLess(time.time() - t0, 1.5)
        th.join(30)
        self.assertEqual((out["r"][0], out["r"][1]["body"]), (200, "slow done"))

    def test_many_concurrent_https_calls_and_big_body(self):
        up = self.upstream(tls=(str(self.tmp / "c.pem"), str(self.tmp / "k.pem")))
        gw = self.tls_gateway()
        results = []
        lock = threading.Lock()

        def worker():
            r = get(gw.port, "/tls?" + q(u=up.url("/slow?ms=300", "https", "localhost")))
            with lock:
                results.append(r[1]["body"])

        ts = [threading.Thread(target=worker) for _ in range(30)]
        t0 = time.time()
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        self.assertEqual(results, ["slow done"] * 30)
        self.assertLess(time.time() - t0, 8)
        st, d = get(gw.port, "/tls?" + q(u=up.url("/big?n=2000000", "https", "localhost")))
        self.assertEqual((st, d["len"]), (200, 2000000))

    def test_untrusted_certificate_timeout_and_helper_crash(self):
        up = self.upstream(tls=(str(self.tmp / "c.pem"), str(self.tmp / "k.pem")))
        gw = self.gateway(self.helpers / "yhp-tls", "/nonexistent-ca.pem")
        st, d = get(gw.port, "/tls?" + q(u=up.url("/ok", "https", "localhost")))
        self.assertEqual(st, 502)
        gw = self.tls_gateway()
        st, d = get(gw.port, "/tls?" + q(u=up.url("/hang", "https", "localhost"), t=800))
        self.assertEqual(st, 502)
        self.assertIn("timed out", d["error"])
        # the helper dies in the middle of a call
        out = {}
        th = threading.Thread(target=lambda: out.update(r=get(gw.port, "/tls?" + q(u=up.url("/slow?ms=3000", "https", "localhost"), t=20000))))
        th.start()
        time.sleep(1.0)
        kids = subprocess.run(["pgrep", "-P", str(gw.proc.pid)], capture_output=True, text=True).stdout.split()
        self.assertEqual(len(kids), 1, kids)
        os.kill(int(kids[0]), signal.SIGKILL)
        th.join(30)
        self.assertEqual(out["r"][0], 502, out)
        self.assertEqual(get(gw.port, "/ok")[1], "ok")
        self.assertEqual(get(gw.port, "/jobs")[1]["jobs"], 0)


class TestSqlite(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.helpers = A.helper_dir()

    def start(self):
        gw = self.gateway(env={"YUMI_HELPER_DIR": str(self.helpers)})
        tmp = Path(tempfile.mkdtemp(prefix="async_sq_"))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        path = tmp / "t.db"
        self.assertEqual(get(gw.port, "/sq/open?" + q(path=str(path)))[0], 200)
        return gw, path

    def sql(self, gw, verb, sql, *ps):
        qs = q(sql=sql) + "".join("&p=" + urllib.parse.quote(p) for p in ps)
        return get(gw.port, "/sq/%s?%s" % (verb, qs))

    def test_roundtrip_with_python_as_oracle(self):
        gw, path = self.start()
        self.assertEqual(self.sql(gw, "script", "create table t (id integer primary key, name text, v real); create unique index t_name on t (name)")[0], 200)
        st, d = self.sql(gw, "exec", "insert into t (name, v) values (?, ?)", "alpha \u00e9\u4e2d", "2.5")
        self.assertEqual((st, d["changes"]), (200, 1))
        st, d = self.sql(gw, "query", "select id, name, v from t where name = ?", "alpha \u00e9\u4e2d")
        self.assertEqual(d["rows"], [[1, "alpha \u00e9\u4e2d", 2.5]])          # the text parameter "2.5" was stored in a REAL column: column affinity converts it
        st, d = self.sql(gw, "query", "select typeof(v), v from t")
        self.assertEqual(d["rows"], [["real", 2.5]])
        st, d = self.sql(gw, "exec", "insert into t (name) values (?)", "alpha \u00e9\u4e2d")
        self.assertEqual((st, d["code"]), (500, 2067))                          # SQLITE_CONSTRAINT_UNIQUE, the extended code
        self.assertIn("UNIQUE", d["error"])
        st, d = self.sql(gw, "query", "selekt 1")
        self.assertEqual(st, 500)
        self.assertEqual(self.sql(gw, "query", "select count(*) from t")[1]["rows"], [[1]])      # the db survived the errors
        get(gw.port, "/sq/close")
        time.sleep(0.5)
        c = sqlite3.connect(str(path))
        self.assertEqual(c.execute("select name, v from t").fetchall(), [("alpha \u00e9\u4e2d", 2.5)])
        c.close()

    def test_a_slow_statement_does_not_stall_the_loop(self):
        gw, path = self.start()
        out = {}
        t0 = time.time()
        th = threading.Thread(target=lambda: out.update(r=get(gw.port, "/sq/slow"), took=None))
        th.start()
        time.sleep(0.2)
        t1 = time.time()
        for _ in range(40):
            self.assertEqual(get(gw.port, "/ok")[1], "ok")
        fast = time.time() - t1
        th.join(60)
        slow = time.time() - t0
        self.assertEqual(out["r"][1]["rows"], [[4000000]])
        self.assertGreater(slow, 0.3, "the statement was too quick to prove anything")
        self.assertLess(fast, slow)            # the 40 requests were answered while the statement still ran
        self.assertLess(fast, 3)

    def test_concurrent_writers_are_serialised_by_the_helper(self):
        gw, path = self.start()
        self.sql(gw, "script", "create table n (id integer primary key, who text)")
        errors = []

        def worker(i):
            for k in range(10):
                st, d = self.sql(gw, "exec", "insert into n (who) values (?)", "w%d-%d" % (i, k))
                if st != 200:
                    errors.append((i, k, d))

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(120)
        self.assertEqual(errors, [])
        self.assertEqual(self.sql(gw, "query", "select count(*), count(distinct who) from n")[1]["rows"], [[200, 200]])

    def test_helper_crash_fails_pending_requests_and_the_server_lives(self):
        gw, path = self.start()
        out = {}
        th = threading.Thread(target=lambda: out.update(r=get(gw.port, "/sq/slow")))
        th.start()
        time.sleep(0.4)
        kids = subprocess.run(["pgrep", "-P", str(gw.proc.pid)], capture_output=True, text=True).stdout.split()
        self.assertEqual(len(kids), 1)
        os.kill(int(kids[0]), signal.SIGKILL)
        th.join(30)
        self.assertEqual(out["r"][0], 500)
        self.assertIn("ended", out["r"][1]["error"])
        st, d = self.sql(gw, "query", "select 1")
        self.assertEqual(st, 500)               # the db is dead; reopening is the application's decision
        self.assertEqual(get(gw.port, "/ok")[1], "ok")
        self.assertEqual(get(gw.port, "/jobs")[1]["jobs"], 0)

    def test_statement_timeout_kills_the_helper(self):
        gw = self.gateway(env={"YUMI_HELPER_DIR": str(self.helpers)})
        # the gateway opens with an 8 s timeout; a statement of that length is too slow for a test, so open a second helper with a tiny timeout through a fresh gateway state
        tmp = Path(tempfile.mkdtemp(prefix="async_sq_"))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        self.assertEqual(get(gw.port, "/sq/open?" + q(path=str(tmp / "t.db")))[0], 200)
        t0 = time.time()
        st, d = get(gw.port, "/sq/query?" + q(sql="with recursive c(x) as (select 1 union all select x + 1 from c) select count(*) from c"), timeout=60)
        self.assertEqual(st, 500)
        self.assertIn("timed out", d["error"])
        self.assertLess(time.time() - t0, 15)
        self.assertEqual(get(gw.port, "/jobs")[1]["jobs"], 0)
        self.assertEqual(get(gw.port, "/ok")[1], "ok")


if __name__ == "__main__":
    unittest.main()

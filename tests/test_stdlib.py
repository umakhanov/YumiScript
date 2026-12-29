"""One case per module plus host integration and decoder regressions."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yumiscript_core.stdlib import MODULES, get_module


class ValueTests(unittest.TestCase):
    def test_math(self):
        m = get_module("math")
        self.assertEqual(m["sqrt"](9), 3)
        self.assertEqual(m["gcd"](15, 20), 5)
        self.assertTrue(3 < m["pi"] < 4)

    def test_string(self):
        s = get_module("string")
        self.assertEqual(s["join"]("-", s["split"](s["trim"](" а б "))), "а-б")

    def test_collections(self):
        c = get_module("collections")
        self.assertEqual(c["unique"]([2, 1, 2]), [2, 1])
        self.assertEqual(c["get"]({}, "absent", 1), 1)
        self.assertEqual(c["items"]({"a": 2}), [["a", 2]])

    def test_json(self):
        j = get_module("json")
        obj = {"группа": [1, True, None, "✓"]}
        self.assertEqual(j["parse"](j["encode"](obj)), obj)
        for text in ("NaN", "1e999", "[" * 1000 + "0" + "]" * 1000):
            with self.assertRaises(ValueError):
                j["parse"](text)
        with self.assertRaises(ValueError):
            j["encode"]({1: "not a JSON key"})

    def test_csv(self):
        c = get_module("csv")
        rows = [["a", "x,y"], ['"q"', "x\ny"]]
        self.assertEqual(c["parse"](c["encode"](rows)), rows)

    def test_xml(self):
        read = get_module("xml")["parse"]
        tag = read('<a x="y"><b>значение</b>!</a>')
        self.assertEqual((tag["attributes"], tag["children"][0]["tail"]), ({"x": "y"}, "!"))
        for bad in ['<broken>', '<!DOCTYPE x><x/>', '<a>' * 129 + '</a>' * 129]:
            with self.assertRaises(ValueError):
                read(bad)

    def test_time(self):
        t = get_module("time")
        start = t["monotonic"]()
        t["sleep"](0)
        self.assertGreaterEqual(t["monotonic"](), start)
        self.assertGreater(t["unix"](), 0)

    def test_datetime(self):
        d = get_module("datetime")
        self.assertEqual(d["timestamp"](d["utc"](1.5)), 1.5)
        self.assertEqual(d["timestamp"]("1970-01-01T01:00:00+01:00"), 0)
        with self.assertRaises(ValueError):
            d["timestamp"]("2020-01-01")

    def test_random(self):
        r = get_module("random")
        self.assertEqual(r["choice"]([9]), 9)
        self.assertEqual(r["integer"](7, 7), 7)
        self.assertTrue(0 <= r["real"]() < 1)

    def test_regex(self):
        r = get_module("regex")
        self.assertEqual(r["find"](r"([0-9])+", "a12b"), ["12"])
        self.assertEqual(r["replace"]("[0-9]", "_", "a1b"), "a_b")
        with self.assertRaisesRegex(ValueError, "std.regex.matches"):
            r["matches"]("[", "")

    def test_network(self):
        n = get_module("network")
        self.assertTrue(n["contains"]("127.0.0.0/8", "127.0.0.1"))
        self.assertEqual(n["ip"]("2001:0db8::1"), "2001:db8::1")

    def test_crypto(self):
        c = get_module("crypto")
        self.assertEqual(c["sha256"]("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(c["hmac_sha256"]("Jefe", "what do ya want for nothing?"),
                         "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")
        self.assertTrue(c["equal"]("два", "два"))
        self.assertFalse(c["equal"]("ab", "cd"))
        self.assertEqual(len(bytes.fromhex(c["token_hex"](15))), 15)

    def test_encoding(self):
        e = get_module("encoding")
        xs = e["utf8"]("☀")
        self.assertEqual(e["text"](e["unbase64"](e["base64"](xs))), "☀")
        for value in (8, [256], [True], [-1]):
            with self.assertRaises(ValueError):
                e["base64"](value)

    def test_compression(self):
        c = get_module("compression")
        xs = list(b"hello world" * 30)
        self.assertEqual(c["gunzip"](c["gzip"](xs)), xs)
        with self.assertRaises(ValueError):
            c["gunzip"]([1, 2])

    def test_statistics(self):
        m = get_module("statistics")
        values = [1, 3, 5]
        self.assertEqual([m[k](values) for k in ["mean", "median", "variance", "stdev"]], [3, 3, 4, 2])

    def test_validation(self):
        v = get_module("validation")
        self.assertTrue(v["identifier"]("имя"))
        self.assertFalse(v["identifier"]("1x"))
        self.assertFalse(v["in_range"](8, 1, 5))
        self.assertTrue(v["matches"]("[a-z]+", "age"))

    def test_cli(self):
        c = get_module("cli")["parse"]
        self.assertEqual(c(["test", "--quiet", "--x=a=b", "--", "--x"]),
                         {"arguments": ["test", "--x"], "options": {"quiet": True, "x": "a=b"}})
        with self.assertRaises(ValueError):
            c(["--x", "--x"])

    def test_errors(self):
        e = get_module("errors")
        self.assertEqual(e["make"]("E1", "oops"), {"code": "E1", "message": "oops"})
        with self.assertRaisesRegex(ValueError, "oops"):
            e["fail"]("oops")

    def test_testing(self):
        t = get_module("testing")
        t["require"](True)
        t["equal"](3, 3)
        with self.assertRaises(ValueError):
            t["equal"]("a", "b")

    def test_registry(self):
        self.assertEqual(len(MODULES), 33)  # 0.4.5: + std.decimal
        with self.assertRaises(KeyError):
            get_module("os")


class HostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def test_path(self):
        p = get_module("path")
        joined = p["join"]("foo", "a.yus")
        self.assertEqual([p["name"](joined), p["suffix"](joined), p["parent"](joined)],
                         ["a.yus", ".yus", "foo"])

    def test_files(self):
        f = get_module("files")
        sub = self.base / "sub"
        f["mkdir"](sub)
        for s in ("first", "замена"):
            f["write_text"](sub / "f", s)
            self.assertEqual(f["read_text"](sub / "f"), s)
        self.assertEqual(f["list"](sub), ["f"])

    def test_config(self):
        config = get_module("config")
        path = self.base / "app.ini"
        path.write_text("[app]\nName=100%\n", encoding="utf-8")
        self.assertEqual(config["load"](path), {"app": {"Name": "100%"}})

    def test_sqlite(self):
        db = get_module("sqlite")
        path = self.base / "demo.sqlite"
        db["execute"](path, "create table items (name text)")
        db["execute"](path, "insert into items values (?)", ["Алжанбек"])
        self.assertEqual(db["query"](path, "select name from items"), [{"name": "Алжанбек"}])
        with self.assertRaises(ValueError):
            db["query"](path, "delete from items")

    def test_database(self):
        api = get_module("database")
        path = self.base / "base.sqlite"
        api["transaction"](path, [["create table t(v)", []], ["insert into t values(3)", []]])
        for bad_statement in ("select * from missing", "commit"):
            with self.assertRaises(ValueError):
                api["transaction"](path, [["delete from t", []], [bad_statement, []]])
            self.assertEqual(api["query"](path, "select v from t"), [{"v": 3}])

    def test_system(self):
        s = get_module("system")
        self.assertTrue(s["platform"]())
        self.assertEqual(s["getenv"]("YUMI_ABSENT_STDLIB_TEST_VAR", "fallback"), "fallback")

    def test_process(self):
        run = get_module("process")["run"]
        result = run([sys.executable, "-c", "print('done')"])
        self.assertEqual((result["code"], result["stdout"].strip()), (0, "done"))
        with self.assertRaises(ValueError):
            run("echo test")
        with self.assertRaisesRegex(ValueError, "TimeoutExpired"):
            run([sys.executable, "-c", "import time; time.sleep(3)"], 0.05)

    def test_logging(self):
        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            get_module("logging")["write"]("info", "a\nb")
        self.assertEqual(log.getvalue(), '{"level":"info","message":"a\\nb"}\n')

    def test_io(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            get_module("io")["write"]("a")
            get_module("io")["write_line"]("b")
        self.assertEqual(output.getvalue(), "ab\n")

    def test_threading(self):
        work = threading.Barrier(2)
        def task(n):
            work.wait(timeout=3)
            return n * 2
        self.assertEqual(get_module("threading")["map"](task, [1, 2], 2), [2, 4])

    def test_async(self):
        barrier = threading.Barrier(2)
        def f():
            barrier.wait(timeout=3)
            return "finished"
        self.assertEqual(get_module("async")["gather"]([f, f]), ["finished", "finished"])

    def test_http(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                self.send_response(201)
                self.end_headers()
                self.wfile.write(self.rfile.read(int(self.headers["Content-Length"])))
            def do_GET(self):
                self.send_response(307)
                self.send_header("Location", "/next")
                self.end_headers()
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/"
                r = get_module("http")["request"]
                response = r("POST", url, "ёж", {"Content-Type": "text/plain"})
                self.assertEqual((response["status"], response["body"]), (201, "ёж"))
                self.assertEqual(r("GET", url)["status"], 307)
                with self.assertRaises(ValueError):
                    r("GET", "file:///tmp")
            finally:
                server.shutdown()
                worker.join()

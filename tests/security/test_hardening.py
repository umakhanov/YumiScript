"""Hardening checks added by the pre-release security audit (SECURITY_AUDIT_REPORT.md).  Each check builds a small program with the
native compiler and runs it under resource limits; a check passes when the program refuses the hostile input with a clean, catchable
error (never a signal, a hang or unbounded memory).  Localhost only.

Run:  cd tests/security && python3 -m unittest test_hardening -v        (YUMIC=/path/to/yumic to use another compiler)
"""
import gzip
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sectool import Work, limits  # noqa: E402

GB = 1 << 30
HEAD = ("import std.regex as regex\nimport std.json as json\nimport std.xml as xml\nimport std.files as files\n"
        "import std.compression as compression\nimport std.http as http\n"
        "fn attempt(name, f) {\n    try { f(); print(name + \": ACCEPTED\") } catch e { print(name + \": refused: \" + str(e)) }\n}\n")


class HostileInput(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = Work()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def run_lines(self, body, files=None, timeout=120):
        for name, data in (files or {}).items():
            (self.w.dir / name).write_bytes(data)
        out = self.w.run(HEAD + body, timeout=timeout, preexec=limits(address_space=4 * GB))
        self.assertFalse(out.timed_out, "the program hung: %r" % (out,))
        self.assertFalse(out.signalled, "the program died by a signal: %r" % (out,))
        self.assertEqual(out.rc, 0, out)
        return out.out

    def test_catastrophic_regex_backtracking_is_cut_by_the_step_limit(self):
        out = self.run_lines('attempt("redos", fn() => regex.matches("(a+)+$", "' + "a" * 32 + '!"))\n')
        self.assertIn("redos: refused:", out)
        self.assertIn("backtracking step limit exceeded", out)

    def test_json_nesting_bomb_is_refused(self):
        doc = ("[" * 200000 + "]" * 200000).encode()
        out = self.run_lines('attempt("json", fn() => json.parse(files.read_text("deep.json")))\n', {"deep.json": doc})
        self.assertIn("json: refused:", out)
        self.assertIn("nesting exceeds supported depth", out)

    def test_xml_entity_expansion_and_external_entities_are_refused(self):
        laughs = (b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><l>&b;</l>')
        xxe = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><r>&x;</r>'
        out = self.run_lines('attempt("laughs", fn() => xml.parse(files.read_text("l.xml")))\n'
                             'attempt("xxe", fn() => xml.parse(files.read_text("x.xml")))\n', {"l.xml": laughs, "x.xml": xxe})
        self.assertIn("laughs: refused:", out)
        self.assertIn("xxe: refused:", out)
        self.assertNotIn("root:", out)

    def test_gzip_bomb_output_is_bounded(self):
        bomb = gzip.compress(b"\0" * (64 << 20))
        out = self.run_lines('attempt("gzip", fn() => compression.gunzip(files.read_bytes("b.gz")))\n', {"b.gz": bomb})
        self.assertIn("gzip: refused:", out)
        self.assertIn("exceeds 8 MiB", out)

    def test_http_client_refuses_bad_urls_and_header_injection_without_echoing_secrets(self):
        out = self.run_lines(
            'attempt("refused-port", fn() => http.request("GET", "http://127.0.0.1:1/x?token=SECRET_TOKEN_1"))\n'
            'attempt("userinfo", fn() => http.request("GET", "https://user:SECRET_PASS_2@127.0.0.1:1/"))\n'
            'attempt("file-scheme", fn() => http.request("GET", "file:///etc/passwd"))\n'
            'attempt("crlf-url", fn() => http.request("GET", "http://127.0.0.1:1/\\r\\nX-Injected: 1"))\n'
            'attempt("crlf-header", fn() => http.request("GET", "http://127.0.0.1:1/", null, {"X-A": "v\\r\\nX-Injected: 1"}))\n')
        for name in ("refused-port", "userinfo", "file-scheme", "crlf-url", "crlf-header"):
            self.assertIn(name + ": refused:", out)
        self.assertNotIn("SECRET_TOKEN_1", out)
        self.assertNotIn("SECRET_PASS_2", out)
        self.assertNotIn("root:", out)

    def test_out_of_range_access_is_an_error_not_a_read(self):
        out = self.run_lines('attempt("list", fn() => [1, 2][-9223372036854775807])\n'
                             'attempt("text", fn() => "abc"[99999999999])\n'
                             'attempt("nul", fn() => files.read_text("a\\u0000b"))\n')
        for name in ("list", "text", "nul"):
            self.assertIn(name + ": refused:", out)


class HeapCheckMode(unittest.TestCase):
    """YUMI_HEAP_CHECK=1, the runtime's sanitizer mode: a runtime with a deliberately injected memory bug (a copy of selfhost/native/rt
    given with --runtime-dir) must run silently without the mode and be stopped with status 70 and a `YumiScript heap check:` line with it."""

    GROW = """    rt_move(d, ld(b, 24), ld(b, 8) * 8)
    rt_blk_free(ld(b, 24), cap * 8)
    st(b, 16, shr(bytes, 3))
    st(b, 24, d)"""

    @classmethod
    def setUpClass(cls):
        cls.w = Work()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def buggy_runtime(self, name, replacement):
        import shutil
        root = Path(__file__).resolve().parents[2] / "selfhost" / "native" / "rt"
        target = self.w.dir / name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(root, target)
        text = (target / "list.yus").read_text(encoding="utf-8")
        self.assertIn(self.GROW, text)
        (target / "list.yus").write_text(text.replace(self.GROW, replacement), encoding="utf-8")
        return target

    def check(self, runtime, expected):
        import os
        body = ("import std.collections as c\nlet b = c.list_builder()\nvar i = 0\nwhile i < 64 {\n    b.push(i)\n    i = i + 1\n}\n"
                "let other = c.list_builder()\nother.push(1)\nprint(len(b.to_list()))\n")
        exe = self.w.build(body, flags=("--runtime-dir=" + str(runtime),))
        plain = self.w.exec(exe)
        self.assertEqual((plain.rc, plain.out.strip()), (0, "64"), plain)
        env = {"PATH": "/usr/bin:/bin", "YUMI_HEAP_CHECK": "1"}
        checked = self.w.exec(exe, env=env)
        self.assertEqual(checked.rc, 70, checked)
        self.assertIn("YumiScript heap check: " + expected, checked.err)

    def test_write_after_free_is_found(self):
        runtime = self.buggy_runtime("rt_uaf", """    rt_move(d, ld(b, 24), ld(b, 8) * 8)
    let old = ld(b, 24)
    rt_blk_free(old, cap * 8)
    if cap >= 8 { st(old, 8, 12345) }
    st(b, 16, shr(bytes, 3))
    st(b, 24, d)""")
        self.check(runtime, "write to freed memory")

    def test_double_free_is_found(self):
        runtime = self.buggy_runtime("rt_double", """    rt_move(d, ld(b, 24), ld(b, 8) * 8)
    let old = ld(b, 24)
    rt_blk_free(old, cap * 8)
    if cap >= 8 { rt_blk_free(old, cap * 8) }
    st(b, 16, shr(bytes, 3))
    st(b, 24, d)""")
        self.check(runtime, "double free")


class MemoryAndSignals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = Work()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def test_repetition_beyond_memory_is_a_catchable_error_and_the_program_goes_on(self):
        # SEC-02: a size taken from the program's data is checked before anything is allocated
        body = ('fn attempt(name, f) {\n    try { let r = f(); print(name + ": ACCEPTED") } catch e { print(name + ": refused: " + str(e)) }\n}\n'
                'attempt("text", fn() => "ab" * 100000000000)\n'
                'attempt("list", fn() => [0, 1] * 100000000000)\n'
                'attempt("heap", fn() => "x" * 3000000000)\n'
                'print(len("ok" * 1000000))\n')
        out = self.w.run(body, preexec=limits(address_space=2 * GB), flags=("--heap-limit=1073741824",), timeout=120)
        self.assertEqual(out.rc, 0, out)
        for name in ("text", "list", "heap"):
            self.assertIn(name + ": refused: out of memory", out.out)
        self.assertIn("2000000", out.out)

    def test_gradual_growth_beyond_the_heap_is_a_catchable_error_and_the_program_goes_on(self):
        # SEC-02, second part: a list builder, a map and a list concatenation grow until the soft heap limit; each time the error is caught
        body = ('import std.collections as collections\n'
                'fn builder() {\n    let b = collections.list_builder()\n    var i = 0\n    while true {\n        b.push("x" * 100 + str(i))\n        i = i + 1\n    }\n    return b\n}\n'
                'fn table() {\n    var m = {}\n    var i = 0\n    while true {\n        m["k" + str(i)] = [i, i, i]\n        i = i + 1\n    }\n    return m\n}\n'
                'fn text() {\n    var t = "start"\n    while true {\n        t = t + t\n    }\n    return t\n}\n'
                'var round = 0\nwhile round < 2 {\n'
                '    try { builder() } catch e { print("builder: " + str(e)) }\n'
                '    try { table() } catch e { print("map: " + str(e)) }\n'
                '    try { text() } catch e { print("text: " + str(e)) }\n'
                '    round = round + 1\n}\nprint("still running")\n')
        out = self.w.run(body, preexec=limits(address_space=2 * GB), flags=("--heap-limit=268435456",), timeout=180)
        self.assertEqual(out.rc, 0, out)
        for name in ("builder", "map", "text"):
            self.assertEqual(out.out.count(name + ": out of memory"), 2, out.out)
        self.assertIn("still running", out.out)

    def test_growth_inside_green_threads_fails_those_threads_and_the_program_goes_on(self):
        # SEC-02 with std.tasks: four tasks grow until the soft limit; each gets the catchable error (the green thread that allocated the
        # most since the pressure began is the one hit, a thread that only waits is not), the scheduler's own loops are never interrupted,
        # and the main program goes on
        body = ('import std.tasks as tasks\nimport std.collections as collections\nimport std.string as string\n'
                'fn grow(i) {\n    let b = collections.list_builder()\n    var n = 0\n    while true {\n        b.push("x" * 1000 + str(n))\n'
                '        n = n + 1\n        if n % 1000 == 0 { tasks.sleep(0) }\n    }\n}\n'
                'var ts = []\nfor i in range(4) { ts = ts + [tasks.spawn(grow, [i])] }\nvar oom = 0\n'
                'for t in ts { try { tasks.wait(t) } catch e { if string.ends_with(str(e), "out of memory") { oom = oom + 1 } } }\n'
                'print("tasks out of memory: " + str(oom))\nlet after = collections.list_builder()\n'
                'for i in range(100000) { after.push(i) }\nprint("after: " + str(len(after.to_list())))\n')
        out = self.w.run(body, preexec=limits(address_space=2 * GB), flags=("--heap-limit=268435456",), timeout=180)
        self.assertEqual(out.rc, 0, out)
        self.assertIn("tasks out of memory: 4", out.out)
        self.assertIn("after: 100000", out.out)

    def test_an_address_space_limit_below_the_heap_limit_is_a_catchable_error(self):
        # 0.6.2: `ulimit -v` (RLIMIT_AS) far below the default 2 GiB heap limit: the heap limit follows the kernel's, so growth ends with the
        # catchable error again and again (0.6.1 ended the process when the kernel refused a mapping first)
        body = ('import std.collections as collections\n'
                'fn grow() {\n    let b = collections.list_builder()\n    var i = 0\n    while true {\n        b.push("x" * 200 + str(i))\n        i = i + 1\n    }\n}\n'
                'var r = 0\nwhile r < 3 {\n    try { grow() } catch e { print("round: " + str(e)) }\n    r = r + 1\n}\nprint("still running")\n')
        for limit in (200 << 20, 400 << 20):
            out = self.w.run(body, preexec=limits(address_space=limit), timeout=180)
            self.assertEqual(out.rc, 0, out)
            self.assertEqual(out.out.count("out of memory"), 3, out.out)
            self.assertIn("still running", out.out)


    def test_sigint_ends_the_program_unless_it_was_started_with_sigint_ignored(self):
        # SEC-10: the default action ends the program at once; a program started with SIGINT ignored keeps it ignored, as POSIX
        # specifies and as CPython and Go programs do (a background job `cmd &` of a non-interactive shell starts that way)
        import signal
        import subprocess
        exe = self.w.build('import std.time as time\nprint("ready")\ntime.sleep(20)\n')
        for ignored in (False, True):
            def pre(ignored=ignored):
                signal.signal(signal.SIGINT, signal.SIG_IGN if ignored else signal.SIG_DFL)
            p = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, text=True, preexec_fn=pre)
            self.assertEqual(p.stdout.readline().strip(), "ready")
            p.send_signal(signal.SIGINT)
            try:
                rc = p.wait(5)
            except subprocess.TimeoutExpired:
                rc = "running"
                p.kill()
                p.wait()
            self.assertEqual(rc, "running" if ignored else -signal.SIGINT)


class CpuLimits(unittest.TestCase):
    """0.6.2: std.web ends a handler at its deadline also while it computes (504, like the reference) and when it used more CPU time than
    web.cpu_limit allows (503); `catch` blocks of the handler do not take that, `finally` blocks run, the server goes on."""
    APP = ('import std.web as web\nimport std.cli as cli\nimport std.time as time\nvar cleaned = 0\n'
           'fn spin(req) {\n    var x = 0\n    var i = 0\n    try {\n        while true {\n            x = x + i % 7\n            i = i + 1\n        }\n'
           '    } catch e {\n        return web.text("caught")\n    } finally {\n        cleaned = cleaned + 1\n    }\n    return web.text("never")\n}\n'
           'fn sleepy(req) {\n    time.sleep(5)\n    return web.text("late")\n}\n'
           'fn ok(req) { return web.text("ok " + str(cleaned)) }\n'
           'let app = web.app()\nweb.route(app, "GET", "/spin", spin)\nweb.route(app, "GET", "/sleep", sleepy)\nweb.route(app, "GET", "/ok", ok)\n'
           'if cli.args()[0] == "cpu" { web.cpu_limit(app, 0.3) }\nweb.timeout(app, 1)\nweb.serve(app, 0)\n')

    @classmethod
    def setUpClass(cls):
        cls.w = Work()
        cls.exe = cls.w.build(cls.APP, name="cpuapp")

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def serve(self, mode):
        import subprocess
        p = subprocess.Popen([str(self.exe), mode], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(10), p.stdout.close(), p.stderr.close()))
        line = p.stdout.readline().strip()
        self.assertTrue(line.startswith("http://127.0.0.1:"), line)
        return p, int(line.rsplit(":", 1)[1])

    @staticmethod
    def get(port, path):
        import http.client
        import time
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        started = time.monotonic()
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % port})
        r = c.getresponse()
        body = r.read().decode()
        c.close()
        return r.status, body, time.monotonic() - started

    def test_cpu_limit_ends_a_computing_handler_with_503(self):
        p, port = self.serve("cpu")
        for n in (1, 2):
            status, body, took = self.get(port, "/spin")
            self.assertEqual(status, 503, body)
            self.assertLess(took, 0.9, "the 0.3 s CPU limit ended it late")
            self.assertEqual(self.get(port, "/ok")[:2], (200, "ok %d" % n), "finally ran once per request, the server goes on")
        self.assertIsNone(p.poll())

    def test_timeout_interrupts_a_computing_handler_and_a_wait_with_504(self):
        p, port = self.serve("wall")
        for path in ("/spin", "/sleep"):
            status, body, took = self.get(port, path)
            self.assertEqual(status, 504, body)
            self.assertLess(took, 2.5, path)
            self.assertNotIn("caught", body)
        self.assertEqual(self.get(port, "/ok")[:2], (200, "ok 1"))
        self.assertIsNone(p.poll())




class RequestBodies(unittest.TestCase):
    """SEC-19 (0.6.2): the server of std.web reads a request body into a byte buffer (one byte per byte, not one machine word), and a
    Content-Length body over the limit of its route is dropped as it arrives (it used to be collected first: one 9 MB body raised the server
    to 170 MB, ten to 1 GB).  The answer is the same 413, the connection stays usable, bodies within the limit are unchanged."""
    APP = ('import std.web as web\nimport std.cli as cli\n'
           'fn note(req) { return web.json({"len": len(req["raw"])}, 201) }\n'
           'fn upload(req) {\n    var total = 0\n    for f in req["files"]["f"] { total = total + len(f["data"]) }\n    return web.json({"bytes": total})\n}\n'
           'let app = web.app()\nweb.route(app, "POST", "/n", note)\nweb.route(app, "POST", "/u", upload)\nweb.serve(app, 0)\n')

    @classmethod
    def setUpClass(cls):
        cls.w = Work()
        cls.exe = cls.w.build(cls.APP, name="bodyapp")

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def serve(self):
        import subprocess
        p = subprocess.Popen([str(self.exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(10), p.stdout.close(), p.stderr.close()))
        line = p.stdout.readline().strip()
        self.assertTrue(line.startswith("http://127.0.0.1:"), line)
        return p, int(line.rsplit(":", 1)[1])

    @staticmethod
    def rss_kb(pid):
        with open("/proc/%d/status" % pid) as f:
            return [int(l.split()[1]) for l in f if l.startswith("VmRSS")][0]

    @staticmethod
    def exchange(port, payloads, timeout=60):
        import socket
        c = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        for p in payloads:
            c.sendall(p)
        c.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            d = c.recv(65536)
            if not d:
                break
            data += d
        c.close()
        return data

    @staticmethod
    def post(port, path, body, ctype="application/json", extra=b""):
        return (b"POST %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: %s\r\nContent-Length: %d\r\n%s\r\n"
                % (path.encode(), port, ctype.encode(), len(body), extra) + body)

    def test_an_oversized_body_is_refused_without_being_kept_and_the_connection_goes_on(self):
        import threading
        p, port = self.serve()
        peak = [self.rss_kb(p.pid)]
        stop = []

        def watch():
            while not stop:
                peak[0] = max(peak[0], self.rss_kb(p.pid))
                time.sleep(0.01)
        t = threading.Thread(target=watch)
        t.start()
        results = []

        def one():
            results.append(self.exchange(port, [self.post(port, "/n", b"x" * 8000000), self.post(port, "/n", b'"ok"')]))
        clients = [threading.Thread(target=one) for _ in range(10)]
        for c in clients:
            c.start()
        for c in clients:
            c.join()
        stop.append(1)
        t.join()
        self.assertEqual(len(results), 10)
        for data in results:
            self.assertTrue(data.startswith(b"HTTP/1.1 413 "), data[:80])
            self.assertIn(b"HTTP/1.1 201 ", data)          # the next request on the same connection
            self.assertIn(b'{"len": 4}', data)
        # 10 x 8 MB were sent; collecting them cost more than 1 GB before the fix
        self.assertLess(peak[0], 64 * 1024, "peak RSS %d KB" % peak[0])
        self.assertIsNone(p.poll())

    def test_expect_100_continue_with_an_oversized_body_is_answered_413_as_before(self):
        p, port = self.serve()
        data = self.exchange(port, [self.post(port, "/n", b"y" * 2000000, extra=b"Expect: 100-continue\r\n")])
        self.assertTrue(data.startswith(b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 413 "), data[:120])

    def test_bodies_within_the_limit_arrive_whole(self):
        p, port = self.serve()
        body = b'"' + b"z" * 200000 + b'"'
        data = self.exchange(port, [self.post(port, "/n", body)])
        self.assertIn(b"HTTP/1.1 201 ", data)
        self.assertIn(b'{"len": %d}' % len(body), data)
        head = b'--B\r\nContent-Disposition: form-data; name="f"; filename="a.bin"\r\nContent-Type: application/octet-stream\r\n\r\n'
        content = bytes(range(256)) * 16384             # 4 MiB, every byte value
        up = head + content + b"\r\n--B--\r\n"
        data = self.exchange(port, [self.post(port, "/u", up, ctype="multipart/form-data; boundary=B")])
        self.assertIn(b"HTTP/1.1 200 ", data)
        self.assertIn(b'{"bytes": %d}' % len(content), data)


if __name__ == "__main__":
    unittest.main()

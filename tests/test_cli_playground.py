"""Stage G, round 16: `yumiscript playground` written in YumiScript (selfhost/cli/playground.yus) against the Python playground (yumiscript.py playground, the oracle).

Both servers listen on loopback; the same raw requests go to both and the status line, the body and the headers that carry meaning are compared. The tokens differ by design (48 hex
characters against 32 URL-safe ones), so each server is given its own. The reference opens a browser; BROWSER=true makes that a no-op.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_cli_playground
"""
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOLS = None
KEEP = ("content-type", "x-content-type-options", "cache-control", "content-length")


def build(compiler, source, output):
    done = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumi-pgtest-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")


def tearDownModule():
    _tmp.cleanup()


class Server:
    def __init__(self, argv):
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin", "BROWSER": "true"}, cwd=_tmp.name)
        self.url = self.proc.stdout.readline().strip()
        m = re.fullmatch(r"http://(127\.0\.0\.1:(\d+))/#(\S+)", self.url)
        if not m:
            self.stop()
            raise RuntimeError("no URL printed: %r" % self.url)
        self.authority, self.port, self.token = m.group(1), int(m.group(2)), m.group(3)

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()

    def ask(self, method, path, body=b"", host="auto", token="auto", headers=None, length="auto"):
        head = ["%s %s HTTP/1.1" % (method, path), "Host: %s" % (self.authority if host == "auto" else host)]
        if token == "auto":
            token = self.token
        if token is not None:
            head.append("X-YumiScript-Token: " + token)
        if length == "auto":
            length = str(len(body)) if method == "POST" else None
        if length is not None:
            head.append("Content-Length: " + length)
        head += headers or []
        with socket.create_connection(("127.0.0.1", self.port), timeout=20) as s:
            s.sendall(("\r\n".join(head) + "\r\n\r\n").encode() + body)
            data = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        top, _, payload = data.partition(b"\r\n\r\n")
        lines = top.decode().split("\r\n")
        got = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            got[k.strip().lower()] = v.strip()
        return lines[0].split(" ", 2)[1], {k: got.get(k) for k in KEEP}, payload


class PlaygroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = Server([sys.executable, str(ROOT / "yumiscript.py"), "playground"])
        cls.nat = Server([str(TOOLS / "yumiscript"), "playground"])

    @classmethod
    def tearDownClass(cls):
        cls.ref.stop()
        cls.nat.stop()

    def same(self, *args, **kw):
        r = self.ref.ask(*args, **kw)
        n = self.nat.ask(*args, **kw)
        self.assertEqual(n, r)
        return n

    def test_url_has_the_shape_of_the_references(self):
        for s in (self.ref, self.nat):
            self.assertRegex(s.url, r"^http://127\.0\.0\.1:\d+/#[0-9A-Za-z_-]{32,}$")

    def test_page(self):
        status, headers, body = self.same("GET", "/")
        self.assertEqual(status, "200")
        self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
        self.assertIn(b"YumiScript Playground", body)

    def test_unknown_pages_and_hosts_are_404(self):
        for path in ("/x", "/compile", "/index.html", "/?a=1"):
            with self.subTest(path):
                self.assertEqual(self.same("GET", path)[0], "404")
        self.assertEqual(self.same("GET", "/", host="evil.example")[0], "404")
        self.assertEqual(self.same("GET", "/", host="127.0.0.1:1")[0], "404")
        self.assertEqual(self.same("GET", "/", host="")[0], "404")

    def test_compile_needs_the_token_and_the_host(self):
        src = b"print(1)\n"
        self.assertEqual(self.same("POST", "/compile", src, token=None)[0], "403")
        self.assertEqual(self.same("POST", "/compile", src, token="wrong")[0], "403")
        self.assertEqual(self.same("POST", "/compile", src, token="")[0], "403")
        self.assertEqual(self.same("POST", "/compile", src, host="evil.example")[0], "403")
        self.assertEqual(self.same("POST", "/other", src)[0], "403")
        # a token of the other server is just a wrong token
        self.assertEqual(self.ref.ask("POST", "/compile", src, token=self.nat.token)[0], "403")
        self.assertEqual(self.nat.ask("POST", "/compile", src, token=self.ref.token)[0], "403")

    def test_compile_answers_the_worker_script(self):
        for src in (b"print(1 + 2)\n", b"var n = 3\nwhile n > 0 { print(n)\n n = n - 1 }\n", b"", b"print(true and not false)\n"):
            with self.subTest(src):
                status, headers, body = self.same("POST", "/compile", src)
                self.assertEqual(status, "200")
                self.assertEqual(headers["content-type"], "text/plain; charset=utf-8")
                self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_programs_outside_the_subset_are_400_with_the_compilers_text(self):
        for src in (b'print("s")\n', b"let x = (\n", b"y = 1\n", b"fn f() { return 1 }\n", b"let x = 1.5\n"):
            with self.subTest(src):
                status, _, body = self.same("POST", "/compile", src)
                self.assertEqual(status, "400")
                self.assertTrue(body.startswith(b"<browser>:"), body)

    def test_size_limit(self):
        ok = b"print(1)\n"
        self.assertEqual(self.same("POST", "/compile", b"var a = 1\n" + b" " * (8192 - 10))[0], "200")
        self.assertEqual(self.same("POST", "/compile", b"var a = 1\n" + b" " * (8192 - 9))[0], "413")
        self.assertEqual(self.same("POST", "/compile", ok, length="-5")[0], "413")
        self.assertEqual(self.same("POST", "/compile", ok, length=None)[0], "413")
        self.assertEqual(self.same("POST", "/compile", ok, length="99999999999999999999")[0], "413")

    def test_bad_length_text(self):
        self.assertEqual(self.same("POST", "/compile", b"x", length="abc")[0], "400")

    def test_invalid_utf8_is_400(self):
        status, _, body = self.same("POST", "/compile", b"print(1)\n\xff\xfe")
        self.assertEqual(status, "400")

    def test_other_methods_are_refused_not_served(self):
        # the reference's http.server answers 501 for these; the status code is the contract
        for method in ("PUT", "DELETE"):
            with self.subTest(method):
                # http.server's error page differs in body and headers; only the status is compared
                self.assertEqual(self.ref.ask(method, "/", token=None, length=None)[0], "501")
                self.assertEqual(self.nat.ask(method, "/", token=None, length=None)[0], "501")

    def test_server_survives_garbage_and_slow_clients(self):
        for junk in (b"\r\n\r\n", b"GET\r\n\r\n", b"\x00\x01\x02\r\n\r\n", b"POST /compile HTTP/1.1\r\nHost: x\r\n"):
            with socket.create_connection(("127.0.0.1", self.nat.port), timeout=20) as s:
                s.sendall(junk)
                s.shutdown(socket.SHUT_WR)
                s.recv(65536)
        self.assertEqual(self.nat.ask("GET", "/")[0], "200")


if __name__ == "__main__":
    unittest.main()

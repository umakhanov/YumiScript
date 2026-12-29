"""std.api: REST, pages, GraphQL (with subscriptions over graphql-transport-ws), server-sent events, WebSocket, upload and download, OAuth2 -- a YumiScript client against a YumiScript server
(tests/apps/yus/api_client.yus, api_server.yus), over http:// and, through the helpers, over https:// with a certificate made here.  Raw sockets of this file add broken answers.
No secret of the client may appear in an error.  The memory of a 40 MB download and upload is measured: files go through in pieces.

Run: python3 -m unittest discover -s tests/apps -p test_std_api.py -v"""
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import appsupport as A

ROOT = A.ROOT
sys.path.insert(0, str(ROOT / "tests"))
import syshelpers  # noqa: E402

RAW = '''import std.api as api
import std.cli as cli
import std.files as files
let c = api.client(cli.args()[0], retries = 1, backoff = 0.01, timeout = 2)
let f = cli.args()[1]
for path in ["/short", "/chunked_short", "/reset", "/silent", "/garbage"] {
    try { print(path, api.download(c, path, f)["size"]) } catch e { print(path, e, files.exists(f), files.exists(f + ".part")) }
    try { print(path, api.get(c, path)["body"]) } catch e { print(path, e) }
}
print(api.get(c, "/chunked")["body"], api.get(c, "/continue")["body"])
'''
BIG = '''import std.api as api
import std.cli as cli
let c = api.client(cli.args()[0] + "/v1", timeout = 60)
print(api.download(c, "/big", cli.args()[1], {"pieces": 640})["size"], api.must(api.send_file(c, "/raw", cli.args()[1]))["size"])
'''
ANSWERS = {
    "/short": b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nhalf",
    "/chunked_short": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n4\r\nhalf\r\n",
    "/reset": None,
    "/silent": b"",
    "/garbage": b"hello\r\n\r\n",
    "/chunked": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3;x=y\r\nabc\r\n2\r\nde\r\n0\r\nTrailer: 1\r\n\r\n",
    "/continue": b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok",
}


def build(source, out):
    done = subprocess.run(A.compiler_command(source, out), capture_output=True, text=True, cwd=ROOT, timeout=900)
    if done.returncode:
        raise AssertionError("native build of %s failed: %s" % (source, done.stdout[-1500:] + done.stderr[-1500:]))
    return out


class RawServer:
    def __init__(self):
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            data = b""
            while b"\r\n\r\n" not in data:
                more = conn.recv(65536)
                if not more:
                    break
                data += more
            path = data.split(b" ")[1].decode() if data else ""
            answer = ANSWERS.get(path, b"")
            if answer is None:
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\0\0\0\0\0\0\0")
            elif path == "/silent":
                time.sleep(3)
            else:
                conn.sendall(answer)
            conn.close()


class ApiTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="std_api_")
        cls.dir = Path(cls.tmp.name)
        for name in ("api_server", "api_client"):
            build(ROOT / "tests/apps/yus" / (name + ".yus"), cls.dir / name)
        for name, text in (("raw", RAW), ("big", BIG)):
            (cls.dir / (name + ".yus")).write_text(text)
            build(cls.dir / (name + ".yus"), cls.dir / name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def serve(self, env, scheme="http"):
        log = open(self.dir / "server.log", "wb")
        proc = subprocess.Popen([str(self.dir / "api_server")], stdout=log, stderr=log, env=env)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), log.close()))
        end = time.time() + 30
        while time.time() < end:
            found = re.search(scheme.encode() + rb"://(?:127\.0\.0\.1|localhost|0\.0\.0\.0):(\d+)", (self.dir / "server.log").read_bytes())
            if found:
                return int(found.group(1))
            self.assertIsNone(proc.poll(), (self.dir / "server.log").read_bytes()[-500:])
            time.sleep(0.02)
        self.fail("the server printed no address: %r" % (self.dir / "server.log").read_bytes()[-500:])

    def client(self, name, *args, env=None):
        return subprocess.run([str(self.dir / name), *map(str, args)], capture_output=True, text=True, timeout=150, env=env or {"PATH": "/usr/bin:/bin"})

    def lines(self, done, files):
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        return re.sub(r"[^\s\"]*api_client\.yus:\d+:\d+: ", "", done.stdout).replace(str(files), "DIR").splitlines()

    def expected(self):
        return (ROOT / "tests/fixtures/std_api.txt").read_text(encoding="utf-8").splitlines()

    def test_everything_over_http(self):
        port = self.serve({"PATH": "/usr/bin:/bin"})
        files = self.dir / "plain"
        files.mkdir()
        done = self.client("api_client", "http://127.0.0.1:%d" % port, files)
        self.assertEqual(self.lines(done, files), self.expected())
        for line in done.stdout.splitlines():
            if " ERR " in line:
                for secret in ("tok-secret-1", "s3cret", "wrong-secret-1", "bXklMjBpZD"):
                    self.assertNotIn(secret, line)

    def test_everything_over_https(self):
        helpers, reason = syshelpers.build_dir()
        if helpers is None:
            self.skipTest(reason)
        cert, key = self.dir / "cert.pem", self.dir / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "30", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], check=True, capture_output=True, timeout=60)
        env = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(helpers)}
        port = self.serve(dict(env, API_CERT=str(cert), API_KEY_FILE=str(key)), "https")
        files = self.dir / "tls"
        files.mkdir()
        done = self.client("api_client", "https://127.0.0.1:%d" % port, files, env=dict(env, SSL_CERT_FILE=str(cert)))
        got = self.lines(done, files)
        self.assertEqual(got, self.expected())
        # a certificate that nobody vouches for is refused
        stranger = self.client("api_client", "https://127.0.0.1:%d" % port, files, env=env)
        self.assertRegex(stranger.stdout, r"\nget ERR .*std\.api\.connect: TLS to 127\.0\.0\.1")

    def test_one_question_needs_no_client(self):
        import http.server
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                seen.append((self.command, self.path, body, self.headers.get("X-A")))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"[]")
            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = answer
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        source = self.dir / "one.yus"
        source.write_text('''let at = cli.args()[0]
api.get(at)
api.get(at + "/a/?x=1", query = {"y": "2"}, headers = {"X-A": "b"})
api.get(at + "?x=1")
api.get(at, "/c")
api.post(at + "/d", data = {"k": 1})
api.put(at + "/d", data = {"k": 1})
api.patch(at + "/d", data = {"k": 1})
api.post(at + "/e", {"k": 2})
api.put(at + "/e", [1, 2])
try { api.post(at + "/e", "text") ; print("asked") } catch e { print(e.message) }
print(api.delete(at + "/d")["ok"])
for wrong in ["127.0.0.1/x", "ftp://127.0.0.1/x", "", "http://"] { try { api.get(wrong) ; print("asked") } catch e { print(e.message) } }
try { api.get(5) } catch e { print(e.message) }
''', encoding="utf-8")
        done = subprocess.run(A.compiler_command(source, self.dir / "one"), capture_output=True, text=True, cwd=A.ROOT, timeout=900)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = subprocess.run([str(self.dir / "one"), "http://127.0.0.1:%d" % server.server_port], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        said = done.stdout.splitlines()
        self.assertIn("api.post(address, data = ...)", said.pop(0))
        self.assertEqual((said[0], len(said)), ("true", 6), said)
        self.assertNotIn("asked", said)
        self.assertEqual(seen, [("GET", "/", "", None), ("GET", "/a/?x=1&y=2", "", "b"), ("GET", "/?x=1", "", None), ("GET", "/c", "", None),
                                ("POST", "/d", '{"k":1}', None), ("PUT", "/d", '{"k":1}', None), ("PATCH", "/d", '{"k":1}', None), ("POST", "/e", '{"k":2}', None), ("PUT", "/e", "[1,2]", None), ("DELETE", "/d", "", None)])

    def test_broken_answers(self):
        server = RawServer()
        self.addCleanup(server.sock.close)
        done = self.client("raw", "http://127.0.0.1:%d" % server.port, self.dir / "raw.bin")
        text = re.sub(r"[^\s\"]*raw\.yus:\d+:\d+: ", "", done.stdout)
        short = "std.api.interrupted: the answer is shorter than announced"
        self.assertEqual(text.splitlines(), [
            "/short %s false false" % short, "/short %s" % short,
            "/chunked_short std.api.interrupted: the answer ended before its last chunk false false", "/chunked_short std.api.interrupted: the answer ended before its last chunk",
            "/reset std.api.interrupted: the connection broke false false", "/reset std.api.interrupted: the connection broke",
            "/silent std.api.timeout: no data within the time-out false false", "/silent std.api.timeout: no data within the time-out",
            "/garbage std.api.protocol: the answer is not HTTP/1.1 false false", "/garbage std.api.protocol: the answer is not HTTP/1.1",
            "abcde ok"], done.stderr)

    def test_download_needs_no_program_and_names_a_file_it_cannot_write(self):
        server = RawServer()
        self.addCleanup(server.sock.close)
        done = self.client("raw", "http://127.0.0.1:%d" % server.port, self.dir / "none.bin", env={"PATH": "/nonexistent"})
        self.assertEqual(done.stdout.splitlines()[-1], "abcde ok", done.stderr)
        server = RawServer()
        self.addCleanup(server.sock.close)
        done = self.client("raw", "http://127.0.0.1:%d" % server.port, self.dir / "nowhere/none.bin", env={"PATH": "/nonexistent"})
        self.assertRegex(done.stdout.splitlines()[0], r"^/short .*std\.api\.download: cannot write .*/nowhere/none\.bin\.part false false$", done.stderr)

    def test_files_go_through_in_pieces(self):
        port = self.serve({"PATH": "/usr/bin:/bin"})
        script = "import resource,subprocess,sys;r=subprocess.run(sys.argv[1:],capture_output=True,text=True);print(r.stdout.strip(),r.stderr,resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)"
        done = subprocess.run([sys.executable, "-c", script, str(self.dir / "big"), "http://127.0.0.1:%d" % port, str(self.dir / "big.bin")], capture_output=True, text=True, timeout=200)
        size, back, kib = done.stdout.split()
        self.assertEqual((size, back), ("41943040", "41943040"), done.stdout)
        self.assertLess(int(kib), 32 * 1024, "KiB of memory for 40 MiB of file")


if __name__ == "__main__":
    unittest.main()

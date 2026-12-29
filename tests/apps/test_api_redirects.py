"""std.api follows redirects: how the method and the body go on, what another server never gets, where a client does not go.  127.0.0.1 and localhost are two servers for it.
Run:  cd tests/apps && python3 -m unittest test_api_redirects"""
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import appsupport as A

PROGRAM = '''let a = cli.args()
fn say(what, work) {
    try { print(what, work()) } catch e { print(what, "NO", e.message) }
}
let here = a[0]
let c = api.client(here, {"X-Api-Key": "key-of-mine", "X-Trace": "t"}, auth = api.bearer("token-of-mine"))
for code in ["301", "302", "303", "307", "308"] {
    for method in ["GET", "POST", "PUT", "DELETE"] { say(code + " " + method, fn() => api.request(c, method, "/go/" + code + "?to=/end", if method in ["POST", "PUT"] { {"n": 1} } else { null })["body"]) }
}
say("other", fn() => api.request(c, "POST", "/go/307?to=" + a[1] + "/end", {"n": 1}, null, {"Cookie": "c=1", "X-Mine": "x"})["body"])
say("there and back", fn() => api.get(c, "/go/302?to=" + a[1] + "/go/302?to=" + here + "/end")["body"])
for to in ["next?x=1", "./a/../b", "../up", "?q=2", "//" + here.split("://")[1] + "/two", "HTTP://" + here.split("://")[1] + "/loud", "mailto:a@b.c", "ftp://x/y", ""] { say("to " + to.replace(here.split("://")[1], "HERE"), fn() => api.get(c, "/deep/er/go/302?to=" + to)["body"]) }
say("five", fn() => api.get(c, "/count/5")["body"])
say("six", fn() => api.get(c, "/count/6")["body"])
say("one", fn() => api.get(api.client(here, redirects = 1), "/count/2")["body"])
let none = api.get(api.client(here, redirects = 0), "/count/2")
print("none", none["status"], none["headers"]["location"])
say("no place", fn() => api.get(c, "/noplace")["status"])
files.write_text(a[2] + "/f.txt", "in a file")
say("form", fn() => api.send_form(c, "/go/307?to=/end", {"a": "b"})["body"])
say("file", fn() => api.send_file(c, "/go/308?to=/end", a[2] + "/f.txt")["body"])
let up = api.upload(c, "/go/307?to=/end", {"f": a[2] + "/f.txt"}, {"a": 1})["json"]
print("upload", up["type"].split("boundary=")[1] in up["body"], "in a file" in up["body"], up["method"])
say("download", fn() => api.download(c, "/go/302?to=/end", a[2] + "/got")["size"] > 0)
say("open", fn() => api.open(c, "GET", "/go/302?to=/end").status)
var given = [[65, 66], null]
fn next() {
    let one = given[0]
    given = given[1:]
    return one
}
say("once", fn() => api.open(c, "POST", "/go/307?to=/end", {"length": 2, "next": next}).status)
let shut = api.client(here, inner = false)
say("inner", fn() => api.get(shut, "/end")["body"])
for host in ["localhost", "a.localhost", "127.0.0.1", "127.1", "2130706433", "10.1.2.3", "172.16.0.1", "172.31.9.9", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255", "[::1]", "[::]", "[fe80::1]", "[fc00::1]", "[::ffff:10.0.0.1]",
              "[64:ff9b::a00:1]", "[2002:a00:1::]", "mine.example", "no-such-name.invalid"] { say("shut " + host, fn() => api.get("http://" + host + ":9/", null) ) }
print("last")
'''


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        part = self.path.split("/")
        to = None
        if re.search(r"/go/\d+\?to=", self.path):
            code, to = self.path.split("/go/", 1)[1].split("?to=", 1)
        elif part[1] == "count" and part[2] != "0": code, to = 302, "/count/%d" % (int(part[2]) - 1)
        elif part[1] == "noplace": code = 302
        else: code = 200
        kept = {k.lower(): v for k, v in self.headers.items() if k.lower() in ("authorization", "x-api-key", "cookie", "x-mine", "x-trace")}
        said = json.dumps({"method": self.command, "path": self.path, "body": body, "type": self.headers.get("Content-Type"), "kept": sorted(kept)}).encode()
        self.send_response(int(code))
        if to is not None: self.send_header("Location", to)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = answer


def serve(host="127.0.0.1"):
    server = http.server.ThreadingHTTPServer((host, 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def build(text, place):
    place.with_suffix(".yus").write_text(text, encoding="utf-8")
    done = subprocess.run(A.compiler_command(place.with_suffix(".yus"), place), capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    return str(place)


class Redirects(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-redirects-")
        cls.addClassCleanup(held.cleanup)
        cls.dir = Path(held.name)
        cls.server = serve()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        (cls.dir / "hosts").write_text("192.168.7.7 mine.example\n")
        cls.env = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir()), "YUMI_HOSTS_FILE": str(cls.dir / "hosts")}
        port = cls.server.server_port
        program = PROGRAM.replace('api.get("http://" + host + ":9/", null)', 'api.get(api.client("http://" + host + ":9", inner = false), "/")')
        done = subprocess.run([build(program, cls.dir / "p"), f"http://127.0.0.1:{port}", f"http://localhost:{port}", str(cls.dir)], capture_output=True, text=True, timeout=120, env=cls.env)
        assert done.returncode == 0 and done.stdout.endswith("last\n"), done.stdout + done.stderr
        cls.lines = done.stdout.splitlines()
        cls.everything = done.stdout + done.stderr

    def said(self, what):
        found = [x[len(what) + 1:] for x in self.lines if x.startswith(what + " ")]
        self.assertEqual(len(found), 1, what)
        return json.loads(found[0]) if found[0].startswith("{") else found[0]

    def test_method_and_body(self):
        for code in ("301", "302", "303", "307", "308"):
            for method in ("GET", "POST", "PUT", "DELETE"):
                with self.subTest(code=code, method=method):
                    got = self.said(f"{code} {method}")
                    turned = code == "303" or method == "POST" and code in ("301", "302")
                    keeps = method in ("POST", "PUT") and not turned
                    self.assertEqual((got["method"], got["path"], got["body"], got["type"]), ("GET" if turned else method, "/end", '{"n":1}' if keeps else "", "application/json" if keeps else None))
                    self.assertEqual(got["kept"], ["authorization", "x-api-key", "x-trace"])

    def test_another_server_gets_no_key(self):
        got = self.said("other")
        self.assertEqual((got["method"], got["body"], got["type"], got["kept"]), ("POST", '{"n":1}', "application/json", []))
        self.assertEqual(self.said("there and back")["kept"], ["authorization", "x-api-key", "x-trace"])
        self.assertNotIn("of-mine", self.everything)

    def test_where_a_location_leads(self):
        self.assertEqual([self.said("to " + to)["path"] for to in ("next?x=1", "./a/../b", "../up", "//HERE/two", "HTTP://HERE/loud")], ["/deep/er/go/next?x=1", "/deep/er/go/b", "/deep/er/up", "/two", "/loud"])
        for to in ("mailto:a@b.c", "ftp://x/y"): self.assertIn("std.api.redirect: a redirect to an address this client does not understand", self.said("to " + to))

    def test_how_many(self):
        self.assertEqual(self.said("five")["path"], "/count/0")
        self.assertIn("std.api.redirect: more than 5 redirects", self.said("six"))
        self.assertIn("std.api.redirect: more than 1 redirects", self.said("one"))
        self.assertEqual((self.said("none"), self.said("no place")), ("302 /count/1", "302"))

    def test_bodies_from_the_disk(self):
        self.assertEqual([self.said("form")[k] for k in ("method", "body", "type")], ["POST", "a=b", "application/x-www-form-urlencoded"])
        self.assertEqual([self.said("file")[k] for k in ("method", "body")], ["PUT", "in a file"])
        self.assertEqual((self.said("upload"), self.said("download"), self.said("open")), ("true true POST", "true", "200"))
        self.assertIn("the body was read once", self.said("once"))

    def test_addresses_of_the_house(self):
        self.assertIn("127.0.0.1 is an address of this computer or its network", self.said("inner"))
        for line in [x for x in self.lines if x.startswith("shut ")]:
            with self.subTest(line): self.assertIn("cannot resolve" if "no-such-name" in line else "is an address of this computer or its network", line)
        self.assertEqual(len([x for x in self.lines if x.startswith("shut ")]), 23)

    def test_the_address_that_was_judged_is_the_one_that_is_called(self):
        """SEC-46: inner = false did not hold for WebSocket; https:// asked for the address of the name a second time; 012.0.0.1 is 10.0.0.1 for some programs"""
        helpers = self.dir / "helpers"
        helpers.mkdir()
        (helpers / "yhp-tls").write_text(f'#!/bin/sh\necho "$@" >> {self.dir}/called\necho ERR no\n')
        (helpers / "yhp-tls").chmod(0o755)
        (self.dir / "hosts").write_text("192.168.7.7 mine.example\n203.0.113.9 world.example\n")
        program = build('''fn say(work) { try { print("WENT", work()) } catch e { print(str(e)) } }
let shut = fn(address) => api.client(address, inner = false, retries = 0)
say(fn() => api.websocket(shut(cli.args()[0]), "/live"))
say(fn() => api.subscribe(shut(cli.args()[0]), "/live", "subscription { a }"))
for host in ["012.0.0.1", "127.0.0.01"] { for way in ["http", "https"] { say(fn() => api.get(shut(way + "://" + host + ":9"), "/")) } }
say(fn() => api.get(shut("https://world.example"), "/"))
say(fn() => api.websocket(shut("https://world.example"), "/"))
say(fn() => api.get(api.client("https://world.example", retries = 0), "/"))
''', self.dir / "judged")
        done = subprocess.run([program, f"http://127.0.0.1:{self.server.server_port}"], capture_output=True, text=True, timeout=60, env={**self.env, "YUMI_HELPER_DIR": str(helpers)})
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 9, done.stdout + done.stderr)
        for line in lines[:6]: self.assertIn("is an address of this computer or its network", line)
        self.assertEqual([re.sub(r".*err --timeout \d+ ", "", x) for x in (self.dir / "called").read_text().splitlines()], ["--sni world.example 203.0.113.9 443"] * 2 + ["world.example 443"])

    @unittest.skipUnless(os.geteuid() == 0 and shutil.which("unshare"), "needs root to put a slow getent in place of the real one, seen by the program only")
    def test_a_name_that_is_looked_up_too_long(self):
        slow = self.dir / "getent"
        slow.write_text("#!/bin/sh\nexec sleep 20\n")
        slow.chmod(0o755)
        program = build('''for inner in [null, false] { try { api.get(api.client("http://slow.example", timeout = 1, retries = 0, inner = inner), "/") } catch e { print(str(e)) } }
try { http.request("GET", "http://slow.example/", timeout = 1) } catch e { print(str(e)) }
''', self.dir / "slow")
        done = subprocess.run(["unshare", "-m", "sh", "-c", 'mount --bind "$1" "$(readlink -f "$(command -v getent)")" && exec "$0"', program, slow], capture_output=True, text=True, timeout=60, env=self.env)
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 3, done.stdout + done.stderr)
        self.assertIn("std.api.timeout: the name slow.example could not be looked up in time", lines[0])
        for line in lines[1:]: self.assertRegex(line, r"cannot resolve the host name slow\.example: no answer within \d+ s, the name could not be looked up in time$")

    def test_from_the_world_into_the_house(self):
        """without a word about it a client that asks the world is not sent to this computer"""
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))
            own = s.getsockname()[0]
        except OSError: own = "127.0.0.1"
        finally: s.close()
        part = [int(x) for x in own.split(".")]
        if part[0] in (10, 127) or part[:2] == [192, 168] or part[0] == 172 and 16 <= part[1] < 32 or part[0] == 100: self.skipTest("this computer has no address of the world: NOT MEASURED")
        world = serve(own)
        self.addCleanup(world.server_close)
        self.addCleanup(world.shutdown)
        program = build('''for inner in [null, true] {
    try { print(api.get(api.client(cli.args()[0], inner = inner), "/go/302?to=" + cli.args()[1] + "/end")["status"]) } catch e { print(e.message) }
}
''', self.dir / "w")
        done = subprocess.run([program, f"http://{own}:{world.server_port}", f"http://127.0.0.1:{self.server.server_port}"], capture_output=True, text=True, timeout=60, env=self.env)
        self.assertIn("std.api.redirect: 127.0.0.1 is an address of this computer", done.stdout.splitlines()[0], done.stderr)
        self.assertEqual(done.stdout.splitlines()[1], "200")


if __name__ == "__main__":
    unittest.main()

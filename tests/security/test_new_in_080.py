"""Attacks on what is new since 0.7.0 (SECURITY_AUDIT_REPORT.md, section 0.8.0): std.archive, std.html, the parameters of web handlers, pages, tokens of ui.account, std.clib, parallel.map,
files.append_text, the debugger for editors and the server of the phone kit.  Loopback only, no real key: every "secret" here is made up.

Run:  cd tests/security && python3 -m unittest -v test_new_in_080      (YUMIC=... another compiler)"""
import binascii
import http.client
import json
import os
import random
import re
import socket
import struct
import subprocess
import sys
import time
import unittest
import urllib.parse
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sectool import ROOT, Work, compiler, limits  # noqa: E402

GB = 1 << 30
SECRET = "sk-made-up-123456"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def archive(entries):
    """a ZIP as an attacker writes it: (name, data, options)"""
    body = table = b""
    for name, data, o in entries:
        method = o.get("method", 0)
        packed = data if method == 0 else zlib.compress(data, 9)[2:-4]
        numbers = (0x800, method, 0, 33, o.get("crc", binascii.crc32(data)), len(packed), o.get("size", len(data)))
        local = o.get("local", name)
        at = len(body)
        body += b"PK\3\4" + struct.pack("<HHHHHIIIHH", 20, *numbers, len(local), 0) + local + packed
        table += b"PK\1\2" + struct.pack("<HHHHHHIIIHHHHHII", 0x314, 20, *numbers, len(name), 0, 0, 0, 0, o.get("mode", 0o100644) << 16, at) + name
    return body + table + b"PK\5\6" + struct.pack("<HHHHIIH", 0, 0, len(entries), len(entries), len(table), len(body), 0)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = Work()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def program(self, text, name):
        source = self.w.dir / (name + ".yus")
        source.write_text(text, encoding="utf-8")
        r = subprocess.run([str(compiler()), "build", str(source), "-o", str(self.w.dir / name), "--profile=v3"], capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return self.w.dir / name

    def run_it(self, program, *args, timeout=60, memory=4 * GB, **more):
        return subprocess.run([str(program), *map(str, args)], capture_output=True, text=True, timeout=timeout, cwd=self.w.dir, stdin=subprocess.DEVNULL,
                              preexec_fn=limits(address_space=memory), **more)


class Archives(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.exe = Base.program(cls("test_names"), 'try { print("unpacked", archive.unzip(cli.args()[0], cli.args()[1])) } catch e { print("refused:", e) }\n', "unpack")

    def unpack(self, data, before=None):
        home = self.w.dir / ("a%d" % random.randrange(1 << 60))
        (home / "in" / "out").mkdir(parents=True)
        (home / "x.zip").write_bytes(data)
        if before:
            before(home)
        r = self.run_it(self.exe, home / "x.zip", home / "in" / "out", memory=3 * GB)
        self.assertEqual(r.returncode, 0, r.stderr)
        files = sorted(str(p.relative_to(home)) for p in home.rglob("*") if not p.is_dir() and p.name != "x.zip")
        return r.stdout, files, home

    def test_names(self):
        for name in (b"../x", b"/x", b"C:x", b"a\\..\\..\\b", b"a/../../b", b"..", b"a\0b", b"a\x1b[2Jb", b"", b"a:b"):
            with self.subTest(name):
                said, files, _ = self.unpack(archive([(b"fine", b"1", {}), (name, b"evil", {})]))
                self.assertIn("refused:", said)
                self.assertNotIn("\x1b", said)
                self.assertEqual(files, [])                                          # nothing is written before the whole table was looked at

    def test_links_devices_and_two_of_one_name(self):
        for entries in ([(b"l", b"/etc", {"mode": 0o120777}), (b"l/p", b"evil", {})], [(b"f", b"", {"mode": 0o020666})], [(b"a", b"1", {}), (b"a", b"2", {})],
                        [(b"d/a", b"1", {}), (b"d//a", b"2", {})], [(b"a", b"1", {}), (b"./a", b"2", {})], [(b"a/", b"", {"mode": 0o40755}), (b"a", b"2", {})]):
            with self.subTest(entries):
                said, files, _ = self.unpack(archive(entries))
                self.assertIn("refused:", said)
                self.assertEqual(files, [])

    def test_links_that_are_there_already_are_not_followed(self):
        said, files, home = self.unpack(archive([(b"to/x", b"evil", {})]), lambda home: ((home / "other").mkdir(), (home / "in" / "out" / "to").symlink_to(home / "other")))
        self.assertIn("refused:", said)
        self.assertEqual(list((home / "other").iterdir()), [])
        said, files, home = self.unpack(archive([(b"file", b"new", {})]), lambda home: ((home / "keep").write_text("old"), (home / "in" / "out" / "file").symlink_to(home / "keep")))
        self.assertIn("unpacked 1", said)
        self.assertEqual((home / "keep").read_text(), "old")

    def test_bombs(self):
        zeros = b"0" * 30_000_000
        for entries in ([(b"a", b"0" * 300_000_000, {"method": 8})], [(b"%d" % i, zeros, {"method": 8}) for i in range(10)], [(b"a", zeros, {"method": 8, "size": 10})],
                        [(b"a", b"x", {"local": b"../b"})]):
            started = time.time()
            said, files, _ = self.unpack(archive(entries))
            self.assertIn("refused:", said)
            self.assertEqual(files, [])
            self.assertLess(time.time() - started, 10)

    def test_no_special_rights(self):
        _, _, home = self.unpack(archive([(b"tool", b"1", {"mode": 0o106755})]))
        self.assertEqual((home / "in/out/tool").stat().st_mode & 0o7000, 0)

    def test_damaged_archives_are_an_error(self):
        good, dice = archive([(b"a/b", b"hello" * 50, {"method": 8}), (b"c", b"1", {})]), random.Random(80)
        for _ in range(150):
            data = bytearray(good)
            for _ in range(dice.randint(1, 4)):
                data[dice.randrange(len(data))] = dice.randrange(256)
            said, files, home = self.unpack(bytes(data[:dice.choice((len(data), dice.randrange(len(data))))]))
            self.assertTrue(said.startswith(("unpacked", "refused:")), said)
            self.assertTrue(all(f.startswith("in/out/") for f in files), files)


class Pages(Base):
    def test_a_hostile_page_costs_no_more_than_its_length(self):
        # before SEC-24: 18 s, 13 s and minutes
        exe = self.program('''import std.html as html
let what = cli.args()[0]
let n = 200000
if what == "deep" { print(html.parse("<div>" * n).find("div").sort(fn(x) => 1)[0].tag) }
if what == "wall" { print(html.parse("<p><button>" + "<b>" * 400 + "<div>" * n).first("div").tag) }
if what == "items" { print(html.parse("<b>" * 499 + "<li>" * n).first("li").tag) }
if what == "close" { print(html.parse("<b>" * 499 + "</x>" * n).first("b").tag) }
if what == "attributes" { print(html.parse("<a " + "b c=1 " * n + ">").first("a").tag) }
if what == "select" { print(html.parse("<div>" * 490 + "<a>x</a>" * 5000).first("p div div div div a")) }
if what == "amp" { print(len(html.parse("&" * 1000000).text())) }
''', "hostile")
        for what, wanted in (("deep", "div"), ("wall", "div"), ("items", "li"), ("close", "b"), ("attributes", "a"), ("select", "null"), ("amp", "1000000")):
            with self.subTest(what):
                r = self.run_it(exe, what, timeout=10)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, wanted), r.stderr)

    def test_random_pages(self):
        exe = self.program('import std.html as html\nfor file in cli.args() { let page = html.parse(files.read_text(file)) ; page.text() ; page.find("p a, td > b, [x=1]") }\nprint("fine")\n', "random_pages")
        dice, pieces, names = random.Random(81), ["<", ">", "</", "<!--", "-->", "<!", "&", "&#", "&#x", ";", "\"", "'", "=", "/", " ", "p", "a", "td", "table", "li", "script", "title", "b", "ж", "x=1", "\0"], []
        for i in range(200):
            names.append(self.w.dir / ("r%d.html" % i))
            names[-1].write_text("".join(dice.choice(pieces) for _ in range(400)), encoding="utf-8")
        r = self.run_it(exe, *names)
        self.assertEqual((r.returncode, r.stdout), (0, "fine\n"), r.stderr)


SITE = '''import std.web as web
import std.ui as ui
import std.system as system
let app = web.app()
web.get(app, "/n/:id", fn(id: int, x: float = 1.0) => {"id": id, "x": x})
web.get(app, "/say", fn(q) => q)
web.get(app, "/page", fn(q) => web.page(ui.html(q, ui.column([ui.text(q), ui.link(q, "https://a.example/")]))))
web.post(app, "/p", fn(n: int, tags: list[str] = [], note = null) => {"n": n, "tags": tags})
web.post(app, "/fail", fn(token: str) => int(token))
web.websocket(app, "/ws", fn(c) { while true { if web.ws_receive(c) == null { return null } } })
web.run(app, int(system.getenv("P", "0")))
'''
JSON = {"Content-Type": "application/json"}


class Site(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.exe = Base.program(cls("test_types"), SITE, "site")

    def setUp(self):
        self.port = free_port()
        self.log = open(self.w.dir / "site.log", "w+")
        self.server = subprocess.Popen([str(self.exe)], env={"P": str(self.port)}, stdout=subprocess.DEVNULL, stderr=self.log)
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", self.port)).close()
                return
            except OSError:
                time.sleep(0.05)

    def tearDown(self):
        self.server.kill()
        self.server.wait()
        self.log.close()

    def ask(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request(method, path, body, headers or {})
            r = c.getresponse()
            return r.status, r.read().decode("utf-8", "replace"), dict(r.getheaders())
        finally:
            c.close()

    def test_types(self):
        for path in ("1e3", "0x10", "9" * 4000, "%D9%A1", "1_0", "true", "1.0", "%201"):
            self.assertEqual(self.ask("GET", "/n/" + path)[0], 404, path)
        for x in ("nan", "inf", "-inf", "1e999", ""):
            self.assertEqual(self.ask("GET", "/n/1?x=" + x)[0], 422, x)
        for query in ("", "?q=a&q=b", "?q[]=1"):
            self.assertEqual(self.ask("GET", "/say" + query)[0], 422, query)
        for body in ('{"n": "3"}', '{"n": true}', '{"n": 3.0}', '{"n": 1, "tags": [1]}', "[1]", "null"):
            self.assertEqual(self.ask("POST", "/p", body, JSON)[0], 422, body)
        for body in ('{"n": %s}' % ("9" * 250000), '{"n": 1e400}', '{"n": 1, "note": %s}' % ("[" * 3000 + "]" * 3000), "\xff"):
            self.assertEqual(self.ask("POST", "/p", body.encode("latin-1"), JSON)[0], 400, body[:20])
        self.assertEqual(self.ask("GET", "/n/7")[0], 200)

    def test_other_sites(self):
        for headers in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.ask("POST", "/p", '{"n": 1}', {**JSON, **headers})[0], 403, headers)
        self.assertEqual(self.ask("POST", "/p", '{"n": 1}', {"Content-Type": "text/plain"})[0], 415)
        upgrade = {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
        for origin, status in (("http://evil.example", 403), ("null", 403), ("http://127.0.0.1:%d" % self.port, 101)):
            with socket.create_connection(("127.0.0.1", self.port), 5) as s:
                s.sendall(("GET /ws HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nOrigin: %s\r\n" % (self.port, origin) + "".join("%s: %s\r\n" % h for h in upgrade.items()) + "\r\n").encode())
                self.assertIn(b" %d " % status, s.recv(100))

    def test_texts_of_visitors_stay_texts(self):
        evil = "</title></style></script>\n<script>alert(1)</script><style>x\" onclick=\"y"
        status, body, headers = self.ask("GET", "/page?q=" + urllib.parse.quote(evil))
        self.assertEqual(status, 200)
        self.assertNotIn("<script>alert", body)
        self.assertIsNone(re.search(r"<[a-z][^>]*onclick", body))
        status, body, headers = self.ask("GET", "/say?q=" + urllib.parse.quote(evil))
        self.assertTrue(headers["Content-Type"].startswith("text/plain"))
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_a_visitor_does_not_read_the_error(self):
        for headers in (JSON, {**JSON, "Accept": "application/json"}, {**JSON, "Accept": "text/html"}):
            status, body, _ = self.ask("POST", "/fail", json.dumps({"token": SECRET}), headers)
            self.assertEqual(status, 500)
            self.assertNotIn(SECRET, body)
            self.assertNotIn(".yus", body)

    def test_a_deeply_nested_body_does_not_end_the_server(self):
        # SEC-22: 20 KB ended the whole server before the parser asked how much of the stack is left
        for kind in ("[" * 10000 + "]" * 10000, '{"a":' * 10000 + "1" + "}" * 10000):
            self.assertEqual(self.ask("POST", "/p", '{"n": 1, "note": %s}' % kind, JSON)[0], 400)
        self.assertIsNone(self.server.poll())


class Tokens(Base):
    def test_the_token_goes_to_this_server_only(self):
        exe = self.program('let me = ui.account("/api/session")\nfor address in ["https://evil.example/x", "//evil.example/x", "http://127.0.0.1/x", "#x", ""] {\n    var refused = false\n'
                           '    try { me.ask("GET", address, fn(answer) { print("sent") }) } catch e { refused = true }\n    print(refused)\n}\n', "token")
        self.assertEqual(self.run_it(exe).stdout, "true\n" * 5)


class Errors(Base):
    def test_values_that_were_not_asked_for_are_not_printed(self):
        """an error names the thing that was asked for (a key, the text of int()), never the other values around it"""
        exe = self.program('''let settings = {"password": "%s"}
class User(name: str, password: str) { }
let u = User("a", "%s")
let what = cli.args()[0]
if what == "key" { print(settings["pasword"]) }
if what == "attribute" { print(settings.password) }
if what == "field" { print(u.pasword) }
if what == "type" { print(User("a", settings)) }
if what == "object" { throw u }
if what == "sum" { print(u.password + 1) }
if what == "json" { print(json.parse("{\\"password\\": \\"" + u.password)) }
if what == "open" { print(crypto.open("abc", u.password)) }
if what == "database" { database.open("postgres://u:" + u.password + "@127.0.0.1:1/x") }
if what == "request" { http.request("GET", "http://127.0.0.1:1/?key=" + u.password, null, {"Authorization": "Bearer " + u.password}) }
'''.replace("%s", SECRET), "errors")
        for what in ("key", "attribute", "field", "type", "object", "sum", "json", "open", "database", "request"):
            with self.subTest(what):
                r = self.run_it(exe, what, env={"YUMI_HINTS": "1", "PATH": "/usr/bin:/bin"})
                self.assertNotEqual(r.returncode, 0)
                self.assertNotIn(SECRET, r.stdout + r.stderr)


class Processes(Base):
    def test_workers_end_with_a_killed_program(self):
        exe = self.program('parallel.map(fn(i) => parallel.map(fn(j) => time.sleep(60), range(2), 2), range(2), 2)\n', "workers")

        def alive():
            return [p for p in Path("/proc").iterdir() if p.name.isdigit() and self.link(p / "exe") == str(exe)]
        p = subprocess.Popen([str(exe)])
        for _ in range(100):
            if len(alive()) == 7:
                break
            time.sleep(0.05)
        self.assertEqual(len(alive()), 7)
        p.kill()
        p.wait()
        for _ in range(100):
            if not alive():
                break
            time.sleep(0.05)
        self.assertEqual(alive(), [])

    @staticmethod
    def link(path):
        try:
            return os.readlink(path)
        except OSError:
            return ""

    def test_workers_do_not_share_their_random_numbers(self):
        exe = self.program('print(json.encode(parallel.map(fn(i) => [random.integer(1, 10 ** 12), crypto.token_hex(8)], range(8), 8)))\n', "dice")
        rows = json.loads(self.run_it(exe).stdout)
        self.assertEqual(len({r[0] for r in rows}), 8)
        self.assertEqual(len({r[1] for r in rows}), 8)

    def test_the_debugger_listens_to_nobody_else(self):
        tools = self.w.dir / "tools"
        tools.mkdir()
        for name, source in {"yumiscript": "cli/yumiscript.yus", "yumiscript-edit": "cli/edit.yus"}.items():
            subprocess.run([str(compiler()), "build", str(ROOT / "selfhost" / source), "-o", str(tools / name), "--profile=v3"], check=True, capture_output=True, timeout=600)
        p = subprocess.Popen([str(tools / "yumiscript"), "debug", "--dap"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
        time.sleep(1.5)
        mine = [q for q in Path("/proc").iterdir() if q.name.isdigit() and self.link(q / "exe").startswith(str(tools))]
        self.assertGreater(len(mine), 0)
        for q in mine:
            for fd in (q / "fd").iterdir():
                self.assertFalse(self.link(fd).startswith("socket:"), fd)
        p.stdin.close()
        p.wait(20)
        p.stdout.close()


class CLibraries(Base):
    def test_wrong_signatures_and_borders(self):
        exe = self.program('''import std.clib
let m = clib.open("m")
for name in ["../../x", "", "/etc/hostname"] { try { clib.open(name) ; print("OPEN") } catch e { print("refused") } }
for sign in ["", "cos", "cos(", "cos(float", "cos()float", "(float)->float", "cos(float)->", "cos(float) -> bytes", "nofn(int)", "cos(" + "int," * 40 + "int)", "cos(void)->float"] {
    try { m.function(sign) ; print("TAKEN " + sign) } catch e { print("refused") }
}
let b = clib.buffer(8)
for work in [fn() => clib.read(b, "int", 1), fn() => clib.read(b, "int", -1), fn() => clib.read(b, "int", 2 ** 62), fn() => clib.read(null, "int"), fn() => clib.buffer(-1), fn() => clib.buffer(2 ** 60), fn() => clib.write(b, "int", 8, 1)] {
    try { work() ; print("DONE") } catch e { print("refused") }
}
''', "borders")
        r = self.run_it(exe)
        self.assertEqual((r.returncode, r.stdout), (0, "refused\n" * 21), r.stderr)


class PhoneKit(Base):
    def test_only_its_own_pages(self):
        folder = self.w.dir / "pages"
        folder.mkdir()
        (folder / "app.html").write_text("app")
        (folder / "secret.html").write_text(SECRET)
        (self.w.dir / "secret.html").write_text(SECRET)
        exe = self.w.dir / "serve"
        subprocess.run([str(compiler()), "build", str(ROOT / "kits/phone/serve.yus"), "-o", str(exe), "--profile=v3"], check=True, capture_output=True, timeout=600)
        port = free_port()
        server = subprocess.Popen([str(exe), str(folder), "127.0.0.1", str(port)], stdout=subprocess.DEVNULL, preexec_fn=limits(address_space=2 * GB))

        def ask(data, wait=5):
            with socket.create_connection(("127.0.0.1", port), wait) as s:
                try:
                    s.sendall(data)
                    return s.recv(4000)
                except OSError:
                    return b""
        try:
            for _ in range(100):
                try:
                    socket.create_connection(("127.0.0.1", port)).close()
                    break
                except OSError:
                    time.sleep(0.05)
            for path in ("/secret", "/secret.html", "/../secret.html", "/app/../secret", "/%2e%2e/secret", "/%73ecret", "//secret"):
                self.assertNotIn(SECRET.encode(), ask(b"GET " + path.encode() + b" HTTP/1.1\r\n\r\n"), path)
            page = ask(b"GET / HTTP/1.1\r\nUser-Agent: iPhone OS 18_2\"><script>x</script> Version/1\"><b>\r\n\r\n")
            self.assertNotIn(b"<script>x", page)
            for data in (b"\n", b"\xff\xfe\r\n\r\n", b"GET\r\n\r\n", b"POST / HTTP/1.1\r\n\r\n", b"GET /" + b"a" * 20_000_000):
                ask(data)
            waiting = [socket.create_connection(("127.0.0.1", port), 5) for _ in range(300)]        # they say nothing: 10 s each
            self.assertIn(b"200 OK", ask(b"GET /app HTTP/1.1\r\n\r\n"))
            for s in waiting:
                s.close()
            self.assertIsNone(server.poll())
        finally:
            server.kill()
            server.wait()


class Append(Base):
    def test_a_new_file_keeps_the_mask_and_a_pipe_stays_a_pipe(self):
        exe = self.program('files.append_text(cli.args()[0], "x")\n', "append")
        file, pipe = self.w.dir / "new", self.w.dir / "pipe"
        subprocess.run(["sh", "-c", 'umask 077; "$0" "$1"', str(exe), str(file)], check=True)
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        os.mkfifo(pipe)
        reader = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)
        try:
            self.assertEqual(self.run_it(exe, pipe).returncode, 0)
            self.assertEqual(os.read(reader, 10), b"x")
        finally:
            os.close(reader)
        self.assertTrue(pipe.is_fifo())


class Editor(unittest.TestCase):
    def test_a_folder_that_is_not_trusted_starts_nothing(self):
        package = json.loads((ROOT / "editors/vscode/package.json").read_text(encoding="utf-8"))
        self.assertIs(package["capabilities"]["untrustedWorkspaces"]["supported"], False)
        self.assertIsNone(re.search(r"\beval\(|new Function|shell: *true|\bexec\(", re.sub(r"\.exec\(", "", (ROOT / "editors/vscode/extension.js").read_text(encoding="utf-8"))))


if __name__ == "__main__":
    unittest.main()

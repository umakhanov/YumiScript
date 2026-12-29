"""Attacks on what is new since 0.8.0 (SECURITY_AUDIT_REPORT.md, section 1.0): objects from JSON, a class as the body of a request, std.email, std.secrets, files.lines, json.save,
`yumiscript fix` and `yumiscript check`, the calls that lead to an error, keys of maps.  Loopback only, no real key, no real mail server: every "secret" here is made up.

Run:  cd tests/security && YUMI_TOOLS_DIR=DIRECTORY python3 -m unittest -v test_new_in_100      (YUMIC=... another compiler; without YUMI_TOOLS_DIR the tools are built)"""
import base64
import json
import os
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps"))
from sectool import ROOT, compiler  # noqa: E402
import test_new_in_080 as before  # noqa: E402

SECRET = before.SECRET
GB = 1 << 30
JSON = {"Content-Type": "application/json"}


class Objects(before.Base):
    """json.parse(text, Class): the text comes from a stranger"""

    def test_depth(self):
        # a class that holds itself lets the text decide how deep the reading goes; in the main program and in a green thread (2 MiB of stack)
        exe = self.program('''class Node(next: Node?) {}
fn deep(n) { return "{\\"next\\":" * n + "null" + "}" * n }
fn tried(name, f) { try { f() ; print(name, "done") } catch e { print(name, "refused") } }
for n in [100, 3000, 9000] {
    let text = deep(n)
    tried("main", fn() => json.parse(text, Node))
    tasks.gather([fn() => tried("thread", fn() => json.parse(text, Node))])
    tried("back", fn() {
        var node = Node(null)
        for i in range(n) { node = Node(node) }
        return json.encode(node)
    })
}
print("alive")
''', "depth")
        r = self.run_it(exe, timeout=120)
        self.assertEqual((r.returncode, r.stdout.splitlines()[:3], r.stdout.splitlines()[-1]), (0, ["main done", "thread done", "back done"], "alive"), r.stderr[-500:] + r.stdout)

    def test_deep_structs(self):
        # a struct is compared, printed and hashed by its fields
        exe = self.program('''struct Pair(a, b)
fn chain(n) {
    var p = Pair(0, 0)
    for i in range(n) { p = Pair(i, p) }
    return p
}
fn tried(name, f) { try { f() ; print(name, "done") } catch e { print(name, "refused") } }
for n in [int(cli.args()[0])] {
    let x = chain(n)
    let y = chain(n)
    for run in [fn(name, f) => tried(name, f), fn(name, f) => tasks.gather([fn() => tried(name, f)])] {
        run("equal", fn() => x == y)
        run("text", fn() => len(str(x)))
        run("key", fn() { var m = {}
            m[x] = 1
            return m[y] })
    }
}
print("alive")
''', "structs")
        r = self.run_it(exe, 128, timeout=120)                  # JSON goes no deeper than that
        self.assertEqual((r.returncode, r.stdout.splitlines()), (0, [w + " done" for w in ("equal", "text", "key")] * 2 + ["alive"]), r.stderr[-500:])
        r = self.run_it(exe, 1000000, timeout=120)              # only the program itself can make one like this: an error that nothing catches, no crash
        self.assertEqual((r.returncode, r.stderr.splitlines()[0]), (1, "YumiScript error: maximum nesting or recursion depth exceeded"))

    def test_size(self):
        exe = self.program('''class Item(name: str, n: int = 0, more: list[int] = []) {}
fn timed(f) {
    let from = time.monotonic()
    var said = ""
    try { f() } catch e { said = e.message }
    print(time.monotonic() - from < 5.0, len(said) < 500, "\\x1b" in said)
}
let many = "[" + ["{\\"name\\":\\"a\\"}"] .map(fn(x) => x)[0] + ",{\\"name\\":\\"a\\"}" * 200000 + "]"
timed(fn() => json.parse(many, [Item]))
timed(fn() => json.parse("{\\"" + "k" * 4000000 + "\\":1}", Item))
timed(fn() => json.parse("{\\"name\\":\\"a\\",\\"\\\\u001b[2J\\":1}", Item))
timed(fn() => json.parse("{\\"name\\":\\"a\\",\\"more\\":[" + "1," * 500000 + "\\"x\\"]}", Item))
''', "size")
        self.assertEqual(self.run_it(exe, timeout=120).stdout, "true true false\n" * 4)

    def test_types(self):
        exe = self.program('''enum Role { guest, admin }
class User(name: str, age: int, rate: float = 0.5, role: Role = Role.guest, tags: list[str] = [], extra: map[str, int] = {}) { var level = 1 }
for text in json.load("cases.json") { try { print("made", json.encode(json.parse(text, User))) } catch e { print(e.kind, e.message) } }
''', "types")
        cases = ['{"name": %s, "age": 1}' % x for x in ("1", "null", "[]", "{}", "true")] + ['{"name": "a", "age": %s}' % x for x in ("1.0", '"1"', "true", "1e2", "null")] + \
                ['{"name": "a", "age": 1, %s}' % x for x in ('"rate": "x"', '"rate": true', '"role": "root"', '"role": 1', '"tags": "a"', '"tags": [1]', '"extra": {"a": "b"}', '"_x": 1', '"made": 1', '"json": 1')] + ["[]", "1", '"x"', "null"]
        (self.w.dir / "cases.json").write_text(json.dumps(cases))
        lines = self.run_it(exe).stdout.splitlines()
        self.assertEqual(len(lines), len(cases))
        for case, line in zip(cases, lines):
            self.assertTrue(line.startswith("data std.json.parse: $"), (case, line))

    def test_circles_and_what_is_private(self):
        exe = self.program('''class Node(name) { var other = null }
class Vault(_key) {}
class User(name, _password) { var vault = null }
let a = Node("a")
let b = Node("b")
a.other = b
b.other = [a]
let u = User("ann", "%s")
for f in [fn() => json.encode(a), fn() => json.encode({"x": [Vault("%s")]}), fn() => json.encode(u), fn() => json.save("out.json", a), fn() => str(a), fn() => str(u), fn() => str([Vault("%s")])] {
    try { print(f()) } catch e { print(e.message) }
}
print(files.exists("out.json"))
''' % ((SECRET,) * 3), "circles")
        r = self.run_it(exe)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(SECRET, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "false")
        self.assertIn('{"name":"ann","vault":null}', r.stdout)


BODIES = '''class Node(name: str = "", next: Node? = null, marks: map[str, int] = {}) { var admin = false }
let app = web.app()
web.post(app, "/node", fn(node: Node) => {"admin": node.admin, "marks": len(node.marks)})
web.post(app, "/echo", fn(node: Node) => node)
web.post(app, "/count", fn(ids: list[int]) {
    var seen = {}
    for id in ids { seen[id] = true }
    return len(seen)
})
web.post(app, "/words", fn(req) => len(req["body"]))
web.limits(app, 4000000)
web.run(app, int(system.getenv("P", "0")))
'''


class Bodies(before.Site):
    """a class as the body of a request"""
    @classmethod
    def setUpClass(cls):
        before.Base.setUpClass.__func__(cls)
        cls.exe = before.Base.program(cls("test_bodies"), BODIES, "bodies")

    # the tests of the other site are not for this one
    test_types = test_other_sites = test_texts_of_visitors_stay_texts = test_a_visitor_does_not_read_the_error = test_a_deeply_nested_body_does_not_end_the_server = None

    def test_bodies(self):
        self.assertEqual(self.ask("POST", "/node", '{"name": "a"}', JSON)[0], 200)
        for more in ('"admin": true', '"next": {"admin": true}', '"next": {"next": {"admin": true}}', '"Admin": true', '"admin ": true', '"\\u0061dmin": true', '"admin": false, "admin": true'):
            status, body, _ = self.ask("POST", "/node", "{%s}" % more, JSON)
            self.assertEqual(status, 422, (more, body))
        for text, kind in (('{"name": "a"}', "text/plain"), ('{"name": "a"}', "application/xml"), ('{"name": "a"}', "")):
            self.assertIn(self.ask("POST", "/node", text, {"Content-Type": kind})[0], (415, 422), kind)
        for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.ask("POST", "/node", '{"name": "a"}', {**JSON, **headers})[0], 403)

    def test_the_name_of_a_field_is_text(self):
        evil = "<script>alert(1)</script>"
        for accept in ("text/html", "application/json", "*/*"):
            status, body, headers = self.ask("POST", "/node", json.dumps({evil: 1}), {**JSON, "Accept": accept})
            self.assertEqual(status, 422)
            if "html" in headers["Content-Type"]:
                self.assertNotIn("<script>alert", body)

    def test_depth(self):
        for depth in (50, 3000, 9000):
            for path in ("/node", "/echo"):
                status, body, _ = self.ask("POST", path, '{"next":' * depth + "{}" + "}" * depth, JSON)
                self.assertIn(status, (200, 400, 422, 500), body[:200])
                self.assertNotIn(".yus", body)
        self.assertEqual(self.ask("POST", "/node", "{}", JSON)[0], 200)
        self.assertIsNone(self.server.poll())

    def grows(self, ask):
        """how many times longer 2n keys take than n, the best of several tries: about 2 for a table that works, about 4 when every key looks at all the others"""
        took = []
        for n in (KEYS, 2 * KEYS):
            tries = []
            for _ in range(7):
                start = time.monotonic()
                self.assertEqual(ask(n), str(n))
                tries.append(time.monotonic() - start)
            took.append(min(tries))
        return took[1] / took[0], took

    def test_numbers_that_fall_into_one_place(self):
        """keys of a map chosen by a visitor (hash flood): `seen[id] = true` for the numbers of a body"""
        for step in ((1 << 20) + 7, 1 << 46):
            bodies = {n: json.dumps({"ids": [i * step for i in range(n)]}) for n in (KEYS, 2 * KEYS)}
            ratio, took = self.grows(lambda n: self.ask("POST", "/count", bodies[n], JSON)[1])
            self.assertLess(ratio, 3, (step, took))

    def test_no_distance_of_numbers_is_slow(self):
        """numbers with a power of two between them (ids of many services are made like that).  The place of a key is random for every process, so 150 processes try 28 distances each: with a weak
        mixing of the random number a few of the 4200 maps are many times slower than the others.  What takes long is measured again, so that a busy computer does not count"""
        program = '''import std.time as time
fn fill(step) {
    var ids = range(20000).map(fn(i) => i * step)
    let start = time.monotonic()
    var seen = {}
    for id in ids { seen[id] = true }
    return time.monotonic() - start
}
var took = []
for k in range(20, 48) { took.add(fill(2 ** k)) }
let order = took[:]
order.sort()
let usual = order[14]
var worst = 1.0
for k, t in took {
    if t > usual * 1.5 {
        var best = t
        for again in range(9) {
            let other = fill(2 ** (k + 20))
            if other < best { best = other }
        }
        if best / usual > worst { worst = best / usual }
    }
}
print(worst)
'''
        with tempfile.TemporaryDirectory(prefix="flood_") as d:
            Path(d, "main.yus").write_text(program)
            made = subprocess.run([str(compiler()), "build", "main.yus", "-o", "main", "--profile=v3"], cwd=d, capture_output=True, text=True, timeout=300)
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
            slow = [float(subprocess.run([d + "/main"], capture_output=True, text=True, check=True, timeout=300).stdout) for _ in range(150)]
            self.assertLess(max(slow), 2, sorted(slow)[-8:])

    def test_texts_that_fall_into_one_place(self):
        for words in (["%x" % (i * 65521) for i in range(2 * KEYS)], finder(self).flood_words(self)):
            for kind, write in (("application/json", lambda w: json.dumps(dict.fromkeys(w, 1))),):
                bodies = {n: write(words[:n]) for n in (KEYS, 2 * KEYS)}
                ratio, took = self.grows(lambda n: self.ask("POST", "/words", bodies[n], {"Content-Type": kind})[1])
                self.assertLess(ratio, 3, (kind, words[:2], took))


KEYS = 10000
def finder(case):
    """the program that looks for keys chosen against the hash of old versions.  It is not in the public copy; in the tree of the project its absence is an error"""
    if not Path(__file__).with_name("find_chosen_keys.py").exists():
        if (ROOT / "governance" / "internal").exists():
            case.fail("tests/security/find_chosen_keys.py is missing: this check may only be left out of the public copy")
        case.skipTest("find_chosen_keys.py is not published (it would find keys against servers built with 0.8.0 and before): NOT MEASURED here")
    import find_chosen_keys
    return find_chosen_keys


class NativeVM(unittest.TestCase):
    """the Rust VM has a map of its own, with another hash for whole numbers"""

    def test_numbers_that_fall_into_one_place(self):
        vm = os.environ.get("YUMI_NATIVE_VM") or shutil.which("yumiscript-native-vm")
        if not vm or not os.path.exists(vm):
            self.skipTest("no Rust VM (YUMI_NATIVE_VM): NOT MEASURED")
        with tempfile.TemporaryDirectory(prefix="flood_") as d:
            Path(d, "main.yus").write_text('''import std.time as time
import std.json as json
import std.files as files
fn fill(ids) {
    var best = 1000.0
    for turn in range(5) {
        let start = time.monotonic()
        var seen = {}
        for id in ids { seen[id] = true }
        let took = time.monotonic() - start
        if len(seen) == len(ids) and took < best { best = took }
    }
    return best
}
print(fill(json.parse(files.read_text("n.json"))), fill(json.parse(files.read_text("n2.json"))))
''')
            for n, name in ((KEYS, "n.json"), (2 * KEYS, "n2.json")):
                Path(d, name).write_text(json.dumps([finder(self).vm_number(i) for i in range(n)]))
            done = subprocess.run([vm, "run", "--max-steps", "100000000", "main.yus"], cwd=d, capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stderr[-500:])
            once, twice = map(float, done.stdout.split())
            self.assertLess(twice / once, 3, (once, twice))


class Letters(unittest.TestCase):
    """std.email with a server that attacks; the server of tests/apps/test_std_email.py is used"""
    @classmethod
    def setUpClass(cls):
        import test_std_email
        cls.mail = test_std_email
        cls.case = test_std_email.Email("test_a_short_letter")
        test_std_email.Email.setUpClass()
        cls.addClassCleanup(test_std_email.Email.tearDownClass)

    def tearDown(self):
        self.case.doCleanups()

    def test_no_header_and_no_recipient_from_a_text(self):
        server = self.case.server()
        for letter in ({"to": "ann@example.com\r\nBcc: eve@example.com"}, {"to": "Ann\nBcc: eve@example.com <ann@example.com>"}, {"to": "ann@example.com>\r\nRCPT TO:<eve@example.com"}, {"to": "<ann@example.com> SIZE=1"},
                       {"to": "ann@example.com,eve@example.com"}, {"to": "ann@example.com eve@example.com"}, {"to": "\"a\\\"b\"@example.com"}, {"subject": "Hi\r\nBcc: eve@example.com"}, {"subject": "Hi\0"}, {"reply_to": "a@b.example\nX: y"},
                       {"cc": ["bob@example.com\r"]}, {"files": [{"name": "a\r\nX: y", "data": [1]}]}, {"files": [{"name": "a", "data": [1], "mime": "text/plain\r\nX: y"}]}):
            said = self.case.send(server, letter)[0]
            self.assertTrue(said.startswith("std.email.send: "), (letter, said))
        self.assertEqual(server.letters, [])
        # what looks like the end of the letter, a boundary or a command stays text
        text = "a\r\n.\r\nMAIL FROM:<eve@example.com>\r\n.\r\n--yumiscript-\r\nBcc: eve@example.com\r\n"
        self.assertEqual(self.case.send(server, {"text": text, "html": text, "files": [{"name": "\"; filename=\"x.exe", "data": [46, 13, 10, 46]}, {"name": "../../etc/passwd", "data": [1]}], "to": "=?utf-8?q?x?= \" <ann@example.com>"}), ["sent"])
        self.assertEqual(len(server.letters), 1)
        self.assertEqual(server.letters[0][1], ["ann@example.com"])
        letter = self.case.read(server.letters[0][2])
        self.assertIsNone(letter["bcc"])
        self.assertEqual([a.addr_spec for a in letter["to"].addresses], ["ann@example.com"])
        self.assertEqual([p.get_filename() for p in letter.iter_attachments()], ["\"; filename=\"x.exe", "../../etc/passwd"])

    def test_the_words_of_the_server_are_no_commands(self):
        for rules in ({"RCPT": "550 \x1b[2J\x1b]0;evil\x07no"}, {"hello": "554 \x1b[31mno"}, {"hello": "\x1b[2J"}, {"MAIL": "550-a\r\n550 \x08\x08b"}):
            said = self.case.send(self.case.server(rules=rules))[0]
            self.assertTrue(said.startswith("std.email.send: "), said)
            self.assertFalse([c for c in said if ord(c) < 32 or ord(c) == 127], said)

    def test_endless_answers(self):
        for rules in ({"hello": "220-" + "x" * 200000}, {"EHLO": "\r\n".join(["250-x"] * 5000)}):
            start = time.monotonic()
            said = self.case.send(self.case.server(rules=rules), timeout=3)[0]
            self.assertTrue(said.startswith("std.email.send: "), said)
            self.assertLess(time.monotonic() - start, 20)

    def test_an_answer_before_the_tls_does_not_count(self):
        """whoever sits on the way puts his own offers behind "220 go on", still without TLS (the fault class of CVE-2011-0411): the client must not take them for words of the server behind the TLS"""
        context, trusted = self.case.certificate("127.0.0.1")
        outer = self

        class Server(self.mail.MailServer):
            def one(self, c):
                f = c.makefile("rb")
                c.sendall(b"220 imitator\r\n")
                f.readline()
                c.sendall(b"250-imitator\r\n250 STARTTLS\r\n")
                outer.assertEqual(f.readline().strip().upper(), b"STARTTLS")
                c.sendall(b"220 go on\r\n250-evil\r\n250 AUTH PLAIN\r\n235 fine\r\n250 ok\r\n250 ok\r\n354 go\r\n250 taken\r\n")
                with self.context.wrap_socket(c, server_side=True) as t:
                    g = t.makefile("rb")
                    self.talk.append(g.readline())
                    t.sendall(b"250-imitator\r\n250 SIZE 1000\r\n")          # the real server offers no sign-in
                    for line in g:
                        self.talk.append(line)
        server = Server("starttls", context)
        self.addCleanup(server.close)
        said = self.case.send(server, env={"YUMI_HELPER_DIR": self.case.helpers(), "SSL_CERT_FILE": str(trusted)}, tls="starttls", user="ann", password=self.mail.PASSWORD, timeout=5)[0]
        self.assertTrue(said.startswith("std.email.send: "), said)
        self.assertFalse([line for line in server.talk if b"AUTH" in line.upper()], server.talk)

    def test_old_tls_is_refused(self):
        context, trusted = self.case.certificate("127.0.0.1")
        context.minimum_version = ssl.TLSVersion.TLSv1
        try:
            context.maximum_version = ssl.TLSVersion.TLSv1_1
            context.set_ciphers("DEFAULT:@SECLEVEL=0")
        except (ValueError, ssl.SSLError):
            self.skipTest("this Python cannot speak TLS 1.1: NOT MEASURED")
        server = self.case.server("start", context)
        said = self.case.send(server, env={"YUMI_HELPER_DIR": self.case.helpers(), "SSL_CERT_FILE": str(trusted)}, tls="start", user="ann", password=self.mail.PASSWORD)[0]
        self.assertTrue(said.startswith("std.email.send: "), said)
        self.assertEqual(server.letters, [])


class Secrets(before.Base):
    def test_a_secret_is_in_no_text(self):
        value = 'pä"ss\\w/rd 1'
        exe = self.program('''let key = secrets.secret(%s)
class Holder(key) {}
struct Pair(name, key)
print(key, [key], {"k": key}, f"${key}", str(key), Pair("a", key), Holder(key))
for f in [fn() => json.encode(key), fn() => json.encode([key]), fn() => json.encode(Holder(key)), fn() => key + "x", fn() => int(key), fn() => key._value, fn() => {}[key], fn() => "a".split(key), fn() { throw key }, fn() { throw str(key) },
          fn() => testing.equal(key, 1), fn() => web.json({"k": key}), fn() => files.write_text("x", key), fn() => crypto.sha256(key)] {
    try { print("gives", f()) } catch e { print("error", e) }
}
let plain = secrets.reveal(key)
let user = "ann:"
for text in [plain, json.encode({"k": plain}), encoding.base64(encoding.utf8(plain)), "Basic " + encoding.base64(encoding.utf8(user + plain)), "Basic " + encoding.base64(encoding.utf8("a:" + plain)), "Basic " + encoding.base64(encoding.utf8("ab:" + plain + "\\n")),
             "https://a.example/?k=" + http.quote(plain)] {
    print(secrets.redact("x " + text + " y", [key]))
    try { secrets.assert_clean(text, [key]) ; print("CLEAN") } catch { }
    try { secrets.guard(fn() { throw text }, [key]) } catch e { print(e) }
}
print(secrets.redact("nothing here", [key]))
''' % json.dumps(value, ensure_ascii=False), "secrets")
        r = self.run_it(exe)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout + r.stderr
        self.assertNotIn("CLEAN", out)
        self.assertIn("nothing here", out)
        for front in ("", "a", "ab"):
            code = base64.b64encode((front + value).encode()).decode()
            self.assertNotIn(code[4:-4], out)
        for piece in (value, value[:6], json.dumps(value, ensure_ascii=False)[1:-1], "p%C3%A4"):
            self.assertNotIn(piece, out)
        self.assertGreaterEqual(out.count("***"), 14)


class Files(before.Base):
    def test_save_and_links(self):
        exe = self.program('try { json.save(cli.args()[0], {"new": true}) ; print("saved") } catch e { print(e.message) }\n', "save")
        home = self.w.dir / "save_home"
        home.mkdir()
        (home / "mine").write_text("old")
        (home / "link").symlink_to(home / "mine")
        self.assertEqual(self.run_it(exe, home / "link").stdout, "saved\n")
        self.assertEqual(((home / "mine").read_text(), (home / "link").is_symlink()), ("old", False))             # the link is replaced, what it led to stays
        self.assertEqual(self.run_it(exe, home / "new.json").stdout, "saved\n")
        self.assertEqual(stat.S_IMODE((home / "new.json").stat().st_mode), 0o600)
        self.assertNotEqual(self.run_it(exe, home / "nowhere" / "x").stdout, "saved\n")
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["link", "mine", "new.json"])                   # nothing half written lies around
        r = self.run_it(self.program('try { json.save("keep.json", [1, fn() => 1]) } catch { }\nprint(files.read_text("keep.json"))\n', "keep"), timeout=20) if (self.w.dir / "keep.json").write_text("[0]") else None
        self.assertEqual(r.stdout, "[0]\n")

    def test_lines_without_an_end(self):
        exe = self.program('''let from = time.monotonic()
var n = 0
try { for line in files.lines(cli.args()[0]) { n += 1 } ; print("lines", n) } catch e { print("error", e.message) }
print("alive", time.monotonic() - from < 40.0)
''', "endless")
        with open(self.w.dir / "one_line", "wb") as f:
            f.write(b"x" * 30_000_000)
        r = self.run_it(exe, self.w.dir / "one_line", timeout=60)
        self.assertEqual(r.stdout, "lines 1\nalive true\n", r.stderr)
        r = self.run_it(exe, "/dev/zero", timeout=60, memory=GB)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "alive true"), r.stdout + r.stderr)
        (self.w.dir / "bytes").write_bytes(b"a\n\xff\xfe\nb\n")
        self.assertIn("this is no text in UTF-8", self.run_it(exe, self.w.dir / "bytes").stdout)


class Tools(before.Base):
    """`yumiscript fix` and `yumiscript check` in a folder that somebody else made"""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        given = os.environ.get("YUMI_TOOLS_DIR")
        cls.bin = Path(given) if given else cls.w.dir / "bin"
        if not given:
            cls.bin.mkdir()
            for name, source in {"yumiscript": "cli/yumiscript.yus", "yumic": "yumic.yus", "yumiscript-edit": "cli/edit.yus", "yumiscript-vm": "vm/yumiscript_vm.yus"}.items():
                subprocess.run([str(compiler()), "build", str(ROOT / "selfhost" / source), "-o", str(cls.bin / name), "--profile=v3"], check=True, capture_output=True, timeout=600)

    def yumiscript(self, *args, cwd):
        return subprocess.run([str(self.bin / "yumiscript"), *map(str, args)], cwd=cwd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"})

    def test_links_do_not_lead_out(self):
        home = Path(tempfile.mkdtemp(dir=self.w.dir))
        old = 'import std.string\nprint(string.upper("a"))\n'
        (home / "outside").mkdir()
        (home / "outside" / "other.yus").write_text(old)
        project = home / "project"
        (project / "src").mkdir(parents=True)
        (project / "yumiscript.toml").write_text('[package]\nname = "x"\nversion = "1.0.0"\n')
        (project / "src" / "main.yus").write_text(old)
        (project / "src" / "main.yus").chmod(0o640)
        (project / "src" / "folder").symlink_to(home / "outside")
        (project / "src" / "file.yus").symlink_to(home / "outside" / "other.yus")
        for name in ("round", "round2"):
            (project / "src" / name).symlink_to(project)               # two ways back to the start: 2^40 folders for whoever follows them
        start = time.monotonic()
        self.assertEqual(self.yumiscript("check", cwd=project).returncode, 0)
        r = self.yumiscript("fix", "--write", cwd=project)
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((project / "src" / "main.yus").read_text(), 'print("a".upper())\n')
        self.assertEqual((home / "outside" / "other.yus").read_text(), old)
        self.assertTrue((project / "src" / "file.yus").is_symlink())
        self.assertEqual(stat.S_IMODE((project / "src" / "main.yus").stat().st_mode), 0o640)

    def test_no_commands_for_the_terminal(self):
        home = Path(tempfile.mkdtemp(dir=self.w.dir))
        (home / "a\x1b[2J.yus").write_text('import std.string\nprint(string.upper("\x1b]0;evil\x07"))\nprint(nothing_\x1b[31m)\n')
        for words in (("fix", "."), ("check", "a\x1b[2J.yus")):
            r = self.yumiscript(*words, cwd=home)
            self.assertNotIn("\x1b", r.stdout + r.stderr, words)
            self.assertNotIn("\x07", r.stdout + r.stderr, words)

    def test_a_file_that_cannot_be_written_stays_whole(self):
        home = Path(tempfile.mkdtemp(dir=self.w.dir))
        (home / "bytes.yus").write_bytes(b'import std.string\nprint(string.upper("\xff"))\n')
        r = self.yumiscript("fix", "--write", "bytes.yus", cwd=home)
        self.assertEqual((home / "bytes.yus").read_bytes(), b'import std.string\nprint(string.upper("\xff"))\n')
        self.assertEqual(r.returncode, 1)


class Peers(before.Base):
    """a server that never comes to an end: the program that asked it says so, with little memory and in short time"""
    def test_servers_without_an_end(self):
        exe = self.program('''import std.api as api
let c = api.client("http://127.0.0.1:" + cli.args()[0], timeout = 5, retries = 0)
try { print(api.get(c, "/early").status) } catch e { print(e) }
try { print(api.get(c, "/behind").status) } catch e { print(e) }
try {
    let s = api.stream(c, "/events")
    print(s.next(), len(s.data))
} catch e { print(e) }
''', "peers")
        answers = {b"/early": (b"", b"HTTP/1.1 103 Early Hints\r\n\r\n"), b"/behind": (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n", b"a: b\r\n"),
                   b"/events": (b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n", b"data: " + b"a" * 1000 + b"\n")}
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)

        def serve():
            while True:
                try:
                    peer, _ = listener.accept()
                except OSError:
                    return
                with peer:
                    first, again = answers[peer.recv(65536).split()[1]]
                    try:
                        peer.sendall(first)
                        for _ in range(100_000_000 // len(again) // 1000):
                            peer.sendall(again * 1000)
                    except OSError:
                        pass
        threading.Thread(target=serve, daemon=True).start()
        start = time.monotonic()
        done = self.run_it(exe, listener.getsockname()[1], timeout=60, memory=GB)
        self.assertEqual([line.split(": ", 1)[1] for line in done.stdout.splitlines()],
                         ["std.api.protocol: the server does not come to its answer", "std.api.protocol: too many lines behind the answer", "std.api.stream: an event is larger than 8388608 characters"], done.stderr)
        self.assertLess(time.monotonic() - start, 20)


class Calls(before.Base):
    def test_the_calls_name_no_value(self):
        exe = self.program('''fn login(token, password = "%s") {
    let user = null
    return user.name
}
class Shop(key) { fn open() { return login(self.key) } }
let shop = Shop("%s")
[1].map(fn(n) => shop.open())
''' % (SECRET, SECRET), "calls")
        r = self.run_it(exe)
        self.assertEqual(r.returncode, 1)
        self.assertIn("login called at", r.stderr)
        self.assertNotIn(SECRET, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

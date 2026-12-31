"""std.accounts (accounts and the pages of the owner), web.api (keys, limits, errors as JSON), web.run(workers = ...) and messages of bytes over WebSocket, 1.1: what they do and what somebody who means
harm gets.  Everything on 127.0.0.1.

Run:  cd tests/apps && python3 -m unittest -v test_accounts"""
import http.client
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import pg_server  # noqa: E402

SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")

SITE = r'''
let db = database.open("site.db")
let goods = database.model(db, "goods", {"name": "text unique", "price": "int > 0", "about": "text?", "hot": "bool = false", "weight": "float?", "api_token": "text = zz-hush", "cost": "int = 7", "made": "int = 1790000000"})
database.model(db, "private", {"what": "text"})
let orders = database.model(db, "orders", {"state": "text in new|sent = new", "paid": "bool = false"})
database.step(db, 1, "goods", fn(tx) { for i in range(1, 61) { database.insert(tx, "goods", {"name": f"Чай $i", "price": i, "about": if i == 5 { "<script>alert(1)</script>" } else { null }}) } })
database.step(db, 2, "orders", fn(tx) => database.insert(tx, "orders", {"paid": true}))
if cli.args().get(0) == "words" {
    accounts.start(web.app(), db)
    print(accounts.set_role("анна", "helper"), accounts.set_role("nobody", "admin"), accounts.set_password("АННА", "a new password"))
} else {
    let app = web.app()
    if cli.args().get(1) == "proxy" { web.trust_proxy(app) }
    accounts.start(app, db, home = "/my")
    accounts.admin(app, "/admin", db, {"goods": {"title": "Goods", "hide": ["cost"]}, "accounts": {}})
    accounts.admin(app, "/orders", db, [orders])
    let mine = web.group(app, "/my")
    accounts.only(mine)
    web.get(mine, "/", fn(req) => "hello " + accounts.who(req)["name"] + " " + accounts.who(req)["role"])
    web.post(mine, "/x", fn() => "done")
    let team = web.group(app, "/team")
    accounts.only(team, ["helper", "admin"])
    web.get(team, "/", fn() => "team")
    web.websocket(app, "/bytes", fn(conn) {
        while true {
            let got = web.ws_receive(conn)
            if got == null { return }
            if got is list { web.ws_send_bytes(conn, got.map(fn(b) => 255 - b)) } else { web.ws_send(conn, "text " + got) }
        }
    }, {"bytes": true})
    web.websocket(app, "/words", fn(conn) { while web.ws_receive(conn) != null { } })
    web.run(app, int(cli.args()[0]))
}
'''

API = r'''
let db = database.open("api.db")
let app = web.app()
let v1 = web.api(app, "/v1", keys = db, limit = 6, seconds = 60)
let inner = web.api(app, "/inner", keys = db)
web.get(inner, "/me", fn(req) => web.key(req))
let free = web.api(app, "/open", limit = 3)
web.get(v1, "/me", fn(req) => web.key(req))
web.get(v1, "/one/:id", fn(id: int) => web.found(null))
web.post(v1, "/sum", fn(a: int, b: int) => a + b)
web.get(v1, "/broken", fn() { throw "secret of the house" })
web.get(free, "/", fn() => "free")
web.get(app, "/outside", fn(req) => web.key(req))
web.openapi(app, "Test", "1")
let words = cli.args()
if words[0] == "key" { print(web.new_key(v1, if words[1] == "7" { 7 } else { words[1] }, "for " + words[1], if len(words) > 2 { float(words[2]) } else { null })) } else if words[0] == "list" { print(json.encode(web.keys(v1, 7))) } else if words[0] == "end" { print(web.end_key(v1, "bob", words[1]), web.end_key(v1, 7, words[1])) } else { web.run(app, int(words[0]), workers = int(words[1])) }
'''


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Visitor:
    """a browser with its cookies"""
    def __init__(self, port):
        self.port, self.jar = port, {}

    def ask(self, method, path, body=None, headers=None, form=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        hs = dict(headers or {})
        if self.jar:
            hs["Cookie"] = "; ".join("%s=%s" % one for one in self.jar.items())
        if form is not None:
            body, hs["Content-Type"] = urllib.parse.urlencode(form), "application/x-www-form-urlencoded"
        c.request(method, path, body, hs)
        r = c.getresponse()
        text = r.read().decode()
        for one in r.headers.get_all("Set-Cookie") or []:
            name, value = one.split(";")[0].split("=", 1)
            self.jar[name] = value
        c.close()
        self.headers = r.headers
        return r.status, r.headers.get("Location", ""), text

    def get(self, path, **more):
        return self.ask("GET", path, **more)

    def post(self, path, **form):
        return self.ask("POST", path, form=form)


class Base(unittest.TestCase):
    SOURCE = ""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="yumiscript-site-")
        cls.dir = Path(cls.temp.name)
        (cls.dir / "p.yus").write_text(cls.SOURCE)
        made = subprocess.run([str(SEED), "build", str(cls.dir / "p.yus"), "-o", str(cls.dir / "p"), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        assert made.returncode == 0, made.stdout + made.stderr

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="w-", dir=self.dir))

    def start(self, *more):
        self.port = free_port()
        self.log = open(self.work / "log.txt", "ab")
        p = subprocess.Popen([str(self.dir / "p"), str(self.port), *more], cwd=self.work, stdout=self.log, stderr=self.log)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), self.log.close()))
        end = time.monotonic() + 30
        while time.monotonic() < end:
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
                return p
            except OSError:
                time.sleep(0.05)
        self.fail("it does not listen: " + (self.work / "log.txt").read_text())

    def run_it(self, *words):
        r = subprocess.run([str(self.dir / "p"), *words], cwd=self.work, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout.strip()


class Site(Base):
    SOURCE = SITE

    def owner_word(self):
        """what the terminal shows to the one who started the site"""
        return re.findall(r"/register\?owner=([0-9a-f]{32})\n", (self.work / "log.txt").read_text())[-1]

    def test_the_link_of_the_owner(self):
        """the same link after a new start and in every process, none when there is an owner; of eight that come with it at once one gets the role"""
        p = self.start()
        word = self.owner_word()
        p.kill(); p.wait()
        self.start()
        self.assertEqual(self.owner_word(), word)
        visitors, codes = [Visitor(self.port) for _ in range(8)], []
        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda i: visitors[i].post("/register", name="Ann%d" % i, password="correct horse", owner=word)[0], range(8)))
        self.assertEqual(sorted(codes), [303] + [422] * 7)
        self.assertEqual(sum(v.get("/admin")[0] == 200 for v in visitors), 1)
        before = (self.work / "log.txt").read_text().count("/register?owner=")
        p = self.start()
        self.assertEqual((self.work / "log.txt").read_text().count("/register?owner="), before)

    def test_accounts(self):
        self.start()
        a, b = Visitor(self.port), Visitor(self.port)
        self.assertEqual(a.get("/my")[:2], (303, "/login?next=/my"))
        self.assertEqual(a.post("/my/x")[0], 401)
        # being the first makes nobody the owner: the page says where the link is, and a stranger who is quicker is a visitor like others
        self.assertIn("in the terminal", a.get("/register", headers={"Accept-Language": "en"})[2])
        early = Visitor(self.port)
        self.assertEqual(early.post("/register", name="Early", password="correct horse")[:2], (303, "/my"))
        self.assertEqual([early.get("/my")[2], early.get("/admin")[0]], ["hello Early user", 403])
        self.assertEqual(Visitor(self.port).post("/register", name="Guess", password="correct horse", owner="0" * 32)[0], 422)
        self.assertIn("works no more", a.get("/register?owner=" + "0" * 32, headers={"Accept-Language": "en"})[2])
        word = self.owner_word()
        self.assertIn("becomes the owner", a.get("/register?owner=" + word, headers={"Accept-Language": "en"})[2])
        for name, password in (("x", "long enough"), ("ok name", "short"), ("a" * 41, "long enough"), ("a\u202eb", "long enough")):
            self.assertEqual(a.post("/register", name=name, password=password)[0], 422)
        before = a.get("/login") and dict(a.jar)
        self.assertEqual(a.post("/register", name="Анна", password="correct horse", owner=word)[:2], (303, "/my"))
        # the link works once
        self.assertEqual(Visitor(self.port).post("/register", name="Second", password="correct horse", owner=word)[0], 422)
        self.assertNotEqual(before, a.jar)
        self.assertEqual(a.get("/my")[2], "hello Анна admin")
        # the same name in other letters is the same name
        self.assertEqual(b.post("/register", name=" аННа ", password="something else")[0], 422)
        self.assertEqual(b.post("/register", name="Bob", password="correct horse")[:2], (303, "/my"))
        self.assertEqual(b.get("/my")[2], "hello Bob user")
        self.assertEqual([b.get("/team")[0], b.get("/admin")[0], b.get("/admin/goods/1")[0], a.get("/team")[0]], [403, 403, 403, 200])
        self.assertEqual(b.post("/admin/goods/1/remove")[0], 403)
        # only an address of this site is gone to after the sign-in
        for bad in ("//evil.example", "https://evil.example", "/\\evil.example", "/\tevil", "javascript:alert(1)", "/%2f/evil.example", "/%5cevil.example"):
            self.assertEqual(Visitor(self.port).post("/login", name="анна", password="correct horse", next=bad)[:2], (303, "/my"), bad)
        self.assertEqual(Visitor(self.port).post("/login", name="анна", password="correct horse", next="/team/?a=1&b=2")[:2], (303, "/team/?a=1&b=2"))
        # a form of another site
        self.assertEqual(a.ask("POST", "/logout", form={}, headers={"Origin": "https://evil.example"})[0], 403)
        # a new password: this visitor stays, every other session ends
        other = Visitor(self.port)
        other.post("/login", name="Анна", password="correct horse")
        self.assertEqual(other.get("/my")[0], 200)
        self.assertEqual(a.post("/account", password="wrong", fresh="another horse")[0], 422)
        self.assertEqual(a.post("/account", password="correct horse", fresh="another horse")[0], 200)
        self.assertEqual([a.get("/my")[0], other.get("/my")[0]], [200, 303])
        # from a program of the owner; the role is read anew at every request
        self.assertEqual(self.run_it("words"), "true false true")
        self.assertEqual(a.get("/my")[0], 303)
        a.post("/login", name="анна", password="a new password")
        self.assertEqual([a.get("/my")[2], a.get("/team")[0], a.get("/admin")[0]], ["hello Анна helper", 200, 403])
        self.assertEqual(a.post("/logout")[:2], (303, "/login"))
        self.assertEqual(a.get("/my")[0], 303)

    def test_guessing(self):
        self.start()
        a = Visitor(self.port)
        a.post("/register", name="Ann", password="correct horse")
        g = Visitor(self.port)
        times = {}
        for name in ("Ann", "Nobody", "Ann", "Nobody"):
            at = time.monotonic()
            self.assertEqual(g.post("/login", name=name, password="wrong wrong")[0], 422)
            times.setdefault(name, []).append(time.monotonic() - at)
        # a name that does not exist costs the same work (the first of them makes the hash that is compared)
        self.assertGreater(times["Nobody"][1], times["Ann"][1] * 0.5)
        said = {g.post("/login", name=name, password="wrong wrong")[2].count("Wrong name or password") + g.post("/login", name=name, password="x")[2].count("Неверное имя") for name in ("Ann", "Nobody2")}
        self.assertEqual(len(said), 1)
        for _ in range(3):
            last = g.post("/login", name="Ann", password="wrong wrong")
        self.assertEqual(last[0], 429)
        self.assertEqual(g.post("/login", name="Ann", password="correct horse")[0], 429)
        self.assertEqual(g.post("/login", name="Ann" * 100, password="a" * 5000)[0], 422)
        self.assertNotIn("correct horse", (self.work / "log.txt").read_text())

    def guess(self, i, name="Ann", password="wrong wrong", **headers):
        hs = {k.replace("_", "-"): v for k, v in headers.items()}
        return Visitor(self.port).ask("POST", "/login", form={"name": name, "password": password}, headers=hs)[0]

    def test_guesses_at_the_same_moment(self):
        """SEC-59: the slow hash lets other requests run; thirty guesses sent at once are counted like thirty one after the other"""
        self.start()
        Visitor(self.port).post("/register", name="Ann", password="correct horse")
        with ThreadPoolExecutor(30) as pool:
            codes = list(pool.map(self.guess, range(30)))
        self.assertEqual([codes.count(422), codes.count(429)], [5, 25])

    def test_behind_a_proxy(self):
        """SEC-60: the program is told of the proxy: every visitor is counted for himself, one with IPv6 by his /64.  It is not told: nobody shuts the sign-in for all, and the log says what is missing"""
        p = self.start("proxy")
        Visitor(self.port).ask("POST", "/register", form={"name": "Ann", "password": "correct horse"}, headers={"X-Forwarded-For": "203.0.113.7"})
        codes = [self.guess(i, X_Forwarded_For=("2001:db8:0:1::%x" if i % 2 else "2001:0db8:0000:0001:0:0:%x:9") % i) for i in range(1, 9)]
        self.assertEqual(codes, [422] * 5 + [429] * 3)
        self.assertEqual(self.guess(0, X_Forwarded_For="2001:db8:0:2::1"), 422)
        self.assertEqual(self.guess(0, password="correct horse", X_Forwarded_For="203.0.113.7"), 303)
        self.assertEqual(self.guess(0, X_Forwarded_For="1.2.3.4,"), 422)
        p.kill(); p.wait()
        self.start()
        self.assertNotIn("trust_proxy", (self.work / "log.txt").read_text())
        for i in range(42):
            self.assertEqual(self.guess(i, name="n%d" % i, X_Forwarded_For="203.0.113.6"), 422)
        self.assertEqual(self.guess(0, password="correct horse", X_Forwarded_For="203.0.113.7"), 303)
        self.assertEqual((self.work / "log.txt").read_text().count("web.trust_proxy(app)"), 1)

    def test_names_that_look_the_same(self):
        self.start()
        for sign in "\u2060\ufeff\u00ad\u3164\u2066\u0085\u200b":
            self.assertEqual(Visitor(self.port).post("/register", name="An" + sign + "n", password="correct horse")[0], 422, repr(sign))

    def test_the_tables_of_the_owner(self):
        self.start()
        a = Visitor(self.port)
        a.post("/register", name="Ann", password="correct horse", owner=self.owner_word())
        self.assertIn("60", a.get("/admin")[2])
        page = a.get("/admin/goods?sort=id")[2]
        self.assertIn("Чай 1<", page)
        for hidden in ("api_token", "zz-hush", ">cost", "alert(1)<", "<script>alert"):
            self.assertNotIn(hidden, page)
        self.assertIn("Чай 60<", a.get("/admin/goods?sort=-price")[2])
        # both words anywhere in the texts of a row: fifteen names with a 1, and row 5, whose `about` holds alert(1)
        self.assertEqual(re.findall(r"\d+ / \d+, \d+ ", a.get("/admin/goods?q=%D0%A7%D0%90%D0%99+1")[2]), ["1 / 1, 16 "])
        self.assertIn("3 / 3, 60 ", a.get("/admin/goods?page=99")[2])
        # nothing but what was named; no order by what is not shown, no SQL
        self.assertEqual([a.get("/admin/private")[0], a.get("/admin/sqlite_master")[0], a.get("/admin/goods%22")[0], a.get("/admin/goods/999")[0]], [404] * 4)
        same = re.findall(r"Чай \d+", a.get("/admin/goods")[2])
        for sort in ("api_token", "-cost", "id;DROP TABLE goods", "id\" DESC--"):
            self.assertEqual(re.findall(r"Чай \d+", a.get("/admin/goods?sort=" + urllib.parse.quote(sort))[2]), same)
        self.assertIn("0 ", a.get("/admin/goods?q=zz-hush")[2].split(" / 1, ")[1][:3])
        # changing
        self.assertIn('value="Чай 5"', a.get("/admin/goods/5")[2])
        self.assertEqual(a.post("/admin/goods/5", name="Мёд", price="12", weight="1,5", hot="true", about="")[:2], (303, "/admin/goods"))
        page = a.get("/admin/goods/5")[2]
        for part in ('value="Мёд"', 'value="12"', 'value="1.5"'):
            self.assertIn(part, page)
        self.assertEqual(a.post("/admin/goods/5", api_token="stolen", cost="1", id="77")[0], 422)
        for form in ({"price": "many"}, {"price": ""}, {"price": "-4"}, {"name": "Чай 6"}, {"weight": "1e5"}):
            self.assertEqual(a.post("/admin/goods/5", **form)[0], 422, form)
        self.assertEqual(a.post("/admin/goods/new", name="New", price="3", about="", weight="", hot="", made="")[0], 303)
        self.assertIn("61 ", a.get("/admin/goods")[2])
        self.assertEqual(a.post("/admin/goods/61/remove")[:2], (303, "/admin/goods"))
        self.assertEqual(a.post("/admin/goods/61/remove")[0], 404)
        # a table of database.model: its choices and its yes and no are known
        page = a.get("/orders/orders/1")[2]
        self.assertIn('<option value="sent"', page)
        self.assertIn('<option value="true" selected', page)
        self.assertEqual(a.post("/orders/orders/1", state="lost")[0], 422)
        self.assertEqual(a.post("/orders/orders/1", state="sent", paid="false")[0], 303)
        self.assertIn(">нет<", a.get("/orders/orders")[2])
        # the accounts: no passwords, no new ones, only the role, and nobody shuts himself out
        Visitor(self.port).post("/register", name="Bob", password="correct horse")
        page = a.get("/admin/accounts")[2]
        self.assertIn("Bob", page)
        self.assertNotIn("password", page)
        self.assertEqual([a.get("/admin/accounts/new")[0], a.post("/admin/accounts/1", role="user")[0], a.post("/admin/accounts/1/remove")[0]], [403, 403, 403])
        self.assertEqual(a.post("/admin/accounts/2", role="helper", name="Ann", password="x")[0], 303)
        self.assertIn("helper", a.get("/admin/accounts")[2])
        log = (self.work / "log.txt").read_text()
        self.assertIn("admin: Ann changed goods 5: name, price", log)
        self.assertNotIn("Мёд", log)

    def test_bytes_over_websocket(self):
        self.start()

        def line(path):
            s = socket.create_connection(("127.0.0.1", self.port), 10)
            s.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, self.port)).encode())
            head = b""
            while b"\r\n\r\n" not in head:
                head += s.recv(1)
            self.assertIn(b"101", head)
            return s

        def frame(op, data):
            return bytes([128 | op, 128 | len(data), 0, 0, 0, 0]) + data
        s = line("/bytes")
        s.sendall(frame(2, bytes([0, 1, 255])) + frame(1, b"hi"))
        self.assertEqual(s.recv(5, socket.MSG_WAITALL), bytes([130, 3, 255, 254, 0]))
        self.assertEqual(s.recv(9, socket.MSG_WAITALL), bytes([129, 7]) + b"text hi")
        s.close()
        s = line("/words")                   # who has not asked for bytes gets none: 1003
        s.sendall(frame(2, b"abc"))
        self.assertEqual(s.recv(4, socket.MSG_WAITALL), bytes([136, 2]) + (1003).to_bytes(2, "big"))
        s.close()


class Api(Base):
    SOURCE = API

    def test_a_key_opens_its_own_api(self):
        """SEC-61: two APIs of one site keep their keys in one database"""
        self.start("1")
        key = {"X-API-Key": self.run_it("key", "7")}
        self.assertEqual([Visitor(self.port).get(path, headers=key)[0] for path in ("/v1/me", "/inner/me")], [200, 401])

    def test_keys_and_limits(self):
        key = self.run_it("key", "7")
        bob = self.run_it("key", "bob")
        short = self.run_it("key", "bob", "0.00001")
        self.assertRegex(key, r"^yk_[0-9a-f]{48}$")
        kept = b"".join(f.read_bytes() for f in self.work.glob("api.db*"))
        self.assertNotIn(key.encode(), kept)
        self.assertNotIn(key[3:].encode(), kept)
        self.start("1")
        v = Visitor(self.port)
        for headers in ({}, {"X-API-Key": "yk_" + "0" * 48}, {"Authorization": "Bearer "}, {"X-API-Key": "' OR 1=1 --"}, {"Authorization": "Basic " + key}):
            status, _, text = v.get("/v1/me", headers=headers)
            self.assertEqual([status, json.loads(text)["status"], v.headers["WWW-Authenticate"]], [401, 401, "Bearer"])
        time.sleep(1.1)
        self.assertEqual(v.get("/v1/me", headers={"X-API-Key": short})[0], 401)
        mine = {"Authorization": "Bearer " + key}
        said = json.loads(v.get("/v1/me", headers=mine)[2])
        self.assertEqual([said["owner"], said["name"]], [7, "for 7"])        # a number stays a number
        self.assertEqual([v.headers["RateLimit-Limit"], v.headers["RateLimit-Remaining"]], ["6", "5"])
        self.assertEqual(json.loads(v.get("/v1/one/3", headers=mine)[2])["error"], "Not Found")
        status, _, text = v.ask("POST", "/v1/sum", '{"a": "x"}', {**mine, "Content-Type": "application/json"})
        self.assertEqual([status, sorted(json.loads(text)["fields"])], [422, ["a", "b"]])
        status, _, text = v.get("/v1/broken", headers=mine)
        self.assertEqual(status, 500)
        self.assertNotIn("secret of the house", text)
        v.get("/v1/me", headers=mine)
        self.assertEqual(v.get("/v1/me", headers=mine)[0], 200)
        status, _, text = v.get("/v1/me", headers=mine)
        self.assertEqual([status, json.loads(text)["status"]], [429, 429])
        self.assertGreater(int(v.headers["Retry-After"]), 30)
        self.assertEqual(v.get("/v1/me", headers={"X-API-Key": bob})[0], 200)       # another key has its own count
        self.assertEqual([v.get("/open")[0] for _ in range(4)], [200, 200, 200, 429])
        self.assertEqual(v.get("/outside", headers=mine)[0], 500)
        spec = json.loads(v.get("/openapi.json")[2])
        self.assertEqual(spec["paths"]["/v1/me"]["get"]["security"], [{"bearer": []}])
        self.assertNotIn("security", spec["paths"]["/outside"]["get"])
        listed = json.loads(self.run_it("list"))
        self.assertEqual([len(listed), listed[0]["name"], listed[0]["used"] is not None], [1, "for 7", True])
        self.assertNotIn(key, json.dumps(listed))
        self.assertEqual(self.run_it("end", listed[0]["id"]), "false true")        # not by somebody else
        self.assertEqual(v.get("/v1/me", headers=mine)[0], 401)

    def test_several_processes(self):
        key = {"X-API-Key": self.run_it("key", "7")}
        p = self.start("3")

        def kids():
            rows = subprocess.run(["ps", "-o", "pid=,comm=", "--ppid", str(p.pid)], capture_output=True, text=True).stdout.splitlines()
            return [int(row.split()[0]) for row in rows if row.split()[1] == "p"]
        time.sleep(1)
        self.assertEqual(len(kids()), 3)
        got = []
        lock = threading.Lock()

        def ask():
            s = Visitor(self.port).get("/v1/me", headers=key)[0]
            with lock:
                got.append(s)
        all_of_them = [threading.Thread(target=ask) for _ in range(24)]
        [t.start() for t in all_of_them]
        [t.join() for t in all_of_them]
        self.assertEqual([got.count(200), got.count(429)], [6, 18])         # one limit for all processes
        gone = kids()[0]
        os.kill(gone, signal.SIGKILL)
        end = time.monotonic() + 10
        while time.monotonic() < end and (len(kids()) < 3 or gone in kids()):
            time.sleep(0.05)
        self.assertEqual(len(kids()), 3)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(20), 0)
        log = (self.work / "log.txt").read_text()
        self.assertEqual(log.count("http://127.0.0.1:"), 1)
        self.assertIn("exited with code -9; it is started again", log)
        self.assertEqual(kids(), [])


OUT_OF_TIME = r'''
let db = database.open(if len(cli.args()) > 1 { cli.args()[1] } else { "t.db" })
let t = database.model(db, "t", {"n": "int"})
let app = web.app()
web.timeout(app, 1)
fn spin() { while true { } }
web.get(app, "/add", fn() => database.insert(db, "t", {"n": 1}))
web.get(app, "/count", fn() => database.count(db, "t"))
web.get(app, "/hold", fn() {
    time.sleep(0.7)
    return "held"
})
web.get(app, "/sleep-in-tx", fn() => database.atomic(db, fn(tx) {
    database.insert(tx, "t", {"n": 2})
    time.sleep(5)
}))
web.get(app, "/spin-in-tx", fn() => database.atomic(db, fn(tx) {
    database.insert(tx, "t", {"n": 3})
    database.atomic(tx, fn(inner) {
        database.insert(inner, "t", {"n": 4})
        spin()
    })
}))
web.get(app, "/slow-query", fn() => database.query(db, "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c WHERE x < 400000000) SELECT count(*) AS n FROM c"))
web.get(app, "/greedy", fn() {
    let until = time.monotonic() + 0.8
    while time.monotonic() < until { database.count(db, "t") }
    return "done"
})
web.run(app, int(cli.args()[0]))
'''


class OutOfTime(Base):
    SOURCE = OUT_OF_TIME
    WHERE = ()              # where the database is, None of the words: a file

    def fresh(self):
        self.work = Path(tempfile.mkdtemp(prefix="w-", dir=self.dir))

    def outside(self):
        """what another program sees in the file, and may it write"""
        db = sqlite3.connect(self.work / "t.db", timeout=1, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            return [n for (n,) in db.execute("SELECT n FROM t ORDER BY id")]
        finally:
            db.close()

    def test_the_time_ends_inside_of_a_transaction(self):
        """SEC-57: the transaction is taken back and the connection is free: what others write afterwards is in the file, and nobody waits for a request that is over"""
        for path in ("/sleep-in-tx", "/spin-in-tx", "/slow-query"):
            with self.subTest(path):
                self.fresh()
                p = self.start(*self.WHERE)
                self.assertEqual(Visitor(self.port).get("/add")[0], 200)
                self.assertEqual(Visitor(self.port).get(path)[0], 504)
                self.assertEqual(self.outside(), [1])
                # (requests beside each other: each has a green thread of its own number)
                with ThreadPoolExecutor(8) as pool:
                    held = [pool.submit(Visitor(self.port).get, "/hold") for _ in range(3)]
                    codes = list(pool.map(lambda i: Visitor(self.port).get("/add")[0], range(5)))
                    self.assertEqual([one.result()[0] for one in held], [200] * 3)
                self.assertEqual(codes, [200] * 5)
                self.assertEqual(self.outside(), [1] * 6)
                p.kill(); p.wait()

    def test_no_request_keeps_the_database_for_itself(self):
        """SEC-58: a request with question after question does not hold back one that has a single one"""
        self.start(*self.WHERE)
        with ThreadPoolExecutor(3) as pool:
            greedy = [pool.submit(Visitor(self.port).get, "/greedy") for _ in range(2)]
            time.sleep(0.1)
            self.assertEqual(Visitor(self.port).get("/count")[0], 200)
            self.assertFalse(any(one.done() for one in greedy), "the short request was answered only after the long ones")
            self.assertEqual([one.result()[0] for one in greedy], [200, 200])


@unittest.skipIf(pg_server.available() is not None, str(pg_server.available()))
class OutOfTimePostgres(OutOfTime):
    """the same with PostgreSQL"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = pg_server.TempPostgres()
        cls.addClassCleanup(cls.server.__exit__, None, None, None)
        cls.server.__enter__()

    def setUp(self):
        super().setUp()
        self.fresh()

    def fresh(self):
        self.WHERE = (self.server.create_database("t%d" % time.monotonic_ns()),)

    def outside(self):
        import psycopg
        with psycopg.connect(self.WHERE[0]) as db:
            db.execute("SET lock_timeout = '1s'")
            db.execute("LOCK TABLE t IN ACCESS EXCLUSIVE MODE")
            rows = [n for (n,) in db.execute("SELECT n FROM t ORDER BY id")]
            db.rollback()
        return rows


if __name__ == "__main__":
    unittest.main()

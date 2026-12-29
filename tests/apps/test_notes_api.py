"""End-to-end tests of examples/apps/notes_api (REST + SQLite + static site as one native ELF) over 127.0.0.1.

Run:  YUMI_NATIVE_VM=/path/to/rust/yumiscript python3 -m unittest discover -s tests/apps -p 'test_notes_api.py' -v
Python is only the client and the oracle (urllib / raw sockets talk to the native server; sqlite3 reads the database file).
Needs the yhp-sqlite helper (gcc + libsqlite3.a, built by experiments/syslib/helpers/build.sh); otherwise SKIPPED with the reason."""
import json
import shutil
import socket
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import appsupport as A

APP = "examples/apps/notes_api/notes_api.yus"
SECRET = b"SECRET-OUTSIDE-THE-PUBLIC-DIRECTORY"
BIN = bytes(range(256)) * 40


def call(base, method, path, body=None, headers=None, raw_json=True):
    data = None
    h = dict(headers or {})
    if body is not None:
        if isinstance(body, (dict, list)) or (raw_json and not isinstance(body, (bytes, str))):
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        else:
            data = body if isinstance(body, bytes) else body.encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def jcall(base, method, path, body=None, headers=None):
    st, h, b = call(base, method, path, body, headers)
    return st, h, (json.loads(b) if b else None)


def raw_get(port, target):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(b"GET " + target + b" HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")      # the server keeps connections alive by default; read until it closes
    out = b""
    while True:
        c = s.recv(65536)
        if not c:
            break
        out += c
    s.close()
    head, _, body = out.partition(b"\r\n\r\n")
    return int(head[9:12]), head, body


class NotesBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helpers = A.helper_dir()
        cls.elf = A.build(APP)
        cls.tmp = Path(tempfile.mkdtemp(prefix="notes_api_"))
        site = cls.tmp / "site"
        pub = site / "public"
        (pub / "css").mkdir(parents=True)
        (pub / "sub").mkdir()
        (site / "secret.txt").write_bytes(SECRET)
        shutil.copy(A.ROOT / "tests/fixtures/static_site/index.html", pub / "index.html")
        shutil.copy(A.ROOT / "tests/fixtures/static_site/css/style.css", pub / "css" / "style.css")
        (pub / "sub" / "index.html").write_text("<h1>sub</h1>")
        (pub / "sub" / "page.txt").write_text("page")
        (pub / ".hidden").write_text("dotfile")
        (pub / "big.bin").write_bytes(BIN)
        (pub / "ünï.txt").write_text("unicode name")
        cls.pub = pub
        cls.db = cls.tmp / "notes.db"
        cls.srv = cls.start()
        cls.base = cls.srv.base

    @classmethod
    def start(cls, db=None, extra=()):
        return A.Server(cls.elf, ["--port", 0, "--db", db or cls.db, "--public", cls.pub, "--max-body", 4096, "--timeout-ms", 1500, *extra],
                        env={"YUMI_HELPER_DIR": str(cls.helpers)}, cwd=str(cls.tmp))

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()
        shutil.rmtree(cls.tmp, True)


class TestRest(NotesBase):
    def test_00_health_and_empty_list(self):
        st, h, b = jcall(self.base, "GET", "/health")
        self.assertEqual((st, b), (200, {"ok": True}))
        st, h, b = jcall(self.base, "GET", "/api/notes")
        self.assertEqual((st, b), (200, {"notes": [], "total": 0}))

    def test_crud_cycle(self):
        st, h, note = jcall(self.base, "POST", "/api/notes", {"title": "First", "body": "hello\nworld"})
        self.assertEqual(st, 201)
        self.assertEqual(h["Location"], "/api/notes/%d" % note["id"])
        self.assertEqual((note["title"], note["body"]), ("First", "hello\nworld"))
        self.assertEqual(note["created_at"], note["updated_at"])
        nid = note["id"]
        self.assertEqual(jcall(self.base, "GET", "/api/notes/%d" % nid)[2], note)
        st, h, upd = jcall(self.base, "PUT", "/api/notes/%d" % nid, {"title": "Renamed", "body": "new"})
        self.assertEqual((st, upd["title"], upd["body"]), (200, "Renamed", "new"))
        st, h, upd = jcall(self.base, "PATCH", "/api/notes/%d" % nid, {"body": "patched"})
        self.assertEqual((st, upd["title"], upd["body"]), (200, "Renamed", "patched"))
        st, h, b = call(self.base, "DELETE", "/api/notes/%d" % nid)
        self.assertEqual((st, b), (204, b""))
        self.assertEqual(jcall(self.base, "GET", "/api/notes/%d" % nid)[0], 404)
        self.assertEqual(jcall(self.base, "DELETE", "/api/notes/%d" % nid)[0], 404)
        self.assertEqual(jcall(self.base, "PUT", "/api/notes/%d" % nid, {"title": "x"})[0], 404)

    def test_unicode_and_special_characters(self):
        title = "Заметка 中 😀 \"quoted\" \\ back"
        body = "строка1\nстрока2\ttab <b>html</b> 'single'"
        st, h, note = jcall(self.base, "POST", "/api/notes", {"title": title, "body": body})
        self.assertEqual(st, 201)
        self.assertEqual(jcall(self.base, "GET", "/api/notes/%d" % note["id"])[2]["title"], title)
        self.assertEqual(jcall(self.base, "GET", "/api/notes/%d" % note["id"])[2]["body"], body)

    def test_list_pagination_and_search(self):
        ids = []
        for i in range(7):
            ids.append(jcall(self.base, "POST", "/api/notes", {"title": "page%d" % i, "body": "pagetext"})[2]["id"])
        jcall(self.base, "POST", "/api/notes", {"title": "100% sure", "body": "a_b"})
        jcall(self.base, "POST", "/api/notes", {"title": "1000 sure", "body": "axb"})
        st, h, r = jcall(self.base, "GET", "/api/notes?q=page&limit=3&offset=2")
        self.assertEqual(st, 200)
        self.assertEqual(r["total"], 7)
        self.assertEqual([n["title"] for n in r["notes"]], ["page2", "page3", "page4"])
        # LIKE wildcards in the query are literal characters
        self.assertEqual([n["title"] for n in jcall(self.base, "GET", "/api/notes?q=" + urllib.parse.quote("100%"))[2]["notes"]], ["100% sure"])
        self.assertEqual([n["body"] for n in jcall(self.base, "GET", "/api/notes?q=a_b")[2]["notes"]], ["a_b"])
        self.assertEqual(jcall(self.base, "GET", "/api/notes?q=" + urllib.parse.quote("nothing at all"))[2]["total"], 0)
        # limit is capped at 200
        self.assertLessEqual(len(jcall(self.base, "GET", "/api/notes?limit=100000")[2]["notes"]), 200)
        for bad in ("limit=abc", "limit=-1", "offset=x", "limit=1.5", "limit=99999999999999999999"):
            self.assertEqual(jcall(self.base, "GET", "/api/notes?" + bad)[0], 400, bad)

    def test_sql_injection_is_inert(self):
        evil = "x'); drop table notes; --"
        st, h, note = jcall(self.base, "POST", "/api/notes", {"title": evil, "body": evil})
        self.assertEqual(st, 201)
        self.assertEqual(jcall(self.base, "GET", "/api/notes?q=" + urllib.parse.quote(evil))[2]["total"], 1)
        for path in ("/api/notes/1%20or%201=1", "/api/notes/1;drop%20table%20notes", "/api/notes/1'"):
            self.assertEqual(jcall(self.base, "GET", path)[0], 404, path)
        self.assertGreaterEqual(jcall(self.base, "GET", "/api/notes")[2]["total"], 1)

    def test_validation_errors(self):
        b = self.base
        self.assertEqual(jcall(b, "POST", "/api/notes", {"body": "no title"})[0], 400)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": 5})[0], 400)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": ""})[0], 400)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": "   "})[0], 400)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": "x" * 201})[0], 400)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": "x" * 200})[0], 201)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": "t", "body": 5})[0], 400)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": "t", "body": "y" * 3000})[0], 201)
        self.assertEqual(jcall(b, "POST", "/api/notes", {"title": "t", "body": None})[0], 400)
        self.assertEqual(jcall(b, "POST", "/api/notes", ["not", "an", "object"])[0], 400)
        self.assertEqual(call(b, "POST", "/api/notes", b"{not json", {"Content-Type": "application/json"})[0], 400)
        self.assertEqual(call(b, "POST", "/api/notes", b"", {"Content-Type": "application/json"})[0], 400)
        self.assertEqual(call(b, "POST", "/api/notes", b'{"title":"x"}', {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(call(b, "POST", "/api/notes", b'{"title":"x"}')[0], 415)
        nid = jcall(b, "POST", "/api/notes", {"title": "valid"})[2]["id"]
        self.assertEqual(jcall(b, "PATCH", "/api/notes/%d" % nid, {})[0], 400)
        self.assertEqual(jcall(b, "PATCH", "/api/notes/%d" % nid, {"title": ""})[0], 400)
        self.assertEqual(jcall(b, "PUT", "/api/notes/%d" % nid, {"body": "no title"})[0], 400)

    def test_errors_are_json(self):
        st, h, b = jcall(self.base, "GET", "/api/notes/999999")
        self.assertEqual(st, 404)
        self.assertEqual(h["Content-Type"], "application/json")
        self.assertIn("error", b)

    def test_wrong_methods_and_unknown_resources(self):
        st, h, b = jcall(self.base, "DELETE", "/api/notes")
        self.assertEqual((st, h["Allow"]), (405, "GET, POST"))
        st, h, b = jcall(self.base, "POST", "/api/notes/1", {"title": "x"})
        self.assertEqual((st, h["Allow"]), (405, "GET, PUT, PATCH, DELETE"))
        for p in ("/api", "/api/", "/api/other", "/api/notes/abc", "/api/notes/-1", "/api/notes/" + "9" * 40, "/api/notes/1/2"):
            self.assertEqual(jcall(self.base, "GET", p)[0], 404, p)

    def test_body_over_limit_is_413_and_server_survives(self):
        st, h, b = call(self.base, "POST", "/api/notes", json.dumps({"title": "t", "body": "z" * 5000}).encode(), {"Content-Type": "application/json"})
        self.assertEqual(st, 413)
        self.assertEqual(jcall(self.base, "GET", "/health")[0], 200)

    def test_zz_database_file_is_valid_and_matches_the_api(self):
        api = jcall(self.base, "GET", "/api/notes?limit=200")[2]
        con = sqlite3.connect(self.db)
        try:
            self.assertEqual(con.execute("pragma integrity_check").fetchone()[0], "ok")
            rows = con.execute("select id, title, body from notes order by id").fetchall()
        finally:
            con.close()
        self.assertEqual(rows, [(n["id"], n["title"], n["body"]) for n in api["notes"]])
        self.assertEqual(len(rows), api["total"])
        self.assertTrue(any(t == "x'); drop table notes; --" for _, t, _ in rows))


class TestPersistence(NotesBase):
    def test_data_survives_a_restart(self):
        st, h, note = jcall(self.base, "POST", "/api/notes", {"title": "persist me", "body": "ü"})
        self.srv.close()
        self.__class__.srv = self.start()
        self.__class__.base = self.srv.base
        self.assertEqual(jcall(self.base, "GET", "/api/notes/%d" % note["id"])[2]["title"], "persist me")
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("select body from notes where id = ?", (note["id"],)).fetchone()[0], "ü")
        con.close()
        new = jcall(self.base, "POST", "/api/notes", {"title": "after restart"})[2]
        self.assertGreater(new["id"], note["id"])


class TestStaticSite(NotesBase):
    def test_index_and_assets(self):
        st, h, b = call(self.base, "GET", "/")
        self.assertEqual(st, 200)
        self.assertEqual(h["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(b, (self.pub / "index.html").read_bytes())
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        st, h, b = call(self.base, "GET", "/index.html")
        self.assertEqual(st, 200)
        st, h, b = call(self.base, "GET", "/css/style.css")
        self.assertEqual((st, h["Content-Type"]), (200, "text/css; charset=utf-8"))
        self.assertEqual(b, (self.pub / "css" / "style.css").read_bytes())

    def test_shipped_site_files_are_served_unchanged(self):
        root = A.ROOT / "tests/fixtures/static_site"
        # a second instance on the shipped directory
        srv = A.Server(self.elf, ["--port", 0, "--db", self.tmp / "shipped.db", "--public", root], env={"YUMI_HELPER_DIR": str(self.helpers)})
        try:
            for p in ("index.html", "css/style.css", "js/app.js"):
                st, h, b = call(srv.base, "GET", "/" + p)
                self.assertEqual((st, b), (200, (root / p).read_bytes()), p)
            self.assertEqual(call(srv.base, "GET", "/js/app.js")[1]["Content-Type"], "text/javascript; charset=utf-8")
        finally:
            srv.close()

    def test_binary_file_is_exact(self):
        st, h, b = call(self.base, "GET", "/big.bin")
        self.assertEqual((st, b), (200, BIN))
        self.assertEqual(h["Content-Type"], "application/octet-stream")
        self.assertEqual(h["Content-Length"], str(len(BIN)))

    def test_head(self):
        st, h, b = call(self.base, "HEAD", "/css/style.css")
        self.assertEqual((st, b), (200, b""))
        self.assertGreater(int(h["Content-Length"]), 100)

    def test_directories(self):
        st, h, b = call(self.base, "GET", "/sub/")
        self.assertEqual((st, b), (200, b"<h1>sub</h1>"))
        # no slash: a redirect (urllib follows it)
        raw = raw_get(self.srv.port, b"/sub")
        self.assertEqual(raw[0], 301)
        self.assertIn(b"Location: /sub/", raw[1])
        self.assertEqual(call(self.base, "GET", "/sub")[2], b"<h1>sub</h1>")
        self.assertEqual(call(self.base, "GET", "/sub/page.txt")[2], b"page")

    def test_not_found_and_methods(self):
        self.assertEqual(call(self.base, "GET", "/nope.html")[0], 404)
        self.assertEqual(call(self.base, "GET", "/css/")[0], 404)
        st, h, b = call(self.base, "POST", "/index.html", b"x")
        self.assertEqual((st, h["Allow"]), (405, "GET, HEAD"))

    def test_unicode_file_name(self):
        st, h, b = call(self.base, "GET", "/%C3%BCn%C3%AF.txt")
        self.assertEqual((st, b), (200, b"unicode name"))

    def test_dotfiles_are_hidden(self):
        for p in (b"/.hidden", b"/%2ehidden", b"/sub/.git/config", b"/.env"):
            st, head, body = raw_get(self.srv.port, p)
            self.assertEqual(st, 404, p)
            self.assertNotIn(b"dotfile", body)

    def test_path_traversal_never_leaks(self):
        attempts = [
            b"/../secret.txt", b"/%2e%2e/secret.txt", b"/%2E%2E/secret.txt", b"/..%2fsecret.txt", b"/%2e%2e%2fsecret.txt",
            b"/css/../../secret.txt", b"/css/%2e%2e/%2e%2e/secret.txt", b"/sub/../../secret.txt", b"/....//secret.txt",
            b"/%5c..%5csecret.txt", b"/..%5csecret.txt", b"/..\\secret.txt", b"/%252e%252e/secret.txt", b"/%2e%2e%5csecret.txt",
            b"//secret.txt", b"///etc/passwd", b"/etc/passwd", b"/../../../../../../etc/passwd", b"/%2e%2e/%2e%2e/%2e%2e/%2e%2e/etc/passwd",
            b"/%00", b"/index.html%00.png", b"/..%00/secret.txt", b"/%c0%ae%c0%ae/secret.txt", b"/%e0%80%ae%e0%80%ae/secret.txt",
            b"/css/..%2f..%2fsecret.txt", b"/.%2e/secret.txt", b"/%2e./secret.txt", b"/..;/secret.txt", b"/..?/secret.txt",
        ]
        for target in attempts:
            st, head, body = raw_get(self.srv.port, target)
            self.assertIn(st, (400, 403, 404), (target, st))
            self.assertNotIn(SECRET, body, target)
            self.assertNotIn(b"root:x:", body, target)
        # relative path inside the root that normalises to something inside is fine
        self.assertEqual(raw_get(self.srv.port, b"/./css/./style.css")[0], 200)
        self.assertEqual(raw_get(self.srv.port, b"/css//style.css")[0], 200)
        self.assertEqual(jcall(self.base, "GET", "/health")[0], 200)

    def test_known_status_codes_for_traversal_classes(self):
        self.assertEqual(raw_get(self.srv.port, b"/../secret.txt")[0], 403)
        self.assertEqual(raw_get(self.srv.port, b"/%2e%2e%2fsecret.txt")[0], 403)
        self.assertEqual(raw_get(self.srv.port, b"/%5c..%5csecret.txt")[0], 403)
        self.assertEqual(raw_get(self.srv.port, b"/%252e%252e/secret.txt")[0], 404)


class TestPage(unittest.TestCase):
    """the page of the program itself (page.yus), when --public has no index.html"""
    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="notes_page_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.srv = A.Server(A.build(APP), ["--port", 0, "--db", tmp / "n.db", "--public", tmp], env={"YUMI_HELPER_DIR": str(A.helper_dir())}, cwd=str(tmp))
        self.addCleanup(self.srv.close)
        self.base = self.srv.base

    def post(self, path, **form):
        headers = form.pop("headers", {})
        return call(self.base, "POST", path, urllib.parse.urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded", **headers})

    def test_forms_refuse_other_sites_and_wrong_values(self):
        self.assertEqual(self.post("/notes", title="x", headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.post("/notes/abc/delete")[0], 404)
        self.assertEqual(call(self.base, "GET", "/notes")[0], 405)
        st, _, body = self.post("/notes", title="", body="kept <b>")
        self.assertEqual(st, 422)
        self.assertIn(b"kept &lt;b&gt;", body)
        self.assertEqual(jcall(self.base, "GET", "/api/notes")[2]["total"], 0)

    def test_in_a_browser(self):
        import refsupport as R
        if R.sync_playwright is None or R.chrome_path() is None:
            self.skipTest("Playwright or Chromium is not there: NOT MEASURED")
        b = R.Browser()
        self.addCleanup(b.close)
        for script in (True, False):
            with self.subTest(script=script):
                ctx = b.browser.new_context(java_script_enabled=script, viewport={"width": 375, "height": 700})
                page = ctx.new_page()
                page.goto(self.base + "/")
                page.wait_for_selector("text=No notes yet.")
                for title, body in (("Milk <b>", "two\nlines"), ("Tea", "green")):
                    page.fill("#title", title)
                    page.fill("#body", body)
                    page.click("text=Add note")
                    page.wait_for_selector("h3:has-text('%s')" % title)
                self.assertEqual(page.locator("h3").all_inner_texts(), ["Milk <b>", "Tea"])
                self.assertEqual(page.input_value("#title"), "")
                page.fill("#search", "GREEN")
                if not script:
                    page.press("#search", "Enter")                       # with the script the search runs while one types
                page.wait_for_selector("h3:has-text('Milk')", state="detached")
                self.assertEqual(page.locator("h3").all_inner_texts(), ["Tea"])
                page.click("text=Delete")
                page.wait_for_selector("h3:has-text('Tea')", state="detached")
                page.goto(self.base + "/")
                page.click("text=Delete")
                page.wait_for_selector("text=No notes yet.")
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth") if script else 0, 375)
                ctx.close()


if __name__ == "__main__":
    unittest.main()

"""Reference app 4 (examples/reference_apps/api): Bookmarks API, a JSON REST API with OpenAPI, bearer tokens, validation and rate limits (std.web, SQLite).

HTTP level: every route and its error paths: accounts, tokens (shown once, stored as a hash, expiry, revocation, limits, the login guard), authentication on every protected route
(and that it comes before validation), bookmark CRUD with validation of every field, search, paging, ownership (somebody else's id is a 404), quotas, one error shape everywhere, the
OpenAPI document and the /docs page against the real routes, rate limits, injection strings, big bodies.  Browser level (Chromium via Playwright, 375x667 and 1280x800): the
/docs page renders every operation and does not overflow.  Without Playwright / Chromium the browser tests are SKIPPED with the reason (NOT MEASURED).
Run from tests/apps: python3 -m unittest -v test_ref_api   (the harness: one_app_test.sh NAME test_ref_api)"""
import concurrent.futures
import hashlib
import json
import re
import tempfile
import time
import unittest
import urllib.parse

import appsupport as A
import refsupport as R

QUIET = {"RATE_LIMIT": "1000000", "AUTH_LIMIT": "1000000"}
PW = "correct horse battery"
TOKEN_RE = re.compile(r"^mbk_[0-9a-f]{64}$")


def call(c, method, path, body=None, token=None, headers=None, raw=None, content_type="application/json"):
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    if raw is not None:
        h["Content-Type"] = content_type
        return c.request(method, path, body=raw, headers=h)
    return c.request(method, path, json_body=body, headers=h)


def register(c, name, password=PW):
    return call(c, "POST", "/v1/users", {"username": name, "password": password})


def get_token(c, username, password=PW, **extra):
    return call(c, "POST", "/v1/tokens", dict({"username": username, "password": password}, **extra))


def error_of(resp):
    body = resp.json()
    assert list(body.keys()) == ["error"], body
    return body["error"]


class Case(unittest.TestCase):
    env = QUIET
    counter = 0

    @classmethod
    def setUpClass(cls):
        cls.app = R.App("api", env=cls.env)

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def user(self, prefix="u"):
        Case.counter += 1
        name = "%s%d_%d" % (prefix, Case.counter, int(time.time()) % 100000)
        c = self.app.client(origin=False)
        r = register(c, name)
        self.assertEqual(r.status, 201, r.text)
        r = get_token(c, name)
        self.assertEqual(r.status, 201, r.text)
        return name, c, r.json()["token"]

    def mark(self, c, token, url=None, title="A page", **extra):
        Case.counter += 1
        url = url or "https://example.com/p%d" % Case.counter
        r = call(c, "POST", "/v1/bookmarks", dict({"url": url, "title": title}, **extra), token)
        self.assertEqual(r.status, 201, r.text)
        return r.json()


class TestHealthAndErrors(Case):
    def test_health_and_the_shape_of_every_error(self):
        c = self.app.client(origin=False)
        self.assertEqual(c.get("/health").json(), {"status": "ok"})
        for path, status, code in [("/nope", 404, "not_found"), ("/v1/nope", 404, "not_found")]:
            r = c.get(path)
            self.assertEqual(r.status, status, path)
            e = error_of(r)
            self.assertEqual((e["status"], e["code"]), (status, code))
            self.assertTrue(e["message"])
            self.assertTrue(re.match(r"^[0-9a-f]{12}$", e["request_id"]))
            self.assertEqual(r.header("Content-Type").split(";")[0], "application/json")
        r = c.request("DELETE", "/health")
        self.assertEqual((r.status, error_of(r)["code"]), (405, "method_not_allowed"))

    def test_nothing_sets_a_cookie_and_every_answer_has_the_security_headers(self):
        name, c, token = self.user()
        for r in [c.get("/health"), call(c, "GET", "/v1/me", token=token), call(c, "GET", "/v1/me"), call(c, "POST", "/v1/users", {})]:
            self.assertEqual(r.all_headers("Set-Cookie"), [], "a stateless API sets no cookie")
            self.assertEqual(r.header("X-Content-Type-Options"), "nosniff")
            self.assertEqual(r.header("Cache-Control"), "no-store")
            self.assertEqual(r.header("X-Frame-Options"), "DENY")
            self.assertIn("default-src 'none'", r.header("Content-Security-Policy"))

    def test_only_json_bodies(self):
        c = self.app.client(origin=False)
        for ctype, raw in [("application/x-www-form-urlencoded", "username=alice&password=password123"), ("text/plain", "{}"), ("application/xml", "<a/>"), ("multipart/form-data; boundary=x", "--x--")]:
            r = call(c, "POST", "/v1/users", raw=raw, content_type=ctype)
            self.assertEqual(r.status, 415, ctype)
            self.assertEqual(error_of(r)["code"], "unsupported_media_type")
        for raw in ["{", "not json", '{"a": ', "[1,"]:
            r = call(c, "POST", "/v1/users", raw=raw)
            self.assertEqual(r.status, 400, raw)
            self.assertEqual(error_of(r)["code"], "bad_request")

    def test_a_foreign_origin_is_refused_like_for_every_std_web_app(self):
        c = self.app.client()          # this client sends an Origin header, as a browser does
        r = c.request("POST", "/v1/users", json_body={"username": "cross_site", "password": PW}, origin="http://evil.example")
        self.assertEqual(r.status, 403)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = 'cross_site'")[0][0], 0)
        r = c.request("POST", "/v1/users", json_body={"username": "same_site", "password": PW})
        self.assertEqual(r.status, 201)

    def test_a_wrong_host_is_refused(self):
        c = self.app.client(origin=False)
        r = c.get("/health", headers={"Host": "evil.example"})
        self.assertIn(r.status, (400, 403, 421))
        self.assertNotIn("ok", r.text)


class TestAccounts(Case):
    def test_register(self):
        c = self.app.client(origin=False)
        r = register(c, "Alice.W")
        self.assertEqual(r.status, 201)
        self.assertEqual(r.json(), {"id": r.json()["id"], "username": "Alice.W"})
        rec = self.app.sql("SELECT pass_record FROM users WHERE username = 'alice.w'")[0][0]
        self.assertRegex(rec, r"^pbkdf2-sha256\$1000\$[0-9a-f]{32}\$[0-9a-f]{64}$")
        self.assertNotIn(PW, r.text)
        for name in ("Alice.W", "alice.w", "ALICE.W"):
            r = register(c, name)
            self.assertEqual((r.status, error_of(r)["code"]), (409, "conflict"), name)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = 'alice.w'")[0][0], 1)

    def test_validation_names_the_failing_fields(self):
        c = self.app.client(origin=False)
        cases = [({}, {"username", "password"}), ({"username": "ab", "password": PW}, {"username"}), ({"username": "a" * 33, "password": PW}, {"username"}), ({"username": "bad name", "password": PW}, {"username"}),
                 ({"username": "<b>", "password": PW}, {"username"}), ({"username": "okname", "password": "short"}, {"password"}), ({"username": "okname", "password": "x" * 129}, {"password"}),
                 ({"username": 5, "password": PW}, {"username"}), ({"username": "okname", "password": None}, {"password"}), ({"username": ["okname"], "password": PW}, {"username"}), ([], None)]
        for body, fields in cases:
            with self.subTest(body=body):
                r = call(c, "POST", "/v1/users", body)
                self.assertEqual(r.status, 422)
                e = error_of(r)
                self.assertEqual(e["code"], "validation_failed")
                if fields is not None:
                    self.assertEqual(set(e["fields"]), fields)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = 'okname'")[0][0], 0)
        r = call(c, "POST", "/v1/users")
        self.assertEqual(r.status, 415, "no body and no Content-Type: std.web asks for application/json")
        self.assertEqual(error_of(r)["code"], "unsupported_media_type")

    def test_unknown_fields_are_ignored(self):
        c = self.app.client(origin=False)
        r = call(c, "POST", "/v1/users", {"username": "extra_fields", "password": PW, "id": 99999, "admin": True, "pass_record": "x"})
        self.assertEqual(r.status, 201)
        self.assertNotEqual(r.json()["id"], 99999)

    def test_parallel_registrations_of_one_name_have_one_winner(self):
        def go(i):
            return register(self.app.client(origin=False), "race_name").status
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            codes = list(ex.map(go, range(8)))
        self.assertEqual(sorted(codes), [201] + [409] * 7)


class TestTokens(Case):
    def test_create_list_use_and_revoke(self):
        name = "tok_user"
        c = self.app.client(origin=False)
        register(c, name)
        r = get_token(c, name, name="laptop", days=7)
        self.assertEqual(r.status, 201)
        made = r.json()
        self.assertRegex(made["token"], TOKEN_RE)
        self.assertEqual((made["name"], set(made)), ("laptop", {"id", "name", "token", "created_at", "expires_at"}))
        self.assertRegex(made["expires_at"], r"^\d{4}-\d\d-\d\dT")
        # the token is stored as a hash and never again shown
        row = self.app.sql("SELECT token_hash, name FROM tokens WHERE id = ?", (made["id"],))[0]
        self.assertEqual(row[0], hashlib.sha256(made["token"].encode()).hexdigest())
        self.assertNotIn(made["token"], self.app.sql("SELECT group_concat(token_hash || name) FROM tokens")[0][0])
        listing = call(c, "GET", "/v1/tokens", token=made["token"])
        self.assertEqual(listing.status, 200)
        item = [t for t in listing.json()["items"] if t["id"] == made["id"]][0]
        self.assertEqual(set(item), {"id", "name", "created_at", "last_used_at", "expires_at", "expired"})
        self.assertNotIn(made["token"], listing.text)
        self.assertFalse(item["expired"])
        self.assertEqual(call(c, "GET", "/v1/me", token=made["token"]).json()["username"], name)
        # two tokens are independent
        other = get_token(c, name).json()
        self.assertNotEqual(other["token"], made["token"])
        self.assertEqual(other["name"], "default")
        # revoke
        r = call(c, "DELETE", "/v1/tokens/%d" % made["id"], token=other["token"])
        self.assertEqual((r.status, r.body), (204, b""))
        self.assertEqual(call(c, "GET", "/v1/me", token=made["token"]).status, 401, "a revoked token is dead")
        self.assertEqual(call(c, "GET", "/v1/me", token=other["token"]).status, 200)
        self.assertEqual(call(c, "DELETE", "/v1/tokens/%d" % made["id"], token=other["token"]).status, 404)

    def test_last_used_is_recorded(self):
        name, c, token = self.user()
        self.assertEqual(call(c, "GET", "/v1/me", token=token).status, 200)
        item = call(c, "GET", "/v1/tokens", token=token).json()["items"][0]
        self.assertRegex(item["last_used_at"], r"^\d{4}-")

    def test_wrong_credentials_look_the_same_for_a_known_and_an_unknown_name(self):
        name, c, token = self.user()
        r1 = get_token(c, name, "wrong password 1")
        r2 = get_token(c, "nobody_here_x", "wrong password 1")
        self.assertEqual((r1.status, r2.status), (401, 401))
        e1, e2 = error_of(r1), error_of(r2)
        self.assertEqual((e1["code"], e1["message"]), (e2["code"], e2["message"]))
        self.assertEqual(r1.header("WWW-Authenticate"), "Bearer")

    def test_field_rules(self):
        name, c, token = self.user()
        for extra, field in [({"days": 0}, "days"), ({"days": 366}, "days"), ({"days": "x"}, "days"), ({"days": 1.5}, "days"), ({"name": ""}, "name"), ({"name": "n" * 41}, "name")]:
            with self.subTest(**extra):
                r = get_token(c, name, **extra)
                self.assertEqual(r.status, 422)
                self.assertIn(field, error_of(r)["fields"])
        self.assertEqual(call(c, "POST", "/v1/tokens", {"username": "", "password": ""}).status, 422)
        self.assertEqual(get_token(c, name, days=365, name="n" * 40).status, 201)

    def test_an_expired_token_is_refused(self):
        name, c, token = self.user()
        made = get_token(c, name, days=1).json()
        self.assertEqual(call(c, "GET", "/v1/me", token=made["token"]).status, 200)
        self.app.sql("UPDATE tokens SET expires_at = ? WHERE id = ?", (int(time.time()) - 5, made["id"]))
        r = call(c, "GET", "/v1/me", token=made["token"])
        self.assertEqual((r.status, error_of(r)["code"]), (401, "unauthorized"))
        listing = call(c, "GET", "/v1/tokens", token=token).json()["items"]
        self.assertTrue([t for t in listing if t["id"] == made["id"]][0]["expired"])

    def test_somebody_elses_token_cannot_be_revoked(self):
        _, a, ta = self.user("a")
        _, b, tb = self.user("b")
        a_id = call(a, "GET", "/v1/tokens", token=ta).json()["items"][0]["id"]
        self.assertEqual(call(b, "DELETE", "/v1/tokens/%d" % a_id, token=tb).status, 404)
        self.assertEqual(call(a, "GET", "/v1/me", token=ta).status, 200)
        for bad in ["0", "abc", "-1", "1.5", "99999999999"]:
            self.assertEqual(call(a, "DELETE", "/v1/tokens/" + bad, token=ta).status, 404, bad)


class TestTokenLimits(unittest.TestCase):
    def test_at_most_the_configured_number_of_tokens(self):
        app = R.App("api", env=dict(QUIET, MAX_TOKENS="3"))
        try:
            c = app.client(origin=False)
            register(c, "limited")
            codes = [get_token(c, "limited").status for _ in range(5)]
            self.assertEqual(codes, [201, 201, 201, 409, 409])
            self.assertIn("Revoke one first", error_of(get_token(c, "limited"))["message"])
        finally:
            app.close()

    def test_the_login_guard_locks_a_name_after_wrong_passwords(self):
        app = R.App("api", env=dict(QUIET, LOGIN_FAILURES="3", LOGIN_LOCKOUT="2"))
        try:
            c = app.client(origin=False)
            register(c, "victim_user")
            register(c, "bystander_user")
            codes = [get_token(c, "victim_user", "wrong password %d" % i).status for i in range(3)]
            self.assertEqual(codes, [401, 401, 429])
            r = get_token(c, "victim_user")
            self.assertEqual(r.status, 429, "the right password does not open a locked name")
            self.assertTrue(int(r.header("Retry-After")) >= 1)
            self.assertEqual(error_of(r)["code"], "locked")
            self.assertEqual(get_token(c, "bystander_user").status, 201, "another name is not affected")
            time.sleep(2.6)
            self.assertEqual(get_token(c, "victim_user").status, 201, "the lock ends")
        finally:
            app.close()


class TestAuthentication(Case):
    PROTECTED = [("GET", "/v1/me"), ("GET", "/v1/tokens"), ("DELETE", "/v1/tokens/1"), ("GET", "/v1/bookmarks"), ("POST", "/v1/bookmarks"), ("GET", "/v1/bookmarks/1"),
                 ("PATCH", "/v1/bookmarks/1"), ("DELETE", "/v1/bookmarks/1"), ("GET", "/v1/tags")]

    def test_every_protected_route_needs_a_token_and_asks_before_it_validates(self):
        c = self.app.client(origin=False)
        for method, path in self.PROTECTED:
            for headers in [{}, {"Authorization": "Bearer"}, {"Authorization": "Bearer "}, {"Authorization": "Basic dXNlcjpwdw=="}, {"Authorization": "mbk_" + "0" * 64},
                            {"Authorization": "Bearer mbk_" + "0" * 64}, {"Authorization": "Bearer mbk_" + "g" * 64}, {"Authorization": "bearer mbk_" + "0" * 64}, {"Authorization": "Bearer mbk_" + "0" * 63}]:
                with self.subTest(method=method, path=path, header=headers):
                    r = call(c, method, path, {"url": 5, "title": ""} if method in ("POST", "PATCH") else None, headers=headers)
                    self.assertEqual(r.status, 401)
                    self.assertEqual(r.header("WWW-Authenticate"), "Bearer")
                    self.assertEqual(error_of(r)["code"], "unauthorized")

    def test_the_token_must_come_in_the_header(self):
        name, c, token = self.user()
        self.assertEqual(c.get("/v1/me?token=" + token).status, 401)
        self.assertEqual(c.get("/v1/me?access_token=" + token).status, 401)
        self.assertEqual(c.get("/v1/me", headers={"X-Token": token}).status, 401)
        self.assertEqual(c.get("/v1/me", headers={"Cookie": "token=" + token}).status, 401)
        self.assertEqual(call(c, "GET", "/v1/me", headers={"Authorization": "Bearer " + token}).status, 200)

    def test_a_token_of_a_deleted_user_does_not_work(self):
        name, c, token = self.user()
        self.app.sql("PRAGMA foreign_keys = ON")
        self.app.sql("DELETE FROM tokens WHERE user_id = (SELECT id FROM users WHERE username = ?)", (name,))
        self.assertEqual(call(c, "GET", "/v1/me", token=token).status, 401)

    def test_open_routes_need_no_token(self):
        c = self.app.client(origin=False)
        self.assertEqual(c.get("/health").status, 200)
        self.assertEqual(c.get("/openapi.json").status, 200)
        self.assertEqual(c.get("/docs").status, 200)
        self.assertEqual(register(c, "open_route_user").status, 201)


class TestBookmarks(Case):
    def test_create_get_patch_delete(self):
        name, c, token = self.user()
        r = call(c, "POST", "/v1/bookmarks", {"url": " https://example.com/Read?me=1#x ", "title": "  Read me  ", "notes": " some notes ", "tags": ["Rust", "web", "RUST"]}, token)
        self.assertEqual(r.status, 201)
        b = r.json()
        self.assertEqual(r.header("Location"), "/v1/bookmarks/%d" % b["id"])
        self.assertEqual((b["url"], b["title"], b["notes"], b["tags"]), ("https://example.com/Read?me=1#x", "Read me", "some notes", ["rust", "web"]))
        self.assertEqual(set(b), {"id", "url", "title", "notes", "tags", "created_at", "updated_at"})
        self.assertEqual(call(c, "GET", "/v1/bookmarks/%d" % b["id"], token=token).json(), b)
        # defaults
        d = self.mark(c, token)
        self.assertEqual((d["notes"], d["tags"]), ("", []))
        # patch some fields
        time.sleep(1.1)
        r = call(c, "PATCH", "/v1/bookmarks/%d" % b["id"], {"title": "New title", "tags": ["z"]}, token)
        self.assertEqual(r.status, 200)
        p = r.json()
        self.assertEqual((p["title"], p["tags"], p["url"], p["notes"]), ("New title", ["z"], b["url"], "some notes"))
        self.assertEqual(p["created_at"], b["created_at"])
        self.assertGreater(p["updated_at"], b["updated_at"])
        self.assertEqual(call(c, "PATCH", "/v1/bookmarks/%d" % b["id"], {"notes": "", "tags": []}, token).json()["tags"], [])
        # delete
        r = call(c, "DELETE", "/v1/bookmarks/%d" % b["id"], token=token)
        self.assertEqual((r.status, r.body), (204, b""))
        self.assertEqual(call(c, "GET", "/v1/bookmarks/%d" % b["id"], token=token).status, 404)
        self.assertEqual(call(c, "DELETE", "/v1/bookmarks/%d" % b["id"], token=token).status, 404)
        self.assertEqual(call(c, "PATCH", "/v1/bookmarks/%d" % b["id"], {"title": "x"}, token).status, 404)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM tags WHERE bookmark_id = ?", (b["id"],))[0][0], 0, "tags go with their bookmark")

    def test_field_rules_on_create(self):
        name, c, token = self.user()
        good = {"url": "https://example.com/ok", "title": "Ok"}
        bad = [({"url": "ftp://example.com/x"}, "url"), ({"url": "javascript:alert(1)"}, "url"), ({"url": "example.com"}, "url"), ({"url": "https://exa mple.com"}, "url"), ({"url": "https://u:p@example.com/x"}, "url"),
               ({"url": "https://"}, "url"), ({"url": "https://example.com/" + "a" * 2000}, "url"), ({"url": "short"}, "url"), ({"url": 5}, "url"), ({"url": None}, "url"), ({"url": ["https://example.com/x"]}, "url"),
               ({"title": ""}, "title"), ({"title": "   "}, "title"), ({"title": "t" * 201}, "title"), ({"title": 5}, "title"), ({"notes": "n" * 2001}, "notes"), ({"notes": 5}, "notes"),
               ({"tags": "rust"}, "tags"), ({"tags": ["a b"]}, "tags"), ({"tags": ["a_b"]}, "tags"), ({"tags": [""]}, "tags"), ({"tags": ["x" * 31]}, "tags"), ({"tags": [5]}, "tags"),
               ({"tags": ["t%d" % i for i in range(11)]}, "tags")]
        before = self.app.sql("SELECT COUNT(*) FROM bookmarks")[0][0]
        for over, field in bad:
            with self.subTest(**{k: str(v)[:30] for k, v in over.items()}):
                r = call(c, "POST", "/v1/bookmarks", dict(good, **over), token)
                self.assertEqual(r.status, 422)
                self.assertIn(field, error_of(r)["fields"])
        for missing in ["url", "title"]:
            r = call(c, "POST", "/v1/bookmarks", {k: v for k, v in good.items() if k != missing}, token)
            self.assertEqual(r.status, 422)
            self.assertIn(missing, error_of(r)["fields"])
        self.assertEqual(call(c, "POST", "/v1/bookmarks", [], token).status, 422)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM bookmarks")[0][0], before, "nothing was stored")
        self.assertEqual(call(c, "POST", "/v1/bookmarks", {"url": "https://example.com/" + "a" * 1970, "title": "t" * 200, "notes": "n" * 2000, "tags": ["t%d" % i for i in range(10)]}, token).status, 201)

    def test_a_url_is_saved_once_per_user(self):
        _, a, ta = self.user()
        _, b, tb = self.user()
        url = "https://example.com/shared-url"
        self.mark(a, ta, url=url)
        r = call(a, "POST", "/v1/bookmarks", {"url": url, "title": "again"}, ta)
        self.assertEqual((r.status, error_of(r)["code"]), (409, "conflict"))
        self.assertEqual(call(b, "POST", "/v1/bookmarks", {"url": url, "title": "mine"}, tb).status, 201, "another user may save the same URL")
        other = self.mark(a, ta)
        r = call(a, "PATCH", "/v1/bookmarks/%d" % other["id"], {"url": url}, ta)
        self.assertEqual(r.status, 409)
        self.assertEqual(call(a, "GET", "/v1/bookmarks/%d" % other["id"], token=ta).json()["url"], other["url"])

    def test_patch_rules(self):
        name, c, token = self.user()
        b = self.mark(c, token, tags=["keep"])
        path = "/v1/bookmarks/%d" % b["id"]
        r = call(c, "PATCH", path, {}, token)
        self.assertEqual(r.status, 422)
        self.assertIn("_", error_of(r)["fields"])
        for body, field in [({"url": "ftp://x.example/a"}, "url"), ({"title": " "}, "title"), ({"tags": ["a b"]}, "tags"), ({"notes": "n" * 2001}, "notes")]:
            r = call(c, "PATCH", path, body, token)
            self.assertEqual(r.status, 422)
            self.assertIn(field, error_of(r)["fields"])
        self.assertEqual(call(c, "GET", path, token=token).json()["tags"], ["keep"], "a rejected patch changes nothing")
        r = call(c, "PATCH", path, {"unknown": 1, "id": 99999}, token)
        self.assertEqual(r.status, 422)
        self.assertEqual(call(c, "GET", path, token=token).json()["id"], b["id"])

    def test_ids_in_the_path(self):
        name, c, token = self.user()
        for bad in ["0", "-1", "abc", "1.5", "99999999999", "1%20OR%201=1", "1;DROP"]:
            for method in ["GET", "PATCH", "DELETE"]:
                r = call(c, method, "/v1/bookmarks/" + bad, {"title": "x"} if method == "PATCH" else None, token)
                self.assertEqual(r.status, 404, (method, bad))
        self.assertEqual(call(c, "GET", "/v1/bookmarks/999999", token=token).status, 404)

    def test_nobody_touches_the_bookmarks_of_somebody_else(self):
        _, a, ta = self.user("alice")
        _, b, tb = self.user("bob")
        secret = self.mark(a, ta, title="alice secret", notes="private", tags=["private"])
        path = "/v1/bookmarks/%d" % secret["id"]
        self.assertEqual(call(b, "GET", path, token=tb).status, 404)
        self.assertEqual(call(b, "PATCH", path, {"title": "hacked"}, tb).status, 404)
        self.assertEqual(call(b, "DELETE", path, token=tb).status, 404)
        self.assertNotIn("alice secret", call(b, "GET", "/v1/bookmarks?q=alice", token=tb).text)
        self.assertEqual(call(b, "GET", "/v1/bookmarks?tag=private", token=tb).json()["total"], 0)
        self.assertEqual(call(b, "GET", "/v1/tags", token=tb).json()["items"], [])
        self.assertEqual(call(a, "GET", path, token=ta).json()["title"], "alice secret")
        self.assertEqual(self.app.sql("SELECT title FROM bookmarks WHERE id = ?", (secret["id"],))[0][0], "alice secret")

    def test_list_paging_search_and_tags(self):
        name, c, token = self.user()
        made = []
        for i in range(23):
            made.append(self.mark(c, token, title="Item %02d" % i, notes="has 100%% and_under" if i == 3 else "", tags=["odd"] if i % 2 else ["even", "all"]))
        page = call(c, "GET", "/v1/bookmarks", token=token).json()
        self.assertEqual((page["total"], page["limit"], page["offset"], page["next_offset"], len(page["items"])), (23, 20, 0, 20, 20))
        self.assertEqual(page["items"][0]["id"], made[-1]["id"], "newest first")
        rest = call(c, "GET", "/v1/bookmarks?offset=20", token=token).json()
        self.assertEqual((len(rest["items"]), rest["next_offset"]), (3, None))
        ids = [x["id"] for x in page["items"] + rest["items"]]
        self.assertEqual(len(set(ids)), 23)
        small = call(c, "GET", "/v1/bookmarks?limit=5&offset=5", token=token).json()
        self.assertEqual((len(small["items"]), small["next_offset"]), (5, 10))
        self.assertEqual(call(c, "GET", "/v1/bookmarks?limit=100", token=token).json()["limit"], 100)
        self.assertEqual(call(c, "GET", "/v1/bookmarks?offset=500", token=token).json()["items"], [])
        self.assertEqual(call(c, "GET", "/v1/bookmarks?q=item+07", token=token).json()["total"], 1)
        self.assertEqual(call(c, "GET", "/v1/bookmarks?q=ITEM", token=token).json()["total"], 23, "search ignores case")
        self.assertEqual(call(c, "GET", "/v1/bookmarks?q=100%25", token=token).json()["total"], 1, "% is a character, not a wildcard")
        self.assertEqual(call(c, "GET", "/v1/bookmarks?q=and_under", token=token).json()["total"], 1)
        self.assertEqual(call(c, "GET", "/v1/bookmarks?q=a_d_under", token=token).json()["total"], 0, "_ is a character, not a wildcard")
        self.assertEqual(call(c, "GET", "/v1/bookmarks?q=example.com%2Fp", token=token).json()["total"], 23, "the URL is searched too")
        self.assertEqual(call(c, "GET", "/v1/bookmarks?tag=odd", token=token).json()["total"], 11)
        self.assertEqual(call(c, "GET", "/v1/bookmarks?tag=ODD", token=token).json()["total"], 11, "a tag filter ignores case")
        self.assertEqual(call(c, "GET", "/v1/bookmarks?tag=even&q=item+04", token=token).json()["total"], 1)
        self.assertEqual(call(c, "GET", "/v1/bookmarks?tag=nothing", token=token).json()["total"], 0)
        counts = {t["tag"]: t["count"] for t in call(c, "GET", "/v1/tags", token=token).json()["items"]}
        self.assertEqual(counts, {"odd": 11, "even": 12, "all": 12})
        self.assertEqual([t["tag"] for t in call(c, "GET", "/v1/tags", token=token).json()["items"]], ["all", "even", "odd"], "most used first, then by name")

    def test_query_parameters_are_validated(self):
        name, c, token = self.user()
        for q in ["limit=0", "limit=101", "limit=abc", "limit=1.5", "limit=", "offset=-1", "offset=abc", "offset=1000001", "tag=has%20space", "tag=" + "x" * 31, "q=" + "x" * 101]:
            r = call(c, "GET", "/v1/bookmarks?" + q, token=token)
            self.assertIn(r.status, (400, 422), q)
            self.assertIn(error_of(r)["code"], ("bad_request", "validation_failed"))
        self.assertEqual(call(c, "GET", "/v1/bookmarks?unknown=1&limit=2", token=token).status, 200)

    def test_injection_strings_are_just_text(self):
        name, c, token = self.user()
        evil = "'; DROP TABLE bookmarks; --"
        b = self.mark(c, token, title=evil, notes="\" OR 1=1 --", tags=["a"])
        self.assertEqual(call(c, "GET", "/v1/bookmarks/%d" % b["id"], token=token).json()["title"], evil)
        for q in [evil, "' OR '1'='1", "%27", "\\", "\"; --", "' UNION SELECT pass_record FROM users --"]:
            r = call(c, "GET", "/v1/bookmarks?q=" + urllib.parse.quote(q), token=token)
            self.assertEqual(r.status, 200, q)
            self.assertNotIn("pbkdf2", r.text)
        self.assertGreaterEqual(self.app.sql("SELECT COUNT(*) FROM bookmarks")[0][0], 1)

    def test_unicode_and_markup_are_stored_as_text(self):
        name, c, token = self.user()
        title = "Купить хлеб 🥛 — 你好 <script>alert(1)</script>"
        b = self.mark(c, token, title=title)
        got = call(c, "GET", "/v1/bookmarks/%d" % b["id"], token=token)
        self.assertEqual(got.json()["title"], title)
        self.assertEqual(got.header("Content-Type").split(";")[0], "application/json", "JSON, never HTML: the markup stays inert")

    def test_big_bodies_are_refused(self):
        name, c, token = self.user()
        r = call(c, "POST", "/v1/bookmarks", {"url": "https://example.com/big", "title": "x", "notes": "n" * 400000}, token)
        self.assertEqual(r.status, 413)
        self.assertEqual(error_of(r)["code"], "payload_too_large")
        self.assertEqual(call(c, "GET", "/health").status, 200)


class TestMe(Case):
    def test_me_counts(self):
        name, c, token = self.user()
        self.mark(c, token)
        self.mark(c, token)
        get_token(c, name)
        r = call(c, "GET", "/v1/me", token=token)
        self.assertEqual(r.json(), {"id": r.json()["id"], "username": name, "bookmarks": 2, "tokens": 2})


class TestQuota(unittest.TestCase):
    def test_a_user_may_save_only_so_many_bookmarks(self):
        app = R.App("api", env=dict(QUIET, MAX_BOOKMARKS="3"))
        try:
            c = app.client(origin=False)
            register(c, "quota_user")
            token = get_token(c, "quota_user").json()["token"]
            codes = [call(c, "POST", "/v1/bookmarks", {"url": "https://example.com/%d" % i, "title": "t"}, token).status for i in range(5)]
            self.assertEqual(codes, [201, 201, 201, 409, 409])
            register(c, "other_user")
            t2 = get_token(c, "other_user").json()["token"]
            self.assertEqual(call(c, "POST", "/v1/bookmarks", {"url": "https://example.com/x", "title": "t"}, t2).status, 201, "the limit is per user")
        finally:
            app.close()


class TestRateLimits(unittest.TestCase):
    def test_a_client_that_floods_the_api_is_slowed_down(self):
        app = R.App("api", env=dict(QUIET, RATE_LIMIT="20"))
        try:
            c = app.client(origin=False)
            codes = [c.get("/health").status for _ in range(25)]
            self.assertEqual(codes[:20], [200] * 20)
            self.assertEqual(set(codes[20:]), {429})
            r = c.get("/health")
            self.assertEqual((r.status, r.header("Retry-After"), error_of(r)["code"]), (429, "60", "rate_limited"))
        finally:
            app.close()

    def test_account_creation_has_a_stricter_limit(self):
        app = R.App("api", env=dict(QUIET, AUTH_LIMIT="5"))
        try:
            c = app.client(origin=False)
            codes = [register(c, "flood_%d" % i).status for i in range(8)]
            self.assertEqual(codes, [201] * 5 + [429] * 3)
            self.assertEqual(c.get("/health").status, 200, "the rest of the API is not affected")
            tokens = [get_token(c, "flood_0").status for _ in range(8)]
            self.assertEqual(tokens, [201] * 5 + [429] * 3, "the token route has its own stricter budget")
            self.assertEqual(int(get_token(c, "flood_0").header("Retry-After")), 60)
        finally:
            app.close()


class TestOpenApi(Case):
    ROUTES = {("get", "/health"), ("post", "/v1/users"), ("post", "/v1/tokens"), ("get", "/v1/tokens"), ("delete", "/v1/tokens/{id}"), ("get", "/v1/me"), ("post", "/v1/bookmarks"),
              ("get", "/v1/bookmarks"), ("get", "/v1/bookmarks/{id}"), ("patch", "/v1/bookmarks/{id}"), ("delete", "/v1/bookmarks/{id}"), ("get", "/v1/tags")}

    def test_the_document_describes_every_route(self):
        c = self.app.client(origin=False)
        r = c.get("/openapi.json")
        self.assertEqual(r.status, 200)
        doc = r.json()
        self.assertEqual(doc["openapi"], "3.0.3")
        self.assertEqual(doc["info"]["title"], "Bookmarks API")
        found = {(m, p) for p, ops in doc["paths"].items() for m in ops}
        self.assertEqual(found, self.ROUTES)
        self.assertEqual(doc["components"]["securitySchemes"]["bearer"], {"type": "http", "scheme": "bearer"})
        for p, ops in doc["paths"].items():
            for m, op in ops.items():
                self.assertTrue(op["summary"], (m, p))
                self.assertTrue(op["responses"], (m, p))
                self.assertTrue(op["tags"], (m, p))
                open_route = (m, p) in {("get", "/health"), ("post", "/v1/users"), ("post", "/v1/tokens")}
                self.assertEqual("security" in op, not open_route, (m, p))
        post = doc["paths"]["/v1/bookmarks"]["post"]
        schema = post["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(set(schema["required"]), {"url", "title"})
        self.assertEqual(schema["properties"]["title"]["maxLength"], 200)
        self.assertEqual(schema["properties"]["tags"]["maxItems"], 10)
        query = {q["name"]: q for q in doc["paths"]["/v1/bookmarks"]["get"]["parameters"]}
        self.assertEqual(query["limit"]["schema"]["maximum"], 100)

    def test_the_documented_limits_are_the_enforced_limits(self):
        name, c, token = self.user()
        doc = c.get("/openapi.json").json()
        schema = doc["paths"]["/v1/bookmarks"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]
        ok = {"url": "https://example.com/limit-ok", "title": "t" * schema["title"]["maxLength"]}
        self.assertEqual(call(c, "POST", "/v1/bookmarks", ok, token).status, 201)
        self.assertEqual(call(c, "POST", "/v1/bookmarks", dict(ok, url="https://example.com/limit-2", title="t" * (schema["title"]["maxLength"] + 1)), token).status, 422)
        users = doc["paths"]["/v1/users"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]
        self.assertEqual(call(c, "POST", "/v1/users", {"username": "u" * users["username"]["maxLength"], "password": "p" * users["password"]["minLength"]}).status, 201)
        self.assertEqual(call(c, "POST", "/v1/users", {"username": "v" * (users["username"]["maxLength"] + 1), "password": "p" * users["password"]["minLength"]}).status, 422)

    def test_the_docs_page(self):
        c = self.app.client(origin=False)
        r = c.get("/docs")
        self.assertEqual(r.status, 200)
        self.assertIn("text/html", r.header("Content-Type"))
        for path in ["/v1/bookmarks", "/v1/bookmarks/{id}", "/v1/tokens", "/v1/users", "/v1/me", "/v1/tags", "/health"]:
            self.assertIn(path, r.text)
        self.assertNotIn("<script", r.text.lower(), "the docs page needs no script")
        self.assertIn("unsafe-inline", r.header("Content-Security-Policy"))
        self.assertIn("default-src 'none'", r.header("Content-Security-Policy"))


class TestUnits(unittest.TestCase):
    def test_rules_and_store_in_yumiscript(self):
        d = tempfile.mkdtemp(prefix="api_unit_")
        r = R.run_unit("api", "examples/reference_apps/api/tests/test_api.yus", env={"TEST_DATA": d})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("api rules and store: ok", r.stdout)


@unittest.skipIf(R.sync_playwright is None, "Playwright is not installed: NOT MEASURED")
@unittest.skipIf(R.chrome_path() is None, "no Chromium executable (set YUMI_TEST_CHROME): NOT MEASURED")
class TestBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = R.App("api", env=QUIET)
        cls.b = R.Browser()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.app.close()

    def look(self, width, height, mobile):
        page = self.b.page(width, height, mobile=mobile)
        try:
            page.goto(self.app.base + "/docs")
            self.assertTrue(page.locator("h1").first.is_visible())
            sections = page.locator("section").count()
            self.assertEqual(sections, 12, "one section per operation")
            self.assertTrue(page.locator("code", has_text="/v1/bookmarks/{id}").first.is_visible())
            R.assert_no_horizontal_scroll(self, page, "docs %dx%d" % (width, height))
            self.assertTrue(page.locator("code", has_text="/v1/tokens").first.is_visible())
            self.assertEqual(page.problems, [])
        finally:
            page.ctx.close()

    def test_docs_on_a_phone(self):
        self.look(375, 667, True)

    def test_docs_on_a_narrow_phone(self):
        self.look(360, 640, True)

    def test_docs_on_a_desktop(self):
        self.look(1280, 800, False)


if __name__ == "__main__":
    unittest.main()

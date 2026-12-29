"""Reference app 2 (examples/reference_apps/webapp): Taskpad, a server-rendered web app with accounts, sessions and CRUD of tasks (std.web, SQLite).

HTTP level: registration, sign-in, sign-out, the session cookie and its rotation, the login guard, the CSRF layers, ownership of tasks, validation of every field, CRUD with
filters, search and pages, the account page, rate limits, and that password hashing does not stop the server.  Browser level (Chromium via Playwright): the whole story on a
phone (375x667) and on a desktop (1280x800): register, add, edit, tick, filter, search, delete, sign out, sign in, change the password, no horizontal scroll.
Without Playwright / Chromium the browser tests are SKIPPED with the reason (NOT MEASURED).
Run from tests/apps: python3 -m unittest -v test_ref_webapp   (the harness: /opt/.../one_app_test.sh NAME test_ref_webapp)"""
import concurrent.futures
import re
import tempfile
import threading
import time
import unittest

import appsupport as A
import refsupport as R

QUIET = {"RATE_LIMIT": "1000000", "AUTH_LIMIT": "1000000"}       # the shared instance of the tests must not meet its own rate limits
PW = "correct horse battery"


def register(app, name, password=PW, client=None):
    c = client or app.client()
    page = c.get("/register")
    r = c.post("/register", {"csrf": R.csrf_of(page.text), "username": name, "password": password, "password2": password})
    return c, r


def login(app, name, password=PW, client=None, next=None):
    c = client or app.client()
    page = c.get("/login")
    data = {"csrf": R.csrf_of(page.text), "username": name, "password": password, "next": next or "/tasks"}
    return c, c.post("/login", data)


def token(c, path="/tasks"):
    return R.csrf_of(c.get(path).text)


def add_task(c, title, **kw):
    data = {"csrf": token(c), "title": title, "notes": kw.get("notes", ""), "priority": kw.get("priority", "normal"), "due": kw.get("due", "")}
    return c.post("/tasks", data)


def task_ids(html):
    return [int(x) for x in re.findall(r'<li class="task[^"]*" id="task-(\d+)"', html)]


class Case(unittest.TestCase):
    env = QUIET

    @classmethod
    def setUpClass(cls):
        cls.app = R.App("webapp", env=cls.env)

    @classmethod
    def tearDownClass(cls):
        cls.app.close()

    def new_user(self, prefix="u"):
        self.n = getattr(Case, "counter", 0) + 1
        Case.counter = self.n
        name = "%s%d_%d" % (prefix, self.n, int(time.time()) % 100000)
        c, r = register(self.app, name)
        self.assertEqual((r.status, r.header("Location")), (303, "/tasks"), r.text[:300])
        return name, c


class TestPublicPages(Case):
    def test_landing_health_and_the_gate_in_front_of_private_pages(self):
        c = self.app.client()
        r = c.get("/")
        self.assertEqual(r.status, 200)
        self.assertIn("Your tasks,", r.text)
        self.assertNotIn("Set-Cookie", "".join(k for k, v in r.raw_headers))       # a visitor without a form gets no session
        self.assertEqual(c.get("/health").json()["status"], "ok")
        for path in ["/tasks", "/tasks/1/edit", "/account"]:
            g = c.get(path)
            self.assertEqual(g.status, 303)
            self.assertTrue(g.header("Location").startswith("/login?next="), path)
        for path in ["/tasks", "/tasks/1/toggle", "/tasks/1/delete", "/tasks/1/edit", "/account/password", "/account/delete"]:
            p = c.post(path, {"csrf": "x"})
            self.assertEqual((p.status, p.header("Location")), (303, "/login"), path)

    def test_forms_pages_are_complete_html(self):
        c = self.app.client()
        for path in ["/", "/login", "/register"]:
            t = c.get(path).text
            self.assertIn('<html lang="en">', t)
            self.assertIn('name="viewport"', t)
            self.assertEqual(len(re.findall(r"<h1[ >]", t)), 1, path)
            self.assertNotIn("{{", t)
            self.assertNotIn("style=", t)
        for path in ["/login", "/register"]:
            t = c.get(path).text
            self.assertEqual(len(re.findall(r"<label ", t)), len(re.findall(r"<input [^>]*id=", t)), path)

    def test_security_headers_and_cookie_flags(self):
        c = self.app.client()
        r = c.get("/login")
        self.assertIn("default-src 'self'", r.header("Content-Security-Policy"))
        self.assertNotIn("unsafe-inline", r.header("Content-Security-Policy"))
        self.assertEqual(r.header("X-Frame-Options"), "DENY")
        self.assertEqual(r.header("X-Content-Type-Options"), "nosniff")
        cookie = r.all_headers("Set-Cookie")[0]
        self.assertTrue(cookie.startswith("yumiscript_sid="))
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=1800"):
            self.assertIn(flag, cookie)

    def test_unknown_things_404_405(self):
        c = self.app.client()
        self.assertEqual(c.get("/nope").status, 404)
        self.assertIn("Not found", c.get("/nope").text)
        self.assertEqual(c.request("DELETE", "/login").status, 405)
        self.assertEqual(c.get("/logout").status, 405)


class TestRegistration(Case):
    def post(self, c, **over):
        data = {"csrf": R.csrf_of(c.get("/register").text), "username": "someone", "password": PW, "password2": PW}
        data.update(over)
        return c.post("/register", data)

    def test_register_signs_in_rotates_the_session_and_stores_a_hash(self):
        c = self.app.client()
        c.get("/register")
        before = c.cookies["yumiscript_sid"]
        r = self.post(c, username="Alice.W", password="pass-phrase-1", password2="pass-phrase-1")
        self.assertEqual((r.status, r.header("Location")), (303, "/tasks"))
        self.assertNotEqual(c.cookies["yumiscript_sid"], before, "the session id must change at sign-in")
        page = c.get("/tasks")
        self.assertEqual(page.status, 200)
        self.assertIn("Welcome to Taskpad, Alice.W.", page.text)
        self.assertIn("Sign out (Alice.W)", page.text)
        rec = self.app.sql("SELECT pass_record FROM users WHERE username = 'alice.w'")[0][0]
        self.assertRegex(rec, r"^pbkdf2-sha256\$1000\$[0-9a-f]{32}\$[0-9a-f]{64}$")
        self.assertNotIn("pass-phrase-1", rec)
        old = self.app.client()
        old.cookies["yumiscript_sid"] = before
        self.assertEqual(old.get("/tasks").status, 303, "the session id from before the sign-in is dead")

    def test_two_users_with_the_same_password_get_different_records(self):
        register(self.app, "twin_a", "same password 1")
        register(self.app, "twin_b", "same password 1")
        a, b = [self.app.sql("SELECT pass_record FROM users WHERE username = ?", (n,))[0][0] for n in ("twin_a", "twin_b")]
        self.assertNotEqual(a.split("$")[2], b.split("$")[2])
        self.assertNotEqual(a.split("$")[3], b.split("$")[3])

    def test_a_taken_name_is_refused_whatever_its_case(self):
        register(self.app, "Taken_Name")
        c = self.app.client()
        for name in ("Taken_Name", "taken_name", "TAKEN_NAME"):
            r = self.post(c, username=name)
            self.assertEqual(r.status, 422)
            self.assertIn("is already taken", r.text)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = 'taken_name'")[0][0], 1)

    def test_field_rules(self):
        c = self.app.client()
        cases = [({"username": "ab"}, "at least 3"), ({"username": "a" * 33}, "at most 32"), ({"username": "bad name"}, "invalid format"), ({"username": "<b>x</b>"}, "invalid format"),
                 ({"username": "ünï"}, "invalid format"), ({"password": "short", "password2": "short"}, "at least 8"), ({"password": "x" * 129, "password2": "x" * 129}, "at most 128"),
                 ({"password2": "different one 1"}, "does not match"), ({"username": ""}, "is required"), ({"password": ""}, "is required")]
        n = self.app.sql("SELECT COUNT(*) FROM users")[0][0]
        for over, text in cases:
            with self.subTest(**over):
                r = self.post(c, **over)
                self.assertEqual(r.status, 422)
                self.assertIn(text, r.text)
                self.assertIn('role="alert"', r.text)
                self.assertNotIn(PW, r.text, "the password is never sent back")
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users")[0][0], n)

    def test_the_name_is_kept_when_the_form_comes_back(self):
        r = self.post(self.app.client(), username="keepme", password="short", password2="short")
        self.assertIn('value="keepme"', r.text)

    def test_csrf_and_origin(self):
        c = self.app.client()
        page = c.get("/register")
        good = {"csrf": R.csrf_of(page.text), "username": "csrf_user", "password": PW, "password2": PW}
        self.assertEqual(c.post("/register", dict(good, csrf="")).status, 403)
        self.assertEqual(c.post("/register", dict(good, csrf="f" * 32)).status, 403)
        self.assertEqual(c.post("/register", {k: v for k, v in good.items() if k != "csrf"}).status, 403)
        self.assertEqual(c.post("/register", good, origin="http://evil.example").status, 403)
        self.assertEqual(c.post("/register", good, headers={"Sec-Fetch-Site": "cross-site"}, origin=False).status, 403)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = 'csrf_user'")[0][0], 0)
        self.assertEqual(c.post("/register", good).status, 303)

    def test_parallel_registrations_of_one_name_have_exactly_one_winner(self):
        def go(i):
            _, r = register(self.app, "race_name", PW)
            return r.status
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            codes = list(ex.map(go, range(8)))
        self.assertEqual(sorted(codes), [303] + [422] * 7)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = 'race_name'")[0][0], 1)


class TestSession(Case):
    def test_sign_out_destroys_the_session_on_the_server(self):
        name, c = self.new_user()
        stolen = c.cookies["yumiscript_sid"]
        self.assertEqual(c.get("/tasks").status, 200)
        r = c.post("/logout", {"csrf": token(c)})
        self.assertEqual((r.status, r.header("Location")), (303, "/"))
        self.assertIn("Max-Age=0", r.all_headers("Set-Cookie")[0])
        self.assertNotIn("yumiscript_sid", c.cookies)
        thief = self.app.client()
        thief.cookies["yumiscript_sid"] = stolen
        self.assertEqual(thief.get("/tasks").status, 303, "a copied cookie is useless after sign-out")

    def test_sign_out_needs_the_csrf_token(self):
        name, c = self.new_user()
        self.assertEqual(c.post("/logout", {"csrf": "nope"}).status, 403)
        self.assertEqual(c.get("/tasks").status, 200)

    def test_sign_in_and_the_next_parameter(self):
        name, c = self.new_user()
        c.post("/logout", {"csrf": token(c)})
        _, r = login(self.app, name, client=c, next="/account")
        self.assertEqual((r.status, r.header("Location")), (303, "/account"))
        for evil in ["//evil.example/x", "https://evil.example/", "/\\evil.example", "javascript:alert(1)", "/a b", "x" * 300, "http://evil.example"]:
            with self.subTest(next=evil):
                d, r = login(self.app, name, next=evil)
                self.assertEqual((r.status, r.header("Location")), (303, "/tasks"))

    def test_next_survives_the_trip_through_the_login_form(self):
        name, c = self.new_user()
        c.post("/logout", {"csrf": token(c)})
        g = c.get("/tasks/5/edit")
        self.assertEqual(g.header("Location"), "/login?next=/tasks/5/edit")
        page = c.get(g.header("Location"))
        self.assertIn('name="next" value="/tasks/5/edit"', page.text)
        page = c.get("/login?next=//evil.example")
        self.assertIn('name="next" value="/tasks"', page.text)

    def test_wrong_credentials_look_the_same_for_a_known_and_an_unknown_name(self):
        name, _ = self.new_user()
        c1, r1 = login(self.app, name, "wrong password 1")
        c2, r2 = login(self.app, "nobody_here_x", "wrong password 1")
        self.assertEqual((r1.status, r2.status), (401, 401))
        self.assertIn("Wrong name or password.", r1.text)
        self.assertIn("Wrong name or password.", r2.text)
        self.assertEqual(c1.get("/tasks").status, 303)
        for body in [{"username": "", "password": ""}, {"username": "x" * 65, "password": "y"}]:
            c = self.app.client()
            data = {"csrf": R.csrf_of(c.get("/login").text), "next": "/tasks"}
            data.update(body)
            self.assertEqual(c.post("/login", data).status, 422)

    def test_a_signed_in_visitor_is_sent_away_from_the_forms(self):
        name, c = self.new_user()
        for path in ["/login", "/register", "/"]:
            self.assertEqual((c.get(path).status, c.get(path).header("Location")), (303, "/tasks"), path)

    def test_a_forged_or_garbled_cookie_is_just_no_session(self):
        c = self.app.client()
        for value in ["", "x", "A" * 200, "../../etc/passwd", "a=b;c=d", '"quoted"']:
            c.cookies["yumiscript_sid"] = value
            self.assertEqual(c.get("/tasks").status, 303, value)


class TestLoginGuard(unittest.TestCase):
    def test_five_wrong_passwords_lock_the_name_for_the_lockout_time(self):
        app = R.App("webapp", env=dict(QUIET, LOGIN_FAILURES="3", LOGIN_LOCKOUT="2"))
        try:
            name, other = "victim_user", "bystander_user"
            register(app, name)
            register(app, other)
            codes = [login(app, name, "wrong password %d" % i)[1].status for i in range(3)]
            self.assertEqual(codes, [401, 401, 429])
            _, r = login(app, name, PW)
            self.assertEqual(r.status, 429, "the right password does not open a locked name")
            self.assertTrue(int(r.header("Retry-After")) >= 1)
            self.assertIn("Too many attempts", r.text)
            self.assertEqual(login(app, other, PW)[1].status, 303, "another name is not affected")
            time.sleep(2.5)
            self.assertEqual(login(app, name, PW)[1].status, 303, "the lock ends")
        finally:
            app.close()

    def test_a_good_login_forgets_earlier_failures(self):
        app = R.App("webapp", env=dict(QUIET, LOGIN_FAILURES="3", LOGIN_LOCKOUT="30"))
        try:
            register(app, "forgetful")
            for _ in range(3):
                self.assertEqual(login(app, "forgetful", "wrong password x")[1].status, 401)
                self.assertEqual(login(app, "forgetful", "wrong password y")[1].status, 401)
                self.assertEqual(login(app, "forgetful", PW)[1].status, 303)
        finally:
            app.close()

    def test_a_rate_limit_protects_the_forms_for_every_name(self):
        app = R.App("webapp", env={"RATE_LIMIT": "1000000", "AUTH_LIMIT": "6", "LOGIN_FAILURES": "1000"})
        try:
            c = app.client()
            seen = [c.get("/login").status for _ in range(8)]
            self.assertEqual(seen, [200] * 6 + [429] * 2)
            r = c.get("/login")
            self.assertTrue(int(r.header("Retry-After")) >= 1)
            self.assertEqual(c.get("/").status, 200)
        finally:
            app.close()


class TestTasks(Case):
    def test_create_list_edit_toggle_delete(self):
        name, c = self.new_user()
        self.assertIn("You have no tasks yet", c.get("/tasks").text)
        r = add_task(c, "  Write the report  ", notes="Chapter 1 & 2", priority="high", due="2026-12-31")
        self.assertEqual((r.status, r.header("Location")), (303, "/tasks"))
        page = c.get("/tasks")
        self.assertIn("Task added.", page.text)
        self.assertIn("Write the report", page.text)
        self.assertIn("Chapter 1 &amp; 2", page.text)
        self.assertIn("due 2026-12-31", page.text)
        self.assertIn('class="badge p-high"', page.text)
        self.assertNotIn("Task added.", c.get("/tasks").text, "a flash message is shown once")
        (tid,) = task_ids(page.text)
        row = self.app.sql("SELECT title, notes, priority, due, done FROM tasks WHERE id = ?", (tid,))[0]
        self.assertEqual(row, ("Write the report", "Chapter 1 & 2", "high", "2026-12-31", 0))
        # edit
        form = c.get("/tasks/%d/edit" % tid)
        self.assertEqual(form.status, 200)
        self.assertIn('value="Write the report"', form.text)
        r = c.post("/tasks/%d/edit" % tid, {"csrf": R.csrf_of(form.text), "title": "Write the final report", "notes": "", "priority": "low", "due": ""})
        self.assertEqual((r.status, r.header("Location")), (303, "/tasks"))
        self.assertEqual(self.app.sql("SELECT title, notes, priority, due FROM tasks WHERE id = ?", (tid,))[0], ("Write the final report", "", "low", ""))
        # toggle twice
        t = token(c)
        r = c.post("/tasks/%d/toggle" % tid, {"csrf": t, "return_to": "/tasks?filter=open"})
        self.assertEqual((r.status, r.header("Location")), (303, "/tasks?filter=open"))
        self.assertEqual(self.app.sql("SELECT done FROM tasks WHERE id = ?", (tid,))[0][0], 1)
        self.assertIn("is-done", c.get("/tasks").text)
        c.post("/tasks/%d/toggle" % tid, {"csrf": t})
        self.assertEqual(self.app.sql("SELECT done FROM tasks WHERE id = ?", (tid,))[0][0], 0)
        # delete
        r = c.post("/tasks/%d/delete" % tid, {"csrf": t})
        self.assertEqual(r.status, 303)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM tasks WHERE id = ?", (tid,))[0][0], 0)
        self.assertEqual(c.post("/tasks/%d/delete" % tid, {"csrf": t}).status, 404, "a second delete finds nothing")

    def test_return_to_cannot_leave_the_site(self):
        name, c = self.new_user()
        add_task(c, "one")
        (tid,) = task_ids(c.get("/tasks").text)
        for evil in ["//evil.example", "https://evil.example", "javascript:1", "/x y"]:
            r = c.post("/tasks/%d/toggle" % tid, {"csrf": token(c), "return_to": evil})
            self.assertEqual(r.header("Location"), "/tasks", evil)

    def test_validation_of_every_field(self):
        name, c = self.new_user()
        bad = [({"title": ""}, "is required"), ({"title": "   "}, "is required"), ({"title": "t" * 121}, "at most 120"), ({"title": "ok", "notes": "n" * 2001}, "at most 2000"),
               ({"title": "ok", "priority": "urgent"}, "one of low, normal, high"), ({"title": "ok", "due": "2026-02-30"}, "must be a date"), ({"title": "ok", "due": "31.12.2026"}, "must be a date"),
               ({"title": "ok", "due": "2026-12-31; DROP"}, "must be a date"), ({"title": "ok", "due": "1999-01-01"}, "must be a date")]
        for over, text in bad:
            with self.subTest(**over):
                r = add_task(c, over.get("title", ""), **{k: v for k, v in over.items() if k != "title"})
                self.assertEqual(r.status, 422)
                self.assertIn(text, r.text)
                self.assertIn('aria-invalid="true"', r.text)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM tasks WHERE user_id = (SELECT id FROM users WHERE username = ?)", (name,))[0][0], 0)
        self.assertEqual(add_task(c, "t" * 120, notes="n" * 2000, due="2028-02-29").status, 303)
        r = add_task(c, "kept title", notes="kept notes", due="2026-13-01")
        self.assertIn('value="kept title"', r.text)
        self.assertIn(">kept notes</textarea>", r.text)

    def test_markup_is_text(self):
        name, c = self.new_user()
        evil = '<script>alert(1)</script><img src=x onerror=alert(2)>"\'&'
        add_task(c, evil, notes="<b>bold</b>")
        page = c.get("/tasks").text
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<img src=x", page)
        self.assertNotIn("<b>bold</b>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)

    def test_unicode_titles_roundtrip(self):
        name, c = self.new_user()
        title = "Купить хлеб и молоко 🥛 — 你好"
        add_task(c, title)
        self.assertIn(title, c.get("/tasks").text)
        self.assertEqual(self.app.sql("SELECT title FROM tasks WHERE title = ?", (title,))[0][0], title)

    def test_filters_search_and_pages(self):
        name, c = self.new_user()
        for i in range(19):
            add_task(c, "task %02d" % i, notes="has 100%% and_under" if i == 3 else "")
        page = c.get("/tasks").text
        self.assertEqual(len(task_ids(page)), 8)
        self.assertIn("Page 1 of 3", page)
        self.assertEqual(len(task_ids(c.get("/tasks?page=3").text)), 3)
        self.assertEqual(len(task_ids(c.get("/tasks?page=99").text)), 3, "a page past the end shows the last one")
        self.assertEqual(len(task_ids(c.get("/tasks?page=-4").text)), 8)
        self.assertEqual(len(task_ids(c.get("/tasks?page=abc").text)), 8)
        done = task_ids(page)[:2]
        t = token(c)
        for tid in done:
            c.post("/tasks/%d/toggle" % tid, {"csrf": t})
        self.assertEqual(sorted(task_ids(c.get("/tasks?filter=done").text)), sorted(done))
        self.assertEqual(len(task_ids(c.get("/tasks?filter=open&page=3").text)), 1)
        self.assertEqual(len(task_ids(c.get("/tasks?filter=bogus").text)), 8)
        self.assertEqual(len(task_ids(c.get("/tasks?q=task+07").text)), 1)
        self.assertEqual(len(task_ids(c.get("/tasks?q=100%25").text)), 1, "% is a character, not a wildcard")
        self.assertEqual(len(task_ids(c.get("/tasks?q=and_under").text)), 1)
        self.assertEqual(len(task_ids(c.get("/tasks?q=a_d_under").text)), 0, "_ is a character, not a wildcard")
        self.assertIn("No task matches", c.get("/tasks?q=zzzz").text)
        self.assertIn("q=task%2007", c.get("/tasks?q=task+07&filter=open").text.replace("&amp;", "&") or "q=task%2007")
        self.assertEqual(c.get("/tasks?q=" + "x" * 5000).status, 200)

    def test_open_tasks_come_first_then_by_due_date(self):
        name, c = self.new_user()
        add_task(c, "no date")
        add_task(c, "late", due="2026-12-30")
        add_task(c, "early", due="2026-01-02")
        titles = re.findall(r'<p class="title">([^<]*)</p>', c.get("/tasks").text)
        self.assertEqual(titles, ["early", "late", "no date"])

    def test_ids_in_the_url_are_checked(self):
        name, c = self.new_user()
        for path in ["/tasks/0/edit", "/tasks/-1/edit", "/tasks/abc/edit", "/tasks/99999999999/edit", "/tasks/1.5/edit", "/tasks/%20/edit", "/tasks/1;DROP/edit", "/tasks/999999/edit"]:
            with self.subTest(path=path):
                self.assertEqual(c.get(path).status, 404)
        t = token(c)
        for path in ["/tasks/abc/toggle", "/tasks/0/delete", "/tasks/999999/toggle", "/tasks/999999/delete", "/tasks/999999/edit"]:
            self.assertEqual(c.post(path, {"csrf": t, "title": "x"}).status, 404, path)


class TestOwnership(Case):
    def test_nobody_touches_the_tasks_of_somebody_else(self):
        alice_name, alice = self.new_user("alice")
        bob_name, bob = self.new_user("bob")
        add_task(alice, "alice secret", notes="private notes")
        add_task(bob, "bob task")
        (aid,) = task_ids(alice.get("/tasks").text)
        (bid,) = task_ids(bob.get("/tasks").text)
        self.assertNotIn("alice secret", bob.get("/tasks").text)
        self.assertNotIn("alice secret", bob.get("/tasks?q=alice").text)
        self.assertEqual(bob.get("/tasks/%d/edit" % aid).status, 404)
        t = token(bob)
        self.assertEqual(bob.post("/tasks/%d/edit" % aid, {"csrf": t, "title": "hacked", "notes": "", "priority": "low", "due": ""}).status, 404)
        self.assertEqual(bob.post("/tasks/%d/toggle" % aid, {"csrf": t}).status, 404)
        self.assertEqual(bob.post("/tasks/%d/delete" % aid, {"csrf": t}).status, 404)
        self.assertEqual(self.app.sql("SELECT title, done FROM tasks WHERE id = ?", (aid,))[0], ("alice secret", 0))
        self.assertEqual(alice.get("/tasks/%d/edit" % aid).status, 200)
        self.assertNotEqual(aid, bid)

    def test_a_token_of_another_session_does_not_work(self):
        _, a = self.new_user()
        _, b = self.new_user()
        ta, tb = token(a), token(b)
        self.assertNotEqual(ta, tb)
        self.assertEqual(a.post("/tasks", {"csrf": tb, "title": "x"}).status, 403)
        self.assertEqual(a.post("/tasks", {"csrf": ta, "title": "x"}).status, 303)

    def test_every_post_needs_a_token_and_a_same_site_origin(self):
        name, c = self.new_user()
        add_task(c, "victim")
        (tid,) = task_ids(c.get("/tasks").text)
        t = token(c)
        posts = [("/tasks", {"title": "x"}), ("/tasks/%d/edit" % tid, {"title": "x"}), ("/tasks/%d/toggle" % tid, {}), ("/tasks/%d/delete" % tid, {}),
                 ("/account/password", {"current": PW, "password": "new password 1", "password2": "new password 1"}), ("/account/delete", {"current": PW}), ("/logout", {})]
        for path, data in posts:
            with self.subTest(path=path):
                self.assertEqual(c.post(path, data).status, 403, "no token")
                self.assertEqual(c.post(path, dict(data, csrf="0" * 32)).status, 403, "wrong token")
                self.assertEqual(c.post(path, dict(data, csrf=t), origin="http://evil.example").status, 403, "foreign origin")
                self.assertEqual(c.post(path, dict(data, csrf=t), origin="null").status, 403, "null origin")
                self.assertEqual(c.post(path, None, json_body=dict(data, csrf=t)).status, 403, "JSON is not a form")
        self.assertEqual(self.app.sql("SELECT title, done FROM tasks WHERE id = ?", (tid,))[0], ("victim", 0))
        self.assertEqual(c.get("/tasks").status, 200)


class TestAccount(Case):
    def test_change_password(self):
        name, c = self.new_user()
        t = token(c, "/account")
        self.assertEqual(c.get("/account").status, 200)
        for current, new, again, text in [("wrong current 1", "new password 1", "new password 1", "current password is wrong"), (PW, "short", "short", "8 to 128"),
                                          (PW, "new password 1", "new password 2", "differ")]:
            r = c.post("/account/password", {"csrf": t, "current": current, "password": new, "password2": again})
            self.assertEqual(r.status, 422)
            self.assertIn(text, r.text)
        before = c.cookies["yumiscript_sid"]
        r = c.post("/account/password", {"csrf": t, "current": PW, "password": "brand new pass", "password2": "brand new pass"})
        self.assertEqual(r.status, 200)
        self.assertIn("Password changed.", r.text)
        self.assertNotEqual(c.cookies["yumiscript_sid"], before)
        self.assertEqual(login(self.app, name, PW)[1].status, 401)
        self.assertEqual(login(self.app, name, "brand new pass")[1].status, 303)

    def test_delete_account_removes_the_tasks_and_ends_every_session(self):
        name, c = self.new_user()
        add_task(c, "gone soon")
        other, r = login(self.app, name)
        self.assertEqual(other.get("/tasks").status, 200)
        t = token(c, "/account")
        r = c.post("/account/delete", {"csrf": t, "current": "wrong"})
        self.assertEqual(r.status, 422)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = ?", (name,))[0][0], 1)
        r = c.post("/account/delete", {"csrf": t, "current": PW})
        self.assertEqual((r.status, r.header("Location")), (303, "/"))
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM users WHERE username = ?", (name,))[0][0], 0)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM tasks WHERE title = 'gone soon'")[0][0], 0)
        self.assertEqual(other.get("/tasks").status, 303, "the session of another browser ended too")
        self.assertEqual(login(self.app, name)[1].status, 401)


class TestRobustness(Case):
    def test_big_bodies_are_refused(self):
        name, c = self.new_user()
        r = c.post("/tasks", {"csrf": token(c), "title": "x", "notes": "n" * 400000})
        self.assertEqual(r.status, 413)
        self.assertTrue(self.app.alive())

    def test_many_tasks_from_many_clients(self):
        name, c = self.new_user()
        t = token(c)
        def quick(i):
            return c.post("/tasks", {"csrf": t, "title": "parallel %d" % i}).status
        with concurrent.futures.ThreadPoolExecutor(10) as ex:
            codes = list(ex.map(quick, range(40)))
        self.assertEqual(set(codes), {303})
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM tasks WHERE title LIKE 'parallel %'")[0][0] >= 40, True)

    def test_hashing_does_not_stop_the_server(self):
        # the number that lasts about half a second here (600000, the default, takes 0.07 s with SHA instructions), never fewer than the default
        app = R.App("webapp", env=dict(QUIET, PASSWORD_ITERATIONS="600000"))
        try:
            took = []
            for i in range(3):
                t0 = time.time()
                self.assertEqual(register(app, "measure%d" % i)[1].status, 303)
                took.append(time.time() - t0)
        finally:
            app.close()
        turns = max(600000, int(600000 * 0.5 / min(took)))
        app = R.App("webapp", env=dict(QUIET, PASSWORD_ITERATIONS=str(turns)))
        try:
            t0 = time.time()
            _, r = register(app, "slow_hasher")
            took = time.time() - t0
            self.assertEqual(r.status, 303)
            self.assertGreater(took, 0.15, "the default cost is meant to be noticeable (%.2f s)" % took)
            rec = app.sql("SELECT pass_record FROM users")[0][0]
            self.assertTrue(rec.startswith("pbkdf2-sha256$%d$" % turns), rec[:30])
            # while four sign-ins hash their passwords in child processes, the server keeps answering quickly
            results = []
            def slow():
                results.append(login(app, "slow_hasher")[1].status)
            threads = [threading.Thread(target=slow) for _ in range(4)]
            for th in threads:
                th.start()
            time.sleep(0.15)
            worst = 0.0
            for _ in range(15):
                s = time.time()
                self.assertEqual(app.client().get("/health").status, 200)
                worst = max(worst, time.time() - s)
                time.sleep(0.03)
            for th in threads:
                th.join()
            self.assertEqual(results, [303] * 4)
            self.assertLess(worst, 0.5, "a request waited %.2f s for the hashing of other people's passwords" % worst)
            # no hashing worker is left behind
            time.sleep(0.5)
            workers = [p for p in app.children() if "kdf" in open("/proc/%d/cmdline" % p).read()]
            self.assertEqual(workers, [])
        finally:
            app.close()


class TestUnits(unittest.TestCase):
    def test_rules_and_store_in_yumiscript(self):
        d = tempfile.mkdtemp(prefix="webapp_unit_")
        r = R.run_unit("webapp", "examples/reference_apps/webapp/tests/test_rules.yus", env={"TEST_DATA": d})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("webapp rules and store: ok", r.stdout)


@unittest.skipIf(R.sync_playwright is None, "Playwright is not installed: NOT MEASURED")
@unittest.skipIf(R.chrome_path() is None, "no Chromium executable (set YUMI_TEST_CHROME): NOT MEASURED")
class TestBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = R.App("webapp", env=QUIET)
        cls.b = R.Browser()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.app.close()

    def story(self, page, mobile, name):
        base = self.app.base
        click = (lambda loc: loc.tap()) if mobile else (lambda loc: loc.click())
        page.goto(base + "/")
        R.assert_no_horizontal_scroll(self, page, "landing")
        self.assertTrue(page.locator("h1").is_visible())
        # register
        click(page.locator("a", has_text="Create").first)
        page.wait_for_url("**/register")
        page.fill("#username", name)
        page.fill("#password", "browser pass 123")
        page.fill("#password2", "different")
        click(page.locator("button[type=submit]"))
        page.wait_for_selector(".alert")
        self.assertTrue(page.locator("#password2-err").is_visible())
        self.assertEqual(page.input_value("#username"), name)
        R.assert_no_horizontal_scroll(self, page, "register errors")
        page.fill("#password", "browser pass 123")
        page.fill("#password2", "browser pass 123")
        click(page.locator("button[type=submit]"))
        page.wait_for_url("**/tasks")
        self.assertIn("Welcome to Taskpad", page.locator(".flash").inner_text())
        R.assert_no_horizontal_scroll(self, page, "tasks (empty)")
        # create two tasks
        for title, prio, due in [("Buy bread", "normal", "2026-12-24"), ("Call the bank", "high", "")]:
            page.fill("#title", title)
            page.fill("#notes", "notes for " + title)
            page.select_option("#priority", prio)
            if due:
                page.fill("#due", due)
            click(page.locator("form[action='/tasks'][method=post] button[type=submit]"))
            page.wait_for_selector("li.task:has-text('%s')" % title)
            R.assert_no_horizontal_scroll(self, page, "tasks list")
        self.assertEqual(page.locator("li.task").count(), 2)
        self.assertIn("2 open", page.locator("#counts").inner_text())
        # validation error keeps the page usable
        click(page.locator("form[action='/tasks'][method=post] button[type=submit]"))
        page.wait_for_selector(".alert")
        self.assertTrue(page.locator("#title-err").is_visible())
        # edit
        click(page.locator("li.task:has-text('Buy bread') a", has_text="Edit"))
        page.wait_for_url("**/edit")
        self.assertEqual(page.input_value("#title"), "Buy bread")
        page.fill("#title", "Buy fresh bread")
        click(page.locator("button[type=submit]", has_text="Save"))
        page.wait_for_url("**/tasks")
        self.assertTrue(page.locator("li.task:has-text('Buy fresh bread')").is_visible())
        # tick
        click(page.locator("li.task:has-text('Call the bank') button.check"))
        page.wait_for_selector("li.task.is-done:has-text('Call the bank')")
        self.assertIn("1 open", page.locator("#counts").inner_text())
        click(page.locator(".tabs a", has_text="Done"))
        page.wait_for_url("**filter=done")
        self.assertEqual(page.locator("li.task").count(), 1)
        click(page.locator(".tabs a", has_text="Open"))
        page.wait_for_url("**filter=open")
        self.assertEqual(page.locator("li.task").count(), 1)
        click(page.locator(".tabs a", has_text="All"))
        page.wait_for_url("**filter=all")
        # search
        page.fill("#q", "bank")
        click(page.locator(".search button"))
        page.wait_for_url("**q=bank**")
        self.assertEqual(page.locator("li.task").count(), 1)
        page.fill("#q", "nothing like this")
        click(page.locator(".search button"))
        page.wait_for_selector(".empty")
        # delete (the confirm dialog is answered in the browser)
        page.goto(base + "/tasks")
        answers = []
        page.once("dialog", lambda d: (answers.append(d.message), d.dismiss()))
        click(page.locator("li.task:has-text('Buy fresh bread') button", has_text="Delete"))
        page.wait_for_timeout(300)
        self.assertEqual(answers, ["Delete this task?"])
        self.assertEqual(page.locator("li.task").count(), 2, "dismissing the dialog keeps the task")
        page.once("dialog", lambda d: d.accept())
        click(page.locator("li.task:has-text('Buy fresh bread') button", has_text="Delete"))
        page.wait_for_selector("li.task:has-text('Buy fresh bread')", state="detached")
        self.assertEqual(page.locator("li.task").count(), 1)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM tasks WHERE title = 'Buy fresh bread'")[0][0], 0)
        # account page
        page.goto(base + "/account")
        R.assert_no_horizontal_scroll(self, page, "account")
        # sign out and in again
        click(page.locator("button", has_text="Sign out"))
        page.wait_for_url(base + "/")
        click(page.locator("a", has_text="Sign in").first)
        page.wait_for_url("**/login")
        page.fill("#username", name)
        page.fill("#password", "wrong password!")
        click(page.locator("button[type=submit]"))
        page.wait_for_selector(".alert")
        self.assertIn("Wrong name or password.", page.locator(".alert").inner_text())
        R.assert_no_horizontal_scroll(self, page, "login error")
        page.fill("#password", "browser pass 123")
        click(page.locator("button[type=submit]"))
        page.wait_for_url("**/tasks")
        self.assertEqual(page.locator("li.task").count(), 1)
        self.assertTrue(page.locator("li.task.is-done:has-text('Call the bank')").is_visible())

    def test_the_whole_story_on_a_phone(self):
        page = self.b.page(375, 667, mobile=True)
        page.expect_errors = True              # the story provokes a 422 and a 401 on purpose
        try:
            self.story(page, True, "phone_user")
            problems = [p for p in page.problems if not re.match(r"http (401|422): ", p) and "Failed to load resource" not in p]
            self.assertEqual(problems, [])
        finally:
            page.ctx.close()

    def test_the_whole_story_on_a_desktop(self):
        page = self.b.page(1280, 800)
        page.expect_errors = True
        try:
            self.story(page, False, "desk_user")
            problems = [p for p in page.problems if not re.match(r"http (401|422): ", p) and "Failed to load resource" not in p]
            self.assertEqual(problems, [])
        finally:
            page.ctx.close()

    def test_narrow_360_pages_do_not_overflow(self):
        page = self.b.page(360, 640, mobile=True)
        try:
            for path in ["/", "/login", "/register"]:
                page.goto(self.app.base + path)
                R.assert_no_horizontal_scroll(self, page, path)
            _, r = register(self.app, "narrow_user")
            c = self.app.client()
            _, r = login(self.app, "narrow_user", client=c)
            add_task(c, "A very long title " + "wordwordword " * 8 + "x" * 80, notes="n" * 300 + " " + "y" * 120)
            page.context.add_cookies([{"name": "yumiscript_sid", "value": c.cookies["yumiscript_sid"], "url": self.app.base}])
            page.goto(self.app.base + "/tasks")
            R.assert_no_horizontal_scroll(self, page, "tasks with long text")
            page.goto(self.app.base + "/account")
            R.assert_no_horizontal_scroll(self, page, "account")
        finally:
            page.ctx.close()

    def test_dark_scheme(self):
        page = self.b.page(375, 667, mobile=True, scheme="dark")
        try:
            page.goto(self.app.base + "/login")
            self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(14, 16, 32)")
        finally:
            page.ctx.close()

    def test_signed_out_user_cannot_use_a_page_from_the_back_button(self):
        page = self.b.page(1280, 800)
        page.expect_errors = True
        try:
            page.goto(self.app.base + "/register")
            page.fill("#username", "back_button")
            page.fill("#password", "browser pass 123")
            page.fill("#password2", "browser pass 123")
            page.locator("button[type=submit]").click()
            page.wait_for_url("**/tasks")
            page.locator("button", has_text="Sign out").click()
            page.wait_for_url(self.app.base + "/")
            page.go_back()
            page.reload()
            self.assertIn("/login", page.url)
        finally:
            page.ctx.close()


if __name__ == "__main__":
    unittest.main()

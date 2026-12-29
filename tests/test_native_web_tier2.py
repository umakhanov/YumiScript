"""Stage G, phase 9: native std.web tier 2 (sessions, login guard, rate_limit, require_bearer, trust_proxy), selfhost/std/web.yus.

Three comparisons against the Python reference:
  * API: argument checks and caught error texts of the tier-2 functions (one program, run by the reference and natively: normal, GC stress, --no-opt);
  * sessions and the login guard: tests/fixtures/sessionapp/app.yus (the reference's own fixture, development mode) is started by the reference (`yumiscript run`) and natively and
    the same requests are sent to both with a cookie jar: status, headers (the session id replaced by SID), and body must be equal; timing cases (idle expiry, sliding refresh)
    use a one-second lifetime;
  * bearer token, trust_proxy, rate_limit by "session" and by a function, a custom error handler: one app, the same requests.
Known differences (documented in web.yus): `production` always fails natively (the reference runs Uvicorn); concurrency tests of the fixture (`/put` with delay, workers) are not
run natively, the native server handles one request at a time.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_web_tier2
"""
import re
import sys
import time
import unittest
from pathlib import Path

from test_native_classes import ClassCase
from test_native_backend import EMPTY_ENV
from test_native_web import ROOT, IGNORED, start, stop, host_diverges
import http.client
import os

API = r'''import std.web as web
let app = web.app()
let g = web.login_guard()
fn tryit(label, f) {
    try { print(label, f()) } catch e { print(label, "ERR", e) }
}
tryit("rl ok", fn() => web.rate_limit(app, 3, 10))
tryit("rl ok float", fn() => web.rate_limit(app, 3, 0.5, "session"))
tryit("rl fn", fn() => web.rate_limit(app, 3, 10, fn(req) => "k"))
tryit("rl bad key", fn() => web.rate_limit(app, 3, 10, "user"))
tryit("rl bad key int", fn() => web.rate_limit(app, 3, 10, 5))
tryit("rl zero", fn() => web.rate_limit(app, 0, 10))
tryit("rl neg", fn() => web.rate_limit(app, -1, 10))
tryit("rl float limit", fn() => web.rate_limit(app, 1.5, 10))
tryit("rl bool limit", fn() => web.rate_limit(app, true, 10))
tryit("rl zero secs", fn() => web.rate_limit(app, 1, 0))
tryit("rl str secs", fn() => web.rate_limit(app, 1, "5"))
tryit("rl bool secs", fn() => web.rate_limit(app, 1, true))
tryit("rl group", fn() => web.rate_limit(web.group(app, "/x"), 1, 1))
tryit("rl bad target", fn() => web.rate_limit(5, 1, 1))
tryit("rl key before limit", fn() => web.rate_limit(app, 0, 0, "x"))
tryit("guard", fn() => web.login_guard(3, 60, 30) != null)
tryit("guard 0", fn() => web.login_guard(0))
tryit("guard 0b", fn() => web.login_guard(1, 0))
tryit("guard 0c", fn() => web.login_guard(1, 1, 0))
tryit("guard float", fn() => web.login_guard(1.5))
tryit("guard str", fn() => web.login_guard("5"))
tryit("guard bool", fn() => web.login_guard(true))
tryit("blocked", fn() => web.login_blocked(g, "a"))
tryit("blocked empty", fn() => web.login_blocked(g, ""))
tryit("blocked int", fn() => web.login_blocked(g, 5))
tryit("blocked null", fn() => web.login_blocked(g, null))
tryit("failed empty", fn() => web.login_failed(g, ""))
tryit("failed int", fn() => web.login_failed(g, 7))
tryit("succeeded empty", fn() => web.login_succeeded(g, ""))
tryit("succeeded", fn() => web.login_succeeded(g, "a"))
let tight = web.login_guard(2, 60, 40)
fn long_key() {
    var k = ""
    var i = 0
    while i < 400 {
        k = k + "x"
        i = i + 1
    }
    return web.login_failed(tight, k)
}
tryit("f1", fn() => web.login_failed(tight, "u|1"))
tryit("b1", fn() => web.login_blocked(tight, "u|1"))
tryit("f2", fn() => web.login_failed(tight, "u|1"))
tryit("b2", fn() => web.login_blocked(tight, "u|1") > 0)
tryit("f3 while locked", fn() => web.login_failed(tight, "u|1") > 0)
tryit("other key", fn() => web.login_blocked(tight, "u|2"))
tryit("success clears", fn() => web.login_succeeded(tight, "u|2"))
tryit("f other", fn() => web.login_failed(tight, "u|2"))
tryit("success", fn() => web.login_succeeded(tight, "u|2"))
tryit("f other again", fn() => web.login_failed(tight, "u|2"))
tryit("long key", fn() => long_key())
tryit("bearer", fn() => web.require_bearer(app, "abc123"))
tryit("bearer empty", fn() => web.require_bearer(app, ""))
tryit("bearer non-ascii", fn() => web.require_bearer(app, "tök"))
tryit("bearer newline", fn() => web.require_bearer(app, "a\nb"))
tryit("bearer space", fn() => web.require_bearer(app, "a b"))
tryit("bearer int", fn() => web.require_bearer(app, 5))
tryit("bearer null", fn() => web.require_bearer(app, null))
tryit("life ok", fn() => web.session_lifetime(app, 60, 120))
tryit("life only idle", fn() => web.session_lifetime(app, 30))
tryit("life only absolute", fn() => web.session_lifetime(app, null, 3600))
tryit("life none", fn() => web.session_lifetime(app))
tryit("life zero", fn() => web.session_lifetime(app, 0))
tryit("life neg", fn() => web.session_lifetime(app, null, -5))
tryit("life huge", fn() => web.session_lifetime(app, 7776001))
tryit("life max", fn() => web.session_lifetime(app, 7776000, 7776000))
tryit("life str", fn() => web.session_lifetime(app, "x"))
tryit("life float", fn() => web.session_lifetime(app, 1.5))
tryit("life bool", fn() => web.session_lifetime(app, true))
tryit("life idle>abs", fn() => web.session_lifetime(app, 500, 100))
tryit("life after error", fn() => web.session_lifetime(app, 100))
tryit("end_all", fn() => web.session_end_all(app, "user", "nobody"))
tryit("rotate outside", fn() => web.session_rotate({}))
tryit("rotate int", fn() => web.session_rotate(5))
tryit("destroy outside", fn() => web.session_destroy({"id": "zz"}))
tryit("destroy null", fn() => web.session_destroy(null))
tryit("get default", fn() => web.session_get({"session": {}}, "missing", 42))
tryit("get default null", fn() => web.session_get({"session": {"k": 1}}, "missing"))
tryit("proxy", fn() => web.trust_proxy(app))
tryit("proxy off", fn() => web.trust_proxy(app, false))
'''

SESSION_APP = ROOT / "tests" / "fixtures" / "sessionapp" / "app.yus"

APP2 = r'''import std.web as web
let app = web.app()
web.require_bearer(app, "s3cret-token_1")
web.allow_origin(app, "http://friend.example")
web.trust_proxy(app)
web.session_lifetime(app, 600, 3600)
fn ok(req) { return web.json({"client": req["client"], "path": req["path"]}) }
fn who(req) {
    let n = web.session_get(req, "n", 0) + 1
    web.session_set(req, "n", n)
    return web.json({"n": n, "sid_known": req["sid"] != ""})
}
web.route(app, "GET", "/free", ok)
web.route(app, "POST", "/free", ok)
web.route(app, "GET", "/me", who)
let by_ip = web.group(app, "/ip")
web.rate_limit(by_ip, 2, 60)
web.route(by_ip, "GET", "/a", ok)
web.route(by_ip, "GET", "/b", ok)
let by_user = web.group(app, "/user")
web.rate_limit(by_user, 2, 60, fn(req) => req["headers"]["x-user"])
web.route(by_user, "GET", "/a", ok)
let by_session = web.group(app, "/sess")
web.rate_limit(by_session, 2, 60, "session")
web.route(by_session, "GET", "/a", who)
let nested = web.group(by_ip, "/deeper")
web.rate_limit(nested, 1, 60, fn(req) => 42)
web.route(nested, "GET", "/z", ok)
web.route(app, "GET", "/crash", fn(req) => web.text(1 / 0))
web.serve(app, 0)
'''

APP3 = r'''import std.web as web
let app = web.app()
web.on_error(app, fn(info) => web.json({"status": info["status"], "message": info["message"]}, info["status"]))
let limited = web.group(app, "/l")
web.rate_limit(limited, 1, 60)
web.route(limited, "GET", "/a", fn(req) => web.text("a"))
web.route(app, "GET", "/", fn(req) => web.text("root"))
web.serve(app, 0)
'''

SID = re.compile(r"(yumiscript_sid)=[A-Za-z0-9_-]{8,}")


CUT = []        # the paths whose answer ended before its last chunk (a failed stream of the native server says so; HTTP/1.0 of the reference cannot)


def exchange(port, method, path, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request(method, path, body=body.encode("utf-8") if isinstance(body, str) else body, headers=headers or {})
    response = connection.getresponse()
    try:
        data = response.read()
    except http.client.IncompleteRead as cut:
        CUT.append(path)
        data = cut.partial
    data = data.decode("utf-8", "replace")
    # the framing of a stream is the business of the connection: the bodies are compared after it is taken off
    pairs = [(k.lower(), v) for k, v in response.getheaders() if k.lower() not in IGNORED and (k.lower(), v) != ("transfer-encoding", "chunked")]
    connection.close()
    raw_cookie = [v for k, v in pairs if k == "set-cookie"]
    shown = sorted((k, SID.sub(r"\1=SID", v)) for k, v in pairs)
    data = re.sub(r"\b[0-9a-f]{12}\b", "RID", data).replace(str(port), "PORT")
    return (response.status, shown, data), raw_cookie


class Jar:
    """The cookie of one browser: the last Set-Cookie wins, Max-Age=0 clears it."""
    def __init__(self):
        self.value = None

    def apply(self, raw):
        for cookie in raw:
            first = cookie.split(";")[0]
            name, _, value = first.partition("=")
            self.value = None if "Max-Age=0" in cookie else (name, value)

    def header(self):
        return {"Cookie": "%s=%s" % self.value} if self.value else {}


def by_the_clock(want, got, seconds):
    """Retry-After is what is left of a window, so it depends on when the request came: when both answers have it and they differ by no more than the scripts took
    (`seconds`, and one for the rounding), `want` is returned with the value of `got`.  Everything else stays an exact comparison."""
    theirs = dict(want[1]).get("retry-after")
    ours = dict(got[1]).get("retry-after")
    if theirs is None or ours is None or abs(int(theirs) - int(ours)) > seconds + 1:
        return want
    return (want[0], [(k, ours if k == "retry-after" else v) for k, v in want[1]]) + tuple(want[2:])


def run_script(port, steps):
    """steps: (method, path, headers, body) or ("sleep", seconds) or ("forget",) or ("keep", name); returns the normalised answers."""
    jar = Jar()
    old = None
    out = []
    for step in steps:
        if step[0] == "sleep":
            time.sleep(step[1])
            continue
        if step[0] == "forget":
            jar.value = None
            continue
        if step[0] == "stash":
            old = jar.value
            continue
        if step[0] == "restore":
            jar.value = old
            continue
        method, path, headers, body = step
        merged = dict(headers)
        for k, v in jar.header().items():
            merged.setdefault(k, v)
        answer, raw = exchange(port, method, path, merged, body)
        jar.apply(raw)
        out.append(answer)
    return out


JSON = {"Content-Type": "application/json"}
SESSION_STEPS = [
    ("GET", "/me", {}, None), ("GET", "/ping", {}, None), ("POST", "/visit", JSON, "{}"), ("GET", "/me", {}, None), ("GET", "/me", {}, None),
    ("POST", "/login", JSON, '{"user": "alice", "rotate": false}'), ("GET", "/me", {}, None),
    ("stash",), ("POST", "/login", JSON, '{"user": "alice", "rotate": true}'), ("GET", "/me", {}, None),
    ("stash",), ("restore",), ("GET", "/all", {}, None),
    ("POST", "/put", JSON, '{"key": "a", "value": [1, {"x": null}], "delay": 0}'), ("POST", "/put", JSON, '{"key": "b", "value": "é", "delay": 0}'), ("GET", "/all", {}, None),
    ("POST", "/kick", JSON, '{"user": "alice"}'), ("GET", "/me", {}, None), ("POST", "/kick", JSON, '{"user": "alice"}'),
    ("POST", "/login", JSON, '{"user": "bob", "rotate": true}'), ("POST", "/logout", JSON, "{}"), ("GET", "/me", {}, None), ("POST", "/logout", JSON, "{}"),
    ("forget",), ("POST", "/logout", JSON, "{}"),
    ("GET", "/me", {"Cookie": "yumiscript_sid=bogus"}, None), ("GET", "/me", {"Cookie": 'yumiscript_sid="quoted"'}, None), ("GET", "/me", {"Cookie": "other=1; yumiscript_sid=bogus"}, None),
    ("GET", "/me", {"Cookie": "yumiscript_sid="}, None), ("GET", "/me", {"Cookie": "x"}, None),
    ("POST", "/attempt", JSON, '{"key": "k1"}'), ("POST", "/attempt", JSON, '{"key": "k1"}'), ("POST", "/attempt", JSON, '{"key": "k1"}'), ("POST", "/attempt", JSON, '{"key": "k1"}'),
    ("POST", "/attempt", JSON, '{"key": "k2"}'),
    ("GET", "/limited/tick", {}, None), ("GET", "/limited/tick", {}, None), ("GET", "/limited/tick", {}, None), ("GET", "/limited/tick", {}, None), ("GET", "/limited/tick", {}, None),
    ("GET", "/limited/tick", {}, None), ("GET", "/limited/tick", {"Accept": "application/json"}, None), ("GET", "/limited/tick", {"Accept": "text/html"}, None),
    ("GET", "/ping", {}, None), ("HEAD", "/limited/tick", {}, None),
]


def reference_command(source):
    return [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)]


class Tier2Case(ClassCase):
    def test_api_checks_match_the_reference(self):
        done = self.same(API, "web2_api")
        self.assertGreaterEqual(done.stdout.count("\n"), 65)
        self.assertIn("expected the request passed to a handler, while it is being handled", done.stdout)

    def compare(self, source_text, name, steps, env=None, stress=None, requests_env=None):
        source = self.snippet(source_text, name)
        binary = self.build_v3(source, name)
        env_ref = dict(os.environ)
        env_nat = dict(EMPTY_ENV)
        for target in (env_ref, env_nat):
            target.update(env or {})
        if stress:
            env_nat["YUMI_GC_STRESS"] = str(stress)
        reference_process, reference_port = start(reference_command(source), env_ref)
        began = time.monotonic()
        try:
            expected = run_script(reference_port, steps)
        finally:
            stop(reference_process)
        native_process, native_port = start([str(binary)], env_nat)
        try:
            actual = run_script(native_port, steps)
        finally:
            stop(native_process)
        seconds = time.monotonic() - began
        self.assertEqual(len(expected), len(actual))
        mine = [s for s in steps if s[0] not in ("sleep", "forget", "stash", "restore")]
        problems = []
        for step, want, got in zip(mine, expected, actual):
            want = by_the_clock((want[0], want[1], host_diverges(want[2])), got, seconds)
            if want != got:
                problems.append("%s\n  reference %s\n  native    %s" % (step, str(want)[:600], str(got)[:600]))
        self.assertEqual(problems, [], "\n".join(problems[:6]))
        return actual

    def fixture_text(self):
        return SESSION_APP.read_text()

    def test_sessions_and_login_guard_match_the_reference(self):
        done = self.compare(self.fixture_text(), "web2_session", SESSION_STEPS)
        self.assertEqual(done[2][0], 200)
        self.assertTrue(any("set-cookie" == k and "Max-Age=1800" in v and "HttpOnly; SameSite=Strict" in v for k, v in done[2][1]))
        self.assertEqual(done[-5][0], 429)  # the sixth call of the rate-limited group
        self.assertTrue(any(k == "retry-after" for k, v in done[-5][1]))

    def test_sessions_and_login_guard_under_gc_stress(self):
        self.compare(self.fixture_text(), "web2_session_gc", SESSION_STEPS, stress=3)

    def test_session_lifetimes(self):
        steps = [("POST", "/visit", JSON, "{}"), ("GET", "/me", {}, None), ("sleep", 0.6), ("GET", "/me", {}, None), ("sleep", 0.6), ("GET", "/me", {}, None),
                 ("sleep", 1.4), ("GET", "/me", {}, None), ("GET", "/me", {}, None)]
        done = self.compare(self.fixture_text(), "web2_idle", steps, env={"SESSION_IDLE": "1", "SESSION_ABSOLUTE": "100"})
        self.assertEqual(done[2][2], '{"user": null, "visited": true}')  # 0.6 s later: alive (and a request renews the idle time)
        self.assertEqual(done[4][2], '{"user": null, "visited": false}')  # idle for longer than a second: gone
        self.assertFalse(any(k == "set-cookie" for k, v in done[4][1]))
        # the cookie is refreshed once more than half of the idle time passed since it was issued; the absolute lifetime ends a busy session
        steps = [("POST", "/visit", JSON, "{}"), ("sleep", 0.7), ("GET", "/me", {}, None), ("sleep", 0.7), ("GET", "/me", {}, None), ("sleep", 0.7), ("GET", "/me", {}, None),
                 ("sleep", 0.7), ("GET", "/me", {}, None)]
        done = self.compare(self.fixture_text(), "web2_absolute", steps, env={"SESSION_IDLE": "2", "SESSION_ABSOLUTE": "3"})
        self.assertFalse(any(k == "set-cookie" for k, v in done[1][1]))  # 0.7 s: not yet half of the idle time
        self.assertTrue(any(k == "set-cookie" and "Max-Age=" in v for k, v in done[2][1]))  # 1.4 s: refreshed

    def test_bearer_proxy_rate_limits_and_error_handler(self):
        bearer = {"Authorization": "Bearer s3cret-token_1"}
        steps = [("GET", "/free", {}, None), ("GET", "/free", {"Authorization": "Bearer nope"}, None), ("GET", "/free", {"Authorization": "bearer s3cret-token_1"}, None),
                 ("GET", "/free", bearer, None), ("GET", "/nope", {}, None), ("GET", "/nope", bearer, None),
                 ("OPTIONS", "/free", {"Origin": "http://friend.example"}, None), ("OPTIONS", "/free", {"Origin": "http://evil.example"}, None), ("OPTIONS", "/free", {}, None),
                 ("POST", "/free", {"Content-Type": "application/json", "Origin": "http://friend.example", **bearer}, "{}"),
                 ("GET", "/free", {**bearer, "X-Forwarded-For": "10.1.2.3"}, None), ("GET", "/free", {**bearer, "X-Forwarded-For": "198.51.100.1, 10.9.9.9"}, None),
                 ("GET", "/free", {**bearer, "X-Forwarded-For": " , "}, None), ("GET", "/free", {**bearer, "X-Forwarded-For": "x" * 100}, None),
                 ("GET", "/ip/a", {**bearer, "X-Forwarded-For": "10.0.0.1"}, None), ("GET", "/ip/b", {**bearer, "X-Forwarded-For": "10.0.0.1"}, None),
                 ("GET", "/ip/a", {**bearer, "X-Forwarded-For": "10.0.0.1"}, None), ("GET", "/ip/a", {**bearer, "X-Forwarded-For": "10.0.0.2"}, None),
                 ("GET", "/ip/a", {**bearer, "X-Forwarded-For": "10.0.0.1", "Accept": "application/json"}, None),
                 ("GET", "/ip/a", {"X-Forwarded-For": "10.0.0.1"}, None),
                 ("GET", "/user/a", {**bearer, "X-User": "ann"}, None), ("GET", "/user/a", {**bearer, "X-User": "bob"}, None), ("GET", "/user/a", {**bearer, "X-User": "ann"}, None),
                 ("GET", "/user/a", {**bearer, "X-User": "ann"}, None),
                 ("GET", "/ip/deeper/z", {**bearer, "X-Forwarded-For": "10.0.0.7"}, None), ("GET", "/ip/deeper/z", {**bearer, "X-Forwarded-For": "10.0.0.7"}, None),
                 ("GET", "/ip/deeper/z", {**bearer, "X-Forwarded-For": "10.0.0.8"}, None), ("GET", "/ip/deeper/z", {**bearer, "X-Forwarded-For": "10.0.0.8"}, None),
                 ("GET", "/me", bearer, None), ("GET", "/me", bearer, None),
                 ("GET", "/sess/a", bearer, None), ("GET", "/sess/a", bearer, None), ("GET", "/sess/a", bearer, None), ("GET", "/sess/a", bearer, None),
                 ("forget",), ("GET", "/sess/a", bearer, None), ("GET", "/sess/a", bearer, None), ("GET", "/sess/a", bearer, None),
                 ("GET", "/crash", bearer, None)]
        done = self.compare(APP2, "web2_app2", steps)
        self.assertEqual(done[0][0], 401)
        self.assertEqual(done[3][0], 200)
        statuses = [d[0] for d in done]
        self.assertIn(429, statuses)

    def test_error_handler_page_for_a_rate_limited_request(self):
        steps = [("GET", "/l/a", {}, None), ("GET", "/l/a", {}, None), ("GET", "/l/a", {"Accept": "application/json"}, None), ("GET", "/", {}, None)]
        done = self.compare(APP3, "web2_app3", steps)
        self.assertEqual(done[1][0], 429)
        self.assertFalse(any(k == "retry-after" for k, v in done[1][1]))  # a custom page has no Retry-After in the reference either

    def test_corpus_site_with_a_session_counter(self):
        site = (ROOT / "tests" / "fixtures" / "older_ways" / "site.yus").read_text() + "\nweb.serve(app, 0)\n"
        steps = [("GET", "/", {}, None), ("GET", "/", {}, None), ("GET", "/", {"Accept": "text/html"}, None), ("GET", "/nope", {}, None), ("forget",), ("GET", "/", {}, None)]
        done = self.compare(site, "web2_site", steps)
        self.assertIn("Page views this session: 2", done[1][2])
        self.assertIn("Page views this session: 1", done[4][2])

    def test_production_is_a_named_error(self):
        done = self.build_and_run('import std.web as web\nlet app = web.app()\nweb.production(app, 0)\n', "web2_production")
        self.assertEqual(done.returncode, 1)
        self.assertIn("production server (Uvicorn, workers) is not supported", done.stderr)

    def build_and_run(self, text, name):
        import subprocess
        binary = self.build_v3(self.snippet(text, name), name)
        return subprocess.run([str(binary)], capture_output=True, text=True, env=dict(EMPTY_ENV), timeout=30)


if __name__ == "__main__":
    unittest.main()

"""Stage G, phase 10: native std.web in a group of workers (`YUMI_WORKERS`, `YUMI_WORKER_INDEX`, `YUMI_SHARED_DIR`, `YUMI_FORCE_PORT`: what `yumiscript run --workers N` sets).

Two worker processes of the same program serve one port (worker 0 picks it, worker 1 gets YUMI_FORCE_PORT; both bind with SO_REUSEPORT); the sessions, the login guard and the
rate limit live in one SQLite file (state.sqlite in the shared directory, the reference's tables).  The same request script is sent to a group of two reference workers (Uvicorn)
and to a group of two native workers: status, headers and body must be equal.  Because the kernel spreads connections between the two processes, equal answers show that the
state is shared; the program also reports its worker index, and the test asserts that both workers served requests.
The helper yhp-sqlite is built with gcc and libsqlite3.a (as in test_native_sqlite); without them the tests are SKIPPED with that reason (a skip is not a pass).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_web_workers
"""
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from test_native_sqlite import SqliteCase
from test_native_backend import EMPTY_ENV
from test_native_web import ROOT, stop
from test_native_web_tier2 import by_the_clock, exchange, run_script, reference_command, JSON

PROGRAM = r'''import std.web as web
import std.system as sys
let app = web.app()
let guard = web.login_guard(3, 60, 30)
fn visit(req) {
    let n = web.session_get(req, "n", 0) + 1
    web.session_set(req, "n", n)
    return web.json({"n": n, "worker": sys.getenv("YUMI_WORKER_INDEX", "-"), "user": web.session_get(req, "user")})
}
fn attempt(req) {
    let key = req["body"]["key"]
    let waiting = web.login_blocked(guard, key)
    if waiting > 0 { return web.json({"blocked": waiting > 0}, 429) }
    return web.json({"locked_for": web.login_failed(guard, key)})
}
fn forgive(req) {
    web.login_succeeded(guard, req["body"]["key"])
    return web.json({"ok": true})
}
fn login(req) {
    web.session_rotate(req)
    web.session_set(req, "user", req["body"]["user"])
    return web.json({"ok": true})
}
fn logout(req) {
    web.session_destroy(req)
    return web.json({"ok": true})
}
fn kick(req) { return web.json({"ended": web.session_end_all(app, "user", req["body"]["user"])}) }
fn bad(req) {
    web.session_set(req, "f", fn() => 1)
    return web.json({"ok": true})
}
fn two(req) {
    web.session_set(req, "a", [1, {"x": null, "y": 2.5}])
    web.session_set(req, "b", "é")
    return web.json({"data": [web.session_get(req, "a"), web.session_get(req, "b"), web.session_get(req, "n")]})
}
web.route(app, "GET", "/visit", visit)
web.route(app, "POST", "/attempt", attempt)
web.route(app, "POST", "/forgive", forgive)
web.route(app, "POST", "/login", login)
web.route(app, "POST", "/logout", logout)
web.route(app, "POST", "/kick", kick)
web.route(app, "GET", "/bad", bad)
web.route(app, "GET", "/two", two)
let limited = web.group(app, "/limited")
web.rate_limit(limited, 4, 60)
web.route(limited, "GET", "/tick", fn(req) => web.json({"ok": true}))
let by_session = web.group(app, "/sess")
web.rate_limit(by_session, 3, 60, "session")
web.route(by_session, "GET", "/tick", visit)
web.serve(app, 0)
'''

STEPS = (
    [("GET", "/visit", {}, None) for _ in range(6)]
    + [("POST", "/login", JSON, '{"user": "alice"}')] + [("GET", "/visit", {}, None) for _ in range(3)]
    + [("stash",), ("POST", "/login", JSON, '{"user": "alice"}'), ("GET", "/visit", {}, None), ("restore",), ("GET", "/visit", {}, None)]
    + [("POST", "/kick", JSON, '{"user": "alice"}'), ("GET", "/visit", {}, None), ("GET", "/visit", {}, None)]
    + [("POST", "/attempt", JSON, '{"key": "k1"}') for _ in range(5)] + [("POST", "/attempt", JSON, '{"key": "k2"}'), ("POST", "/forgive", JSON, '{"key": "k2"}'), ("POST", "/attempt", JSON, '{"key": "k2"}')]
    + [("GET", "/limited/tick", {}, None) for _ in range(7)]
    + [("forget",)] + [("GET", "/sess/tick", {}, None) for _ in range(5)]
    + [("GET", "/two", {}, None), ("GET", "/visit", {}, None), ("GET", "/bad", {}, None), ("GET", "/visit", {}, None)]
    + [("POST", "/logout", JSON, "{}"), ("GET", "/visit", {}, None), ("POST", "/logout", JSON, "{}")]
)


def launch(command, env, shared, index, port=None, count=2):
    environment = dict(env)
    environment.update({"YUMI_WORKERS": str(count), "YUMI_WORKER_INDEX": str(index), "YUMI_SHARED_DIR": shared})
    if port:
        environment["YUMI_FORCE_PORT"] = str(port)
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment, cwd=str(ROOT))
    line = process.stdout.readline().strip()
    if not line.startswith("http://127.0.0.1:"):
        process.kill()
        raise AssertionError("worker %d did not start: %r %s" % (index, line, process.stderr.read()[:400]))
    return process, int(line.rsplit(":", 1)[1])


GUARDS = r'''import std.web as web
let app = web.app()
let quick = web.login_guard(3, 1, 30)
let slow = web.login_guard(8, 600, 30)
let short = web.login_guard(4, 600, 20)
fn guard(req) { return if req["body"]["guard"] == "quick" { quick } else if req["body"]["guard"] == "short" { short } else { slow } }
fn failed(req) { return web.json({"locked_for": web.login_failed(guard(req), req["body"]["key"])}) }
fn blocked(req) { return web.json({"blocked": web.login_blocked(guard(req), req["body"]["key"]) > 0}) }
web.route(app, "POST", "/failed", failed)
web.route(app, "POST", "/blocked", blocked)
web.serve(app, 0)
'''


class WorkersCase(SqliteCase):
    def group(self, command, env, label):
        shared = tempfile.mkdtemp(prefix="yumiscript-workers-test-")
        os.chmod(shared, 0o700)
        if label == "reference":  # the reference's supervisor prepares the file; the native workers create the tables themselves
            sys.path.insert(0, str(ROOT))
            from yumiscript_core import workers
            workers.prepare(os.path.join(shared, "state.sqlite"))
        first, port = launch(command, env, shared, 0)
        second, other = launch(command, env, shared, 1, port)
        self.assertEqual(port, other)
        return shared, [first, second], port

    def run_group(self, command, env, label):
        shared, processes, port = self.group(command, env, label)
        try:
            answers = run_script(port, [step for step in STEPS])
            return answers
        finally:
            for process in processes:
                stop(process)

    def test_two_workers_share_sessions_guards_and_limits(self):
        source = self.snippet(PROGRAM, "workers_app")
        binary = self.build_v3(source, "workers_app")
        began = time.monotonic()
        expected = self.run_group(reference_command(source), dict(os.environ), "reference")
        actual = self.run_group([str(binary)], dict(EMPTY_ENV), "native")
        seconds = time.monotonic() - began
        self.assertEqual(len(expected), len(actual))
        mine = [s for s in STEPS if s[0] not in ("sleep", "forget", "stash", "restore")]

        def worker_free(answer):
            return (answer[0], answer[1], re.sub(r'"worker": "[0-9-]+"', '"worker": "W"', answer[2]))
        problems = []
        for step, want, got in zip(mine, expected, actual):
            if worker_free(by_the_clock(want, got, seconds)) != worker_free(got):
                problems.append("%s\n  reference %s\n  native    %s" % (step, str(want)[:500], str(got)[:500]))
        self.assertEqual(problems, [], "\n".join(problems[:5]))
        served = {m.group(1) for a in actual for m in [re.search(r'"worker": "([0-9-]+)"', a[2])] if m}
        self.assertEqual(served, {"0", "1"}, "both workers must have served requests")
        statuses = [a[0] for a in actual]
        self.assertIn(429, statuses)

    def test_the_login_guard_of_four_workers_counts_failures_of_one_moment(self):
        # one limit for the group: 7 failures at once do not lock a name whose limit is 8, 8 at once always do, and a guard with a short window leaves the failures of another one alone
        binary = self.build_v3(self.snippet(GUARDS, "workers_guards"), "workers_guards")
        shared = tempfile.mkdtemp(prefix="yumiscript-workers-test-")
        processes, port = [], None
        for index in range(4):
            process, port = launch([str(binary)], dict(EMPTY_ENV), shared, index, port, 4)
            processes.append(process)

        def ask(path, guard, key):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            try:
                connection.request("POST", path, json.dumps({"guard": guard, "key": key}), {"Content-Type": "application/json"})
                answer = connection.getresponse()
                text = answer.read().decode()
                self.assertEqual(answer.status, 200, text)
                return json.loads(text)
            finally:
                connection.close()

        try:
            with ThreadPoolExecutor(8) as crowd:
                for n in range(25):
                    answers = list(crowd.map(lambda _: ask("/failed", "slow", "few%d" % n)["locked_for"], range(7)))
                    self.assertEqual(answers, [0] * 7)
                    self.assertFalse(ask("/blocked", "slow", "few%d" % n)["blocked"])
                    answers = list(crowd.map(lambda _: ask("/failed", "slow", "many%d" % n)["locked_for"], range(8)))
                    self.assertGreater(max(answers), 0, "8 failures at once passed a limit of 8")
                    self.assertTrue(ask("/blocked", "slow", "many%d" % n)["blocked"])
            # twice and four times as many at once as the limit: the one that locks takes the failures away, and a late one must see the lock and not an empty count.  Never more than
            # limit - 1 go by; fewer can, because one that was early and looks again after the lock is told of it.  When the lock is over the count begins at nothing.
            with ThreadPoolExecutor(16) as crowd:
                for n in range(80):
                    key, many = "crowd%d" % n, 8 if n % 2 else 16
                    answers = list(crowd.map(lambda _: ask("/failed", "short", key)["locked_for"], range(many)))
                    self.assertLessEqual(answers.count(0), 3, "more failures than the limit went by without the lock: %s" % answers)
                time.sleep(20.5)
                for n in range(80):
                    again = [ask("/failed", "short", "crowd%d" % n)["locked_for"] for _ in range(4)]
                    self.assertEqual(again, [0, 0, 0, 20], "a failure outlived the lock")
            time.sleep(1.5)
            self.assertEqual(ask("/failed", "quick", "other"), {"locked_for": 0})      # its window is a second: the failures above are older than that
            self.assertEqual(ask("/failed", "slow", "few0"), {"locked_for": 30})
            self.assertTrue(ask("/blocked", "slow", "few0")["blocked"])
        finally:
            for process in processes:
                stop(process)

    def test_a_single_process_is_not_in_a_group(self):
        # without YUMI_WORKERS the state stays in memory and no shared file is used
        source = self.snippet(PROGRAM, "workers_single")
        binary = self.build_v3(source, "workers_single")
        shared = tempfile.mkdtemp(prefix="yumiscript-workers-test-")
        environment = dict(EMPTY_ENV)
        environment["YUMI_SHARED_DIR"] = shared
        process = subprocess.Popen([str(binary)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment)
        port = int(process.stdout.readline().strip().rsplit(":", 1)[1])
        try:
            run_script(port, [("GET", "/visit", {}, None), ("GET", "/visit", {}, None)])
        finally:
            stop(process)
        self.assertEqual(os.listdir(shared), [])


if __name__ == "__main__":
    unittest.main()

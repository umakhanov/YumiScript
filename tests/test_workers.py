"""`yumiscript run --workers N`: several processes on one port that must behave like one server."""
import http.client
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import sys
import signal
import subprocess
import tempfile
from threading import Thread
import time
import unittest
from urllib.parse import urlsplit

from test_workflow import CLI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import uvicorn  # noqa: F401
    HAVE_UVICORN = True
except ImportError:  # pragma: no cover
    HAVE_UVICORN = False

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sessionapp"
BOT = 'import std.telegram as tg\ntg.serve({"start": "hi"})\n'


class Supervised:
    def __init__(self, base, count, app="app.yus", **env):
        self.dir = Path(base) / "app"
        shutil.copytree(FIXTURE, self.dir)
        self.child = subprocess.Popen([*CLI, "run", app, "--workers", str(count)], cwd=self.dir, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                      start_new_session=True, env={**os.environ, "MODE": "production", "PYTHONIOENCODING": "utf-8", **env})
        lines = Queue()
        Thread(target=lambda: [lines.put(line.strip()) for line in self.child.stdout], daemon=True).start()
        try:
            url = lines.get(timeout=20)
        except Exception:
            os.killpg(self.child.pid, signal.SIGKILL)  # the workers inherit the supervisor's stderr: killing only the supervisor leaves the pipe open and read() below would block forever
            self.child.wait()
            message = self.child.stderr.read()
            self.child.stderr.close()
            self.child.stdout.close()
            raise AssertionError("workers did not start: " + message)
        self.host, self.port = urlsplit(url).hostname, urlsplit(url).port

    def call(self, method, path, body=None, sid=None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        headers = {"Content-Type": "application/json"}
        if sid:
            headers["Cookie"] = f"yumiscript_sid={sid}"
        try:
            conn.request(method, path, json.dumps(body).encode() if body is not None else None, headers)
            reply = conn.getresponse()
            data = json.loads(reply.read() or b"null")
            cookies = [v for k, v in reply.getheaders() if k.lower() == "set-cookie"]
            return reply.status, data, cookies
        finally:
            conn.close()

    def stop(self):
        if self.child.poll() is None:
            self.child.send_signal(signal.SIGTERM)
            try:
                self.child.wait(20)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        self.child.stderr.close()
        self.child.stdout.close()


@unittest.skipUnless(HAVE_UVICORN, "uvicorn is not installed")
@unittest.skipUnless(hasattr(__import__("socket"), "SO_REUSEPORT"), "SO_REUSEPORT is not available")
class Workers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def start(self, count=2, **kw):
        server = Supervised(self.tmp, count, **kw)
        self.addCleanup(server.stop)
        return server

    def spread(self, server, tries=60):
        seen = set()
        for _ in range(tries):
            status, data, _ = server.call("GET", "/who")
            self.assertEqual(status, 200)
            seen.add(data["worker"])
            if len(seen) > 1:
                break
        return seen

    def test_requests_reach_more_than_one_worker(self):
        self.assertEqual(self.spread(self.start(2)), {"0", "1"})

    def test_login_in_one_worker_is_seen_by_the_others(self):
        server = self.start(2)
        status, _, cookies = server.call("POST", "/login", {"user": "ann", "rotate": True})
        self.assertEqual(status, 200)
        sid = cookies[0].split("=", 1)[1].split(";", 1)[0]
        seen = set()
        for _ in range(40):
            status, data, _ = server.call("GET", "/me", sid=sid)
            self.assertEqual(data["user"], "ann")
        for _ in range(40):  # same check, tied to which worker answered
            seen.add(server.call("GET", "/who")[1]["worker"])
        self.assertEqual(seen, {"0", "1"})

    def test_logout_and_kick_work_across_workers(self):
        server = self.start(2)
        sids = []
        for user in ("ann", "bob", "ann"):
            sids.append(server.call("POST", "/login", {"user": user, "rotate": False})[2][0].split("=", 1)[1].split(";", 1)[0])
        status, data, _ = server.call("POST", "/kick", {"user": "ann"})
        self.assertEqual(data["ended"], 2)
        for _ in range(10):
            self.assertIsNone(server.call("GET", "/me", sid=sids[0])[1]["user"])
            self.assertIsNone(server.call("GET", "/me", sid=sids[2])[1]["user"])
            self.assertEqual(server.call("GET", "/me", sid=sids[1])[1]["user"], "bob")
        status, _, cookies = server.call("POST", "/logout", sid=sids[1])
        self.assertTrue(any("Max-Age=0" in c or "expires" in c.lower() for c in cookies))
        for _ in range(10):
            self.assertIsNone(server.call("GET", "/me", sid=sids[1])[1]["user"])

    def test_forged_session_id_is_not_adopted(self):
        server = self.start(2)
        for _ in range(10):
            status, data, cookies = server.call("GET", "/me", sid="forged-session-id")
            self.assertIsNone(data["user"])
            self.assertFalse([c for c in cookies if "forged" in c])

    def test_login_attempt_limit_is_shared(self):
        server = self.start(2)
        results = [server.call("POST", "/attempt", {"key": "ip|ann"})[0] for _ in range(6)]
        # 3 failures allowed in total across workers; the 3rd locks, every later call is refused by every worker
        self.assertEqual(results[:3], [200, 200, 200])
        self.assertEqual(results[3:], [429, 429, 429])

    def test_rate_limit_is_one_number_for_all_workers(self):
        server = self.start(2)
        results, workers = [], set()
        for _ in range(9):
            status, data, _ = server.call("GET", "/limited/tick")
            results.append(status)
            workers.add(data.get("worker"))
        # 5 allowed in total, not 5 per worker: the 6th request is refused no matter which worker answers it
        self.assertEqual(results, [200] * 5 + [429] * 4)

    def test_rate_limit_counts_parallel_requests_from_both_workers_exactly(self):
        server = self.start(2)
        statuses = []
        def hit():
            statuses.append(server.call("GET", "/limited/tick")[0])
        pool = [Thread(target=hit) for _ in range(12)]
        for t in pool:
            t.start()
        for t in pool:
            t.join()
        self.assertEqual((statuses.count(200), statuses.count(429)), (5, 7))

    def test_parallel_writes_to_different_keys_of_one_session_both_survive(self):
        server = self.start(2)
        status, _, cookies = server.call("POST", "/login", {"user": "ann", "rotate": True})
        sid = cookies[0].split("=", 1)[1].split(";", 1)[0]
        for round_ in range(6):  # repeat: the two requests must overlap in time, and land in different workers some of the time
            a, b = f"a{round_}", f"b{round_}"
            first = Thread(target=lambda: server.call("POST", "/put", {"key": "a", "value": a, "delay": .6}, sid=sid))
            second = Thread(target=lambda: server.call("POST", "/put", {"key": "b", "value": b, "delay": .3}, sid=sid))
            first.start()
            time.sleep(.05)
            second.start()
            first.join()
            second.join()
            _, data, _ = server.call("GET", "/all", sid=sid)
            self.assertEqual((data["a"], data["b"], data["user"]), (a, b, "ann"), f"round {round_}")

    def test_stateless_requests_create_no_sessions_with_workers(self):
        server = self.start(2)
        for _ in range(20):
            status, data, cookies = server.call("GET", "/ping")
            self.assertEqual((status, cookies), (200, []))

    def test_crashed_worker_is_restarted(self):
        server = self.start(2)
        children = subprocess.run(["pgrep", "-P", str(server.child.pid)], capture_output=True, text=True).stdout.split()
        self.assertEqual(len(children), 2)
        os.kill(int(children[1]), signal.SIGKILL)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            now = subprocess.run(["pgrep", "-P", str(server.child.pid)], capture_output=True, text=True).stdout.split()
            if len(now) == 2 and set(now) != set(children):
                break
            time.sleep(.2)
        else:
            self.fail("worker was not restarted")
        end = time.monotonic() + 20
        seen = set()
        while seen != {"0", "1"} and time.monotonic() < end:  # the new process needs a moment before it listens
            seen |= self.spread(server, 20)
            time.sleep(.2)
        self.assertEqual(seen, {"0", "1"})

    def test_sigterm_stops_all_workers_and_removes_shared_files(self):
        server = self.start(2)
        children = subprocess.run(["pgrep", "-P", str(server.child.pid)], capture_output=True, text=True).stdout.split()
        server.child.send_signal(signal.SIGTERM)
        server.child.wait(20)
        for pid in children:
            self.assertFalse(Path(f"/proc/{pid}").exists() and "yumiscript" in Path(f"/proc/{pid}/cmdline").read_text(errors="replace")
                             and Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z")
        self.assertEqual(list(Path(tempfile.gettempdir()).glob("yumiscript-workers-*/state.sqlite")) and
                         [p for p in Path(tempfile.gettempdir()).glob("yumiscript-workers-*") if (p / "state.sqlite").exists() and
                          str(server.child.pid) in str(p)], [])

    def test_rejects_bad_counts(self):
        for bad in ("0", "-2", "99"):
            result = subprocess.run([*CLI, "run", "x.yus", "--workers", bad], capture_output=True, text=True, cwd=self.tmp)
            self.assertEqual(result.returncode, 1, bad)

    def test_telegram_poller_refuses_to_start_in_a_worker(self):
        env = {**os.environ, "YUMI_WORKERS": "2", "YUMI_WORKER_INDEX": "1", "YUMI_SHARED_DIR": self.tmp,
               "TELEGRAM_API_URL": "http://127.0.0.1:9", "TELEGRAM_BOT_TOKEN": "123456:fake-token", "BOT_TOKEN": "123456:fake-token", "PYTHONIOENCODING": "utf-8"}
        result = subprocess.run([*CLI, "-c", BOT], capture_output=True, text=True, env=env, cwd=self.tmp, timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("cannot run inside --workers", result.stderr)


class SharedState(unittest.TestCase):
    """The shared SQLite tables without starting processes."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "state.sqlite")

    def test_session_table_round_trip_and_limits(self):
        from yumiscript_core.workers import SharedSessions
        store = SharedSessions(self.path, limit=3)
        meta = lambda t: {"created": t, "seen": t, "issued": t}
        for i in range(5):
            store.insert(f"s{i}", {"n": i}, meta(float(i)), 10.0, 1000, 5000)
        self.assertIsNone(store.load("s0"))
        self.assertEqual(store.load("s4")[0], {"n": 4})
        self.assertFalse(store.update("gone", {"x": 1}, meta(1.0), None))
        with self.assertRaises(ValueError):
            store.insert("bad", {"v": object()}, meta(1.0), 10.0, 1000, 5000)
        self.assertEqual(store.end_all("n", 4), 1)

    def test_session_update_merges_key_by_key_and_never_resurrects(self):
        from yumiscript_core.workers import SharedSessions
        store = SharedSessions(self.path)
        meta = {"created": 1.0, "seen": 1.0, "issued": 1.0}
        store.insert("s", {"keep": 1, "gone": 1, "x": 0}, meta, 2.0, 1000, 5000)
        data, m, snapshot = store.load("s")
        other = store.load("s")  # a second request that started from the same state
        data["x"] = "first"
        del data["gone"]
        self.assertTrue(store.update("s", data, m, snapshot))
        later = other[0]
        later["y"] = "second"
        self.assertTrue(store.update("s", later, other[1], other[2]))
        self.assertEqual(store.load("s")[0], {"keep": 1, "x": "first", "y": "second"})
        store.delete("s")
        self.assertFalse(store.update("s", later, other[1], other[2]))
        self.assertIsNone(store.load("s"))

    def test_shared_limiter_matches_the_single_process_limiter(self):
        from yumiscript_core.workers import SharedLimiter
        limiter = SharedLimiter(self.path, 2, 10, "ip")
        self.assertEqual([limiter.check("c", 100.0), limiter.check("c", 101.0), limiter.check("c", 102.0)][:2], [0, 0])
        self.assertGreater(limiter.check("c", 103.0), 0)
        self.assertEqual(limiter.check("other", 103.0), 0)
        self.assertEqual(limiter.check("c", 111.0), 0)  # the window has ended

    def test_a_login_guard_forgets_only_its_own_failures(self):
        from yumiscript_core.workers import SharedLoginGuard
        slow, quick = SharedLoginGuard(self.path, 2, 600, 30), SharedLoginGuard(self.path, 2, 1, 30)
        self.assertEqual(slow.failed("k", 100.0), 0)
        self.assertEqual(quick.failed("k", 200.0), 0)
        self.assertEqual(slow.failed("k", 300.0), 30)

    def test_login_guard_matches_single_process_behaviour(self):
        from yumiscript_core.workers import SharedLoginGuard
        guard = SharedLoginGuard(self.path, 2, 60, 30)
        self.assertEqual(guard.failed("k", 100.0), 0)
        self.assertEqual(guard.failed("k", 101.0), 30)
        self.assertGreater(guard.blocked("k", 102.0), 0)
        self.assertEqual(guard.blocked("k", 140.0), 0)
        guard.succeeded("k")


if __name__ == "__main__":
    unittest.main()

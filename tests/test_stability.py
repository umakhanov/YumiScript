"""Stability: memory and descriptor leaks under sustained mixed load.

Quick by default (about 40 s in total). For a long run set YUMI_LONG_SECONDS, for example
`YUMI_LONG_SECONDS=1800 python -m unittest test_stability` (the server tests then run that long, one after the other)."""
import gc
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from email.message import Message
from queue import Queue
from urllib.parse import urlsplit

from test_workflow import CLI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from yumiscript_core import apps_web  # noqa: E402

try:
    import uvicorn  # noqa: F401
    HAVE_UVICORN = True
except ImportError:  # pragma: no cover
    HAVE_UVICORN = False

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sessionapp"
LONG = float(os.environ.get("YUMI_LONG_SECONDS", "0") or 0)
DURATION = LONG or 20.0


def raw(method, target, body=b"", cookie="", content_type="application/json"):
    headers = Message()
    headers["Host"] = "127.0.0.1:1"
    if body:
        headers["Content-Type"] = content_type
    if cookie:
        headers["Cookie"] = cookie
    return apps_web.RawRequest(method, target, headers, body, "127.0.0.1", 1)


def tree(pid):
    found, stack = [], [pid]
    while stack:
        current = stack.pop()
        found.append(current)
        try:
            stack.extend(int(c) for c in Path(f"/proc/{current}/task/{current}/children").read_text().split())
        except OSError:
            pass
    return found


def pss_mb(pid):
    total = 0
    for p in tree(pid):
        try:
            for row in Path(f"/proc/{p}/smaps_rollup").read_text().splitlines():
                if row.startswith("Pss:"):
                    total += int(row.split()[1])
        except OSError:
            pass
    return total / 1024


def open_fds(pid):
    return sum(len(os.listdir(f"/proc/{p}/fd")) for p in tree(pid) if os.path.isdir(f"/proc/{p}/fd"))


class InProcess(unittest.TestCase):
    def build(self):
        app = apps_web.App()
        apps_web.session_lifetime(app, 600, 3600)

        def login(req):
            apps_web.session_set(req, "user", req["body"]["user"])
            if req["body"].get("rotate"):
                apps_web.session_rotate(req)
            return apps_web.json_response({"ok": True})

        def logout(req):
            apps_web.session_destroy(req)
            return apps_web.json_response({"ok": True})

        apps_web.route(app, "POST", "/login", login)
        apps_web.route(app, "POST", "/logout", logout)
        apps_web.route(app, "GET", "/me", lambda req: apps_web.json_response({"user": apps_web.session_get(req, "user", None)}))
        apps_web.route(app, "GET", "/ping", lambda req: apps_web.text_response("pong"))
        apps_web.route(app, "POST", "/items", lambda req: apps_web.json_response(req["valid"]["body"], 201),
                       {"body": {"title": {"type": "str", "min": 1, "max": 20}}})
        apps_web.route(app, "GET", "/items/:id", lambda req: apps_web.json_response(req["valid"]["params"]), {"params": {"id": "int"}})
        return app

    def cycle(self, app, n):
        for i in range(n):
            user = json.dumps({"user": f"u{i % 50}", "rotate": bool(i % 2)}).encode()
            result = apps_web.handle(app, raw("POST", "/login", user))
            cookie = ""
            for key, value in result.headers:
                if key.lower() == "set-cookie":
                    cookie = value.split(";", 1)[0]
            self.assertEqual(apps_web.handle(app, raw("GET", "/me", cookie=cookie)).status, 200)
            self.assertEqual(apps_web.handle(app, raw("POST", "/logout", cookie=cookie)).status, 200)
            apps_web.handle(app, raw("GET", "/ping"))
            apps_web.handle(app, raw("GET", "/nope"))                      # 404
            apps_web.handle(app, raw("DELETE", "/ping"))                   # 405
            apps_web.handle(app, raw("POST", "/items", b"{broken"))        # 400
            apps_web.handle(app, raw("POST", "/items", b'{"title": ""}'))  # 422
            apps_web.handle(app, raw("POST", "/items", b'{"title": "ok"}'))
            apps_web.handle(app, raw("GET", f"/items/{i}"))
            apps_web.handle(app, raw("GET", "/items/x"))                   # 404 (params schema)
            apps_web.handle(app, raw("GET", "/me", cookie="yumiscript_sid=forged"))

    def test_no_heap_growth_and_no_session_residue(self):
        app = self.build()
        self.cycle(app, 300)  # warm-up: caches, interned strings, first allocations
        gc.collect()
        tracemalloc.start()
        try:
            before = tracemalloc.take_snapshot()
            self.cycle(app, 3000)
            gc.collect()
            after = tracemalloc.take_snapshot()
        finally:
            tracemalloc.stop()
        growth = sum(stat.size_diff for stat in after.compare_to(before, "filename"))
        self.assertLess(growth, 512 * 1024, f"heap grew by {growth / 1024:.0f} KiB over 3000 login/logout cycles (33000 requests)")
        self.assertEqual(len(app.sessions), 0)
        self.assertEqual(len(app.session_meta), 0)
        self.assertEqual(len(apps_web.ACTIVE), 0)

    def test_session_table_stays_bounded(self):
        app = self.build()
        app.session_max = 200
        for i in range(2000):
            apps_web.handle(app, raw("POST", "/login", json.dumps({"user": f"u{i}"}).encode()))  # never logged out
        self.assertLessEqual(len(app.sessions), 200)
        self.assertEqual(set(app.sessions), set(app.session_meta))


class Server:
    def __init__(self, base, workers=1):
        self.app = Path(base) / f"app{workers}"
        shutil.copytree(FIXTURE, self.app)
        command = [*CLI, "run", "app.yus"] + (["--workers", str(workers)] if workers > 1 else [])
        self.child = subprocess.Popen(command, cwd=self.app, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                      env={**os.environ, "MODE": "production", "PYTHONIOENCODING": "utf-8"})
        lines = Queue()
        threading.Thread(target=lambda: [lines.put(line.strip()) for line in self.child.stdout], daemon=True).start()
        try:
            url = lines.get(timeout=30)
        except Exception:
            self.child.kill()
            self.child.wait()
            message = self.child.stderr.read()
            self.child.stderr.close()
            self.child.stdout.close()
            raise AssertionError("server did not start: " + message)
        self.port = urlsplit(url).port
        self.errors = 0

    def call(self, method, path, body=None, sid=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            headers = {"Content-Type": "application/json"}
            if sid:
                headers["Cookie"] = f"yumiscript_sid={sid}"
            conn.request(method, path, json.dumps(body).encode() if body is not None else None, headers)
            reply = conn.getresponse()
            reply.read()
            cookies = [v for k, v in reply.getheaders() if k.lower() == "set-cookie"]
            return reply.status, cookies
        finally:
            conn.close()

    def stop(self):
        if self.child.poll() is None:
            self.child.send_signal(signal.SIGTERM)
            try:
                self.child.wait(25)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        self.child.stderr.close()
        self.child.stdout.close()


def hammer(server, stop_at, failures, threads=6):
    def worker(index):
        n = 0
        while time.monotonic() < stop_at:
            n += 1
            try:
                status, cookies = server.call("POST", "/login", {"user": f"u{(index * 7 + n) % 40}", "rotate": bool(n % 2)})
                sid = cookies[0].split("=", 1)[1].split(";", 1)[0] if cookies else None
                server.call("GET", "/me", sid=sid)
                server.call("POST", "/logout", sid=sid)
                server.call("GET", "/ping")
                server.call("POST", "/attempt", {"key": f"k{n % 10}"})
                server.call("GET", "/nothing-here")
            except Exception as exc:  # a dropped connection is a failure of the server under test
                failures.append(repr(exc))
                time.sleep(.05)
    pool = [threading.Thread(target=worker, args=(i,)) for i in range(threads)]
    for t in pool:
        t.start()
    return pool


@unittest.skipUnless(HAVE_UVICORN, "uvicorn is not installed")
@unittest.skipUnless(os.path.isdir("/proc/self/fd"), "needs /proc")
class Sustained(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def run_load(self, workers):
        server = Server(self.tmp, workers)
        self.addCleanup(server.stop)
        for _ in range(30):
            server.call("GET", "/ping")
        time.sleep(1.0)
        baseline_fds = open_fds(server.child.pid)
        failures = []
        started = time.monotonic()
        pool = hammer(server, started + DURATION, failures)
        samples = []
        while any(t.is_alive() for t in pool):
            time.sleep(max(1.0, DURATION / 20))
            samples.append((time.monotonic() - started, pss_mb(server.child.pid), open_fds(server.child.pid)))
        for t in pool:
            t.join()
        time.sleep(1.5)
        settled_fds = open_fds(server.child.pid)
        self.assertEqual(failures, [], failures[:3])
        self.assertTrue(server.child.poll() is None, "the server died under load")
        warm = [m for t, m, f in samples if t >= DURATION * 0.35]
        self.assertGreaterEqual(len(warm), 3, samples)
        growth = warm[-1] - warm[0]
        limit = 4.0 + 0.002 * DURATION  # a little slack that grows with the run length
        self.assertLess(growth, limit, f"resident memory grew by {growth:.1f} MB after warm-up (limit {limit:.1f}); samples {samples}")
        self.assertLessEqual(settled_fds, baseline_fds + 4, f"descriptors {baseline_fds} -> {settled_fds}")
        return samples

    def test_single_process(self):
        self.run_load(1)

    @unittest.skipUnless(hasattr(__import__("socket"), "SO_REUSEPORT"), "needs SO_REUSEPORT")
    def test_two_workers(self):
        self.run_load(2)


if __name__ == "__main__":
    unittest.main()

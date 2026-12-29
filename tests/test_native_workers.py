"""`yumiscript run --workers 2`, the native part alone: sessions, login guards and limits are one for both processes.  Here the expected answers are written down, so nothing of the Python reference is
needed (tests/test_cli_yumiscript.py compares with it, where it has uvicorn).

Every request has a connection of its own, so the system deals them out to both processes; each test insists that both have answered.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest -v test_native_workers"""
import concurrent.futures
import http.client
import json
import os
import re
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import native_cli
import test_native_sqlite
from test_native_web_workers import PROGRAM


class Workers(unittest.TestCase):
    PROGRAM = PROGRAM

    @classmethod
    def setUpClass(cls):
        cls.helpers, problem = test_native_sqlite.helper_dir()
        if problem:
            raise unittest.SkipTest("NOT MEASURED: the state of the group needs the sqlite helper: " + problem)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="workers_")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "app.yus").write_text(self.PROGRAM, encoding="utf-8")
        (self.folder / "tmp").mkdir()
        self.errors = open(self.folder / "errors", "w+")
        self.addCleanup(self.errors.close)
        self.process = subprocess.Popen([native_cli.native()[0], "run", "--workers", "2", "app.yus"], cwd=self.folder, stdout=subprocess.PIPE, stderr=self.errors, text=True, start_new_session=True,
                                        env={"PATH": "/usr/bin:/bin", "HOME": str(self.folder), "TMPDIR": str(self.folder / "tmp"), "YUMI_HELPER_DIR": str(self.helpers)})
        self.addCleanup(self.end)
        line = self.process.stdout.readline().strip()
        self.assertRegex(line, r"^http://127\.0\.0\.1:\d+$", (self.folder / "errors").read_text())
        self.port = int(line.rsplit(":", 1)[1])
        self.served = set()
        # the address is said when the first process listens; the second one follows
        for _ in range(200):
            self.ask("/visit")
            if self.served == {"0", "1"}:
                break
            time.sleep(0.02)
        self.served = set()

    def end(self):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGKILL)
        self.process.wait()
        self.process.stdout.close()

    def ask(self, path, body=None, cookie=None):
        """-> (status, JSON or text, the cookie that counts from now on)"""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            headers = {} if cookie is None else {"Cookie": cookie}
            if body is not None:
                headers["Content-Type"] = "application/json"
            c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers)
            answer = c.getresponse()
            text = answer.read().decode()
            made = answer.getheader("Set-Cookie")
        finally:
            c.close()
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        if isinstance(value, dict) and "worker" in value:
            self.served.add(value["worker"])
        return answer.status, value, cookie if made is None else made.split(";")[0]

    def test_a_session_goes_from_one_process_to_the_other(self):
        cookie = None
        for n in range(1, 41):
            status, value, cookie = self.ask("/visit", cookie=cookie)
            self.assertEqual((status, value["n"]), (200, n))
        self.assertEqual(self.served, {"0", "1"})
        # a sign-in gives a new name to the session: the old one is worth nothing in either process
        before = cookie
        status, _, cookie = self.ask("/login", {"user": "alice"}, cookie)
        self.assertEqual(status, 200)
        self.assertNotEqual(cookie, before)
        for _ in range(12):
            self.assertIsNone(self.ask("/visit", cookie=before)[1]["user"])
            self.assertEqual(self.ask("/visit", cookie=cookie)[1]["user"], "alice")
        # one process ends all sessions of a user, the other one knows it
        other = self.ask("/login", {"user": "alice"})[2]
        self.assertEqual(self.ask("/kick", {"user": "alice"})[1], {"ended": 2})
        for _ in range(12):
            for one in (cookie, other):
                self.assertIsNone(self.ask("/visit", cookie=one)[1]["user"])

    def test_a_guard_counts_for_both(self):
        said = [self.ask("/attempt", {"key": "ann"})[:2] for _ in range(20)]
        self.assertEqual(said[:3], [(200, {"locked_for": 0}), (200, {"locked_for": 0}), (200, {"locked_for": 30})])
        self.assertEqual(said[3:], [(429, {"blocked": True})] * 17)
        # a success wipes the count: two mistakes, the right word, and again two mistakes lock nobody out
        for _ in range(3):
            for _ in range(2):
                self.assertEqual(self.ask("/attempt", {"key": "bob"})[:2], (200, {"locked_for": 0}))
            self.assertEqual(self.ask("/forgive", {"key": "bob"})[0], 200)

    def test_a_limit_holds_when_all_come_at_once(self):
        with concurrent.futures.ThreadPoolExecutor(40) as pool:
            answers = list(pool.map(lambda _: self.ask("/limited/tick")[0], range(120)))
        self.assertEqual((answers.count(200), answers.count(429)), (4, 116))
        with concurrent.futures.ThreadPoolExecutor(40) as pool:
            guesses = list(pool.map(lambda _: self.ask("/attempt", {"key": "all at once"}), range(60)))
        counted = [g[1] for g in guesses if g[0] == 200]
        self.assertLessEqual(sum(g["locked_for"] == 0 for g in counted), 2, "more tries than the guard allows")
        self.assertGreaterEqual(sum(g["locked_for"] > 0 for g in counted), 1)

    def test_a_process_that_dies_takes_no_session_with_it(self):
        cookie = self.ask("/login", {"user": "alice"})[2]
        children = subprocess.run(["ps", "-o", "pid=,args=", "--ppid", str(self.process.pid)], capture_output=True, text=True).stdout.splitlines()
        workers = [int(line.split()[0]) for line in children if "yhp-" not in line]
        self.assertEqual(len(workers), 2, children)
        os.kill(workers[0], signal.SIGKILL)
        seen, end = 0, time.monotonic() + 20
        self.served = set()
        while time.monotonic() < end and (self.served != {"0", "1"} or seen < 30):
            try:
                status, value, _ = self.ask("/visit", cookie=cookie)
            except OSError:                                                          # the connection was in the process that died
                time.sleep(0.05)
                continue
            self.assertEqual((status, value["user"]), (200, "alice"))
            seen += 1
        self.assertEqual(self.served, {"0", "1"}, "the dead process has a follower")

    def test_the_end(self):
        self.process.send_signal(signal.SIGTERM)
        self.assertEqual(self.process.wait(30), 0)
        with self.assertRaises(OSError):
            self.ask("/visit")
        self.assertEqual(list((self.folder / "tmp").iterdir()), [], "the folder of the group is gone")
        self.assertNotRegex((self.folder / "errors").read_text(), re.compile("error", re.I))


class LongSessions(Workers):
    """A session of more than 64 KB could be written and not read: every later request of every visitor to that process got an error."""
    PROGRAM = """import std.web as web
import std.system as sys
let app = web.app()
fn visit(req) { return web.json({"n": 1, "worker": sys.getenv("YUMI_WORKER_INDEX", "-"), "size": len(web.session_get(req, "note", ""))}) }
fn keep(req) {
    web.session_set(req, "note", "ю" * req["body"]["size"])
    return web.json({"ok": true})
}
web.route(app, "GET", "/visit", visit)
web.route(app, "POST", "/keep", keep)
""" + PROGRAM[PROGRAM.rindex('"/two", two)') + 12:]

    def test_a_long_session(self):
        for size in (40000, 70000, 1000000):
            cookie = self.ask("/keep", {"size": size})[2]
            for _ in range(8):
                self.assertEqual(self.ask("/visit", cookie=cookie)[:2][1].get("size"), size)
                self.assertEqual(self.ask("/visit")[1].get("size"), 0)
        self.assertEqual(self.served, {"0", "1"})


for _name in [n for n in vars(Workers) if n.startswith("test_")]:
    setattr(LongSessions, _name, None)


if __name__ == "__main__":
    unittest.main()

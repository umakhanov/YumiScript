"""web.get(app, "/user/:id", fn(name) => ...): the address and the function name different things, so every visitor would get a 422.  `yumiscript check`, `yumiscript run` and `yumiscript build` say it
before the first visitor, with the place, also when the function or the route stands in another file; and a 422 is told to the author in the terminal (number 47 of the third blind set).

Run:  cd tests/apps && python3 -m unittest -v test_route_names"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tests/apps")]
import native_cli  # noqa: E402
import refsupport as R  # noqa: E402

FILES = {"main.yus": '''import "pages.yus" as pages
import "more.yus" as more
fn user(name) { return name }
let app = web.app()
web.get(app, "/user/:id", user)
web.get(app, "/a/:id", pages.show)
web.post(app, "/c/:id", fn(text) => text)
web.get(app, "/fits/:id", pages.fits)
web.get(app, "/whole/:id", fn(req, word) => word)
web.get(app, "/unused/:id", fn() => "x")
web.get(app, "/unused/:id/more", fn(page = 1) => page)
web.put(app, "/both/:id", fn(id: int, text: str) => text)
more.add(app)
web.run(app, 0)
''', "pages.yus": '''fn show(name) { return name }
fn fits(id, page = 1) { return id }
''', "more.yus": '''import "pages.yus" as pages
fn mine(who) { return who }
fn add(app) {
    web.get(app, "/m/:id", mine)
    web.delete(app, "/n/:id", fn(x, sure = false) => x)
    web.get(app, "/o/:id", pages.show)
}
'''}
MAIN = [("main.yus", 5, "name", "fn(id)"), ("main.yus", 6, "name", "fn(id)"), ("main.yus", 7, "text", "fn(id, text)")]
MORE = [("more.yus", 4, "who", "fn(id)"), ("more.yus", 5, "x", "fn(id, sure)"), ("more.yus", 6, "name", "fn(id)")]
NOTE = re.compile(r"(?:.*/)?(\w+\.yus):(\d+):\d+: note: in the address stands :id, but the function does not ask for it, it asks for (\w+)\. .* (fn\(.*\))$")


class RouteNames(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="routes_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        for name, text in FILES.items():
            (self.dir / name).write_text(text, encoding="utf-8")
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "TMPDIR": str(self.dir), "YUMI_HINTS": "1", "YUMI_LANG": "en"}

    def yumiscript(self, *args, **env):
        return subprocess.run([*native_cli.native(), *args], cwd=self.dir, env={**self.env, **env}, capture_output=True, text=True, timeout=120)

    def notes(self, text):
        found = [NOTE.match(line) for line in text.splitlines() if "in the address stands" in line]
        self.assertNotIn(None, found, text)
        return sorted((m[1], int(m[2]), m[3], m[4]) for m in found)

    def test_check_of_a_file(self):
        self.assertEqual(self.notes(self.yumiscript("check", "main.yus").stderr), MAIN)
        self.assertEqual(self.notes(self.yumiscript("check", "more.yus").stderr), MORE)

    def test_check_of_the_project(self):
        done = self.yumiscript("check")
        self.assertEqual((done.returncode, self.notes(done.stderr)), (0, MAIN + MORE))

    def test_build(self):
        self.assertEqual(self.notes(self.yumiscript("build", "main.yus", "-o", "main").stderr), MAIN + MORE)

    def test_run_and_the_422_in_the_terminal(self):
        p = subprocess.Popen([*native_cli.native(), "run", "main.yus"], cwd=self.dir, env={**self.env, "YUMI_TELL": "1"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        said = []
        reader = threading.Thread(target=lambda: said.extend(p.stderr))
        reader.start()
        try:
            client = R.Client(p.stdout.readline().strip())
            # the same mistake is told once a minute; the text of a visitor cannot make lines of its own
            self.assertEqual([client.get("/user/5").status, client.get("/user/%0A6").status, client.get("/fits/5").status], [422, 422, 200])
            R.wait_until(lambda: any("422 Invalid" in line for line in said), 10)
        finally:
            p.terminate()
            p.wait(20)
            reader.join(20)
            p.stdout.close()
            p.stderr.close()
        self.assertEqual(self.notes("".join(said)), MAIN + MORE)
        told = [json.loads(line)["message"] for line in said if line.startswith("{")]
        self.assertEqual(told, ["GET /user/5: 422 Invalid query: {'name': 'is required'}"])


if __name__ == "__main__":
    unittest.main()

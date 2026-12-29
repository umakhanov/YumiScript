"""Every browser asks a site for /favicon.ico by itself.  A site that has none answers 204 and writes nothing into its log, so that a beginner does not meet an error that nobody made;
a site that has one, as a file or as a route, answers with it.  The native server and the reference.

Run:  cd tests/apps && python3 -m unittest -v test_site_icon"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import appsupport as A
import refsupport as R

SITE = '''let app = web.app()
web.access_log(app)
web.get(app, "/", fn(req) => web.text("home"))
MORE
web.run(app, 0)
'''


class Icon(unittest.TestCase):
    def ask(self, more, files=()):
        """[(status of GET /favicon.ico, body), (HEAD), (POST), (GET /other.ico)] of both servers, and what they wrote into the log"""
        both = []
        for native in (True, False):
            with tempfile.TemporaryDirectory(prefix="icon_") as d:
                d = Path(d)
                (d / "public").mkdir()
                for name in files:
                    (d / "public" / name).write_text("icon")
                (d / "a.yus").write_text(SITE.replace("MORE", more))
                if native:
                    subprocess.run(A.compiler_command(d / "a.yus", d / "a", True), cwd=A.ROOT, check=True, capture_output=True, timeout=300)
                command = [str(d / "a")] if native else [sys.executable, str(A.ROOT / "yumiscript.py"), "run", "a.yus"]
                with open(d / "log", "wb") as log:
                    p = subprocess.Popen(command, cwd=d, stdout=subprocess.PIPE, stderr=log, text=True, env={**os.environ, "YUMI_HELPER_DIR": str(A.helper_dir())})
                try:
                    client = R.Client(p.stdout.readline().strip())
                    answers = [client.request(method, path) for method, path in (("GET", "/favicon.ico"), ("HEAD", "/favicon.ico"), ("POST", "/favicon.ico"), ("GET", "/other.ico"))]
                finally:
                    p.terminate()
                    p.wait(20)
                    p.stdout.close()
                both.append([(answers[0].status, answers[0].text if answers[0].status == 200 else "")] + [a.status for a in answers[1:]] + [(d / "log").read_text().count("/favicon.ico")])
        self.assertEqual(both[0], both[1])
        return both[0]

    def test_a_site_without_an_icon(self):
        for more in ("", 'web.static(app, "/", "public")', 'web.static(app, "/static", "public")'):
            with self.subTest(more):
                got = self.ask(more)
                self.assertEqual(got, [(204, ""), 204, got[2], 404, 1])      # the one line in the log is that of POST
                self.assertGreaterEqual(got[2], 400)

    def test_a_site_with_an_icon(self):
        self.assertEqual(self.ask('web.static(app, "/", "public")', ["favicon.ico"])[0], (200, "icon"))
        self.assertEqual(self.ask('web.get(app, "/favicon.ico", fn(req) => web.text("mine"))')[0], (200, "mine"))

    def test_a_route_that_says_404_itself_is_left_alone(self):
        self.assertEqual(self.ask('web.get(app, "/:name", fn(req) { web.abort(404) })')[0], (404, ""))


if __name__ == "__main__":
    unittest.main()

"""web.keep_sessions: a restart signs nobody out, the file opens no door to who reads it, and only its owner can read or write it.
Run:  cd tests/apps && python3 -m unittest -v test_keep_sessions"""
import http.client
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A

SITE = '''let app = web.app()
web.keep_sessions(app, "s.sqlite")
web.get(app, "/in", fn(req) {
    web.session_set(req, "u", 1)
    return web.text("in")
})
web.get(app, "/out", fn(req) {
    web.session_destroy(req)
    return web.text("out")
})
web.get(app, "/who", fn(req) => web.text(str(web.session_get(req, "u", 0))))
web.run(app, 0)
'''


class KeepSessions(unittest.TestCase):
    def begin(self):
        p = subprocess.Popen([self.dir / "site"], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir())})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.port = int(re.search(r":(\d+)\s*$", p.stdout.readline())[1])
        return p

    def ask(self, path, cookie=""):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET", path, headers={"Cookie": cookie} if cookie else {})
        r = c.getresponse()
        body = r.read().decode()
        c.close()
        return body, (r.headers["Set-Cookie"] or "").split(";")[0]

    def test_a_restart_a_reader_and_a_file_that_was_open_to_all(self):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-sessions-")
        self.addCleanup(held.cleanup)
        self.dir = Path(held.name)
        (self.dir / "site.yus").write_text(SITE)
        done = subprocess.run(A.compiler_command(self.dir / "site.yus", self.dir / "site"), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        (self.dir / "s.sqlite").touch()
        (self.dir / "s.sqlite").chmod(0o666)
        first = self.begin()
        cookie = self.ask("/in")[1]
        self.assertEqual(self.ask("/who", cookie)[0], "1")
        kept = sorted(self.dir.glob("s.sqlite*"))
        self.assertEqual({x.name: oct(x.stat().st_mode & 0o777) for x in kept}, {x.name: "0o600" for x in kept})
        self.assertNotIn(cookie.split("=")[1].encode(), b"".join(x.read_bytes() for x in kept))
        first.terminate()
        first.wait()
        second = self.begin()
        self.assertEqual([self.ask(x, cookie)[0] for x in ("/who", "/out", "/who")], ["1", "out", "0"])
        second.terminate()
        second.wait()
        self.begin()
        self.assertEqual(self.ask("/who", cookie)[0], "0", "who signed out stays out")


if __name__ == "__main__":
    unittest.main()

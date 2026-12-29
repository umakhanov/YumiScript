"""`yumiscript api generate SPEC -o client.yus` (selfhost/cli/openapi.yus): clients from OpenAPI descriptions.

Two descriptions with every supported and unsupported construct (tests/fixtures/openapi: 3.0 and 3.1) are compared with the reviewed programs next to them; every generated program must be
formatted (`yumiscript fmt --check`), pass the analyzer (`yumiscript lint`) and compile.  Two clients are generated from the /openapi.json of running std.web servers -- a small one and the
reference application examples/reference_apps/api -- and used against them.

Run from tests/apps: python3 -m unittest -v test_api_generate"""
import json
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A
import refsupport as R

ROOT = A.ROOT
SPECS = ROOT / "tests" / "fixtures" / "openapi"

TOYS = '''import "toys.yus" as shop
import std.cli as cli
import std.json as json
let c = shop.client(cli.args()[0])
print(json.encode(shop.post_toys(c, {"name": "car", "tags": ["red"]})))
shop.post_toys(c, {"name": "ball"})
print(json.encode(shop.get_toys(c)), len(shop.get_toys(c, tag = "red")), len(shop.get_toys(c, limit = 1)))
print(shop.get_toys_id(c, "1")["name"])
shop.delete_toys_id(c, "1")
for f in [fn() => shop.get_toys_id(c, "1"), fn() => shop.get_toys_id(c, "../x"), fn() => shop.get_toys_id(c, ""), fn() => shop.post_toys(c, {"nam": "x"}), fn() => shop.post_toys(c, {"name": 5})] {
    try { print(f()) } catch e { print(e) }
}
'''
BOOKMARKS = '''import "bookmarks.yus" as service
import std.api as api
import std.cli as cli
let server = cli.args()[0]
let guest = service.client(server)
service.post_users(guest, {"username": "ann", "password": "correct horse battery"})
let token = service.post_tokens(guest, {"username": "ann", "password": "correct horse battery"})["token"]
let c = service.client(server, auth = api.bearer(token))
print(service.get_me(c)["username"])
let made = service.post_bookmarks(c, {"url": "https://example.com/", "title": "Example", "tags": ["demo"]})
service.post_bookmarks(c, {"url": "https://example.org/", "title": "Other"})
print(made["title"], len(service.get_bookmarks(c)["items"]), len(service.get_bookmarks(c, tag = "demo", limit = 10)["items"]))
print(service.patch_bookmarks_id(c, str(made["id"]), {"title": "Better"})["title"])
service.delete_bookmarks_id(c, str(made["id"]))
print(len(service.get_bookmarks(c)["items"]))
try { service.get_bookmarks_id(c, str(made["id"])) } catch e { print(e) }
try { service.get_me(guest) } catch e { print(e) }
'''


class GenerateTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="api_generate_")
        cls.dir = Path(cls.tmp.name)
        cls.build(ROOT / "selfhost/cli/edit.yus", "yumiscript-edit")
        cls.build(ROOT / "selfhost/cli/yumiscript.yus", "yumiscript")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def build(cls, source, name):
        done = subprocess.run(A.compiler_command(source, cls.dir / name), capture_output=True, text=True, cwd=ROOT, timeout=900)
        if done.returncode:
            raise AssertionError("build of %s failed: %s" % (source, done.stdout[-1500:] + done.stderr[-1500:]))
        return cls.dir / name

    def yumiscript(self, *args):
        # through the front, as a user types it
        return subprocess.run([str(self.dir / "yumiscript"), *map(str, args)], capture_output=True, text=True, timeout=120, cwd=self.dir, env={"PATH": "/usr/bin:/bin"})

    def good_program(self, path):
        done = self.yumiscript("fmt", "--check", path)
        self.assertEqual((done.returncode, done.stdout + done.stderr), (0, ""))
        done = self.yumiscript("lint", path)
        self.assertEqual((done.returncode, done.stdout + done.stderr), (0, ""))
        use = path.with_name("use_" + path.name)
        use.write_text('import "%s" as x\nprint(x.client(server = "http://127.0.0.1:1"))\n' % path.name)
        done = subprocess.run([str(self.build(use, "use"))], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (0, "<Client>\n"), done.stderr)

    def fixture(self, name, functions, notes):
        out = self.dir / (name + ".yus")
        done = self.yumiscript("api", "generate", SPECS / (name + ".json"), "-o", out)
        self.assertEqual((done.returncode, done.stdout), (0, "%s: %d functions, %d notes\n" % (out, functions, notes)), done.stderr)
        self.assertEqual(out.read_text(encoding="utf-8"), (SPECS / (name + ".yus")).read_text(encoding="utf-8"))
        told = [line[len("yumiscript api: "):] for line in done.stderr.splitlines()]
        self.assertEqual(len(told), notes)
        for note in told:
            self.assertIn("//   * " + note, out.read_text(encoding="utf-8"))
        self.good_program(out)

    def test_openapi_30(self):
        self.fixture("pets30", 6, 5)

    def test_openapi_31(self):
        self.fixture("notes31", 9, 6)

    def test_usage_and_refusals(self):
        files = {"a.yaml": "openapi: 3.0.0\n", "old.json": '{"swagger": "2.0"}', "new.json": '{"openapi": "3.2.0"}', "bad.json": "{", "empty.json": '{"openapi": "3.0.0", "paths": {}}'}
        for name, text in files.items():
            (self.dir / name).write_text(text)
        for args, code, words in ((("generate", "a.yaml"), 1, "YAML is not supported"), (("generate", "old.json"), 1, "Swagger 2.0"), (("generate", "new.json"), 1, 'this says "3.2.0"'),
                                  (("generate", "bad.json"), 1, "not valid JSON"), (("generate", "empty.json"), 1, "no operation"), (("generate", "none.json"), 1, "No such file"),
                                  (("generate", "http://127.0.0.1:1/x"), 1, "std.http.request"), ((), 2, "usage: yumiscript api generate"), (("make", "x"), 2, "the action is `generate`"),
                                  (("generate", "a", "b"), 2, "one description"), (("generate", "--x", "a"), 2, "unknown option"), (("generate", "-o"), 2, "-o needs")):
            with self.subTest(args=args):
                done = self.yumiscript("api", *args)
                self.assertEqual((done.returncode, done.stdout), (code, ""), done.stderr)
                self.assertIn(words, done.stderr)
        done = self.yumiscript("api", "generate", SPECS / "pets30.json", "-o", "strict.yus", "--strict")
        self.assertEqual(done.returncode, 1)
        self.assertIn("5 parts of the description cannot be expressed", done.stderr)
        self.assertFalse((self.dir / "strict.yus").exists())
        self.assertIn("usage: yumiscript api generate", self.yumiscript("api", "--help").stdout)

    def use(self, name, base, program, notes=0):
        """generate from the running server, check the program, run `program` with it"""
        out = self.dir / (name + ".yus")
        done = self.yumiscript("api", "generate", base + "/openapi.json", "-o", out)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(done.stderr.splitlines()), notes, done.stderr)
        self.good_program(out)
        source = self.dir / (name + "_program.yus")
        source.write_text(program)
        done = subprocess.run([str(self.build(source, name + "_program")), base], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        text = re.sub(r"[^\s]*\.yus:\d+:\d+: ", "", done.stdout)
        return re.sub(r"\{\"error\": .*\"status\": (\d+), \"message\": \"([^\"]*)\".*", r"ERROR \1 \2", text).splitlines()

    def test_a_std_web_server(self):
        log = open(self.dir / "server.log", "wb")
        proc = subprocess.Popen([str(self.build(ROOT / "tests/apps/yus/openapi_server.yus", "server"))], stdout=log, stderr=log)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), log.close()))
        base = None
        while base is None:
            found = re.search(rb"http://127\.0\.0\.1:\d+", (self.dir / "server.log").read_bytes())
            base = found.group(0).decode() if found else time.sleep(0.02)
        self.assertEqual(self.use("toys", base, TOYS), [
            '{"id":1,"name":"car","tags":["red"]}', '[{"id":1,"name":"car","tags":["red"]},{"id":2,"name":"ball","tags":[]}] 1 1', "car",
            'std.api: HTTP 404 on GET /v1/toys/1: ' + self.error_text(404, "no toy 1"), 'std.api: HTTP 404 on GET /v1/toys/..%2Fx: ' + self.error_text(404, "no toy ../x"),
            "std.api.segment: a part of the path is empty or only dots", "std.api.check: $.name: missing", "std.api.check: $.name: expected str, got int"])

    @staticmethod
    def error_text(status, words):
        return "ERROR %d %s" % (status, words)

    def test_the_reference_application(self):
        app = R.App("api", env={"RATE_LIMIT": "1000000", "AUTH_LIMIT": "1000000"})
        self.addCleanup(app.close)
        got = self.use("bookmarks", app.base, BOOKMARKS)
        self.assertEqual(got[:4], ["ann", "Example 2 1", "Better", "1"])
        self.assertTrue(got[4].startswith("std.api: HTTP 404 on GET /v1/bookmarks/1: "), got[4])
        self.assertTrue(got[5].startswith("std.api: HTTP 401 on GET /v1/me: "), got[5])


if __name__ == "__main__":
    unittest.main()

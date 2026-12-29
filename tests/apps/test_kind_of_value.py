"""What a visitor sends as JSON may be a list, a map, a number or null where a text is expected.  Its kind must not change what the program does: never a condition of the database (SEC-54),
never an answer of the server and never a part of the page (SEC-55).
Run:  cd tests/apps && python3 -m unittest -v test_kind_of_value"""
import http.client
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A

SITE = '''let db = database.open("k.sqlite")
database.model(db, "users", {"name": "text", "code": "text", "age": "int?"})
database.insert(db, "users", {"name": "Ann", "code": "secret", "age": 40})
database.insert(db, "users", {"name": "Bob", "code": "word", "age": 20})
database.insert(db, "users", {"name": "Eve", "code": "", "age": null})
let app = web.app()
fn names(where) => database.find(db, "users", where, "name").map(fn(one) => one["name"])
web.post(app, "/get", fn(req) => web.json({"found": database.get(db, "users", {"code": req["body"]["x"]})}))
web.post(app, "/find", fn(req) => web.json(names({"code": req["body"]["x"]})))
web.post(app, "/count", fn(req) => web.json(database.count(db, "users", {"code": req["body"]["x"]})))
web.post(app, "/update", fn(req) => web.json(database.update(db, "users", {"age": 1}, {"code": req["body"]["x"]})))
web.post(app, "/delete", fn(req) => web.json(database.delete(db, "users", {"code": req["body"]["x"]})))
web.post(app, "/more", fn(req) => web.json(names({"age": database.more(req["body"]["x"])})))
web.post(app, "/any", fn(req) => web.json(names({"code": database.any_of(req["body"]["x"])})))
web.get(app, "/words", fn() => web.json([names({"age": database.more(20)}), names({"age": database.at_least(20)}), names({"age": database.less(40)}), names({"age": database.at_most(40)}), names({"code": database.is_not("word")}),
    names({"age": database.is_not(null)}), names({"age": null}), names({"name": database.any_of(["Ann", "Eve"])}), names({"name": database.none_of(["Ann", "Eve"])}), names({"name": database.like("%n%")})]))
web.post(app, "/back", fn(req) => req["body"])
web.post(app, "/note", fn(req) => req["body"]["x"])
web.post(app, "/cell", fn(req) => web.page(ui.html("t", ui.table(["a"], [[req["body"]["x"]]]))))
web.post(app, "/child", fn(req) => web.page(ui.html("t", ui.column([req["body"]["x"]]))))
web.run(app, 0)
'''.replace("fn names(where) => ", "fn names(where) { return ").replace('one["name"])\nweb.post(app, "/get"', 'one["name"]) }\nweb.post(app, "/get"')


class KindOfValue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-kind-")
        cls.addClassCleanup(held.cleanup)
        folder = Path(held.name)
        (folder / "s.yus").write_text(SITE)
        done = subprocess.run(A.compiler_command(folder / "s.yus", folder / "s"), capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.log = open(folder / "log", "w+")
        cls.addClassCleanup(cls.log.close)
        p = subprocess.Popen([folder / "s"], cwd=folder, stdout=subprocess.PIPE, stderr=cls.log, text=True, env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir())})
        cls.addClassCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        cls.port = int(re.search(r":(\d+)\s*$", p.stdout.readline())[1])

    def ask(self, path, value=None, whole=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET" if path == "/words" else "POST", path, None if path == "/words" else json.dumps(value if whole else {"x": value}), {"Content-Type": "application/json"})
        r = c.getresponse()
        body = r.read().decode()
        c.close()
        return r.status, r.headers, body

    def test_no_condition_comes_out_of_json(self):
        for path in ("/get", "/find", "/count", "/update", "/delete", "/more"):
            for value in (["!=", ""], ["<>", "x"], [">", ""], ["like", "%"], ["LIKE", "%"], ["in", ["secret"]], ["not in", ["x"]], ["is not", None], [], ["secret"], [1, 2], {}, {"sign": "<>", "value": ""}, {"!=": ""}):
                with self.subTest(path, value=value): self.assertEqual(self.ask(path, value)[0], 500)
        self.assertEqual([self.ask("/any", x)[0] for x in ("secret", [["!=", ""]], [{"a": 1}], [], {"0": "secret"})], [500] * 5)
        self.assertEqual(self.ask("/find", "secret")[2], '["Ann"]')
        self.assertEqual(self.ask("/count", "")[2], "1", "nobody was changed or deleted")
        self.log.seek(0)
        self.assertIn("the condition of code is a list, expected one value, or database.is_not", self.log.read())

    def test_the_conditions(self):
        self.assertEqual(json.loads(self.ask("/words")[2]), [["Ann"], ["Ann", "Bob"], ["Bob"], ["Ann", "Bob"], ["Ann", "Eve"], ["Ann", "Bob"], ["Eve"], ["Ann", "Eve"], ["Bob"], ["Ann"]])

    def test_a_map_is_no_answer(self):
        for mark in (True, {}, "", None):
            answer = {"web_response": mark, "body": "<script>a()</script>", "media": "text/html", "status": 200, "headers": [["Set-Cookie", "a=b"], ["X-Evil", "1"]]}
            for path, whole in (("/back", True), ("/note", False)):
                status, headers, body = self.ask(path, answer, whole)
                self.assertEqual((status, headers["X-Evil"], headers["Set-Cookie"], headers["Content-Type"].split(";")[0], json.loads(body)), (200, None, None, "application/json", answer))

    def test_a_map_is_no_part_of_the_page(self):
        script = {"k": "el", "p": {"tag": "script", "a": {"src": "https://evil.example/x.js"}, "text": "a()"}, "c": [], "on": {}}
        picture = {"k": "picture", "p": {"address": "https://evil.example/x.png", "label": "x"}, "c": [], "on": {}}
        for part in (script, picture, {**script, "own": True}, {**picture, "own": {}}):
            for path in ("/cell", "/child"):
                body = self.ask(path, part)[2]
                self.assertNotIn("<script src", body)
                self.assertNotIn("<img", body)


if __name__ == "__main__":
    unittest.main()

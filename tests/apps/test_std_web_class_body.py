"""A class as the body of a request (docs/yep/YEP-0026-classes.md): the attack "send a field that the visitor must not set", and what a mistake answers.  Red until classes can be read from JSON.

Run: python3 -m unittest discover -s tests/apps -p test_std_web_class_body.py -v"""
import http.client
import json
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path

import appsupport as A

PROGRAM = '''import std.web as web
enum Color { red, green }
class Pinned(name: str, _pin) {}
interface Shape { fn area() }
class Holder(inner: list[Pinned]) {}
class NewBook(title: str, pages: int = 1, color: Color = Color.red, tags: list[str] = []) {}
class User(name: str, _rank = "guest") {
    var admin = false
    let level = if admin { 9 } else { 1 }
    var _seen = 0
    fn rank() { return self._rank }
}
let app = web.app()
class Author(name: str, born: int?) { var approved = false }
class Shelf(title: str, authors: list[Author], best: Author? = null, marks: map[str, Color] = {}, rate: float = 0.5) {}
class Api(seen) {
    fn create(user: User) {
        self.seen.add(user.name)
        return {"admin": user.admin, "level": user.level, "rank": user.rank()}
    }
}
let api = Api([])
web.post(app, "/method", api.create)
web.post(app, "/shelves", fn(shelf: Shelf) => {"shelf": shelf, "approved": shelf.authors.map(fn(a) => a.approved)})
web.post(app, "/maybe", fn(book: NewBook?) => if book == null { "nothing" } else { book.title })
web.post(app, "/books", fn(book: NewBook) => book)
web.put(app, "/books/:id", fn(id: int, req, book: NewBook) => {"id": id, "path": req["path"], "book": book})
web.post(app, "/users", fn(user: User) => {"admin": user.admin, "level": user.level, "rank": user.rank()})
for bad in [fn(a: NewBook, b: NewBook) => 1, fn(book: NewBook, more: int) => 1, fn(books: list[NewBook]) => 1, fn(c: Color) => 1, fn(x: Pinned) => 1, fn(x: Shape) => 1, fn(x: Holder) => 1, fn(x: NewBook | int) => 1] { try { web.post(app, "/bad", bad) ; print("accepted") } catch e { print(e.message) } }
try { web.get(app, "/bad", fn(book: NewBook) => 1) ; print("accepted") } catch e { print(e.message) }
web.openapi(app, "Books")
web.serve(app, 0)
'''


class ClassBody(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="web_class_body_"))
        (cls.dir / "app.yus").write_text(PROGRAM, encoding="utf-8")
        done = subprocess.run(A.compiler_command(cls.dir / "app.yus", cls.dir / "app"), capture_output=True, text=True, cwd=A.ROOT, timeout=900)
        assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]
        cls.log = open(cls.dir / "log", "w+")
        cls.server = subprocess.Popen([str(cls.dir / "app")], stdout=subprocess.PIPE, stderr=cls.log, text=True)
        cls.refused = [cls.server.stdout.readline().strip() for _ in range(9)]
        cls.port = int(cls.server.stdout.readline().strip().rstrip("/").rsplit(":", 1)[1])

    @classmethod
    def tearDownClass(cls):
        cls.server.kill()
        cls.server.wait()
        cls.server.stdout.close()
        cls.log.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def ask(self, method, path, body, form=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request(method, path, urllib.parse.urlencode(body) if form else body if isinstance(body, str) else json.dumps(body), {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded" if form else "application/json"})
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, data

    def test_a_right_body(self):
        status, data = self.ask("POST", "/books", {"title": "Dune", "color": "green"})
        self.assertEqual((status, json.loads(data)), (200, {"title": "Dune", "pages": 1, "color": "green", "tags": []}))
        status, data = self.ask("PUT", "/books/7", {"title": "Dune", "tags": ["a"], "pages": 3})
        self.assertEqual((status, json.loads(data)), (200, {"id": 7, "path": "/books/7", "book": {"title": "Dune", "pages": 3, "color": "red", "tags": ["a"]}}))
        status, data = self.ask("POST", "/books", {"title": "Dune", "pages": "3"}, form=True)
        self.assertEqual((status, json.loads(data)["pages"]), (200, 3), "texts of a form are converted, as for single parameters")

    def test_a_visitor_makes_himself_an_administrator(self):
        self.assertEqual(json.loads(self.ask("POST", "/users", {"name": "eve"})[1]), {"admin": False, "level": 1, "rank": "guest"})
        self.assertEqual(json.loads(self.ask("POST", "/method", {"name": "eve"})[1]), {"admin": False, "level": 1, "rank": "guest"})
        for more in ({"admin": True}, {"level": 9}, {"_rank": "boss"}, {"_seen": 5}, {"admin": False}, {"adnim": 1}):
            for form, path in ((False, "/users"), (True, "/users"), (False, "/method"), (True, "/method")):
                status, data = self.ask("POST", path, {"name": "eve", **more}, form)
                self.assertEqual(status, 422, (more, form, data))
                self.assertIn(next(iter(more)), data)

    def test_a_wrong_body_names_the_field_and_never_its_value(self):
        for body, field in (({}, "title"), ({"title": 77012}, "title"), ({"title": "a", "pages": "hidden-77012"}, "pages"), ({"title": "a", "pages": None}, "pages"), ({"title": "a", "color": "hidden-77012"}, "color"), ({"title": "a", "tags": ["x", 77012]}, "tags[1]"),
                            ({"title": "a", "titel": "hidden-77012"}, "titel"), ([], "NewBook"), ("[1", None)):
            status, data = self.ask("POST", "/books", body)
            self.assertEqual(status, 400 if field is None else 422, (body, data))
            self.assertIn(field or "", data)
            self.assertNotIn("77012", data)
            self.assertNotIn("extra = true", data, "the switch is for the program, not for the visitor")
        self.log.flush()
        self.assertNotIn("77012", (self.dir / "log").read_text())

    def test_classes_inside(self):
        ann = {"name": "Ann", "born": 1950}
        body = {"title": "a", "authors": [ann, {"name": "Bob"}], "best": ann, "marks": {"x": "green"}, "rate": 2}
        status, data = self.ask("POST", "/shelves", body)
        self.assertEqual((status, json.loads(data)), (200, {"shelf": {"title": "a", "authors": [{**ann, "approved": False}, {"name": "Bob", "born": None, "approved": False}], "best": {**ann, "approved": False}, "marks": {"x": "green"}, "rate": 2.0}, "approved": [False, False]}))
        for change, field in (({"authors": [ann, {**ann, "approved": True}]}, "authors[1].approved"), ({"best": {**ann, "approved": True}}, "best.approved"), ({"authors": [{"born": 1}]}, "authors[0].name"),
                              ({"authors": [{"name": "Ann", "born": "77012"}]}, "authors[0].born"), ({"marks": {"x": "77012"}}, "marks.x"), ({"authors": ann}, "authors"), ({"best": [77012]}, "best"), ({"rate": "77012"}, "rate")):
            status, data = self.ask("POST", "/shelves", {**body, **change})
            self.assertEqual(status, 422, (change, data))
            self.assertIn('"%s"' % field, data)
            self.assertNotIn("77012", data)

    def test_a_form(self):
        for body, status, there in (({"title": "a", "tags": "x"}, 200, "x"), ({"title": "a", "pages": "77012x"}, 422, "pages"), ("title=a&title=b", 422, "title"), ("title=a&tags=x&tags=y&color=green", 200, "green")):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            c.request("POST", "/books", body if isinstance(body, str) else urllib.parse.urlencode(body), {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"})
            r = c.getresponse()
            data = r.read().decode()
            c.close()
            self.assertEqual(r.status, status, (body, data))
            self.assertIn(there, data)
            self.assertNotIn("77012", data)

    def test_no_body_and_the_limit(self):
        self.assertEqual(self.ask("POST", "/maybe", ""), (200, "nothing"))
        self.assertEqual(self.ask("POST", "/maybe", {"title": "a"}), (200, "a"))
        self.assertEqual(self.ask("POST", "/books", "")[0], 422)
        self.assertEqual(self.ask("POST", "/books", {"title": "x" * 3000000})[0], 413)
        status, data = self.ask("POST", "/books", {"title": "a", "k" * 5000: 1})
        self.assertEqual(status, 422)
        self.assertLess(len(data), 1000, "a name that the visitor sent is not repeated in full")

    def test_the_description_has_the_class(self):
        spec = json.loads(self.ask("GET", "/openapi.json", "")[1])
        def body(path):
            return spec["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(body("/books"), {"$ref": "#/components/schemas/NewBook"})
        self.assertEqual(spec["components"]["schemas"], {
            "NewBook": {"type": "object", "additionalProperties": False, "required": ["title"],
                        "properties": {"title": {"type": "string"}, "pages": {"type": "integer"}, "color": {"type": "string", "enum": ["red", "green"]}, "tags": {"type": "array", "items": {"type": "string"}}}},
            "User": {"type": "object", "additionalProperties": False, "required": ["name"], "properties": {"name": {"type": "string"}}},
            "Shelf": {"type": "object", "additionalProperties": False, "required": ["title", "authors"], "properties": {
                "title": {"type": "string"}, "authors": {"type": "array", "items": {"$ref": "#/components/schemas/Author"}}, "best": {"allOf": [{"$ref": "#/components/schemas/Author"}], "nullable": True},
                "marks": {"type": "object", "additionalProperties": {"type": "string", "enum": ["red", "green"]}}, "rate": {"type": "number"}}},
            "Author": {"type": "object", "additionalProperties": False, "required": ["name"], "properties": {"name": {"type": "string"}, "born": {"type": "integer", "nullable": True}}}})
        self.assertIn("422", spec["paths"]["/books"]["post"]["responses"])
        text = json.dumps(spec)
        for hidden in ("admin", "level", "_rank", "approved", "_seen"):
            self.assertNotIn(hidden, text)
        page = self.ask("GET", "/docs", "")[1]
        self.assertIn("pages", page)

    def test_routes_that_cannot_work_are_refused_at_once(self):
        self.assertNotIn("accepted", self.refused)
        for text in self.refused:
            self.assertRegex(text, "NewBook|body|Color|Shape")
        self.assertIn("Pinned has the private field _pin", self.refused[4])
        self.assertIn("the field inner of Holder: Pinned", self.refused[6])


if __name__ == "__main__":
    unittest.main()

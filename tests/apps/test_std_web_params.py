"""web.get / post / put / patch / delete: the parameters of the handler are the parameters of the request (native programs).

Run: python3 -m unittest discover -s tests/apps -p test_std_web_params.py -v"""
import http.client
import json
import os
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path

import appsupport as A

PROGRAM = '''import std.web as web
import std.system as system
let app = web.app()
web.get(app, "/plain", fn() => "<b>&")
web.get(app, "/books/:id", fn(id: int, word) => {"id": id, "word": word})
web.get(app, "/list", fn(author: str = "nobody", limit: int = 10, half: float = limit / 2, loud: bool = false) => [author, limit, half, loud])
web.get(app, "/maybe", fn(a: int?, b: str? = "b") => [a, b])
web.get(app, "/req", fn(req, n: int = 1) => {"path": req["path"], "n": n, "keys": req["valid"]})
web.get(app, "/none", fn() => null)
var toys = {1: {"id": 1, "title": "car", "price": 5}}
web.patch(app, "/toys/:id", fn(req, id: int, title: str = "", price: int = 0) {
    toys[id] += req["valid"]["body"]
    return toys[id]
})
web.get(app, "/page", fn() => web.html("<b>hi</b>", 203))
web.get(app, "/raw/:name", fn(name) => name)
web.get(app, "/kept", fn(a = 1, b = 2) {
    let both = [a, b]
    return web.json(both)
})
web.post(app, "/books", fn(title: str, count: int = 1, tags: list[str] = [], more = null) => web.json([title, count, tags, more], 201))
web.post(app, "/real", fn(x: float) => str(x))
web.get(app, "/found/:id", fn(id: int) => web.found({1: "one", 2: 0, 3: false, 4: []}.get(id), "no such thing"))
web.get(app, "/lost", fn() => web.found(null))
web.put(app, "/books/:id", fn(id: int, title: str) => [id, title])
web.patch(app, "/books/:id", fn(id: int, title: str = "same") => [id, title])
web.delete(app, "/books/:id", fn(id: int, sure: bool = false) => [id, sure])
web.post(app, "/eight", fn(a, b = a + 1, c = b + 1, d = c + 1, e = d + 1, f = e + 1, g = f + 1, h = g + 1) => [a, b, c, d, e, f, g, h])
let part = web.group(app, "/shop/:shop")
web.get(part, "/item", fn(shop: int, n: int = shop * 2) => [shop, n])
web.route(app, "GET", "/old/:id", fn(req) => web.text(req["params"]["id"]))
var things = {7: {"name": "seven", "price": 1}, 8: {"name": "eight"}}
let words = {"it's": 1, "дом": 2, "a\\\\b": 3, "7": 4}
let prices = {"seven": 1}
fn deep(id) { return things[id]["name"] }
web.get(app, "/things/:id", fn(id: int) => things[id])
web.get(app, "/deep/:id", fn(id: int) => deep(id))
web.put(app, "/things/:id", fn(id: int, name: str) { things[id]["name"] = name })
web.delete(app, "/things/:id", fn(id: int) { things.remove(id) })
web.get(app, "/words/:word", fn(word) => words[word])
web.get(app, "/both/:a/:b", fn(a: int, b) => [things[a]["name"], words[b]])
web.get(app, "/half/:x", fn(x: float) => {1.5: "half"}[x])
web.get(app, "/price/:id", fn(id: int) => prices[things[id]["name"]])
web.get(app, "/asked", fn(id: int) => things[id])
web.post(app, "/given", fn(id: int) => things[id])
web.get(app, "/place/:n", fn(n: int) => [1, 2][n])
web.get(app, "/thrown/:n", fn(n: int) { throw str(n) })
web.get(app, "/caught/:id", fn(id: int) { try { return things[id] } catch e { return "none" } })
web.route(app, "GET", "/routed/:id", fn(req) => things[int(req["params"]["id"])])
web.openapi(app)
for bad in [fn(a, b, c, d, e, f, g, h, i) => 1, fn(a: set[int]) => 1, "text"] {
    try {
        web.get(app, "/bad", bad)
        print("accepted")
    } catch e { print(e) }
}
web.serve(app, 0)
'''


class Params(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="std_web_params_")
        folder = Path(cls.tmp.name)
        (folder / "app.yus").write_text(PROGRAM, encoding="utf-8")
        done = subprocess.run(A.compiler_command(folder / "app.yus", folder / "app"), capture_output=True, text=True, cwd=A.ROOT, timeout=900)
        assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def start(self, **env):
        server = subprocess.Popen([str(Path(self.tmp.name) / "app")], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={"PATH": os.environ["PATH"], **env})
        self.addCleanup(lambda: (server.kill(), server.wait(), server.stdout.close()))
        self.refused = [server.stdout.readline().strip() for _ in range(3)]
        self.port = int(server.stdout.readline().strip().rstrip("/").rsplit(":", 1)[1])

    def ask(self, method, path, body=None, form=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Accept": "application/json"}
        if body is not None:
            body, headers = json.dumps(body), {**headers, "Content-Type": "application/json"}
        if form is not None:
            body, headers = form, {**headers, "Content-Type": "application/x-www-form-urlencoded"}
        c.request(method, path, body, headers)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        kind = r.headers.get("Content-Type", "").split(";")[0]
        return r.status, json.loads(data) if kind == "application/json" and data else data, kind

    def everything(self):
        ok = lambda *a, **k: (lambda r: (self.assertIn(r[0], (200, 201), r), r[1])[1])(self.ask(*a, **k))
        self.assertEqual(self.ask("GET", "/plain"), (200, "<b>&", "text/plain"))
        self.assertEqual(self.ask("GET", "/none")[:2], (204, ""))
        self.assertEqual(self.ask("GET", "/page"), (203, "<b>hi</b>", "text/html"))
        self.assertEqual(ok("GET", "/books/7?word=x"), {"id": 7, "word": "x"})
        self.assertEqual(ok("GET", "/raw/7"), "7")
        self.assertEqual(ok("GET", "/old/7"), "7")
        # every set of missing parameters; a default value is worked out in the handler, from the parameters before it
        for author in ("", "author=Ann"):
            for limit in ("", "limit=4"):
                for half in ("", "half=1.5"):
                    for loud in ("", "loud=true"):
                        n = 4 if limit else 10
                        self.assertEqual(ok("GET", "/list?" + "&".join(x for x in (author, limit, half, loud) if x)), ["Ann" if author else "nobody", n, 1.5 if half else n / 2, bool(loud)])
        self.assertEqual([ok("GET", "/maybe" + q) for q in ("", "?a=1", "?b=x", "?a=1&b=x")], [[None, "b"], [1, "b"], [None, "x"], [1, "x"]])
        self.assertEqual([ok("GET", "/kept" + q) for q in ("", "?b=x")], [[1, 2], [1, "x"]])
        self.assertEqual(ok("GET", "/req"), {"path": "/req", "n": 1, "keys": {"query": {}}})
        self.assertEqual(ok("GET", "/req?n=5"), {"path": "/req", "n": 5, "keys": {"query": {"n": 5}}})
        self.assertEqual(ok("POST", "/books", {"title": "Dune"}), ["Dune", 1, [], None])
        self.assertEqual(ok("POST", "/books", {"title": "Dune", "tags": ["a"], "more": {"x": 1}}), ["Dune", 1, ["a"], {"x": 1}])
        self.assertEqual(ok("POST", "/books", form="title=Dune&count=3"), ["Dune", 3, [], None])
        self.assertEqual([ok("POST", "/real", {"x": 2}), ok("POST", "/real", form="x=2")], ["2.0", "2.0"])
        self.assertEqual(ok("PUT", "/books/3", {"title": "T"}), [3, "T"])
        self.assertEqual(ok("PATCH", "/books/3", {}), [3, "same"])
        self.assertEqual([ok("DELETE", "/books/3"), ok("DELETE", "/books/3?sure=yes")], [[3, False], [3, True]])
        self.assertEqual(ok("POST", "/eight", {"a": 1}), [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(ok("POST", "/eight", {"a": 1, "d": 10, "g": 0}), [1, 2, 3, 10, 11, 12, 0, 1])
        self.assertEqual([ok("GET", "/shop/4/item"), ok("GET", "/shop/4/item?n=1")], [[4, 8], [4, 1]])

    def test_requests(self):
        self.start()
        self.everything()
        self.assertEqual([len(x) > 10 and x != "accepted" for x in self.refused], [True] * 3, self.refused)
        self.assertIn("at most 8 parameters", self.refused[0])
        self.assertIn("the parameter a has the type set[int]", self.refused[1])

    def test_the_same_with_the_collector_at_every_third_allocation(self):
        self.start(YUMI_GC_STRESS="3", YUMI_HEAP_CHECK="1")
        self.everything()

    def test_the_word_for_a_missing_argument_stays_in_the_call(self):
        """std._fn.missing() is written only as the answer of _arg, the function whose calls are the arguments of the handler"""
        uses = [(p.name, line.strip()) for p in (A.ROOT / "selfhost" / "std").glob("*.yus") for line in p.read_text(encoding="utf-8").splitlines() if "fns.missing()" in line and not line.startswith("//")]
        self.assertEqual(uses, [("web.yus", 'if req["body"] == null and row[2] { return fns.missing() }'), ("web.yus", "if row[2] { return fns.missing() }")])
        calls = [line for line in (A.ROOT / "selfhost/std/web.yus").read_text(encoding="utf-8").splitlines() if "_arg(p" in line]
        self.assertTrue(all("=> f(_arg(p, r, 0)" in line for line in calls if not line.startswith("fn _arg")), calls)

    def test_what_is_wrong_names_the_parameter(self):
        self.start()
        for method, path, body, name in (("GET", "/list?limit=x", None, "limit"), ("GET", "/list?limit=1&limit=2", None, "limit"), ("GET", "/list?half=nan", None, "half"), ("GET", "/list?loud=maybe", None, "loud"), ("GET", "/books/1", None, "word"), ("POST", "/books", {}, "title"),
                                         ("POST", "/books", {"title": 5}, "title"), ("POST", "/books", {"title": "x", "count": "3"}, "count"), ("POST", "/books", {"title": "x", "count": 1.5}, "count"), ("POST", "/books", {"title": "x", "tags": "a"}, "tags"), ("POST", "/books", {"title": "x", "tags": [1]}, "tags"), ("PUT", "/books/1", {"title": None}, "title")):
            status, answer, _ = self.ask(method, path, body)
            self.assertEqual(status, 422, (path, body, answer))
            self.assertIn(name, json.dumps(answer), (path, body))
        self.assertEqual(self.ask("GET", "/books/x?word=1")[0], 404, "an address that does not fit is an address that is not there")
        self.assertEqual(self.ask("POST", "/list")[0], 405)

    def test_found_or_404(self):
        self.start()
        self.assertEqual([self.ask("GET", "/found/%d" % n)[:2] for n in (1, 2, 3, 4)], [(200, "one"), (200, 0), (200, False), (200, [])])
        status, answer, _ = self.ask("GET", "/found/9")
        self.assertEqual((status, "no such thing" in json.dumps(answer)), (404, True), answer)
        self.assertEqual(self.ask("GET", "/lost")[0], 404)

    def test_only_what_was_sent_and_is_named_changes(self):
        """`toys[id] += req["valid"]["body"]`: the fields that came, checked; nobody can send a field that the handler does not name"""
        self.start(YUMI_LANG="en")
        change = lambda body, id=1: self.ask("PATCH", "/toys/%s" % id, body)[:2]
        self.assertEqual(change({"title": "bus"}), (200, {"id": 1, "title": "bus", "price": 5}))
        self.assertEqual(change({"price": 0}), (200, {"id": 1, "title": "bus", "price": 0}))
        self.assertEqual(change({}), (200, {"id": 1, "title": "bus", "price": 0}))
        self.assertEqual(change({"id": 7, "admin": True}), (200, {"id": 1, "title": "bus", "price": 0}), "what the handler does not name is not there")
        self.assertEqual(change({"title": None}), (200, {"id": 1, "title": "bus", "price": 0}), "null counts as not sent")
        for wrong in ({"price": "3"}, {"price": 2.5}, ["title"]):
            with self.subTest(wrong):
                self.assertIn(change(wrong)[0], (400, 422))
        self.assertEqual(change({"title": "x"}, 9)[0], 404)
        self.assertEqual(self.ask("PATCH", "/toys/1", form="price=8")[:2], (200, {"id": 1, "title": "bus", "price": 8}))

    def test_what_the_address_names_and_the_map_does_not_have_is_404(self):
        """YEP-0022: a missing key is an answer 404 when it is the value of a part of the path, and only then"""
        self.start(YUMI_LANG="en")
        asked = lambda *paths: [self.ask("GET", urllib.parse.quote(p))[0] for p in paths]
        self.assertEqual(self.ask("GET", "/things/7")[1]["name"], "seven")
        self.assertEqual(asked("/things/9", "/things/-1", "/deep/9", "/half/2.5", "/both/9/7", "/both/7/x"), [404] * 6)
        self.assertEqual(asked("/words/it's", "/words/дом", "/words/a\\b", "/words/7"), [200] * 4)
        self.assertEqual(asked("/words/it'", "/words/сад", "/words/a\\\\b", "/words/8", '/words/"', "/words/a\nb", "/words/\u007f", "/words/\u200b"), [404] * 8)
        self.assertEqual([self.ask("PUT", "/things/8", {"name": "acht"})[0], self.ask("GET", "/things/8")[1]["name"], self.ask("PUT", "/things/9", {"name": "x"})[0]], [204, "acht", 404])
        # mistakes of the program stay mistakes: another key, a key of the query or of the body, a place in a list, a text of its own, web.route
        self.assertEqual(asked("/price/8", "/asked", "/place/9", "/thrown/9", "/routed/9"), [500, 422, 500, 500, 500])
        self.assertEqual([self.ask("GET", "/asked?id=9")[0], self.ask("POST", "/given", {"id": 9})[0]], [500, 500])
        self.assertEqual(self.ask("GET", "/caught/9")[:2], (200, "none"))
        self.assertEqual([self.ask("DELETE", "/things/7")[0] for _ in range(2)], [204, 404])
        status, answer, _ = self.ask("GET", "/things/9")
        self.assertNotIn(".yus", json.dumps(answer))

    def test_the_description_knows_them(self):
        self.start()
        paths = self.ask("GET", "/openapi.json")[1]["paths"]
        listed = {p["name"]: (p["in"], p["schema"]["type"], p.get("required", False)) for p in paths["/list"]["get"]["parameters"]}
        self.assertEqual(listed, {"author": ("query", "string", False), "limit": ("query", "integer", False), "half": ("query", "number", False), "loud": ("query", "boolean", False)})
        body = paths["/books"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual((sorted(body["properties"]), body["required"]), (["count", "more", "tags", "title"], ["title"]))


if __name__ == "__main__":
    unittest.main()

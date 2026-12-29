"""The three REST programs: the same steps and the same answers for the program of 0.9.0 (app.yus), the shortest one of 0.8.0 (app_080.yus) and the Python one (app.py), and their size.

    PYTHON -m unittest -v benchmarks/rest/test_rest.py      (PYTHON: with benchmarks/pairs/requirements.txt)
    PYTHON benchmarks/rest/test_rest.py --table             the numbers of README.md, counted by the rules of benchmarks/pairs/measure.py

books is the pair 12_rest_api, the program on which the form was designed.  todos (the public task of todobackend.com) and links were written after the form was fixed."""
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pairs"))
import measure
import test_pairs as pairs

FORMS = ("app.yus", "app_080.yus", "app.py")


def setUpModule():
    pairs.setUpModule()


class Rest(unittest.TestCase):
    maxDiff = None

    def all_forms(self, name, steps):
        seen = []
        for form in FORMS:
            with self.subTest(form=form):
                source = HERE / name / form
                command = [str(pairs.build(source))] if form.endswith(".yus") else [sys.executable, str(HERE.parent / "pairs/harness/local.py"), str(source)]
                port = pairs.free_port()
                with tempfile.TemporaryFile("w+") as log:
                    server = subprocess.Popen(command, stdout=log, stderr=log, env={"PATH": "/usr/bin:/bin", "YUMI_PORT": str(port), "PAIRS_PORT": str(port)})
                    try:
                        import httpx
                        with httpx.Client(base_url="http://127.0.0.1:%d" % port, timeout=30) as client:
                            for _ in range(600):
                                try:
                                    client.get("/")
                                    break
                                except httpx.TransportError:
                                    time.sleep(0.05)
                            seen.append(steps(client))
                    finally:
                        server.kill()
                        server.wait()
        self.assertEqual(len(seen), len(FORMS), "one of the programs failed")
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(seen[0], seen[2])

    def test_books(self):
        def steps(c):
            seen = [c.post("/books", json={"title": t, "author": a}).json() for t, a in (("Dune", "Herbert"), ("Emma", "Austen"))]
            seen += [c.get("/books/2").json(), c.get("/books", params={"author": "Herbert"}).json(), c.get("/books").json()]
            self.assertEqual(seen[4], seen[:2])
            codes = [c.delete("/books/1").status_code for _ in range(2)] + [c.get("/books/1").status_code, c.post("/books", json={"title": 5, "author": "x"}).status_code, c.post("/books", json={"title": "", "author": "x"}).status_code]
            self.assertEqual(codes, [204, 404, 404, 422, 422])
            return seen, codes
        self.all_forms("books", steps)

    def test_todos(self):
        def steps(c):
            made = [c.post("/todos", json=body) for body in ({"title": "one"}, {"title": "two", "order": 5})]
            self.assertEqual([m.status_code for m in made], [201, 201])
            one = made[0].json()
            self.assertEqual((one["title"], one["completed"], one["order"]), ("one", False, 0))
            self.assertEqual(c.get(one["url"]).json(), one, "the address in the answer works")
            seen = [{k: v for k, v in m.json().items() if k != "url"} for m in made]
            for change in ({"title": "uno"}, {"completed": True}, {"order": 9, "title": "eins"}, {}):
                answer = c.patch("/todos/1", json=change)
                seen.append([answer.status_code, answer.json()["title"], answer.json()["order"], answer.json()["completed"]])
            self.assertEqual(seen[-1], [200, "eins", 9, True])
            codes = [c.get("/todos/7").status_code, c.patch("/todos/7", json={"title": "x"}).status_code, c.patch("/todos/7", json={"title": "x", "order": 1, "completed": True}).status_code, c.patch("/todos/1", json={"order": "x"}).status_code,
                     c.post("/todos", json={}).status_code, c.delete("/todos/7").status_code, c.delete("/todos/1").status_code, c.get("/todos/1").status_code, len(c.get("/todos").json()), c.delete("/todos").status_code, len(c.get("/todos").json())]
            self.assertEqual(codes, [404, 404, 404, 422, 422, 404, 204, 404, 1, 204, 0])
            return seen, codes
        self.all_forms("todos", steps)

    def test_links(self):
        def steps(c):
            made = c.post("/links", json={"url": "https://a.example/x"})
            code = made.json()["code"]
            follow = [c.get("/" + code, follow_redirects=False) for _ in range(2)]
            seen = [made.status_code, [(f.status_code, f.headers["location"]) for f in follow], c.get("/links/" + code).json()["visits"], c.get("/links/none").status_code, c.get("/none").status_code,
                    c.post("/links", json={"url": "http://a.example"}).status_code, c.delete("/links/" + code).status_code, c.delete("/links/" + code).status_code, c.get("/" + code).status_code]
            self.assertEqual(seen, [201, [(307, "https://a.example/x")] * 2, 2, 404, 404, 422, 204, 404, 404])
            return seen
        self.all_forms("links", steps)


def table():
    for name in ("books", "todos", "links"):
        for form in FORMS:
            text = (HERE / name / form).read_text(encoding="utf-8")
            code, wide = measure.lines(text, "//" if form.endswith(".yus") else "#")
            tokens, used, _ = (measure.yumiscript if form.endswith(".yus") else measure.python)(text)
            print("| %s | `%s` | %d | %d | %d | %d |" % (name, form, code, wide, tokens, len(used)))


if __name__ == "__main__":
    table() if "--table" in sys.argv else unittest.main()

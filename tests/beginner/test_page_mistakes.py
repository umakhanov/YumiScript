"""What a newcomer writes wrongly on a page (forty programs were written before the advice was looked at; these are the ones where it was missing or wrong), and what the author sees of an
error that a visitor meets.

Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_page_mistakes"""
import http.client
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

PAGE = 'web.get("/", fn() => page("Tea") {\n    title("Tea")\n%s\n})\nweb.run()\n'
# (program, a piece of the English advice, a piece of the Russian one)
WRONG = [
    (PAGE % '    card(padding = 20px) { text("a") }', "a plain number, YumiScript counts it in pixels: padding = 20", "размер пишут просто числом, это и есть пиксели: padding = 20"),
    (PAGE % '    card(width = 50%) { text("a") }', 'stands in quotes: width = "50%"', 'стоит в кавычках: width = "50%"'),
    (PAGE % '    image("photo.jpg")', 'a picture on a page is picture("photo.jpg", ', 'картинка на странице это picture("photo.jpg", '),
    (PAGE % '    <h1>Menu</h1>', "HTML is not needed here", "HTML здесь не нужен"),
    ('web.get("/" fn() => page("A") { title("a") })\nweb.run()\n', "a comma is missing in front of fn", "перед fn не хватает запятой"),
    ('web.get("/", fn => page("A") { title("a") })\nweb.run()\n', "still has its brackets: fn() => ...", "скобки всё равно есть: fn() => ..."),
    ('let menu = ["tea": 100, "cake": 50]\n', '{"tea": 100}', '{"tea": 100}'),
    ('let xs = [for x in range(3): x * 2]\n', "[for x in range(3) { x * 2 }]", "[for x in range(3) { x * 2 }]"),
    ('let xs = [x * 2 for x in range(3)]\n', "[for x in range(3) { x * 2 }]. To leave", "[for x in range(3) { x * 2 }]. Чтобы"),
    ('web.get("/", page("A") {\n    title("a")\n})\nweb.run()\n', 'web.get("/", fn() => page(...) { ... })', 'web.get("/", fn() => page(...) { ... })'),
    ('web.get("/", fn() => page("A") { title("a") })\nweb.run("8000")\n', "without quotes: web.run(8000)", "без кавычек: web.run(8000)"),
]
# programs that run and do something else than they seem to
QUIET = [
    ('web.get("/", fn() { page("A") { title("a") } })\nweb.run()\n', "this part is made and nobody gets it", "эта часть сделана, но никому не отдана"),
    ('page("A") { title("a") }\nweb.run()\n', "this part is made and nobody gets it", "эта часть сделана, но никому не отдана"),
    (PAGE % '    form("/a") {\n        input("Name")\n        submit("OK")\n    }', "input asks in the terminal", "input спрашивает в терминале"),
    (PAGE % '    section("Menu") [\n        text("a")\n    ]', "the parts of section stand in { }", "части внутри section стоят в { }"),
    ('web.get("/", fn() => page("A") { title("a") })\n', "nobody starts this site", "этот сайт никто не запускает"),
]
RIGHT = ['let xs = [for i in range(0) { input("?") }]\nprint(xs)\n', 'let app = web.app()\nweb.get(app, "/", fn() => page("A") { title("a") })\n', 'fn home() { return page("A") { title("a") } }\nprint(1)\n']


class Mistakes(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="page_mistakes_")
        self.addCleanup(self.folder.cleanup)
        self.file = Path(self.folder.name) / "site.yus"

    def said(self, program, language, port=1):
        self.file.write_text(program, encoding="utf-8")
        env = {**os.environ, "YUMI_HINTS": "1", "YUMI_LANG": language, "YUMI_PORT": str(port)}
        return subprocess.run([*native_cli.native(), "run", str(self.file)], capture_output=True, text=True, env=env, timeout=60, stdin=subprocess.DEVNULL)

    def test_the_advice(self):
        for program, english, russian in WRONG:
            for language, wanted in (("en", english), ("ru", russian)):
                with self.subTest(program=program, language=language):
                    done = self.said(program, language)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn(wanted, done.stderr)

    def built(self, program, language):
        self.file.write_text(program, encoding="utf-8")
        done = subprocess.run([*native_cli.native(), "check", str(self.file)], capture_output=True, text=True, env={**os.environ, "YUMI_HINTS": "1", "YUMI_LANG": language}, timeout=60)
        return done.stdout + done.stderr

    def test_the_notes(self):
        for program, english, russian in QUIET[:-1]:
            for language, wanted in (("en", english), ("ru", russian)):
                with self.subTest(program=program, language=language):
                    self.assertIn(wanted, self.built(program, language))
        for language, wanted in (("en", QUIET[-1][1]), ("ru", QUIET[-1][2])):
            self.assertIn(wanted, self.said(QUIET[-1][0], language).stderr)
        for program in RIGHT:
            with self.subTest(program=program):
                self.assertNotRegex(self.said(program, "en").stderr, "note: ")

    def answer(self, command, env):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.file.write_text(PAGE % '    text("Price: " + 100)', encoding="utf-8")
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env={**os.environ, **env, "YUMI_PORT": str(port)}, cwd=self.folder.name)
        try:
            for _ in range(600):
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except OSError:
                    time.sleep(0.05)
            pages = []
            for _ in range(2):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                c.request("GET", "/", headers={"Accept": "text/html"})
                r = c.getresponse()
                pages.append((r.status, r.read().decode()))
                c.close()
        finally:
            process.terminate()
            err = process.communicate(timeout=30)[1]
        self.assertEqual([p[0] for p in pages], [500, 500])
        return pages[0][1], err

    def test_an_error_that_a_visitor_meets(self):
        advice = 'text("Price: " + 100)'
        own = native_cli.native()
        page, err = self.answer([*own, "run", "site.yus"], {"YUMI_HINTS": "1", "YUMI_LANG": "en"})
        self.assertEqual(err.count("\nGET /: 500\nYumiScript error: "), 2)
        self.assertIn(advice, err)
        self.assertIn("Hint: ", err)
        self.assertNotIn("Price", page, "a visitor sees nothing of the program")
        page, err = self.answer([*own, "dev", "site.yus"], {"YUMI_HINTS": "1", "YUMI_LANG": "en"})
        self.assertIn("Price: &quot; + 100)", page, "the author sees the line in the browser too")
        self.assertIn("Hint: ", page)
        page, err = self.answer([*own, "run", "site.yus"], {"YUMI_HINTS": "0"})
        self.assertRegex(err, r'(?m)^\{"level": "error", "request": "\w+", "message": "GET /: Thrown: ')
        self.assertNotIn("Price", page)


if __name__ == "__main__":
    unittest.main()

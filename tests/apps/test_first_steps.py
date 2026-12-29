"""What a newcomer met on the first day and what a stranger can do to a first site (night of 2026-12-28): an own file that is not there, a call that does not fit, a window where there is no
screen, a redirect to words that are not English, a file of the wrong kind, a page in dark, hundreds of visitors who never finish their request.
Run:  cd tests/apps && PYTHONPATH=$PWD/../.. python3 -m unittest test_first_steps"""
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A

sys.path.insert(0, str(A.ROOT / "tests"))
import native_cli  # noqa: E402

INSIDE = re.compile("Rust|Python|bytecode|native:|reference runtime")
SITE = '''
let app = web.app()
web.get(app, "/", fn(req) => web.text("home"))
web.get(app, "/find", fn(req) => web.redirect("/found?q=чай и \\"мёд\\"&p=100%25"))
web.get(app, "/night", fn(req) => web.page(ui.html("Hi", [ui.title("Hi")], {"theme": {"accent": "#a8452a"}, "dark": true})))
web.get(app, "/day", fn(req) => web.page(ui.html("Hi", [ui.title("Hi")], {"theme": {"accent": "#a8452a"}})))
web.post(app, "/up", fn(req) => web.json(web.save_upload(req["files"]["f"][0], "up", ["txt", ".png"], 1000)))
web.post(app, "/svg", fn(req) => web.json(web.save_upload(req["files"]["f"][0], "up", ["svg", "html", "png"], 1000)))
web.static(app, "/up", "up")
web.run(app, 0)
'''


class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-steps-")
        cls.addClassCleanup(held.cleanup)
        cls.home = Path(held.name)

    def yumiscript(self, *args, **env):
        done = subprocess.run([*native_cli.native(), *args], cwd=self.home, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                              env={"PATH": "/usr/bin:/bin", "HOME": str(self.home), "TMPDIR": str(self.home), "YUMI_HINTS": "1", "YUMI_LANG": "en", **env})
        return done.returncode, done.stdout + done.stderr

    def put(self, name, text):
        (self.home / name).parent.mkdir(parents=True, exist_ok=True)
        (self.home / name).write_text(text, encoding="utf-8")

    def test_an_own_file_that_is_not_there(self):
        self.put("shop.yus", "fn price() { return 5 }\n")
        self.put("site.yus", 'let app = web.app()\nimport "shopp.yus" as shop\nweb.run(app, 0)\n')
        self.put("plain.yus", 'import "rules.yus" as rules\nprint(rules.x)\n')
        self.put("parts/inner.yus", 'let a = 1\nimport "gone.yus" as gone\n')
        self.put("outer.yus", 'import "parts/inner.yus" as inner\nweb.app()\n')
        for file, place, name, advice in (("site.yus", "site.yus:2:1", "shopp.yus", "did you mean `shop.yus`?"), ("plain.yus", "plain.yus:1:1", "rules.yus", "There lie: "),
                                          ("outer.yus", "parts/inner.yus:2:1", "parts/gone.yus", "no other program lies there")):
            for command in (["run", file], ["build", file, "-o", "x"]):
                with self.subTest(command=command):
                    code, said = self.yumiscript(*command)
                    self.assertEqual(code, 1)
                    self.assertRegex(said, rf"{re.escape(place)}: there is no file \S*{re.escape(name)} to import")
                    self.assertIn(advice, said)
                    self.assertNotRegex(said, INSIDE)

    def test_a_call_that_does_not_fit(self):
        for text, count in (('files.write_text("a.txt", "b", "a")', "2 arguments, got 3"), ("print(files.exists())", "1 argument, got 0")):
            self.put("call.yus", text + "\n")
            for more in ([], ["--max-steps", "1000"]):
                with self.subTest(text, more=more):
                    code, said = self.yumiscript("run", "call.yus", *more)
                    self.assertEqual(code, 1)
                    self.assertIn(count, said)
                    self.assertIn("it is called like this: files.", said)
                    self.assertNotRegex(said, INSIDE)

    def test_check_shows_how_the_call_is_written(self):
        for text, call in (("ui.text()", "ui.text(value, style = null)"), ('files.write_text("a.txt")', "files.write_text(path, text)"),
                           ("fn greet(name, times = 1) { return name }\ngreet()", "greet(name, times = 1)"), ("class Cake(price) {}\nCake()", "Cake(price)")):
            with self.subTest(text):
                self.put("call.yus", text + "\n")
                self.assertIn("it is called like this: " + call + "\n", self.yumiscript("check", "call.yus")[1])

    def test_a_folder_instead_of_a_file(self):
        self.put("cakes/src/main.yus", 'print("cake")\n')
        self.put("cakes/yumiscript.toml", '[package]\nname = "cakes"\nversion = "0.1.0"\nentry = "src/main.yus"\n')
        code, said = self.yumiscript("run", "cakes")
        self.assertEqual(code, 1)
        self.assertIn("cakes is a folder. Go into it and run the project there:\n  cd cakes\n  yumiscript run\n", said)
        done = subprocess.run([*native_cli.native(), "run", "."], cwd=self.home / "cakes", capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "HOME": str(self.home), "TMPDIR": str(self.home)})
        self.assertEqual((done.returncode, done.stdout), (0, "cake\n"), done.stderr)

    @unittest.skipUnless(sys.platform == "linux", "a program that stands in for a browser")
    def test_a_window_where_there_is_no_screen(self):
        self.put("window.yus", 'fn view() { return [ui.title("Hi")] }\nui.run("Hi", view)\n')
        self.put("browser", "#!/bin/sh\nexit 1\n")
        os.chmod(self.home / "browser", 0o755)
        # without its own library of windows: the window program ends with 127 or finds no screen either
        for env, words in (({}, ("no screen", "no display")), ({"DISPLAY": ":97"}, ("ended at once", "no display"))):
            code, said = self.yumiscript("run", "window.yus", YUMI_UI_BROWSER=str(self.home / "browser"), **env)
            self.assertNotEqual(code, 0)
            self.assertTrue(any(w in said for w in words), said)

    def test_a_note_is_kept_once(self):
        """the page after a form is another page: loading it again must not send the form again"""
        for name in ("notes",):
            text = (A.ROOT / "yumiscript_core/templates" / name / "src/notes.yus").read_text(encoding="utf-8")
            self.assertIn('return web.redirect("/")', text.split("fn add_note", 1)[1])


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-steps-")
        cls.addClassCleanup(held.cleanup)
        source = Path(held.name) / "site.yus"
        source.write_text(SITE, encoding="utf-8")
        (Path(held.name) / "up").mkdir()
        done = subprocess.run(A.compiler_command(source, source.with_suffix("")), capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.process = subprocess.Popen([source.with_suffix("")], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=held.name)
        cls.addClassCleanup(lambda: (cls.process.kill(), cls.process.communicate()))
        cls.port = int(cls.process.stdout.readline().rsplit(":", 1)[1])

    def ask(self, path, method="GET", body=None, headers={}):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        c.request(method, path, body, headers)
        r = c.getresponse()
        text = r.read().decode("utf-8", "replace")
        c.close()
        return r, text

    def test_a_redirect_to_russian_words(self):
        r, _ = self.ask("/find")
        self.assertEqual((r.status, r.headers["Location"]), (303, "/found?q=%D1%87%D0%B0%D0%B9%20%D0%B8%20%22%D0%BC%D1%91%D0%B4%22&p=100%25"))

    def upload(self, name, size=5):
        body = (f'--B\r\nContent-Disposition: form-data; name="f"; filename="{name}"\r\n\r\n' + "x" * size + "\r\n--B--\r\n").encode()
        return self.ask("/up", "POST", body, {"Content-Type": "multipart/form-data; boundary=B"})

    def test_a_file_of_the_wrong_kind_is_a_mistake_of_the_visitor(self):
        self.assertEqual([self.upload(*one)[0].status for one in (("a.txt",), ("a.png",), ("../../a.TXT",), ("a.php",), ("a.txt.php",), ("a",), ("a.txt", 5000))], [200, 200, 200, 415, 415, 415, 413])
        self.assertIn("file type is not allowed", self.upload("a.php")[1])

    def test_a_page_of_a_visitor_runs_no_scripts(self):
        for end, kind, held in (("svg", "image/svg+xml; charset=utf-8", "sandbox"), ("html", "text/html; charset=utf-8", "sandbox"), ("png", "image/png", None)):
            with self.subTest(end):
                body = f'--b\r\nContent-Disposition: form-data; name="f"; filename="a.{end}"\r\n\r\n<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>\r\n--b--\r\n'
                name = json.loads(self.ask("/svg", "POST", body, {"Content-Type": "multipart/form-data; boundary=b"})[1])["name"]
                answer = self.ask("/up/" + name)[0]
                self.assertEqual([answer.getheader(h) for h in ("Content-Type", "X-Content-Type-Options", "Content-Security-Policy")], [kind, "nosniff", held])

    def test_a_form_of_another_site_that_names_only_its_page(self):
        form = {"Content-Type": "multipart/form-data; boundary=b"}
        body = '--b\r\nContent-Disposition: form-data; name="f"; filename="a.png"\r\n\r\nx\r\n--b--\r\n'
        for page, status in (("https://evil.example/x", 403), (f"http://127.0.0.1:{self.port}.evil.example/", 403), (f"http://127.0.0.1:{self.port}/form?a=1", 200), (None, 200)):
            with self.subTest(page):
                self.assertEqual(self.ask("/svg", "POST", body, {**form, **({"Referer": page} if page else {})})[0].status, status)
        self.assertEqual(self.ask("/", headers={"Referer": "https://evil.example/x"})[0].status, 200)

    def test_a_dark_look_is_asked_for(self):
        """"dark": true makes one of the light look; every word on it can be read (WCAG 4.5); without the word the page stays as its author saw it"""
        night, day = self.ask("/night")[1], self.ask("/day")[1]
        self.assertNotIn("data-theme=dark", day)
        self.assertIn("@media(prefers-color-scheme:dark)", night)
        look = dict(re.findall(r"--(\w+):(#[0-9a-f]{6})", night.split(":root[data-theme=dark]{")[1].split("}")[0]))

        def light(color):
            parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            return sum(k * (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4) for k, p in zip((0.2126, 0.7152, 0.0722), parts))
        for ink, ground in (("text", "background"), ("text", "surface"), ("muted", "background"), ("muted", "surface"), ("accent", "background"), ("accent", "surface"), ("on_accent", "accent")):
            a, b = sorted((light(look[ink]), light(look[ground])))
            self.assertGreaterEqual((b + 0.05) / (a + 0.05), 4.5, (ink, ground, look))

    def test_visitors_who_never_finish(self):
        """300 half requests on the 200 places of a site: after a moment another visitor is let in, while they still hold on"""
        held = []
        try:
            for i in range(300):
                s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
                s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nX: " if i % 3 else b"POST /up HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 9000\r\n\r\nabc")
                held.append(s)
            time.sleep(1.5)                                     # their own end comes after 10 seconds
            for _ in range(5):
                self.assertEqual((self.ask("/")[0].status, self.ask("/")[1]), (200, "home"))
        finally:
            for s in held:
                s.close()


if __name__ == "__main__":
    unittest.main()

"""What a site says about itself (web.about, web.sitemap) and in which language it speaks (web.language, web.texts), asked over HTTP.
Run:  cd tests/apps && python3 -m unittest test_web_about"""
import http.client
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

import appsupport as A

SITE = '''
let app = web.app()
let TEXTS = {"en": {"hello": "Hello, {name}!", "only": "only here", "apples": {"one": "{n} apple", "other": "{n} apples"}}, "ru": {"hello": "Привет, {name}!", "apples": {"one": "{n} яблоко", "few": "{n} яблока", "many": "{n} яблок"}}}
fn told(work) {
    try {
        work()
        return "taken"
    } catch e { return e.message }
}
print(told(fn() => web.sitemap(app, ["/"])))
for bad in ["shop.example", "https://a b", "https://x/y", "javascript:x", ""] { print(told(fn() => web.about(app, bad))) }
web.about(app, "https://shop.example/", name = "The \\"Shop\\" <b>", description = "All & more", picture = "/cover.png")
for bad in [["x"], [["/", "yesterday"]], [1]] { print(told(fn() => web.sitemap(web_with_address(), bad))) }
fn web_with_address() {
    let other = web.app()
    web.about(other, "https://x.example")
    return other
}
var news = ["/news/1"]
web.sitemap(app, fn() => ["/", ["/о нас", "2026-12-24"], "/a?b=1&c=2"] + news, hide = ["/admin", "/корзина"])
web.get(app, "/", fn(req) => web.page(ui.html("A \\"title\\" <x>", ui.text(web.texts(req, TEXTS)("hello", {"name": "{n}<b>"})), {"language": web.language(req, ["en", "ru"])})))
web.get(app, "/one", fn(req) => web.page(ui.html("One", ui.text("x"), {"description": "its \\"own\\"", "picture": "https://cdn.example/p.png", "address": "/first"})))
web.get(app, "/raw", fn(req) => web.html("<html><head></head></html>"))
web.get(app, "/lost", fn(req) => web.page(ui.html("Lost", ui.text("x")), 404))
web.get(app, "/say", fn(req) {
    let say = web.texts(req, TEXTS)
    news = ["/news/1", "/news/2"]
    return web.text([1, 2, 5, 11, 21, 104, 1.5].map(fn(n) => say("apples", {"n": n})).join("; ") + "|" + say("only") + "|" + told(fn() => say("nothing")))
})
web.get(app, "/which", fn(req) => web.text(web.language(req, ["en", "ru", "pt-BR", "zh"])))
web.run(app, 0)
'''


class Site(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-about-")
        cls.addClassCleanup(held.cleanup)
        source = Path(held.name) / "site.yus"
        source.write_text(SITE, encoding="utf-8")
        done = subprocess.run(A.compiler_command(source, source.with_suffix("")), capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.process = subprocess.Popen([source.with_suffix("")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=held.name)
        cls.addClassCleanup(lambda: (cls.process.kill(), cls.process.communicate()))
        cls.said = []
        while not cls.said or not cls.said[-1].startswith("http://"):
            line = cls.process.stdout.readline()
            assert line, cls.process.stderr.read()
            cls.said.append(line.strip())
        cls.port = int(cls.said.pop().rsplit(":", 1)[1])

    def ask(self, path, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()})
        answer = c.getresponse()
        body = answer.read().decode()
        c.close()
        return answer.status, dict(answer.getheaders()), body

    def marks(self, path):
        head = self.ask(path)[2].split("</head>")[0]
        out = [m for m in re.findall(r'<meta (?:name|property)="([^"]+)" content="([^"]*)">', head) if m[0] != "viewport"]
        return dict(out), len(out), re.findall(r'<link rel="canonical" href="([^"]*)">', head)

    def test_mistakes_are_said_at_the_start(self):
        self.assertEqual(self.said, ['say the address of the site first: web.about(app, "https://example.com")'] + ['expected the address of the site like "https://example.com"'] * 5 + [
            'a page is a path like "/about", or [path, day]', "the day of the last change is written 2026-12-24, and 'yesterday' is not", 'a page is a path like "/about", or [path, day]'])

    def test_every_page_says_what_it_is(self):
        marks, count, place = self.marks("/?utm=1")
        self.assertEqual(place, ["https://shop.example/"])
        self.assertEqual(marks, {"description": "All &amp; more", "og:type": "website", "og:url": "https://shop.example/", "og:title": "A &quot;title&quot; &lt;x&gt;", "og:description": "All &amp; more",
                                 "og:image": "https://shop.example/cover.png", "og:site_name": "The &quot;Shop&quot; &lt;b&gt;", "twitter:card": "summary_large_image"})
        self.assertEqual(count, len(marks))

    def test_a_page_has_its_own(self):
        marks, count, place = self.marks("/one")
        self.assertEqual((place, marks["description"], marks["og:description"], marks["og:image"], marks["og:url"]), (["https://shop.example/first"], "its &quot;own&quot;", "its &quot;own&quot;", "https://cdn.example/p.png", "https://shop.example/first"))
        self.assertEqual(count, len(marks))

    def test_what_is_no_page_stays_as_it_is(self):
        self.assertEqual(self.ask("/raw")[2], "<html><head></head></html>")
        self.assertNotIn("canonical", self.ask("/lost")[2])

    def test_for_search_engines(self):
        self.ask("/say")
        status, headers, body = self.ask("/sitemap.xml")
        self.assertEqual((status, headers["Content-Type"], headers["Cache-Control"]), (200, "application/xml; charset=utf-8", "public, max-age=3600"))
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        got = [(u.find(ns + "loc").text, getattr(u.find(ns + "lastmod"), "text", None)) for u in ElementTree.fromstring(body)]
        self.assertEqual(got, [("https://shop.example/", None), ("https://shop.example/%D0%BE%20%D0%BD%D0%B0%D1%81", "2026-12-24"), ("https://shop.example/a?b=1&c=2", None), ("https://shop.example/news/1", None), ("https://shop.example/news/2", None)])
        self.assertEqual(self.ask("/robots.txt")[2], "User-agent: *\nDisallow: /admin\nDisallow: /%D0%BA%D0%BE%D1%80%D0%B7%D0%B8%D0%BD%D0%B0\n\nSitemap: https://shop.example/sitemap.xml\n")

    def test_the_language_of_the_visitor(self):
        for asked, want in (("ru", "ru"), ("ru-RU,ru;q=0.9,en;q=0.8", "ru"), ("de, en;q=0.5, ru;q=0.7", "ru"), ("de", "en"), ("", "en"), ("pt", "pt-BR"), ("pt-PT", "pt-BR"), ("zh-Hant-TW", "zh"), ("*", "en"), ("ru;q=0, *;q=0.1", "en"),
                            ("ru;q=x,,;;q=1,<b>", "en"), ("en;q=0.1,ru;q=5", "en"), ("ru," * 5000, "ru")):
            with self.subTest(asked[:40]): self.assertEqual(self.ask("/which", Accept_Language=asked)[2], want)
        self.assertEqual(self.ask("/which")[2], "en")

    def test_a_choice_is_remembered(self):
        status, headers, body = self.ask("/which?lang=ru")
        self.assertEqual(body, "ru")
        kept = headers["Set-Cookie"].split(";")[0]
        self.assertEqual(self.ask("/which", Cookie=kept, Accept_Language="en")[2], "ru")
        self.assertEqual(self.ask("/which?lang=<b>", Cookie=kept)[2], "ru")
        self.assertNotIn("Set-Cookie", self.ask("/which?lang=xx")[1])

    def test_texts(self):
        self.assertEqual(self.ask("/say", Accept_Language="ru")[2], "1 яблоко; 2 яблока; 5 яблок; 11 яблок; 21 яблоко; 104 яблока; 1.5 яблока|only here|there is no text 'nothing'")
        self.assertEqual(self.ask("/say")[2].split("|")[0], "1 apple; 2 apples; 5 apples; 11 apples; 21 apples; 104 apples; 1.5 apples")
        self.assertIn("<p>Привет, {n}&lt;b&gt;!</p>", self.ask("/", Accept_Language="ru")[2])


if __name__ == "__main__":
    unittest.main()

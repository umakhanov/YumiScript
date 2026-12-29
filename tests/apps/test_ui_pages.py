"""Pages that a server sends from parts of std.ui (docs/yep/YEP-0005-server-pages.md): ui.html, ui.page_style, ui.page_script, web.page.

Checked: the page itself (read by Python's HTML parser), escaping, mistakes, the content policy with hashes; in Chromium the page with and without JavaScript and the SAME description
as a running program.  Run:  cd tests/apps && python3 -m unittest -v test_ui_pages        (YUMI_TEST_CHROME and Playwright for the browser part; a skip is not a pass)"""
import base64
import hashlib
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/ui/pages"
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
W = None


def setUpModule():
    global W
    if not SEED.is_file():
        raise unittest.SkipTest("no native compiler")
    W = Path(tempfile.mkdtemp(prefix="yumiscript-pages-"))
    unittest.addModuleCleanup(shutil.rmtree, W, True)


def program(name, *flags):
    out = W / name
    if not out.exists():
        r = subprocess.run([SEED, "build", FIXTURES / (name + ".yus"), "-o", out, "--profile=v3", *flags], capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stdout + r.stderr
    return out


class Tree(HTMLParser):
    """[tag, attributes, text...] of every element, and a check that every element is closed"""
    VOID = {"meta", "link", "input", "img", "path"}

    def __init__(self, text):
        super().__init__()
        self.all, self.open, self.wrong = [], [], []
        self.feed(text)
        if self.open:
            self.wrong.append("not closed: %s" % self.open)

    def handle_starttag(self, tag, attrs):
        if len(dict(attrs)) != len(attrs):
            self.wrong.append("an attribute twice: %s" % (attrs,))
        self.all.append([tag, dict(attrs), ""])
        if tag not in self.VOID:
            self.open.append((tag, self.all[-1]))

    def handle_startendtag(self, tag, attrs):
        self.all.append([tag, dict(attrs), ""])

    def handle_endtag(self, tag):
        if not self.open or self.open[-1][0] != tag:
            self.wrong.append("closed too early: " + tag)
        else:
            self.open.pop()

    def handle_data(self, data):
        if self.open:
            self.open[-1][1][2] += data

    def find(self, tag, **attrs):
        return [e for e in self.all if e[0] == tag and all(e[1].get(k.rstrip("_").replace("_", "-")) == v for k, v in attrs.items())]


class Server:
    def __init__(self, **env):
        self.p = subprocess.Popen([program("server")], stdout=subprocess.PIPE, text=True, env={**os.environ, **env})
        self.url = re.search(r"http://[\d.]+:\d+", self.p.stdout.readline())[0]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.p.kill()
        self.p.wait()
        self.p.stdout.close()

    def get(self, path="/", form=None):
        data = None if form is None else urllib.parse.urlencode(form).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, data, {"Origin": self.url}), timeout=20) as r:
                return r.status, r.headers, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read().decode()


class Text(unittest.TestCase):
    def test_the_page(self):
        with Server() as s:
            status, headers, text = s.get()
        page = Tree(text)
        self.assertEqual((status, headers["Content-Type"], page.wrong), (200, "text/html; charset=utf-8", []))
        self.assertTrue(text.startswith("<!doctype html>"))
        self.assertEqual(page.find("html")[0][1], {"lang": "en"})
        self.assertEqual(page.find("title")[0][2], "Sign <up>")
        self.assertEqual(page.find("meta", name="description")[0][1]["content"], 'A "test" page')
        self.assertEqual([e[2] for e in page.find("h1")], ["Sign up"])
        self.assertEqual(page.find("form")[0][1], {"class": page.find("form")[0][1]["class"], "method": "post", "action": "/join", "data-ask": "Sure?", "novalidate": None})
        self.assertEqual(page.find("input", name="token")[0][1], {"type": "hidden", "name": "token", "value": "t-1"})
        name = page.find("input", name="name")[0][1]
        self.assertEqual({k: name[k] for k in ("id", "maxlength", "autocomplete", "value", "required")}, {"id": "name", "maxlength": "20", "autocomplete": "name", "value": "", "required": None})
        self.assertEqual(page.find("label", for_="name")[0][2], "Name")
        self.assertNotIn("secret", text)                                                     # a password is never written into a page
        self.assertEqual([(e[1]["value"], "selected" in e[1]) for e in page.find("option")], [("s", False), ("l", True)])
        self.assertIn("checked", page.find("input", name="news")[0][1])
        self.assertEqual(len(page.find("li")), 2)
        self.assertEqual(page.find("svg")[0][1]["aria-label"], "a tick")
        self.assertEqual(page.find("nav")[0][1], {"class": "nav", "id": "nav", "aria-label": "Main menu"})
        self.assertEqual([[e[2] for e in page.find(tag)] for tag in ("th", "td")], [["Plan", "Price"], ["Small", "1 < 2", "", "9"]])
        self.assertEqual([e[1]["data-label"] for e in page.find("td")], ["Plan", "Price"] * 2)
        self.assertIn("&amp; &lt;b&gt;friends&lt;/b&gt;.", text)

    def test_a_list_of_parts_is_a_column(self):
        source, out = W / "listed.yus", W / "listed"
        source.write_text("""let parts = [ui.title("A"), ui.form("/add", [ui.field("Words", name = "text"), ui.area("Long", name = "more"), ui.submit("Add")]), ui.list(["<b>"])]
print(ui.html("T", parts) == ui.html("T", ui.column(parts, {"padding": 20, "max_width": 720, "margin": "0 auto"})), "&lt;b&gt;" in ui.html("T", parts))
let empty = ui.html("T", ui.form("/", [ui.field("Words", name = "text"), ui.area("Long", name = "more"), ui.date("Day", name = "day")]))
print(empty == ui.html("T", ui.form("/", [ui.field("Words", "", name = "text"), ui.area("Long", "", name = "more"), ui.date("Day", "", name = "day")])))
try { ui.html("T", ["a text"]) } catch e { print(e.message) }
try { ui.html("T", "a text") } catch e { print(e.message) }
""")
        r = subprocess.run([SEED, "build", source, "-o", out, "--profile=v3"], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        said = subprocess.run([out], capture_output=True, text=True).stdout
        self.assertEqual(said, "true true\ntrue\n" + "expected a part, for example ui.column([...])\n" * 2)

    def test_a_form_that_is_not_right_comes_back_filled(self):
        with Server() as s:
            status, _, text = s.get("/join", {"name": "<", "about": "\n\n</textarea><script>1</script>", "plan": "s", "website": ""})
            page = Tree(text)
            self.assertEqual((status, page.wrong), (422, []))
            name = page.find("input", name="name")[0][1]
            self.assertEqual((name["value"], name["aria-invalid"], name["aria-describedby"]), ("<", "true", "name-err"))
            self.assertEqual(page.find("p", id="name-err")[0][2], "is too short")
            self.assertEqual(page.find("textarea")[0][2], "\n\n\n</textarea><script>1</script>")       # the first line break is not part of the text
            self.assertNotIn("checked", page.find("input", name="news")[0][1])
            self.assertIn("<h1>Hello Bo &amp; Co, l, true</h1>", s.get("/join", {"name": "Bo & Co", "plan": "l", "news": "yes"})[2])

    def test_mistakes_and_escaping(self):
        r = subprocess.run([program("mistakes")], capture_output=True, text=True, timeout=30)
        lines = r.stdout.split("\n")
        for line, wanted in zip(lines, ('the part "button" needs a running program', "ui.submit belongs in a form", 'the field "A" needs a form and a name', 'the field "A" needs a form and a name', "a form cannot stand in a form",
                                        'unknown option "lang"', "expected an https address", "expected an https address", "expected an https address", "a name has only letters", "a character that is not allowed", "not allowed: ;", "not allowed: }")):
            self.assertIn(wanted, line)
        self.assertEqual(lines[13], "True" if lines[13] == "True" else "true")
        page = Tree("\n".join(lines[14:]))
        self.assertEqual((page.wrong, page.find("script")), ([], []))
        self.assertEqual(page.find("img")[0][1], {"src": "/p.png", "alt": '" onerror="x'})
        self.assertEqual(page.find("a")[0], ["a", {"href": "/a?b=1&c=2"}, "\"'>"])

    def test_the_policy_allows_exactly_the_own_style_and_script(self):
        of = lambda text, tag: "'sha256-" + base64.b64encode(hashlib.sha256(re.search(f"<{tag}>(.*?)</{tag}>", text, re.S)[1].encode()).digest()).decode() + "'"
        with Server() as s:
            _, headers, text = s.get()
            policy = dict(part.strip().split(" ", 1) for part in headers["Content-Security-Policy"].split(";"))
            self.assertEqual(policy["style-src"], "'self' " + of(text, "style"))
            self.assertEqual(policy["script-src"], "'self' " + of(text, "script"))
            self.assertEqual((policy["default-src"], policy["form-action"]), ("'self'", "'self'"))
            _, headers, text = s.get("/files")
            self.assertNotIn("<script>", text)
            self.assertIn("script-src 'self';", headers["Content-Security-Policy"])
            _, headers, css = s.get("/look.css")
            self.assertNotIn("sha256", headers["Content-Security-Policy"])
            self.assertEqual((headers["Content-Type"], headers["Cache-Control"]), ("text/css; charset=utf-8", "public, max-age=60"))
            self.assertIn("--accent:#aa0000;", css)
            again = urllib.request.Request(s.url + "/look.css", headers={"If-None-Match": headers["ETag"]})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(again)
            self.assertEqual((caught.exception.code, caught.exception.read()), (304, b""))
            caught.exception.close()
            _, headers, icon = s.get("/icon.svg")
            self.assertEqual((headers["Content-Type"], [e.tag.split("}")[1] for e in ElementTree.fromstring(icon)]), ("image/svg+xml", ["rect", "path"]))
            self.assertEqual(s.get("/page.js")[1]["Content-Type"], "text/javascript; charset=utf-8")
        with Server(POLICY="default-src 'none'; style-src 'unsafe-inline'") as s:
            _, headers, text = s.get()
            self.assertIn("default-src 'none'; style-src 'unsafe-inline'; script-src " + of(text, "script"), headers["Content-Security-Policy"])


@unittest.skipUnless(sync_playwright and CHROME, "Playwright or Chromium is not there")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        cls.chrome = cls.play.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        cls.addClassCleanup(cls.chrome.close)

    def page(self, **options):
        context = self.chrome.new_context(**options)
        self.addCleanup(context.close)
        page = context.new_page()
        self.problems = []
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.on("console", lambda m: self.problems.append(m.text) if m.type == "error" and not m.location["url"].endswith("/favicon.ico") else None)
        return page

    def fill(self, page):
        page.fill("#name", "Zoë")
        page.fill("#about", "x")
        page.select_option("#plan", "s")
        page.click("text=News")                                                             # the label belongs to the box

    def test_without_javascript(self):
        with Server() as s:
            page = self.page(java_script_enabled=False, viewport={"width": 375, "height": 700})
            page.goto(s.url)
            self.assertTrue(page.locator("#nav").is_visible())
            self.assertFalse(page.locator(".nav-toggle").is_visible())
            self.assertTrue(page.locator("text=Later").is_visible())
            self.assertLess(page.locator(".skip").bounding_box()["x"], -1000)
            page.keyboard.press("Tab")
            self.assertGreater(page.locator(".skip").bounding_box()["x"], 0)
            self.fill(page)
            page.click("button[type=submit]")
            self.assertEqual(page.inner_text("h1"), "Hello Zoë, s, false")

    def test_with_the_script_under_a_strict_policy(self):
        with Server() as s:
            for path in ("/", "/files"):
                page = self.page(viewport={"width": 375, "height": 700})
                page.goto(s.url + path)
                self.assertFalse(page.locator("#nav").is_visible())
                page.click(".nav-toggle")
                self.assertTrue(page.locator("#nav").is_visible())
                self.assertEqual(page.get_attribute(".nav-toggle", "aria-expanded"), "true")
                page.keyboard.press("Escape")
                self.assertFalse(page.locator("#nav").is_visible())
                page.locator("text=Later").scroll_into_view_if_needed()
                for _ in range(40):                                                         # wait_for_function needs eval, which the policy forbids
                    if page.evaluate("getComputedStyle(document.querySelector('.appear')).opacity") == "1":
                        break
                    page.wait_for_timeout(50)
                self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('.appear')).opacity"), "1")
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375)
                self.fill(page)
                page.type("#card", "42424242x42")
                self.assertEqual(page.input_value("#card"), "4242 4242 42")
                page.once("dialog", lambda d: d.dismiss())
                page.click("button[type=submit]")
                self.assertEqual(page.input_value("#name"), "Zoë")
                page.once("dialog", lambda d: d.accept())
                page.click("button[type=submit]")
                page.wait_for_selector("text=Hello Zoë, s")
                self.assertEqual(self.problems, [])

    def test_places_that_are_filled_later(self):
        with Server() as s:
            page = self.page()
            page.goto(s.url + "/live")
            text = lambda name: page.inner_text("#" + name)
            page.wait_for_selector("#clock >> text=tick 1")
            page.wait_for_selector("#clock >> text=tick 2")                                  # again after a second
            page.wait_for_selector("#feed >> text=piece two")
            self.assertEqual(page.locator("#feed > *").all_inner_texts(), ["plain <b>", "piece two"])
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#feed span')).fontWeight"), "700")     # the rules of a piece, under a strict policy
            page.wait_for_selector("#chat >> text=echo hello")
            page.fill("#say", "<i>hi</i>")
            page.keyboard.press("Enter")
            page.wait_for_selector("#chat >> text=echo <i>hi</i>")
            self.assertEqual(page.input_value("#say"), "")
            self.assertEqual(text("gone"), "nothing there")
            self.assertEqual(text("who"), "ticket: tma")
            page.evaluate("window.mark = 1")
            page.fill("#note", "ab")
            page.click("text=Keep")
            page.wait_for_selector(".refused:text('too short')")
            self.assertEqual(page.input_value("#note"), "ab")
            page.fill("#note", "<b>second</b>")
            page.click("text=Keep")
            page.wait_for_selector("#notes >> text=<b>second</b>")
            self.assertEqual((page.locator(".refused").count(), page.input_value("#note"), page.evaluate("window.mark"), page.url), (0, "", 1, s.url + "/live"))
            page.fill("#say", "end")
            page.keyboard.press("Enter")
            page.wait_for_selector("#chat >> text=No connection")
            plain = self.page(java_script_enabled=False)
            plain.goto(s.url + "/live")
            self.assertEqual(plain.inner_text("#clock"), "no clock without the script")
            plain.fill("#note", "third")
            plain.click("text=Keep")
            self.assertEqual(plain.locator("#notes li").all_inner_texts(), ["<first>", "<b>second</b>", "third"])

    def test_dark_colours_follow_the_system(self):
        with Server() as s:
            for scheme, color in (("dark", "rgb(16, 20, 24)"), ("light", "rgb(244, 245, 248)")):
                page = self.page(color_scheme=scheme)
                page.goto(s.url)
                self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), color)

    def test_the_same_description_as_a_program(self):
        with subprocess.Popen([program("app")], stdout=subprocess.PIPE, text=True, env={**os.environ, "YUMI_UI_NO_WINDOW": "1", "HOME": str(W)}) as p:
            try:
                page = self.page()
                page.goto(p.stdout.readline().strip())
                page.wait_for_timeout(500)
                self.assertEqual(self.problems, [])
                self.assertEqual(page.inner_text(".problem"), "is taken")
                self.assertEqual(page.input_value("#name"), "Ann")
                self.fill(page)
                self.assertEqual(page.locator("tbody tr").count(), 2)
                page.click("text=News")
                page.once("dialog", lambda d: d.accept())
                page.click("button:text-is('Join')")
                page.wait_for_selector("text=Hello Zoë, s, yes, t-1")
                self.assertEqual(self.problems, [])
            finally:
                p.kill()


if __name__ == "__main__":
    unittest.main()

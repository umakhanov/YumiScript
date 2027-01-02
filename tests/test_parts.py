"""Parts in braces (docs/yep/YEP-0035-parts-in-braces.md): the pages they make, a whole site over HTTP, what the errors advise in both languages, the names that need no `ui.`.
The language itself is in tests/fixtures/parts.yus (test_short_forms.py: every machine and target).

Run:  cd tests && python3 -m unittest -v test_parts"""
import http.client
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
DOCUMENT = (ROOT / "docs/yep/YEP-0035-parts-in-braces.md").read_text(encoding="utf-8")
SITE, PANEL = re.findall(r"```yumiscript native\n(.*?)```", DOCUMENT, re.S)

# the same page twice: with braces, and as it was written with 1.1
PAIRS = [
    ('column { text("a") text }', None),
    ('row(style = {"gap": 4}) {\n    text("a")\n    link("b", "/b")\n}', 'ui.row([ui.text("a"), ui.link("b", "/b")], style = {"gap": 4})'),
    ('column {\n    for n in [1, 2] { card { text(f"n $n") } }\n    if false { text("never") }\n}', 'ui.column([1, 2].map(fn(n) => ui.card([ui.text(f"n $n")])))'),
    ('form("/a") {\n    field("Name", name = "n")\n    submit("Go")\n}', 'ui.form("/a", [ui.field("Name", name = "n"), ui.submit("Go")])'),
    ('ui.card { ui.text("with ui.") }', 'ui.card([ui.text("with ui.")])'),
    ("card { }", "ui.card([])"),
    # docs/yep/YEP-0038-looks-by-name.md
    ('card(padding = 20, hover = {"color": "red"}) { text("a", size = 30) }', 'ui.card([ui.text("a", {"size": 30})], {"padding": 20, "hover": {"color": "red"}})'),
    ('card(tilt = 8, hover = "lift", appear = {"kind": "blur", "delay": 0.2}, padding = 9) { text("a", reveal = true) }',
     'ui.appear(ui.hover(ui.tilt(ui.card([ui.reveal(ui.text("a"))], {"padding": 9}), 8), "lift"), kind = "blur", delay = 0.2)'),
    ('ui.title("a", animate = {0: {"scale": 1}, 100: {"scale": 2}})', 'ui.animate(ui.title("a"), {0: {"scale": 1}, 100: {"scale": 2}})'),
    ('ui.row([ui.text("a")], gap = 4, wrap = "wrap")', 'ui.row([ui.text("a")], {"gap": 4, "wrap": "wrap"})'),
    ('ui.card([], style = {"padding": 5, "color": "red"}, padding = 6)', 'ui.card([], {"padding": 6, "color": "red"})'),
    ('ui.marquee([ui.text("a")], gap = 9, color = "red")', 'ui.marquee([ui.text("a")], gap = 9, style = {"color": "red"})'),
]

# program, what is said, what the hint has in it in English and in Russian
MISTAKES = [
    ('let p = card {\n    text("a"),\n    text("b")\n}', "no comma between parts", "one below the other", "без запятых"),
    ('let p = card {\n    "padding": 5\n}', "in these braces stand parts", "style =", "style ="),
    ('fn f() {\n    return card {\n        return text("a")\n    }\n}\nf()', "no return in the braces of a part", "return", "return"),
    ('let p = card {\n    tittle("a")\n}', "unknown name: tittle", "did you mean `title`", "`title`"),
    ("fn f(x) { return x }\nprint(f(1) { 2 })", "f: unknown argument children", "named children", "для них children"),
    ('let p = card({"padding": 5}) {\n    text("a")\n}', "duplicate argument children", "style =", "style ="),
    ('let p = card(paddin = 5) { }', "card: unknown argument paddin", "did you mean `padding`", "`padding`"),
    ('let p = card(qqqqqq = 5) { }', "card: unknown argument qqqqqq", "Often used: padding", "Часто нужны: padding"),
    ('let p = card {\n    row {\n        text("b")\n}\n', "a } is missing", "{", "{"),
]


def run(*argv, **more):
    return subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=120, **more)


class Parts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="yumiscript-parts-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.dir = Path(cls.temp.name)
        for name, source in (("yumiscript", "cli/yumiscript.yus"), ("yumiscript-vm", "vm/yumiscript_vm.yus")):
            done = run(SEED, "build", ROOT / "selfhost" / source, "-o", cls.dir / name, "--profile=v3", cwd=ROOT)
            assert done.returncode == 0, done.stdout + done.stderr

    def built(self, source, name="p"):
        (self.dir / (name + ".yus")).write_text(source)
        made = run(SEED, "build", self.dir / (name + ".yus"), "-o", self.dir / name, "--profile=v3")
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        return self.dir / name

    def test_the_same_page_as_before(self):
        pairs = [(new, old) for new, old in PAIRS if old]
        source = "".join("print(ui.html(\"p\", %s) == ui.html(\"p\", %s))\n" % pair for pair in pairs)
        self.assertEqual(run(self.built(source)).stdout, "true\n" * len(pairs))
        # two values on one line are no two parts: the place is told
        (self.dir / "two.yus").write_text("let p = " + PAIRS[0][0])
        self.assertIn("two.yus:1:28: E001 each part stands on a line of its own", run(SEED, "check", self.dir / "two.yus").stdout)

    def test_a_function_of_ones_own(self):
        self.assertEqual(run(self.built(PANEL)).stdout, "true\n")

    def test_a_page_and_its_sections(self):
        """a page of plain parts is one column; with sections it goes from edge to edge, and what stands beside them keeps to the middle; a title is the name for links"""
        source = """fn show(p) { return p.text }
let plain = show(page("P", language = "ru", theme = {"accent": "#ff0000"}) { text("a") })
print("max-width:720px" in plain, "lang=\\"ru\\"" in plain, "#ff0000" in plain)
let wide = show(page("P") {
    section("How it works", background = "#111111", gap = 7) { text("a") }
    section("Цены и сроки") { text("b") }
    section(id = "end") { text("c") }
    text("beside")
    button("Go", "/go", radius = 99)
})
print("max-width:720px" in wide, "id=\\"how-it-works\\"" in wide, "id=\\"цены-и-сроки\\"" in wide, "id=\\"end\\"" in wide)
print("max-width:1160px" in wide, "gap:7px" in wide, "background:#111111" in wide, "href=\\"/go\\"" in wide)
"""
        done = run(self.built(source))
        self.assertEqual((done.stdout, done.stderr), ("true true true\nfalse true true true\ntrue true true true\n", ""))

    def test_where_the_short_names_count(self):
        """in the brackets of a call that has braces, in a list that a loop makes inside of braces, in a text there; and an id for every part"""
        pairs = [('card(size = fluid(20, 40)) { text("a") }', 'ui.card([ui.text("a")], {"size": ui.fluid(20, 40)})'),
                 ('card { row([for w in ["a"] { span(w) }]) }', 'ui.card([ui.row([ui.span("a")])])'),
                 ('card { text(f"${len([text("b")])}") }', 'ui.card([ui.text("1")])'),
                 ('column(id = "hours") { text("a", id = "x") }', 'ui.mark(ui.column([ui.mark(ui.text("a"), "x")]), "hours")'),
                 ('ui.table(["a"], [[1]], sortable = true)', 'ui.sortable(ui.table(["a"], [[1]]))')]
        source = "".join("print(ui.html(\"p\", %s) == ui.html(\"p\", %s))\n" % pair for pair in pairs)
        self.assertEqual(run(self.built(source)).stdout, "true\n" * len(pairs))

    def test_the_short_form_and_an_app(self):
        """web.app() for std.accounts, and web.get without it: one site; the language of an error; a page with a status"""
        source = """let app = web.app()
web.get(app, "/a", fn() => "a")
web.get("/b", fn() => web.page(page("Gone") { text("gone") }, 410))
web.run(PORT)
"""
        ask = self.serve(source, "two")
        self.assertEqual([ask("GET", "/a")[0], ask("GET", "/b")[0]], [200, 410])
        html = {"Accept": "text/html"}
        self.assertIn("Страница не найдена", ask("GET", "/x", None, html)[2])
        self.assertIn("Страница не найдена", ask("GET", "/x", None, {**html, "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"})[2])
        english = ask("GET", "/x", None, {**html, "Accept-Language": "en-US,en;q=0.9"})[2]
        self.assertIn('<html lang="en">', english)
        self.assertIn("Page not found", english)
        self.assertNotRegex(english, "[а-яё]")

    def test_names_of_the_program_are_stronger(self):
        source = 'fn text(x) { return "mine " + x }\nfn show(children) { return children }\nprint(show { text("a") })\nlet title = fn(x) => "t " + x\nprint(show { title("b") })\n'
        self.assertEqual(run(self.built(source)).stdout, "[mine a]\n[t b]\n")
        (self.dir / "bare.yus").write_text('print(text("a"))')
        self.assertIn("unknown name: text", run(SEED, "check", self.dir / "bare.yus").stdout)

    def test_the_names_are_those_of_the_library(self):
        done = run(sys.executable, ROOT / "scripts/part_names.py", "--check")
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_what_the_errors_advise(self):
        for source, said, english, russian in MISTAKES:
            (self.dir / "wrong.yus").write_text(source)
            for language, word, hint in (("en", "Hint: ", english), ("ru", "Подсказка: ", russian)):
                with self.subTest(source=source, language=language):
                    done = run(self.dir / "yumiscript", "run", self.dir / "wrong.yus", env={**os.environ, "YUMI_HINTS": "1", "YUMI_LANG": language, "YUMI_YUMIC": str(SEED)})
                    self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                    self.assertIn(said, done.stderr)
                    advice = [l for l in done.stderr.splitlines() if l.strip().startswith(word)]
                    self.assertEqual(len(advice), 1, done.stderr)
                    self.assertIn(hint, advice[0])

    def serve(self, source, name):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        program = self.built(source.replace("PORT", str(port)), name)
        with open(self.dir / (name + ".log"), "wb") as log:
            running = subprocess.Popen([str(program)], stdout=log, stderr=log, cwd=self.dir)
        self.addCleanup(lambda: (running.kill(), running.wait()))

        def ask(method, path, form=None, more={}):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            c.request(method, path, form and urllib.parse.urlencode(form), {**more, **({"Content-Type": "application/x-www-form-urlencoded"} if form else {})})
            r = c.getresponse()
            body = r.read().decode()
            c.close()
            return r.status, dict(r.getheaders()), body

        end = time.monotonic() + 30
        while True:
            try:
                ask("GET", "/")
                return ask
            except OSError:
                self.assertLess(time.monotonic(), end, "it does not listen")
                time.sleep(0.05)

    def test_the_site_of_the_document(self):
        ask = self.serve(SITE.replace("web.run()", "web.run(PORT)"), "site")
        status, headers, body = ask("GET", "/")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertIn("<title>Guest book</title>", body)
        status, headers, _ = ask("POST", "/add", {"words": "<b>tea</b> & milk"})
        self.assertEqual((status, headers["Location"]), (303, "/"))
        self.assertIn("&lt;b&gt;tea&lt;/b&gt; &amp; milk", ask("GET", "/")[2])
        self.assertEqual(ask("GET", "/nothing")[0], 404)


if __name__ == "__main__":
    unittest.main()

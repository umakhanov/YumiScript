"""ui.markdown: a text with the signs of Markdown as parts of a page or a window.
  * the usual signs, against what CommonMark says (`python3 test_markdown.py` with markdown-it-py installed compares thousands of random texts; the differences that are meant stand in _markdown.yus);
  * a text of a stranger never becomes a tag, an attribute or a script: random texts full of HTML, read by Python's HTML parser;
  * the time grows with the length only; a window (JavaScript host) draws the same as a page of a server.
Run:  cd tests/apps && python3 -m unittest test_markdown       (the last one wants Chromium and Playwright; a skip is not a pass)"""
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

import appsupport as A

ROOT = Path(__file__).resolve().parents[2]
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
PAGES = '''let cases = json.parse(files.read_text("in.json"))
var out = []
for c in cases { out.add(ui.html("x", ui.markdown(c, pictures = cli.args() == [])).split("<body>\\n")[1].split("\\n</body>")[0]) }
files.write_text("out.json", json.encode(out))
'''
KNOWN = [
    ("# One *two* #\ntext", "<h2>One <em>two</em></h2><p>text</p>"),
    ("a **b** _c_ ***d*** ~~e~~ `f <g>` snake_case_word", "<p>a <strong>b</strong> <em>c</em> <em><strong>d</strong></em> <s>e</s> <code>f &lt;g&gt;</code> snake_case_word</p>"),
    ("one\ntwo  \nthree\\\nfour", "<p>one two<br>three<br>four</p>"),
    ("- a\n- b\n  1. c\n  2. d\n- [x] e\n- [ ] f", "<ul><li>a</li><li>b<ol><li>c</li><li>d</li></ol></li><li>☑\ufe0e e</li><li>☐ f</li></ul>"),
    ("4. a\n\n   more\n5. b", "<ol start=\"4\"><li>a<p>more</p></li><li>b</li></ol>"),
    ("> a\nb\n> - c\n\nd", "<blockquote><p>a b</p><ul><li>c</li></ul></blockquote><p>d</p>"),
    ("```js\nlet a = \"<b>\"\n\n  *x*\n```\nz", "<pre><code><span>let</span> a = <span>\"&lt;b&gt;\"</span>\n\n  *x*</code></pre><p>z</p>"),
    ("```\nnever closed", "<pre><code>never closed</code></pre>"),
    ("a\n\n---\nb", "<p>a</p><hr><p>b</p>"),
    ("| A | *B* |\n|--|:-:|\n| 1 | **2** \\| 3 |\n| 4 |", "<table><thead><tr><th scope=\"col\">A</th><th scope=\"col\">B</th></tr></thead><tbody><tr><td data-label=\"A\">1</td><td data-label=\"B\"><strong>2</strong> | 3</td></tr><tr><td data-label=\"A\">4</td><td data-label=\"B\"></td></tr></tbody></table>"),
    ("[a *b*](https://x.y/z?q=1 \"t\") [c](/d) [e](mailto:f@g.h) see https://i.j/k. <https://l.m>", "<p><a href=\"https://x.y/z?q=1\" rel=\"noopener\">a <em>b</em></a> <a href=\"/d\">c</a> <a href=\"mailto:f@g.h\" rel=\"noopener\">e</a> see <a href=\"https://i.j/k\" rel=\"noopener\">https://i.j/k</a>. <a href=\"https://l.m\" rel=\"noopener\">https://l.m</a></p>"),
    ("![cat](https://x.y/cat.png) ![no](data:image/svg+xml,x)", "<p><img src=\"https://x.y/cat.png\" alt=\"cat\"> no</p>"),
    ("[a](javascript:alert(1)) [b](//evil.example) [c](data:text/html,x) [d](JaVaScRiPt:x)", "<p>a b c d</p>"),
    ("<script>alert(1)</script> <img src=x onerror=y> &amp;", "<p>&lt;script&gt;alert(1)&lt;/script&gt; &lt;img src=x onerror=y&gt; &amp;amp;</p>"),
    ("\\*a\\* \\[b\\](c)", "<p>*a* [b](c)</p>"), ("Привет, **мир**!\r\n\r\n* раз\r\n* два", "<p>Привет, <strong>мир</strong>!</p><ul><li>раз</li><li>два</li></ul>"), ("", ""),
]
ALLOWED = {"div", "p", "h2", "h3", "h4", "h5", "h6", "pre", "code", "blockquote", "hr", "br", "ol", "ul", "li", "strong", "em", "s", "a", "img", "table", "thead", "tbody", "tr", "th", "td"}


class Reader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.open = [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag not in ("hr", "br", "img"): self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open and self.open.pop() == tag, tag


class Markdown(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-md-")
        cls.addClassCleanup(held.cleanup)
        cls.dir = Path(held.name)
        cls.program = cls.built("pages", PAGES)

    @classmethod
    def built(cls, name, text):
        (cls.dir / (name + ".yus")).write_text(text, encoding="utf-8")
        done = subprocess.run(A.compiler_command(cls.dir / (name + ".yus"), cls.dir / name), capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        return cls.dir / name

    def pages(self, texts, *more, seconds=60):
        (self.dir / "in.json").write_text(json.dumps(texts))
        done = subprocess.run([self.program, *more], cwd=self.dir, capture_output=True, text=True, timeout=seconds)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads((self.dir / "out.json").read_text(encoding="utf-8"))

    def test_what_it_makes(self):
        import re
        for (text, want), page in zip(KNOWN, self.pages([t for t, _ in KNOWN])):
            with self.subTest(text): self.assertEqual(re.sub(r' class="[^"]*"', "", page), "<div>" + want + "</div>")

    def test_pictures_of_strangers_as_links(self):
        self.assertIn('<a href="https://x.y/cat.png" rel="noopener">cat</a>', self.pages(["![cat](https://x.y/cat.png)"], "links")[0])

    def test_a_stranger_gets_nothing_in(self):
        rng = random.Random(4)
        pieces = ["<script>", "</script>", "<img src=x onerror=a()>", "\" onload=\"b()", "'", "javascript:c()", "[x](", "](", ")", "![", "[", "]", "https://", "data:text/html,", "&#106;avascript:", "\x00", "\n", "\n\n", "- ", "> ", "# ", "```", "|",
                  "\n|--|--|\n", "`", "*", "__", "\\", "<https://a\" onclick=\"d()>", "</code></pre>", "<!--", "]]>", "é", "/%09/evil", "mailto:\"", " ", "\t"]
        texts = ["".join(rng.choice(pieces) for _ in range(rng.randint(1, 14))) for _ in range(6000)]
        for text, page in zip(texts, self.pages(texts)):
            reader = Reader()
            reader.feed(page)
            reader.close()
            self.assertEqual(reader.open, [], (text, page))
            for tag, attrs in reader.tags:
                self.assertIn(tag, ALLOWED, (text, page))
                self.assertLessEqual(set(attrs), {"class", "href", "src", "alt", "rel", "scope", "start", "data-label"}, (text, page))
                for name in ("href", "src"):
                    if name in attrs: self.assertRegex(attrs[name], r"^(https?://|mailto:|tel:|/(?![/\\])|#|assets/)", (text, page))

    def test_the_time_grows_with_the_length_only(self):
        self.pages([one * (60000 // len(one)) for one in ("*a", "[", "![", "`", "**a ", "> ", "- ", "_a_ ", "<https://a", "|a", "~~", "\\", "a*b ", "``a`", "https://a.b/ ", "[a](b) ", "* *", "- a\n", "|a|\n|-|\n")], seconds=30)

    def test_a_small_text_does_not_make_a_huge_table(self):
        """SEC-44: every short row was filled up to the width of the head: 24 KB made 16 million cells"""
        n = 4000
        wide, narrow = self.pages(["|a" * n + "|\n" + "|-" * n + "|\n" + "|\n" * n, "|a" * 90 + "|\n" + "|-" * 90 + "|\n" + "|\n" * n], seconds=10)
        self.assertNotIn("<table", wide)
        self.assertIn("<table", narrow)
        self.assertLess(len(narrow), 1_000_000)

    def test_a_window_draws_the_same(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError: self.skipTest("Playwright is not installed")
        if not CHROME: self.skipTest("no Chromium")
        text = "\n\n".join(t for t, _ in KNOWN if "cat.png" not in t and "never" not in t)
        (self.dir / "window.yus").write_text("let text = " + json.dumps(text, ensure_ascii=False).replace("$", "\\$") + '\nfn view() { return ui.markdown(text) }\nui.run("x", view)\n', encoding="utf-8")
        tools = subprocess.run([*A.compiler_command(ROOT / "selfhost/cli/yumiscript.yus", self.dir / "yumiscript")], capture_output=True, text=True)
        self.assertEqual(tools.returncode, 0, tools.stderr)
        made = subprocess.run([self.dir / "yumiscript", "build", self.dir / "window.yus", "--web", "-o", self.dir / "window.html"], capture_output=True, text=True, env={**os.environ, "YUMI_YUMIC": A.compiler_command("a", "b")[0]})
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        (self.dir / "server.html").write_text("<!doctype html><meta charset=utf-8>" + self.pages([text])[0], encoding="utf-8")
        look = """() => { const out = []; const walk = (e) => { for (const n of e.childNodes) { if (n.nodeType === 3) out.push(n.textContent); else if (n.tagName === "SPAN") walk(n); else { out.push("<" + n.tagName + (n.getAttribute("href") || "") + (n.start || "")); walk(n); out.push(">"); } } };
                    walk(document.querySelector("h2").parentElement); return out.reduce((all, one) => { const last = all[all.length - 1]; if (last && !/^[<>]/.test(last) && !/^[<>]/.test(one)) all[all.length - 1] = last + one; else all.push(one); return all; }, []); }"""
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
            seen = []
            for name in ("server", "window"):
                page = browser.new_page()
                page.goto((self.dir / (name + ".html")).as_uri())
                page.wait_for_selector("h2")
                seen.append(page.evaluate(look))
            browser.close()
        self.assertEqual(seen[0], seen[1])


if __name__ == "__main__":
    unittest.main()

"""std.ui: pictures that open large, before and after, a menu of commands, a light of one's own, signs that stay letters, and the pages of a person who asked for less movement.
The same parts in the page of a server and in a program for the browser.
Run:  cd tests/apps && python3 -m unittest -v test_show      (YUMI_TEST_CHROME names a Chromium)"""
import base64
import json
import re
import struct
import unittest
import urllib.request
import zlib

import test_motion as motion
from test_motion import CHROME, yumiscript, program, served, setUpModule, sync_playwright  # noqa: F401 (setUpModule builds the tools)

def png(side):
    """red and blue stripes"""
    part = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    rows = b"".join(b"\0" + b"".join(b"\xff\0\0" if x // 8 % 2 else b"\0\0\xff" for x in range(side)) for _ in range(side))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


DOT = list(png(64))
TREE = '''
let CODE = "```python3\\n# <b>note</b>\\ndef hello(n):\\n    return \\\"<img src=x onerror=alert(1)>\\\" * 12\\n```\\n\\n```\\nno language: if 1\\n```"
let KINDS = ["silk", "orb", "stars", "particles", "grid", "grain"]
fn box(i) { return ui.column([], {"height": 60 + i * 37 %% 120, "background": "#335577"}) }
fn tree() {
    return ui.column([
        ui.mark(ui.text("a \\u2733 b \\u2714 c \\u2600\\ufe0f d \\u2713 <e>"), id = "signs"),
        ui.lightbox(box(0), [ui.text("large one")], "one", "The first"), ui.lightbox(box(1), [ui.text("large two")], "two", "The second"),
        ui.mark(ui.compare(ui.column([], {"height": 100, "background": "#ff0000"}), ui.column([], {"height": 100, "background": "#0000ff"}), "How much"), id = "both"),
        ui.commands([["Prices", "#prices"], ["New chat", "#new", "begin"]], "Where to?"),
        ui.mark(ui.masonry(range(9).map(fn(i) => box(i)), 200, 12), id = "wall"),
        ui.mark(ui.skeleton(3), id = "bones"), ui.mark(ui.wave([0.2, 1, 0.5, 0.7], 0.5), id = "wave"),
        ui.mark(ui.morph(["M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z", "M4 4h16v16H4z"], 2, "#ffb86b", {"width": 100, "height": 100}), id = "morph"),
        ui.mark(ui.bend(ui.picture(%s, "red", {"width": 300, "height": 200})), id = "bend"),
        ui.mark(ui.markdown(CODE, copy = "Copy"), id = "code"),
        ui.mark(ui.column([ui.text("under"), ui.reveal(ui.text("over"))]), id = "cover"),
        ui.mark(ui.over(ui.paint([["fog", "#ff8f6b", {"size": 1.4}], ["waves", "#7aa2ff"], ["rays", "#ffd9a0"], ["rings", "#ffffff"], ["lights", "#ff00aa"], ["dots", "#00ff88", {"amount": 2}]]), [ui.text("paint")], {"height": 160}), id = "paint")
    ] + KINDS.map(fn(k) => ui.mark(ui.over(ui.backdrop(k), [ui.text(k)], {"height": 160}), id = k)) + [ui.mark(ui.text("end"), id = "end")])
}
''' % DOT


@unittest.skipUnless(sync_playwright and CHROME, "Playwright and YUMI_TEST_CHROME")
class Show(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        cls.chrome = cls.play.chromium.launch(executable_path=CHROME, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        cls.addClassCleanup(cls.chrome.close)
        server = served(program("show", f'import std.web as web\nimport std.ui as ui\n{TREE}\nlet app = web.app()\nweb.csp(app, "{motion.POLICY}")\nweb.get(app, "/", fn() => web.page(ui.html("Show", tree())))\nweb.run(app, 0)\n'))
        cls.address = server.__enter__() + "/"
        cls.addClassCleanup(server.__exit__, None, None, None)
        source = motion.W / "show_program.yus"
        source.write_text(f"import std.ui as ui\n{TREE}ui.run(\"Show\", tree)\n")
        made = yumiscript("build", source, "--web", "-o", motion.W / "show.html")
        assert made.returncode == 0, made.stdout + made.stderr

    def pages(self, **options):
        for kind, url in (("server", self.address), ("program", f"file://{motion.W}/show.html")):
            with self.subTest(page=kind):
                context = self.chrome.new_context(viewport={"width": 1000, "height": 800}, **options)
                page, wrong = context.new_page(), []
                page.on("pageerror", lambda e: wrong.append(str(e)))
                page.on("console", lambda m: wrong.append(m.text) if m.type == "error" else None)
                page.goto(url)
                page.wait_for_selector("#end", state="attached")
                yield page
                self.assertEqual(wrong, [])
                context.close()

    def test_the_parts(self):
        for page in self.pages():
            self.assertEqual(page.evaluate("document.querySelector('#signs').textContent"), "a \u2733\ufe0e b \u2714\ufe0e c \u2600\ufe0f d \u2713 <e>")
            page.click("button[aria-label='The first']")
            page.wait_for_selector("text=large one")
            page.wait_for_timeout(150)
            page.keyboard.press("ArrowRight")
            page.wait_for_selector("text=large two")
            self.assertFalse(page.is_visible("text=large one"))
            page.keyboard.press("Escape")
            page.wait_for_selector("text=large two", state="hidden")
            page.focus("#both input"), page.keyboard.press("End")
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#both')).getPropertyValue('--at')"), "100%")
            page.keyboard.press("Control+k")
            page.wait_for_selector(".cmd input:focus")
            page.keyboard.type("chat")
            self.assertEqual([page.is_visible("a:has-text('Prices')"), page.is_visible("a:has-text('New chat')")], [False, True])
            page.keyboard.press("Enter")
            page.wait_for_timeout(200)
            if page.url.startswith("http"):          # a program opens addresses outside of itself
                self.assertEqual(page.evaluate("location.hash"), "#new")
            # a wall in columns that are filled from top to bottom, nothing sticks out
            lefts = page.evaluate("[...new Set([...document.querySelectorAll('#wall > *')].map((x) => Math.round(x.getBoundingClientRect().left)))]")
            self.assertGreater(len(lefts), 2)
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#cover .rv')).opacity"), "0")
            page.hover("#cover")
            for _ in range(100):                                  # a busy machine draws it later
                page.wait_for_timeout(50)
                if page.evaluate("getComputedStyle(document.querySelector('#cover .rv')).opacity") == "1":
                    break
            self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#cover .rv')).opacity"), "1")
            self.assertEqual(page.locator("#wave > *").count(), 4)
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 1000)

    def test_code_has_colours_and_a_button(self):
        for page in self.pages():
            self.assertEqual(page.locator("#code pre").nth(0).text_content(), '# <b>note</b>\ndef hello(n):\n    return "<img src=x onerror=alert(1)>" * 12')
            self.assertEqual(page.evaluate("[...document.querySelectorAll('#code pre span[class^=s]')].map((x) => x.textContent)"), ["# <b>note</b>", "def", "hello", "return", '"<img src=x onerror=alert(1)>"', "12"])
            self.assertGreater(page.evaluate("new Set([...document.querySelectorAll('#code pre span[class^=s]')].map((x) => getComputedStyle(x).color)).size"), 4)
            self.assertEqual(page.locator("#code img, #code b").count(), 0)
            self.assertEqual(page.locator("#code [data-copy]").count(), 2)
            self.assertEqual(page.get_attribute("#code [data-copy]", "data-copy").count("\n"), 2)

    def test_a_shape_flows_and_a_picture_bends(self):
        for page in self.pages():
            shape = lambda: page.get_attribute("#morph path", "d")
            page.evaluate("document.querySelector('#morph').scrollIntoView({ block: 'center' })")
            seen = set()
            for _ in range(12):
                seen.add(shape())
                page.wait_for_timeout(120)
            self.assertGreater(len(seen), 4)
            page.hover("#bend")
            page.wait_for_selector("#bend canvas")
            page.mouse.move(5, 5)
            page.wait_for_selector("#bend canvas", state="detached")                 # at rest the graphics card is given back
        for page in self.pages(reduced_motion="reduce"):
            self.assertTrue(page.get_attribute("#morph path", "d").startswith("M12 2l3 7"))
            page.hover("#bend")
            page.wait_for_timeout(200)
            self.assertEqual(page.locator("#bend canvas").count(), 0)

    def test_words_stand_over_what_is_behind_them(self):
        for page in self.pages():
            self.assertEqual(page.evaluate("[...document.querySelectorAll('.over')].map((x) => getComputedStyle(x.firstElementChild).zIndex + getComputedStyle(x.firstElementChild).position)"), ["-1absolute"] * 7)

    def colours(self, page, name):
        """how many different colours a background shows, read from its picture on the screen"""
        page.evaluate("s => document.querySelector(s).scrollIntoView({ block: 'center' })", "#" + name)
        page.wait_for_timeout(500)
        shot = base64.b64encode(page.locator("#" + name).screenshot()).decode()
        blank = self.chrome.new_page()
        n = blank.evaluate("""async (b) => { const i = new Image(); i.src = 'data:image/png;base64,' + b; await i.decode(); const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const g = c.getContext('2d'); g.drawImage(i, 0, 0);
            const d = g.getImageData(0, 40, i.width, i.height - 40).data, s = new Set(); for (let k = 0; k < d.length; k += 4) s.add(d[k] << 16 | d[k + 1] << 8 | d[k + 2]); return s.size; }""", shot)
        blank.close()
        return n

    def test_every_living_background_shows_something_also_with_less_movement(self):
        for options in ({}, {"reduced_motion": "reduce"}):
            for page in self.pages(**options):
                for name in ("paint", "silk", "orb", "stars", "particles", "grid", "grain"):
                    with self.subTest(name=name, **options):
                        self.assertGreater(self.colours(page, name), 5)
                if options:
                    # one still picture (a second one when the size has settled), not a film
                    frames = lambda: page.evaluate("[...document.querySelectorAll('[data-living]')].map((x) => Number(x.dataset.frames))")
                    before = frames()
                    page.wait_for_timeout(800)
                    self.assertEqual(frames(), before)

    def test_a_slow_moment_does_not_make_a_picture_coarse_for_ever(self):
        for page in self.pages():
            page.evaluate("document.querySelector('#silk').scrollIntoView({ block: 'center' })")
            page.evaluate("new Promise((go) => { let n = 0; const slow = () => { const end = performance.now() + 60; while (performance.now() < end); ++n < 40 ? requestAnimationFrame(slow) : go(); }; slow(); })")
            wide = page.evaluate("(() => { const c = document.querySelector('#silk canvas'); return c.width / c.clientWidth; })()")
            self.assertGreaterEqual(wide, 0.49)

    def test_no_letter_of_a_program_is_lost_in_any_language(self):
        """difficult texts in every language, also cut in the middle as they come from a model, and a long one in a time that grows with its length"""
        samples = ["", "'", '"', '"a\\', "/*", "/* a */ b /**/ c", "<!-- x", "<a href=\"x\">don't</a> <!-- y --> z", "#a # b\n# c", "`x ${1} \n y` 'a\\'b' 0x1F 1.5e3 1..2", '"""a\n"b" """ c', "SELECT 'x' -- y\nfrom t", "\u043f\u0440\u0438\u0432\u0435\u0442(1) \U0001f600", "fn(a'b) // e", "x\\"]
        names = "yumiscript py js ts c cpp java cs go rust swift php ruby sh sql json yaml css html nothing".split()
        out = motion.run(program("code", """import std.ui as ui
import std.json as json
import std.encoding as encoding
import std.time as time
let samples = json.parse(encoding.text(encoding.unbase64(%s)))
fn words(node) { return (if "text" in node["p"] { node["p"]["text"] } else { "" }) + node["c"].map(fn(k) => words(k)).join("") }
for name in %s {
    for text in samples {
        let got = words(ui.markdown("~~~" + name + "\\n" + text + "\\n~~~"))
        if got != text { print("LOST", name, text, got) }
    }
}
let begun = time.monotonic()
for text in [range(100000).map(fn(i) => "a").join("\\""), range(100000).map(fn(i) => "a").join("/*"), range(50000).map(fn(i) => "'").join("f(1) "), "'" + range(100000).map(fn(i) => "\\\\'").join(""), range(100000).map(fn(i) => "\\\\`").join("")] { ui.markdown("~~~js\\n" + text + "\\n~~~") }
print(if time.monotonic() - begun < 20 { "in time" } else { "slow" })
""" % (json.dumps(base64.b64encode(json.dumps(samples).encode()).decode()), json.dumps(names))))
        self.assertEqual((out.returncode, out.stdout), (0, "in time\n"), out.stderr)

    def test_a_program_in_a_page_does_not_tell_the_folders_of_the_server(self):
        (motion.W / "inner.yus").write_text('import std.ui as ui\nui.run("In", fn() => ui.text(str([1][int(ui.page_address()[0:0] + "0")])))\n')
        (motion.W / "outer.yus").write_text('import std.web as web\nlet app = web.app()\nweb.program(app, "/", "inner.yus")\nweb.run(app, 0)\n')
        made = motion.run(motion.SEED, "build", motion.W / "outer.yus", "-o", motion.W / "outer", "--profile=v3", "--absolute-paths")       # as `yumiscript run` builds it
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        with served(motion.W / "outer") as address, urllib.request.urlopen(address + "/") as answer:
            page = answer.read().decode()
        code = base64.b64decode(max(re.findall("[A-Za-z0-9+/=]{1000,}", page), key=len))
        self.assertIn(b"inner.yus", code)
        self.assertNotIn(str(motion.W).encode(), code)
        self.assertNotIn(str(motion.W), page)

    def test_mistakes_have_a_clear_text(self):
        for text, said in (('ui.paint([["smoke", "#fff"]])', "smoke"), ('ui.paint([["fog", "red"]])', "colour"), ('ui.paint([["fog", "#ffffff", {"size": 99}]])', "size"), ('ui.wave([3])', "level"), ('ui.masonry([], 5)', "width"), ('ui.commands(["a"], "x")', "an item is"), ('ui.lightbox(ui.text("a"), [], "a b")', "name")):
            with self.subTest(text):
                made = motion.run(program("mistake", f"import std.ui as ui\nprint({text})\n"))
                self.assertNotEqual(made.returncode, 0)
                self.assertRegex(made.stdout + made.stderr, re.escape(said))


if __name__ == "__main__":
    unittest.main()

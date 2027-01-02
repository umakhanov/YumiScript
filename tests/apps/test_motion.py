"""The movement of std.ui: the same effects on a page of a server, in a browser program and in an Android package; what a page is without JavaScript, for a person who asked for
less movement, on paper; the content policy; the clear errors; the weight of a page.  The applications are YumiScript programs, a real browser opens them (Playwright with Chromium;
without it these tests are SKIPPED, not measured).
Run: python3 -m unittest -v test_motion   (from tests/apps)"""
import base64, json, os, re, shutil, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request, zipfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
LANDING = ROOT / "examples/reference_apps/landing"
POLICY = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; base-uri 'none'; form-action 'self'; object-src 'none'"
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
W = None

# every effect once; `tree` is what a server sends and what a program shows
TREE = '''
let FACE = ui.font("Test Face", "/none.woff2")
fn tree() {
    let box = {"width": 200, "height": 120, "background": "#335577"}
    return ui.column([
        ui.reading_bar(),
        ui.mark(ui.write(ui.title("Hello bright world", {"font": FACE})), id = "words"),
        ui.mark(ui.write(ui.heading("Letters run"), "letters"), id = "letters"),
        ui.mark(ui.write(ui.text("Typed text"), "typing"), id = "typing"),
        ui.mark(ui.flow(ui.text("Colours"), ["#7aa2ff", "#ff7ad9"]), id = "flow"),
        ui.mark(ui.hover(ui.card([ui.text("lift")], box), "lift"), id = "lift"),
        ui.mark(ui.tilt(ui.card([ui.text("tilt")], box), 10), id = "tilt"),
        ui.mark(ui.glow(ui.card([ui.text("glow")], box)), id = "glow"),
        ui.mark(ui.animate(ui.column([], box), [{"rotate": 0}, {"rotate": 90}], 1, "linear", true), id = "turn"),
        ui.mark(ui.over(ui.backdrop("silk"), [ui.text("silk")], {"height": 200}), id = "silk"),
        ui.mark(ui.over(ui.backdrop("stars"), [ui.text("stars")], {"height": 200}), id = "stars"),
        ui.over(ui.backdrop("aurora"), [ui.glass(ui.card([ui.text("glass")]))], {"height": 200}),
        ui.mark(ui.marquee(["one", "two", "three"].map(fn(w) => ui.span(w)), 10), id = "run"),
        ui.column([], {"height": 1500}),
        ui.mark(ui.appear(ui.card([ui.text("late")], box), "left", 0.1), id = "late"),
        ui.mark(ui.appear(ui.grid([ui.text("a"), ui.text("b"), ui.text("c")]), "up", stagger = 0.2), id = "list"),
        ui.column([], {"height": 1000}),
        ui.mark(ui.count_up(12345, "over ", " people", seconds = 1.5), id = "count"),
        ui.mark(ui.on_scroll(ui.column([], box), [{"opacity": 0}, {"opacity": 1}, {"opacity": 0}]), id = "scroll"),
        ui.mark(ui.parallax(ui.column([], box), 0.4), id = "slow"),
        ui.mark(ui.scenes([ui.text("first scene"), ui.text("second scene"), ui.text("third scene")]), id = "scenes"),
        ui.mark(ui.carousel(range(6).map(fn(i) => ui.card([ui.text("slide " + str(i))])), "Slides", 300), id = "slides"),
        ui.mark(ui.appear(ui.text("the end")), id = "end")
    ])
}
'''


def run(*command, **more):
    return subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=300, **more)


def setUpModule():
    global W
    if not SEED.is_file():
        raise unittest.SkipTest("bootstrap/yumic-seed is not there")
    W = Path(tempfile.mkdtemp(prefix="yumiscript-motion-"))
    unittest.addModuleCleanup(shutil.rmtree, W, True)
    for name, source in (("yumiscript", "cli/yumiscript"), ("yhp-sqlite-lib", "helpers/yhp_sqlite_lib"), ("yhp-sqlite", "helpers/yhp_sqlite")):
        made = run(SEED, "build", ROOT / f"selfhost/{source}.yus", "-o", W / name, "--profile=v3")
        assert made.returncode == 0, made.stdout + made.stderr


def yumiscript(*words, **more):
    return run(W / "yumiscript", *words, env={**os.environ, "YUMI_YUMIC": str(SEED), "HOME": str(W)}, **more)


def program(name, text):
    """a native program of this text"""
    source = W / f"{name}.yus"
    source.write_text(text)
    out = W / name
    made = yumiscript("build", source, "-o", out)
    assert made.returncode == 0, made.stdout + made.stderr
    return out


@contextmanager
def served(command, **env):
    with subprocess.Popen([command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "YUMI_PORT": "0", "YUMI_HELPER_DIR": str(W), "DATA_DIR": tempfile.mkdtemp(dir=W), **env}) as p:
        try:
            yield re.search(r"http://[\d.]+:\d+", p.stdout.readline())[0]
        finally:
            p.kill()


SERVER = '''import std.web as web
import std.ui as ui
%s
let app = web.app()
web.csp(app, "%s")
fn home(req) { return web.page(ui.html("Movement", tree(), {"page_change": "fade"})) }
fn plain(req) { return web.page(ui.html("Plain", ui.column([ui.title("Plain"), ui.card([ui.text("No movement here")])]))) }
web.get(app, "/", home)
web.get(app, "/plain", plain)
web.run(app, 0)
''' % (TREE, POLICY)


class Text(unittest.TestCase):
    """what needs no browser"""

    def said(self, line):
        source = W / "said.yus"
        source.write_text("import std.ui as ui\n" + line + "\n")
        out = W / "said"
        r = yumiscript("build", source, "-o", out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return run(out)

    def test_mistakes_have_a_clear_text_before_the_page_exists(self):
        for line, text in (('ui.appear(ui.text("a"), "sideways")', 'unknown kind "sideways", there are: '), ('ui.animate(ui.text("a"), [{"opacity": 0}])', "at least two styles"),
                           ('ui.animate(ui.text("a"), [{"opacity": 0}, {"glitter": 1}])', 'unknown style "glitter"'), ('ui.animate(ui.text("a"), {0: {"opacity": 0}, 120: {"opacity": 1}})', "from 0 to 100, not 120"),
                           ('ui.animate(ui.text("a"), [{"opacity": 0}, {"opacity": 1}], ease = "jump")', 'unknown ease "jump"'), ('ui.write(ui.column([]))', "expected a part with a text"), ('ui.hover("a")', "expected a part"),
                           ('ui.backdrop("fire")', 'unknown kind "fire"'), ('ui.backdrop("silk", ["red"])', "expected a colour like"), ('ui.scenes([ui.text("a")])', "at least two parts"), ('ui.count_up("many")', "`number` is a number"),
                           ('ui.text("a", {"font": "a\\"b"})', "not closed"), ('ui.text("a", {"width": "calc(1px"})', "not closed"), ('ui.text("a", {"color": "red/*"})', "not allowed: /*"), ('ui.font("a;b", "/a.woff2")', "letters, digits and spaces")):
            r = self.said(line)
            self.assertNotEqual(r.returncode, 0, line)
            self.assertIn(text, r.stderr + r.stdout, line)

    def test_a_value_of_a_visitor_cannot_leave_its_style(self):
        for bad in ("red;position:fixed", "red}body{display:none", "url(</style><script>", "\\\\7d", "red/*", "a(b"):
            r = self.said('ui.on_scroll(ui.text("a"), [{"color": "blue"}, {"color": "%s"}])' % bad.replace('"', '\\"'))
            self.assertNotEqual(r.returncode, 0, bad)

    def test_numbers_and_values(self):
        r = self.said('''fn shown(item) { return item["p"]["text"] }
print(shown(ui.count_up(16700000, split = " ")), shown(ui.count_up(9.5, after = " W", digits = 1)), shown(ui.count_up(0)), shown(ui.count_up(999)), shown(ui.count_up(1234.567, digits = 2)))
print(ui.gradient(["red", ["blue", 40]], 90), ui.gradient(["red", "blue"], kind = "round"))
print(ui.fade_out("sides", 80), ui.fluid(40, 120))''')
        self.assertEqual(r.stdout, "16 700 000 9.5 W 0 999 1,234.57\nlinear-gradient(90deg,red,blue 40%) radial-gradient(circle at center,red,blue)\n"
                         "linear-gradient(90deg,transparent,#000 10%,#000 90%,transparent) clamp(40px,calc(40px + 80*(100vw - 390px)/1050),120px)\n".replace("10%", "10.0%").replace("90%,t", "90.0%,t"), r.stderr)

    def test_the_new_styles(self):
        r = self.said('''let page = ui.html("a", ui.grid([ui.text("x", {"area": "a", "span": [2, 1], "move": [10, 0], "active": {"scale": 0.9}, "tablet": {"mask": ui.fade_out()}, "still": {"rotate": 5}, "inside": {"blend": "screen"}})], {"areas": ["a b", "a c"], "columns": [2, 1], "rows": ["auto", 1], "backdrop": "blur(4px)"}))
print(page)''')
        for rule in ('grid-template-areas:"a b" "a c";', "grid-template-columns:minmax(0,2fr) minmax(0,1fr);", "grid-template-rows:auto minmax(0,1fr);", "backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px);", "grid-column:span 2;grid-row:span 1;",
                     "translate:10px 0px;", ":active{scale:0.9;}", "@media(max-width:1023px){", "mask-image:linear-gradient(to bottom,#000 60%,transparent);", "@media(prefers-reduced-motion:reduce){", "rotate:5deg;", ":focus-within{mix-blend-mode:screen;}"):
            self.assertIn(rule, r.stdout, r.stderr)

    def test_a_page_without_movement_stays_light(self):
        with served(program("server", SERVER)) as address:
            plain = urllib.request.urlopen(address + "/plain").read()
            moving = urllib.request.urlopen(address + "/").read()
        for part in (b"<script", b"m-word", b".mv{", b"data-living"):
            self.assertNotIn(part, plain)
        self.assertLess(len(plain), 12000)
        self.assertLess(len(moving), 60000)

    def test_the_look_of_a_site_is_given_out_once(self):
        server = program("look", '''import std.web as web
import std.ui as ui
let app = web.app()
let LOOK = ui.look("/static/site", {"accent": "#aa0000"}, {"accent": "#ffaaaa"})
web.look(app, LOOK)
web.get(app, "/", fn(req) => web.page(ui.html("Look", ui.appear(ui.text("a")), {"look": LOOK})))
web.run(app, 0)
''')
        with served(server) as address:
            page = urllib.request.urlopen(address + "/").read().decode()
            self.assertIn('href="/static/site.css"', page)
            self.assertIn('src="/static/site.js"', page)
            self.assertLess(len(page), 1200)
            style = urllib.request.urlopen(address + "/static/site.css")
            self.assertIn("--accent:#aa0000;", style.read().decode())
            self.assertIn("ETag", style.headers)
            self.assertIn("yumiscript-theme", urllib.request.urlopen(address + "/static/site.js").read().decode())
        for line, text in (('ui.look("site")', "the beginning of an address"), ('ui.html("a", ui.text("b"), {"look": "/static/site"})', "what ui.look gives")):
            self.assertIn(text, self.said(line).stderr, line)

    def test_only_a_program_that_asks_may_stand_in_a_page(self):
        (W / "inner.yus").write_text('import std.ui as ui\nui.run("In", fn() => ui.text("inner program"))\n')
        server = program("frames", '''import std.web as web
import std.ui as ui
let app = web.app()
web.csp(app, "%s")
web.program(app, "/in", "inner.yus", {"inside": true})
web.program(app, "/alone", "inner.yus")
web.get(app, "/", fn(req) => web.page(ui.html("Frame", ui.column([ui.text("above", {"height": 3000}), ui.embed("/in", "A program", {"height": 300})]))))
web.run(app, 0)
''' % POLICY)
        with served(server) as address:
            inside, alone = (urllib.request.urlopen(address + path).headers for path in ("/in", "/alone"))
            self.assertEqual((inside["X-Frame-Options"], alone["X-Frame-Options"]), ("SAMEORIGIN", "DENY"))
            self.assertIn("frame-ancestors 'self'", inside["Content-Security-Policy"])
            self.assertIn("frame-ancestors 'none'", alone["Content-Security-Policy"])
            if CHROME and sync_playwright:
                with sync_playwright() as play:
                    chrome = play.chromium.launch(executable_path=CHROME)
                    page = chrome.new_page()
                    asked = []
                    page.on("request", lambda one: asked.append(one.url))
                    page.goto(address + "/")
                    page.wait_for_timeout(700)
                    self.assertFalse(any(one.endswith("/in") for one in asked), "the program is asked for only near the screen")
                    page.evaluate("scrollTo(0, 2600)")
                    page.frame_locator("iframe").locator("text=inner program").wait_for(timeout=20000)
                    chrome.close()

    def test_every_example_of_the_documents(self):
        blocks = {name: re.findall(r"```yumiscript native\n(.*?)\n```", (ROOT / f"docs/MOTION_{name}.md").read_text(), re.S) for name in ("EN", "RU")}
        self.assertEqual(blocks["EN"], blocks["RU"])
        for effect in ("appear", "hover", "tilt", "glow", "animate", "on_scroll", "parallax", "reading_bar", "pinned", "scenes", "write", "flow", "count_up", "marquee", "carousel", "backdrop", "over", "glass", "zoom", "video", "embed", "gradient", "fade_out", "fluid", "font"):
            self.assertTrue(any(re.search(rf"\b{effect}(?:\(| = | {{)", one) for one in blocks["EN"]), effect)
        r = self.said("let parts = [" + ",\n".join(blocks["EN"]) + "]\nprint(len(parts), len(ui.html(\"All\", parts, {\"page_change\": \"zoom\"})) > 9000)")
        self.assertEqual(r.stdout, f"{len(blocks['EN'])} true\n", r.stderr)

    def test_the_landing_page_is_yumiscript_only(self):
        kinds = {p.suffix for p in LANDING.rglob("*") if p.is_file()}
        self.assertEqual(kinds, {".yus", ".woff2", ".md"})
        for p in LANDING.rglob("*.yus"):
            text = p.read_text()
            self.assertIsNone(re.search(r"page_style|page_script|<script|<style|<div|@keyframes|querySelector", text), p)


@unittest.skipUnless(CHROME and sync_playwright, "needs Playwright and Chromium")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        cls.chrome = cls.play.chromium.launch(executable_path=CHROME, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        cls.addClassCleanup(cls.chrome.close)
        cls.server = served(program("server", SERVER))
        cls.address = cls.server.__enter__()
        cls.addClassCleanup(cls.server.__exit__, None, None, None)
        source = W / "moving.yus"
        source.write_text("import std.ui as ui\n" + TREE.replace('"/none.woff2"', '"assets/none.woff2"') + 'ui.run("Movement", tree)\n')
        cls.web, cls.apk = W / "moving.html", W / "moving.apk"
        for words in (("--web", "-o", cls.web), ("--android", "-o", cls.apk, "--id=com.example.moving", f"--key={W}/m.key")):
            made = yumiscript("build", source, *words)
            assert made.returncode == 0, made.stdout + made.stderr
        with zipfile.ZipFile(cls.apk) as z:
            z.extract("assets/index.html", W / "moving-apk")

    def pages(self):
        return {"server": self.address + "/", "browser program": f"file://{self.web}", "Android package": f"file://{W}/moving-apk/assets/index.html"}

    def open(self, url, **options):
        context = self.chrome.new_context(**{"viewport": {"width": 1000, "height": 800}, **options})
        self.addCleanup(context.close)
        page = context.new_page()
        self.problems = []
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.on("console", lambda m: self.problems.append(m.text) if m.type == "error" and "ERR_" not in m.text and "404" not in m.text and "none.woff2" not in m.text else None)
        page.goto(url)
        page.wait_for_selector("#end", state="attached")
        return page

    def style(self, page, selector, name): return page.evaluate("([s, n]) => getComputedStyle(document.querySelector(s))[n]", [selector, name])

    def until(self, page, said, *given):
        """asks again and again; wait_for_function would build a function from a text, which the content policy of the page forbids"""
        end = time.monotonic() + 15
        while not page.evaluate(said, *given):
            self.assertLess(time.monotonic(), end, said)
            page.wait_for_timeout(40)

    def into_view(self, page, selector):
        page.evaluate("s => document.querySelector(s).scrollIntoView({ block: 'center' })", selector)

    def test_every_effect_on_all_three_kinds_of_page(self):
        for kind, url in self.pages().items():
            with self.subTest(page=kind):
                page = self.open(url)
                self.until(page, "document.documentElement.classList.contains('moves')")
                # text: words stay words, letters keep the whole text for a screen reader
                self.assertEqual(page.inner_text("#words"), "Hello bright world")
                self.assertEqual(page.locator("#words .wd").count(), 3)
                self.assertEqual(page.inner_text("#letters .unseen"), "Letters run")
                self.assertEqual(page.locator("#letters [aria-hidden=true] .wd").count(), 10)
                self.until(page, "getComputedStyle(document.querySelector('#words .wd:last-child')).opacity === '1'")
                # what is not in sight waits, and begins when it is
                self.assertEqual(self.style(page, "#late", "opacity"), "0")
                self.into_view(page, "#late")
                self.until(page, "getComputedStyle(document.querySelector('#late')).opacity === '1'")
                self.into_view(page, "#list")
                self.until(page, "[...document.querySelectorAll('#list > *')].every((x) => getComputedStyle(x).opacity === '1')")
                self.into_view(page, "#count")
                self.until(page, "/^over [0-9,]+ people$/.test(document.querySelector('#count').textContent) && document.querySelector('#count').textContent !== 'over 12,345 people'")
                self.until(page, "document.querySelector('#count').textContent === 'over 12,345 people'")
                # the scroll position: in the middle of the screen the middle style, near its edge the first one
                self.into_view(page, "#scroll")
                self.until(page, "Number(getComputedStyle(document.querySelector('#scroll')).opacity) > 0.93")
                page.evaluate("scrollBy(0, -360)")
                self.until(page, "Number(getComputedStyle(document.querySelector('#scroll')).opacity) < 0.35")
                before = page.evaluate("document.querySelector('#slow').style.getPropertyValue('--y')")
                page.evaluate("scrollBy(0, 300)")
                self.until(page, "(b) => document.querySelector('#slow').style.getPropertyValue('--y') !== b", before)
                # three scenes while the page stands still
                for i, name in enumerate(("first", "second", "third")):
                    page.evaluate("(i) => { const p = document.querySelector('#scenes'); scrollTo(0, p.offsetTop + (p.offsetHeight - innerHeight) * (i + 0.5) / 3); }", i)
                    self.until(page, "(n) => document.querySelector('#scenes [data-scene=now]').textContent.startsWith(n)", name)
                    self.assertLess(abs(page.evaluate("document.querySelector('#scenes .hold').getBoundingClientRect().top")), 2)
                    self.until(page, "getComputedStyle(document.querySelector('#scenes [data-scene=now]')).opacity === '1'")
                # the buttons of the carousel
                self.into_view(page, "#slides")
                page.click("#slides button[aria-label=Next]")
                self.until(page, "document.querySelector('#slides .turn').scrollLeft > 200")
                self.assertGreater(page.evaluate("Number(getComputedStyle(document.querySelector('.rb')).transform.split('(')[1].split(',')[0])"), 0.5)
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 1000)
                self.assertEqual(self.problems, [])

    def test_the_mouse(self):
        for kind, url in self.pages().items():
            with self.subTest(page=kind):
                page = self.open(url)
                self.into_view(page, "#lift")
                page.wait_for_timeout(300)
                page.hover("#lift")
                self.until(page, "getComputedStyle(document.querySelector('#lift')).translate.startsWith('0px -')")
                box = page.locator("#tilt").bounding_box()
                page.mouse.move(box["x"] + box["width"] - 5, box["y"] + box["height"] / 2)
                self.until(page, "Number.parseFloat(document.querySelector('#tilt').style.getPropertyValue('--ty')) > 8")
                page.mouse.move(2, 2)
                self.until(page, "document.querySelector('#tilt').style.getPropertyValue('--ty') === '0deg'")
                self.assertTrue(page.evaluate("document.querySelector('#glow').style.getPropertyValue('--mx').endsWith('px')"))

    def test_backgrounds_are_drawn_only_in_sight(self):
        for kind, url in self.pages().items():
            with self.subTest(page=kind):
                page = self.open(url)
                # a machine without WebGL shows the still colours in place of the silk (Firefox here); the stars need none
                kind = "#silk" if page.evaluate("document.createElement('canvas').getContext('webgl') !== null") else "#stars"
                frames = f"document.querySelector('{kind} [data-living]').dataset.frames"
                self.into_view(page, kind)
                self.until(page, f"Number({frames}) > 3")
                # the stars begin a moment after they have come into sight
                self.into_view(page, "#stars")
                for _ in range(40):
                    shades = page.evaluate("""() => new Promise((done) => requestAnimationFrame(() => { const c = document.querySelector('#stars canvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i]) n++; done(n); }))""")
                    if shades > 50:
                        break
                    page.wait_for_timeout(100)
                self.assertGreater(shades, 50)
                page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
                page.wait_for_timeout(1200)
                still = page.evaluate(frames)
                page.wait_for_timeout(400)
                self.assertEqual(page.evaluate(frames), still)

    def test_a_list_can_be_read_on_a_dark_page(self):
        """the engine of Safari drew its own white field under the white words of the page"""
        source = W / "dark.yus"
        source.write_text('import std.ui as ui\nui.run("Dark", fn() => ui.choice("Tea", ["Sencha", "Assam"], "Assam", fn(x) => null), {"background": "#06070b", "surface": "#0e1118", "text": "#eef3f8"})\n')
        made = yumiscript("build", source, "--web", "-o", W / "dark.html")
        self.assertEqual(made.returncode, 0, made.stderr)
        page = self.chrome.new_page(viewport={"width": 400, "height": 300})
        self.addCleanup(page.close)
        page.goto(f"file://{W}/dark.html")
        page.wait_for_selector("select")
        self.assertEqual(self.style(page, ":root", "colorScheme"), "dark")
        picture = base64.b64encode(page.locator("select").screenshot()).decode()
        page.goto("about:blank")
        light = page.evaluate("""async (s) => { const i = new Image(); i.src = 'data:image/png;base64,' + s; await i.decode(); const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const g = c.getContext('2d');
            g.drawImage(i, 0, 0); const d = g.getImageData(0, 0, c.width, c.height).data; let n = 0, w = 0; for (let k = 0; k < d.length; k += 4) { n += d[k] > 200; w += d[k] < 40; } return [n / d.length * 4, w / d.length * 4]; }""", picture)
        self.assertGreater(light[0], 0.005)                                    # the words
        self.assertGreater(light[1], 0.8)                                      # and the dark field under them

    def hidden(self, page):
        """texts that nobody could read"""
        return page.evaluate("""() => [...document.querySelectorAll('h1,h2,p,span')].filter((e) => { if (!e.textContent.trim() || e.closest('.unseen')) return false; for (let x = e; x; x = x.parentElement) { const s = getComputedStyle(x); if (s.opacity === '0' || s.visibility === 'hidden' || s.display === 'none') return true; } return false; }).map((e) => e.textContent)""")

    def test_nothing_is_hidden_without_javascript_with_less_movement_or_on_paper(self):
        page = self.open(self.address + "/", java_script_enabled=False)
        page.wait_for_timeout(2500)
        for text in ("late", "the end", "first scene", "third scene", "over 12,345 people"):
            self.assertTrue(page.locator(f"text={text}").first.is_visible(), text)
        for kind, url in self.pages().items():
            with self.subTest(page=kind):
                page = self.open(url, reduced_motion="reduce")
                page.wait_for_timeout(300)
                self.assertEqual(self.hidden(page), [])
                self.assertFalse(page.evaluate("document.documentElement.classList.contains('moves')"))
                self.assertEqual(page.evaluate("document.getAnimations().length"), 0)
                self.assertLess(page.locator("#scenes").bounding_box()["height"], 400)
                page = self.open(url)
                page.emulate_media(media="print")
                self.assertEqual(self.style(page, "#late", "opacity"), "1")
                self.assertEqual(self.problems, [])

    def test_the_end_of_a_page_is_always_reached(self):
        page = self.open(self.address + "/")
        page.wait_for_timeout(300)
        page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
        self.until(page, "getComputedStyle(document.querySelector('#end')).opacity === '1'")
        self.assertEqual(page.evaluate("document.querySelectorAll('[data-wait]:not([data-again])').length"), 0)

    def test_a_program_that_changes_keeps_its_movement(self):
        source = W / "changing.yus"
        source.write_text('''import std.ui as ui
var n = 0
fn view() {
    ui.page_change("slide")
    if ui.place() == "next" { return ui.column([ui.write(ui.title("Second place")), ui.button("Back", fn() { ui.go("") })]) }
    return ui.column([ui.button("Add", fn() { n = n + 1 }), ui.button("Go", fn() { ui.go("next") }), ui.column(range(n).map(fn(i) => ui.appear(ui.text("line " + str(i)), "blur"))), ui.text("n is " + str(n))])
}
ui.run("Changing", view)
''')
        out = W / "changing.html"
        made = yumiscript("build", source, "--web", "-o", out)
        self.assertEqual(made.returncode, 0, made.stderr)
        page = self.chrome.new_page()
        self.addCleanup(page.close)
        problems = []
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.goto(f"file://{out}")
        for i in range(3):
            page.click("text=Add")
            self.until(page, "(i) => { const all = document.querySelectorAll('.in-blur'); return all.length === i + 1 && getComputedStyle(all[i]).opacity === '1'; }", i)
        page.click("text=Go")
        page.wait_for_selector("h1 >> text=Second")
        page.wait_for_timeout(700)
        page.click("text=Back")
        page.wait_for_selector("text=n is 3")
        self.assertEqual(problems, [])


    def test_a_film_plays_in_sight_only(self):
        folder = ROOT / "tests/fixtures/ui/moving"
        server = program("films", '''import std.web as web
import std.ui as ui
let app = web.app()
web.csp(app, "%s")
web.static(app, "/files", "%s")
web.get(app, "/", fn(req) => web.page(ui.html("Film", ui.column([ui.video("/files/film.webm", "Colours"), ui.column([], {"height": 3000})]))))
web.run(app, 0)
''' % (POLICY, folder / "assets"))
        out = W / "film.html"
        made = yumiscript("build", folder / "moving.yus", "--web", "-o", out)
        self.assertEqual(made.returncode, 0, made.stderr)
        with served(server) as address:
            # Safari plays no film of a server that does not give pieces
            whole = (folder / "assets/film.webm").read_bytes()
            for asked, status, answer, place in (("bytes=0-1", 206, whole[:2], f"bytes 0-1/{len(whole)}"), ("bytes=100-", 206, whole[100:], f"bytes 100-{len(whole) - 1}/{len(whole)}"), ("bytes=-5", 206, whole[-5:], f"bytes {len(whole) - 5}-{len(whole) - 1}/{len(whole)}"),
                                                 ("bytes=5-9999999", 206, whole[5:], f"bytes 5-{len(whole) - 1}/{len(whole)}"), ("bytes=9-3", 200, whole, None), ("bytes=0-1,4-5", 200, whole, None), ("pages=1-2", 200, whole, None), ("bytes=x-", 200, whole, None)):
                with urllib.request.urlopen(urllib.request.Request(address + "/files/film.webm", headers={"Range": asked})) as r:
                    self.assertEqual((r.status, r.read(), r.headers["Content-Range"], r.headers["Accept-Ranges"]), (status, answer, place, "bytes"), asked)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(urllib.request.Request(address + "/files/film.webm", headers={"Range": "bytes=9999999-"}))
            self.assertEqual((caught.exception.code, caught.exception.headers["Content-Range"]), (416, f"bytes */{len(whole)}"))
            caught.exception.close()
            tag = urllib.request.urlopen(address + "/files/film.webm").headers["ETag"]
            for known, status in ((tag, 206), ('"another"', 200)):
                with urllib.request.urlopen(urllib.request.Request(address + "/files/film.webm", headers={"Range": "bytes=0-1", "If-Range": known})) as r:
                    self.assertEqual(r.status, status)
            for url in (address + "/", f"file://{out}"):
                page = self.chrome.new_page()
                self.addCleanup(page.close)
                page.goto(url)
                playing = "(() => { const v = document.querySelector('video'); return v && !v.paused && v.muted && v.currentTime > 0.2 && v.videoWidth === 160; })()"
                self.until(page, playing)
                page.evaluate("scrollTo(0, 99999)")
                self.until(page, "document.querySelector('video').paused === true")
                page.evaluate("scrollTo(0, 0)")
                self.until(page, playing)

    def test_one_page_of_a_server_gives_way_to_the_next(self):
        server = program("change", '''import std.web as web
import std.ui as ui
let app = web.app()
web.csp(app, "%s")
fn page(name, to, more) { return web.page(ui.html(name, ui.column([ui.title(name), ui.link("On", to)]), more)) }
web.get(app, "/", fn(req) => page("One", "/two", {"page_change": "slide"}))
web.get(app, "/two", fn(req) => page("Two", "/three", {"page_change": "slide"}))
web.get(app, "/three", fn(req) => page("Three", "/", {}))
web.run(app, 0)
''' % POLICY)
        with served(server) as address:
            for less in ("no-preference", "reduce"):
                context = self.chrome.new_context(reduced_motion=less)
                self.addCleanup(context.close)
                page = context.new_page()
                page.add_init_script("""addEventListener("pagereveal", (e) => { window.moved = Boolean(e.viewTransition); if (e.viewTransition) e.viewTransition.ready.then(() => { window.names = document.getAnimations().map((a) => a.animationName); }); });""")
                page.goto(address + "/")
                page.click("a")
                page.wait_for_selector("h1 >> text=Two")
                if not page.evaluate("'onpagereveal' in window"):               # Firefox has no movement between two pages of a server yet: the next one simply opens
                    page.click("a")
                    page.wait_for_selector("h1 >> text=Three")
                    continue
                self.until(page, "window.moved !== undefined")
                self.assertEqual(page.evaluate("window.moved"), less == "no-preference")
                if less == "no-preference":
                    self.until(page, "window.names !== undefined")
                    self.assertLessEqual({"m-out", "m-new"}, set(page.evaluate("window.names")))
                page.click("a")                                 # the third page does not take part
                page.wait_for_selector("h1 >> text=Three")
                self.until(page, "window.moved !== undefined")
                self.assertFalse(page.evaluate("window.moved"))


@unittest.skipUnless(shutil.which("Xvfb") and os.geteuid() == 0, "needs Xvfb and root (a private mount namespace)")
class Window(unittest.TestCase):
    def test_the_movement_in_a_window_of_the_system(self):
        tools = os.environ.get("YUMI_UI_ROOT", "")
        if not (tools and Path(tools, "usr/bin/xdotool").exists()):
            self.skipTest("YUMI_UI_ROOT has no WebKitGTK / xdotool")
        out = W / "moving"
        made = yumiscript("build", ROOT / "tests/fixtures/ui/moving/moving.yus", "--desktop", "-o", out)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        picture = Path(os.environ.get("YUMI_UI_PICTURES", W)) / "desktop-moving.png"
        r = run("unshare", "-m", "--propagation", "private", shutil.which("python3"), Path(__file__).resolve().parent / "ui_desktop_case.py", tools, out, "moving", picture)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout.splitlines()[-1])
        self.assertTrue(got["window"], got)
        self.assertGreater(got["places"], 4, got)
        self.assertGreater(got["silk_colors"], 100, got)
        self.assertEqual(got["before"], 0, got)
        self.assertGreater(got["after"], 30000, got)
        self.assertTrue(got["film_moves"], got)
        self.assertEqual(got["exit"], 0, got)
        print("window:", {k: got[k] for k in ("places", "silk_colors", "film_moves", "after")}, end=" ... ", flush=True)


@unittest.skipUnless(CHROME and sync_playwright, "needs Playwright and Chromium")
class Landing(unittest.TestCase):
    def test_the_landing_page(self):
        built = yumiscript("build", LANDING / "src/main.yus", "-o", W / "landing")
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        with served(W / "landing", APP_ROOT=str(LANDING)) as address, sync_playwright() as play:
            chrome = play.chromium.launch(executable_path=CHROME, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            for width in (1440, 768, 390, 360):
                page = chrome.new_page(viewport={"width": width, "height": 844})
                problems = []
                page.on("pageerror", lambda e: problems.append(str(e)))
                page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
                page.goto(address)
                for y in range(0, page.evaluate("document.documentElement.scrollHeight"), 600):
                    page.evaluate("y => scrollTo(0, y)", y)
                    page.wait_for_timeout(40)
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                self.assertEqual(problems, [], width)
                if width == 1440:
                    page.fill("input[name=name]", "A")
                    page.fill("input[name=email]", "nobody")
                    page.click("text=Записаться в очередь")
                    page.wait_for_selector("text=Проверьте адрес почты")
                    page.fill("input[name=name]", "Анна")
                    page.fill("input[name=email]", "anna@example.com")
                    page.click("text=Записаться в очередь")
                    page.wait_for_selector("text=Вы в очереди")
                page.close()
            chrome.close()

    def test_the_template(self):
        made = run(SEED, "build", ROOT / "selfhost/ypm/main.yus", "-o", W / "yumiscript-ypm", "--profile=v3")
        self.assertEqual(made.returncode, 0, made.stderr)
        env = {**os.environ, "YUMI_YUMIC": str(SEED), "HOME": str(W), "YUMI_TEMPLATES": str(ROOT / "yumiscript_core/templates"), "YUMI_HELPER_DIR": str(W)}
        made = run(W / "yumiscript", "init", "mypage", "--template", "landing", cwd=W, env=env)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        self.assertLess(len((W / "mypage/src/page.yus").read_text().split("\n")), 75)
        built = run(W / "yumiscript", "build", "src/main.yus", "-o", W / "mypage/site", cwd=W / "mypage", env=env)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        with served(W / "mypage/site", YUMI_DB=str(W / "mypage.sqlite")) as address, sync_playwright() as play:
            chrome = play.chromium.launch(executable_path=CHROME)
            page = chrome.new_page(viewport={"width": 390, "height": 844})
            page.goto(address)
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            page.fill("input[name=email]", "anna@example.com")
            page.click("text=Write to me")
            page.wait_for_selector("text=Your address is saved")
            chrome.close()


if __name__ == "__main__":
    unittest.main()

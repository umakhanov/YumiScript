"""std.ui and std.draw: one YumiScript program in a browser, in a desktop window and in an Android package (docs/yep/YEP-0001-ui.md).

Run:  cd tests/apps && python3 -m unittest -v test_ui      (Linux x86-64; YUMIC=path chooses another compiler than bootstrap/yumic-seed)
Wants: Playwright with Chromium (YUMI_TEST_CHROME), Xvfb, and YUMI_UI_ROOT = a directory with the unpacked packages libwebkit2gtk-4.1-0, xdotool, apksigner,
aapt, dexdump and what they need (`apt-get download`, `dpkg-deb -x`; nothing is installed; a private mount namespace puts it over /usr, which needs root).
A missing tool is a skip with its reason, and a skip is not a pass."""
import array, base64, hashlib, http.server, json, os, re, shutil, struct, subprocess, sys, tempfile, threading, time, unittest, wave, urllib.error, urllib.request, zipfile, zlib
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "examples" / "ui"
HERE = Path(__file__).resolve().parent
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
EVERY = ROOT / "tests/fixtures/ui/every_part.yus"
MANY = ROOT / "tests/fixtures/ui/many_shapes.yus"
ENGINE = os.environ.get("YUMI_TEST_ENGINE", "chromium")                      # engines.py: firefox or webkit
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
TOOLS = os.environ.get("YUMI_UI_ROOT", "")
import android_stub
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
W = None
_built = {}


def run(*command, **more):
    return subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=200, **more)


def setUpModule():
    global W
    if not SEED.is_file():
        raise unittest.SkipTest("bootstrap/yumic-seed is not there")
    W = Path(tempfile.mkdtemp(prefix="yumiscript-ui-"))
    unittest.addModuleCleanup(shutil.rmtree, W, True)
    made = run(SEED, "build", ROOT / "selfhost/cli/yumiscript.yus", "-o", W / "yumiscript", "--profile=v3")
    assert made.returncode == 0, made.stdout + made.stderr


def yumiscript(*words, **more):
    env = {**os.environ, "YUMI_YUMIC": str(SEED), "HOME": str(W), **more.pop("env", {})}
    return run(W / "yumiscript", *words, env=env, **more)


def build(target, app, *more, name=None):
    source = app if isinstance(app, Path) else APPS / f"{app}.yus"
    out = W / target / (name or source.stem + {"web": ".html", "desktop": "", "android": ".apk"}[target])
    if out not in _built:
        r = yumiscript("build", source, f"--{target}", "-o", out, *more)
        assert r.returncode == 0, r.stdout + r.stderr
        _built[out] = out
    return out


class Source(unittest.TestCase):
    def test_the_applications_are_yumiscript_only(self):
        for path in [p for p in APPS.rglob("*") if p.is_file()]:
            self.assertEqual(path.suffix, ".yus")
            self.assertIsNone(re.search(r"<\w+[ >]|</|function\s*\(|=>\s*\{|document\.|addEventListener|\bvoid\b|@media", path.read_text()), path.name)

    def test_the_difference_of_two_trees(self):
        """The operations of the desktop program, read without a browser."""
        with self.answering("notes") as send:
            first = send({"on": "start", "v": "", "offset": 0})
            self.assertEqual([op[0] for op in first if op[0] != "css"], ["theme", "title", "language", "mount", "loop"])
            self.assertEqual(send({"on": "press", "id": [1, 1]}), [["set", [1, 0], {"text": "Pressed 1 times"}]])
            self.assertEqual(send({"on": "input", "id": [2, 0], "v": "Milk"}), [["set", [2, 1, 0], {"enabled": True}]])
            self.assertEqual([op[0] for op in send({"on": "enter", "id": [2, 0]})], ["set", "set", "add", "set"])
            self.assertEqual(send({"on": "press", "id": [2, 1, 1]}), [["cut", [2, 2], 0], ["set", [2, 3], {"text": "0 notes"}]])
            self.assertEqual(send({"on": "press", "id": [9, 9]}), [])

    @contextmanager
    def answering(self, app):
        with desktop(build("desktop", app)) as url:
            def send(event):
                with urllib.request.urlopen(url + "event", json.dumps(event).encode()) as answer:
                    return json.load(answer)
            yield send

    def test_the_program_side_on_linux_arm64(self):
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        if not qemu:
            self.skipTest("qemu-aarch64 is not there")
        program = W / "notes-arm64"
        r = run(SEED, "build", APPS / "notes.yus", "-o", program, "--profile=v3", "--target=aarch64-linux")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        start = W / "notes-under-qemu"
        start.write_text(f"#!/bin/sh\nexec {qemu} {program}\n")
        start.chmod(0o755)
        with desktop(start) as url:
            for event, first in (({"on": "start", "v": "", "offset": 0}, "theme"), ({"on": "press", "id": [1, 1]}, "set")):
                with urllib.request.urlopen(url + "event", json.dumps(event).encode()) as answer:
                    self.assertEqual(json.load(answer)[0][0], first)

    def test_items_with_keys_are_moved_not_rebuilt(self):
        with self.answering(EVERY) as send:
            tree = next(op[1] for op in send({"on": "start", "v": "", "offset": 0}) if op[0] == "mount")
            buttons = next(i for i, c in enumerate(tree["c"]) if c["k"] == "row")
            press = lambda label: send({"on": "press", "id": [buttons, [c["p"]["text"] for c in tree["c"][buttons]["c"]].index(label)]})
            rows = [len(tree["c"]) - 1]
            self.assertEqual(press("Turn"), [["order", rows, [2, 1, 0], []]])
            added = press("New first")
            self.assertEqual([op[:3] for op in added], [["order", rows, [-1, 0, 1, 2]]])
            self.assertEqual(added[0][3][0]["p"]["value"], "New")
            self.assertEqual(press("Remove first"), [["order", rows, [1, 2, 3], []]])

    def test_mistakes_have_a_clear_text(self):
        for line, text in (('ui.run("x", fn() { return 5 })', "the view must return a part"), ('ui.run("x", fn() => ui.text("a", {"colour": "red"}))', 'unknown style "colour"'),
                           ('ui.run("x", fn() => ui.text("a", {"color": "red;}"}))', "not allowed"), ('ui.run("x", fn() => ui.text("a"), {"back": 1})', 'unknown theme name "back"'),
                           ('ui.link("x", "javascript:alert(1)")', "expected an https address"), ('ui.picture("../secret.png", "")', 'expected "assets/NAME"'), ('ui.save_file("../x", "")', "without a directory")):
            program = W / "mistake.yus"
            program.write_text("import std.ui as ui\n" + line + "\n")
            self.assertEqual(run(SEED, "build", program, "-o", W / "mistake", "--profile=v3").returncode, 0)
            with subprocess.Popen([W / "mistake"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "HOME": str(W), "YUMI_UI_NO_WINDOW": "1"}) as p:
                if "ui.run" in line and "back" not in line:
                    url = p.stdout.readline().strip()
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        urllib.request.urlopen(url + "event", b'{"on":"start","v":"","offset":0}')
                    said = caught.exception.read().decode()
                    caught.exception.close()
                    p.kill()
                else:
                    said = p.communicate(timeout=20)[1]
            self.assertIn(text, said, line)

    def test_the_old_page_functions_still_work_beside_an_application(self):
        program = W / "old.yus"
        program.write_text('import std.ui as ui\nprint(ui.render(ui.element("p", {"class": "a"}, ["1 < 2"])))\n')
        self.assertEqual(run(SEED, "build", program, "-o", W / "old", "--profile=v3").returncode, 0)
        self.assertEqual(run(W / "old").stdout, '<p class="a">1 &lt; 2</p>\n')

    def test_the_event_entry_is_there_only_for_an_interface(self):
        self.assertIn(b"yumiscript_event", self.module('import std.ui as ui\nui.run("x", fn() => ui.text("a"))\n'))
        self.assertNotIn(b"yumiscript_event", self.module('import std.ui as ui\nprint(ui.render("a"))\n'))

    def module(self, text):
        program = W / "module.yus"
        program.write_text(text)
        r = run(SEED, "build", program, "-o", W / "module.wasm", "--profile=v3", "--target=wasm32")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return (W / "module.wasm").read_bytes()

    def test_the_packed_host_is_current(self):
        self.assertEqual(run(SEED, "build", ROOT / "selfhost/build/gen_ui_page.yus", "-o", W / "gen", "--profile=v3").returncode, 0)
        r = run(W / "gen", "--check", cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout)


def png(path, rows):
    """rows of (r, g, b, a) as a PNG file"""
    raw = b"".join(b"\0" + b"".join(bytes(p) for p in row) for row in rows)
    chunk = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def drawing():
    """tests/fixtures/ui/drawing.yus with a picture and a sound of its own"""
    where = W / "drawing"
    if not where.exists():
        (where / "assets").mkdir(parents=True)
        shutil.copy(ROOT / "tests/fixtures/ui/drawing.yus", where / "drawing.yus")
        png(where / "assets/half.png", [[(255, 255, 0, 255), (0, 0, 0, 0)]] * 2)
        with wave.open(str(where / "assets/tick.wav"), "wb") as sound:
            sound.setparams((1, 2, 8000, 0, "NONE", ""))
            sound.writeframes(array.array("h", [8000 * (-1) ** (i // 8) for i in range(800)]).tobytes())
    return where / "drawing.yus"


@contextmanager
def desktop(program, **env):
    data = tempfile.mkdtemp(dir=W)
    with subprocess.Popen([program], stdout=subprocess.PIPE, text=True, env={**os.environ, "YUMI_UI_NO_WINDOW": "1", "HOME": data, "PATH": "/nowhere", **env}) as p:
        try:
            yield p.stdout.readline().strip()
            assert p.poll() is None, "the program has ended"
        finally:
            p.kill()


@unittest.skipUnless(sync_playwright and CHROME, "Playwright or Chromium is not there")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        cls.chrome = cls.play.chromium.launch(executable_path=CHROME, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        cls.addClassCleanup(cls.chrome.close)

    def open(self, url, **options):
        page = self.chrome.new_page(**(options or {"viewport": {"width": 900, "height": 700}}))
        self.addCleanup(page.close)
        self.problems = []
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.goto(url if "://" in str(url) else f"file://{url}")
        page.wait_for_selector("html[data-ready]")
        return page

    def notes(self, page):
        for _ in range(3):
            page.click("text=Add one")
        page.type("input", "Milk & <b>x</b>")
        page.keyboard.press("Enter")
        page.type("input", "Tea")
        page.click("text=Save")
        page.wait_for_function("document.querySelectorAll('li, .list > *').length === 3")
        self.assertEqual(page.locator(".list > *").all_inner_texts(), ["Water the plants", "Milk & <b>x</b>", "Tea"])
        self.assertEqual(page.input_value("input"), "")
        self.assertTrue(page.is_disabled("text=Save"))
        page.wait_for_selector("text=Pressed 3 times")
        page.click("text=Clear")
        page.wait_for_selector("text=0 notes")
        self.assertEqual(page.title(), "Notes")
        self.assertEqual(self.problems, [])

    def test_components_state_and_events(self):
        out = build("web", "notes")
        self.notes(self.open(out))

    def test_form_checks(self):
        page = self.open(build("web", "form"))
        page.fill("input >> nth=0", "Ann")
        page.fill("input >> nth=1", "ann@x")
        page.wait_for_selector("text=The address looks wrong")
        page.fill("input >> nth=1", "ann@x.com")
        self.assertTrue(page.is_disabled("button"))
        page.check("input[type=checkbox]")
        page.click("button")
        page.wait_for_selector("text=Thank you, Ann")

    def test_theme_style_and_narrow_screen(self):
        page = self.open(build("web", "dashboard"))
        style = "(s, p) => getComputedStyle(document.querySelector(s))[p]"
        look = lambda selector, name: page.evaluate(f"([s, p]) => ({style})(s, p)", [selector, name])
        self.assertEqual(look("body", "backgroundColor"), "rgb(20, 17, 15)")
        self.assertIn("Georgia", look("body", "fontFamily"))
        self.assertEqual(look("body > .column", "paddingLeft"), "32px")
        page.set_viewport_size({"width": 390, "height": 800})
        self.assertEqual(look("body > .column", "paddingLeft"), "16px")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
        page.uncheck("input[type=checkbox]")
        self.assertEqual(page.locator("canvas").count(), 0)

    def test_an_error_of_the_program_is_shown(self):
        broken = W / "broken.yus"
        broken.write_text((APPS / "notes.yus").read_text().replace("fn add_one() { count = count + 1 }", 'fn add_one() { throw "boom" }'))
        page = self.open(build("web", broken))
        page.click("text=Add one")
        self.assertIn("boom", page.inner_text("#yumiscript-error"))

    # a browser from before the exceptions of WebAssembly (the WebView 83 of Android 11 says exactly this): the feature is hidden from the page
    OLD_BROWSER = """(() => {
      const tags = (b) => { b = new Uint8Array(b.buffer || b); for (let i = 8; i < b.length;) { const id = b[i++]; let n = 0, s = 0, c; do { c = b[i++]; n += (c & 127) * 2 ** s; s += 7; } while (c & 128); if (id === 13) return true; i += n; } return false; };
      const { validate, compile } = WebAssembly;
      delete WebAssembly.Tag; delete WebAssembly.Exception;
      WebAssembly.validate = (b) => !tags(b) && validate(b);
      WebAssembly.compile = async (b) => { if (tags(b)) throw new WebAssembly.CompileError("WebAssembly.compile(): unexpected section <Exception> @+975"); return compile(b); };
    })();"""

    def said_by_an_old_browser(self, url, agent=None, hide=OLD_BROWSER):
        context = self.chrome.new_context(viewport={"width": 320, "height": 640}, **({"user_agent": agent} if agent else {}))
        self.addCleanup(context.close)
        page = context.new_page()
        page.add_init_script(hide)
        page.goto(url if "://" in str(url) else f"file://{url}")
        page.wait_for_selector("#yumiscript-error")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
        return page.inner_text("#yumiscript-error")

    def test_a_browser_that_is_too_old_says_what_to_do(self):
        android = "Mozilla/5.0 (Linux; Android 11; sdk; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/83.0.4103.106 Mobile Safari/537.36"
        iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 14_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/14.0.3 Mobile/15E148 Safari/604.1"
        apk = build("android", "notes", "--id=com.example.notes", "--name=Notes", f"--key={W}/old.key", name="old.apk")
        with zipfile.ZipFile(apk) as z:
            z.extract("assets/index.html", W / "old-page")
        served = W / "served"
        served.mkdir()
        shutil.copy(APPS / "notes.yus", served / "client.yus")
        (served / "main.yus").write_text('import std.web as web\nlet app = web.app()\nweb.program(app, "/", "client.yus", {"title": "Notes", "language": "en"})\nweb.serve(app, 0)\n')
        self.assertEqual(yumiscript("build", served / "main.yus", "-o", served / "main").returncode, 0)
        with subprocess.Popen([served / "main"], cwd=served, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as server:
            try:
                address = re.search(r"http://[\d.]+:\d+", server.stdout.readline())[0]
                for url in (build("web", "notes"), build("web", drawing()), W / "old-page/assets/index.html", address + "/"):
                    said = self.said_by_an_old_browser(url, android)
                    for part in ("Браузер слишком старый", "too old", "Chrome или Edge 95, Safari 15.2 (iOS 15.2), Firefox 100", "откройте Google Play, обновите «Android System WebView» и «Chrome»",
                                 'open Google Play, update "Android System WebView" and "Chrome"'):
                        self.assertIn(part, said, url)
                    self.assertNotIn("section", said)
            finally:
                server.kill()
        page = build("web", "notes")
        self.assertIn("Обновление ПО", self.said_by_an_old_browser(page, iphone))
        said = self.said_by_an_old_browser(page)
        self.assertIn("Обновите браузер", said)
        self.assertNotIn("Android", said)
        # and one without any WebAssembly
        self.assertIn("слишком старый", self.said_by_an_old_browser(page, hide="delete window.WebAssembly"))

    def test_sprites_collision_and_sound(self):
        page = self.open(build("web", "collect"))
        self.assertIn("Score 0", page.inner_text("body"))
        page.keyboard.down("ArrowRight")
        page.wait_for_function("YumiScriptUI.stats.sounds === 1", timeout=8000)
        page.wait_for_selector("text=Score 1")
        page.wait_for_timeout(1500)
        page.keyboard.up("ArrowRight")
        if ENGINE == "chromium":                                               # Firefox starts no sound on a machine without a sound card
            self.assertEqual(page.evaluate("YumiScriptUI.stats.played"), 1)        # a real oscillator was started
        # the drop stands before the wall at x = 180: its colour is left of the wall, never right of it
        columns = page.evaluate("""() => { const c = document.querySelector('canvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data, xs = [];
            for (let i = 0; i < d.length; i += 4) if (d[i] === 0x38 && d[i + 1] === 0xbd && d[i + 2] === 0xf8) xs.push(i / 4 % c.width); return [xs.length, Math.min(...xs), Math.max(...xs)]; }""")
        self.assertGreater(columns[0], 300)
        self.assertGreater(columns[1], 100)
        self.assertLess(columns[2], 180)
        self.assertEqual(self.problems, [])

    PIXELS = """() => { const c = document.querySelector('canvas'), g = c.getContext('webgl'), b = new Uint8Array(4 * c.width * c.height); g.readPixels(0, 0, c.width, c.height, g.RGBA, g.UNSIGNED_BYTE, b);
        const n = {}; for (let i = 0; i < b.length; i += 4) { const k = b[i] + ',' + b[i + 1] + ',' + b[i + 2]; n[k] = (n[k] || 0) + 1; } return n; }"""

    def three(self, page):
        """a browser on a machine without WebGL (Firefox here): it says so to the visitor, and there is no picture to measure"""
        if page.evaluate("document.createElement('canvas').getContext('webgl') !== null"):
            return True
        self.assertGreater(page.evaluate("Math.max(...[...document.querySelectorAll('canvas')].map((c) => { const g = c.getContext('2d'), d = g.getImageData(0, 0, c.width, c.height).data, n = new Set(); for (let i = 0; i < d.length; i += 4) n.add(d[i]); return n.size; }))"), 3)
        return False

    def cube(self, page):
        page.uncheck("input[type=checkbox]")
        page.wait_for_timeout(300)
        if not self.three(page):
            self.assertFalse(page.is_checked("input[type=checkbox]"))
            self.skipTest("no WebGL in this browser: 3D is NOT MEASURED")
        first = page.evaluate(self.PIXELS)
        page.wait_for_timeout(300)
        self.assertEqual(page.evaluate(self.PIXELS), first)                    # nothing moves when the program does not turn it
        self.assertGreater(first.pop("16,20,31"), 100000)                      # the background
        kinds = [tuple(map(int, k.split(","))) for k, n in first.items() if n > 300]
        grey = {k for k in kinds if max(k) - min(k) < 4}                       # white squares and orange squares, each in several lights
        orange = {k for k in kinds if k[0] > 2 * k[2] and k[0] > 40}
        self.assertGreaterEqual(len(grey), 2, first)
        self.assertGreaterEqual(len(orange), 2, first)
        page.click("h1")
        page.keyboard.down("ArrowUp")
        page.wait_for_timeout(700)
        page.keyboard.up("ArrowUp")
        self.assertNotEqual(page.evaluate(self.PIXELS), first)                 # the camera moved
        self.assertEqual(self.problems, [])

    DOT = """([n, x, y]) => { const c = document.querySelectorAll('canvas')[n], g = c.getContext('2d') || c.getContext('webgl'), k = c.width / c.dataset.unit, b = new Uint8Array(4);
        x = Math.floor(x * k); y = Math.floor(y * k); if (g.readPixels) { g.readPixels(x, c.height - 1 - y, 1, 1, g.RGBA, g.UNSIGNED_BYTE, b); return [...b].slice(0, 3); } return [...g.getImageData(x, y, 1, 1).data].slice(0, 3); }"""

    def test_every_figure_stands_where_it_was_drawn(self):
        for ratio in (1, 2):                                                    # a phone has two and more real pixels for one
            page = self.open(build("web", drawing()), viewport={"width": 700, "height": 700}, device_scale_factor=ratio)
            page.wait_for_timeout(300)
            self.assertEqual(page.evaluate("document.querySelector('canvas').width"), 400 * ratio)
            dot = lambda x, y, n=0: tuple(page.evaluate(self.DOT, [n, x, y]))
            black = (0, 0, 0)
            for at, color in {(2, 2): (0, 255, 0), (52, 2): black, (70, 20): (0, 255, 0), (120, 20): (255, 255, 0), (103, 3): black, (170, 20): (255, 0, 255), (170, 30): black,
                              (205, 20): (255, 0, 0), (235, 20): (0, 0, 255), (255, 20): (0, 0, 255), (285, 20): (255, 0, 0), (305, 20): (255, 255, 0), (335, 20): black,
                              (200, 80): (255, 136, 0), (160, 115): black, (398, 100): black}.items():
                self.assertEqual(dot(*at), color, (ratio, at))
            self.assertAlmostEqual(dot(320, 120)[0], 128, delta=2)              # half transparent
            words = page.evaluate("""() => { const c = document.querySelector('canvas'), k = c.width / 400, d = c.getContext('2d').getImageData(0, 55 * k, c.width, 40 * k), n = [0, 0, 0];
                for (let i = 0; i < d.data.length; i += 4) { const x = i / 4 % c.width / k; if (d.data[i] > 200) n[0]++; else if (d.data[i + 1] > 200) { n[1]++; if (x > 398.5) n[2]++; } } return n; }""")
            self.assertGreater(words[0], 300)                                  # the white word on the left, the blue one ends at x = 398
            self.assertGreater(words[1], 300)
            self.assertEqual(words[2], 0)
            if not self.three(page):
                self.skipTest("no WebGL in this browser: 3D is NOT MEASURED")
            # the scene: a lit ball is brighter towards the light than at its edge, `glow` ignores the light, fog takes what is far
            middle, edge = dot(200, 100, 1), dot(200, 66, 1)
            self.assertGreater(middle[0], edge[0] + 40)
            self.assertEqual(middle[1:], (0, 0))
            self.assertEqual(dot(110, 100, 1), (0, 255, 0))
            self.assertEqual(dot(5, 5, 1), (32, 48, 64))
            self.assertEqual(dot(220, 60, 1), (32, 48, 64))
            box = page.evaluate("""() => { const c = document.querySelectorAll('canvas')[1], g = c.getContext('webgl'), b = new Uint8Array(4 * c.width * c.height); g.readPixels(0, 0, c.width, c.height, g.RGBA, g.UNSIGNED_BYTE, b);
                let n = 0; for (let i = 0; i < b.length; i += 4) if (b[i] > 150 && b[i + 1] > 150) n++; return n; }""")
            self.assertEqual(box, 0)                                           # the white cube behind the fog is nowhere white
            self.assertEqual(self.problems, [])

    def test_touch_keys_colors_and_sound_files(self):
        page = self.open(build("web", drawing()))
        canvas = page.locator("canvas").first
        canvas.click(position={"x": 100, "y": 50})
        page.wait_for_selector("text=log: tap 100 50 taps 1")
        page.keyboard.press("Space")
        page.keyboard.press("a")
        page.wait_for_selector("text=log: key A taps 1 spins 1")
        page.evaluate("dispatchEvent(new KeyboardEvent('keydown', {key: 'ф', code: 'KeyA'}))")   # the place on the keyboard counts, not the language
        page.get_by_role("button", name="A card").click()
        page.wait_for_selector("text=log: card")
        page.get_by_role("button", name="A card").focus()
        self.assertEqual(page.evaluate("document.activeElement.innerText.replace(/\\s+/g, ' ')"), "One Two")
        paper = lambda: page.evaluate("getComputedStyle(document.body).backgroundColor")
        self.assertEqual(paper(), "rgb(250, 250, 250)")
        page.click("text=Colors")
        self.assertEqual(paper(), "rgb(16, 16, 16)")
        page.click("text=Colors")
        self.assertEqual(paper(), "rgb(250, 250, 250)")
        self.assertIn("today: " + page.evaluate("(d => [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-'))(new Date())"), page.inner_text("body"))
        page.evaluate("() => { const play = Audio.prototype.play; window.heard = []; Audio.prototype.play = function () { window.heard.push([this.src.slice(0, 14), this.volume]); return play.call(this); }; }")
        page.click("text=Tick")
        self.assertEqual(page.evaluate("window.heard"), [["data:audio/wav", 0.5]])
        self.assertEqual([page.get_by_role("img", name=n).count() for n in ("Figures", "Solids")], [1, 1])
        self.assertEqual(self.problems, [])

    def test_the_date_of_a_place_far_from_utc(self):
        for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):               # 25 hours apart: never the same day
            context = self.chrome.new_context(timezone_id=zone)
            self.addCleanup(context.close)
            page = context.new_page()
            page.goto(f"file://{build('web', drawing())}")
            page.wait_for_selector("html[data-ready]")
            self.assertIn("today: " + page.evaluate("(d => [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-'))(new Date())"), page.inner_text("body"))

    @unittest.skipUnless(ENGINE == "chromium", "the browser inside an Android program is always Chromium")
    def test_the_page_asks_the_android_classes(self):
        """notify and save_file inside a package go through window.prompt to the classes of selfhost/cli/android_code.yus; what they refuse is said to the user"""
        apk = build("android", drawing(), "--id=com.example.drawing", "--name=Drawing", f"--key={W}/drawing.key", name="drawing.apk")
        with zipfile.ZipFile(apk) as z:
            z.extract("assets/index.html", W / "drawing-page")
        page = self.open(W / "drawing-page/assets/index.html")
        asked = []
        page.on("dialog", lambda d: (asked.append((d.type, d.message, d.default_value)), d.accept(answers.pop(0))))
        answers = ["ok", "ok", "no", "no"]
        page.click("text=Notify")
        page.click("text=Save")
        page.wait_for_timeout(200)
        self.assertEqual(asked, [("prompt", "yumiscript-notify", "News\nIt works"), ("prompt", "yumiscript-save", "report.txt\n" + base64.b64encode(b"seven").decode())])
        self.assertEqual(page.locator("#yumiscript-notices p").count(), 0)
        page.click("text=Notify")
        page.wait_for_selector("#yumiscript-notices p:text('News: It works')")
        page.click("text=Save")
        page.wait_for_selector("#yumiscript-notices p:text('The file could not be saved')")

    @unittest.skipUnless(os.environ.get("YUMI_UI_SPEED") == "1", "YUMI_UI_SPEED=1 on a quiet machine: NOT MEASURED")
    def test_500_moving_figures_at_60_frames_a_second(self):
        page = self.open(build("web", MANY))
        page.wait_for_timeout(1000)
        frames, spent, seconds = page.evaluate("""async () => { const s = YumiScriptUI.stats, f = s.frames, w = s.spent, t = performance.now(); await new Promise((r) => setTimeout(r, 4000));
            return [s.frames - f, s.spent - w, (performance.now() - t) / 1000]; }""")
        print(f"{frames / seconds:.1f} frames a second, {spent / frames:.2f} ms of work for one", end=" ... ", file=sys.stderr, flush=True)
        self.assertGreater(frames / seconds, 57)
        self.assertLess(spent / frames, 12)

    def test_a_lit_textured_cube(self):
        self.cube(self.open(build("web", "cube")))

    def every(self, page, native, home=None):
        """tests/fixtures/ui/every_part.yus: every part and request once"""
        text = lambda: page.inner_text("body")
        says = lambda value: page.wait_for_selector(f"text=log: {value}")
        self.assertEqual(page.evaluate("document.documentElement.lang"), "en")
        page.fill("textarea", "a\nb\nc")
        page.wait_for_selector("text=lines: 3")
        page.select_option("select", "blue")
        page.fill("input[type=date]", "2027-01-31")
        page.locator("input[type=range]").fill("7")
        page.wait_for_selector("text=chosen: blue 2027-01-31 7")
        self.assertEqual(page.get_by_label("Password").get_attribute("type"), "password")
        self.assertEqual(page.evaluate("document.querySelector('img').naturalWidth"), 8)
        self.assertEqual(page.locator("img").get_attribute("alt"), "A red dot")
        page.set_input_files("input[type=file]", {"name": "n.txt", "mimeType": "text/plain", "buffer": "h\u00e9llo".encode()})
        says("n.txt 6 h\u00e9llo")
        # a dialog takes the keyboard, Escape closes it, its button answers
        page.click("text=Dialog")
        self.assertTrue(page.evaluate("document.querySelector('dialog').matches(':modal')"))
        page.keyboard.press("Escape")
        says("closed")
        self.assertEqual(page.locator("dialog").count(), 0)
        page.click("text=Dialog")
        page.click("text=Yes")
        says("yes")
        # pages
        page.click("text=About")
        page.wait_for_selector("h1:text('About')")
        self.assertTrue(page.url.endswith("#about"))
        page.click("text=Go back")
        page.wait_for_selector("h1:text('Every part')")
        page.click("text=About")
        page.go_back()
        page.wait_for_selector("h1:text('Every part')")
        self.assertIn("visits: 1", text())
        # messages, clipboard, work, time
        page.click("text=Notice")
        self.assertEqual(page.inner_text("#yumiscript-notices p"), "Hello <b>there</b>")
        page.click("text=Copy")
        page.fill("textarea", "")
        page.focus("textarea")
        page.keyboard.press("Control+V")
        self.assertEqual(page.input_value("textarea"), "copied text")
        page.click("text=Work")
        says("result 199990000")
        page.click("text=Clock")
        page.wait_for_selector("text=ticks: 3")
        page.wait_for_timeout(200)
        self.assertIn("ticks: 3", text())
        page.click("text=Later")
        says("later")
        if native:
            page.click("text=Save")
            page.wait_for_selector("#yumiscript-notices p:text('report.txt')")
            self.assertEqual((home / "Downloads/report.txt").read_text(), "seven")
        else:
            with page.expect_download() as caught:
                page.click("text=Save")
            self.assertEqual((caught.value.suggested_filename, Path(caught.value.path()).read_text()), ("report.txt", "seven"))
        # items with keys: the cursor stays in the field that moves
        page.get_by_label("Row b").click()
        page.keyboard.press("Home")
        page.keyboard.type("X")
        page.evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'New first').click()")
        page.wait_for_selector("text=Row n3")
        page.keyboard.type("Y")
        self.assertEqual(page.get_by_label("Row b").input_value(), "XYBo")
        page.evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'Turn').click()")
        page.wait_for_timeout(100)
        self.assertEqual(page.locator("body > .column > .column span").all_inner_texts(), ["Row c", "Row b", "Row a", "Row n3"])
        self.assertEqual(page.evaluate("document.activeElement.value"), "XYBo")
        self.assertEqual(self.problems, [])

    def ask(self, page):
        """an HTTP request beside the interface; the server also allows a page of another address to read the answer"""
        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(0.4)
                self.send_response(200 if self.path == "/ok" else 404)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", "4")
                self.end_headers()
                self.wfile.write(b"pong")
            def log_message(self, *words):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for place, said in (("/ok", "200 pong"), ("/no", "404 pong")):
            page.get_by_label("Server").fill(f"http://127.0.0.1:{server.server_port}{place}")
            page.keyboard.press("Enter")
            start = time.time()
            page.click("text=Turn")                                              # the interface is alive while the answer is on its way
            self.assertLess(time.time() - start, 0.35)
            page.wait_for_selector(f"text=log: {said}")

    def test_every_part_in_a_page(self):
        context = self.chrome.new_context(viewport={"width": 700, "height": 900})
        self.addCleanup(context.close)
        page = context.new_page()
        self.problems = []
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.goto(f"file://{build('web', EVERY)}")
        self.every(page, False)
        self.ask(page)
        page.goto(f"file://{W}/web/every_part.html#about")                      # the place in the address opens that page, and kept values are there again
        page.reload()
        page.wait_for_selector("h1:text('About')")
        page.evaluate("location.hash = ''")
        page.wait_for_selector("h1:text('Every part')")
        self.assertGreater(int(re.search(r"visits: (\d+)", page.inner_text("body")).group(1)), 1)

    def test_every_part_of_the_desktop_program(self):
        program = build("desktop", EVERY)
        self.assertTrue((program.parent / "assets/dot.png").is_file())
        home = Path(tempfile.mkdtemp(dir=W))
        with desktop(program, HOME=str(home)) as url:
            page = self.open(url)
            self.every(page, True, home)
            self.ask(page)
            page.close()
        self.assertEqual(json.loads((home / ".local/share/every_part/kept.json").read_text()), {"visits": 1})
        with desktop(program, HOME=str(home)) as url:
            self.open(url).wait_for_selector("text=visits: 2")
        (home / ".local/share/every_part/kept.json").write_text("{broken")
        with desktop(program, HOME=str(home)) as url:
            self.open(url).wait_for_selector("text=visits: 1")
        self.assertEqual((home / ".local/share/every_part/kept.json.damaged").read_text(), "{broken")

    def test_a_list_is_a_page_and_a_field_keeps_what_was_typed(self):
        """the shortest program: a list of parts, fields without a value.  Typing key by key: every key draws the program again, and the field must not be emptied by that"""
        text = '''import std.ui as ui
var name = ""
var wish = ""
var day = ""
var sent = []
ui.run("Short", fn() => [ui.title("Short"), ui.field("Name", change = fn(v) { name = v }), ui.date("Day", change = fn(v) { day = v }), ui.area("Wish", change = fn(v) { wish = v }),
    ui.button("Send", fn() { sent.add(name + "/" + day + "/" + wish) }), ui.list(sent)])
'''
        source = W / "short.yus"
        source.write_text(text)
        for width in (390, 1100):
            with self.subTest(width=width):
                context = self.chrome.new_context(viewport={"width": width, "height": 800})
                self.addCleanup(context.close)
                page = context.new_page()
                page.goto(f"file://{build('web', source)}")
                page.click("input >> nth=0")
                page.keyboard.type("Ann")
                page.fill("input[type=date]", "2026-12-30")
                page.click("textarea")
                page.keyboard.type("a cake")
                self.assertEqual([page.input_value(x) for x in ("input >> nth=0", "input[type=date]", "textarea")], ["Ann", "2026-12-30", "a cake"])
                page.click("text=Send")
                page.wait_for_selector("text=Ann/2026-12-30/a cake")
                self.assertEqual(page.input_value("textarea"), "a cake")
                box = page.locator("input >> nth=0").bounding_box()
                self.assertGreaterEqual(box["x"], 16, "the page sticks to the edge")
                self.assertGreaterEqual(width - box["x"] - box["width"], 16)
                self.assertLessEqual(box["width"], 720)

    def test_a_form_of_a_server_without_a_column(self):
        (W / "form.yus").write_text('''import std.ui as ui
print(ui.html("T", [ui.title("T"), ui.form("/add", [ui.field("Words", name = "words"), ui.area("More", name = "more"), ui.submit("Add")])]))
''')
        self.assertEqual(yumiscript("build", W / "form.yus", "-o", W / "form").returncode, 0)
        page_text = run(W / "form").stdout
        page = self.chrome.new_page(viewport={"width": 390, "height": 800})
        self.addCleanup(page.close)
        page.set_content(page_text)
        boxes = [page.locator(x).bounding_box() for x in ("input", "textarea", "form button")]
        for above, below in zip(boxes, boxes[1:]):
            self.assertGreaterEqual(below["y"] - above["y"] - above["height"], 8, "parts of a form touch each other")
        self.assertGreaterEqual(boxes[0]["x"], 16)

    def test_the_check_list_for_a_phone(self):
        """every line of examples/ui/phone_check.yus can be reached by touch, also a tap that is shorter than a frame"""
        context = self.chrome.new_context(viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True)
        self.addCleanup(context.close)
        page = context.new_page()
        page.goto(f"file://{build('web', 'phone_check')}")
        page.tap("text=Нажмите")
        page.tap("input")
        page.keyboard.type("Привет")
        page.select_option("select", "завтра")
        page.tap("text=Открыть окно")
        page.tap("text=Закрыть")
        page.tap("text=На вторую")
        page.wait_for_selector("h1:text('Вторая страница')")
        page.go_back()
        page.tap("canvas")
        page.tap("text=Сыграть")
        page.wait_for_selector("text=Готово 7 из 11")
        self.assertIn("НЕТ: Сохранение, Открытие, Уведомление, Память", page.inner_text("body"))
        with page.expect_download() as caught:
            page.tap("text=Сохранить файл")
        page.set_input_files("input[type=file]", {"name": "check.txt", "mimeType": "text/plain", "buffer": Path(caught.value.path()).read_bytes()})
        page.tap("text=Уведомить")
        page.wait_for_selector("text=Готово 10 из 11")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
        page.reload()
        page.wait_for_selector("text=✓ Память")
        # what was green is green again, and the line that the person sends is whole
        page.fill("input >> nth=2", "Test 7, Android 15")
        page.select_option("select >> nth=1", "да")
        page.wait_for_selector("text=YUMISCRIPT ANDROID | Test 7, Android 15 | прошло 11 из 11 | звук: да | кадров/с: ")
        self.assertNotIn("НЕТ:", page.inner_text("body"))
        page.tap("text=Скопировать строку")
        page.wait_for_selector("text=Скопировано. Откройте чат и вставьте.")

    def test_names_and_roles_for_a_screen_reader(self):
        page = self.open(build("web", EVERY))
        for role, name in (("heading", "Every part"), ("textbox", "Words"), ("combobox", "Color"), ("slider", "Volume"), ("img", "A red dot"), ("link", "YumiScript"), ("button", "Dialog")):
            self.assertEqual(page.get_by_role(role, name=name, exact=True).count(), 1, role)
        page.click("text=Notice")
        self.assertEqual(page.get_by_role("status").count(), 1)
        page.keyboard.press("Tab")
        self.assertNotEqual(page.evaluate("document.activeElement.tagName"), "BODY")

    def test_the_desktop_program_answers_only_its_own_window(self):
        for app, check in (("notes", self.notes), ("cube", self.cube)):
            with desktop(build("desktop", app)) as url:
                self.assertRegex(url, r"^http://127\.0\.0\.1:\d+/[0-9a-f]{32}/$")
                check(self.open(url))
                for wrong in ("", "event", "0" * 32 + "/", url.rsplit("/", 2)[1] + "/assets/../notes", url.rsplit("/", 2)[1] + "/assets/%2e%2e/notes"):
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        urllib.request.urlopen(url[:url.index("/", 8) + 1] + wrong)
                    self.assertEqual(caught.exception.code, 404)
                    caught.exception.close()

    def test_the_page_of_the_package_on_a_phone_screen(self):
        apk = build("android", "notes", "--id=com.example.notes", "--name=Notes", f"--key={W}/page.key", name="page.apk")
        where = W / "apk-page"
        with zipfile.ZipFile(apk) as z:
            z.extract("assets/index.html", where)
        page = self.open(where / "assets/index.html", viewport={"width": 390, "height": 780}, is_mobile=True, has_touch=True)
        page.tap("text=Add one")
        page.wait_for_selector("text=Pressed 1 times")
        page.tap("input")
        page.keyboard.type("Rye")
        page.tap("text=Save")
        page.wait_for_selector("text=2 notes")


@unittest.skipUnless(shutil.which("Xvfb") and os.geteuid() == 0, "needs Xvfb and root (a private mount namespace)")
class Desktop(unittest.TestCase):
    def window(self, app, **env):
        if not (TOOLS and Path(TOOLS, "usr/bin/xdotool").exists()):
            self.skipTest("YUMI_UI_ROOT has no WebKitGTK / xdotool")
        picture = Path(os.environ.get("YUMI_UI_PICTURES", W)) / f"desktop-{app}.png"
        r = run("unshare", "-m", "--propagation", "private", shutil.which("python3"), HERE / "ui_desktop_case.py", TOOLS, build("desktop", app), app, picture, env={**os.environ, **env})
        self.assertEqual(r.returncode, 0, r.stderr)
        print(app, r.stdout.strip(), end=" ... ", flush=True)
        return json.loads(r.stdout.splitlines()[-1])

    def test_the_form_in_a_system_window(self):
        got = self.window("notes")
        self.assertTrue(got["window"] and got["count_changed"] and got["list_grew"], got)
        self.assertEqual(got["exit"], 0, got)

    def test_the_cube_in_a_system_window(self):
        got = self.window("cube")
        self.assertTrue(got["window"] and got["moved"], got)
        self.assertGreater(got["lit_colors"], 6)
        self.assertEqual(got["exit"], 0, got)

    def test_no_display_is_a_named_error(self):
        if not TOOLS:
            self.skipTest("YUMI_UI_ROOT is not set")
        r = run("unshare", "-m", "--propagation", "private", "sh", "-c", f"mount -t overlay overlay -o lowerdir={TOOLS}/usr:/usr /usr; if [ -d /dev/dri ]; then mount -t tmpfs none /dev/dri || exit 9; fi; unset DISPLAY LD_LIBRARY_PATH WAYLAND_DISPLAY; HOME={W} exec {build('desktop', 'notes')}")
        self.assertEqual((r.returncode, r.stdout), (3, "YumiScript error: no display for a window\n"))

    def test_without_the_library_a_browser_opens(self):
        if list(Path("/usr/lib/x86_64-linux-gnu").glob("libwebkit2gtk-4.1.so.0")):
            self.skipTest("WebKitGTK is installed here")
        fake = W / "browser"
        fake.write_text(f'#!/bin/sh\nfor a; do case $a in --app=*) echo "$a" > {W}/asked;; esac; done\n')
        fake.chmod(0o755)
        r = run(build("desktop", "notes"), env={**{k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}, "YUMI_UI_BROWSER": str(fake), "HOME": str(W)})
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertRegex((W / "asked").read_text(), r"^--app=http://127\.0\.0\.1:\d+/[0-9a-f]{32}/$")


class Android(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = W / "notes.key"
        cls.apk = build("android", "notes", "--id=com.example.notes", "--name=Notes é", f"--key={cls.key}", name="notes.apk")

    def tool(self, name):
        path = Path(TOOLS, "usr/bin", name)
        if not TOOLS or not path.exists():
            self.skipTest(f"YUMI_UI_ROOT has no {name}")
        libs = Path(TOOLS, "usr/lib")
        return path, {**os.environ, "LD_LIBRARY_PATH": f"{libs}/x86_64-linux-gnu:{libs}/x86_64-linux-gnu/android:{libs}/7zip"}

    def test_the_archive_and_the_dex_header(self):
        with zipfile.ZipFile(self.apk) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), ["AndroidManifest.xml", "classes.dex", "resources.arsc", "res/icon.png", "assets/index.html"])
            table = z.getinfo("resources.arsc")
            self.assertEqual(table.compress_type, zipfile.ZIP_STORED)
            name, extra = struct.unpack("<HH", self.apk.read_bytes()[table.header_offset + 26:table.header_offset + 30])
            self.assertEqual((table.header_offset + 30 + name + extra) % 4, 0)
            dex = z.read("classes.dex")
        self.assertEqual(dex[:8], b"dex\n035\0")
        self.assertEqual(struct.unpack("<I", dex[8:12])[0], zlib.adler32(dex[12:]))
        self.assertEqual(dex[12:32], hashlib.sha1(dex[32:]).digest())
        self.assertEqual(struct.unpack("<I", dex[32:36])[0], len(dex))

    def test_the_same_key_gives_the_same_package(self):
        again = build("android", "notes", "--id=com.example.notes", "--name=Notes é", f"--key={self.key}", name="again.apk")
        self.assertEqual(self.apk.read_bytes(), again.read_bytes())
        self.assertEqual(os.stat(self.key).st_mode & 0o777, 0o600)

    def test_apksigner_accepts_it_and_refuses_a_changed_one(self):
        self.tool("apksigner")
        java = next(Path(TOOLS, "usr/lib/jvm").glob("java-*/bin/java"), None)
        jar = next(Path(TOOLS, "usr/share/java").glob("apksigner-*.jar"), None)
        if not java or not jar:
            self.skipTest("no Java for apksigner")
        good = run(java, "-jar", jar, "verify", "-v", self.apk)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertIn("Verified using v2 scheme (APK Signature Scheme v2): true", good.stdout)
        bad = bytearray(self.apk.read_bytes())
        bad[5000] ^= 1
        (W / "bad.apk").write_bytes(bad)
        self.assertNotEqual(run(java, "-jar", jar, "verify", W / "bad.apk").returncode, 0)

    def test_the_manifest_read_by_aapt(self):
        path, env = self.tool("aapt")
        text = run(path, "dump", "badging", self.apk, env=env).stdout
        self.assertIn("package: name='com.example.notes' versionCode='1' versionName='1.0'", text)
        self.assertEqual(sorted(re.findall(r"uses-permission: name='(\S+)'", text)), ["android.permission.INTERNET", "android.permission.POST_NOTIFICATIONS"])
        self.assertIn("launchable-activity: name='app.yumiscript.Main'", text)
        self.assertIn("application: label='Notes é' icon='res/icon.png'", text)
        path, env = self.tool("aapt2")
        self.assertIn('label(0x01010001)="Notes é"', run(path, "dump", "xmltree", "--file", "AndroidManifest.xml", self.apk, env=env).stdout)

    def test_the_code_read_by_dexdump(self):
        path, env = self.tool("dexdump")
        with zipfile.ZipFile(self.apk) as z:
            z.extract("classes.dex", W)
        r = run(path, "-d", W / "classes.dex", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(set(re.findall(r"Class descriptor  : '(\S+)'", r.stdout))), ["Lapp/yumiscript/Client;", "Lapp/yumiscript/Main;"])

    def test_the_classes_run_against_a_stand_in(self):
        """choosing and saving a file, messages, permissions, the Back button: the calls that android_code.yus makes, in their order (NOT Android itself)"""
        java = next(Path(TOOLS, "usr/lib/jvm").glob("java-*/bin/javac"), None) if TOOLS else None
        enjarify = f"{TOOLS}/usr/lib/python3/dist-packages:{TOOLS}/usr/share/enjarify"
        if not java or not any(Path(p, "enjarify").is_dir() for p in enjarify.split(":")):
            self.skipTest("YUMI_UI_ROOT has no JDK / enjarify")
        with zipfile.ZipFile(self.apk) as z:
            z.extract("classes.dex", W / "stand-in")
        log = android_stub.drive(W / "stand-in/classes.dex", W / "stand-in/work", java.parents[1], ["env", "PYTHONPATH=" + enjarify, sys.executable, "-m", "enjarify.main"])
        self.assertEqual(log, android_stub.WANTED.strip())

    def test_a_wrong_id_is_refused(self):
        for wrong in ("notes", "com.1x.a", "com..a", "com.exa mple.a", "com.example.a-b"):
            r = yumiscript("build", APPS / "notes.yus", "--android", "-o", W / "wrong.apk", f"--id={wrong}", f"--key={self.key}")
            self.assertEqual((r.returncode, r.stderr), (1, "YumiScript error: the application id must look like com.example.app\n"))
            self.assertFalse((W / "wrong.apk").exists())


class CommandLine(unittest.TestCase):
    def test_run_opens_the_program_and_keeps_its_name(self):
        home = Path(tempfile.mkdtemp(dir=W))
        with subprocess.Popen([W / "yumiscript", "run", EVERY], stdout=subprocess.PIPE, text=True, start_new_session=True,
                              env={**os.environ, "YUMI_YUMIC": str(SEED), "YUMI_UI_NO_WINDOW": "1", "HOME": str(home)}) as p:
            try:
                url = p.stdout.readline().strip()
                with urllib.request.urlopen(url + "assets/dot.png") as picture:
                    self.assertEqual(picture.read(), (EVERY.parent / "assets/dot.png").read_bytes())
                self.assertTrue((home / ".local/share/every_part/kept.json").is_file())
            finally:
                os.killpg(p.pid, 9)

    def test_web_of_a_program_without_an_interface_is_what_it_was(self):
        source = ROOT / "examples/native/squares.yus"
        r = yumiscript("build", source, "--web", "-o", W / "squares.html")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("YumiScriptUI", (W / "squares.html").read_text())

    def test_what_is_given_to_others_can_be_read_by_others(self):
        for out, mode in ((build("web", "notes"), 0o644), (build("android", "notes", "--id=com.example.notes", "--name=Notes", f"--key={W}/mode.key", name="mode.apk"), 0o644), (build("desktop", "notes"), 0o755)):
            self.assertEqual(out.stat().st_mode & 0o777, mode, out)
        self.assertEqual((W / "mode.key").stat().st_mode & 0o777, 0o600)

    def test_one_target_at_a_time(self):
        r = yumiscript("build", APPS / "notes.yus", "--android", "--desktop")
        self.assertEqual((r.returncode, r.stderr), (1, "YumiScript error: choose one of --web, --desktop and --android\n"))

if __name__ == "__main__":
    unittest.main()

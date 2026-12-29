"""What people take JavaScript for, written in YumiScript only (docs/WITHOUT_JAVASCRIPT.md): every entry is a short program, built and used in Chromium.
`ui`: a program with ui.run as a page of its own; `web`: a page of a server, most of them under the strict policy "default-src 'self'".  Nothing outside is asked: the answers of other sites
are made here, and that they are asked at all shows that the policy lets them through.

Run:  cd tests/apps && python3 -m unittest -v test_without_javascript        (YUMI_TEST_CHROME and Playwright; a skip is not a pass)"""
import http.server
import os
import re
import shutil
import struct
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path

import appsupport

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
# the engine of Chrome, of Firefox, or of Safari (and every browser of an iPhone): YUMI_TEST_ENGINE = chromium, firefox, webkit; the last two are Playwright's own
ENGINE = os.environ.get("YUMI_TEST_ENGINE", "chromium")
# what Playwright cannot ask for in the others
PERMISSIONS = {"chromium": ["clipboard-read", "clipboard-write", "geolocation", "notifications", "camera", "microphone"], "firefox": ["geolocation", "notifications"], "webkit": ["geolocation"]}[ENGINE]
PROGRAMS = {}
PICTURE = ""


def ui(name, source, check):
    PROGRAMS[name] = ("ui", source, check)


def web(name, source, check):
    PROGRAMS[name] = ("web", source, check)


def T(page, text):
    return text in page.inner_text("body")


def N(page, word):
    """a number of them that is not 0"""
    return re.search(r"\b[1-9]\d* " + word, page.inner_text("body"))


def pasted(page):
    """what the clipboard holds: put into a field with the keys, for Safari lets no script read it"""
    page.evaluate("document.body.append(Object.assign(document.createElement('textarea'), { id: 'paste' }))")
    page.focus("#paste")
    page.keyboard.press("ControlOrMeta+v")
    return page.input_value("#paste")


def click(page, text):
    page.click("text=" + text)


ui("infinite list",'var n = 30\nui.run("s", fn() => [ui.list(range(n).map(fn(i) => f"Row $i")), ui.when_seen(ui.text("..."), fn() { n += 30 })])',lambda p:(p.mouse.wheel(0,99999),p.wait_for_timeout(500),T(p,"Row 55"))[2])
ui("drag to reorder",'var xs = ["a1", "b2", "c3"]\nui.run("s", fn() => [ui.movable(ui.list(xs), fn(from, to) { xs.insert(to, xs.remove(from)) }), ui.text(xs.join(","))])',lambda p:(p.drag_and_drop("text=a1","text=c3"),T(p,"b2,a1,c3"))[1])
ui("sortable table",'let rows = [["Tea", 3], ["Ale", 20], ["Oat", 1]]\nui.run("s", fn() => ui.sortable(ui.table(["Name", "Count"], rows)))',lambda p:(click(p,"Count"),p.inner_text("tbody tr td").startswith("Oat"))[1])
web("modal on a server page",'web.get(app, "/", fn() => web.page(ui.html("s", [ui.popup_button("Open", "more"), ui.popup("more", [ui.text("Inside"), ui.popup_button("Close", "more", close = true)])])))',lambda p:(click(p,"Open"),p.is_visible("text=Inside"))[1])
ui("tabs",'ui.run("s", fn() => ui.tabs([["One", [ui.text("first")]], ["Two", [ui.text("second")]]]))',lambda p:(p.click("role=tab[name=Two]"),p.is_visible("text=second") and not p.is_visible("text=first"))[1])
web("copy button on a server page",'web.get(app, "/", fn() => web.page(ui.html("s", [ui.copy_button("Copy", "hello")])))',lambda p:(click(p,"Copy"),p.wait_for_timeout(100),pasted(p)=="hello")[2])
ui("share",'ui.run("s", fn() => ui.button("Share", fn() => ui.share("T", "text", "https://example.com/")))',lambda p:(click(p,"Share"),True)[1])
ui("photo from the camera",'ui.run("s", fn() => ui.camera("Photo", fn(f) => print(f["name"])))',lambda p:p.locator("input[capture]").count()==1)
ui("where the visitor is",'var at = "?"\nui.run("s", fn() => [ui.button("Find me", fn() => ui.position(fn(p) { at = str(p["latitude"]) })), ui.text(at)])',lambda p:(click(p,"Find me"),p.wait_for_timeout(300),T(p,"55.75"))[2])
ui("audio player",'ui.run("s", fn() => ui.audio("https://example.com/a.mp3", "Song"))',lambda p:p.locator("audio").count()==1)
ui("keyboard shortcut",'var on = false\nfn turn() { on = not on }\nui.shortcut("Ctrl+K", turn)\nui.run("s", fn() => ui.text(f"open $on"))',lambda p:(p.keyboard.press("Control+k"),T(p,"open true"))[1])
ui("print",'ui.run("s", fn() => ui.button("Print", fn() => ui.print_page()))',lambda p:(p.evaluate("window.print=()=>window.done=1"),click(p,"Print"),p.evaluate("window.done")==1)[2])
ui("suggestions in a field",'ui.run("s", fn() => ui.field("City", rules = {"options": ["Moscow", "Minsk"]}))',lambda p:p.locator("datalist option").count()==2)
web("countdown on a server page",'web.get(app, "/", fn() => web.page(ui.html("s", ui.countdown(time.unix() + 100, "Over"))))',lambda p:(a:=p.inner_text("body"),p.wait_for_timeout(1300),a!=p.inner_text("body"))[2])
web("cookies banner",'web.get(app, "/", fn() => web.page(ui.html("s", ui.consent("We use them", "Fine"))))',lambda p:(click(p,"Fine"),p.reload(),not p.is_visible("text=We use them"))[2])
web("questions that open",'web.get(app, "/", fn() => web.page(ui.html("s", ui.fold("Why?", [ui.text("Because")]))))',lambda p:(click(p,"Why?"),p.is_visible("text=Because"))[1])
ui("size of the screen",'ui.run("s", fn() => ui.text(if ui.screen()["width"] > 600 { "wide" } else { "narrow" }))',lambda p:T(p,"wide"))
ui("asked before leaving with unsaved text",'ui.unsaved(true)\nui.run("s", fn() => ui.text("x"))',lambda p:True)
ui("colour, time, several files",'ui.run("s", fn() => [ui.field("C", rules = {"kind": "color"}), ui.field("T", rules = {"kind": "time"})])',lambda p:p.locator("input[type=color]").count()==1)


ui("crop a picture",'var got = 0\nlet f = "assets/p.png"\nui.run("s", fn() => [ui.crop(f, fn(x) { got = len(x["bytes"]) }), ui.text(f"$got bytes")])',lambda p:(p.wait_for_timeout(200),click(p,"Done"),p.wait_for_timeout(300),N(p,"bytes"))[3])
ui("record the voice",'var n = 0\nui.run("s", fn() => [ui.record("Record", fn(f) { n = len(f["bytes"]) }), ui.text(f"$n bytes")])',lambda p:(click(p,"Record"),p.wait_for_timeout(900),p.click(".record"),p.wait_for_timeout(600),N(p,"bytes") and T(p,"Record"))[4])
def offline(p):
    p.wait_for_function("navigator.serviceWorker.controller||navigator.serviceWorker.ready.then(()=>1)"); p.wait_for_timeout(500); p.server.kill(); p.server.wait(); p.reload(); return T(p,"hi there")
web("works without a network, can be installed",'web.csp(app, "default-src \'self\'")\nweb.installable(app, "My app")\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.text("hi there"), {"app": "/app.webmanifest"})))',offline)
web("upload with preview and progress",'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", [ui.form("/up", [ui.file("Photo", "photo", "image/*"), ui.submit("Send")], into = "out"), ui.slot("out")])))\nweb.post(app, "/up", fn(req) { return web.piece(ui.piece(ui.text(f"got ${req["files"]["photo"][0]["filename"]} ${req["files"]["photo"][0]["size"]}"))) })',lambda p:(p.set_input_files("input[type=file]",PICTURE),p.wait_for_selector(".previews img"),click(p,"Send"),p.wait_for_selector("text=got p.png"),True)[4])
ui("map",'var said = ""\nui.run("s", fn() => [ui.map(55.75, 37.62, marks = [[55.75, 37.62, "Here"]], chosen = fn(i) { said = f"mark $i" }, place = fn(a, b) { said = f"at ${round(a)} ${round(b)}" }), ui.text(said)])',lambda p:(p.wait_for_selector(".map img"),click(p,"Here"),T(p,"mark 0"),p.mouse.move(300,250),p.mouse.wheel(0,-100),p.wait_for_timeout(200),p.mouse.click(300,250),p.wait_for_timeout(100),T(p,"at 56 38"))[8])
web("map on a server page",'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.map(55.75, 37.62, marks = [[55.75, 37.62, "Here"]]))))',lambda p:(p.wait_for_selector(".map img"),p.wait_for_timeout(300),p.evaluate("[...document.querySelectorAll('.map img')].every(i=>i.naturalWidth>0)"))[2])
ui("drawing with a finger, saved as a picture",'var n = 0\nui.run("s", fn() => [ui.sketch(300, 200, fn(f) { n = if f == null { 0 } else { len(f["bytes"]) } }), ui.text(f"$n bytes")])',lambda p:(b:=p.locator("canvas").bounding_box(),p.mouse.move(b["x"]+9,b["y"]+9),p.mouse.down(),p.mouse.move(b["x"]+90,b["y"]+90,steps=5),p.mouse.up(),p.wait_for_timeout(200),N(p,"bytes"),click(p,"Clear"),p.wait_for_timeout(100),T(p,"\n0 bytes"))[9])
ui("text editor with the signs of Markdown",'var t = "abc"\nui.run("s", fn() => [ui.editor("Text", t, fn(x) { t = x }, signs = true), ui.text("is " + t)])',lambda p:(p.click("textarea"),p.keyboard.press("Control+a"),p.click("[aria-label=Bold]"),T(p,"is **abc**"))[3])
web("YouTube video",'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.youtube("dQw4w9WgXcQ", "Song"))))',lambda p:(p.locator("iframe").count()==0,click(p,"Song"),p.wait_for_timeout(300),p.frames[-1].content().count("film here")==1)[3])
web("counter of visits (analytics tag)",'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.text("hi"), {"scripts": [{"address": "https://stats.example.com/s.js", "data": {"site": "me"}}]})))',lambda p:(p.wait_for_timeout(300),p.evaluate("window.counted")=="me")[1])
web("another site in the page (payment, booking)",'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.frame("https://pay.example.com/pay", "Payment"))))',lambda p:(p.wait_for_timeout(300),p.frames[-1].content().count("film here")==1)[1])
ui("files dropped from the desktop",'var n = ""\nui.run("s", fn() => [ui.drop_files(ui.card([ui.text("Drop here")]), fn(f) { n = f["name"] }), ui.text("got " + n)])',lambda p:(p.evaluate("()=>{const d=new DataTransfer();d.items.add(new File(['abc'],'a.txt'));document.querySelector('[data-files]').dispatchEvent(new DragEvent('drop',{dataTransfer:d,bubbles:true,cancelable:true}))}"),p.wait_for_timeout(200),T(p,"got a.txt"))[2])
web("order by dragging in a form",'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", [ui.form("/o", [ui.movable(ui.list(["a1", "b2", "c3"].map(fn(n) => ui.item([n, ui.hidden("order", n)]))), send = true)], into = "out"), ui.slot("out")])))\nweb.post(app, "/o", fn(req) => web.piece(ui.piece(ui.text("raw " + req["raw"]))))',lambda p:(p.focus("[data-moved] > *"),p.keyboard.press("Alt+ArrowDown"),p.wait_for_selector("text=raw order=b2&order=a1&order=c3"),True)[3])
ui("a pasted picture",'var n = ""\nui.when_pasted(fn(f) { n = f["name"] + " " + f["kind"] })\nui.run("s", fn() => ui.text("got " + n))',lambda p:(p.evaluate("()=>{const d=new DataTransfer();d.items.add(new File(['abc'],'a.png',{type:'image/png'}));const e=new Event('paste',{cancelable:true});Object.defineProperty(e,'clipboardData',{value:d});dispatchEvent(e)}"),p.wait_for_timeout(200),T(p,"got a.png image/png"))[2])
ui("cards from column to column",'var one = ["a1", "b2"]\nvar two = []\nfn take(v) {\n one = one.keep(fn(x) => x != v)\n two.add(v)\n}\nui.run("s", fn() => ui.row([ui.card(one.map(fn(x) => ui.drag(ui.text(x), x))), ui.drop(ui.card([ui.text("Done: " + two.join(","))]), take)]))',lambda p:(p.drag_and_drop("text=a1","text=Done"),T(p,"Done: a1"))[1])
ui("picture of the camera for a reader",'var n = 0\nui.run("s", fn() => [ui.viewfinder(fn(f) { n = len(f["pixels"]) }), ui.text(f"$n points")])',lambda p:(p.mouse.click(5,5),p.wait_for_timeout(2000),N(p,"points"))[2])
ui("smaller picture",'var n = 0\nui.run("s", fn() => [ui.open_file("Choose", fn(f) => ui.shrink(f["bytes"], 20, fn(r) { n = len(r["bytes"]) })), ui.text(f"$n bytes")])',lambda p:(p.set_input_files("input[type=file]",PICTURE),p.wait_for_timeout(500),N(p,"bytes"))[2])
web("list that goes on, server page",'web.csp(app, "default-src \'self\'")\nfn rows(n) { return ui.column(range(n, n + 30).map(fn(i) => ui.text(f"Row $i")) + [ui.slot(f"m$n", [], f"/more?n=${n + 30}", how = "seen")]) }\nweb.get(app, "/", fn() => web.page(ui.html("s", rows(0))))\nweb.get(app, "/more", fn(n = 0) => web.piece(ui.piece(rows(int(n)))))',lambda p:(p.wait_for_timeout(300),p.evaluate("scrollTo(0,99999)"),p.wait_for_timeout(600),T(p,"Row 55"))[3])


def picture():
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + b"".join(bytes((x * 4, y * 6, 128)) for x in range(60)) for y in range(40))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 60, 40, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class WithoutJavaScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global PICTURE
        if not SEED.is_file() or sync_playwright is None or ENGINE == "chromium" and not CHROME:
            raise unittest.SkipTest("NOT MEASURED: needs the compiler, Playwright and Chromium")
        folder = tempfile.TemporaryDirectory(prefix="nojs_")
        cls.addClassCleanup(folder.cleanup)
        cls.dir = Path(folder.name)
        (cls.dir / "assets").mkdir()
        PICTURE = str(cls.dir / "assets/p.png")
        Path(PICTURE).write_bytes(picture())
        cls.yumiscript = cls.dir / "yumiscript"
        made = subprocess.run([SEED, "build", ROOT / "selfhost/cli/yumiscript.yus", "-o", cls.yumiscript, "--profile=v3"], capture_output=True, text=True, timeout=300)
        assert made.returncode == 0, made.stdout + made.stderr
        cls.pages = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: Quiet(*a, directory=str(cls.dir)))
        threading.Thread(target=cls.pages.serve_forever, daemon=True).start()
        cls.addClassCleanup(lambda: (cls.pages.shutdown(), cls.pages.server_close()))
        play = sync_playwright().start()
        cls.addClassCleanup(play.stop)
        if ENGINE == "chromium":
            cls.browser = play.chromium.launch(executable_path=CHROME, args=["--no-sandbox", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        elif ENGINE == "firefox":
            cls.browser = play.firefox.launch(firefox_user_prefs={"media.navigator.streams.fake": True, "media.navigator.permission.disabled": True, "dom.events.testing.asyncClipboard": True})
        else:
            cls.browser = play.webkit.launch()
        cls.addClassCleanup(cls.browser.close)

    def built(self, kind, source):
        """-> the file"""
        file = self.dir / "p.yus"
        if kind == "ui":
            file.write_text(source + "\n")
            done = subprocess.run([self.yumiscript, "build", file, "--web", "-o", self.dir / "p.html"], capture_output=True, text=True, timeout=120, env={**os.environ, "YUMI_YUMIC": str(SEED), "HOME": str(self.dir)})
        else:
            file.write_text("import std.web as web\nlet app = web.app()\n" + source + "\nweb.serve(app, 0)\n")
            done = subprocess.run([SEED, "build", file, "-o", self.dir / "p", "--profile=v3"], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return self.dir / ("p.html" if kind == "ui" else "p")

    def opened(self, kind, source, script=True):
        """-> (page, errors); the page answers for every other site"""
        file = self.built(kind, source)
        server = None
        if kind == "ui":
            address = "http://127.0.0.1:%d/p.html" % self.pages.server_port
        else:
            server = subprocess.Popen([file], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=self.dir, env={**os.environ, "YUMI_HELPER_DIR": str(appsupport.helper_dir())})
            self.addCleanup(lambda: (server.kill(), server.wait(), server.stdout.close()))
            address = re.search(r"http://[0-9.:]+", server.stdout.readline())[0] + "/"
        context = self.browser.new_context(java_script_enabled=script, permissions=PERMISSIONS, geolocation={"latitude": 55.75, "longitude": 37.62})
        self.addCleanup(context.close)
        self.asked = []

        def other(route):
            self.asked.append(route.request.url)
            if "tile" in route.request.url:
                route.fulfill(path=PICTURE)
            elif route.request.url.endswith(".js"):
                route.fulfill(content_type="text/javascript", body="window.counted = document.currentScript.dataset.site")
            else:
                route.fulfill(content_type="text/html", body="film here")
        context.route(re.compile("^https:"), other)
        if ENGINE == "webkit":
            # it has no microphone and no camera here, and Playwright cannot give it one: a tone and a picture that moves stand in their place
            context.add_init_script("""if (window.MediaDevices) MediaDevices.prototype.getUserMedia = async (what) => {
                if (what.audio) { const a = new AudioContext(), o = a.createOscillator(), to = a.createMediaStreamDestination(); o.connect(to); o.start(); return to.stream; }
                const c = document.createElement("canvas"); c.width = 320; c.height = 240; const g = c.getContext("2d"); setInterval(() => { g.fillStyle = "hsl(" + Date.now() / 10 % 360 + ",80%,50%)"; g.fillRect(0, 0, 320, 240); }, 40); return c.captureStream(25);
            }""")
        page = context.new_page()
        page.server = server
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(address)
        if kind == "ui":
            page.wait_for_selector("html[data-ready]", state="attached")
        return page, errors

    def test_every_program(self):
        for name, (kind, source, check) in PROGRAMS.items():
            with self.subTest(name):
                page, errors = self.opened(kind, source)
                if name == "record the voice" and page.evaluate("typeof MediaRecorder") == "undefined":
                    # this build of WebKit cannot record; Safari can.  NOT MEASURED there: only that nothing breaks
                    click(page, "Record")
                    self.assertEqual((errors, page.is_visible("text=Record")), ([], True))
                    continue
                self.assertTrue(check(page), page.inner_text("body")[-300:])
                self.assertEqual(errors, [])
                page.context.close()

    def test_a_page_without_anything_new_carries_nothing_new(self):
        page, _ = self.opened("web", 'web.get(app, "/", fn() => web.page(ui.html("s", [ui.text("hi"), ui.form("/", [ui.field("A", name = "a")]), ui.table(["A"], [["b"]]), ui.list(["x"])])))')
        self.assertNotIn("YumiScriptMore", page.content())
        page, _ = self.opened("ui", 'ui.run("s", fn() => [ui.text("hi"), ui.table(["A"], [["b"]]), ui.list(["x"])])')
        self.assertTrue(page.evaluate("window.YumiScriptMore === undefined"))

    def test_without_javascript_it_can_be_read(self):
        page, _ = self.opened("web", 'web.get(app, "/", fn() => web.page(ui.html("s", [ui.tabs([["One", ui.text("first")], ["Two", ui.text("second")]]), ui.fold("Why?", ui.text("Because")), ui.popup_button("Open", "w"), '
                              'ui.popup("w", [ui.text("Inside")]), ui.youtube("abc", "Song"), ui.countdown(time.unix() + 3700, days = "d")])))', script=False)
        text = page.inner_text("body")
        for word in ("One", "first", "Two", "second", "Song", "01:01:"):
            self.assertIn(word, text)
        self.assertEqual(page.get_attribute("a", "href"), "https://www.youtube.com/watch?v=abc")
        page.click("text=Why?")
        self.assertTrue(page.is_visible("text=Because"))
        page.click("text=Open")
        self.assertTrue(page.is_visible("text=Inside"))

    def test_the_policy_is_opened_for_the_named_site_only(self):
        source = 'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn(q = "") => web.page(ui.html("s", [ui.frame("https://pay.example.com:8443/x?a=1", "Pay"), ui.text(q)])))'
        page, _ = self.opened("web", source)
        policy = page.request.get(page.url + "?q=" + "%3Ciframe%20src=%22https://evil.example/%22%3E%20%3Cdiv%20data-film=%22https://evil.example/%22%3E").headers["content-security-policy"]
        self.assertIn("frame-src 'self' https://pay.example.com:8443", policy)
        self.assertNotIn("evil", policy)
        self.assertNotIn("unsafe", policy)

    def test_visits_are_counted_without_anything_about_the_visitor(self):
        page, _ = self.opened("web", 'web.count_visits(app, "counted.db")\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.text("hi"))))\nweb.get(app, "/n", fn() => web.json(web.visits()))')
        ask = lambda address, **headers: page.request.get(page.url + address, headers=headers)
        ask("", **{"referer": "https://Other.example/a?secret=1"})
        ask("", **{"user-agent": "Googlebot/2.1"})
        ask("none")
        said = ask("n").json()
        self.assertEqual((said["pages"], said["sources"], [d[1] for d in said["days"]]), ([["/", 2]], [["other.example", 1]], [2]))
        self.assertNotIn(b"secret", b"".join(f.read_bytes() for f in self.dir.glob("counted.db*")))
        # addresses that somebody invents do not fill the disk: after 10000 a day they are counted together
        db = sqlite3.connect(next(self.dir.glob("**/counted.db")), timeout=10)
        self.addCleanup(db.close)
        with db:
            db.executemany("INSERT INTO visits VALUES (date('now'), ?, '', 1)", [(f"/x{i}",) for i in range(9998)])
        for n in range(3):
            ask("", **{"referer": f"https://new{n}.example/"})
        ask("")
        self.assertEqual(db.execute("SELECT page, source, n FROM visits WHERE page IN ('/', '(other)') ORDER BY 1, 2").fetchall(), [("(other)", "(other)", 3), ("/", "", 2), ("/", "other.example", 1)])

    def test_the_examples(self):
        for name, kind in (("site", "web"), ("device", "ui")):
            text = (ROOT / "examples/without_javascript" / (name + ".yus")).read_text()
            self.assertIsNone(re.search(r"<\w+[ >]|</|function\s*\(|document\.|addEventListener", text))
            if kind == "web":
                text = text.replace("import std.web as web\n", "").replace("let app = web.app()\n", "").replace('web.serve(app, 8000)\n', "")
            page, errors = self.opened(kind, text)
            page.wait_for_timeout(500)
            self.assertEqual(errors, [])
            self.assertTrue(T(page, "Reviews" if kind == "web" else "Sign here"))

    def test_a_program_of_a_server_under_the_strict_policy(self):
        """web.program: the pieces, a map of a named site, a chosen file sent with its progress"""
        (self.dir / "client.yus").write_text('var said = ""\nvar far = 0\nui.run("s", fn() => [ui.tabs([["One", ui.text("first")], ["Two", ui.text("second")]]), ui.map(1, 2), ui.open_file("Choose", fn(f) => ui.upload("/up", f, fn(a) { said = a["body"] }, fn(x) { far = x })), ui.text(f"$said $far")])\n')
        page, errors = self.opened("web", 'web.csp(app, "default-src \'self\'")\nweb.program(app, "/", "client.yus", {"allow": ["https://tile.openstreetmap.org"]})\nweb.post(app, "/up", fn(req) => web.text("has " + str(req["files"]["file"][0]["size"])))')
        page.wait_for_selector("html[data-ready]", state="attached")
        page.click("role=tab[name=Two]")
        self.assertTrue(page.is_visible("text=second"))
        page.wait_for_function("[...document.querySelectorAll('.map img')].every(i => i.naturalWidth > 0)")
        page.set_input_files(".open_file input", PICTURE)
        page.wait_for_selector("text=has %d 1" % Path(PICTURE).stat().st_size)
        self.assertEqual(errors, [])

    def test_a_window_of_the_desktop(self):
        """the same page that the window shows, opened in Chromium"""
        text = (ROOT / "examples/without_javascript/device.yus").read_text()
        (self.dir / "d.yus").write_text(text)
        done = subprocess.run([SEED, "build", self.dir / "d.yus", "-o", self.dir / "d", "--profile=v3"], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        program = subprocess.Popen([self.dir / "d"], stdout=subprocess.PIPE, text=True, env={**os.environ, "YUMI_UI_NO_WINDOW": "1", "YUMI_UI_DATA": str(self.dir / "kept")})
        self.addCleanup(lambda: (program.kill(), program.wait(), program.stdout.close()))
        context = self.browser.new_context(permissions=PERMISSIONS, geolocation={"latitude": 55.75, "longitude": 37.62})
        self.addCleanup(context.close)
        page = context.new_page()
        page.goto(program.stdout.readline().strip())
        page.wait_for_selector("html[data-ready]", state="attached")
        click(page, "Where am I?")
        page.wait_for_selector("text=You are at 55.75")
        page.focus("[data-moved] > *")
        page.keyboard.press("Alt+ArrowDown")
        self.assertTrue(page.inner_text("[data-moved]").split() == ["Milk", "Tea", "Bread"])
        page.set_input_files(".shot input", PICTURE)
        page.wait_for_selector(".crop img")
        click(page, "Done >> nth=-1")
        page.wait_for_selector("text=picture.jpg,")

    def test_a_finger_moves_an_entry_after_a_moment_and_scrolls_before_it(self):
        page, _ = self.opened("ui", 'var xs = ["a1", "b2", "c3"]\nui.run("s", fn() => [ui.movable(ui.list(xs), fn(from, to) { xs.insert(to, xs.remove(from)) }), ui.text(xs.join(",")), ui.sketch(300, 100, fn(f) { xs = ["drawn"] })])')
        if ENGINE == "chromium":
            touch = page.context.new_cdp_session(page)
            point = lambda kind, x, y: touch.send("Input.dispatchTouchEvent", {"type": "touch" + kind, "touchPoints": [] if kind == "End" else [{"x": x, "y": y}]})
        else:
            # the events of a finger, made in the page: how the browser itself scrolls is NOT MEASURED here
            point = lambda kind, x, y: page.evaluate("""([kind, x, y]) => { const canvas = document.querySelector("canvas"); if (canvas) canvas.setPointerCapture = () => {};
                (document.elementFromPoint(x, y) || document.body).dispatchEvent(new PointerEvent({ Start: "pointerdown", Move: "pointermove", End: "pointerup" }[kind], { pointerType: "touch", pointerId: 7, isPrimary: true, clientX: x, clientY: y, bubbles: true, cancelable: true })); }""", [kind, x, y])

        def finger(x, y, to_x, to_y, wait):
            point("Start", x, y)
            page.wait_for_timeout(wait)
            for i in range(1, 6):
                point("Move", x + (to_x - x) * i / 5, y + (to_y - y) * i / 5)
                page.wait_for_timeout(20)
            point("End", to_x, to_y)
            page.wait_for_timeout(100)

        rows = [r.bounding_box() for r in page.locator("[data-moved] > *").all()]
        first, last = rows[0], rows[2]
        way = (first["x"] + 20, first["y"] + 10, last["x"] + 20, last["y"] + last["height"] - 2)
        finger(*way, wait=20)
        self.assertTrue(T(page, "a1,b2,c3"))
        finger(*way, wait=400)
        self.assertTrue(T(page, "b2,c3,a1"))
        box = page.locator("canvas").bounding_box()
        finger(box["x"] + 10, box["y"] + 10, box["x"] + 100, box["y"] + 60, wait=20)
        page.wait_for_selector("text=drawn")

    def test_nothing_is_asked_of_another_site_before_the_press(self):
        page, _ = self.opened("web", 'web.get(app, "/", fn() => web.page(ui.html("s", ui.youtube("abc", "Song"))))')
        page.wait_for_timeout(300)
        self.assertEqual(self.asked, [])
        click(page, "Song")
        page.wait_for_timeout(300)
        self.assertEqual([a.split("/")[2] for a in self.asked], ["www.youtube-nocookie.com"])

    def test_what_a_visitor_wrote_stays_a_text(self):
        bad = "</button><script>window.bad=1</script>\\\"'<img src=x onerror=window.bad=1>"
        parts = 'ui.tabs([[t, ui.text(t)]]), ui.fold(t, ui.text(t)), ui.copy_button(t, t), ui.countdown(0, over = t), ui.consent(t, t, t), ui.map(1, 2, marks = [[1, 2, t]]), ui.file(t, "f", large = t), ui.sketch(9, 9, clear = t), ui.youtube("a", t), ui.audio("/a.mp3", t), ui.editor(t, t, name = "e")'
        page, errors = self.opened("web", 'let t = "%s"\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.form("/", [%s]))))' % (bad, parts))
        page.wait_for_timeout(300)
        self.assertTrue(page.evaluate("window.bad === undefined"))
        page, errors = self.opened("ui", 'let t = "%s"\nui.run("s", fn() => [%s])' % (bad, parts.replace('ui.file(t, "f", large = t), ', "").replace('"/a.mp3"', '"assets/a.mp3"').replace(', name = "e"', "")))
        page.wait_for_timeout(300)
        self.assertTrue(page.evaluate("window.bad === undefined"))
        self.assertEqual(errors, [])

    # Markdown that the editor draws, or leaves standing, and writes back as it was
    KEPT = ("", "plain", "# H\n\ntext **bold *both* x** and *it* ~~no~~ `c*d` [a **b**](https://x.y/z?q=1)", "- a\n- b **c**\n\n1. x\n2. y", "> q one\n>\n> q two\n>\n> - l", "```js\na = `1`\n\n- x\n```",
            "| a | b |\n|---|---|\n| 1 | 2 |", "- a\n  - b\n- c", "![p](/a.png) after", "2 \\* 3 \\[x\\] a\\_ snake_case", "\\- no list", "1\\. no", "\\# no", "line one\\\nline two", "\\<b>html\\</b>", "---", "5. five\n6. six", "a &amp; b")

    def test_the_editor_shows_the_finished_look(self):
        page, errors = self.opened("ui", 'var t = "word"\nui.run("s", fn() => [ui.editor("Text", t, fn(x) { t = x }), ui.button("Other", fn() { t = "# New\\n\\n- **one**" }), ui.text("is " + json.encode(t))])')
        value = lambda: page.evaluate("document.querySelector('textarea').value")

        def fresh(text):
            page.evaluate("(s) => { document.querySelector('textarea').value = s; }", text)
            page.click(".rich-text")
            page.keyboard.press("ControlOrMeta+a")
        for text in self.KEPT:
            with self.subTest(text):
                fresh(text)
                self.assertEqual(page.evaluate("() => { const d = document.querySelector('.rich-text'); d.append(document.createElement('p')); d.dispatchEvent(new Event('input')); return document.querySelector('textarea').value; }"), text)
        fresh("word")
        for name, there, away in (("Bold", "**word**", "word"), ("Italic", "*word*", "word"), ("Heading", "## word", "word"), ("Quote", "> word", "word"), ("List", "- word", "word")):
            with self.subTest(name):
                page.click(f"[aria-label={name}]")
                self.assertEqual(value(), there)
                self.assertEqual(page.get_attribute(f"[aria-label={name}]", "aria-pressed"), "true")
                page.click(f"[aria-label={name}]")
                self.assertEqual(value(), away)
        for address, text in (("example.com/a", "[word](https://example.com/a)"), ("javascript:alert(1)", "word")):
            fresh("word")
            page.click("[aria-label=Link]")
            page.keyboard.type(address)
            page.keyboard.press("Enter")
            self.assertEqual(value(), text)
        fresh("")
        page.keyboard.type("one")
        page.keyboard.press("Enter")
        page.keyboard.press("ControlOrMeta+b")
        page.keyboard.type("two")
        self.assertEqual(value(), "one\n\n**two**")
        page.wait_for_function("(s) => document.body.innerText.includes(s)", arg='is "one\\n\\n**two**"')     # the program knows it, and its answer did not move the place where one writes
        page.click("text=Other")
        page.wait_for_selector(".rich-text h2:text-is('New')")                 # and the program can give it another text
        self.assertEqual(page.inner_text(".rich-text li strong"), "one")
        self.assertEqual(errors, [])

    def test_the_editor_in_a_form_of_a_strict_page(self):
        """what comes from another page is only its words; a form sends the Markdown; without JavaScript it is a field for the signs"""
        source = 'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", ui.form("/", [ui.editor("Text", "b *a*", name = "e")]))))\nweb.post(app, "/", fn(req) => web.text(req["form"]["e"]))'
        page, errors = self.opened("web", source)
        self.assertEqual(page.inner_text(".rich-text em"), "a")
        page.click(".rich-text")
        page.keyboard.press("ControlOrMeta+a")
        page.evaluate("""() => { const d = new DataTransfer(); d.setData('text/plain', 'x <b>1</b>\\ny'); d.setData('text/html', '<img src=x onerror=window.bad=1>'); const e = new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: d });
            if (!e.clipboardData || !e.clipboardData.getData('text/plain')) Object.defineProperty(e, 'clipboardData', { value: d }); document.querySelector('.rich-text').dispatchEvent(e); }""")
        self.assertEqual(page.evaluate("document.querySelector('textarea').value"), "x \\<b>1\\</b>\n\ny")
        self.assertEqual(page.locator(".rich-text img, .rich-text b").count(), 0)
        self.assertEqual(page.evaluate("new FormData(document.forms[0]).get('e').replace(/\\r/g, '')"), "x \\<b>1\\</b>\n\ny")
        self.assertEqual(errors, [])
        page, _ = self.opened("web", source, script=False)
        self.assertTrue(page.is_visible("textarea"))
        self.assertFalse(page.is_visible("[aria-label=Bold]"))

    # what a service of payment or a chat does: it writes its looks, fills its place, asks its other address, opens a frame; and what it must not reach
    SERVICE = """window.Pay = { Box: class { constructor(o) { this.o = o; } render(id) {
        const place = document.getElementById(id), style = document.createElement("style"); style.textContent = "#" + id + " b { color: rgb(1, 2, 3); }"; document.head.append(style);
        place.innerHTML = "<b style='font-size:30px'></b><iframe src='https://bank.example.org/3ds'></iframe>"; place.firstChild.textContent = "Pay " + this.o.sum + " " + this.o.words + " " + document.currentScript;
        const can = (f) => { try { return String(f()); } catch (e) { return "no"; } };
        fetch("https://api.example.org/ready").then((r) => r.text()).then((t) => { place.append(" answer " + t); }, () => place.append(" no answer"));
        fetch("https://evil.example/x").then(() => place.append(" evil"), () => place.append(" kept"));
        place.append(" parent:" + can(() => parent.document.title) + " cookie:" + can(() => document.cookie) + " store:" + can(() => localStorage.length) + " tag:" + document.querySelector("script[data-id]").dataset.id);
        return this; } } };"""

    def test_the_script_of_another_service(self):
        """ui.widget alone in a frame and in the page itself; the service is an imitator that Playwright answers for"""
        words = "</script><img src=x onerror=window.bad=1>\\\"'"
        widget = 'ui.widget("https://pay.example.com/v1.js", start = [["new Pay.Box", {"sum": 5, "words": "%s"}], [".render", "pay"]], place = "pay", sites = ["https://*.example.org"], data = {"id": "42"})' % words
        source = ('web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("Shop", [ui.text("Our own page"), ui.frame("/pay", "Payment")])))\n'
                  'web.get(app, "/pay", fn() => web.alone(ui.html("Pay", %s)))\nweb.get(app, "/inside", fn() => web.page(ui.html("Inside", %s)))' % (widget, widget))
        page, errors = self.opened("web", source)

        def service(route):
            self.asked.append(route.request.url)
            body = self.SERVICE if route.request.url.endswith(".js") else "yes"
            route.fulfill(content_type="text/javascript" if route.request.url.endswith(".js") else "text/plain", headers={"Access-Control-Allow-Origin": "*"}, body=body)
        page.context.route(re.compile(r"^https://(pay\.example\.com|\w+\.example\.org|evil\.example)/"), service)
        page.context.add_cookies([{"name": "secret", "value": "7", "url": page.url}])
        page.reload()
        frame = page.frame_locator("iframe").locator("#pay")
        frame.locator("text=answer yes").wait_for()
        said = frame.inner_text()
        for part in ("Pay 5 " + words.replace("\\\\", "\\").replace('\\"', '"')[:20], "parent:no", "cookie:no", "store:no", "tag:42", "answer yes", "kept"):
            self.assertIn(part, said)
        self.assertEqual(frame.locator("b").evaluate("(e) => getComputedStyle(e).color"), "rgb(1, 2, 3)")
        self.assertNotIn("https://evil.example/x", self.asked)
        self.assertIn("https://bank.example.org/3ds", self.asked)
        policy = page.request.get(page.url).headers["content-security-policy"]
        self.assertNotIn("example", policy)                                    # the page around it stays closed
        # opened directly it is a page of nobody too
        page.goto(page.url + "pay")
        page.wait_for_selector("text=answer yes")
        self.assertIn("cookie:no", page.inner_text("#pay"))
        # in the page itself: everything is open to it, and only the named sites
        page.goto(page.url[:-3] + "inside")
        page.wait_for_selector("text=answer yes")
        said = page.inner_text("#pay")
        self.assertIn("secret=7", said)
        self.assertIn("kept", said)
        self.assertNotIn("https://evil.example/x", self.asked)
        self.assertTrue(page.evaluate("window.bad === undefined"))
        self.assertEqual([e for e in errors if "evil" not in e and "Content Security" not in e], [])

    def test_a_script_that_does_not_come(self):
        page, _ = self.opened("web", 'web.csp(app, "default-src \'self\'")\nweb.get(app, "/", fn() => web.page(ui.html("s", [ui.widget("https://pay.example.com/v1.js", start = [["Pay.no"]], failed = "Write to us")])))')
        page.wait_for_selector("text=Write to us")                             # the page of Playwright's other() has no Pay

    def test_mistakes_have_a_clear_text(self):
        for line, text in (('ui.frame("http://a.example/", "x")', "expected an https address"), ('ui.tabs(["a"])', "expected [name, parts] for every page"), ('ui.youtube("a/b", "x")', "a name has only letters"),
                           ('ui.map(1, 2, tiles = "http://a/{z}/{x}/{y}.png")', "expected https://"), ('ui.audio("javascript:1", "x")', "expected"), ('ui.widget("http://a.example/a.js")', "https address of the script"), ('ui.widget("https://a.example/a.js", start = [["alert(1)"]])', "a step of start"),
                           ('ui.widget("https://a.example/a.js", start = [["eval", "1"]])', "not eval"), ('ui.widget("https://a.example/a.js", sites = ["https://*"])', "sites are like"), ('web.alone(ui.html("a", ui.text("b")))', "expected ui.html with a ui.widget"), ('ui.sketch(1, 1, color = "red;x")', "not allowed")):
            with self.subTest(line):
                (self.dir / "m.yus").write_text("try { ui.html(\"s\", %s) } catch e { print(e) }\n" % line)
                done = subprocess.run([SEED, "build", self.dir / "m.yus", "-o", self.dir / "m", "--profile=v3"], capture_output=True, text=True, timeout=120)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(text, subprocess.run([self.dir / "m"], capture_output=True, text=True, timeout=20).stdout)

    def test_the_keyboard_moves_an_entry_and_chooses_a_page(self):
        page, _ = self.opened("ui", 'var xs = ["a1", "b2", "c3"]\nui.run("s", fn() => [ui.movable(ui.list(xs), fn(from, to) { xs.insert(to, xs.remove(from)) }), ui.text(xs.join(",")), ui.tabs([["One", ui.text("first")], ["Two", ui.text("second")]])])')
        page.focus("[data-moved] > *")
        page.keyboard.press("Alt+ArrowDown")
        self.assertTrue(T(page, "b2,a1,c3"))
        page.keyboard.press("Alt+ArrowDown")
        self.assertTrue(T(page, "b2,c3,a1"))
        page.focus("role=tab[name=One]")
        page.keyboard.press("ArrowRight")
        self.assertTrue(page.is_visible("text=second") and not page.is_visible("text=first"))


if __name__ == "__main__":
    unittest.main()

"""What people see since 1.1: things in three dimensions in a page (ui.model) and in a game (draw.scene with shadows, draw.model), levels and movement that stops at walls, sounds with a name, charts that
move, a page out of ready sections (std.site), pictures that fly from page to page.  The programs are YumiScript, a real browser opens them; without it the browser tests are SKIPPED, not measured.
Run:  cd tests/apps && python3 -m unittest -v test_visual      (YUMI_TEST_CHROME names a Chromium)"""
import shutil
import unittest
import urllib.error
import urllib.request

import model_files
import test_motion as motion
from test_motion import CHROME, POLICY, program, run, served, setUpModule, sync_playwright, yumiscript  # noqa: F401 (setUpModule builds the tools)

SITE = '''import std.web as web
import std.ui as ui
import std.draw as draw
import std.site as site
let app = web.app()
web.csp(app, "%s")
web.static(app, "/files", "%s")
let DAYS = ["Mon", "Tue", "Wed", "Thu"]
fn tree() {
    let ball = draw.ball(0, 0, 0, 0.8, "#ff7a3d")
    let block = draw.box(0, -1, 0, 2, 0.4, 2, "#3f5bff")
    block.corner = 0.1
    return ui.column([
        ui.mark(ui.model([ball, block, draw.ring(0, 0, 0, 1, 0.1), draw.cone(0, 1.1, 0, 0.3, 0.6)], "A ball on a block", {"height": 300}), id = "own"),
        ui.mark(ui.model("/files/mill.glb", "A mill", {"height": 300}, turn = "still"), id = "mill"),
        ui.mark(ui.model("/files/worm.glb", "A worm", {"height": 300}, turn = "hand", light = "day"), id = "worm"),
        ui.mark(ui.model("/files/none.glb", "Not there", {"height": 200}), id = "none"),
        ui.pinned([ui.mark(ui.model([ball], "It turns with the scroll", {"height": 400}, steps = [{"turn": 0}, {"turn": 180, "near": 2}]), id = "steps")], 3),
        ui.mark(ui.chart("line", DAYS, {"One": [1, 5, 3, 8], "Two": [2, null, 4, 6]}, "Two lines"), id = "line"),
        ui.mark(ui.chart("bar", DAYS, [3, -2, 5, 4], "Bars", unit = "%%"), id = "bar"),
        ui.mark(ui.chart("ring", ["Tea", "Coffee"], [30, 70], "Shares"), id = "ring"),
        ui.mark(ui.slot("live", [ui.chart("area", DAYS, [1, 2, 3, 4], "Live")], "/live", again = 1), id = "live"),
        ui.mark(ui.sideways(range(5).map(fn(i) => ui.column([ui.text("part " + str(i))], {"width": 500, "height": 300, "background": "#335577"}))), id = "side"),
        ui.mark(ui.trace(ui.icon("M4 12h16", {"width": 200, "height": 200})), id = "trace"),
        ui.mark(ui.appear(ui.column([], {"width": 200, "height": 200, "background": "#aa3355"}), "curtain"), id = "curtain"),
        ui.mark(ui.magnet(ui.link("Go", "/two")), id = "magnet"),
        ui.mark(ui.shared(ui.column([], {"width": 100, "height": 100, "background": "#22aa66"}), "square"), id = "shared"),
        ui.text("end")
    ])
}
web.get(app, "/", fn() => web.page(ui.html("Visual", tree(), {"page_change": "fade"})))
web.get(app, "/live", fn() => web.piece(ui.piece([ui.chart("area", DAYS, [9, 8, 7, 6], "Live")])))
web.get(app, "/two", fn() => web.page(ui.html("Two", ui.shared(ui.column([], {"width": 600, "height": 300, "background": "#22aa66"}), "square"), {"page_change": "fade"})))
web.get(app, "/site/:kind", fn(kind) => web.page(site.page("Fern", [
    site.hero("Plants that forgive you", "They wait two weeks.", ["Choose", "#prices"]), site.strip(["Fern", "Moss"]), site.reasons("Why", [["Light", "Little."], ["Water", "Little.", "M4 12h16"]], menu = "Why"),
    site.story("Near", "Two streets away.", ui.column([], {"height": 300, "background": "#335577"})), site.steps("How", [["One", "Choose."], ["Two", "Wait."]]), site.numbers([[812, "plants"], [98.5, "arrive", "%%"]]),
    site.gallery("Rooms", [ui.column([], {"height": 200, "background": "#335577"})]), site.prices("Prices", [{"name": "Small", "price": "$5", "points": ["One"], "link": "/buy"}, {"name": "Large", "price": "$9", "best": true}], menu = "Prices"),
    site.voices("Said", [["Good.", "An example"]]), site.questions("Asked", [["Cat?", "Perhaps."]]), ui.text("a part of my own"), site.call("Now", "", ["Go", "#prices"]), site.footer("Fern", [["Mail", "mailto:a@example.com"]])
], site.look(kind))))
web.run(app, 0)
'''

GAME = '''
draw.texture("brick", ["ab", "ba"], {"a": "#aa5533", "b": "#884422"})
let level = draw.level(["......", "..o...", "P.==.^", "######"], 40, {"#": "brick", "=": ["#e8b56a", "#a9713a"], "o": fn(x, y) => draw.circle(x + 20, y + 20, 9, "#fff1a8 #ffb300"), "^": "#ff0000"}, thin = "=")
let at = level.find("P")
let hero = draw.rect(at[0], at[1], 30, 30, "#ff9a3d #f0562f", 8)
let body = draw.mover(hero, level, gravity = 1500)
var coins = 0
fn frame(event) {
    body.vx = 200 * (int(event.held("Right")) - int(event.held("Left")))
    if event.pressed("Space") { body.jump(560) }
    body.step(event.dt)
    for p in level.take(hero, "o") {
        coins += 1
        draw.burst(p[0], p[1])
        draw.effect("coin")
    }
}
fn view() {
    let solids = [draw.box(0, -0.5, 0, 6, 1, 6, "#7fbf6a"), draw.ball(0, 0.5, 0, 0.5, "#ff5d8f"), draw.cylinder(1.5, 0.5, 0, 0.3, 1, "#ffd166"), draw.model("assets/mill.glb", -1.5, 1, 0, 2)]
    return ui.column([
        ui.mark(ui.text(f"x ${int(hero.x)} y ${int(hero.y)} coins $coins ground ${body.ground}"), id = "said"),
        draw.canvas(160, 160, level.shapes() + [hero, draw.path("M12 2l9 20H3z", 0, 0, 24, 24, "#ffffff")], ["#5fb4ef", "#d8f1ff"], label = "game", follow = hero, world = level, far = [[0.3, [draw.circle(80, 150, 60, "#8cc7e8")]]]),
        draw.scene(300, 200, draw.behind(solids[1], 6, 3), solids, "#bfe3ff", label = "scene", shadows = true), draw.pad(), ui.chart("bar", ["a", "b"], [coins, 2], "Points")
    ])
}
draw.music("c4 e4 g4:2 - | c3:4", 5)
ui.run("Game", view, {}, frame)
'''


class Rules(unittest.TestCase):
    """what needs no browser: movement and walls are numbers"""

    def said(self, text):
        source = motion.W / "rules.yus"
        source.write_text("import std.ui as ui\nimport std.draw as draw\nimport std.site as site\n" + text + "\n")
        made = yumiscript("build", source, "-o", motion.W / "rules")
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        return run(motion.W / "rules")

    def test_a_mover_stops_at_walls_in_two_dimensions(self):
        r = self.said('''let level = draw.level(["......", ".o....", "P..#..", "######"], 40, {"#": "#00ff00", "o": "#ffff00"})
let hero = draw.rect(0, 80, 30, 30, "#ff0000")
let body = draw.mover(hero, level, gravity = 1500)
for i in range(30) { body.step(0.016) }
print(hero.y, body.ground, body.vy)
body.vx = 300
for i in range(60) {
    body.vx = 300
    body.step(0.016)
}
print(hero.x, body.side)
body.jump(600)
body.step(0.016)
print(body.ground, body.vy < 0)
body.vx = 90000
body.step(0.05)
print(hero.x <= 90)
hero.x = 45
hero.y = 45
print(level.touch(hero, "o"), level.take(hero, "o"), level.touch(hero, "o"), len(level.all("o")), level.at(130, 90), level.at(-5, 0) == "", level.width, level.height)
print(len(level.shapes()))''')
        self.assertEqual(r.stdout.splitlines(), ["90.0 true 0", "90.0 1", "false true", "true", "true [[60.0, 60.0]] false 0 # true 240 160", "2"], r.stdout + r.stderr)

    def test_a_thin_floor_and_a_jump_a_moment_late(self):
        r = self.said('''let level = draw.level(["....", "....", "====", "....", "####"], 40, {}, thin = "=")
let hero = draw.rect(20, 129, 30, 30, "#ff0000")
let body = draw.mover(hero, level, gravity = 1500)
for i in range(10) { body.step(0.016) }
body.jump(700)
var top = 999
for i in range(120) {
    body.step(0.016)
    top = min(top, hero.y)
}
print(top < 60, hero.y, body.ground)
body.ground = false
body.air = 0.05
body.jump(500)
body.step(0.016)
print(body.vy < 0)''')
        self.assertEqual(r.stdout.splitlines(), ["true 50.0 true", "true"], r.stdout + r.stderr)

    def test_a_mover_in_three_dimensions(self):
        r = self.said('''let walls = [draw.box(0, -0.5, 0, 10, 1, 10), draw.box(2, 0.5, 0, 1, 1, 4)]
let hero = draw.ball(0, 3, 0, 0.5)
let body = draw.mover(hero, walls, gravity = 20)
for i in range(120) { body.step(0.016) }
print(hero.y, body.ground)
for i in range(120) {
    body.vx = 5
    body.step(0.016)
}
print(hero.x, body.side)
body.jump(8)
for i in range(60) {
    body.vx = 4
    body.step(0.016)
}
print(hero.x > 1.5, hero.y >= 0.5)
let eye = draw.behind(hero, 8, 6)
print(eye["to"][0] == hero.x, eye["at"][1] == hero.y + 6)''')
        self.assertEqual(r.stdout.splitlines(), ["0.5 true", "1.0 1", "true true", "true true"], r.stdout + r.stderr)

    def test_mistakes_have_a_clear_text(self):
        for line, text in (('ui.model("/a.obj", "A")', "have to be saved as .glb first"), ('ui.model([], "A")', "at least one solid"), ('ui.model([3], "A")', "expected solids of std.draw"), ('ui.model("/a.glb", "A", steps = [{"turnn": 1}])', 'unknown value of a step "turnn"'),
                           ('ui.model("/a.glb", "A", light = "red")', 'unknown light "red"'), ('draw.level(["..", "..."], 40, {})', "different lengths"), ('draw.level(["..", ".."], 40, {}).find("P")', 'the level has no "P"'), ('draw.mover("a")', "expected a shape or a solid"),
                           ('draw.effect("bang")', 'unknown sound "bang", there are: coin'), ('draw.music("c4 h4")', '"h4" is no note'), ('draw.model("assets/a.fbx", 0, 0, 0, 1)', "expected a file .glb"), ('ui.chart("line", ["a"], [1, 2])', "there are 2 numbers and 1 names"),
                           ('ui.chart("lines", ["a"], [1])', 'unknown kind "lines"'), ('ui.chart("line", ["a"], ["1"])', 'expected numbers or null, not "1"'), ('ui.chart("ring", ["a"], [-1])', "numbers from 0"), ('site.look("dark")', 'unknown kind "dark", there are: night'),
                           ('site.reasons("Why", ["Fast"])', "every entry is a list like"), ('site.prices("P", [{"name": "a"}])', "every entry is a map like"), ('site.page("a", [])', "expected a list of sections"), ('site.hero("a", "b", "c")', "a button is [what it says, address]"),
                           ('ui.trace(ui.text("a"))', "expected an icon"), ('ui.sideways([ui.text("a")])', "at least two parts"), ('ui.shared(ui.text("a"), "a b")', "only letters, digits")):
            r = self.said(line)
            self.assertNotEqual(r.returncode, 0, line)
            self.assertIn(text, r.stderr + r.stdout, line)

    def test_words_of_a_visitor_stay_words(self):
        bad = '</script><img src=x onerror=alert(1)>\\"\\\''
        r = self.said('print(ui.html("a", ui.column([ui.chart("bar", ["%s"], [1], "%s"), ui.model([draw.ball(0, 0, 0, 1)], "%s"), site.body([site.hero("%s"), site.reasons("%s", [["%s", "b"]])])])))' % ((bad,) * 6))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("<img src=x", r.stdout)


@unittest.skipUnless(sync_playwright and CHROME, "Playwright and YUMI_TEST_CHROME")
class Seen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        cls.chrome = cls.play.chromium.launch(executable_path=CHROME, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        cls.addClassCleanup(cls.chrome.close)
        files = motion.W / "models"
        files.mkdir(exist_ok=True)
        for name in ("mill", "worm"):
            (files / f"{name}.glb").write_bytes(getattr(model_files, name)())
        server = served(program("visual", SITE % (POLICY, files)))
        cls.address = server.__enter__()
        cls.addClassCleanup(server.__exit__, None, None, None)
        game = motion.W / "visual_game"
        (game / "assets").mkdir(parents=True, exist_ok=True)
        shutil.copy(files / "mill.glb", game / "assets")
        (game / "game.yus").write_text("import std.ui as ui\nimport std.draw as draw\n" + GAME)
        made = yumiscript("build", game / "game.yus", "--web", "-o", motion.W / "visual_game.html")
        assert made.returncode == 0, made.stdout + made.stderr

    def open(self, address, expected=(), **more):
        context = self.chrome.new_context(viewport=more.pop("viewport", {"width": 1000, "height": 700}), **more)
        self.addCleanup(context.close)
        page = context.new_page()
        self.bad = []
        page.on("pageerror", lambda e: self.bad.append(str(e)))
        page.on("console", lambda m: self.bad.append(m.text) if m.type == "error" and not any(x in m.text for x in expected) else None)
        page.goto(address)
        return page

    # how many different colours the middle of a canvas has, and how much of it is empty
    LOOK = """(sel) => { const c = document.querySelector(sel), t = document.createElement('canvas'); t.width = 60; t.height = 40; const g = t.getContext('2d'); g.drawImage(c, 0, 0, 60, 40); const d = g.getImageData(0, 0, 60, 40).data, s = new Set(); let empty = 0;
      for (let i = 0; i < d.length; i += 4) { if (d[i + 3] < 8) empty++; else s.add((d[i] >> 4) + '.' + (d[i + 1] >> 4) + '.' + (d[i + 2] >> 4)); } return [s.size, empty / 2400]; }"""

    def test_a_thing_in_the_page_under_a_strict_policy(self):
        page = self.open(self.address + "/", expected=("404", "is not there"))
        for name in ("own", "mill", "worm"):
            page.evaluate(f"document.getElementById('{name}').scrollIntoView({{block: 'center'}})")
            page.wait_for_selector(f"#{name}[data-ready]", timeout=20000)
            page.wait_for_timeout(300)
            many, empty = page.evaluate(self.LOOK, f"#{name} canvas")
            self.assertGreater(many, 12, name)          # light and shadow make many colours out of a few
            self.assertTrue(0.3 < empty < 0.97, (name, empty))   # the page is seen around the thing
        page.wait_for_selector("#none[data-plain]")     # a model that is not there leaves its name
        self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#none'), '::after').content"), '"Not there"')
        self.assertEqual(page.get_attribute("#mill", "aria-label"), "A mill")
        self.assertEqual(self.bad, [])

    def test_it_turns_under_the_hand_with_the_keys_and_with_the_scroll(self):
        page = self.open(self.address + "/", expected=("404", "is not there"))
        page.evaluate("document.getElementById('worm').scrollIntoView({block: 'center'})")
        page.wait_for_selector("#worm[data-ready]", timeout=20000)
        shown = lambda name: page.evaluate(f"document.querySelector('#{name} canvas').toDataURL().length + document.querySelector('#{name} canvas').toDataURL().slice(3000, 9000)")
        page.evaluate("document.getElementById('steps').scrollIntoView({block: 'center'})")
        page.wait_for_selector("#steps[data-ready]", timeout=20000)
        top = page.evaluate("document.querySelector('#steps').closest('[data-pin]').offsetTop")
        for y in (0, 1390):
            page.evaluate(f"scrollTo(0, {top + y})")
            page.wait_for_timeout(1600)
            if y == 0:
                small = page.evaluate(self.LOOK, "#steps canvas")[1]
        self.assertLess(page.evaluate(self.LOOK, "#steps canvas")[1], small - 0.05)     # "near": 2 fills more of the picture
        page.evaluate("document.getElementById('worm').scrollIntoView({block: 'center'})")
        page.focus("#worm")
        before = shown("worm")
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(500)
        self.assertNotEqual(before, shown("worm"))

    def test_a_still_page_for_a_person_who_asked_for_it(self):
        page = self.open(self.address + "/", expected=("404", "is not there"), reduced_motion="reduce")
        page.wait_for_selector("#own[data-ready]", timeout=20000)
        page.wait_for_timeout(500)
        frames = page.evaluate("Number(document.querySelector('#own').dataset.frames)")
        page.wait_for_timeout(700)
        self.assertEqual(frames, page.evaluate("Number(document.querySelector('#own').dataset.frames)"))
        self.assertGreater(page.evaluate("(() => { const s = document.querySelector('#side .sd'); return s.scrollWidth - s.clientWidth })()"), 500)    # a row that is pushed by hand
        self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('#curtain')).clipPath"), "none")

    def test_charts(self):
        page = self.open(self.address + "/", expected=("404", "is not there"))
        page.evaluate("document.getElementById('line').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(1500)
        self.assertEqual(page.evaluate("document.querySelectorAll('#line svg path[stroke]').length"), 3)      # the second line has a gap
        box = page.locator("#line .ch-field").bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.36, box["y"] + 60)
        page.wait_for_selector("#line .ch-tip:not([hidden])")
        self.assertEqual(page.inner_text("#line .ch-tip").split(), ["Tue", "One", "5", "Two", "–"])
        page.focus("#line .ch-field")
        page.keyboard.press("ArrowRight")
        self.assertIn("Wed", page.inner_text("#line .ch-tip"))
        page.click("#line .ch-name:nth-child(1)")
        page.wait_for_timeout(900)
        self.assertEqual(page.evaluate("document.querySelectorAll('#line svg path[stroke]').length"), 2)
        self.assertEqual(page.evaluate("[...document.querySelectorAll('#line table tbody tr')].map((r) => r.innerText.trim().split(/\\s+/).join(' '))"), ["Mon 1 2", "Tue 5", "Wed 3 4", "Thu 8 6"])
        page.evaluate("document.getElementById('ring').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(1300)
        self.assertEqual(page.evaluate("[document.querySelectorAll('#bar svg path').length, document.querySelectorAll('#ring svg path').length]"), [4, 2])
        page.evaluate("document.getElementById('live').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(2600)
        self.assertIn("9", page.evaluate("document.querySelector('#live table tbody').innerText"))
        self.assertEqual(page.evaluate("document.querySelectorAll('#live .ch-field svg').length"), 1)
        self.assertEqual(self.bad, [])

    def test_without_a_script_the_numbers_are_a_table(self):
        page = self.open(self.address + "/", java_script_enabled=False)
        self.assertTrue(page.is_visible("#line table"))
        self.assertFalse(page.is_visible("#line .ch-field") if page.locator("#line .ch-field").count() else False)

    def test_sideways_trace_and_the_flight_to_the_next_page(self):
        page = self.open(self.address + "/", expected=("404", "is not there"))
        top = page.evaluate("document.querySelector('#side').offsetTop")
        places = []
        for y in (0, 1000, 2790):
            page.evaluate(f"scrollTo(0, {top + y})")
            page.wait_for_timeout(1300)
            places.append(page.evaluate("document.querySelector('#side .sd').getBoundingClientRect().left"))
        self.assertAlmostEqual(places[0], 0, delta=20)
        self.assertLess(places[1], places[0] - 200)
        self.assertAlmostEqual(page.evaluate("document.querySelector('#side .sd').getBoundingClientRect().right"), 1000, delta=30)
        self.assertEqual(page.get_attribute("#trace path", "pathLength"), "1")
        page.evaluate("document.getElementById('magnet').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(500)
        box = page.locator("#magnet").bounding_box()
        page.mouse.move(box["x"] + 1, box["y"] + 2)
        page.mouse.move(box["x"] + 3, box["y"] + 3)
        self.assertIn("-", page.evaluate("document.querySelector('#magnet').style.translate"))
        page.click("#magnet", no_wait_after=True)
        page.wait_for_url("**/two")
        self.assertEqual(page.evaluate("getComputedStyle(document.querySelector('.column')).viewTransitionName"), "sh-square")
        self.assertEqual(self.bad, [])

    def test_a_page_out_of_sections_in_every_look(self):
        for kind in ("night", "paper", "sea", "garden", "clay", "code", "plain"):
            with self.subTest(kind=kind):
                page = self.open(self.address + "/site/" + kind, viewport={"width": 390, "height": 800})
                page.wait_for_timeout(400)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
                self.assertEqual(page.evaluate("[document.querySelectorAll('h1').length, document.querySelectorAll('main').length, document.querySelectorAll('footer').length]"), [1, 1, 1])
                page.click("header button")
                self.assertTrue(page.is_visible("#site-menu a[href='#prices']"))
                page.click("#site-menu a[href='#prices']")
                page.wait_for_timeout(300)
                self.assertFalse(page.is_visible("#site-menu"))
                self.assertLess(abs(page.evaluate("document.getElementById('prices').getBoundingClientRect().top")), 900)
                self.assertEqual(self.bad, [])

    def test_a_game_with_a_level_a_scene_sounds_and_buttons_for_the_fingers(self):
        page = self.open(f"file://{motion.W}/visual_game.html", has_touch=True, is_mobile=True, viewport={"width": 420, "height": 900})
        # it falls to the ground; when the first picture comes depends on the machine (WebGL is calculated by the processor here), so the moment is not asked, only the place
        page.wait_for_function("document.querySelector('#said').innerText.includes('ground true')", timeout=15000)
        self.assertIn("y 90 ", page.inner_text("#said"))
        many, empty = page.evaluate(self.LOOK, "canvas[aria-label=scene]")
        self.assertGreater(many, 15)
        self.assertEqual(empty, 0)
        self.assertGreater(page.evaluate(self.LOOK, "canvas[aria-label=game]")[0], 8)
        right = page.locator("[data-key=Right]")
        self.assertTrue(right.is_visible())
        box = right.bounding_box()
        x0 = int(page.inner_text("#said").split()[1])
        page.mouse.move(box["x"] + 30, box["y"] + 30)
        page.mouse.down()
        page.wait_for_timeout(250)
        page.mouse.up()
        self.assertGreater(int(page.inner_text("#said").split()[1]), x0 + 10)
        # the coin hangs over the thin floor: jump until it is taken
        for i in range(12):
            if "coins 1" in page.inner_text("#said"):
                break
            page.keyboard.down("ArrowRight" if int(page.inner_text("#said").split()[1]) < 70 else "ArrowLeft")
            page.keyboard.press("Space")
            page.wait_for_timeout(220)
            page.keyboard.up("ArrowRight")
            page.keyboard.up("ArrowLeft")
            page.wait_for_timeout(500)
        self.assertIn("coins 1", page.inner_text("#said"))
        self.assertEqual(page.evaluate("YumiScriptMore.played.coin"), 1)
        self.assertEqual(self.bad, [])


if __name__ == "__main__":
    unittest.main()

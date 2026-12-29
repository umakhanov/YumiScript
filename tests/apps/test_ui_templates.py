"""The application templates ui, desktop, mobile, game2d and game3d: made by `yumiscript init`, tested, built and used in Chromium on a phone and a desktop screen.

Run:  cd tests/apps && python3 -m unittest -v test_ui_templates     (Linux x86-64; wants Playwright with Chromium, YUMI_TEST_CHROME)
YUMI_UI_PICTURES=DIR keeps the screenshots.  Not measured: a real phone, the frame rate (test_ui.py), sound that a person hears."""
import os
import sys
import tempfile
from pathlib import Path
import unittest

import test_ui
from test_ui import CHROME, ROOT, SEED, run, sync_playwright

NAMES = ("ui", "desktop", "mobile", "game2d", "game3d")
PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2}
WIDE = {"viewport": {"width": 1280, "height": 860}}
TOOLS = {}


def setUpModule():
    test_ui.setUpModule()
    for name, source in (("yumiscript-ypm", "selfhost/ypm/main.yus"), ("yumiscript-vm", "selfhost/vm/yumiscript_vm.yus"), ("yumiscript-edit", "selfhost/cli/edit.yus")):
        made = run(SEED, "build", ROOT / source, "-o", test_ui.W / name, "--profile=v3")
        assert made.returncode == 0, made.stdout + made.stderr
        TOOLS[name] = test_ui.W / name


def yumiscript(*words, **more):
    env = {**os.environ, "YUMI_YUMIC": str(SEED), "YUMI_YPM": str(TOOLS["yumiscript-ypm"]), "YUMI_VM": str(TOOLS["yumiscript-vm"]), "YUMI_EDIT": str(TOOLS["yumiscript-edit"]), "YUMI_TEMPLATES": str(ROOT / "yumiscript_core/templates"), "HOME": str(test_ui.W)}
    return run(test_ui.W / "yumiscript", *words, env=env, **more)


def project(name):
    where = test_ui.W / "projects" / name
    if not where.exists():
        where.parent.mkdir(exist_ok=True)
        made = yumiscript("init", name, "--template", name, cwd=where.parent)
        assert made.returncode == 0, made.stdout + made.stderr
    return where


def page_of(name):
    where = project(name)
    out = where / "page.html"
    if not out.exists():
        made = yumiscript("build", "--web", "-o", "page.html", cwd=where)
        assert made.returncode == 0, made.stdout + made.stderr
    return out


class Projects(unittest.TestCase):
    def test_the_first_five_lines_of_the_readme(self):
        for name in NAMES:
            with self.subTest(template=name):
                where = project(name)
                self.assertEqual({p.suffix for p in where.rglob("*") if p.is_file() and p.name != ".gitignore"} - {".yus", ".md", ".toml", ".lock"}, set())
                done = yumiscript("test", cwd=where)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("1/1 passed", done.stdout)
                checked = yumiscript("check", "src/main.yus", cwd=where)
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                self.assertTrue(page_of(name).is_file())
                program = yumiscript("build", "--desktop", "-o", "app", cwd=where)
                self.assertEqual(program.returncode, 0, program.stdout + program.stderr)
                with test_ui.desktop(where / "app") as url:
                    self.assertRegex(url, r"^http://127\.0\.0\.1:")


@unittest.skipUnless(sync_playwright and CHROME, "Playwright or Chromium is not there")
class Used(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        cls.chrome = cls.play.chromium.launch(executable_path=CHROME, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        cls.addClassCleanup(cls.chrome.close)

    # the frames of the browser can be held back (stopped: a hidden page) or come late (slow: a weak phone)
    FRAMES = """window.real = window.requestAnimationFrame.bind(window); window.waiting = []; window.stopped = false; window.slow = () => 0;
        window.requestAnimationFrame = (f) => { if (window.stopped) { window.waiting.push(f); return 0; } const late = window.slow(); return late ? setTimeout(() => window.real(f), late) : window.real(f); };"""

    def open(self, name, screen, frames=""):
        context = self.chrome.new_context(**screen)
        context.add_init_script(self.FRAMES + frames)
        self.addCleanup(context.close)
        page = context.new_page()
        self.problems = []
        page.on("pageerror", lambda e: self.problems.append(str(e)))
        page.goto(f"file://{page_of(name)}")
        page.wait_for_selector("html[data-ready]")
        self.addCleanup(lambda: self.assertEqual(self.problems, []))
        return page

    def shot(self, page, name):
        """a picture for a person to look at, and what can be checked without one: nothing is wider than the screen, no error stands on the page"""
        where = Path(os.environ.get("YUMI_UI_PICTURES") or test_ui.W)
        page.wait_for_timeout(250)
        page.screenshot(path=where / f"{name}.png")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), page.viewport_size["width"], name)
        self.assertEqual(page.locator("#yumiscript-error").count(), 0)

    def test_the_reading_list(self):
        for screen, size in ((PHONE, "phone"), (WIDE, "wide")):
            page = self.open("ui", screen)
            self.shot(page, f"ui-{size}")
            page.click("text=Add a book")
            page.get_by_label("Title", exact=True).fill("Rain and Rails")
            page.get_by_label("Author", exact=True).fill("N. Vale")
            self.shot(page, f"ui-{size}-dialog")
            page.click("dialog button:text-is('Add')")
            page.wait_for_selector("text=by N. Vale")
            page.get_by_label("Search by title or author").fill("rails")
            page.wait_for_function("document.querySelectorAll('select').length === 1")
            page.select_option("select", "Finished")
            page.click("[aria-label='4 stars']")
            page.reload()
            page.wait_for_selector("text=by N. Vale")
            page.get_by_label("Search by title or author").fill("rails")
            page.wait_for_function("document.querySelectorAll('select').length === 1")
            self.assertEqual(page.input_value("select"), "Finished")
            page.context.close()

    def test_the_notes(self):
        for screen, size in ((PHONE, "phone"), (WIDE, "wide")):
            page = self.open("desktop", screen)
            self.shot(page, f"desktop-{size}")
            page.click("button:text-is('New')")
            page.get_by_label("Title", exact=True).fill("Shopping")
            page.get_by_label("Text", exact=True).fill("Bread, milk\nand tea")
            page.wait_for_selector("text=4 words")
            page.get_by_text("Dark", exact=True).click()
            self.shot(page, f"desktop-{size}-dark")
            self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(23, 21, 18)")
            page.reload()
            page.wait_for_selector("text=4 words")                                     # the note and the colours are kept
            self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(23, 21, 18)")
            with page.expect_download() as caught:
                page.click("text=Export all")
            self.assertIn("and tea", Path(caught.value.path()).read_text())
            page.click("button:text-is('Delete')")
            page.click("dialog button:text-is('Delete')")
            page.wait_for_selector("text=Welcome")
            self.assertEqual(page.get_by_text("Bread, milk").count(), 0)
            page.context.close()

    def test_the_habits(self):
        page = self.open("mobile", PHONE)
        self.shot(page, "mobile-empty")
        page.tap("text=Add a habit")
        self.shot(page, "mobile-add")
        page.tap("text=Drink water")
        page.tap("text=Add a habit")
        page.get_by_label("What do you want to do every day?").fill("Sing")
        page.tap("button:text-is('Add')")
        page.wait_for_selector("text=0 of 2 done")
        page.tap("[aria-label='Drink water, not done']")
        page.wait_for_selector("text=1 of 2 done")
        page.tap("[aria-label='Sing, not done']")
        page.wait_for_selector("text=Everything done today")
        self.shot(page, "mobile-list")
        page.reload()
        page.wait_for_selector("text=2 of 2 done")
        page.tap("text=Add a habit")
        page.go_back()                                                                 # the system's Back button goes to the list
        page.wait_for_selector("text=2 of 2 done")
        page.tap("text=Remove >> nth=0")
        page.tap("dialog button:text-is('Remove')")
        page.wait_for_selector("text=1 of 1 done")

    def game(self, name, start, again, count, lost):
        for screen, size in ((PHONE, "phone"), (WIDE, "wide")):
            page = self.open(name, screen)
            self.shot(page, f"{name}-{size}-start")
            page.click(f"text={start}") if size == "wide" else page.tap(f"text={start}")
            page.wait_for_function("document.querySelectorAll('dialog').length === 0")
            page.wait_for_timeout(1500)
            self.shot(page, f"{name}-{size}-play")
            before = page.evaluate("YumiScriptUI.stats.frames")
            page.wait_for_timeout(500)
            self.assertGreater(page.evaluate("YumiScriptUI.stats.frames"), before)
            page.keyboard.down("ArrowLeft")                                            # to the edge and stay there: this cannot go well
            page.wait_for_selector(f"text={lost}", timeout=100000)
            page.keyboard.up("ArrowLeft")
            self.shot(page, f"{name}-{size}-lost")
            self.assertGreater(page.evaluate("YumiScriptUI.stats.sounds"), 0)
            page.keyboard.press("Enter")
            page.wait_for_function("document.querySelectorAll('dialog').length === 0")
            page.wait_for_selector(f"text={count} 0")
            page.context.close()

    def test_the_2d_game(self):
        self.game("game2d", "Set sail", "Try again", "Lanterns", "The boat is wet through")

    def test_the_3d_game(self):
        self.game("game3d", "Start", "Try again", "Gems", "Down into the clouds")

    def test_pause_and_sound(self):
        for name, start in (("game2d", "Set sail"), ("game3d", "Start")):
            with self.subTest(game=name):
                page = self.open(name, PHONE)
                page.tap(f"button:text-is('{start}')")
                page.wait_for_function("document.querySelectorAll('dialog').length === 0")
                page.keyboard.press("Escape")
                page.wait_for_selector("dialog >> text=Pause")
                self.shot(page, f"{name}-pause")
                page.tap("text=Go on")
                page.wait_for_function("document.querySelectorAll('dialog').length === 0")
                # the page was hidden for a while: no frames for more than a second
                page.evaluate("window.stopped = true")
                page.wait_for_timeout(1300)
                page.evaluate("window.stopped = false; window.waiting.splice(0).forEach((f) => window.real(f))")
                page.wait_for_selector("dialog >> text=Pause")
                page.tap("text=Go on")
                page.tap("[aria-label='Sound off']")
                page.wait_for_selector("[aria-label='Sound on']")
                page.wait_for_timeout(300)
                before = page.evaluate("YumiScriptUI.stats.sounds || 0")
                page.keyboard.down("ArrowLeft")
                page.wait_for_selector("text=Try again", timeout=100000)
                self.assertEqual(page.evaluate("YumiScriptUI.stats.sounds || 0"), before, "silent")
                page.reload()
                page.wait_for_selector("[aria-label='Sound on']")
                page.context.close()

    def test_the_picture_is_as_sharp_as_the_phone_can_draw_it(self):
        """a phone with three real pixels for one: quick, too slow with many pixels, slow for another reason.  The times of the frames are made here, so the answer does not depend on this computer"""
        clock = """let time = 0; window.requestAnimationFrame = (f) => window.real(() => { const c = document.querySelector('canvas'), w = c ? c.width : 0; time += %s; f(time); });"""
        sizes = set()
        for what, took, low, high in (("quick", "16.7", 3, 3), ("too many pixels", "w > 700 ? 34 : 16.7", 1, 2), ("very slow with every pixel", "w / 12", 1, 1), ("another reason", "34", 3, 3)):
            with self.subTest(phone=what):
                page = self.open("game2d", {**PHONE, "device_scale_factor": 3}, clock % took)
                page.wait_for_function("YumiScriptUI.stats.frames > 330", timeout=100000)
                self.assertTrue(low <= page.evaluate("YumiScriptUI.stats.sharp") <= high, page.evaluate("YumiScriptUI.stats.sharp"))
                self.assertEqual(page.evaluate("document.querySelector('canvas').width"), round(360 * page.evaluate("YumiScriptUI.stats.sharp")))
                sizes.add(page.evaluate("document.querySelector('canvas').getBoundingClientRect().width"))
                page.context.close()
        self.assertEqual(len(sizes), 1, "the size on the screen stays")

    @unittest.skipUnless(os.environ.get("YUMI_UI_SPEED") == "1", "YUMI_UI_SPEED=1 on a quiet machine: NOT MEASURED")
    def test_the_games_at_60_frames_a_second(self):
        """Both games while they are played, on a phone and a wide screen.  The pictures of this Chromium are drawn by the processor (SwiftShader), not by a graphics card."""
        for name, start in (("game2d", "Set sail"), ("game3d", "Start")):
            for screen, size in ((PHONE, "phone"), (WIDE, "wide")):
                with self.subTest(game=name, screen=size):
                    page = self.open(name, screen)
                    page.click(f"text={start}") if size == "wide" else page.tap(f"text={start}")
                    page.wait_for_function("document.querySelectorAll('dialog').length === 0")
                    page.wait_for_timeout(1000)
                    frames, spent, seconds, late = page.evaluate("""async () => { const s = YumiScriptUI.stats, f = s.frames, w = s.spent, t = performance.now(), gaps = []; let last = t, on = true;
                        const tick = (n) => { gaps.push(n - last); last = n; if (on) requestAnimationFrame(tick); }; requestAnimationFrame(tick);
                        await new Promise((r) => setTimeout(r, 5000)); on = false; gaps.sort((a, b) => a - b);
                        return [s.frames - f, s.spent - w, (performance.now() - t) / 1000, gaps[Math.floor(gaps.length * 0.95)]]; }""")
                    print(f"\nUI-SPEED {name} {size}: {frames / seconds:.1f} frames a second, {spent / frames:.2f} ms of work for one, 95 of 100 frames within {late:.1f} ms", file=sys.stderr, flush=True)
                    page.context.close()
                    self.assertGreater(frames / seconds, 57)


if __name__ == "__main__":
    unittest.main()

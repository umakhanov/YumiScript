"""The tutorial "an application with a window, buttons and pictures" (docs/TUTORIAL_UI_RU.md, docs/TUTORIAL_UI_EN.md), run as a script.

The tools are built from this tree the way the installation page says (doc_toolchain.py).  Then the page: its files are written, its commands run, the outputs compared (rules:
doc_script.py).  One kind of block more: `sh window` starts a program with an interface; the test asks it for its address instead of a window (YUMI_UI_NO_WINDOW=1) and does in
Chromium what the page tells the reader to do.  Without a browser that part is NOT MEASURED; the start of the program and its page are checked all the same.
Also checked: both languages carry the same code, no block is left unverified, the limits are named.

Run:  python3 -m unittest discover -s tests/docs -t tests/docs -p 'test_tutorial_ui.py' -v     (from the repository root)"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import doc_script  # noqa: E402
import doc_toolchain  # noqa: E402

PAGES = {"ru": "docs/TUTORIAL_UI_RU.md", "en": "docs/TUTORIAL_UI_EN.md"}
CHROME = os.environ.get("YUMI_TEST_CHROME") or ""
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    CHROME = ""


def hello(page):
    page.click("text=Press me")
    page.click("text=Press me")
    page.wait_for_selector("text=Pressed: 2")


def shopping(page):
    assert page.locator("button:text-is('Add')").is_disabled()
    page.click("input")
    page.keyboard.type("Bread")
    page.keyboard.press("Enter")
    page.wait_for_selector("text=Bread")
    page.keyboard.type("Milk")
    page.click("button:text-is('Add')")
    page.click("text=Milk")
    page.wait_for_function("document.querySelectorAll('input[type=checkbox]:checked').length === 1")


def shopping_again(page):
    page.wait_for_selector("text=Bread")
    assert page.locator("input[type=checkbox]").count() == 2 and page.locator("input[type=checkbox]:checked").count() == 1
    page.click("text=Clear the list")
    page.wait_for_function("document.querySelectorAll('input[type=checkbox]').length === 0")


def broken(page):
    page.wait_for_selector("text=/unknown style .colour./")


def game(page):
    page.wait_for_selector("text=Score: 0")
    page.keyboard.down("ArrowLeft")                       # away from the ball: it falls past
    page.wait_for_selector("text=Play again", timeout=20000)
    page.keyboard.up("ArrowLeft")
    page.click("text=Play again")
    box = page.locator("canvas").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 20)
    page.mouse.down()                                # under the ball again: caught
    page.wait_for_selector("text=/Score: [1-9]/", timeout=20000)
    page.mouse.up()


def river(page):
    page.wait_for_selector("canvas")


# what the reader does in the windows, in the order of the page; a second visit is a second start of the same program
VISITS = [[hello], [shopping, shopping_again], [broken], [game], [river]]


class Runner(doc_script.Runner):
    windows = 0
    used = 0

    def sh(self, item, expected, label):
        if "window" not in item.words:
            return super().sh(item, expected, label)
        for visit in VISITS[self.windows]:
            env = dict(self.env, YUMI_UI_NO_WINDOW="1")
            p = subprocess.Popen(["bash", "-c", "exec " + item.text], cwd=self.cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
            try:
                url = p.stdout.readline().strip()
                if not url.startswith("http://127.0.0.1:"):
                    raise doc_script.PageError("%s line %d: no window: %s%s" % (label, item.line, url, p.stdout.read()))
                with urllib.request.urlopen(url, timeout=20) as answer:
                    if b"YumiScriptUI" not in answer.read():
                        raise doc_script.PageError("%s line %d: not the page of an application" % (label, item.line))
                if CHROME:
                    with sync_playwright() as play:
                        browser = play.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
                        page = browser.new_page()
                        page.goto(url)
                        visit(page)
                        browser.close()
                    Runner.used += 1
            finally:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                p.stdout.close()
        self.windows += 1


class PageRun:
    lang = None

    def test_the_page_as_a_script(self):
        out, shim = doc_toolchain.downloads()
        with tempfile.TemporaryDirectory(prefix="tutorial-ui-") as d:
            home = Path(d) / "home"
            (home / "Downloads").mkdir(parents=True)
            (Path(d) / "work").mkdir()
            for f in out.iterdir():
                shutil.copy2(f, home / "Downloads" / f.name)
            runner = Runner(Path(d) / "work", home, "/usr/bin:/bin" + ((":" + str(shim)) if shim else ""), doc_script.free_port())
            code, text = runner.shell('cd ~/Downloads\nchmod +x yumiscript-linux-x86_64 yumic-linux-x86_64\nunzip -q YumiScript-*.zip\n'
                                      'YUMI_YUMIC=$PWD/yumic-linux-x86_64 ./yumiscript-linux-x86_64 dist yumiscript -o "$HOME/yumiscript/bin"\nexport PATH="$HOME/yumiscript/bin:$PATH"')
            self.assertEqual(code, 0, text)
            try:
                runner.run_page(doc_script.parse(ROOT / PAGES[self.lang]), PAGES[self.lang])
            except doc_script.PageError as e:
                self.fail(str(e))
            self.assertEqual(runner.windows, len(VISITS))
            made = home / "my-app"
            self.assertEqual((made / "shopping.apk").read_bytes()[:2], b"PK")
            self.assertIn("<!doctype html>", (made / "shopping.html").read_text()[:200])
            self.assertEqual((made / "shopping").read_bytes()[:4], b"\x7fELF")
        if not CHROME:
            print("\nNOT MEASURED: the windows of the tutorial were not used (no Playwright or YUMI_TEST_CHROME)", file=sys.stderr)


class Russian(PageRun, unittest.TestCase):
    lang = "ru"


class English(PageRun, unittest.TestCase):
    lang = "en"


class Pages(unittest.TestCase):
    def test_the_two_pages_have_the_same_code_in_the_same_order(self):
        # the name to choose stands in the language of the page only in the table of templates, never in code
        self.assertEqual(doc_script.code_blocks(ROOT / PAGES["ru"]), doc_script.code_blocks(ROOT / PAGES["en"]))

    def test_every_block_is_a_command_a_file_or_an_output(self):
        for page in PAGES.values():
            previous = None
            for item in doc_script.parse(ROOT / page):
                with self.subTest(page=page, line=item.line):
                    if item.tag == "text":
                        self.assertEqual(previous.tag, "sh")
                    else:
                        self.assertTrue(item.tag == "sh" or item.file is not None, item.info)
                previous = item

    def test_the_limits_are_named(self):
        ru, en = ((ROOT / PAGES[k]).read_text() for k in ("ru", "en"))
        self.assertIn("не на настоящих компьютерах", ru)
        self.assertIn("not on real computers", en)
        self.assertIn("на телефоне не запускает", ru)
        self.assertIn("does not start on a phone", en)

    def test_every_template_of_an_application_is_named(self):
        for page in PAGES.values():
            text = (ROOT / page).read_text()
            for name in ("ui", "desktop", "mobile", "game2d", "game3d"):
                self.assertIn("--template " + name, text)
                self.assertTrue((ROOT / "yumiscript_core/templates" / name / "README.md").is_file())


if __name__ == "__main__":
    unittest.main()

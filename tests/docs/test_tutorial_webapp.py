"""H9: the tutorial "a web application in an hour" (docs/TUTORIAL_WEBAPP_RU.md and docs/TUTORIAL_WEBAPP_EN.md), run as a script.

Each page is executed from the first command: the archive is made from this tree (doc_toolchain.py) and unpacked, `yumiscript init`, the files of
the project (the blocks of the page are written to the paths that the page names), `yumiscript test`, the web server (on a free port), curl, a browser
(Chromium, when the machine has one), the self-signed certificate and https, the backup.  Every promised output is compared (rules: doc_script.py).
Also checked: both pages carry the very same code blocks in the same order (only the prose differs), no block is left unverified, the text names no tool
that wrote it, and the page holds no machine path or address.

Run:  python3 -m unittest discover -s tests/docs -t tests/docs -p 'test_tutorial_webapp.py' -v     (from the repository root; about 3 minutes)
Needs: bash, curl, openssl >= 3.0, sqlite3 >= 3.35 (a missing one is a SKIP with the reason: NOT MEASURED, not a pass).
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import doc_script  # noqa: E402
import doc_toolchain  # noqa: E402

PAGES = {"ru": "docs/TUTORIAL_WEBAPP_RU.md", "en": "docs/TUTORIAL_WEBAPP_EN.md"}
NOT_MEASURED = []
MEASURED = []


def need(*programs):
    missing = [p for p in programs if shutil.which(p, path="/usr/bin:/bin:" + os.environ.get("PATH", "")) is None]
    if missing:
        NOT_MEASURED.append("tutorial: %s not found" % ", ".join(missing))
        raise unittest.SkipTest("NOT MEASURED: %s not installed" % ", ".join(missing))


def browser_script():
    return r'''
import os, sys
from playwright.sync_api import sync_playwright
url = sys.argv[1]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ["YUMI_TEST_CHROME"], args=["--no-sandbox"])
    page = b.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    page.get_by_role("link", name="I am new here").click()
    page.get_by_label("Name").fill("zoe"); page.get_by_label("Password").fill("short")
    page.get_by_role("button", name="Register").click()
    page.get_by_text("At least 8 characters, please").wait_for()
    assert page.get_by_label("Name").input_value() == "zoe", "the name must come back"
    page.get_by_label("Password").fill("correct horse"); page.get_by_role("button", name="Register").click()
    page.get_by_role("heading", name="Tasks").wait_for()
    page.get_by_label("New task").fill("buy <b>milk</b>"); page.get_by_role("button", name="Add").click()
    page.get_by_text("buy <b>milk</b>").wait_for()                                   # shown as text
    page.get_by_role("button", name="Done", exact=True).click()
    page.get_by_role("button", name="Not done").wait_for()
    page.reload(); page.get_by_text("\u2713 buy <b>milk</b>").wait_for()            # done survives a reload
    page.get_by_role("button", name="Log out").click()
    page.get_by_label("Name").fill("zoe"); page.get_by_label("Password").fill("bad bad bad")
    page.get_by_role("button", name="Log in").click()
    page.get_by_text("Wrong name or password").wait_for()
    page.get_by_label("Password").fill("correct horse"); page.get_by_role("button", name="Log in").click()
    page.get_by_role("button", name="Delete").click()
    page.get_by_text("Nothing to do").wait_for()
    assert not errors, errors
    b.close()
print("browser ok")
'''


class PageRun:
    """the run of one page; the two languages below are the test cases"""
    lang = None

    def test_page_runs_from_the_download_to_the_backup(self):
        need("bash", "curl", "openssl", "sqlite3")
        out = doc_toolchain.archive()
        with tempfile.TemporaryDirectory(prefix="tutorial-") as d:
            home = Path(d) / "home"
            (home / "Downloads").mkdir(parents=True)
            for f in out.glob("yumiscript-[0-9]*-linux-x86_64.tar.gz"):
                shutil.copy2(f, home / "Downloads" / f.name)
            path = "/usr/bin:/bin"
            (Path(d) / "work").mkdir()
            runner = doc_script.Runner(Path(d) / "work", home, path, doc_script.free_port())
            items = doc_script.parse(ROOT / PAGES[self.lang])
            browser = {"ok": False}

            def browser_check(runner):
                chrome = os.environ.get("YUMI_TEST_CHROME", "")
                try:
                    import playwright  # noqa: F401
                except ImportError:
                    chrome = ""
                if not chrome or not Path(chrome).exists():
                    NOT_MEASURED.append("tutorial: no browser (YUMI_TEST_CHROME and playwright)")
                    return
                r = subprocess.run([sys.executable, "-c", browser_script(), "http://127.0.0.1:%d/" % runner.port], capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                browser["ok"] = True
                MEASURED.append("tutorial: the page was used in a real browser (%s)" % self.lang)

            runner.browser = browser_check
            try:
                runner.run_page(items, PAGES[self.lang])
            except doc_script.PageError as e:
                self.fail(str(e))


class Russian(PageRun, unittest.TestCase):
    lang = "ru"


class English(PageRun, unittest.TestCase):
    lang = "en"


class Pages(unittest.TestCase):
    def test_the_two_pages_have_the_same_code_in_the_same_order(self):
        ru = doc_script.code_blocks(ROOT / PAGES["ru"])
        en = doc_script.code_blocks(ROOT / PAGES["en"])
        self.assertGreaterEqual(len(ru), 40, "the tutorial has too few blocks: is the page complete?")
        for n, (a, b) in enumerate(zip(ru, en), 1):
            self.assertEqual(a, b, "block %d differs between the Russian and the English page" % n)
        self.assertEqual(len(ru), len(en), "one page has more blocks than the other")

    def test_every_block_is_a_command_a_file_or_an_output(self):
        for lang, page in PAGES.items():
            items = doc_script.parse(ROOT / page)
            previous = None
            for item in items:
                if item.kind != "block":
                    continue
                with self.subTest(page=page, line=item.line):
                    if item.tag == "text":
                        self.assertTrue(previous is not None and previous.tag == "sh", "a ```text block must follow an sh block (it is the output)")
                    else:
                        self.assertTrue(item.tag == "sh" or item.file is not None, "unverified block ```%s" % item.info)
                previous = item

    def test_no_tool_that_wrote_it_is_named_and_no_private_path(self):
        words = re.compile(r"\b(?:GPT|ChatGPT|Claude|Anthropic|LLM|neural|chatbot)\b|(?-i:\bAI\b|\bИИ\b)|нейросет|искусственн", re.I)
        private = re.compile(r"/opt/|yumiscript-dev|\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
        for page in PAGES.values():
            text = (ROOT / page).read_text(encoding="utf-8")
            for n, line in enumerate(text.split("\n"), 1):
                with self.subTest(page=page, line=n):
                    self.assertIsNone(words.search(line), line)
                    # 127.0.0.1 is the local address of the examples, 0.0.0.0 means "every address"
                    self.assertIsNone(private.search(line.replace("127.0.0.1", "").replace("0.0.0.0", "")), line)

    def test_the_pages_state_the_limits_honestly(self):
        for page in PAGES.values():
            text = (ROOT / page).read_text(encoding="utf-8")
            self.assertIn("x86-64", text, page)
            self.assertIn("web.https", text, page)


def tearDownModule():
    if MEASURED:
        print("\nMEASURED: " + "; ".join(sorted(set(MEASURED))), file=sys.stderr)
    if NOT_MEASURED:
        print("\nNOT MEASURED: " + "; ".join(sorted(set(NOT_MEASURED))), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()

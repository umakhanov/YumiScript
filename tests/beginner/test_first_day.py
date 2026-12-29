"""The language of the first day: the two pages say the truth, and fifteen ideas are enough for the five programs of examples/first_day.

  * every example of docs/FIRST_DAY_*.md is run by the native compiler and by the reference and prints what stands below it; it uses only the ideas up to its own section;
  * the five programs use only the fifteen ideas (concepts.py counts the constructs; one outside the list is a failure) and every idea is used by at least one of them or shown as an example;
  * the five programs do what they are for: the calculator counts, the list survives the night, the bot answers a local Bot API, the site keeps a visitor's words as text, the game is played in Chromium.
A missing Chromium is a skip, not a pass.  Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_first_day"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "tests"), str(ROOT / "tests" / "apps"), str(ROOT)]
import concepts  # noqa: E402

SEED = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
PROGRAMS = sorted((ROOT / "examples" / "first_day").glob("*.yus"))
PAGES = ("docs/FIRST_DAY_RU.md", "docs/FIRST_DAY_EN.md")
ANSWERS = {5: "Ann\n31\n"}                         # what is typed into the example of a section


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="first_day_"))
        cls.addClassCleanup(shutil.rmtree, cls.home, True)

    def build(self, source, name):
        out = self.home / name
        if not out.exists():
            done = subprocess.run([SEED, "build", str(source), "-o", str(out), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return out

    def program(self, number):
        return self.build(PROGRAMS[number - 1], PROGRAMS[number - 1].stem)

    def start(self, argv, **env):
        process = subprocess.Popen(argv, cwd=self.home, env={**os.environ, **env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def end():
            process.kill()
            process.wait()
            process.stdout.close()
            process.stderr.close()
        self.addCleanup(end)
        return process


def sections(page):
    """[number, program, what the page says it prints]"""
    for part in re.split(r"(?m)^## (?=\d+\. )", (ROOT / page).read_text(encoding="utf-8"))[1:]:
        code = re.search(r"```yumiscript[^\n]*\n(.*?)```", part, re.S)[1]
        shown = re.search(r"```text\n(.*?)```", part, re.S)[1]
        yield int(part.split(".")[0]), code, shown


class Pages(Case):
    def test_every_example_prints_what_stands_below_it(self):
        for page in PAGES:
            for number, code, shown in sections(page):
                with self.subTest(page=page, section=number):
                    source = self.home / f"{Path(page).stem}_{number}.yus"
                    source.write_text(code, encoding="utf-8")
                    for argv in ([str(self.build(source, source.stem))], [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)]):
                        done = subprocess.run(argv, input=ANSWERS.get(number, ""), capture_output=True, text=True, cwd=self.home)
                        self.assertEqual((done.stdout, done.stderr), (shown, ""), argv[0])

    def test_an_example_uses_only_what_was_explained(self):
        for page in PAGES:
            found = list(sections(page))
            self.assertEqual([n for n, _, _ in found], list(range(1, len(concepts.IDEAS) + 1)))
            for number, code, _ in found:
                with self.subTest(page=page, section=number):
                    ideas = concepts.ideas_of(code, f"section {number}")
                    self.assertIn(number, ideas, "the example does not show its idea")
                    self.assertLessEqual(max(ideas), number, {concepts.IDEAS[i] for i in ideas if i > number})

    def test_both_pages_have_the_same_examples(self):
        self.assertEqual(*[list(sections(page)) for page in PAGES])


class Ideas(unittest.TestCase):
    def test_at_most_fifteen(self):
        self.assertLessEqual(len(concepts.IDEAS), 15)

    def test_the_five_programs_use_only_them(self):
        self.assertEqual(len(PROGRAMS), 5)
        used = set()
        for file in PROGRAMS:
            with self.subTest(program=file.name):
                ideas = concepts.ideas_of(file.read_text(encoding="utf-8"), file.name)
                used |= set(ideas)
        self.assertEqual({concepts.IDEAS[i] for i in set(concepts.IDEAS) - used}, set(), "an idea that none of the five programs needs does not belong to the first day")

    def test_the_counter_sees_what_is_outside(self):
        for text in ("throw \"a\"", "match 1 { case 1 { } }", "class A(x) {}", "let x = (1, 2)", "print(null)", "print(2 ** 3)", "for x in [1] { continue }", "let a: int = 1", "fn f(a: int) {}", "let a, b = 1, 2",
                     "print(\"ab\"[0:1])", "let s = @{1}", "enum A { B }", "import \"a.yus\" as a", "fn f(a = 1) { return a }"):
            with self.subTest(text=text), self.assertRaises(concepts.Later):
                concepts.ideas_of(text)


class Programs(Case):
    def test_1_calculator(self):
        done = subprocess.run([str(self.program(1))], input="2 + 3\n10 / 4\n6 * 7\n5 - 8\n1 / 0\nhello\n2 ? 3\n\n", capture_output=True, text=True)
        self.assertEqual(done.stdout.replace("> ", "").splitlines(), ["5.0", "2.5", "42.0", "-3.0", "Write it like this: 2 + 3", "Write it like this: 2 + 3", "I know + - * /"])
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_2_todo(self):
        exe = str(self.program(2))
        first = subprocess.run([exe], input="buy milk\nbread\n1\n\n", capture_output=True, text=True, cwd=self.home)
        self.assertIn("1. [x] buy milk\n2. [ ] bread\n", first.stdout)
        tomorrow = subprocess.run([exe], input="\n", capture_output=True, text=True, cwd=self.home)
        self.assertTrue(tomorrow.stdout.startswith("1. [x] buy milk\n2. [ ] bread\n"), tomorrow.stdout + tomorrow.stderr)

    def test_3_bot(self):
        from yumiscript_core import telegram_sim as sim
        person = {"id": 5, "is_bot": False, "first_name": "Ann"}
        updates = [{"update_id": n, "message": {"message_id": n, "date": 1797984000, "chat": {"id": 5, "type": "private"}, "from": person, "text": text}} for n, text in enumerate(["/start", "hello", "bye"], 1)]
        with sim.simulator(updates) as (url, server):
            process = self.start([str(self.program(3))], TELEGRAM_BOT_TOKEN="123456:SIMULATOR_TOKEN_NOT_REAL", TELEGRAM_API_URL=url)
            end = time.monotonic() + 20
            while len(sim.sent(server)) < 3 and time.monotonic() < end and process.poll() is None:
                time.sleep(0.05)
            texts = [m["text"] for m in sim.sent(server)]
        self.assertEqual(texts, ["Hi! Write me something.", "hello? That is message 1 from you.", "bye? That is message 2 from you."])

    def test_4_site(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        source = self.home / "site.yus"
        source.write_text(PROGRAMS[3].read_text().replace("8000)", f"{port})"))
        process = self.start([str(self.build(source, "site"))])
        self.assertTrue(process.stdout.readline().startswith("http://127.0.0.1:"))
        base = f"http://127.0.0.1:{port}"
        for words in ("Hello", "<b>me</b>", ""):
            urllib.request.urlopen(base + "/add", urllib.parse.urlencode({"words": words}).encode(), timeout=10).close()
        with urllib.request.urlopen(base, timeout=10) as reply:
            page = reply.read().decode()
        self.assertEqual(re.findall(r"<li>.*?</li>", page), ["<li><p>Hello</p></li>", "<li><p>&lt;b&gt;me&lt;/b&gt;</p></li>"])

    def test_5_game(self):
        try:
            from playwright.sync_api import sync_playwright
            import refapps
        except ImportError:
            self.skipTest("Playwright is not installed")
        if refapps.chrome_path() is None:
            self.skipTest("no Chromium")
        import test_ui
        test_ui.setUpModule()
        page_file = test_ui.build("web", PROGRAMS[4])
        with sync_playwright() as play:
            chrome = play.chromium.launch(executable_path=refapps.chrome_path(), args=["--no-sandbox"])
            page = chrome.new_page(viewport={"width": 420, "height": 460})
            problems = []
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.goto(f"file://{page_file}")
            page.wait_for_selector("text=Stars: 0")
            page.wait_for_selector("text=/Stars: [1-9]/", timeout=20000)      # the first star falls on the basket
            page.keyboard.down("ArrowLeft")
            page.wait_for_timeout(1200)
            page.keyboard.up("ArrowLeft")
            page.screenshot(path=str(Path(os.environ.get("YUMI_UI_PICTURES", self.home)) / "first_day_game.png"))
            self.assertEqual((problems, page.locator("#yumiscript-error").count()), ([], 0))
            chrome.close()


if __name__ == "__main__":
    unittest.main()

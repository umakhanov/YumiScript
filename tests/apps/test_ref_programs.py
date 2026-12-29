"""examples/reference_apps/{bricks,expenses,sales_report}: a game, a program with a window and a command, each one built and used the way its user would.

Run:  cd tests/apps && python3 -m unittest -v test_ref_programs      (YUMI_TEST_CHROME names a Chromium; without it two tests are skips, and a skip is not a pass)
The package for Android is built and not put on a telephone; the page of the game is played in Chromium with the size of a phone."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tests/apps")]
import appsupport as A  # noqa: E402
import native_cli  # noqa: E402
import refsupport as R  # noqa: E402

APPS = ROOT / "examples/reference_apps"


class Programs(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="programs_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "TMPDIR": str(self.dir), "YUMI_HINTS": "0"}

    def yumiscript(self, *args, folder=None, ok=0):
        env = {**self.env, "YUMI_HELPER_DIR": str(A.helper_dir())}
        done = subprocess.run([*native_cli.native(), *map(str, args)], cwd=folder or self.dir, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, ok, done.stdout + done.stderr)
        return done

    def browser(self, *size, **options):
        if not (R.chrome_path() and R.sync_playwright):
            self.skipTest("no Chromium: set YUMI_TEST_CHROME")
        browser = R.Browser()
        self.addCleanup(browser.close)
        return browser.page(*size, **options)

    def test_their_own_tests(self):
        for name in ("bricks", "expenses", "sales_report"):
            with self.subTest(name):
                folder = self.dir / name
                shutil.copytree(APPS / name, folder)
                self.assertIn("1/1 passed", self.yumiscript("test", folder=folder).stdout)
                self.assertIn("no errors, no warnings", self.yumiscript("check", folder=folder).stdout)

    def test_bricks_on_a_phone(self):
        self.yumiscript("build", APPS / "bricks/src/main.yus", "--web", "-o", "bricks.html")
        page = self.browser(390, 780, mobile=True)
        address = (self.dir / "bricks.html").as_uri()
        page.goto(address)
        page.get_by_text("Best: 0").wait_for()
        page.get_by_role("button", name="New game").tap()
        page.get_by_text("Lives: 3").wait_for()
        R.assert_no_horizontal_scroll(self, page)
        box = page.locator("canvas").bounding_box()
        # thirty seconds are enough to lose three balls with a paddle that stays where the finger was
        end = time.time() + 60
        while time.time() < end and not page.get_by_role("button", name="Play again").is_visible():
            page.touchscreen.tap(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.8)
            page.wait_for_timeout(400)
        page.get_by_text("Lives: 0").wait_for()
        points = int(re.search(r"(\d+) points", page.inner_text("body"))[1])
        self.assertGreaterEqual(points, 10)
        page.get_by_text("A new best!").wait_for()
        page.goto(address)
        page.get_by_text(f"Best: {points}").wait_for()
        self.assertEqual(page.get_by_role("button", name="Go on").count(), 0)
        self.assertEqual(page.problems, [])

    def test_bricks_as_a_package(self):
        self.yumiscript("build", APPS / "bricks/src/main.yus", "--android", "-o", "bricks.apk", "--id=com.example.bricks", "--name=Bricks", f"--key={self.dir / 'android.key'}")
        with zipfile.ZipFile(self.dir / "bricks.apk") as package:
            self.assertIn("AndroidManifest.xml", package.namelist())

    def test_expenses(self):
        """the finished program in a folder of its own, with nothing of YumiScript beside it but what the build has put there"""
        made = self.yumiscript("build", APPS / "expenses/src/main.yus", "--desktop", "-o", "away/expenses")
        self.assertIn("helpers/yhp-sqlite", made.stderr)
        self.assertEqual(sorted(str(p.relative_to(self.dir / "away")) for p in (self.dir / "away").rglob("*") if p.is_file()), ["expenses", "helpers/yhp-sqlite", "helpers/yhp-sqlite-lib"])
        page = self.browser(800, 900)

        def start():
            p = subprocess.Popen([str(self.dir / "away/expenses")], cwd=self.dir / "away", env={**self.env, "YUMI_UI_NO_WINDOW": "1"}, stdout=subprocess.PIPE, text=True)
            self.addCleanup(lambda: (p.terminate(), p.wait(20), p.stdout.close()))
            page.goto(p.stdout.readline().strip())
            return p

        def spend(kind, what, price):
            page.get_by_role("combobox").select_option(kind)
            page.get_by_role("textbox", name="What for").fill(what)
            page.get_by_role("textbox", name="Price").fill(price)
            page.get_by_role("textbox", name="Price").press("Enter")

        first = start()
        spend("Food", "bread", "ten")
        page.get_by_text("A price looks like 12 or 12.50").wait_for()
        spend("Food", "bread, milk", "3,50")
        page.get_by_text("Together: 3.50").wait_for()
        spend("Home", "lamp <b>", "42")
        page.get_by_text("Together: 45.50").wait_for()
        page.get_by_role("img", name="Sums of every kind").wait_for()
        page.get_by_role("button", name="Save as CSV").click()
        self.assertTrue(R.wait_until(lambda: list(self.dir.glob("Downloads/expenses-*.csv")), 10))
        text = next(self.dir.glob("Downloads/expenses-*.csv")).read_text()
        self.assertRegex(text, r'^day,kind,note,price\n[\d-]{10},Home,lamp <b>,42\.00\n[\d-]{10},Food,"bread, milk",3\.50\n$')
        page.get_by_role("button", name="Remove").first.click()
        page.get_by_text("Together: 3.50").wait_for()
        page.get_by_role("button", name="The month before").click()
        page.get_by_text("Nothing in this month").wait_for()
        first.terminate()
        first.wait(20)
        start()
        page.get_by_text("Together: 3.50").wait_for()
        page.set_viewport_size({"width": 375, "height": 667})
        R.assert_no_horizontal_scroll(self, page)

    def test_the_report(self):
        source = APPS / "sales_report/src/main.yus"
        self.yumiscript("run", APPS / "sales_report/src/make_csv.yus", "sales.csv", "--rows", "20000")
        self.yumiscript("build", source, "-o", "report")
        ask = lambda *args: subprocess.run([str(self.dir / "report"), *args], cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=120)
        mine = ask("sales.csv")
        self.assertEqual(mine.returncode, 0, mine.stderr)
        python = subprocess.run([sys.executable, str(ROOT / "benchmarks/sales_report/report.py"), "sales.csv", "--out", "python.html"], cwd=self.dir, capture_output=True, text=True, timeout=120)
        self.assertEqual(re.findall(r"^20000 rows, [\d ]+\.\d\d", mine.stdout), re.findall(r"^20000 rows, [\d ]+\.\d\d", python.stdout), mine.stdout + python.stdout + python.stderr)
        # the same numbers in both pages: every sum of money and every part
        numbers = lambda name: re.findall(r"\d[\d ]*\.\d\d(?=<)|\d+\.\d %", (self.dir / name).read_text())
        self.assertGreater(len(numbers("report.html")), 40)
        self.assertEqual(numbers("report.html"), numbers("python.html"))
        with open(self.dir / "sales.csv", "a") as file:
            file.write("2026-01-05,North,tea,two,1.50\nshort\n")
        self.assertIn("2 notes about wrong lines", ask("sales.csv", "--out", "two.html").stdout)
        self.assertIn("line 20003: 5 cells expected, 1 found", (self.dir / "two.html").read_text())
        (self.dir / "other.csv").write_text("name,age\nAnn,5\n")
        for name, said in (("other.csv", "the first line has no column date"), ("missing.csv", "no such file: missing.csv")):
            done = ask(name)
            self.assertEqual((done.returncode, said in done.stderr), (1, True), done.stderr)
        again = subprocess.Popen([str(self.dir / "report"), "sales.csv", "--out", "again.html", "--every", "1"], cwd=self.dir, env=self.env, stdout=subprocess.DEVNULL)
        try:
            self.assertTrue(R.wait_until((self.dir / "again.html").exists, 30))
            time.sleep(0.5)
            self.assertIsNone(again.poll(), "it waits for the next time")
        finally:
            again.terminate()
            again.wait(20)


if __name__ == "__main__":
    unittest.main()

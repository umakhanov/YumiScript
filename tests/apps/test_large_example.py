"""examples/large: the back office of a small trading company, the test bed for large projects.  Its own tests (written in YumiScript) are built and run here, every file is checked, and
the pages are opened in Chromium on a computer and on a phone (skipped with the reason where there is no browser: NOT MEASURED).
Run from tests/apps: python3 -m unittest -v test_large_example"""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import appsupport as A
import refsupport as R

ROOT = Path(__file__).resolve().parent.parent.parent
LARGE = ROOT / "examples" / "large"
PASSWORD = "correct horse battery"


class LargeExample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path(tempfile.mkdtemp(prefix="large-"))
        cls.env = {"PATH": os.environ["PATH"], "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", ""), "TMPDIR": str(cls.data), "YUMI_HELPER_DIR": str(A.helper_dir()),
                   "BACKOFFICE_DATA": str(cls.data / "b.sqlite"), "BACKOFFICE_PASSWORD": PASSWORD, "YUMI_PORT": "0"}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.data, ignore_errors=True)

    def run_program(self, path, *args):
        return subprocess.run([str(A.build(path)), *args], capture_output=True, text=True, timeout=300, env=self.env, cwd=LARGE)

    def test_every_file_passes_the_check(self):
        for path in sorted(LARGE.rglob("*.yus")):
            r = subprocess.run([str(ROOT / "bootstrap" / "yumic-seed"), "check", "--lint", str(path)], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, ""), path.name)

    def test_its_own_tests(self):
        for path in sorted((LARGE / "tests").glob("test_*.yus")):
            with self.subTest(path.name):
                r = self.run_program(str(path.relative_to(ROOT)))
                self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
                self.assertIn(": ok", r.stdout)

    def test_command_line_and_pages_in_a_browser(self):
        cli = "examples/large/src/cli.yus"
        self.assertEqual(self.run_program(cli, "user", "ann", "Ann Lee", "owner").stdout, "ann can sign in now\n")
        self.assertIn("12 customers, 12 products, 60 orders", self.run_program(cli, "demo").stdout)
        self.assertEqual(len(self.run_program(cli, "report", "months").stdout.splitlines()), 13)
        wrong = self.run_program(cli, "import", "nothing", "/dev/null")
        self.assertEqual((wrong.returncode, "unknown kind of file" in wrong.stderr), (1, True), wrong.stderr)
        if R.chrome_path() is None:
            self.skipTest("no Chromium: the pages were NOT MEASURED in a browser")
        with open(self.data / "server.log", "w+") as log:
            server = subprocess.Popen([str(A.build("examples/large/src/main.yus"))], stdout=log, stderr=log, env=self.env, cwd=LARGE)
            try:
                address = ""
                for _ in range(100):
                    time.sleep(0.1)
                    address = Path(log.name).read_text().split("\n")[0]
                    if address.startswith("http"):
                        break
                browser = R.Browser()
                try:
                    for width, height, mobile in ((1280, 900, False), (375, 667, True)):
                        page = browser.page(width, height, mobile)
                        page.goto(address + "/sign-in")
                        page.fill("[name=name]", "ann")
                        page.fill("[name=password]", PASSWORD)
                        page.click("button[type=submit]")
                        page.wait_for_url(address + "/")          # the answer of the form leads there; the next address before it came would break it off
                        for place in ("/", "/orders", "/orders/3", "/customers/2", "/products/1", "/invoices/1", "/purchases/1", "/reports", "/exchange", "/users", "/jobs", "/account"):
                            page.goto(address + place)
                            self.assertNotEqual(page.locator("h1").inner_text(), "This did not work", place)
                            R.assert_no_horizontal_scroll(self, page, f"{place} at {width}")
                        # the browser gives up the picture of the tab when the page is left at once: no fault of the server
                        self.assertEqual([p for p in page.problems if not ("icon.svg" in p and "ERR_ABORTED" in p)], [])
                finally:
                    browser.close()
            finally:
                server.terminate()
                server.wait(20)


if __name__ == "__main__":
    unittest.main()

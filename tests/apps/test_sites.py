"""The sites and the bot of examples/sites: each is built, answers, fits a phone and a wide screen and says nothing in the console of the browser; the bot has its conversation with the simulator.

Run:  cd tests/apps && YUMI_TEST_CHROME=... python3 -m unittest -v test_sites"""
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
SITES = sorted(p.parent.name for p in (ROOT / "examples/sites").glob("*/main.yus") if p.parent.name != "bot")


class Sites(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="yumiscript-sites-")
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def start(self, name):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        source = (ROOT / "examples/sites" / name / "main.yus").read_text(encoding="utf-8")
        text, found = re.subn(r"^web\.run\((app)?\)$", lambda m: "web.run(%s%d)" % ("app, " if m.group(1) else "", port), source, flags=re.M)
        self.assertEqual(found, 1, name)
        work = self.dir / name
        work.mkdir()
        (work / "main.yus").write_text(text, encoding="utf-8")
        made = subprocess.run([str(SEED), "build", "main.yus", "-o", "site", "--profile=v3"], cwd=work, capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        log = open(work / "log.txt", "wb")
        p = subprocess.Popen([work / "site"], cwd=work, stdout=log, stderr=log)
        self.addCleanup(lambda: (p.kill(), p.wait(), log.close()))
        end = time.monotonic() + 30
        while time.monotonic() < end:
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                return "http://127.0.0.1:%d/" % port
            except OSError:
                time.sleep(0.05)
        self.fail(name + " does not listen: " + (work / "log.txt").read_text())

    def test_every_site_answers_and_fits(self):
        self.assertEqual(len(SITES), 7)
        for name in SITES:
            with self.subTest(site=name):
                address = self.start(name)
                with urllib.request.urlopen(address, timeout=20) as r:
                    page = r.read().decode()
                self.assertIn("<h1", page)
                self.assertIn(' lang="en"', page)
                if not (CHROME and sync_playwright):
                    continue
                with sync_playwright() as play:
                    browser = play.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
                    for width in (390, 768, 1280, 1920):
                        view = browser.new_page(viewport={"width": width, "height": 860})
                        said = []
                        view.on("console", lambda m: said.append(m.text) if m.type == "error" else None)
                        view.on("pageerror", lambda e: said.append(str(e)))
                        view.goto(address)
                        view.wait_for_timeout(300)
                        self.assertLessEqual(view.evaluate("document.documentElement.scrollWidth"), width, "wider than the screen")
                        self.assertEqual(said, [])
                        view.close()
                    browser.close()

    def test_the_bot_has_its_conversation(self):
        for name, source in (("yumiscript-sim", "cli/sim.yus"), ("yumiscript", "cli/yumiscript.yus"), ("yumiscript-vm", "vm/yumiscript_vm.yus")):
            made = subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / source), "-o", str(self.dir / name), "--profile=v3"], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        shutil.copytree(ROOT / "examples/sites/bot", self.dir / "bot")
        said = subprocess.run([str(self.dir / "yumiscript"), "telegram-sim", "tests/talk.json", "--run", "main.yus"], cwd=self.dir / "bot", capture_output=True, text=True, timeout=120, env={**os.environ, "YUMI_YUMIC": str(SEED)})
        self.assertEqual(said.returncode, 0, said.stdout + said.stderr)
        self.assertIn("all 7 checks passed", said.stdout)


if __name__ == "__main__":
    unittest.main()

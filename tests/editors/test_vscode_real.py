"""The extension of VS Code in a real editor: the .vsix made by `release vsix` is installed into openvscode-server (VS Code itself, shown in a browser) and a person's first quarter of an hour is
gone through with keyboard and mouse: a new file, an error underlined while typing with its hint in Russian, the list behind `xs.`, renaming over two files, formatting on saving, going to the
place where a name was made, running, a breakpoint, a value, what is inside it, and what a person reads who has no `yumiscript`.

Wants YUMI_TEST_EDITOR (an unpacked openvscode-server-v1.*-linux-x64 of github.com/gitpod-io/openvscode-server), Playwright and YUMI_TEST_CHROME; without them: NOT MEASURED.
Started as root, the editor runs as `nobody`.  Pictures: YUMI_UI_PICTURES.   Run:  cd tests/editors && PYTHONPATH=$PWD/../.. python3 -m unittest -v test_vscode_real"""
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

EDITOR = Path(os.environ.get("YUMI_TEST_EDITOR", "/nowhere"))
SEED = ROOT / "bootstrap" / "yumic-seed"
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
UTIL = "// numbers\nfn double(x) {\nreturn x * 2\n  }\n"


@unittest.skipUnless((EDITOR / "bin" / "openvscode-server").is_file() and sync_playwright, "NOT MEASURED: YUMI_TEST_EDITOR names no openvscode-server, or there is no Playwright")
class RealEditor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="vscode_", ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.home = Path(folder.name)
        cls.home.chmod(0o755)
        env = {**os.environ, "TMPDIR": folder.name}
        subprocess.run([SEED, "build", ROOT / "selfhost/build/release.yus", "-o", cls.home / "release", "--profile=v3"], check=True, capture_output=True, env=env)
        cls.vsix = cls.home / "yumiscript.vsix"
        subprocess.run([cls.home / "release", "vsix", "--root", ROOT, "-o", cls.vsix], check=True, capture_output=True, env=env)
        cls.user = cls.home / "person"
        cls.tools = cls.user / "yumiscript-0.8"
        # an unpacked archive in the home folder: nothing is set up
        shutil.copytree(Path(native_cli.native()[0]).parent, cls.tools)
        (cls.user / "tmp").mkdir()
        # the terminal draws letters into the page instead of a picture, so that this test can read them; nothing of YumiScript is set
        settings = cls.user / ".openvscode-server/data/Machine/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('{"terminal.integrated.gpuAcceleration": "off"}')
        cls.give()
        done = cls.editor("--install-extension", str(cls.vsix))
        assert "successfully installed" in done.stdout, done.stdout + done.stderr
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        cls.chrome = cls.play.chromium.launch(executable_path=os.environ.get("YUMI_TEST_CHROME"))
        cls.addClassCleanup(cls.chrome.close)

    @classmethod
    def give(cls):
        if os.geteuid() == 0:
            subprocess.run(["chown", "-R", "65534:65534", str(cls.user)], check=True)

    @classmethod
    def command(cls, *words, language="ru_RU.UTF-8"):
        drop = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups"] if os.geteuid() == 0 else []
        return [*drop, "env", "-i", f"HOME={cls.user}", f"TMPDIR={cls.user}/tmp", "PATH=/usr/bin:/bin", f"LANG={language}", str(EDITOR / "bin" / "openvscode-server"), *words]

    @classmethod
    def editor(cls, *words):
        return subprocess.run(cls.command(*words), capture_output=True, text=True, timeout=120)

    def open(self, files, language="ru_RU.UTF-8"):
        work = self.user / f"work{len(list(self.user.iterdir()))}"
        work.mkdir()
        for name, text in files.items():
            (work / name).write_text(text, encoding="utf-8")
        self.give()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen(self.command("--host", "127.0.0.1", "--port", str(port), "--without-connection-token", language=language), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

        def stop():
            try:
                os.killpg(server.pid, signal.SIGTERM)
                server.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(server.pid, signal.SIGKILL)
                server.wait()
        self.addCleanup(stop)
        for _ in range(200):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read(10)
                break
            except OSError:
                time.sleep(0.1)
        context = self.chrome.new_context(viewport={"width": 1280, "height": 800})
        self.addCleanup(context.close)
        self.page = context.new_page()
        self.page.set_default_timeout(25000)
        self.page.goto(f"http://127.0.0.1:{port}/?folder={work}")
        self.page.get_by_role("button", name="Yes, I trust the authors").click()
        self.page.wait_for_selector(".statusbar")
        time.sleep(1.5)
        return work

    def shot(self, name):
        if os.environ.get("YUMI_UI_PICTURES"):
            self.page.screenshot(path=Path(os.environ["YUMI_UI_PICTURES"]) / f"vscode_{name}.png")

    def pick(self, key, text):
        self.page.keyboard.press(key)
        self.page.wait_for_selector(".quick-input-widget input:visible")
        self.page.keyboard.type(text)
        if key != "Control+g":
            self.page.wait_for_selector(f".quick-input-list .monaco-list-row:has-text('{text}')")
        time.sleep(0.6)
        self.page.keyboard.press("Enter")
        time.sleep(0.6)

    def file(self, name):
        self.pick("Control+p", name)
        self.page.wait_for_selector(f".tab.active:has-text('{name}')")
        self.page.locator(".editor-instance .view-lines").first.click()

    def go(self, line, column):
        self.page.locator(".editor-instance .view-lines").first.click()
        self.pick("Control+g", f"{line}:{column}")
        self.until(lambda: f"Ln {line}, Col {column}" in self.page.locator(".statusbar").inner_text().replace("\xa0", " "))

    def until(self, what, seconds=25):
        end = time.time() + seconds
        while time.time() < end:
            value = what()
            if value:
                return value
            time.sleep(0.1)
        self.shot("failed")
        self.fail("it did not happen within %d s" % seconds)

    def type(self, text):
        self.page.keyboard.type(text, delay=15)
        time.sleep(0.2)
        self.page.keyboard.press("Escape")

    def test_the_first_quarter_of_an_hour(self):
        page = self.page_of({"util.yus": UTIL, "main.yus": ""})
        work = self.work
        self.file("main.yus")
        # an error while typing, with the hint in Russian
        self.type('import "util.yus" as util\nvar xs = [3, 1]\nprnt(xs)')
        page.wait_for_selector(".squiggly-error")
        page.keyboard.press("F8")
        said = page.locator(".zone-widget").inner_text()
        self.assertIn("unknown name: prnt", said)
        self.assertIn("Подсказка: может быть, вы имели в виду `print`?", said.replace("\xa0", " "))
        self.shot("1_error")
        page.keyboard.press("Escape")
        # the list behind the dot
        page.keyboard.press("End")
        page.keyboard.press("Shift+Home")
        page.keyboard.type("xs.", delay=40)
        page.wait_for_selector(".suggest-widget.visible .monaco-list-row")
        rows = self.until(lambda: [r.split("\n")[0].strip() for r in page.locator(".suggest-widget .monaco-list-row").all_inner_texts()])
        self.assertTrue({"add", "sort", "keep", "map"} <= set(rows), rows)
        self.assertNotIn("upper", rows)
        self.shot("2_list")
        page.keyboard.type("add")
        time.sleep(0.5)
        page.keyboard.press("Enter")
        page.keyboard.type("5")
        page.keyboard.press("Escape")
        page.keyboard.press("End")
        self.type("\nlet sum = util.double(xs[0]) + len(xs)\nprint(f\"sum $sum\")")
        self.until(lambda: page.locator(".squiggly-error").count() == 0)
        # rename over two files
        self.go(4, 17)
        page.keyboard.press("F2")
        page.wait_for_selector(".rename-input:visible")
        self.until(lambda: page.evaluate("document.activeElement.className").find("rename-input") >= 0)
        page.keyboard.press("Control+a")
        page.keyboard.type("twice")
        page.keyboard.press("Enter")
        self.until(lambda: "util.twice(xs[0])" in page.locator(".view-lines").first.inner_text().replace("\xa0", " "))
        page.keyboard.press("Control+k")
        page.keyboard.press("s")
        self.until(lambda: "fn twice(x)" in (work / "util.yus").read_text())
        # saving puts the lines in order
        self.until(lambda: (work / "util.yus").read_text() == "// numbers\nfn twice(x) {\n    return x * 2\n}\n")
        self.assertIn("util.twice(xs[0])", (work / "main.yus").read_text())
        self.assertIn("xs.add(5)", (work / "main.yus").read_text())
        # where the name was made
        self.file("main.yus")
        self.go(4, 17)
        page.keyboard.press("F12")
        page.wait_for_selector(".tab.active:has-text('util.yus')")
        # the triangle
        self.file("main.yus")
        page.locator(".editor-actions [aria-label*='Run the program'], .editor-actions [aria-label*='Запустить']").first.click()
        self.until(lambda: "sum 9" in page.locator(".terminal-wrapper .xterm-rows").first.inner_text().replace("\xa0", " "))
        self.shot("3_run")
        # a red dot, F5, the value, and what is inside
        self.go(5, 1)
        page.keyboard.press("F9")
        page.wait_for_selector(".codicon-debug-breakpoint")
        page.keyboard.press("F5")
        page.wait_for_selector(".debug-toolbar")
        values = self.until(lambda: [v for v in [page.locator(".debug-variables").first.inner_text().replace("\xa0", " ")] if "sum" in v])
        self.assertRegex(values[0], r"sum\s*[=:]?\s*\n?\s*9")
        page.locator(".debug-variables .monaco-list-row:has-text('xs')").first.click()
        page.keyboard.press("ArrowRight")
        self.until(lambda: page.locator(".debug-variables .monaco-list-row[aria-level='3']").count() == 3)
        self.shot("4_debug")
        page.keyboard.press("F5")
        page.wait_for_selector(".debug-toolbar", state="hidden")

    def page_of(self, files, **more):
        self.work = self.open(files, **more)
        return self.page

    def test_without_yumiscript(self):
        self.tools.rename(self.user / "elsewhere")
        self.addCleanup(lambda: (self.user / "elsewhere").rename(self.tools))
        page = self.page_of({"a.yus": "let x = 1\n"})
        self.file("a.yus")
        note = page.locator(".notification-toast")
        self.assertIn("YumiScript is not found on this computer", note.inner_text())
        self.shot("5_missing")
        note.get_by_role("button", name="How to install").click()
        page.wait_for_selector(".tab.active:has-text('README.md')")


if __name__ == "__main__":
    unittest.main()

"""The iPhone kit (platform/make_phone_kit.py, kits/phone) as far as Linux can show it: the pages, the server, the QR code, the start script and the Perl server that steps in.

NOT shown here: Safari, an iPhone, macOS.  The server is also built for macOS and runs under the project's model of it when MACHORUN names the model (platform/with_macho_model.sh).
The QR code: the rows below were read back by the decoder of OpenCV 4 (2026-12-23, with two more addresses of versions 2 and 5); the correction bytes are those of the standard's example.

Run:  cd tests/platform && YUMI_TEST_CHROME=... python3 -m unittest -v test_phone_kit"""
import http.client
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

SEED = ROOT / "bootstrap" / "yumic-seed"
CHROME = os.environ.get("YUMI_TEST_CHROME")
AGENT = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1"
CODE = "1fc547f 1054a41 174115d 175d85d 174845d 105b341 1fd557f 000e200 1f7abaa 19a5c82 0a44a6b 0481111 1ddd877 1798c0a 17732ab 1002209 14cf9f4 001551c 1fd015f 104a31b 1753bfc 175f777 175d085 105d179 1fd0aff"
QR = '''import "%s" as qr
print(qr._correction([32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17], 10))
for row in qr.make("http://192.168.1.20:8000/") { print(row.map(fn(b) => if b { "1" } else { "0" }).join("")) }
'''


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ask(port, path="/", agent=AGENT, method="GET"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        c.request(method, path, headers={"User-Agent": agent})
        answer = c.getresponse()
        return answer.status, answer.read()
    finally:
        c.close()


class PhoneKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="phonekit_")
        cls.addClassCleanup(folder.cleanup)
        cls.home = Path(folder.name)
        env = {**os.environ, "TMPDIR": folder.name, "YUMIC": str(SEED), "YUMI_YUMIC": str(SEED), "YUMISCRIPT": native_cli.native()[0]}
        done = subprocess.run([sys.executable, ROOT / "platform" / "make_phone_kit.py", cls.home], capture_output=True, text=True, env=env, timeout=600)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.kit = cls.home / "yumiscript-iphone-kit"
        cls.server = cls.home / "serve"
        subprocess.run([SEED, "build", ROOT / "kits/phone/serve.yus", "-o", cls.server, "--profile=v3"], check=True, capture_output=True)

    def serve(self, *command):
        port = free_port()
        self.said = self.home / f"said-{port}.txt"
        with open(self.said, "w") as out:
            child = subprocess.Popen([*map(str, command), str(port)], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, cwd=self.kit)
        self.addCleanup(lambda: (child.kill(), child.wait()))
        for _ in range(200):
            try:
                ask(port)
                return port
            except OSError:
                time.sleep(0.05)
        self.fail("no answer")

    def test_the_qr_code(self):
        source = self.home / "code.yus"
        text = (ROOT / "kits/phone/qr.yus").read_text(encoding="utf-8").replace("_correction", "correction")
        (self.home / "qr.yus").write_text(text, encoding="utf-8")
        source.write_text((QR % "qr.yus").replace("_correction", "correction"), encoding="utf-8")
        subprocess.run([SEED, "build", source, "-o", self.home / "code", "--profile=v3"], check=True, capture_output=True)
        lines = subprocess.run([self.home / "code"], capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(lines[0], "[196, 35, 39, 119, 235, 215, 231, 226, 93, 23]")
        self.assertEqual(" ".join("%07x" % int(row, 2) for row in lines[1:]), CODE)

    def test_both_servers_give_the_same_pages_and_nothing_else(self):
        for what, port in (("yumiscript", self.serve(self.server, "pages", "127.0.0.1")), ("perl", self.serve("perl", "server.pl", "pages") if shutil.which("perl") else None)):
            if port is None:
                continue
            with self.subTest(server=what):
                status, body = ask(port)
                self.assertEqual((status, re.findall(rb'href="(/[^"]*)"', body)), (200, [b"/%s/iOS-18_2-Safari-18.2" % n for n in (b"game2d", b"game3d", b"app")]))
                self.assertIn(b"/app/not-an-iPhone", ask(port, agent="other <b>")[1])
                for name in ("game2d", "game3d", "app"):
                    self.assertEqual(ask(port, f"/{name}/x"), (200, (self.kit / "pages" / f"{name}.html").read_bytes()))
                for path in ("/done/", "/done/zz", "/done/4d", "/done/" + "YUMISCRIPT IPHONE | a | b | c | d | e | f | \x1b[2J".encode().hex(), "/../server.pl", "/server.pl", "/%2e%2e/server.pl", "/pages/app.html", "/game2d.html"):
                    self.assertEqual(ask(port, path)[0], 404, path)
                self.assertEqual(ask(port, "//etc/passwd"), ask(port), "an address without a name is the list")
                self.assertNotEqual(ask(port, method="POST")[0], 200)
                # a connection that says nothing (Safari opens some in advance) does not hold up the others
                with socket.create_connection(("127.0.0.1", port)):
                    begin = time.monotonic()
                    self.assertEqual(ask(port)[0], 200)
                    self.assertLess(time.monotonic() - begin, 3)

    def test_the_invitation_shows_code_and_address(self):
        port = self.serve(self.server, "pages", "192.168.7.7")
        self.assertIn(f"http://192.168.7.7:{port}/".encode(), ask(port, "/start")[1])
        status, picture = ask(port, "/qr.bmp")
        self.assertEqual((status, picture[:2], int.from_bytes(picture[2:6], "little")), (200, b"BM", len(picture)))

    def test_the_pages_ask_for_nothing_outside(self):
        for page in (self.kit / "pages").glob("*.html"):
            text = page.read_text(encoding="utf-8")
            self.assertEqual(re.findall(r'(?:src|href)="(https?:[^"]*)"', text), [], page.name)

    def start(self, broken):
        kit = self.home / ("broken" if broken else "whole")
        shutil.copytree(self.kit, kit)
        if broken:
            (kit / "bin/serve").write_text("#!/bin/sh\nexit 1\n")
        else:
            shutil.copy(self.server, kit / "bin/serve")
        said = self.home / f"{kit.name}.txt"
        with open(said, "w") as out:
            child = subprocess.Popen(["sh", str(kit / "START.command")], stdin=subprocess.DEVNULL, stdout=out, stderr=out, env={"PATH": "/usr/bin:/bin", "HOME": str(self.home), "KIT_MODEL": "1", "KIT_ADDRESS": "192.168.1.20", "KIT_OPEN": "echo"})
        try:
            for _ in range(240):
                if "закройте это окно" in said.read_text(encoding="utf-8"):
                    break
                time.sleep(0.1)
        finally:
            child.terminate()
            child.wait(20)
        text = said.read_text(encoding="utf-8")
        port = int(re.search(r"192\.168\.1\.20:(\d+)", text)[1])
        time.sleep(0.3)
        with self.assertRaises(OSError, msg="the server ends with the script"):
            ask(port)
        return text, port

    @unittest.skipUnless(shutil.which("curl"), "NOT MEASURED: the script uses curl, which macOS has")
    def test_the_start_script(self):
        text, port = self.start(False)
        self.assertIn(f"http://127.0.0.1:{port}/start", text)
        self.assertNotIn("не запустился", text)

    @unittest.skipUnless(shutil.which("curl") and shutil.which("perl"), "NOT MEASURED: needs curl and perl, which macOS has")
    def test_perl_steps_in(self):
        text, port = self.start(True)
        self.assertIn("Сервер на YumiScript на этом Mac не запустился", text)
        self.assertIn(f"наберите адрес:   http://192.168.1.20:{port}", text)

    def test_the_scripts_refuse_to_run_off_a_mac(self):
        for script in (self.kit / "START.command", ROOT / "platform/mac_kit/games.sh"):
            self.assertEqual(subprocess.run(["sh", script], capture_output=True, env={"PATH": "/usr/bin:/bin"}).returncode, 2)

    def test_the_measurement_on_a_phone_screen(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("NOT MEASURED: no Playwright")
        port = self.serve(self.server, "pages", "127.0.0.1")
        with sync_playwright() as play:
            chrome = play.chromium.launch(executable_path=CHROME, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            context = chrome.new_context(viewport={"width": 390, "height": 760}, device_scale_factor=2, has_touch=True, is_mobile=True, user_agent=AGENT)
            for name, what in (("game2d", "2D"), ("game3d", "3D"), ("app", "приложение")):
                with self.subTest(page=name):
                    page = context.new_page()
                    problems = []
                    page.on("pageerror", lambda e: problems.append(str(e)))
                    page.goto(f"http://127.0.0.1:{port}/")
                    page.click(f'a[href^="/{name}/"]')
                    if name != "app":
                        page.locator("dialog button").click()
                    page.wait_for_selector("text=Скопировать результат", timeout=90000)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
                    line = page.locator("text=YUMISCRIPT IPHONE").inner_text()
                    self.assertRegex(line, rf"^YUMISCRIPT IPHONE \| {what} \| \d+\.\d кадров/с \| худшая секунда \d+ \| самая долгая пауза \d+ мс \| кадров \d+ \| запуск 1 \| iOS-18_2-Safari-18\.2$")
                    page.evaluate("window.taken = ''; document.addEventListener('copy', () => window.taken = String(document.getSelection()) || document.activeElement.value)")
                    page.click("text=Скопировать результат")
                    self.assertEqual(page.evaluate("window.taken"), line)
                    page.click("text=Продолжить")
                    page.wait_for_selector("text=Показать результат")
                    self.assertEqual(problems, [])
                    page.close()
            chrome.close()
        # the Mac makes one line of the three
        for _ in range(50):
            said = self.said.read_text(encoding="utf-8")
            if "Готово. Пришлите эту строку" in said:
                break
            time.sleep(0.1)
        part = r"\d+\.\d кадров/с, худшая секунда \d+, самая долгая пауза \d+ мс, кадров \d+, запуск 1"
        self.assertRegex(said, rf"(?m)^YUMISCRIPT IPHONE \| iOS-18_2-Safari-18\.2 \| 2D: {part} \| 3D: {part} \| приложение: {part}$")


if __name__ == "__main__":
    unittest.main()

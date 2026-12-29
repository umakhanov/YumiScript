"""std.qr.  Reading: the pictures of tests/fixtures/qr were made by another program (segno and Pillow): turned, taken from the side, covered, light on dark, in a mirror, every kind of PNG.
Writing: the squares of some codes are kept as sums; codes of all sizes and levels with the same program were read by a third one (ZXing), and are again when `zxingcpp` and Pillow are installed.

Run:  cd tests/apps && python3 -m unittest test_std_qr"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A

ROOT = Path(__file__).resolve().parents[2]
PICTURES = ROOT / "tests/fixtures/qr"
READS = '''
let folder = cli.args()[0]
for name, text in json.parse(files.read_text(folder + "/texts.json")) {
    let got = qr.read(files.read_bytes(folder + "/" + name + ".png"))
    print(name, if got == text { "right" } else { json.encode(got) })
}
'''
WRITES = '''
fn sum_of(rows) { return crypto.sha256(rows.map(fn(row) => row.map(fn(dark) => if dark { "#" } else { "." }).join("")).join("\\n"))[:16] }
for one in [["A", "L"], ["https://yumiscript.dev/", "M"], ["0123456789" * 30, "Q"], ["Привет 😀 " * 40, "H"], ["x" * 2953, "L"], ["9" * 7089, "L"]] {
    let rows = qr.cells(one[0], one[1])
    print(len(rows), sum_of(rows))
}
let page = qr.svg("a", 100, color = "#123", background = "#ffeedd")
print(page[:60], page.has("<script"), html.parse(page).first("path").attributes["fill"], len(ui.picture(page, "code")) > 0)
print(qr.terminal("a").lines()[0], len(qr.terminal("a").lines()), qr.terminal("a", dark = false).lines()[0].trim() == "")
// pixels: grey, RGB, RGBA; what is written is read
let rows = qr.cells("pixels", "M")
let n = (len(rows) + 8) * 3
fn pixel(i) {
    let x = i % n div 3 - 4
    let y = i div n div 3 - 4
    return if x >= 0 and y >= 0 and x < len(rows) and y < len(rows) and rows[y][x] { 0 } else { 255 }
}
let grey = range(n * n).map(pixel)
var rgba = []
for v in grey { for one in [v, v, v, 255] { rgba.add(one) } }
print(qr.read(grey, n, n), qr.read(rgba, n, n), qr.read([255] * 100, 10, 10), qr.read([0], 1, 1))
for text in ["1", "12", "123", "A", "AB", "a", " ", "é", "a\\nb", "0" * 100, "HTTPS://A.B/C?", "\\u0000"] { if qr.read(qr.png(text, 2)) != text { print("LOST", json.encode(text)) } }
fn told(work) {
    try { return work() } catch e { return e.message }
}
print(told(fn() => qr.cells("")))
print(told(fn() => qr.png("a", 0)))
print(told(fn() => qr.svg("a", 10, color = "red\\"/>")))
print(told(fn() => qr.cells("a", "Z")))
print(told(fn() => qr.cells("x" * 2954, "L")))
print(told(fn() => qr.read([1, 2, 3])))
print(told(fn() => qr.read([1, 2, 3], 2, 2)))
print(told(fn() => qr.read("text")))
'''
WRITTEN = '''@SUMS@<svg xmlns="http://www.w3.org/2000/svg" width="100" height=" false #ffeedd true
█████████████████████████ 13 true
pixels pixels null null
std.qr.cells: expected a text with something in it
std.qr.png: scale is 1 to 64 pixels for one square
std.qr.svg: color is a colour like "#1a2b3c"
std.qr.cells: level is "L", "M", "Q" or "H"
std.qr.cells: the text is too long for a QR code: at most 2953 bytes with level "L", 2331 with "M", 1663 with "Q", 1273 with "H"
std.qr.read: expected the bytes of a PNG file; for pixels give their width and height too
std.qr.read: expected 4, 12 or 16 numbers for this width and height, and there are 3
std.qr.read: expected the bytes of a PNG file; for pixels give their width and height too
'''
SUMS = '''21 421343e113b205fa
25 3ecaaf39f999931e
53 8e3729ce5488db29
137 689cbf2a0b358e27
177 0e16b13ec8a9d36e
177 2c41fa897aab2ad1
'''
BROKEN = '''
let good = files.read_bytes(cli.args()[0])
var told = {}
for i in range(400) {
    var bytes = good
    if i % 4 == 0 { bytes = bytes[:random.integer(0, len(bytes) - 1)] } else { for k in range(i % 4) { bytes[random.integer(0, len(bytes) - 1)] = random.integer(0, 255) } }
    var got = "null"
    try { got = str(qr.read(bytes)) } catch e { got = e.message }
    told[got] = true
}
for one in told { if not (one in ["null", "https://yumiscript.dev/"] or one.starts("std.qr.read: ")) { print("WRONG", json.encode(one)) } }
print("done", len(told) > 3)
'''


class Codes(unittest.TestCase):
    maxDiff = None

    def ran(self, text, *args):
        with tempfile.TemporaryDirectory(prefix="yumiscript-qr-") as held:
            source = Path(held) / "p.yus"
            source.write_text(text, encoding="utf-8")
            built = subprocess.run(A.compiler_command(source, source.with_suffix("")), capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            done = subprocess.run([str(source.with_suffix("")), *map(str, args)], capture_output=True, text=True, timeout=120, cwd=held)
            self.assertEqual((done.stderr, done.returncode), ("", 0))
            return done.stdout

    def test_pictures_of_another_program(self):
        names = json.loads((PICTURES / "texts.json").read_text(encoding="utf-8"))
        self.assertEqual(self.ran(READS, PICTURES), "".join(f"{name} right\n" for name in names))

    def test_writing(self): self.assertEqual(self.ran(WRITES), WRITTEN.replace("@SUMS@", SUMS))

    def test_damaged_files(self): self.assertEqual(self.ran(BROKEN, PICTURES / "plain.png"), "done true\n")

    def test_another_reader(self):
        try:
            import zxingcpp
            from PIL import Image
        except ImportError: self.skipTest("zxingcpp and Pillow are not installed")
        texts = [[c * n, level] for level in "LMQH" for c, sizes in (("7", (1, 500, 3000)), ("K:", (1, 300, 900)), ("я?", (1, 100, 400))) for n in sizes]
        with tempfile.TemporaryDirectory(prefix="yumiscript-qr-") as held:
            (Path(held) / "t.json").write_text(json.dumps(texts))
            self.ran('for i, c in json.parse(files.read_text(cli.args()[0] + "/t.json")) { files.write_bytes(cli.args()[0] + f"/$i.png", qr.png(c[0], 3, c[1])) }\n', held)
            for i, (text, level) in enumerate(texts):
                with self.subTest(size=len(text), level=level): self.assertIn(text, [r.text for r in zxingcpp.read_barcodes(Image.open(f"{held}/{i}.png"))])

    def test_the_camera_of_a_page(self):
        """ui.scanner in Chromium, whose camera shows a film with a code"""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError: self.skipTest("Playwright is not installed")
        chrome = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
        if not chrome: self.skipTest("no Chromium")
        rows = self.ran('for row in qr.cells("seen by the camera") { print(row.map(fn(d) => if d { "#" } else { "." }).join("")) }').split()
        light = bytearray(b"\xb4" * (640 * 480))
        for y in range(-3, len(rows) + 3):
            for x in range(-3, len(rows) + 3):
                dark = 0 <= y < len(rows) and 0 <= x < len(rows) and rows[y][x] == "#"
                for k in range(9): light[(40 + (y + 3) * 9 + k) * 640 + 100 + (x + 3) * 9:(40 + (y + 3) * 9 + k) * 640 + 109 + (x + 3) * 9] = (b"\x20" if dark else b"\xf0") * 9
        with tempfile.TemporaryDirectory(prefix="yumiscript-qr-") as held:
            held = Path(held)
            (held / "film.y4m").write_bytes(b"YUV4MPEG2 W640 H480 F10:1 Ip A1:1 C420jpeg\n" + (b"FRAME\n" + bytes(light) + b"\x80" * (640 * 240)) * 4)
            (held / "p.yus").write_text('var last = "nothing"\nui.run("x", fn() => [ui.scanner(fn(text) { last = text }), ui.text("Read: " + last)])\n')
            tool = held / "yumiscript"
            self.assertEqual(subprocess.run(A.compiler_command(ROOT / "selfhost/cli/yumiscript.yus", tool), capture_output=True).returncode, 0)
            made = subprocess.run([tool, "build", held / "p.yus", "--web", "-o", held / "p.html"], capture_output=True, text=True, env={**os.environ, "YUMI_YUMIC": A.compiler_command("a", "b")[0]})
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=chrome, args=["--no-sandbox", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", f"--use-file-for-fake-video-capture={held}/film.y4m"])
                page = browser.new_page()
                address = (held / "p.html").as_uri()
                if os.environ.get("YUMI_TEST_ENGINE", "chromium") != "chromium":  # engines.py: only Chromium takes a film for its camera; elsewhere a canvas stands in its place
                    page.add_init_script("""Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: async () => {
                        const rows = %s, c = document.createElement("canvas"), g = c.getContext("2d"); c.width = 640; c.height = 480;
                        setInterval(() => { g.fillStyle = "#b4b4b4"; g.fillRect(0, 0, 640, 480); g.fillStyle = "#f0f0f0"; g.fillRect(100, 40, (rows.length + 6) * 9, (rows.length + 6) * 9); g.fillStyle = "#202020";
                            rows.forEach((row, y) => [...row].forEach((d, x) => { if (d === "#") g.fillRect(127 + x * 9, 67 + y * 9, 9, 9); })); }, 100);
                        return c.captureStream(10); } } });""" % json.dumps(rows))
                page.goto(address)
                page.mouse.click(5, 5)                                             # the camera is asked for after a press
                page.wait_for_selector("text=Read: seen by the camera", timeout=20000)
                browser.close()


if __name__ == "__main__":
    unittest.main()

"""std.image: every form of file against what other decoders made of it (tests/fixtures/image: Pillow 13 with libjpeg-turbo and libwebp, x265), the steps between, what is saved, words with a font
that is built here, and many damaged files.  HEIC wants ffmpeg; without it that part is SKIPPED, not measured.
Run:  cd tests/apps && python3 -m unittest test_std_image"""
import json
import math
import os
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

import appsupport as A

FILES = Path(__file__).resolve().parents[1] / "fixtures/image"
PROGRAM = '''// IN OUT STEP...  one line of standard input is one task, words between tabs
let fonts = {}
while true {
    let line = io.read_line()
    if line == null or line.trim() == "" { break }
    let a = line.trim().split("\\t")
    try {
        var p = if a[0].starts("blank=") { image.blank(int(a[0][6:].split("x")[0]), int(a[0].split("x")[1]), a[0].split("x")[2]) } else { image.open(a[0]) }
        var quality = 82
        for step in a[2:] {
            let halves = step.split("=", 1)
            let n = if halves[0] in ["over", "text"] { [] } else { halves[1].split("x").map(fn(v) => int(v)) }
            match halves[0] {
                case "fit" { p = p.fit(n[0], n[1]) }
                case "cover" { p = p.cover(n[0], n[1]) }
                case "resize" { p = p.resize(n[0], n.get(1)) }
                case "crop" { p = p.crop(n[0], n[1], n[2], n[3]) }
                case "turn" { p = p.turn(n[0]) }
                case "mirror" { p = p.mirror() }
                case "round" { p = p.round(n[0]) }
                case "blur" { p = p.blur(n[0]) }
                case "q" { quality = n[0] }
                case "over" {
                    let o = halves[1].split("@")
                    p = p.over(image.open(o[0]), int(o[1]), int(o[2]), float(o[3]))
                }
                case "text" {
                    let o = halves[1].split("@")
                    p = p.text(o[1].replace("|", "\\n"), int(o[2]), int(o[3]), image.font(o[0]), size = int(o[4]), color = o[5], width = if o[6] == "" { null } else { int(o[6]) }, align = o[7])
                }
            }
        }
        p.save(a[1], quality = quality)
        print("ok", p.width, p.height, p.format)
    } catch e { print("NO " + e.message.replace("\\n", " ")) }
}
'''
MANY = '''for name in files.list_dir(cli.args()[0]) {
    try {
        let p = image.open(cli.args()[0] + "/" + name, most = 3)
        p.fit(20, 20)
        p.crop(0, 0, 1, 1)
        print("ok")
    } catch e { print(e.message) }
}
'''


def png(path):
    """[width, height, rows of RGBA bytes] of a file that std.image wrote; every piece and its sum is looked at"""
    data = Path(path).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at, packed, last = 8, b"", None
    while at < len(data):
        n = int.from_bytes(data[at:at + 4], "big")
        kind, body = data[at + 4:at + 8], data[at + 8:at + 8 + n]
        assert zlib.crc32(kind + body) == int.from_bytes(data[at + 8 + n:at + 12 + n], "big"), kind
        if kind == b"IHDR": w, h, bits, color = struct.unpack(">IIBB", body[:10])
        if kind == b"IDAT": packed += body
        at, last = at + 12 + n, kind
    assert last == b"IEND" and bits == 8 and color in (2, 6)
    size, raw, out, above = 3 if color == 2 else 4, zlib.decompress(packed), [], None
    row = w * size
    assert len(raw) == (row + 1) * h
    above = bytearray(row)
    for y in range(h):
        kind, line = raw[y * (row + 1)], bytearray(raw[y * (row + 1) + 1:(y + 1) * (row + 1)])
        for i in range(row):
            a, b, c = line[i - size] if i >= size else 0, above[i], above[i - size] if i >= size else 0
            p = a + b - c
            guess = (0, a, b, (a + b) // 2, min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2])[kind]
            line[i] = (line[i] + guess) & 255
        above = line
        out.append(bytes(line) if size == 4 else b"".join(bytes(line[i:i + 3]) + b"\xff" for i in range(0, row, 3)))
    return w, h, out


def seen(rows):
    """what can be seen: the color behind nothing does not count"""
    return b"".join(bytes(r[i:i + 4]) if r[i + 3] else b"\0\0\0\0" for r in rows for i in range(0, len(r), 4))


def near(a, b):
    """decibels between two pictures as bytes; 99: the same"""
    far = sum((x - y) ** 2 for x, y in zip(a, b)) / len(a)
    return 99 if far == 0 else 10 * math.log10(65025 / far)


def font(pack=False):
    """a small font: a box for what is missing, П, o (a round one), Й made of П and a dash, a space; 1000 units"""
    def glyph(contours):
        if not contours: return b""
        points = [p for c in contours for p in c]
        ends, n = [], -1
        for c in contours:
            n += len(c)
            ends.append(n)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        diff = lambda v: b"".join(struct.pack(">h", b - a) for a, b in zip([0] + v, v))
        d = struct.pack(">hhhhh", len(contours), min(xs), min(ys), max(xs), max(ys)) + b"".join(struct.pack(">H", e) for e in ends) + b"\0\3abc" + bytes(p[2] for p in points) + diff(xs) + diff(ys)
        return d + b"\0" * (-len(d) % 4)
    box = lambda x, y, w, h: [(x, y, 1), (x, y + h, 1), (x + w, y + h, 1), (x + w, y, 1)]
    pe = [(100, 0, 1), (100, 700, 1), (600, 700, 1), (600, 0, 1), (500, 0, 1), (500, 600, 1), (200, 600, 1), (200, 0, 1)]
    ring = [(0, 250, 1), (0, 500, 0), (250, 500, 1), (500, 500, 0), (500, 250, 1), (500, 0, 0), (250, 0, 1), (0, 0, 0)]
    both = struct.pack(">hhhhh", -1, 0, 0, 0, 0) + struct.pack(">HHhh", 0x23, 1, 0, 0) + struct.pack(">HHbbh", 0x0A, 4, 0, 0, 1 << 14)
    glyphs = [glyph([box(0, 0, 400, 700)]), glyph([pe]), glyph([ring]), both + b"\0" * (-len(both) % 4), glyph([box(250, 750, 200, 50)]), b""]
    wide = [500, 700, 500, 700, 700, 300]
    loca, at = [], 0
    for g in glyphs:
        loca.append(at)
        at += len(g)
    loca.append(at)
    codes = {0x20: 5, ord("o"): 2, 0x41F: 1, 0x419: 3}
    ordered = sorted(codes) + [0xFFFF]
    n = len(ordered)
    cmap = b"".join([struct.pack(">HHHHHHH", 4, 16 + 8 * n, 0, 2 * n, 0, 0, 0)] + [struct.pack(">H", c) for c in ordered] + [b"\0\0"] + [struct.pack(">H", c) for c in ordered] + [struct.pack(">H", (codes.get(c, 0) - c) & 65535) for c in ordered] + [b"\0\0"] * n)
    tables = {b"cmap": struct.pack(">HHHHI", 0, 1, 3, 1, 12) + cmap, b"glyf": b"".join(glyphs), b"head": struct.pack(">IIIIHHQQhhhhHHhhh", 65536, 0, 0, 0x5F0F3CF5, 0, 1000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0), b"hhea": struct.pack(">Ihhh", 65536, 800, -200, 0) + b"\0" * 24 + struct.pack(">H", len(wide)),
              b"hmtx": b"".join(struct.pack(">Hh", w, 0) for w in wide), b"loca": b"".join(struct.pack(">I", v) for v in loca), b"maxp": struct.pack(">IH", 65536, len(glyphs)), b"kern": struct.pack(">HHHHHHHHH", 0, 1, 0, 20, 1, 1, 0, 0, 0) + struct.pack(">HHh", 1, 2, -100)}
    head, body = b"", b""
    start = (44 + 20 * len(tables)) if pack else 12 + 16 * len(tables)
    for name in sorted(tables):
        d = tables[name]
        kept = zlib.compress(d, 9) if pack and len(zlib.compress(d, 9)) < len(d) else d
        head += name + (struct.pack(">IIII", start + len(body), len(kept), len(d), 0) if pack else struct.pack(">III", 0, start + len(body), len(d)))
        body += kept + b"\0" * (-len(kept) % 4)
    if pack: return b"wOFF" + struct.pack(">IIHHIHHIIIII", 65536, start + len(body), len(tables), 0, 12 + 16 * len(tables) + sum(len(d) + 3 & ~3 for d in tables.values()), 1, 0, 0, 0, 0, 0, 0) + head + body
    return struct.pack(">IHHHH", 65536, len(tables), 0, 0, 0) + head + body


class Image(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory(prefix="yumiscript-image-")
        cls.addClassCleanup(held.cleanup)
        cls.dir = Path(held.name)
        for name, text in (("p", PROGRAM), ("many", MANY)):
            (cls.dir / (name + ".yus")).write_text(text, encoding="utf-8")
            done = subprocess.run(A.compiler_command(cls.dir / (name + ".yus"), cls.dir / name), capture_output=True, text=True, timeout=300)
            assert done.returncode == 0, done.stdout + done.stderr
        sizes, blob, at = json.loads((FILES / "expected.json").read_text()), zlib.decompress((FILES / "expected.bin").read_bytes()), 0
        cls.want = {}
        for name in sorted(sizes):
            w, h = sizes[name]
            cls.want[name] = w, h, [blob[at + y * w * 4:at + (y + 1) * w * 4] for y in range(h)]
            at += w * h * 4
        (cls.dir / "f.ttf").write_bytes(font())
        (cls.dir / "f.woff").write_bytes(font(True))

    def run_all(self, tasks, **env):
        done = subprocess.run([str(self.dir / "p")], input="".join("\t".join(map(str, t)) + "\n" for t in tasks) + "\n", capture_output=True, text=True, timeout=300, env={"PATH": os.environ["PATH"], "TMPDIR": str(self.dir), **env})
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), len(tasks))
        return lines

    def made(self, source, *steps, out="out.png"):
        """the rows of a picture after these steps"""
        said = self.run_all([(FILES / source if not source.startswith("blank=") else source, self.dir / out, *steps)])[0]
        self.assertRegex(said, "^ok ")
        w, h, rows = png(self.dir / out) if out.endswith(".png") else self.again(self.dir / out)
        self.assertEqual(said.split()[1:3], [str(w), str(h)])
        return w, h, rows

    def again(self, path):
        self.assertRegex(self.run_all([(path, self.dir / "again.png")])[0], "^ok ")
        return png(self.dir / "again.png")

    def test_every_form_of_file(self):
        names = [n for n in self.want if n != "tiles.heic"]
        self.assertEqual(len(names), 32)
        for name, line in zip(names, self.run_all([(FILES / n, self.dir / (n + ".png")) for n in names])):
            with self.subTest(name):
                kind = {"jpg": "jpeg"}.get(name.split(".")[1], name.split(".")[1])
                self.assertEqual(line, "ok %d %d %s" % (*self.want[name][:2], kind))
                self.assertEqual(seen(png(self.dir / (name + ".png"))[2]), seen(self.want[name][2]))

    @unittest.skipUnless(shutil.which("ffmpeg"), "no ffmpeg: HEIC is NOT MEASURED")
    def test_heic(self):
        w, h, rows = self.made("tiles.heic")
        self.assertEqual((w, h), self.want["tiles.heic"][:2])
        self.assertGreater(near(b"".join(rows), b"".join(self.want["tiles.heic"][2])), 26)
        self.assertEqual([p for p in self.dir.iterdir() if p.name.startswith("yumiscript-picture")], [], "nothing stays behind")

    def test_heic_without_a_program(self):
        self.assertIn("need the program ffmpeg", self.run_all([(FILES / "tiles.heic", self.dir / "x.png")], PATH=str(self.dir))[0])

    def test_the_way_the_camera_was_held(self):
        """another size and a part of a turned photograph come out as if it had been turned first"""
        for way in range(2, 9):
            with self.subTest(way):
                whole = self.want[f"way{way}.jpg"]
                (self.dir / "turned.png").unlink(missing_ok=True)
                self.run_all([(FILES / f"way{way}.jpg", self.dir / "turned.png")])
                for steps in (("resize=30x20",), ("cover=24x24",), ("fit=25x25",), ("crop=3x5x20x9",)):
                    a = self.made(f"way{way}.jpg", *steps)
                    self.run_all([(self.dir / "turned.png", self.dir / "b.png", *steps)])
                    b = png(self.dir / "b.png")
                    self.assertEqual(a[:2], b[:2])
                    self.assertGreater(near(b"".join(a[2]), b"".join(b[2])), 30, steps)
                self.assertEqual(whole[:2], (61, 43) if way < 5 else (43, 61))

    def test_turn_mirror_crop(self):
        w, h, rows = self.want["clear.png"]
        at = lambda x, y: rows[y][x * 4:x * 4 + 4]
        cases = {"turn=90": (h, w, lambda x, y: at(y, h - 1 - x)), "turn=180": (w, h, lambda x, y: at(w - 1 - x, h - 1 - y)), "turn=270": (h, w, lambda x, y: at(w - 1 - y, x)), "turn=-90": (h, w, lambda x, y: at(w - 1 - y, x)), "turn=0": (w, h, at),
                 "mirror=0": (w, h, lambda x, y: at(w - 1 - x, y)), "crop=7x9x20x11": (20, 11, lambda x, y: at(x + 7, y + 9))}
        for step, (new_w, new_h, right) in cases.items():
            with self.subTest(step):
                got = self.made("clear.png", step)
                self.assertEqual(got[:2], (new_w, new_h))
                self.assertEqual(seen(got[2]), seen([b"".join(right(x, y) for x in range(new_w)) for y in range(new_h)]))

    def test_sizes(self):
        for step, size in (("fit=30x30", (30, 21)), ("fit=500x500", (61, 43)), ("fit=20x5", (7, 5)), ("cover=30x30", (30, 30)), ("cover=200x10", (200, 10)), ("resize=122", (122, 86)), ("resize=5x99", (5, 99)), ("resize=1x1", (1, 1))):
            with self.subTest(step): self.assertEqual(self.made("plain.jpg", step)[:2], size)
        # one color stays that color, also at the border and where it can be seen through
        for color in ("#336699", "#33669980"):
            for step in ("resize=7x200", "cover=300x20", "blur=9", "turn=90"):
                w, h, rows = self.made("blank=50x40x" + color, step)
                right = bytes.fromhex(color[1:].ljust(8, "f"))
                # times the opacity and back in whole numbers: one step beside the color where it can be seen through
                self.assertTrue(all(abs(r[i] - right[i % 4]) <= (len(color) > 7) for r in rows for i in range(w * 4)), step)

    def test_hidden_colors_do_not_come_out(self):
        """what stands behind an empty pixel does not bleed into its neighbours"""
        self.run_all([("blank=40x40x#ff000000", self.dir / "red.png"), ("blank=20x40x#0000ff", self.dir / "blue.png")])
        w, h, rows = self.made("blank=40x40x#ff000000", f"over={self.dir / 'blue.png'}@0@0@1", "resize=11x11")
        self.assertTrue(all(r[i] == 0 for r in rows for i in range(0, len(r), 4) if r[i + 3]), rows[0])

    def test_over(self):
        self.run_all([("blank=10x10x#0000ff80", self.dir / "half.png")])
        half = self.dir / "half.png"
        w, h, rows = self.made("blank=20x20x#ffffff", f"over={half}@15@-5@1", f"over={half}@-100@0@1")
        dot = lambda x, y: tuple(rows[y][x * 4:x * 4 + 4])
        self.assertEqual((dot(15, 0), dot(19, 4), dot(14, 0), dot(15, 5)), ((127, 127, 255, 255), (127, 127, 255, 255), (255,) * 4, (255,) * 4))
        self.assertEqual(self.made("blank=20x20x#ffffff", f"over={half}@0@0@0.5")[2][0][:4], bytes((191, 191, 255, 255)))
        self.assertEqual(self.made("blank=20x20x#00000000", f"over={half}@0@0@1")[2][0][:4], bytes((0, 0, 255, 128)))

    def test_round_and_blur(self):
        w, h, rows = self.made("blank=60x40x#ffffff", "round=15")
        solid = [[r[x * 4 + 3] for x in range(w)] for r in rows]
        self.assertEqual((solid[0][0], solid[0][15], solid[20][0], solid[39][59], solid[4][4] in range(1, 255) or solid[5][4] in range(1, 255)), (0, 255, 255, 0, True))
        self.assertTrue([r[::-1] for r in solid[::-1]] == solid)
        area = sum(map(sum, solid)) / 255
        self.assertAlmostEqual(area, 60 * 40 - (4 - math.pi) * 225, delta=3)
        w, h, rows = self.made("blank=41x41x#00000000", "round=99")
        self.run_all([("blank=9x9x#ffffff", self.dir / "dot.png")])
        w, h, rows = self.made("blank=61x61x#000000", f"over={self.dir / 'dot.png'}@26@26@1", "blur=6")
        light = [[r[x * 4] for x in range(w)] for r in rows]
        self.assertAlmostEqual(sum(map(sum, light)) / 255, 81, delta=4)
        for other in ([r[::-1] for r in light[::-1]], [list(c) for c in zip(*light)]): self.assertLessEqual(max(abs(a - b) for r, o in zip(light, other) for a, b in zip(r, o)), 1, "the same on every side")
        self.assertTrue(light[30][30] > light[30][24] > light[30][20] > 0 == light[30][5])

    def test_saved(self):
        """what is written is read again: JPEG and WebP as near as their quality, the opacity of WebP exactly; and the notes of the camera are gone"""
        plain, clear = b"".join(self.want["colors.png"][2]), self.want["clear.png"]
        for out, quality, least in (("a.jpg", 95, 33), ("a.jpg", 60, 23), ("a.jpg", 1, 10), ("a.webp", 95, 26), ("a.webp", 60, 23), ("a.webp", 1, 12)):
            with self.subTest(out, quality=quality): self.assertGreater(near(b"".join(self.made("colors.png", f"q={quality}", out=out)[2]), plain), least)
        got = self.made("clear.png", "q=80", out="c.webp")[2]
        self.assertEqual([r[3::4] for r in got], [r[3::4] for r in clear[2]])
        w, h, white = self.made("clear.png", "q=95", out="c.jpg")
        self.assertGreater(min(white[21][30 * 4:30 * 4 + 3]), 240, "white behind the hole")
        for name in ("way6.jpg",):
            self.assertIn(b"Secret Camera", (FILES / name).read_bytes())
            for out in ("m.jpg", "m.png", "m.webp"):
                self.made(name, out=out)
                data = (self.dir / out).read_bytes()
                for word in (b"Secret", b"Exif", b"EXIF", b"eXIf"): self.assertNotIn(word, data)
        for size in ("1x1", "16x16", "17x33", "3x100", "8x9"):
            for out in ("s.jpg", "s.webp", "s.png"):
                with self.subTest(size, out=out): self.assertEqual(self.made("plain.jpg", "resize=" + size, "q=70", out=out)[:2], tuple(map(int, size.split("x"))))

    def test_words(self):
        f = self.dir / "f.ttf"
        draw = lambda words, x=0, y=0, size=100, color="#ffffff", width="", align="left", face=f, room="300x220": self.made(f"blank={room}x#000000", f"text={face}@{words}@{x}@{y}@{size}@{color}@{width}@{align}")
        w, h, rows = draw("П")
        dot = lambda x, y: rows[y][x * 4]
        # 800 units above the line, 1000 a line: at 100 pixels П stands from (10, 10) to (60, 80), its legs are 10 wide
        self.assertEqual([dot(12, 12), dot(12, 78), dot(57, 78), dot(35, 15), dot(35, 40), dot(5, 40), dot(65, 40), dot(12, 82)], [255, 255, 255, 255, 0, 0, 0, 0])
        self.assertAlmostEqual(sum(r[i] for r in rows for i in range(0, len(r), 4)) / 255, 10 * 70 * 2 + 30 * 10, delta=2)
        packed = draw("П", face=self.dir / "f.woff")
        self.assertEqual(packed[2], rows)
        w, h, rows = draw("o")
        # the round one: four curves of the second degree take 5/6 of the square
        self.assertAlmostEqual(sum(r[i] for r in rows for i in range(0, len(r), 4)) / 255, 2500 * 5 / 6, delta=15)
        w, h, rows = draw("Й")
        self.assertEqual((dot(30, 2), dot(30, 7), dot(12, 40)), (255, 0, 255), "made of two")
        w, h, rows = draw("Пo")
        self.assertEqual((dot(62, 55), dot(85, 55), dot(107, 55), dot(112, 55)), (255, 255, 255, 0), "a pair that stands closer")
        w, h, rows = draw("o o o", size=40, width=50, align="right")
        columns = [x for x in range(w) if any(r[x * 4] for r in rows)]
        lines = [y for y, r in enumerate(rows) if any(r[::4])]
        self.assertEqual((columns[0] >= 29, columns[-1], lines[0] in (12, 11), lines[-1]), (True, 49, True, 111), "three lines of 40")
        w, h, rows = draw("o|o", size=20, y=-10, x=-5, color="#ff000080")
        self.assertEqual(tuple(rows[2][:4]), (128, 0, 0, 255))
        self.assertEqual(draw("??", room="30x30", x=500)[2], [b"\0\0\0\xff" * 30] * 30)

    def test_mistakes(self):
        (self.dir / "text.txt").write_text("this is no picture at all, only words")
        (self.dir / "bomb.png").write_bytes((FILES / "colors.png").read_bytes()[:16] + struct.pack(">II", 60000, 60000) + (FILES / "colors.png").read_bytes()[24:])
        (self.dir / "short.jpg").write_bytes((FILES / "plain.jpg").read_bytes()[:900])
        (self.dir / "w2.ttf").write_bytes(b"wOF2" + bytes(60))
        (self.dir / "cff.ttf").write_bytes(b"OTTO" + bytes(60))
        words = {("nowhere.jpg", "x.png"): "there is no file nowhere.jpg", (self.dir / "text.txt", "x.png"): "this is no picture that can be read: JPEG, PNG, WebP, GIF, HEIC", (self.dir / "bomb.png", "x.png"): "the picture has 60000 x 60000 pixels, more than most = 50 million",
                 (self.dir / "short.jpg", "x.png"): "this JPEG file cannot be read: it ends in the middle", (FILES / "plain.jpg", "x.bmp"): "a picture is saved as jpeg, png or webp, not 'bmp'", (FILES / "plain.jpg", "x.png", "crop=60x0x5x5"): "the part would end at 65 x 5",
                 (FILES / "plain.jpg", "x.png", "turn=45"): "degrees is 90, 180, 270", (FILES / "plain.jpg", "x.png", "fit=0x5"): "width is from 1 to 65500, not 0", (FILES / "plain.jpg", "x.jpg", "q=0"): "quality is from 1 to 100, not 0",
                 ("blank=5x5xred", "x.png"): 'color is written "#1a2b3c"', ("blank=5x5x#000", "x.png", f"text={self.dir / 'w2.ttf'}@a@0@0@9@#fff@@left"): "it is packed as WOFF2. Take the same font as .ttf or .woff",
                 ("blank=5x5x#000", "x.png", f"text={self.dir / 'cff.ttf'}@a@0@0@9@#fff@@left"): "OpenType with CFF", ("blank=5x5x#000", "x.png", f"text={self.dir / 'text.txt'}@a@0@0@9@#fff@@left"): "this is no font", ("blank=5x5x#000", "x.png", f"text={self.dir / 'f.ttf'}@a@0@0@9@#fff@@middle"): 'align is "left", "center" or "right"'}
        for (task, said), line in zip(words.items(), self.run_all(list(words))):
            with self.subTest(said):
                self.assertTrue(line.startswith("NO "), line)
                self.assertIn(said, line)

    def test_damaged_files(self):
        """no file ends the program: 1500 of them, cut, with bytes changed, taken out and put in"""
        rng, folder = random.Random(20), self.dir / "bad"
        folder.mkdir()
        sources = {n: (FILES / n).read_bytes() for n in self.want if n != "tiles.heic"}
        for i in range(1500):
            name = rng.choice(sorted(sources))
            d = bytearray(sources[name])
            how = rng.random()
            if how < .15: d = d[:rng.randrange(len(d))]
            elif how < .25: del d[(at := rng.randrange(len(d))):at + rng.randrange(1, 40)]
            elif how < .35: d[(at := rng.randrange(len(d))):at] = rng.randbytes(rng.randrange(1, 40))
            else:
                for _ in range(rng.choice((1, 1, 2, 5, 20))): d[rng.randrange(min(len(d), 700) if rng.random() < .6 else len(d))] = rng.choice((0, 1, 127, 128, 255, rng.randrange(256)))
            (folder / f"{i:04}_{name}").write_bytes(d)
        done = subprocess.run([str(self.dir / "many"), str(folder)], capture_output=True, text=True, timeout=300, env={"PATH": "/nothing", "YUMI_HEAP_CHECK": "1"})
        lines = done.stdout.splitlines()
        self.assertEqual((done.returncode, done.stderr, len(lines)), (0, "", 1500))
        for line in lines: self.assertRegex(line, r"^ok$|file cannot be read: |this is no picture that can be read|more than most = 3 million|need the program ffmpeg")
        self.assertGreater(lines.count("ok"), 300)


if __name__ == "__main__":
    unittest.main()

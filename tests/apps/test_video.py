"""std.video: films over ffmpeg.  The films are made here with ffmpeg and what comes out is read with ffprobe, not with the module itself.
Run:  cd tests/apps && python3 -m unittest -v test_video        (needs ffmpeg and ffprobe; a skip is not a pass)"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
HARD = "b -y %d'[x];.webm"                                                     # a name that a shell, an option or a filter would take apart
WORDS = "Привет: 50% '; drawtext=text=x \\ [out], and a long line that has to be broken"

WORK = r'''
import std.video as video
import std.files as files
import std.cli as cli
import std.tasks as tasks
import std.time as time

let hard = cli.args()[0]
let words = cli.args()[1]
var heard = []
print(json.encode(video.info(hard)))
video.convert(hard, "convert.mp4", progress = fn(share) { heard.add(share) })
print(json.encode([heard[len(heard) - 1], heard == heard.sort(), heard[0] < 1.0]))
video.cut("a.mp4", "cut.mp4", 1, 2.5)
video.join(["a.mp4", hard, "a.mp4"], "join.mp4")
video.from_pictures(["p.png", "p%d.jpg"], "pictures.mp4", seconds = 1.5, audio = "s.mp3")
video.from_pictures(["p.png"], "tall.mp4", seconds = 1, width = 540, height = 960)
video.resize("a.mp4", "inside.mp4", 200, 200)
video.resize("a.mp4", "full.mp4", 200, 201, fill = true)
video.sound(hard, "s.mp3", "sound.mp4")
video.sound("a.mp4", "s.mp3", "both.mp4", keep = true, volume = 0.5)
video.mute("a.mp4", "mute.mp4")
video.caption("a.mp4", "caption.mp4", words, color = "#7a5230", start = 0, end = 2)
print(json.encode([video.poster("a.mp4", "poster.jpg", at = 99), video.poster("a.mp4", "small.webp", width = 160)]))
print(json.encode(video.frames("a.mp4", "frames", every = 1)))
'''

NOT = r'''
import std.video as video
import std.files as files
import std.cli as cli
import std.tasks as tasks
import std.time as time
fn say(f) { try { print("no error", f()) } catch problem { print(problem.message) } }
let hard = cli.args()[0]
say(fn() => video.info("p.yus"))
say(fn() => video.info("no.mp4"))
say(fn() => video.info("list.m3u8"))
say(fn() => video.convert("disguised.mp4", "x.mp4"))
say(fn() => video.convert("joined.mp4", "x.mp4"))
say(fn() => video.info("https://example.com/a.mp4"))
say(fn() => video.convert("a.mp4", "x.txt"))
say(fn() => video.convert("a.mp4", "nowhere/x.mp4"))
say(fn() => video.cut("a.mp4", "x.mp4", 9, 10))
say(fn() => video.cut("a.mp4", "x.mp4", 2, 1))
say(fn() => video.sound("a.mp4", hard, "x.mp4"))
say(fn() => video.from_pictures(["a.mp4"], "x.mp4"))
say(fn() => video.caption("a.mp4", "x.mp4", "a", color = "red:x=1"))
say(fn() => video.convert("long.mp4", "x.mp4", progress = fn(share) => false))
let begun = time.monotonic()
say(fn() => video.convert("long.mp4", "x.mp4", limit = 0.5))
print(time.monotonic() - begun < 3)
// the others go on meanwhile, and no more than two work at once
var ticks = 0
let clock = tasks.every(0.02, fn() { ticks += 1 })
let begun_all = time.monotonic()
tasks.gather(range(4).map(fn(i) => fn() => video.cut("long.mp4", f"many$i.mp4", 0, 6)))
print(ticks > (time.monotonic() - begun_all) * 25)
tasks.stop(clock)
video.limits(seconds = 3)
say(fn() => video.convert("a.mp4", "x.mp4"))
'''


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
class Films(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="yumiscript-video-"))
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        for name, text in (("p", WORK), ("no", NOT)):
            (cls.dir / f"{name}.yus").write_text(text)
            made = subprocess.run([SEED, "build", cls.dir / f"{name}.yus", "-o", cls.dir / name, "--profile=v3"], capture_output=True, text=True)
            assert made.returncode == 0, made.stdout + made.stderr

        def make(*args):
            subprocess.run(["ffmpeg", "-v", "error", "-y", *args], cwd=cls.dir, check=True)
        make("-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=4", "-f", "lavfi", "-i", "sine=440:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-metadata", "location=+55.7+37.6/", "-metadata", "title=secret", "-shortest", "a.mp4")
        make("-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=3", "-an", "file:" + HARD)
        make("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=60", "-c:v", "libx264", "-preset", "ultrafast", "-an", "long.mp4")
        make("-f", "lavfi", "-i", "sine=880:d=1", "s.mp3")
        make("-f", "lavfi", "-i", "testsrc=s=321x201:d=1", "-frames:v", "1", "p.png")
        make("-f", "lavfi", "-i", "testsrc2=s=500x300:d=1", "-frames:v", "1", "q.jpg")
        (cls.dir / "q.jpg").rename(cls.dir / "p%d.jpg")
        # what a visitor would send to read other files of the server
        text = "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4,\na.mp4\n#EXT-X-ENDLIST\n"
        (cls.dir / "list.m3u8").write_text(text)
        (cls.dir / "disguised.mp4").write_text(text)
        (cls.dir / "joined.mp4").write_text("ffconcat version 1.0\nfile a.mp4\n")

    def probe(self, name):
        said = json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", "file:" + str(self.dir / name)], capture_output=True, check=True).stdout)
        film = next((s for s in said["streams"] if s["codec_type"] == "video"), {})
        sound = [s for s in said["streams"] if s["codec_type"] == "audio"]
        return film.get("codec_name"), film.get("pix_fmt"), film.get("width"), film.get("height"), round(float(said["format"].get("duration", 0)), 1), len(sound), said["format"].get("tags", {})

    def loud(self, name):
        said = subprocess.run(["ffmpeg", "-hide_banner", "-i", "file:" + str(self.dir / name), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True).stderr
        return float(said.split("mean_volume: ")[1].split(" ")[0])

    def test_the_work(self):
        done = subprocess.run([self.dir / "p", HARD, WORDS], cwd=self.dir, capture_output=True, text=True, timeout=200)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        info, heard, posters, frames = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual(info, {"width": 360, "height": 640, "seconds": 3.0, "sound": False, "codec": "vp9", "rate": 30.0, "pixels": "yuv420p"})
        self.assertEqual(heard, [1.0, True, True])
        for name, width, height, seconds, sound in (("convert", 360, 640, 3.0, 0), ("cut", 640, 360, 1.5, 1), ("join", 640, 360, 11.0, 1), ("pictures", 320, 200, 3.0, 1), ("tall", 540, 960, 1.0, 0), ("inside", 200, 112, 4.0, 1),
                                                    ("full", 200, 200, 4.0, 1), ("sound", 360, 640, 3.0, 1), ("both", 640, 360, 4.0, 1), ("mute", 640, 360, 4.0, 0), ("caption", 640, 360, 4.0, 1)):
            with self.subTest(name):
                got = self.probe(name + ".mp4")
                self.assertEqual(got[:4] + (got[5],), ("h264", "yuv420p", width, height, sound))
                self.assertAlmostEqual(got[4], seconds, delta=0.1)
                self.assertFalse({"location", "title"} & set(got[6]))          # where it was filmed goes to nobody
                head = (self.dir / (name + ".mp4")).read_bytes()
                self.assertLess(head.index(b"moov"), head.index(b"mdat"))      # it begins to play before it is loaded
        self.assertGreater(self.loud("both.mp4"), -40)
        self.assertEqual(posters, ["poster.jpg", "small.webp"])
        self.assertEqual((self.probe("poster.jpg")[2:4], self.probe("small.webp")[2:4]), ((640, 360), (160, 90)))
        self.assertEqual(frames, [f"frames/frame-0000{i}.jpg" for i in range(1, 5)])
        self.assertTrue(all((self.dir / f).stat().st_size > 1000 for f in frames))

        def picture(name, at):
            return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", self.dir / name, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        brown = [sum(abs(p[i] - 122) + abs(p[i + 1] - 82) + abs(p[i + 2] - 48) < 40 for i in range(0, len(p), 3)) for p in (picture("caption.mp4", 1), picture("caption.mp4", 3))]
        self.assertGreater(brown[0], brown[1] + 100)                         # the words are there for two seconds
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".video")], [])

    def test_the_recipe(self):
        made = subprocess.run([SEED, "build", ROOT / "examples/recipes/film.yus", "-o", self.dir / "recipe", "--profile=v3"], capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stderr)
        done = subprocess.run([self.dir / "recipe", "p.png", "p%d.jpg", "s.mp3"], cwd=self.dir, capture_output=True, text=True, timeout=100)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(self.probe("film.mp4")[2:6], (320, 200, 6.0, 1))
        self.assertTrue((self.dir / "cover.jpg").exists())

    def test_what_it_refuses(self):
        done = subprocess.run([self.dir / "no", HARD], cwd=self.dir, capture_output=True, text=True, timeout=200)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        want = ['is not a film that can be read', 'there is no file "no.mp4"', "is not a film that can be read", "is not a film that can be read", "is not a film that can be read", "there is no file", "must end with .mp4", 'there is no folder "nowhere"',
                "the film has only 4.0 seconds", "expected the seconds", "has no sound", "is not a picture", "color is written like", "stopped", "it took longer than 0.5 seconds", "true", "true", "longer than 3 seconds"]
        for said, word in zip(done.stdout.splitlines(), want, strict=True):
            self.assertIn(word, said)
            self.assertNotIn(str(self.dir), said)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".video") or p.name == "x.mp4"], [])
        self.assertEqual(self.probe("many3.mp4")[4], 6.0)

    def test_a_small_file_with_an_enormous_picture(self):
        """750 KB that are 16000 x 16000 points when they are unpacked; ffprobe unpacks the first picture by itself.  And a folder whose name looks like a number of a picture"""
        def chunk(kind, data):
            return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
        pack = zlib.compressobj(9)
        rows = b"".join(pack.compress(bytes(1 + 3 * 16000)) for _ in range(16000)) + pack.flush()
        (self.dir / "large.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", (16000).to_bytes(4, "big") * 2 + b"\x08\2\0\0\0") + chunk(b"IDAT", rows) + chunk(b"IEND", b""))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "png_pipe", "-i", "large.png", "-c", "copy", "large.mov"], cwd=self.dir, check=True)
        (self.dir / "d%03d").mkdir()
        (self.dir / "large.yus").write_text('''import std.video as video
fn say(f) { try { print("no error", f()) } catch problem { print(problem.message) } }
say(fn() => video.info("large.mov"))
say(fn() => video.from_pictures(["large.png"], "x.mp4"))
print(video.poster("a.mp4", "d%03d/x%d.jpg"))
''')
        made = subprocess.run([SEED, "build", "large.yus", "-o", "large", "--profile=v3"], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stdout)
        p = subprocess.Popen(["./large"], cwd=self.dir, stdout=subprocess.PIPE, text=True)
        said = p.stdout.read().splitlines()
        p.stdout.close()
        used = os.wait4(p.pid, 0)[2].ru_maxrss // 1024                         # with the largest of its children
        p.returncode = 0
        self.assertIn("more than 40000000 pixels", said[0])
        self.assertIn("is not a picture that can be read", said[1])
        self.assertEqual((said[2], [x.name for x in (self.dir / "d%03d").iterdir()]), ("d%03d/x%d.jpg", ["x%d.jpg"]))
        self.assertLess(used, 300, "MB")

    def test_without_ffmpeg(self):
        done = subprocess.run([self.dir / "p", HARD, WORDS], cwd=self.dir, capture_output=True, text=True, env={"PATH": "/nowhere"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("this needs the program ffmpeg.  Ubuntu: sudo apt install ffmpeg", done.stderr)


if __name__ == "__main__":
    unittest.main()

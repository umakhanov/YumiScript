"""image.beside and parallel.map while many green threads (visitors) call them: nobody waits for ever, nobody is passed over, and what a visitor sent may be large only where that costs little.
Run:  cd tests/apps && python3 -m unittest -v test_beside"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A

INSIDE = '''import std.threading as threading
// two are open, and each asks for another one inside of its work; also from a worker of parallel.map that began while two were open
fn slow(n) {
    time.sleep(0.3)
    return n + 1
}
print(threading.map(fn(i) {
    if i < 2 { return image.beside(i, fn(n) => image.beside(slow(n), fn(m) => m * 10)) }
    time.sleep(0.1)
    return parallel.map([i, i + 1], fn(n) => image.beside(n, fn(m) => m * 100))
}, [0, 1, 2]))
'''
TURNS = '''import std.threading as threading
// visitors keep image.beside busy for three seconds; a call of parallel.map that wants all cores gets what is free
let start = time.monotonic()
var got = 0.0
threading.map(fn(i) {
    if i == 0 {
        time.sleep(0.2)
        let sum = len(parallel.map(range(200), fn(n) => n))
        got = time.monotonic() - start
        return sum
    }
    while time.monotonic() - start < 3 { image.beside(i, fn(n) { time.sleep(0.05) }) }
}, [0, 1, 2, 3, 4])
print(got < 1.5, got)
'''
FILMS = '''import std.threading as threading
video.limits(1)
// a worker that began while a film was made: its own film does not wait for that one
let start = time.monotonic()
var got = 0.0
threading.map(fn(i) {
    if i == 0 { return video.resize("long.mp4", "a.mp4", 1280, 720) }
    time.sleep(0.3)
    parallel.map([1], fn(n) => video.mute("short.mp4", "b.mp4"))
    got = 1.0
}, [0, 1])
print(got)
'''
LARGE = '''fn sent(name) { return {"filename": "a", "size": 1, "content_type": "image/jpeg", "data": files.read_bytes(name)} }
fn say(work) { try { print(work()) } catch problem { print(str(problem)) } }
let name = cli.args()[0]
say(fn() => image.open(sent(name)).fit(1600, 1600).width)
if len(cli.args()) == 1 {
    say(fn() => image.open(sent(name)).crop(0, 0, 10, 10).width)
    say(fn() => image.open(sent(name)).fit(6000, 6000).width)
}
'''


class Beside(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="yumiscript-beside-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def run_it(self, text, *more, seconds=30):
        (self.dir / "p.yus").write_text(text)
        done = subprocess.run(A.compiler_command(self.dir / "p.yus", self.dir / "p"), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = subprocess.run([self.dir / "p", *more], capture_output=True, text=True, timeout=seconds, cwd=self.dir)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        return done.stdout.splitlines()

    def test_one_inside_of_another(self):
        self.assertEqual(self.run_it(INSIDE), ["[10, 20, [200, 300]]"])

    def test_nobody_is_passed_over(self):
        self.assertTrue(self.run_it(TURNS)[0].startswith("true"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_film_in_a_worker(self):
        for name, seconds in (("long.mp4", 20), ("short.mp4", 1)):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=640x360:duration={seconds}", self.dir / name], check=True)
        self.assertEqual(self.run_it(FILMS), ["1.0"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg to make the photographs")
    def test_the_large_photographs_of_a_telephone(self):
        def made(name, form):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=8064x6048", "-frames:v", "1", "-pix_fmt", form, "-q:v", "6", self.dir / name], check=True)
        made("phone.jpg", "yuvj420p")
        made("full.jpg", "yuvj444p")
        made("a.png", "rgb24")
        small, crop, large = self.run_it(LARGE, "phone.jpg")
        self.assertEqual(small, "1600")
        for words in (crop, large):
            self.assertIn("has 8064 x 6048 pixels, more than 25 million: it can only be made smaller", words)
        for other in ("full.jpg", "a.png"):
            self.assertIn("more than most = 25 million", self.run_it(LARGE, other, "short")[0])


if __name__ == "__main__":
    unittest.main()

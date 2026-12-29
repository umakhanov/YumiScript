"""How much files.read_text, files.read_bytes, json.load and a site may read (docs/DECISIONS.md, 2026-12-25).

The author names the path, so an ordinary file may have 256 MiB, or what `limit = BYTES` says; its size is asked before anything is read.  What has no size of its own (a device, a pipe,
/proc) stays at 8 MiB, and so does everything that comes from outside.  Too little memory is an error that can be caught.
Run:  cd tests/security && python3 -m unittest -v test_read_limits"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
SEED = os.environ.get("YUMIC") or str(ROOT / "bootstrap/yumic-seed")
MIB = 1 << 20
ATTEMPT = "fn attempt(what, f) { try { print(what, f()) } catch e { print(what, \"refused:\", e.message) } }\n"
PROGRAM = ATTEMPT + '''attempt("over", fn() => len(files.read_text("over")))
attempt("over more", fn() => len(files.read_text("over", 300000000)))
attempt("nine", fn() => len(files.read_text("nine")))
attempt("bytes", fn() => len(files.read_bytes("nine")))
attempt("zero", fn() => len(files.read_text("/dev/zero")))
attempt("zero more", fn() => len(files.read_text("/dev/zero", limit = 12582912)))
attempt("endless bytes", fn() => len(files.read_bytes("/dev/zero")))
attempt("proc", fn() => len(files.read_text("/proc/self/status")) > 100)
attempt("exact", fn() => files.read_text(path = "ten", limit = 10))
attempt("less", fn() => files.read_text("ten", 9))
attempt("empty", fn() => files.read_text("empty", 0) == "")
for wrong in [-1, "5", 1.5, 2 ** 70, true] { attempt("wrong", fn() => files.read_text("ten", wrong)) }
attempt("json", fn() => json.load("j.json", limit = 5))
attempt("json", fn() => json.load("j.json", limit = 100))
attempt("json over", fn() => json.load("over"))
'''
TOLD = '''over refused: std.files.read_text: file exceeds 256 MiB; more with limit = BYTES
over more 268435457
nine 9437184
bytes refused: std.files.read_bytes: file exceeds 8 MiB
zero refused: std.files.read_text: file exceeds 8 MiB; more with limit = BYTES
zero more refused: std.files.read_text: file exceeds 12 MiB; more with limit = BYTES
endless bytes refused: std.files.read_bytes: file exceeds 8 MiB
proc true
exact 0123456789
less refused: std.files.read_text: file exceeds 9 bytes; more with limit = BYTES
empty true
''' + "wrong refused: std.files.read_text: limit must be a whole number of bytes, up to 1099511627776\n" * 5 + '''json refused: std.json.load: j.json: file exceeds 5 bytes; more with limit = BYTES
json {a: [1, 2, 3]}
json over refused: std.json.load: over: file exceeds 256 MiB; more with limit = BYTES
'''
SITE = '''let app = web.app()
web.post(app, "/up", fn(req) {
    files.write_bytes("got", req["files"]["f"][0]["data"])
    return str(len(files.read_text("got")))
})
web.post(app, "/note", fn(req) => str(len(req["raw"])))
web.run(app, 0)
'''


class ReadLimits(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="limits_"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def build(self, name, source):
        (self.dir / (name + ".yus")).write_text(source, encoding="utf-8")
        done = subprocess.run([SEED, "build", name + ".yus", "-o", name, "--profile=v3"], cwd=self.dir, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return str(self.dir / name)

    def run_it(self, *command, **more):
        done = subprocess.run(command, cwd=self.dir, capture_output=True, text=True, timeout=300, **more)
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])
        return done.stdout

    def test_every_machine_says_the_same(self):
        for name, size in (("over", 256 * MIB + 1), ("nine", 9 * MIB)):
            with open(self.dir / name, "wb") as file:
                file.truncate(size)                                     # no disk is used: a hole reads as zeros
        (self.dir / "ten").write_text("0123456789")
        (self.dir / "empty").touch()
        (self.dir / "j.json").write_text('{"a": [1, 2, 3]}\n')
        self.assertEqual(self.run_it(self.build("limits", PROGRAM)), TOLD)
        self.assertEqual(self.run_it(sys.executable, str(ROOT / "yumiscript.py"), "run", "limits.yus"), TOLD)
        rust = os.environ.get("YUMI_RUST_SOURCE")
        with self.subTest(machine="rust"):
            if not rust:
                self.skipTest("YUMI_RUST_SOURCE is not set")
            self.assertEqual(self.run_it(rust, "run", "limits.yus"), TOLD)

    def test_nothing_is_read_of_a_file_that_is_too_big(self):
        with open(self.dir / "huge", "wb") as file:
            file.truncate(1 << 40)
        program = self.build("huge_one", ATTEMPT + 'attempt("huge", fn() => files.read_text("huge"))\n')
        self.assertIn("exceeds 256 MiB", self.run_it("strace", "-f", "-o", "calls", program) if shutil.which("strace") else self.run_it(program))
        if shutil.which("strace"):
            opened = (self.dir / "calls").read_text().split('"huge"')[-1]
            self.assertNotIn("read(", opened)

    def test_a_pipe_and_a_file_that_grows(self):
        program = self.build("reads", ATTEMPT + 'attempt("text", fn() => len(files.read_text(cli.args()[0], int(cli.args()[1]))))\nattempt("plain", fn() => len(files.read_text(cli.args()[2])))\n')
        for name in ("pipe", "other"):
            os.mkfifo(self.dir / name)

        def feed():
            for name in ("pipe", "other"):
                try:
                    with open(self.dir / name, "wb") as out:
                        for _ in range(9):
                            out.write(b"x" * MIB)
                except BrokenPipeError:
                    pass
        writer = threading.Thread(target=feed, daemon=True)
        writer.start()
        self.assertEqual(self.run_it(program, "pipe", str(20 * MIB), "other"), "text 9437184\nplain refused: std.files.read_text: file exceeds 8 MiB; more with limit = BYTES\n")
        # it is written to while it is read: the answer is some whole size up to the limit, or the refusal, and never more
        grows, stop = self.dir / "grows", threading.Event()
        grows.write_bytes(b"y" * 1000)

        def grow():
            with open(grows, "ab") as out:
                while not stop.is_set() and out.tell() < 64 * MIB:
                    out.write(b"y" * 5000)
                    out.flush()
        writer = threading.Thread(target=grow)
        writer.start()
        try:
            for _ in range(40):
                said = self.run_it(program, "grows", str(2 * MIB), "grows").splitlines()[0].split(" ")
                self.assertTrue(said[1] == "refused:" or 1000 <= int(said[1]) <= 2 * MIB, said)
        finally:
            stop.set()
            writer.join()

    def test_too_little_memory_can_be_caught(self):
        """256 MiB of JSON: the text alone, then millions of small lists.  With a heap of 400 MiB the first fits and the value does not"""
        with open(self.dir / "big.json", "wb") as file:
            part = b"[1],[2]," * 131072
            file.write(b"[")
            for _ in range(255):
                file.write(part)
            file.write(b"[3]]")
        source = '''let text = files.read_text("big.json")
print(len(text))
try { print(len(json.parse(text))) } catch e { print("caught:", e.message) }
try { print(len(json.load("big.json"))) } catch e { print("caught:", e.message) }
print("goes on")
'''
        (self.dir / "memory.yus").write_text(source)
        done = subprocess.run([SEED, "build", "memory.yus", "-o", "memory", "--profile=v3", "--heap-limit=419430400"], cwd=self.dir, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        said = self.run_it(str(self.dir / "memory")).splitlines()
        self.assertEqual((said[0], said[-1], len(said)), (str(255 * MIB + 5), "goes on", 4), said)
        for line in said[1:3]:
            self.assertRegex(line, "^caught: .*out of memory$")

    def test_what_a_visitor_sends_is_not_more_than_before(self):
        p = subprocess.Popen([self.build("site", SITE)], cwd=self.dir, env={"PATH": "/usr/bin:/bin", "YUMI_PORT": "0"}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: (p.terminate(), p.wait(20), p.stdout.close()))
        base = p.stdout.readline().strip()

        def post(path, body, kind):
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, body, {"Content-Type": kind}), timeout=60) as answer:
                    return answer.status, answer.read().decode()
            except urllib.error.HTTPError as problem:
                return problem.code, ""
            except (urllib.error.URLError, ConnectionError):          # the server answers early and closes while the body is still on its way
                return 413, ""

        def upload(size):
            body = b'--b\r\nContent-Disposition: form-data; name="f"; filename="f.txt"\r\nContent-Type: text/plain\r\n\r\n' + b"a" * size + b"\r\n--b--\r\n"
            return post("/up", body, "multipart/form-data; boundary=b")
        self.assertEqual(upload(8 * MIB - 1000), (200, str(8 * MIB - 1000)))
        (self.dir / "got").unlink()
        for size in (8 * MIB + 1, 20 * MIB):
            self.assertEqual(upload(size)[0], 413, size)
        self.assertFalse((self.dir / "got").exists(), "nothing of it reaches the program")
        self.assertEqual(post("/note", json.dumps("a" * 300000).encode(), "application/json")[0], 413)
        self.assertEqual(upload(10)[1], "10")


if __name__ == "__main__":
    unittest.main()

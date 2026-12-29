"""Files that visitors send to std.web: every byte arrives, in memory and with web.limits(app, on_disk = true); many large ones at once do not fill the memory; nothing is left on the disk.
Run:  cd tests/apps && python3 -m unittest -v test_uploads"""
import hashlib
import http.client
import json
import os
import random
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path

import appsupport

ROOT = Path(__file__).resolve().parents[2]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
SITE = r'''
import std.web as web
import std.files as files
import std.crypto as crypto
import std.system as system
import std.image as image
let app = web.app()
files.mkdir_p("kept")
web.limits(app, upload = 6000000, on_disk = system.getenv("ON_DISK") == "1")
web.post(app, "/all", fn(req) {
    var out = []
    for name in req["files"] {
        for one in req["files"][name] {
            let bytes = one["data"] ?? files.read_chunk(one["path"], 0, 8000000)
            out.add([name, one["filename"], one["content_type"], one["size"], crypto.sha256_bytes(bytes), one["data"] == null])
        }
    }
    return web.json({"files": out, "fields": req["body"]})
})
web.post(app, "/save", fn(req) {
    let one = req["files"]["photo"][0]
    let kept = web.save_upload(one, "kept", [".png"], 5500000)
    return web.json({"name": kept["name"], "size": kept["size"], "again": files.exists(one.get("path", "-") ?? "-")})
})
web.post(app, "/text", fn(req) => web.text(web.upload_text(req["files"]["photo"][0], 2000000)[:20]))
web.post(app, "/picture", fn(req) => web.json(image.info(req["files"]["photo"])))
web.post(app, "/small", fn(req) {
    try { return web.text(str(image.beside(req["files"]["photo"], fn(p) => image.open(p).fit(100, 100).width))) } catch problem { return web.text("more than " + str(problem).split("more than ")[1], 400) }
})
web.static(app, "/kept", "kept", 600)
web.get(app, "/enter", fn(req) {
    web.session_set(req, "who", 1)
    return web.text("in")
})
web.post(app, "/json", fn(req) => web.json(web.save_upload(req["body"]["photo"], "kept", [".png"])))
web.post(app, "/json/text", fn(req) => web.text(web.upload_text(req["body"]["photo"])))
web.post(app, "/json/picture", fn(req) => web.json(image.info(req["body"]["photo"])))
web.post(app, "/leave", fn(req) => web.text("ok"))
web.post(app, "/fall", fn(req) { throw "no" })
web.get(app, "/", fn() => web.text("here"))
web.run(app, 0)
'''


class Uploads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="yumiscript-uploads-"))
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        (cls.dir / "site.yus").write_text(SITE)
        made = subprocess.run([SEED, "build", cls.dir / "site.yus", "-o", cls.dir / "site", "--profile=v3"], capture_output=True, text=True)
        assert made.returncode == 0, made.stdout + made.stderr

    def site(self, on_disk):
        work = Path(tempfile.mkdtemp(dir=self.dir))
        (work / "tmp").mkdir()
        p = subprocess.Popen([self.dir / "site"], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, "ON_DISK": "1" if on_disk else "0", "TMPDIR": str(work / "tmp"), "YUMI_HELPER_DIR": str(appsupport.helper_dir())})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.port = int(re.search(r":(\d+)\s*$", p.stdout.readline())[1])
        self.work, self.process = work, p

    def form(self, parts, mark):
        out = b""
        for name, file, kind, data in parts:
            head = f'Content-Disposition: form-data; name="{name}"' + (f'; filename="{file}"\r\nContent-Type: {kind}' if file else "")
            out += b"--" + mark + b"\r\n" + head.encode() + b"\r\n\r\n" + data + b"\r\n"
        return out + b"--" + mark + b"--\r\n"

    def send(self, path, body, mark):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        head = {"Content-Type": "multipart/form-data; boundary=" + mark.decode()}
        c.request("POST", path, body, head)
        r = c.getresponse()
        got = r.status, r.read()
        c.close()
        return got

    def left(self):
        return sorted(x.name for x in (self.work / "tmp").iterdir())

    def test_every_byte_arrives(self):
        rng = random.Random(7)
        for on_disk in (False, True):
            self.site(on_disk)
            for i in range(60):
                mark = bytes(rng.choice(b"abcXYZ019-_'") for _ in range(rng.choice([1, 2, 20, 40, 70])))
                # pieces that look like the end: the mark without its beginning, line ends, dashes
                bits = [b"\r\n--" + mark[:-1], b"\r\n", b"--", b"\r\n\r\n", b"\0", bytes([255]), mark[1:], b"\r", b"-" * 30, rng.randbytes(50), rng.randbytes(rng.choice([1, 1000, 300_000]))]
                parts, want = [], []
                for k in range(rng.randrange(1, 5)):
                    data = b"".join(rng.choice(bits) for _ in range(rng.randrange(0, 12))).replace(b"--" + mark, b"")
                    while b"--" + mark in data:
                        data = data.replace(b"--" + mark, b"")
                    if len(mark) == 1:
                        data = data.replace(b"-", b"+")
                    name = rng.choice(["a", "b", "photo"])
                    parts.append((name, f"f{k}.bin", "application/x-test", data))
                    want.append([name, f"f{k}.bin", "application/x-test", len(data), hashlib.sha256(data).hexdigest(), on_disk and len(data) > 262144])
                parts.append(("words", None, None, "привет\r\n--".encode() if len(mark) > 1 else b"x"))
                status, said = self.send("/all", self.form(parts, mark), mark)
                self.assertEqual(status, 200, (said, mark))
                said = json.loads(said)
                self.assertEqual(sorted(said["files"]), sorted(want))
                self.assertEqual(said["fields"], {"words": ["привет\r\n--" if len(mark) > 1 else "x"]})
            self.assertEqual(self.left(), [])

    def test_wrong_forms(self):
        for on_disk in (False, True):
            self.site(on_disk)
            good = self.form([("photo", "a.png", "image/png", b"x" * 400_000)], b"mark")
            for body in (good[:-6], good[:-10], b"--mark--\r\n", b"", b"nothing", good.replace(b"\r\n\r\n", b"\r\n", 1), good.replace(b"form-data", b"attachment"), b"--mark\r\n" + b"A: b\r\n" * 5000 + good[8:], good.replace(b'name="photo"', b'name=""')):
                status = self.send("/leave", body, b"mark")[0]
                self.assertIn(status, (200, 400) if body in (b"", b"--mark--\r\n") else (400,), body[:80])
            self.assertIn(self.send("/leave", self.form([("photo", "a.png", "image/png", b"x" * 6_000_001)], b"mark"), b"mark")[0], (400, 413))
            self.assertEqual(self.left(), [])

    def test_the_letters_of_the_boundary_inside_of_a_file(self):
        """RFC 2046, 5.1.1: a delimiter stands at the beginning of the body or behind CRLF; anywhere else these bytes are a part of the file"""
        mark = b"----here"
        for data in (b"a--" + mark + b"b", b" --" + mark + b"--", b"\n--" + mark, b"\r--" + mark + b"\r\n", b"x\r\n\n--" + mark + b"\r\n\r\n", b"-" * 40 + mark, b"x--" + mark + b"--" + mark, b"\0" * 300_000 + b"--" + mark + b"\r\nz", b"\r\n", b""):
            for on_disk in (False, True):
                with self.subTest(data[-40:], on_disk=on_disk):
                    if self.__dict__.get("shape") != on_disk:
                        self.site(on_disk)
                        self.shape = on_disk
                    for before, after in ((b"", b""), (b"a preamble --" + mark + b"\r\n", b"an epilogue\r\n--" + mark + b"\r\nx"), (b"\r\n", b"")):
                        status, said = self.send("/all", before + self.form([("photo", "a.bin", "application/x-test", data), ("words", None, None, b"w--" + mark)], mark) + after, mark)
                        self.assertEqual(status, 200)
                        self.assertEqual(json.loads(said), {"files": [["photo", "a.bin", "application/x-test", len(data), hashlib.sha256(data).hexdigest(), on_disk and len(data) > 262144]], "fields": {"words": ["w--" + mark.decode()]}})
        # what no line begins with is no form
        for body in (b"x--" + mark + b"\r\nContent-Disposition: form-data; name=\"a\"\r\n\r\nv\r\n--" + mark[:-1], b" " + self.form([("photo", "a", "b/c", b"x")], mark).replace(b"\r\n--", b" --"), b"--" + mark + b"z" + self.form([("photo", "a", "b/c", b"x")], mark)):
            self.assertEqual(self.send("/leave", body, mark)[0], 400, body[:60])

    def test_taken_or_deleted(self):
        data = os.urandom(3_000_000)
        for on_disk in (False, True):
            self.site(on_disk)
            body = self.form([("photo", "a.png", "image/png", data)], b"mark")
            status, said = self.send("/save", body, b"mark")
            said = json.loads(said)
            self.assertEqual((status, said["size"], said["again"]), (200, len(data), False))
            kept = self.work / "kept" / said["name"]
            self.assertEqual((kept.read_bytes(), oct(kept.stat().st_mode & 0o777)), (data, "0o600"))
            self.assertEqual(self.send("/leave", body, b"mark")[0], 200)
            self.assertEqual(self.send("/fall", body, b"mark")[0], 500)
            self.assertEqual(self.send("/nowhere", body, b"mark")[0], 404)
            self.assertEqual(self.send("/text", self.form([("photo", "a.png", "text/plain", "слово ".encode() * 60_000)], b"mark"), b"mark"), (200, "слово слово слово сл".encode()))
            self.assertEqual(self.left(), [])
            # two requests in one go: what follows the body is the next request
            with socket.create_connection(("127.0.0.1", self.port)) as s:
                head = f"POST /leave HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Type: multipart/form-data; boundary=mark\r\nContent-Length: {len(body)}\r\n\r\n".encode()
                s.sendall(head + body + f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n".encode())
                got = b""
                while piece := s.recv(65536):
                    got += piece
            self.assertEqual((got.count(b"HTTP/1.1 200"), got[-4:]), (2, b"here"))

    def test_a_map_that_a_visitor_wrote_names_no_file(self):
        """a handler that takes the body for the files: {"path": ...} from JSON must not read or move a file of the server"""
        self.site(True)
        (self.work / "secret.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR\0\0\0\x05\0\0\0\x05\x08\2\0\0\0")
        secret = str(self.work / "secret.png")
        for given in ({"path": secret, "data": None}, {"path": secret}, {"data": secret}, {"path": secret + "/../secret.png", "data": None}, {"path": "secret.png", "data": None}):
            for place in ("/json", "/json/text", "/json/picture"):
                c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
                c.request("POST", place, json.dumps({"photo": {"filename": "a.png", "size": 33, **given}}), {"Content-Type": "application/json"})
                self.assertEqual(c.getresponse().status, 500, (place, given))
                c.close()
        self.assertEqual((Path(secret).exists(), list((self.work / "kept").iterdir())), (True, []))

    def test_what_a_killed_program_left(self):
        work = Path(tempfile.mkdtemp(dir=self.dir))
        names = ["yumiscript-upload-" + "a" * 32, "yumiscript-upload-" + "b" * 32, "yumiscript-upload-notes", "other"]
        for name in names:
            (work / name).write_text("x")
        for name in names[:1] + names[2:]:
            os.utime(work / name, (1, 1))
        p = subprocess.Popen([self.dir / "site"], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, "ON_DISK": "1", "TMPDIR": str(work), "YUMI_HELPER_DIR": str(appsupport.helper_dir())})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        p.stdout.readline()
        self.assertEqual([(work / name).exists() for name in names], [False, True, True, True])

    @unittest.skipUnless(os.geteuid() == 0 and shutil.which("unshare"), "needs root for a small disk of its own")
    def test_half_a_file_does_not_stay_on_a_full_disk(self):
        """the folder of the site is another disk than the temporary one, and it is full: a mount that only the program sees"""
        work = Path(tempfile.mkdtemp(dir=self.dir))
        (work / "kept").mkdir()
        (work / "tmp").mkdir()
        p = subprocess.Popen(["unshare", "-m", "sh", "-c", 'mount -t tmpfs -o size=2m none kept && exec "$0"', self.dir / "site"], cwd=work, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                             env={**os.environ, "ON_DISK": "1", "TMPDIR": str(work / "tmp"), "YUMI_HELPER_DIR": str(appsupport.helper_dir())})
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.port = int(re.search(r":(\d+)\s*$", p.stdout.readline())[1])
        send = lambda n: self.send("/save", self.form([("photo", "a.png", "image/png", os.urandom(n))], b"mark"), b"mark")[0]
        self.assertEqual([send(1_000_000), send(3_000_000), send(3_000_000), send(900_000)], [200, 500, 500, 200])
        kept = Path(f"/proc/{p.pid}/root{work}/kept")
        self.assertEqual(sorted(f.stat().st_size for f in kept.iterdir()), [900_000, 1_000_000])
        self.assertEqual(list((work / "tmp").iterdir()), [])

    def test_a_picture_from_the_disk(self):
        def chunk(kind, data):
            return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
        rows = b"".join(b"\0" + os.urandom(1200) for _ in range(300))
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\0\0\1\x90\0\0\1\x2c\x08\2\0\0\0") + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
        for on_disk in (False, True):
            self.site(on_disk)
            status, said = self.send("/picture", self.form([("photo", "a.png", "image/png", png)], b"mark"), b"mark")
            self.assertEqual((status, json.loads(said)), (200, {"width": 400, "height": 300, "format": "png"}))
            self.assertEqual(self.left(), [])

    def test_what_somebody_with_a_session_gets_is_kept_by_no_cache_on_the_way(self):
        """SEC-45: a file behind a login came with Cache-Control: public, so a cache before the site could give it to everybody"""
        self.site(False)
        (self.work / "kept" / "a.png").write_bytes(b"x")

        def cache(cookie):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
            c.request("GET", "/kept/a.png", headers={"Cookie": cookie} if cookie else {})
            r = c.getresponse()
            r.read()
            c.close()
            return r.status, r.headers["Cache-Control"]
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET", "/enter")
        r = c.getresponse()
        r.read()
        cookie = r.headers["Set-Cookie"].split(";")[0]
        c.close()
        self.assertEqual([cache(""), cache(cookie)], [(200, "public, max-age=600"), (200, "private, max-age=600")])

    def test_pictures_that_are_small_files_and_huge_pictures(self):
        """SEC-47: 144 KB are 49 million pixels and 400 MB of memory; requests that open pictures in processes had no limit together"""
        def bomb(side):
            row, pack = b"\0" * (side * 3 + 1), zlib.compressobj(9)
            data = b"".join(pack.compress(row) for _ in range(side)) + pack.flush()
            chunk = lambda kind, data: len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", side.to_bytes(4, "big") * 2 + b"\x08\2\0\0\0") + chunk(b"IDAT", data) + chunk(b"IEND", b"")
        self.site(False)
        self.assertEqual(self.send("/small", self.form([("photo", "a.png", "image/png", bomb(5100))], b"mark"), b"mark"), (400, b"more than most = 25 million"))
        body, got, most = self.form([("photo", "a.png", "image/png", bomb(3000))], b"mark"), [], 0
        jobs = [threading.Thread(target=lambda: got.append(self.send("/small", body, b"mark"))) for _ in range(12)]
        for job in jobs:
            job.start()
        children = Path(f"/proc/{self.process.pid}/task/{self.process.pid}/children")
        while any(job.is_alive() for job in jobs):
            most = max(most, len(children.read_text().split()))
            time.sleep(0.005)
        self.assertEqual(got, [(200, b"100")] * 12)
        self.assertIn(most, (1, 2), "pictures that are open at the same time")

    def test_many_large_ones_at_once(self):
        body = self.form([("photo", "a.png", "image/png", os.urandom(5_000_000))], b"mark")
        for on_disk, most in ((False, 260), (True, 110)):
            self.site(on_disk)
            wrong = []

            def visitor():
                for _ in range(4):
                    if self.send("/leave", body, b"mark")[0] != 200:
                        wrong.append(1)
            jobs = [threading.Thread(target=visitor) for _ in range(8)]
            for job in jobs:
                job.start()
            for job in jobs:
                job.join()
            self.assertEqual(wrong, [])
            peak = int(re.search(r"VmHWM:\s+(\d+)", Path(f"/proc/{self.process.pid}/status").read_text())[1]) // 1024
            self.assertLess(peak, most, "MB, eight visitors with 5 MB each")
            self.assertEqual(self.left(), [])


if __name__ == "__main__":
    unittest.main()

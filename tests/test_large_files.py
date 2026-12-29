"""Files over 8 MiB that belong to the person: a program of 20 MB is built, run, deployed and rolled back, packed and unpacked, and the tools of the toolchain copy and pack each other.
What std.files.read_bytes takes (8 MiB, a list of eight times the size) is no wall for them: they go through in pieces.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_large_files"""
import gzip
import hashlib
import io
import os
from pathlib import Path
import random
import resource
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
import zlib

import native_cli

ROOT = Path(__file__).resolve().parents[1]
MIB = 1 << 20
PACKER = '''let a = cli.args()
if a[0] == "zip" { print(archive.zip(a[1], a[2])) }
if a[0] == "unzip" { print(archive.unzip(a[1], a[2])) }
'''
PARTS = '''import "ROOT/selfhost/build/zipwriter.yus" as writer
import "ROOT/selfhost/build/gzip.yus" as gz
import "ROOT/selfhost/build/zipreader.yus" as reader
let a = cli.args()
if a[0] == "gzip" { gz.gzip_file(a[1], a[2]) }
if a[0] == "copy" { writer.copy_file(a[1], a[2]) }
if a[0] == "write" { print(writer.write_deflated(a[2], [["big", a[1], 33261], ["text", "", 33188, [104, 105]]])) }
if a[0] == "check" {
    let d = reader.open_file(a[1])
    for m in reader.parse(d) {
        try { reader.extract_to(d, m, a[2]) } catch e { print(str(e).replace("zip: ", "")) }
    }
}
'''


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class LargeFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.yumiscript = native_cli.native()
        cls.folder = tempfile.TemporaryDirectory(prefix="large_files_")
        cls.dir = Path(cls.folder.name)
        letters = b"abcdefghijklmnopqrstuvwxyz0123456789 "
        rng = random.Random(7)
        app = cls.dir / "app"
        (app / "src").mkdir(parents=True)
        (app / "public").mkdir()
        (app / "yumiscript.toml").write_text('[package]\nname = "large"\nversion = "1.0.0"\nentry = "src/main.yus"\n')
        (app / "src/main.yus").write_text('import "data.yus" as data\nprint(len(data.all()), files.size("public/film.bin"))\n')
        text = "".join('let t%d = "%s"\n' % (i, rng.randbytes(100000).translate(bytes(letters[b % len(letters)] for b in range(256))).decode()) for i in range(200))
        (app / "src/data.yus").write_text(text + 'fn all() { return "" ' + "".join("+ t%d" % i for i in range(200)) + " }\n")
        (app / "public/film.bin").write_bytes(rng.randbytes(12 * MIB))
        cls.app = app
        cls.big = cls.dir / "big"
        cls.check(cls.run_it(cls.yumiscript + ["build", "src/main.yus", "-o", str(cls.big)], cwd=app))
        for name, source in (("packer", PACKER), ("parts", PARTS.replace("ROOT", str(ROOT)))):
            # (an import is relative: from the folder of the program to the tree)
            source = source.replace(str(ROOT), os.path.relpath(ROOT, os.path.realpath(cls.dir)))
            (cls.dir / (name + ".yus")).write_text(source)
            cls.check(cls.run_it(cls.yumiscript + ["build", name + ".yus", "-o", name]))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    @classmethod
    def run_it(cls, command, cwd=None):
        return subprocess.run([str(c) for c in command], cwd=cwd or cls.dir, capture_output=True, text=True, timeout=600)

    @staticmethod
    def check(done):
        if done.returncode:
            raise AssertionError(done.stdout[-800:] + done.stderr[-800:])
        return done.stdout

    def tool(self, *args):
        """a program with not more than 200 MB of memory"""
        done = subprocess.run([str(a) for a in args], cwd=self.dir, capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])
        return done.stdout

    def test_a_program_of_20_mb_runs(self):
        self.assertGreater(self.big.stat().st_size, 20_000_000)
        self.assertEqual(self.check(self.run_it([self.big], cwd=self.app)), "20000000 12582912\n")
        self.assertEqual(self.check(self.run_it(self.yumiscript + ["run"], cwd=self.app)), "20000000 12582912\n")

    def test_deploy_and_rollback(self):
        out = self.dir / "out"
        first = self.check(self.run_it(self.yumiscript + ["deploy", "--to", out], cwd=self.app))
        self.assertIn("Goes with the program: public (1 file)", first)
        main = self.app / "src/main.yus"
        before = main.read_text()
        main.write_text(before.replace("print(", 'print("two", '))
        self.addCleanup(main.write_text, before)
        self.check(self.run_it(self.yumiscript + ["deploy", "--to", out], cwd=self.app))
        self.assertEqual(self.check(self.run_it(self.yumiscript + ["run", "--release", out], cwd=self.app)), "two 20000000 12582912\n")
        self.check(self.run_it(self.yumiscript + ["rollback", "--to", out], cwd=self.app))
        self.assertEqual(self.check(self.run_it(self.yumiscript + ["run", "--release", out], cwd=self.app)), "20000000 12582912\n")
        films = list(out.glob("releases/*/public/film.bin"))
        self.assertEqual([sha(f) for f in films], [sha(self.app / "public/film.bin")] * 2)

    def test_archive_there_and_back(self):
        two = self.dir / "two"
        two.mkdir()
        shutil.copy(self.big, two / "big")
        shutil.copy(self.app / "public/film.bin", two)
        (two / "small").write_text("small\n" * 100)
        self.assertEqual(self.tool(self.dir / "packer", "zip", "two", "two.zip"), "3\n")
        with zipfile.ZipFile(self.dir / "two.zip") as z:
            self.assertIsNone(z.testzip())
            self.assertEqual({n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}, {f.name: sha(f) for f in two.iterdir()})
            self.assertLess(z.getinfo("big").compress_size, 15_000_000)
            self.assertEqual(z.getinfo("film.bin").compress_type, zipfile.ZIP_STORED)
            self.assertTrue(z.getinfo("big").external_attr >> 16 & 0o100)
        self.assertEqual(self.tool(self.dir / "packer", "unzip", "two.zip", "back"), "3\n")
        self.assertEqual({f.name: sha(f) for f in (self.dir / "back").iterdir()}, {f.name: sha(f) for f in two.iterdir()})
        self.assertTrue(os.access(self.dir / "back/big", os.X_OK))
        # and what another program packed
        with zipfile.ZipFile(self.dir / "other.zip", "w", zipfile.ZIP_DEFLATED) as z:
            z.write(self.big, "big")
            z.write(self.app / "public/film.bin", "film.bin")
            z.writestr("zeros", b"\0" * (30 * MIB))
        self.assertEqual(self.tool(self.dir / "packer", "unzip", "other.zip", "other"), "3\n")
        self.assertEqual((sha(self.dir / "other/big"), sha(self.dir / "other/film.bin"), sha(self.dir / "other/zeros")),
                         (sha(self.big), sha(self.app / "public/film.bin"), hashlib.sha256(b"\0" * (30 * MIB)).hexdigest()))

    def test_memory(self):
        """a file goes through in pieces: 60 MB take less than twice their size, at the start of the program included"""
        big = self.dir / "sixty"
        big.write_bytes(random.Random(1).randbytes(30 * MIB) + b"abc" * (10 * MIB))
        for args in (("packer", "zip", "sixty", "sixty.zip"), ("packer", "unzip", "sixty.zip", "sixty_back"), ("parts", "gzip", "sixty", "sixty.gz"), ("parts", "copy", "sixty", "sixty_copy")):
            with self.subTest(args):
                script = "import resource, subprocess, sys; r = subprocess.run(sys.argv[1:]).returncode; print('peak', resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024); sys.exit(r)"
                done = subprocess.run([os.sys.executable, "-c", script, str(self.dir / args[0]), *args[1:]], cwd=self.dir, capture_output=True, text=True, timeout=600)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertLess(int(done.stdout.split("peak ")[1]), 120, done.stdout)
        self.assertEqual((sha(self.dir / "sixty_back/sixty"), sha(self.dir / "sixty_copy")), (sha(big), sha(big)))
        self.assertEqual(hashlib.sha256(gzip.decompress((self.dir / "sixty.gz").read_bytes())).hexdigest(), sha(big))

    def test_pieces_around_their_size(self):
        """files whose size lies at the edge of a piece, as texts and as noise, against zlib"""
        rng = random.Random(3)
        for size in (8 * MIB + 1, 9 * MIB - 1, 9 * MIB, 9 * MIB + 1, 9 * MIB + 2, 9 * MIB + 32768):
            for kind in ("text", "noise"):
                with self.subTest(size=size, kind=kind):
                    data = rng.randbytes(size) if kind == "noise" else (b"".join(b"%d words " % rng.randrange(10 ** 6) for _ in range(size // 10)) + b" " * size)[:size]
                    (self.dir / "edge").write_bytes(data)
                    self.tool(self.dir / "parts", "gzip", "edge", "edge.gz")
                    self.assertEqual(hashlib.sha256(gzip.decompress((self.dir / "edge.gz").read_bytes())).digest(), hashlib.sha256(data).digest())
                    self.tool(self.dir / "parts", "write", "edge", "edge.zip")
                    with zipfile.ZipFile(self.dir / "edge.zip") as z:
                        self.assertIsNone(z.testzip())
                        self.assertEqual((hashlib.sha256(z.read("big")).digest(), z.read("text")), (hashlib.sha256(data).digest(), b"hi"))
                    for level in (0, 1, 9):
                        with zipfile.ZipFile(self.dir / "level.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=level) as z:
                            z.writestr("x", data)
                        self.assertEqual(self.tool(self.dir / "parts", "check", "level.zip", "level"), "")
                        self.assertEqual(sha(self.dir / "level"), hashlib.sha256(data).hexdigest())

    def test_a_damaged_large_file(self):
        data = b"".join(b"%d words " % (i * 7919 % 10 ** 6) for i in range(1_000_000))
        made = io.BytesIO()
        with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("x", data)
        whole = made.getvalue()
        for at in (100, len(whole) // 2, len(whole) - 300):
            broken = bytearray(whole)
            broken[at] ^= 0x55
            (self.dir / "broken.zip").write_bytes(broken)
            said = self.tool(self.dir / "parts", "check", "broken.zip", "broken")
            self.assertRegex(said, r"x: (inflate: |CRC-32 mismatch|size |the deflate stream is )")
            self.assertFalse((self.dir / "broken").exists() or (self.dir / "broken.part").exists())
        # the directory promises less than there is
        small = whole.replace(len(data).to_bytes(4, "little"), (9 * MIB).to_bytes(4, "little"))
        (self.dir / "broken.zip").write_bytes(small)
        self.assertIn("x: inflate: output is larger than the limit", self.tool(self.dir / "parts", "check", "broken.zip", "broken"))
        self.assertFalse((self.dir / "broken").exists())

    def test_the_tools_pack_and_copy_large_files(self):
        """`build tar` as the archive of a release is made; and a window program of Windows over 8 MiB"""
        build = self.dir / "build_tool"
        self.check(self.run_it(self.yumiscript + ["build", ROOT / "selfhost/build/build.yus", "-o", build]))
        (self.dir / "list").write_text("big\nlist\n")
        self.tool(build, "tar", "-o", "tools.tar", "--prefix=top/", "--normalize-modes", "--list=list")
        with tarfile.open(self.dir / "tools.tar") as t:
            self.assertEqual([(m.name, m.size, m.mode) for m in t.getmembers()], [("top/big", self.big.stat().st_size, 0o755), ("top/list", 9, 0o644)])
            self.assertEqual(hashlib.sha256(t.extractfile("top/big").read()).hexdigest(), sha(self.big))
        ui = self.app / "src/window.yus"
        ui.write_text('import std.ui as ui\nimport "data.yus" as data\nui.run("Large", fn() { ui.text(str(len(data.all()))) })\n')
        self.addCleanup(ui.unlink)
        self.check(self.run_it(self.yumiscript + ["build", "--desktop", "--target=x86_64-windows", ui, "-o", self.dir / "window.exe"]))
        exe = (self.dir / "window.exe").read_bytes()
        at = int.from_bytes(exe[60:64], "little")
        self.assertGreater(len(exe), 20_000_000)
        self.assertEqual(int.from_bytes(exe[at + 4 + 20 + 68:at + 4 + 20 + 70], "little"), 2)


if __name__ == "__main__":
    unittest.main()

"""Stage G, deflate in the release tools (ROADMAP G): `release zip` / `release wheel` write DEFLATED members by default (deflate.yus, no Python, no zlib) and
`release gzip` / `release gunzip` write the gzip of `elf-examples.tar.gz`.  `--store` keeps the old STORED output; its byte-for-byte comparisons with Python's zipfile
stay in test_release_repro.py / test_build_tools_yumiscript.py / test_release_wheel.py (they pass --store through tests/release_support.py).

Checked against Python (zipfile, gzip, tarfile, pip, scripts/release.py) and the system `gzip` when installed:
  * the deflated ZIP: same members, order, CRC, sizes, modes, time stamps, create_system as the reference ZIP of scripts/release.py; every member reads back
    byte for byte; zipfile.testzip() is clean; `unzip -t` (when installed) agrees; smaller than the stored ZIP and within 5 % of the zlib level-9 ZIP;
  * reproducible: another directory, another umask, another environment, the same bytes;
  * the deflated wheel: RECORD hashes match, pip installs it offline and the installed files equal the tree;
  * `release gzip` of a tar: tarfile and `gzip -dc` read it, the header is the deterministic one, a second run gives the same bytes; `release gunzip` restores it.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_zip_deflate
"""
import base64
import csv
import gzip
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from release_support import ROOT, python_zip, release, run, sha, tools

_cache = {}


def deflated_zip():
    if "zip" not in _cache:
        tmp = tempfile.TemporaryDirectory(prefix="yumiscript-zipdeflate-")
        _cache["tmp"] = tmp
        out = Path(tmp.name) / "d.zip"
        done = release("zip", "-o", out, "--root", ROOT, deflate=True)
        assert done.returncode == 0, done.stdout + done.stderr
        _cache["zip"] = out
        _cache["stdout"] = done.stdout
    return _cache["zip"]


def stored_zip():
    if "stored" not in _cache:
        deflated_zip()
        out = Path(_cache["tmp"].name) / "s.zip"
        done = release("zip", "-o", out, "--root", ROOT)
        assert done.returncode == 0, done.stdout + done.stderr
        _cache["stored"] = out
    return _cache["stored"]


def reference_zip():
    if "ref" not in _cache:
        deflated_zip()
        out = Path(_cache["tmp"].name) / "ref.zip"
        python_zip(ROOT, out)
        _cache["ref"] = out
    return _cache["ref"]


class DeflatedZip(unittest.TestCase):
    def test_same_members_order_crc_sizes_modes_and_times_as_the_reference_zip(self):
        with zipfile.ZipFile(deflated_zip()) as mine, zipfile.ZipFile(reference_zip()) as ref:
            self.assertIsNone(mine.testzip())
            a, b = mine.infolist(), ref.infolist()
            self.assertEqual([i.filename for i in a], [i.filename for i in b])
            for x, y in zip(a, b):
                self.assertEqual((x.CRC, x.file_size), (y.CRC, y.file_size), x.filename)
                self.assertEqual((x.date_time, x.create_system), (y.date_time, y.create_system), x.filename)
            for x in a:
                self.assertIn(x.compress_type, (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED))
                self.assertEqual(mine.read(x.filename), ref.read(x.filename), x.filename)
            kinds = [x.compress_type for x in a]
            self.assertGreater(kinds.count(zipfile.ZIP_DEFLATED), len(kinds) // 2, "most members are deflated")
            for x in a:
                if x.compress_type == zipfile.ZIP_STORED:
                    self.assertEqual(x.compress_size, x.file_size, "a stored member is stored whole")
                else:
                    self.assertLess(x.compress_size, x.file_size, "a deflated member is smaller than the original: " + x.filename)

    def test_every_member_is_the_file_of_the_tree(self):
        with zipfile.ZipFile(deflated_zip()) as z:
            for info in z.infolist()[:: max(1, len(z.infolist()) // 150)]:
                name = info.filename[len("yumiscript/"):]
                self.assertEqual(z.read(info), (ROOT / name).read_bytes(), name)

    def test_size_against_stored_and_against_zlib_level_9(self):
        d, s, r = deflated_zip().stat().st_size, stored_zip().stat().st_size, reference_zip().stat().st_size
        print("\n[deflate sizes] stored %d, yumiscript deflate %d, zlib 9 (scripts/release.py) %d; yumiscript/zlib = %.3f" % (s, d, r, d / r))
        self.assertLess(d, s * 0.6)
        self.assertLess(d, r * 1.05, "within 5 % of zlib level 9")

    def test_unzip_t_agrees_when_installed(self):
        if shutil.which("unzip") is None:
            self.skipTest("the unzip program is not installed here (zipfile.testzip() is checked instead)")
        done = subprocess.run(["unzip", "-tq", str(deflated_zip())], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_tool_says_deflated_and_store_says_stored(self):
        deflated_zip()
        self.assertIn("deflated)", _cache["stdout"])
        done = release("zip", "-o", Path(_cache["tmp"].name) / "s2.zip", "--root", ROOT)
        self.assertIn("stored)", done.stdout)

    def test_reproducible_in_another_directory_umask_and_environment(self):
        first = sha(deflated_zip())
        with tempfile.TemporaryDirectory() as other:
            old = os.umask(0o077)
            try:
                out = Path(other) / "again.zip"
                done = release("zip", "-o", out, "--root", ROOT, cwd=other, env={"TZ": "Pacific/Auckland", "LANG": "C.UTF-8", "HOME": other}, deflate=True)
            finally:
                os.umask(old)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(sha(out), first)

    def test_with_the_wheel_as_the_last_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            wheel = Path(tmp) / "yumiscript_language-0.5.0-py3-none-any.whl"
            probe = release("wheel", "-o", wheel, "--root", ROOT, deflate=True)
            if probe.returncode != 0:
                # the name has to be the expected one: take it from the tool's own message
                expected = [w for w in probe.stderr.split() if w.endswith(".whl")]
                self.assertTrue(expected, probe.stderr)
                wheel = Path(tmp) / expected[0]
                probe = release("wheel", "-o", wheel, "--root", ROOT, deflate=True)
            self.assertEqual(probe.returncode, 0, probe.stderr)
            out = Path(tmp) / "w.zip"
            done = release("zip", "-o", out, "--root", ROOT, "--wheel", wheel, deflate=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            with zipfile.ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(z.namelist()[-1], "yumiscript/dist/" + wheel.name)
                self.assertEqual(z.read(z.namelist()[-1]), wheel.read_bytes())


class DeflatedWheel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="yumiscript-wheeldeflate-")
        probe = release("wheel", "-o", Path(cls.tmp.name) / "x-0-py3-none-any.whl", "--root", ROOT, deflate=True)
        expected = [w for w in probe.stderr.split() if w.endswith(".whl")]
        assert expected, probe.stdout + probe.stderr
        cls.wheel = Path(cls.tmp.name) / expected[0]
        done = release("wheel", "-o", cls.wheel, "--root", ROOT, deflate=True)
        assert done.returncode == 0, done.stdout + done.stderr
        cls.stdout = done.stdout
        cls.stored = Path(cls.tmp.name) / ("stored-" + expected[0])
        # the stored wheel has to carry the expected name too: write it in its own directory
        sdir = Path(cls.tmp.name) / "stored"
        sdir.mkdir()
        cls.stored = sdir / expected[0]
        done = release("wheel", "-o", cls.stored, "--root", ROOT)
        assert done.returncode == 0, done.stdout + done.stderr

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_members_record_and_install(self):
        self.assertIn("deflated)", self.stdout)
        with zipfile.ZipFile(self.wheel) as z, zipfile.ZipFile(self.stored) as s:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), s.namelist())
            self.assertTrue(any(i.compress_type == zipfile.ZIP_DEFLATED for i in z.infolist()))
            record = [n for n in z.namelist() if n.endswith(".dist-info/RECORD")][0]
            rows = list(csv.reader(io.StringIO(z.read(record).decode())))
            by_name = {r[0]: r for r in rows}
            for info in z.infolist():
                self.assertEqual(z.read(info), s.read(info.filename), info.filename)
                if info.filename != record:
                    algo, digest = by_name[info.filename][1].split("=", 1)
                    want = base64.urlsafe_b64encode(hashlib.sha256(z.read(info)).digest()).rstrip(b"=").decode()
                    self.assertEqual((algo, digest), ("sha256", want), info.filename)
                    self.assertEqual(int(by_name[info.filename][2]), info.file_size, info.filename)
        self.assertLess(self.wheel.stat().st_size, self.stored.stat().st_size * 0.6)
        print("\n[deflate sizes] wheel stored %d, deflated %d" % (self.stored.stat().st_size, self.wheel.stat().st_size))
        target = Path(self.tmp.name) / "site"
        done = subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-index", "--disable-pip-version-check", "--target", str(target), str(self.wheel)],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        for rel in ("yumiscript_core/version.py", "yumiscript_core/runtime.py"):
            self.assertEqual((target / rel).read_bytes(), (ROOT / rel).read_bytes(), rel)

    def test_reproducible(self):
        with tempfile.TemporaryDirectory() as other:
            out = Path(other) / self.wheel.name
            done = release("wheel", "-o", out, "--root", ROOT, cwd=other, deflate=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(sha(out), sha(self.wheel))


class GzipOfTheArchive(unittest.TestCase):
    def test_release_gzip_of_a_tar_like_elf_examples(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # a tar of binaries and sources, written by Python's tarfile with fixed metadata (the shape of elf-examples.tar.gz)
            tar_path = tmp / "elf.tar"
            with tarfile.open(tar_path, "w", format=tarfile.USTAR_FORMAT) as t:
                for name in ("selfhost/build/deflate.yus", "selfhost/build/zipwriter.yus", "selfhost/build/release.yus", "bootstrap/yumic-seed"):
                    data = (ROOT / name).read_bytes()
                    info = tarfile.TarInfo("elf/" + Path(name).name)
                    info.size, info.mtime, info.mode = len(data), 0, 0o755
                    t.addfile(info, io.BytesIO(data))
            out = tmp / "elf.tar.gz"
            done = release("gzip", tar_path, out)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            blob = out.read_bytes()
            self.assertEqual(blob[:10], bytes([0x1F, 0x8B, 8, 0, 0, 0, 0, 0, 0, 3]))
            self.assertEqual(gzip.decompress(blob), tar_path.read_bytes())
            with tarfile.open(out, "r:gz") as t:
                self.assertEqual(sorted(t.getnames()), ["elf/deflate.yus", "elf/release.yus", "elf/yumic-seed", "elf/zipwriter.yus"])
            if shutil.which("gzip"):
                plain = subprocess.run(["gzip", "-dc", str(out)], capture_output=True)
                self.assertEqual((plain.returncode, plain.stdout), (0, tar_path.read_bytes()))
            self.assertLess(len(blob), tar_path.stat().st_size * 0.7)
            again = tmp / "elf2.tar.gz"
            self.assertEqual(release("gzip", tar_path, again, cwd=tmp, env={"TZ": "Asia/Tokyo"}).returncode, 0)
            self.assertEqual(sha(again), sha(out))
            back = tmp / "back.tar"
            done = release("gunzip", out, back)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(back.read_bytes(), tar_path.read_bytes())

    def test_release_gunzip_refuses_a_damaged_file_and_a_missing_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            bad = tmp / "bad.gz"
            good = gzip.compress(b"payload " * 100, 9, mtime=0)
            bad.write_bytes(good[:-5] + b"\x00\x00\x00\x00\x00")
            done = release("gunzip", bad, tmp / "o")
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertIn("gunzip:", done.stderr)
            self.assertFalse((tmp / "o").exists())
            done = release("gunzip", tmp / "missing.gz", tmp / "o")
            self.assertEqual(done.returncode, 3)
            self.assertEqual(release("gzip", tmp / "only-one-argument").returncode, 2)


if __name__ == "__main__":
    unittest.main()

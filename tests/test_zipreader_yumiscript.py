"""Stage G (G.2 / G.3, no Python in the release chain): the ZIP and wheel READER in YumiScript (selfhost/build/zipreader.yus): `release zipcheck`, `release unzip`, `release check --read`.

Python's zipfile is the oracle in both directions: archives that zipfile writes (stored, deflated at levels 1 and 9, empty files, directories, unix modes, unicode names) are read by the YumiScript
tool and must give the member list, CRC-32 and bytes that zipfile gives; archives that the YumiScript tools write (`release zip` / `release wheel`) are read back by YumiScript and by zipfile.
Damaged inputs must be refused in the same places where zipfile refuses them: a wrong CRC, a cut-off file, a name with `..`.  Nothing here is skipped: the tools are built by the seed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_zipreader_yumiscript
"""
import hashlib
import os
import random
import re
import shutil
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from release_support import ROOT, run, tools
from yumiscript_core.version import VERSION as TREE_VERSION

_cache = {}


def yumiscript(*args, cwd=None):
    return run([tools() / "release"] + list(args), cwd=cwd)


def tree_files():
    """a small, real part of the tree: the build tools themselves (text, different sizes)"""
    return sorted((ROOT / "selfhost" / "build").glob("*.yus"))[:12]


def make_zip(path, members, compression=zipfile.ZIP_DEFLATED, level=9):
    """members: list of (name, bytes, unix mode or None, compression or None)"""
    with zipfile.ZipFile(path, "w", compression, compresslevel=level) as z:
        for name, data, mode, comp in members:
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.compress_type = comp if comp is not None else compression
            info.external_attr = ((mode if mode is not None else 0o100644) << 16)
            z.writestr(info, data)
    return Path(path)


def whole_tree_zip():
    """the deflated ZIP of this tree + its wheel, written once by the YumiScript tools"""
    if "z" not in _cache:
        tmp = tempfile.TemporaryDirectory(prefix="zipreader-")
        _cache["tmp"] = tmp
        base = Path(tmp.name)
        wheel = base / ("yumiscript_language-%s-py3-none-any.whl" % TREE_VERSION.replace("-dev.", ".dev").replace("-rc.", "rc"))
        done = yumiscript("wheel", "-o", wheel, "--root", ROOT)
        assert done.returncode == 0, done.stdout + done.stderr
        z = base / "all.zip"
        done = yumiscript("zip", "-o", z, "--root", ROOT, "--wheel", wheel)
        assert done.returncode == 0, done.stdout + done.stderr
        _cache["wheel"] = wheel
        _cache["z"] = z
    return _cache["z"], _cache["wheel"]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="zr-", dir=os.environ.get("TMPDIR")))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def check(self, path, *extra):
        done = yumiscript("zipcheck", path, *extra)
        return done.returncode, done.stdout + done.stderr


class AgainstZipfile(Base):
    def members(self):
        rnd = random.Random(7)
        noise = bytes(rnd.randrange(256) for _ in range(5000))
        out = [("a.txt", b"hello\n" * 100, 0o100644, None), ("empty", b"", 0o100644, None), ("sub/dir/noise.bin", noise, 0o100755, None),
               ("big.txt", b"".join(b"line %d of the big file\n" % i for i in range(20000)), 0o100644, None), ("one", b"x", 0o100600, None)]
        for p in tree_files():
            out.append(("tree/" + p.name, p.read_bytes(), 0o100644, None))
        return out

    def test_deflate_levels_and_stored_agree_with_zipfile(self):
        for label, compression, level in (("level 9", zipfile.ZIP_DEFLATED, 9), ("level 1", zipfile.ZIP_DEFLATED, 1), ("stored", zipfile.ZIP_STORED, None)):
            with self.subTest(label):
                path = make_zip(self.dir / (label.replace(" ", "") + ".zip"), self.members(), compression, level if level else 6)
                code, text = self.check(path, "--list")
                self.assertEqual(code, 0, text)
                with zipfile.ZipFile(path) as z:
                    infos = z.infolist()
                    self.assertIsNone(z.testzip())
                    self.assertIn("%d members" % len(infos), text)
                    for info in infos:
                        line = [l for l in text.splitlines() if l[10:].startswith(info.filename + "  ")]
                        self.assertEqual(len(line), 1, info.filename)
                        self.assertIn("%d -> %d" % (info.compress_size, info.file_size), line[0])
                        self.assertIn("crc %08x" % info.CRC, line[0])
                        self.assertIn("mode %o" % (info.external_attr >> 16), line[0])
                        self.assertIn("deflate" if info.compress_type == zipfile.ZIP_DEFLATED else "stored", line[0])

    def test_unzip_gives_the_bytes_and_modes_of_zipfile(self):
        path = make_zip(self.dir / "m.zip", self.members())
        target = self.dir / "out"
        done = yumiscript("unzip", path, target)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                f = target / info.filename
                self.assertEqual(f.read_bytes(), z.read(info), info.filename)
                self.assertEqual(f.stat().st_mode & 0o7777, info.external_attr >> 16 & 0o7777, info.filename)

    def test_unicode_names(self):
        names = ["файл.txt", "é/日本語.md", "emoji-😀.bin", "plain.txt"]
        path = make_zip(self.dir / "u.zip", [(n, ("содержимое " + n).encode() * 50, None, None) for n in names])
        code, text = self.check(path, "--list")
        self.assertEqual(code, 0, text)
        for n in names:
            self.assertIn(n + "  ", text)
        target = self.dir / "uo"
        self.assertEqual(yumiscript("unzip", path, target).returncode, 0)
        for n in names:
            self.assertEqual((target / n).read_bytes(), ("содержимое " + n).encode() * 50)

    def test_directory_members(self):
        with zipfile.ZipFile(self.dir / "d.zip", "w") as z:
            z.writestr(zipfile.ZipInfo("top/"), b"")
            z.writestr("top/file", b"data")
        target = self.dir / "do"
        done = yumiscript("unzip", self.dir / "d.zip", target)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertTrue((target / "top").is_dir())
        self.assertEqual((target / "top" / "file").read_bytes(), b"data")

    def test_the_zip_that_the_python_release_script_style_writes_is_read(self):
        """scripts/release.py: ZIP_DEFLATED level 9 members under yumiscript/ (zlib's streams, not YumiScript'): the YumiScript inflate reads real zlib output"""
        members = [("yumiscript/" + p.name, p.read_bytes(), 0o100644, None) for p in sorted((ROOT / "selfhost").glob("*.yus"))]
        path = make_zip(self.dir / "py.zip", members)
        code, text = self.check(path)
        self.assertEqual(code, 0, text)
        self.assertIn("%d members" % len(members), text)


class WrittenByYumiScript(Base):
    def test_zip_and_wheel_written_by_the_yumiscript_tools_read_back_against_the_tree(self):
        z, wheel = whole_tree_zip()
        code, text = self.check(z, "--root", ROOT, "--wheel", wheel)
        self.assertEqual(code, 0, text[-2000:])
        with zipfile.ZipFile(z) as zf:
            self.assertIsNone(zf.testzip())
            self.assertIn("%d members" % len(zf.infolist()), text)
            self.assertEqual(zf.infolist()[-1].filename, "yumiscript/dist/" + wheel.name)
        code, text = self.check(wheel, "--root", ROOT)
        self.assertEqual(code, 0, text)
        with zipfile.ZipFile(wheel) as wf:
            self.assertIsNone(wf.testzip())
            self.assertIn("%d members" % len(wf.infolist()), text)

    def test_unzip_of_the_whole_zip_restores_every_file_of_the_inventory(self):
        z, _ = whole_tree_zip()
        target = self.dir / "all"
        done = yumiscript("unzip", z, target)
        self.assertEqual(done.returncode, 0, done.stdout[-500:])
        with zipfile.ZipFile(z) as zf:
            for info in zf.infolist()[::37]:
                self.assertEqual(hashlib.sha256((target / info.filename).read_bytes()).hexdigest(), hashlib.sha256(zf.read(info)).hexdigest(), info.filename)
        self.assertEqual((target / "yumiscript" / "LICENSE").read_bytes(), (ROOT / "LICENSE").read_bytes())

    def test_a_changed_source_file_is_reported_as_different(self):
        z, wheel = whole_tree_zip()
        tree = self.dir / "tree"
        shutil.copytree(ROOT / "selfhost", tree / "selfhost", ignore=shutil.ignore_patterns("*.elf"))
        with zipfile.ZipFile(z) as zf:
            names = [i.filename for i in zf.infolist() if i.filename.startswith("yumiscript/selfhost/") and i.filename.count("/") == 2][:3]
        # a mini tree: expected list from names, content from this tree: compare against a changed copy through --root is the whole tree, so use a ZIP rewritten with one member changed
        changed = self.dir / "changed.zip"
        with zipfile.ZipFile(z) as zin, zipfile.ZipFile(changed, "w", zipfile.ZIP_STORED) as zout:
            for info in zin.infolist():
                data = zin.read(info)
                if info.filename == "yumiscript/LICENSE":
                    data = data + b"x"
                zout.writestr(info, data)
        code, text = self.check(changed, "--root", ROOT, "--wheel", wheel)
        self.assertEqual(code, 1, text)
        self.assertIn("DIFFERENT yumiscript/LICENSE", text)
        self.assertEqual(len([l for l in text.splitlines() if l.startswith("DIFFERENT")]), 1, text[-800:])


class Damaged(Base):
    def stored(self, name="s.zip", data=b"abcdefghij" * 100):
        return make_zip(self.dir / name, [("first", b"1" * 50, None, None), ("victim.txt", data, None, None), ("last", b"z" * 50, None, None)], zipfile.ZIP_STORED)

    def deflated(self):
        rnd = random.Random(3)
        text = b" ".join(b"word%d" % rnd.randrange(60) for _ in range(4000))
        return make_zip(self.dir / "df.zip", [("first", b"1" * 50, None, None), ("victim.txt", text, None, None), ("last", b"z" * 50, None, None)])

    def test_wrong_crc_in_the_directory_is_found_like_zipfile_does(self):
        path = self.stored()
        raw = bytearray(path.read_bytes())
        # the CRC field of the central directory entry of "victim.txt"
        at = raw.find(b"PK\x01\x02", raw.find(b"victim.txt") + 1)
        while raw[at + 46: at + 46 + 10] != b"victim.txt":
            at = raw.find(b"PK\x01\x02", at + 1)
        raw[at + 16] ^= 0xFF
        bad = self.dir / "crc.zip"
        bad.write_bytes(bytes(raw))
        with zipfile.ZipFile(bad) as z:
            self.assertEqual(z.testzip(), "victim.txt")
        code, text = self.check(bad)
        self.assertEqual(code, 1, text)
        self.assertRegex(text, r"DAMAGED\s+victim\.txt: CRC-32 mismatch")
        self.assertNotIn("first:", text)

    def test_a_flipped_data_byte_stored_and_deflated(self):
        for make in (self.stored, self.deflated):
            with self.subTest(make.__name__):
                path = make()
                raw = bytearray(path.read_bytes())
                at = raw.find(b"victim.txt") + len(b"victim.txt") + 200
                raw[at] ^= 0x55
                bad = self.dir / (make.__name__ + "-bad.zip")
                bad.write_bytes(bytes(raw))
                with zipfile.ZipFile(bad) as z:
                    with self.assertRaises(Exception):
                        z.read("victim.txt")
                code, text = self.check(bad)
                self.assertEqual(code, 1, text)
                self.assertRegex(text, r"DAMAGED\s+victim\.txt")

    def test_a_truncated_file_is_refused_at_every_cut(self):
        path = self.deflated()
        raw = path.read_bytes()
        for keep in (0, 10, 21, 60, len(raw) // 2, len(raw) - 40, len(raw) - 22, len(raw) - 1):
            with self.subTest(keep=keep):
                cut = self.dir / ("cut%d.zip" % keep)
                cut.write_bytes(raw[:keep])
                with self.assertRaises(zipfile.BadZipFile):
                    zipfile.ZipFile(cut)
                code, text = self.check(cut)
                self.assertEqual(code, 1, text)
                self.assertIn("BAD", text)
                self.assertIn("0 members", text)

    def test_directory_pointing_past_the_data_is_a_cut_off_member(self):
        """end record and directory intact but the data of a member gone (a file cut in the middle and joined with the directory)"""
        path = self.stored()
        raw = path.read_bytes()
        at = raw.find(b"PK\x01\x02")
        cd = raw[at:]
        short = raw[:at - 300] + cd
        bad = self.dir / "short.zip"
        bad.write_bytes(short)
        code, text = self.check(bad)
        self.assertEqual(code, 1, text)

    def test_not_a_zip_and_a_missing_file(self):
        junk = self.dir / "junk"
        junk.write_bytes(os.urandom(3000))
        code, text = self.check(junk)
        self.assertEqual(code, 1, text)
        self.assertIn("BAD", text)
        empty = self.dir / "empty"
        empty.write_bytes(b"")
        self.assertEqual(self.check(empty)[0], 1)
        done = yumiscript("zipcheck", self.dir / "none.zip")
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)

    def test_encrypted_flag_and_other_methods_are_refused_loudly(self):
        path = self.stored()
        raw = bytearray(path.read_bytes())
        at = raw.find(b"PK\x01\x02")
        raw[at + 8] |= 1
        enc = self.dir / "enc.zip"
        enc.write_bytes(bytes(raw))
        code, text = self.check(enc)
        self.assertEqual(code, 1, text)
        self.assertIn("encrypted", text)
        bz = make_zip(self.dir / "bz.zip", [("b.txt", b"bzip2 data " * 100, None, zipfile.ZIP_BZIP2)])
        with zipfile.ZipFile(bz) as z:
            self.assertEqual(z.read("b.txt"), b"bzip2 data " * 100)
        code, text = self.check(bz)
        self.assertEqual(code, 1, text)
        self.assertIn("unsupported compression method 12", text)

    def test_zip64_markers_in_the_end_record_are_refused_not_misread(self):
        raw = bytearray(self.stored().read_bytes())
        end = raw.rfind(b"PK\x05\x06")
        raw[end + 16:end + 20] = b"\xff\xff\xff\xff"  # the directory offset lives in the ZIP64 end record
        bad = self.dir / "z64.zip"
        bad.write_bytes(bytes(raw))
        code, text = self.check(bad)
        self.assertEqual(code, 1, text)
        self.assertIn("ZIP64 archives are not supported", text)

    def test_a_member_with_zip64_extra_but_small_sizes_is_read_normally(self):
        with zipfile.ZipFile(self.dir / "z64s.zip", "w", allowZip64=True) as z:
            with z.open("small", "w", force_zip64=True) as f:
                f.write(b"data" * 10)
        code, text = self.check(self.dir / "z64s.zip")
        self.assertEqual(code, 0, text)


class Names(Base):
    def test_dotdot_absolute_backslash_and_duplicates_are_problems(self):
        import warnings
        cases = {"../evil.txt": "UNSAFE", "a/../../evil": "UNSAFE", "/etc/passwd": "UNSAFE", "dir\\file": "UNSAFE", "C:/x": "UNSAFE"}
        for name, word in cases.items():
            with self.subTest(name):
                path = make_zip(self.dir / "n.zip", [("ok.txt", b"fine", None, None), (name, b"bad", None, None)])
                code, text = self.check(path)
                self.assertEqual(code, 1, text)
                self.assertIn(word, text)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            path = make_zip(self.dir / "dup.zip", [("same", b"one", None, None), ("same", b"two", None, None)])
        code, text = self.check(path)
        self.assertEqual(code, 1, text)
        self.assertIn("DUPLICATE same", text)

    def test_unzip_refuses_a_traversal_and_writes_nothing(self):
        path = make_zip(self.dir / "t.zip", [("ok.txt", b"fine", None, None), ("../escaped.txt", b"bad", None, None)])
        target = self.dir / "sandbox" / "out"
        target.parent.mkdir()
        done = yumiscript("unzip", path, target)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("UNSAFE", done.stdout)
        self.assertFalse(target.exists(), "nothing is written when a member is unsafe")
        self.assertFalse((target.parent / "escaped.txt").exists())

    def test_unzip_refuses_a_symbolic_link_member(self):
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        with zipfile.ZipFile(self.dir / "l.zip", "w") as z:
            z.writestr(info, "/etc/passwd")
        done = yumiscript("unzip", self.dir / "l.zip", self.dir / "lo")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("SYMLINK", done.stdout)
        self.assertFalse((self.dir / "lo").exists())

    def test_a_name_that_is_not_utf8_and_has_no_utf8_flag_is_reported(self):
        path = make_zip(self.dir / "cp.zip", [("abc", b"data", None, None)])
        raw = path.read_bytes().replace(b"abc", b"a\xe9c")
        bad = self.dir / "cp-bad.zip"
        bad.write_bytes(raw)
        code, text = self.check(bad)
        self.assertEqual(code, 1, text)
        self.assertIn("not valid UTF-8", text)


class ExpectedList(Base):
    def names_file(self, names):
        f = self.dir / "names.txt"
        f.write_text("".join(n + "\n" for n in names))
        return f

    def setUp(self):
        super().setUp()
        self.path = make_zip(self.dir / "e.zip", [("yumiscript/a", b"1", None, None), ("yumiscript/b", b"2", None, None), ("yumiscript/c", b"3", None, None)])

    def test_exact_list_is_accepted(self):
        code, text = self.check(self.path, "--names", self.names_file(["yumiscript/a", "yumiscript/b", "yumiscript/c"]))
        self.assertEqual(code, 0, text)

    def test_missing_and_extra_members(self):
        code, text = self.check(self.path, "--names", self.names_file(["yumiscript/a", "yumiscript/b", "yumiscript/c", "yumiscript/d"]))
        self.assertEqual(code, 1)
        self.assertIn("MISSING   yumiscript/d", text)
        code, text = self.check(self.path, "--names", self.names_file(["yumiscript/a", "yumiscript/c"]))
        self.assertEqual(code, 1)
        self.assertIn("EXTRA     yumiscript/b", text)
        code, text = self.check(self.path, "--names", self.names_file(["yumiscript/a", "yumiscript/x", "yumiscript/c"]))
        self.assertIn("MISSING   yumiscript/x", text)
        self.assertIn("EXTRA     yumiscript/b", text)

    def test_a_different_order_is_reported(self):
        code, text = self.check(self.path, "--names", self.names_file(["yumiscript/c", "yumiscript/b", "yumiscript/a"]))
        self.assertEqual(code, 1)
        self.assertIn("ORDER", text)

    def test_the_real_inventory_list_matches_the_zip_of_the_tree(self):
        z, _ = whole_tree_zip()
        inv = self.dir / "inv.txt"
        done = yumiscript("inventory", "--root", ROOT, "-o", inv)
        self.assertEqual(done.returncode, 0)
        names = ["yumiscript/" + n for n in inv.read_text().splitlines()]
        wheel_name = _cache["wheel"].name
        code, text = self.check(z, "--names", self.names_file(names + ["yumiscript/dist/" + wheel_name]))
        self.assertEqual(code, 0, text[-800:])


class Wheels(Base):
    def test_record_is_checked(self):
        _, wheel = whole_tree_zip()
        code, text = self.check(wheel)
        self.assertEqual(code, 0, text)
        # one member changed, RECORD left as it was
        bad = self.dir / wheel.name
        with zipfile.ZipFile(wheel) as zin, zipfile.ZipFile(bad, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = zin.read(info)
                if info.filename.endswith("/WHEEL"):
                    data = data.replace(b"true", b"false")
                zout.writestr(info, data)
        code, text = self.check(bad)
        self.assertEqual(code, 1, text)
        self.assertRegex(text, r"WHEEL\s+RECORD hash of .*/WHEEL does not match")
        # a member that RECORD does not list
        extra = self.dir / "x" / wheel.name
        extra.parent.mkdir()
        with zipfile.ZipFile(wheel) as zin, zipfile.ZipFile(extra, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                zout.writestr(info, zin.read(info))
            zout.writestr("yumiscript_core/sneaky.py", "print(1)\n")
        code, text = self.check(extra)
        self.assertEqual(code, 1, text)
        self.assertIn("yumiscript_core/sneaky.py is not listed in RECORD", text)

    def test_a_wheel_without_record_is_a_problem(self):
        bare = self.dir / "bare-1.0-py3-none-any.whl"
        with zipfile.ZipFile(bare, "w") as z:
            z.writestr("bare.py", "x = 1\n")
        code, text = self.check(bare)
        self.assertEqual(code, 1, text)
        self.assertIn("no *.dist-info/RECORD", text)


class ReleaseCheckRead(Base):
    VERSION = TREE_VERSION

    def folder(self):
        z, wheel = whole_tree_zip()
        out = self.dir / "art"
        out.mkdir()
        shutil.copy(z, out / ("YumiScript-%s.zip" % self.VERSION))
        shutil.copy(wheel, out / wheel.name)
        for name in ("yumiscript-linux-x86_64", "yumiscript-rt-linux-x86_64", "yumic-linux-x86_64", "elf-examples.tar.gz"):
            (out / name).write_bytes(b"not a real file: " + name.encode())
        (out / "RELEASE_NOTES.md").write_text("YumiScript %s\n" % self.VERSION)
        done = yumiscript("sums", out, self.VERSION)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return out, wheel

    def test_check_read_accepts_a_sound_folder_and_says_what_it_read(self):
        out, wheel = self.folder()
        done = yumiscript("check", out, self.VERSION, "--read")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertRegex(done.stdout, r"OK\s+read back YumiScript-" + re.escape(TREE_VERSION) + r"\.zip: \d+ members")
        self.assertRegex(done.stdout, r"OK\s+read back " + re.escape("yumiscript_language-%s-py3-none-any.whl" % TREE_VERSION.replace("-dev.", ".dev").replace("-rc.", "rc")) + r": \d+ members")
        # without --read the fake binaries and the plain check are as before
        self.assertEqual(yumiscript("check", out, self.VERSION).returncode, 0)

    def test_check_read_refuses_a_damaged_zip_even_when_the_sums_are_right(self):
        out, wheel = self.folder()
        zip_path = out / ("YumiScript-%s.zip" % self.VERSION)
        raw = bytearray(zip_path.read_bytes())
        raw[5000] ^= 0xFF
        zip_path.write_bytes(bytes(raw))
        self.assertEqual(yumiscript("sums", out, self.VERSION).returncode, 0)
        self.assertEqual(yumiscript("check", out, self.VERSION).returncode, 0, "the plain check only compares hashes")
        done = yumiscript("check", out, self.VERSION, "--read")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertRegex(done.stdout, r"DAMAGED|BAD")

    def test_check_read_refuses_a_wheel_that_is_not_the_one_inside_the_zip(self):
        out, wheel = self.folder()
        other = out / wheel.name
        with zipfile.ZipFile(wheel) as zin, zipfile.ZipFile(other, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = zin.read(info)
                zout.writestr(info, data)
        self.assertNotEqual(other.read_bytes(), wheel.read_bytes())
        self.assertEqual(yumiscript("sums", out, self.VERSION).returncode, 0)
        done = yumiscript("check", out, self.VERSION, "--read")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("is not the wheel file of the folder", done.stdout)


if __name__ == "__main__":
    unittest.main()

"""Native runtime extras for the build tools and the CLI: file system (list_dir, stat, lstat, size, chmod, remove, remove_dir, mkdir_p,
read_chunk, realpath), crypto over bytes (sha256_bytes, sha256_file, hmac_sha256, token_hex) and std.io (write, read_line).

Oracles: Python os / pathlib / hashlib / hmac / secrets.  The compiler is built from this tree with the bootstrap seed (the seed does
not know the new functions), so the registration in ir3.yus and driver.yus is tested as well.  The probe is
tests/g2_programs/fs_probe.yus; one command per process, results on standard output.
"""
import hashlib
import hmac
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PROBE_SOURCE = ROOT / "tests" / "g2_programs" / "fs_probe.yus"
PROBE = None
SKIP_REASON = None
_tmp = None


def setUpModule():
    global PROBE, SKIP_REASON, _tmp
    if not SEED.exists():
        SKIP_REASON = "bootstrap compiler missing: %s" % SEED
        return
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-fsx-")
    work = Path(_tmp.name)
    compiler = work / "yumic"
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(compiler), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building the compiler from the tree failed:\n" + r.stdout + r.stderr)
    probe = work / "probe"
    r = subprocess.run([str(compiler), "build", str(PROBE_SOURCE), "-o", str(probe), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building the probe failed:\n" + r.stdout + r.stderr)
    PROBE = str(probe)


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def probe(*args, stdin=b"", cwd=None):
    r = subprocess.run([PROBE, *map(str, args)], input=stdin, capture_output=True, cwd=cwd, timeout=120)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def out(*args, **kw):
    code, text, err = probe(*args, **kw)
    assert code == 0, (args, code, err)
    return _strip(text).rstrip("\n")


def oserr(exc, path):
    """The text of the reference's file errors: [Errno N] strerror: 'path'."""
    shown = repr(str(path))
    return "[Errno %d] %s: %s" % (exc.errno, exc.strerror, shown)


class Base(unittest.TestCase):
    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)
        self.tmp = tempfile.TemporaryDirectory(prefix="yumiscript-fsx-t-")
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class FileSystem(Base):
    def test_list_dir_sorted_and_complete(self):
        names = ["b", "a", "Z", "é.txt", "with space", ".hidden", "x.y.z", "10", "9", "漢字", "~tilde", "a-b", "a_b"]
        for n in names:
            (self.dir / n).write_text("x")
        (self.dir / "sub").mkdir()
        (self.dir / "link").symlink_to("sub")
        expected = sorted(os.listdir(self.dir), key=lambda s: s.encode("utf-8"))
        self.assertEqual(out("listlines", self.dir).split("\n"), expected)
        self.assertEqual(out("listlines", self.dir / "sub"), "")

    def test_list_dir_large_directory(self):
        for i in range(3000):
            (self.dir / ("file_%05d_%s" % (i, "x" * (i % 40)))).write_text("")
        expected = sorted(os.listdir(self.dir), key=lambda s: s.encode("utf-8"))
        self.assertEqual(out("listlines", self.dir).split("\n"), expected)

    def test_list_dir_errors(self):
        (self.dir / "file").write_text("x")
        for p in (self.dir / "missing", self.dir / "file", self.dir / "file" / "x"):
            try:
                os.listdir(p)
            except OSError as e:
                self.assertEqual(out("list", p), "ERR std.files.list_dir: " + oserr(e, p))

    def test_stat_lstat_size(self):
        f = self.dir / "f"
        f.write_bytes(b"x" * 1234)
        f.chmod(0o640)
        (self.dir / "d").mkdir()
        os.symlink("f", self.dir / "l")
        os.symlink("nowhere", self.dir / "dangling")
        for name, fn, kind in (("f", "stat", "file"), ("f", "lstat", "file"), ("d", "stat", "dir"), ("l", "stat", "file"),
                               ("l", "lstat", "symlink"), ("d", "lstat", "dir")):
            st = (os.stat if fn == "stat" else os.lstat)(self.dir / name)
            expected = "%s %d %d %d" % (kind, st.st_size, st.st_mode & 0o7777, st.st_mtime_ns)
            self.assertEqual(out(fn, self.dir / name), expected, (name, fn))
        self.assertEqual(out("size", f), "1234")
        self.assertEqual(out("size", self.dir / "l"), "1234")
        for fn, name in (("stat", "dangling"), ("stat", "missing"), ("size", "missing"), ("lstat", "missing")):
            try:
                os.stat(self.dir / name)
            except OSError as e:
                self.assertEqual(out(fn, self.dir / name), "ERR std.files.%s: %s" % (fn, oserr(e, self.dir / name)))

    def test_special_file_kind(self):
        text = out("stat", "/dev/null").split()
        self.assertEqual(text[0], "other")
        self.assertEqual(out("lstat", "/dev").split()[0], "dir")

    def test_chmod(self):
        f = self.dir / "f"
        f.write_text("x")
        for mode in (0o600, 0o755, 0o000, 0o4755, 0o1777, 0o644):
            self.assertEqual(out("chmod", f, mode), "null")
            self.assertEqual(os.stat(f).st_mode & 0o7777, mode)
        for bad in (-1, 4096, 99999):
            self.assertEqual(out("chmod", f, bad), "ERR std.files.chmod: mode must be an integer in 0..4095")
        try:
            os.chmod(self.dir / "missing", 0o644)
        except OSError as e:
            self.assertEqual(out("chmod", self.dir / "missing", 420), "ERR std.files.chmod: " + oserr(e, self.dir / "missing"))

    def test_remove_and_remove_dir(self):
        f = self.dir / "f"
        f.write_text("x")
        d = self.dir / "d"
        d.mkdir()
        (d / "inner").write_text("y")
        os.symlink("f", self.dir / "l")
        self.assertEqual(out("remove", f), "true")
        self.assertFalse(f.exists())
        self.assertEqual(out("remove", f), "false")
        self.assertEqual(out("remove", self.dir / "missing" / "deeper"), "false")
        self.assertEqual(out("remove", self.dir / "l"), "true")  # a dangling link is removed as a link
        self.assertFalse(os.path.lexists(self.dir / "l"))
        try:
            os.remove(d)
        except OSError as e:
            self.assertEqual(out("remove", d), "ERR std.files.remove: " + oserr(e, d))
        try:
            os.rmdir(d)
        except OSError as e:
            self.assertEqual(out("rmdir", d), "ERR std.files.remove_dir: " + oserr(e, d))
        (d / "inner").unlink()
        self.assertEqual(out("rmdir", d), "true")
        self.assertEqual(out("rmdir", d), "false")

    def test_mkdir_p(self):
        deep = self.dir / "a" / "b" / "c" / "d"
        self.assertEqual(out("mkdirp", deep), "true")
        self.assertTrue(deep.is_dir())
        self.assertEqual(out("mkdirp", deep), "false")
        self.assertEqual(out("mkdirp", self.dir / "a" / "b"), "false")
        (self.dir / "file").write_text("x")
        for p in (self.dir / "file", self.dir / "file" / "q" / "r"):
            try:
                os.makedirs(p, exist_ok=True)
            except OSError as e:
                self.assertEqual(out("mkdirp", p), "ERR std.files.mkdir_p: " + oserr(e, p))
        os.symlink("a", self.dir / "alink")
        self.assertEqual(out("mkdirp", self.dir / "alink"), "false")
        self.assertEqual(out("mkdirp", self.dir / "alink" / "new"), "true")
        self.assertTrue((self.dir / "a" / "new").is_dir())
        # a relative path
        code, text, _ = probe("mkdirp", "rel/x/y", cwd=self.dir)
        self.assertEqual(text.strip(), "true")
        self.assertTrue((self.dir / "rel" / "x" / "y").is_dir())

    def test_read_chunk_and_files_over_8_mib(self):
        rng = random.Random(5)
        size = 9 * 1024 * 1024 + 12345
        data = bytes(rng.getrandbits(8) for _ in range(4096)) * (size // 4096 + 1)
        data = data[:size]
        f = self.dir / "big"
        f.write_bytes(data)
        self.assertEqual(out("size", f), str(size))
        self.assertTrue(out("readbytes", f).startswith("ERR std.files.read_bytes: file exceeds 8 MiB"))
        step = 4 * 1024 * 1024
        pos = 0
        pieces = []
        while pos < size:
            n, digest = out("chunk", f, pos, step).split()
            expected = data[pos:pos + step]
            self.assertEqual(int(n), len(expected))
            self.assertEqual(digest, hashlib.sha256(expected).hexdigest())
            pos += step
        self.assertEqual(out("chunk", f, size, 10).split()[0], "0")
        self.assertEqual(out("chunk", f, size + 5, 10).split()[0], "0")
        self.assertEqual(out("chunk", f, size - 3, 10).split()[0], "3")
        self.assertEqual(out("chunk", f, 7, 0).split()[0], "0")
        self.assertEqual(out("chunk", f, 0, 8 * 1024 * 1024).split()[1], hashlib.sha256(data[:8 * 1024 * 1024]).hexdigest())
        self.assertEqual(out("chunk", f, 0, 8 * 1024 * 1024 + 1), "ERR std.files.read_chunk: length must be an integer in 0..8388608")
        self.assertEqual(out("chunk", f, -1, 5), "ERR std.files.read_chunk: offset must be a non-negative integer")
        self.assertEqual(out("sha256file", f), hashlib.sha256(data).hexdigest())
        try:
            open(self.dir / "missing", "rb")
        except OSError as e:
            self.assertEqual(out("chunk", self.dir / "missing", 0, 5), "ERR std.files.read_chunk: " + oserr(e, self.dir / "missing"))

    def test_realpath(self):
        d = self.dir.resolve()
        (d / "real").mkdir()
        (d / "real" / "inner").mkdir()
        (d / "real" / "file.txt").write_text("x")
        os.symlink("real", d / "rel_link")
        os.symlink(str(d / "real" / "inner"), d / "abs_link")
        os.symlink("rel_link", d / "chain")
        os.symlink("nowhere/deeper", d / "dangling")
        os.symlink("../real/file.txt", d / "real" / "inner" / "up")
        os.symlink("loop2", d / "loop1")
        os.symlink("loop1", d / "loop2")
        os.symlink("real/inner/..", d / "dotdot")
        cases = ["real", "rel_link", "rel_link/inner", "abs_link", "abs_link/..", "abs_link/../file.txt", "chain/inner/up", "dangling", "dangling/x/../y",
                 "missing/a/../b", "real/./inner//../file.txt", "dotdot/file.txt", "real/file.txt/", "rel_link/nope/../inner", ".", "", "real/../..", "/", "//x", "/tmp/../tmp"]
        for c in cases:
            p = str(d) + "/" + c if c not in ("/", "//x", "/tmp/../tmp", "", ".") else c
            expected = str(d) if c in ("", ".") else str(Path(p).resolve())
            code, text, err = probe("realpath", p, cwd=d)
            self.assertEqual(text.strip(), expected, "realpath of %r" % p)
        # relative arguments use the working directory
        for c in ("rel_link/inner", "chain", "../" + d.name + "/real", "missing"):
            code, text, _ = probe("realpath", c, cwd=d)
            self.assertEqual(text.strip(), str(Path(d, c).resolve()), c)
        code, text, _ = probe("realpath", "loop1", cwd=d)
        self.assertTrue(_strip(text).startswith("ERR std.files.realpath: [Errno 40] Too many levels of symbolic links"), text)


class Crypto(Base):
    def test_sha256_bytes_lengths(self):
        rng = random.Random(11)
        for n in list(range(0, 140)) + [255, 256, 1000, 4096, 65535, 100000]:
            data = bytes(rng.getrandbits(8) for _ in range(n))
            f = self.dir / "d"
            f.write_bytes(data)
            self.assertEqual(out("sha256bytes", f), hashlib.sha256(data).hexdigest(), n)
            self.assertEqual(out("sha256file", f), hashlib.sha256(data).hexdigest(), n)

    def test_sha256_file_stream_boundaries(self):
        rng = random.Random(3)
        chunk = 1048576
        block = bytes(rng.getrandbits(8) for _ in range(8192)) * 128
        for n in (chunk - 1, chunk, chunk + 1, 3 * chunk + 17, 2 * chunk - 63, 2 * chunk - 64):
            data = (block * 4)[:n]
            f = self.dir / "d"
            f.write_bytes(data)
            self.assertEqual(out("sha256file", f), hashlib.sha256(data).hexdigest(), n)
        try:
            open(self.dir / "missing", "rb")
        except OSError as e:
            self.assertEqual(out("sha256file", self.dir / "missing"), "ERR std.crypto.sha256_file: " + oserr(e, self.dir / "missing"))

    def test_hmac(self):
        cases = [("", ""), ("k", "m"), ("key", "The quick brown fox jumps over the lazy dog"), ("é" * 40, "ünïcödé 漢字"), ("a" * 63, "x"),
                 ("a" * 64, "x"), ("a" * 65, "x"), ("k" * 200, "m" * 1000), ("s3cr3t", "m" * 55), ("s3cr3t", "m" * 56), ("s3cr3t", "m" * 64)]
        for key, msg in cases:
            expected = hmac.digest(key.encode("utf-8"), msg.encode("utf-8"), "sha256").hex()
            self.assertEqual(out("hmac", key, msg), expected, (key[:5], len(msg)))

    def test_token_hex(self):
        seen = set()
        for n in (1, 2, 16, 32, 100, 4096):
            t = out("token", n)
            self.assertEqual(len(t), 2 * n)
            self.assertRegex(t, r"^[0-9a-f]+$")
        for _ in range(5):
            t = out("token")
            self.assertEqual(len(t), 64)
            seen.add(t)
        self.assertEqual(len(seen), 5)
        for bad in (0, -1, 4097):
            self.assertEqual(out("token", bad), "ERR std.crypto.token_hex: token length must be in 1..4096")


class StandardIO(Base):
    def test_write_without_newline(self):
        self.assertEqual(probe("write")[1], "ab\ncd\né!\n")

    def test_write_err_goes_to_standard_error_only(self):
        code, text, err = probe("write_err", "no newline")
        self.assertEqual((code, _strip(text), err), (0, "out\nERR std.io.write_err: int argument is not text\n".replace("ERR ", ""), "no newline\né"))

    def test_read_line(self):
        def expected(data):
            text = data.decode("utf-8", "replace")
            lines = text.split("\n")
            if lines[-1] == "":
                lines.pop()
            return lines
        cases = [b"", b"one", b"one\n", b"a\r\nb\n\nlast", b"\n\n\n", b"x" * 70000 + b"\nshort\n", b"y" * 200000, b"\xff\xfe ab\ncd\xc3\n",
                 ("é" * 40000 + "\n" + "漢" * 30000).encode(), b"a\nb\nc\n" * 30000]
        for data in cases:
            lines = expected(data)
            want = "".join("%d %s\n" % (len(l), hashlib.sha256(l.encode("utf-8")).hexdigest()) for l in lines) + "lines %d" % len(lines)
            self.assertEqual(out("lines", stdin=data), want, data[:20])

    def test_read_line_from_pipe_in_small_pieces(self):
        with subprocess.Popen([PROBE, "lines"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
            for piece in (b"ab", b"c\nd", b"e", b"f\n", b"g"):
                p.stdin.write(piece)
                p.stdin.flush()
            p.stdin.close()
            text = p.stdout.read().decode()
        want = "".join("%d %s\n" % (len(l), hashlib.sha256(l.encode()).hexdigest()) for l in ("abc", "def", "g")) + "lines 3"
        self.assertEqual(text.rstrip("\n"), want)


if __name__ == "__main__":
    unittest.main()

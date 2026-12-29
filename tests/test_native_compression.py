"""Stage G.4: std.compression (selfhost/std/compression.yus over selfhost/build/deflate.yus, compiled with the program) in profile v3, against the reference
(Python gzip).

gunzip: differential on gzip data made by Python (levels 0, 1, 6, 9, several members, FNAME / FEXTRA / FCOMMENT / FHCRC, zero padding) and on damaged data
(truncations, flipped bytes, bad magic / method / CRC / length), compared on stdout and the first stderr line (the error texts are Python's).
gzip: NOT byte-equal to the reference (the DEFLATE body is another valid stream, deflate.yus); checked instead: the 10 header bytes and the 8 trailer bytes
equal the reference's, the output of gunzip(gzip(x)) is x, and Python's gzip reads the native output back (the native program prints the bytes as text).
Not compared: damaged DEFLATE bodies whose zlib wording is not recoverable from the YumiScript inflater (a bad Huffman set is always worded "invalid literal/lengths set").

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_compression
"""
import gzip
import random
import struct
import subprocess
import unittest
import zlib

from test_native_closures import ClosureCase
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

PRELUDE = '''import std.compression as compression
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
'''


def lit(data):
    return "[" + ", ".join(str(b) for b in data) + "]"


def member(data, level=9, name=None, extra=None, comment=None, hcrc=False):
    flags = 0
    head = b"\x1f\x8b\x08"
    body = b""
    if extra is not None:
        flags |= 4
        body += struct.pack("<H", len(extra)) + extra
    if name is not None:
        flags |= 8
        body += name + b"\0"
    if comment is not None:
        flags |= 16
        body += comment + b"\0"
    header = head + bytes([flags]) + b"\0\0\0\0\0\3" + body
    if hcrc:
        flags |= 2
        header = head + bytes([flags]) + b"\0\0\0\0\0\3" + body
        header += struct.pack("<H", zlib.crc32(header) & 0xFFFF)
    co = zlib.compressobj(level, zlib.DEFLATED, -15)
    raw = co.compress(data) + co.flush()
    return header + raw + struct.pack("<II", zlib.crc32(data), len(data) & 0xFFFFFFFF)


class CompressionTests(ClosureCase):
    def sample_datas(self):
        rng = random.Random(20261207)
        return [b"", b"a", b"hello hello hello hello", bytes(range(256)), b"abc" * 500, bytes(rng.randrange(256) for _ in range(300)),
                (b"The quick brown fox jumps over the lazy dog. " * 40)]

    def test_gunzip_python_made(self):
        body = PRELUDE
        for data in self.sample_datas():
            for level in (0, 1, 6, 9):
                body += "t(fn() => compression.gunzip(%s))\n" % lit(member(data, level))
        body += "t(fn() => compression.gunzip(%s))\n" % lit(member(b"x", 6, name=b"f.txt", extra=b"ab", comment=b"hi", hcrc=True))
        body += "t(fn() => compression.gunzip(%s))\n" % lit(member(b"one") + member(b"two") + b"\0\0\0")
        body += "t(fn() => compression.gunzip(%s))\n" % lit(gzip.compress(b"module", mtime=0))
        body += "t(fn() => compression.gunzip([]))\n"
        self.same(body, "gz_gunzip", stress=(None,))

    def test_gunzip_damaged(self):
        rng = random.Random(7)
        good = member(b"hello hello hello hello world", 6)
        cases = [good[:k] for k in range(0, len(good))]
        for _ in range(60):
            b = bytearray(good)
            b[rng.randrange(len(b))] ^= 1 << rng.randrange(8)
            cases.append(bytes(b))
        cases += [b"\x1f\x8b\x09" + good[3:], b"zz", b"z", good + b"x", good + b"\x1f", good + b"\x1f\x8b", good[:-4] + b"\0\0\0\0", good[:-8] + b"\0" * 8]
        body = PRELUDE + "".join("t(fn() => compression.gunzip(%s))\n" % lit(c) for c in cases)
        body += 't(fn() => compression.gunzip("x"))\nt(fn() => compression.gunzip([1, 300]))\nt(fn() => compression.gunzip((1, 2)))\nt(fn() => compression.gunzip(null))\n'
        # the reference's zlib wording for a bad Huffman set differs by context: only compare what the YumiScript inflater can tell apart
        source = self.snippet(body, "gz_damaged")
        from test_native_backend import run_reference
        reference = run_reference(source)
        binary = self.build_v3(source, "gz_damaged")
        native = self.run_with_stress(binary, None)
        ref_lines = reference.stdout.splitlines()
        nat_lines = native.stdout.splitlines()
        self.assertEqual(len(ref_lines), len(nat_lines))
        loose = 0
        for r, n in zip(ref_lines, nat_lines):
            if r != n:
                # allowed: zlib's different words for a corrupt Huffman set
                self.assertTrue(_strip(r).startswith("ERR std.compression.gunzip: Error -3") and _strip(n).startswith("ERR std.compression.gunzip: Error -3"), (r, n))
                loose += 1
        self.assertLess(loose, len(ref_lines) // 5, "too many wording differences: %d of %d" % (loose, len(ref_lines)))

    def test_gzip(self):
        body = PRELUDE + '''fn s(xs) { return str(len(xs)) }
fn check(xs) {
    let z = compression.gzip(xs)
    var head = []
    var tail = []
    var i = 0
    while i < 10 {
        head = head + [z[i]]
        i = i + 1
    }
    i = len(z) - 8
    while i < len(z) {
        tail = tail + [z[i]]
        i = i + 1
    }
    print(head, tail, compression.gunzip(z) == xs)
}
'''
        for data in self.sample_datas():
            body += "check(%s)\n" % lit(data)
        body += 't(fn() => compression.gzip("x"))\nt(fn() => compression.gzip([256]))\nt(fn() => compression.gzip((1,)))\nt(fn() => compression.gzip([true]))\n'
        self.same(body, "gz_gzip", stress=(None,))
        # Python reads what the native program writes
        out = PRELUDE + "print(compression.gzip(%s))\n" % lit(b"python must read this " * 20)
        source = self.snippet(out, "gz_emit")
        binary = self.build_v3(source, "gz_emit")
        done = self.run_with_stress(binary, None)
        data = bytes(int(x) for x in done.stdout.strip().strip("[]").split(","))
        self.assertEqual(gzip.decompress(data), b"python must read this " * 20)
        self.assertEqual(gzip.compress(b"x", mtime=0)[:10], data[:10])

    def test_gzip_time_grows_with_the_size(self):
        """Four times the data takes about four times as long.  The trailer copy of the first version was quadratic (327 KB took 80 s): the ratio was about 16."""
        source = self.snippet(PRELUDE + '''import std.time as time
import std.crypto as crypto
fn best(n) {
    let data = crypto.random_bytes(n)
    var least = 1000000.0
    for i in range(3) {
        let start = time.monotonic()
        let made = compression.gzip(data)
        let spent = time.monotonic() - start
        if spent < least { least = spent }
    }
    return least
}
let small = best(20000)
print(best(80000) / small)
''', "gzip_growth")
        done = subprocess.run([str(self.build_v3(source, "gzip_growth"))], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertLess(float(done.stdout), 9.0)

if __name__ == "__main__":
    unittest.main()

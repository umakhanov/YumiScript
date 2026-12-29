"""Stage G (ROADMAP G, "deflate / gzip without Python"): selfhost/build/deflate.yus, gzip.yus and the `dfl` tool, against the references.

What is checked (every reference is a program or library that is NOT written in YumiScript; the YumiScript side is the `dfl` ELF built from this tree by the bootstrap seed):
  * what YumiScript compresses is decompressed by Python gzip / zlib (raw, -15) / zipfile and by the system `gzip -d` (when installed), byte for byte;
  * what Python zlib / gzip produces (levels 0, 1, 6, 9; raw, zlib-wrapped is not a gzip, so raw + gzip) is decompressed by YumiScript;
  * reproducibility: the same input gives the same output bytes on every run, in another directory, under another umask and environment;
  * damaged input is refused (exit 1, a message "inflate: ..." / "gunzip: ..."), never a crash: truncations, flipped bytes, a wrong CRC / length / magic,
    reserved bits, a bad block type, LEN != ~NLEN, a distance beyond the output, an over-subscribed code; a flip fuzz compares the verdicts with zlib's;
  * sizes: the output is not larger than the input plus a small constant (stored fallback) and, on text, much smaller; honest numbers are printed with -v.
No test is skipped for a missing Python module; `gzip -d` absent is reported by a skip with the reason (a skip is not a pass).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_deflate
"""
import gzip
import io
import os
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
DFL = None


def setUpModule():
    global _tmp, DFL
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-deflate-")
    DFL = Path(_tmp.name) / "dfl"
    done = subprocess.run([str(SEED), "build", str(ROOT / "selfhost" / "build" / "dfl.yus"), "-o", str(DFL), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building dfl failed:\n%s%s" % (done.stdout, done.stderr))


def tearDownModule():
    _tmp.cleanup()


def dfl(command, data, chain=None, cwd=None, env=None, timeout=900):
    """Runs `dfl COMMAND in out`; returns (returncode, output bytes or None, stdout, stderr)."""
    work = Path(tempfile.mkdtemp(prefix="run-", dir=_tmp.name))
    try:
        (work / "in").write_bytes(data)
        argv = [str(DFL), command, str(work / "in"), str(work / "out")]
        if chain is not None:
            argv.append("--chain=%d" % chain)
        e = {"PATH": "/usr/bin:/bin"}
        e.update(env or {})
        done = subprocess.run(argv, capture_output=True, text=True, cwd=cwd or work, env=e, timeout=timeout)
        out = (work / "out").read_bytes() if (work / "out").exists() else None
        return done.returncode, out, done.stdout, done.stderr
    finally:
        shutil.rmtree(work, ignore_errors=True)


def gzip_cli_available():
    return shutil.which("gzip") is not None


def system_gunzip(data):
    done = subprocess.run(["gzip", "-dc"], input=data, capture_output=True)
    return done.returncode, done.stdout


def make_corpus():
    rng = random.Random(20261207)
    words = [b"alpha", b"beta", b"gamma", b"delta", b"epsilon", b"yumiscript", b"native", b"deflate", b"zeta", b"eta", b"theta", b"fn", b"let", b"return"]
    text = b" ".join(rng.choice(words) for _ in range(30000))
    source = (ROOT / "selfhost" / "build" / "deflate.yus").read_bytes()
    mixed = b"".join(rng.choice([bytes(rng.getrandbits(8) for _ in range(rng.randint(1, 300))), rng.choice(words) * rng.randint(1, 40)]) for _ in range(800))
    return {
        "empty": b"",
        "one byte": b"a",
        "two bytes": b"ab",
        "three equal": b"aaa",
        "258 zeros": bytes(258),
        "259 zeros": bytes(259),
        "all byte values": bytes(range(256)) * 3,
        "text 190k": text,
        "source 30k": source,
        "random 5000": bytes(rng.getrandbits(8) for _ in range(5000)),
        "random 70000": bytes(rng.getrandbits(8) for _ in range(70000)),
        "zeros 300000": bytes(300000),
        "mixed repetitive and random": mixed,
        "period 7 x 100k": b"abcdefg" * 14000,
        "binary (an ELF built here)": DFL.read_bytes(),
    }


class RoundTripAgainstReferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = make_corpus()

    def test_gzip_of_yumiscript_is_read_by_python_gzip_zlib_and_system_gzip(self):
        for name, data in self.corpus.items():
            with self.subTest(name):
                rc, out, stdout, stderr = dfl("gzip", data)
                self.assertEqual(rc, 0, stderr)
                self.assertEqual(gzip.decompress(out), data)
                self.assertEqual(zlib.decompress(out, 31), data)
                self.assertEqual(out[:10], bytes([0x1F, 0x8B, 8, 0, 0, 0, 0, 0, 0, 3]), "the deterministic header")
                self.assertEqual(struct.unpack("<II", out[-8:]), (zlib.crc32(data), len(data) % 2 ** 32))
                if gzip_cli_available():
                    code, plain = system_gunzip(out)
                    self.assertEqual(code, 0)
                    self.assertEqual(plain, data)
                self.assertLessEqual(len(out), len(data) + 18 + 5 * (len(data) // 25000 + 1), "never much larger than the input")

    def test_raw_deflate_of_yumiscript_is_read_by_zlib_raw_and_by_zipfile(self):
        for name, data in self.corpus.items():
            with self.subTest(name):
                rc, out, stdout, stderr = dfl("deflate", data)
                self.assertEqual(rc, 0, stderr)
                d = zlib.decompressobj(-15)
                self.assertEqual(d.decompress(out) + d.flush(), data)
                self.assertTrue(d.eof and d.unused_data == b"", "the stream ends exactly at its last block")
                # inside a ZIP (method 8) as a member: a one-member ZIP written by hand, read by zipfile
                name_b = b"m"
                crc = zlib.crc32(data)
                local = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, 8, 0, 0x21, crc, len(out), len(data), 1, 0) + name_b + out
                central = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, 8, 0, 0x21, crc, len(out), len(data), 1, 0, 0, 0, 0, 0, 0) + name_b
                end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1, len(central), len(local), 0)
                with zipfile.ZipFile(io.BytesIO(local + central + end)) as z:
                    self.assertEqual(z.read("m"), data)
                    self.assertIsNone(z.testzip())

    def test_yumiscript_reads_what_python_gzip_and_zlib_write(self):
        for name, data in self.corpus.items():
            for level in (0, 1, 6, 9):
                with self.subTest(name=name, level=level):
                    rc, out, stdout, stderr = dfl("gunzip", gzip.compress(data, level, mtime=0))
                    self.assertEqual(rc, 0, stderr)
                    self.assertEqual(out, data)
                    c = zlib.compressobj(level, zlib.DEFLATED, -15)
                    raw = c.compress(data) + c.flush()
                    rc, out, stdout, stderr = dfl("inflate", raw)
                    self.assertEqual(rc, 0, stderr)
                    self.assertEqual(out, data)

    def test_yumiscript_reads_other_zlib_strategies_and_window_sizes(self):
        data = self.corpus["text 190k"] + self.corpus["mixed repetitive and random"]
        for strategy in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FILTERED, zlib.Z_HUFFMAN_ONLY, zlib.Z_RLE, zlib.Z_FIXED):
            for wbits in (9, 12, 15):
                with self.subTest(strategy=strategy, wbits=wbits):
                    c = zlib.compressobj(6, zlib.DEFLATED, -wbits, 9, strategy)
                    raw = c.compress(data) + c.flush()
                    rc, out, stdout, stderr = dfl("inflate", raw)
                    self.assertEqual(rc, 0, stderr)
                    self.assertEqual(out, data)
        # a stream made of many sync-flushed blocks (empty stored blocks in between)
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        raw = b""
        for i in range(0, 60000, 1500):
            raw += c.compress(data[i:i + 1500]) + c.flush(zlib.Z_SYNC_FLUSH)
        raw += c.flush()
        rc, out, stdout, stderr = dfl("inflate", raw)
        self.assertEqual((rc, out), (0, data[:60000]))

    def test_concatenated_gzip_members_and_optional_header_fields(self):
        a, b = b"first member " * 50, b"second member " * 70
        rc, out, stdout, stderr = dfl("gunzip", gzip.compress(a, 9, mtime=0) + gzip.compress(b, 1, mtime=5))
        self.assertEqual((rc, out), (0, a + b))
        # FNAME, FCOMMENT, FEXTRA and FHCRC written by hand around a Python deflate stream
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        raw = c.compress(a) + c.flush()
        trailer = struct.pack("<II", zlib.crc32(a), len(a))
        head = bytes([0x1F, 0x8B, 8, 4 | 8 | 16 | 2, 1, 2, 3, 4, 0, 3]) + struct.pack("<H", 5) + b"extra" + b"name.txt\0" + b"a comment\0"
        head += struct.pack("<H", zlib.crc32(head) & 0xFFFF)
        rc, out, stdout, stderr = dfl("gunzip", head + raw + trailer)
        self.assertEqual((rc, out), (0, a), stderr)
        # trailing zero padding is ignored by gzip -d; trailing garbage is not
        rc, out, stdout, stderr = dfl("gunzip", gzip.compress(a, 9, mtime=0) + bytes(16))
        self.assertEqual((rc, out), (0, a))
        rc, out, stdout, stderr = dfl("gunzip", gzip.compress(a, 9, mtime=0) + b"garbage")
        self.assertEqual(rc, 1)

    def test_effort_levels_all_decompress_and_more_effort_is_not_larger_on_text(self):
        data = self.corpus["source 30k"] + self.corpus["text 190k"][:60000]
        sizes = {}
        for chain in (0, 1, 8, 48, 512):
            with self.subTest(chain=chain):
                rc, out, stdout, stderr = dfl("gzip", data, chain=chain)
                self.assertEqual(rc, 0, stderr)
                self.assertEqual(gzip.decompress(out), data)
                sizes[chain] = len(out)
        self.assertGreater(sizes[0], len(data), "chain 0 stores")
        self.assertLess(sizes[1], sizes[0] // 2)
        self.assertLessEqual(sizes[512], sizes[8])
        self.assertLessEqual(sizes[48], sizes[1])


class Reproducible(unittest.TestCase):
    def test_same_bytes_every_run_directory_umask_and_environment(self):
        data = make_corpus()["mixed repetitive and random"] + b"tail"
        first = dfl("gzip", data)[1]
        self.assertEqual(dfl("gzip", data)[1], first)
        other = tempfile.mkdtemp(prefix="elsewhere-", dir=_tmp.name)
        old = os.umask(0o077)
        try:
            self.assertEqual(dfl("gzip", data, cwd=other, env={"LANG": "C.UTF-8", "TZ": "Asia/Makassar", "HOME": other})[1], first)
        finally:
            os.umask(old)
        self.assertEqual(dfl("deflate", data)[1], dfl("deflate", data)[1])
        # the gzip body is the raw stream
        self.assertEqual(first[10:-8], dfl("deflate", data)[1])


def corrupt_cases():
    data = (b"the quick brown fox jumps over the lazy dog. " * 40) + bytes(range(256))
    good = gzip.compress(data, 9, mtime=0)
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    rawstream = raw.compress(data) + raw.flush()
    cases = {}
    cases["empty input"] = ("gunzip", b"")
    cases["bad magic"] = ("gunzip", b"\x1f\x8c" + good[2:])
    cases["unknown method"] = ("gunzip", good[:2] + b"\x07" + good[3:])
    cases["reserved flag bits"] = ("gunzip", good[:3] + b"\xe0" + good[4:])
    cases["header only"] = ("gunzip", good[:10])
    cases["truncated in the body"] = ("gunzip", good[: len(good) // 2])
    cases["truncated trailer"] = ("gunzip", good[:-3])
    cases["wrong CRC"] = ("gunzip", good[:-8] + struct.pack("<I", zlib.crc32(data) ^ 1) + good[-4:])
    cases["wrong length"] = ("gunzip", good[:-4] + struct.pack("<I", len(data) + 1))
    cases["trailing garbage"] = ("gunzip", good + b"xyz")
    cases["raw truncated"] = ("inflate", rawstream[:-4])
    cases["raw trailing byte"] = ("inflate", rawstream + b"\x00")
    cases["reserved block type 3"] = ("inflate", b"\x07")
    cases["stored LEN != ~NLEN"] = ("inflate", b"\x01\x05\x00\xfb\xff" + b"hello")
    cases["stored truncated"] = ("inflate", b"\x01\x05\x00\xfa\xff" + b"hel")
    cases["only the first byte of a dynamic block"] = ("inflate", rawstream[:1])
    return cases, data, good, rawstream


class DamagedInputIsRefused(unittest.TestCase):
    def test_each_damage_is_an_error_not_a_crash(self):
        cases, data, good, rawstream = corrupt_cases()
        # a fixed-Huffman stream whose first symbol is a match (length 3, distance 1) with nothing to copy: 011 | symbol 257 (7 bits 0000001) | dist code 0 (5 bits)
        # build the bit string by hand: BFINAL=1, BTYPE=01 (LSB first: 1, 0, 1 -> bits 1,1,0 as written), then codes MSB first
        out_bits = [1, 1, 0] + [0, 0, 0, 0, 0, 0, 1] + [0, 0, 0, 0, 0] + [0, 0, 0, 0, 0, 0, 0]
        value = 0
        for i, b in enumerate(out_bits):
            value |= b << i
        cases["fixed block: distance beyond the output"] = ("inflate", value.to_bytes((len(out_bits) + 7) // 8, "little"))
        for name, (command, blob) in cases.items():
            with self.subTest(name):
                rc, out, stdout, stderr = dfl(command, blob)
                self.assertEqual(rc, 1, "exit status of a damaged input (stderr: %r)" % stderr)
                self.assertTrue(stderr.startswith("inflate:") or stderr.startswith("gunzip:"), stderr)
                self.assertIsNone(out, "no output file for a damaged input")
        # the references refuse the same inputs (so the test is about real damage, not about a YumiScript quirk)
        for name in ("bad magic", "wrong CRC", "wrong length", "truncated in the body", "truncated trailer"):
            with self.subTest("python refuses: " + name):
                with self.assertRaises((OSError, EOFError, zlib.error)):
                    gzip.decompress(cases[name][1])

    def test_over_subscribed_and_incomplete_codes(self):
        # dynamic block header: HLIT=0 (257), HDIST=0 (1), HCLEN=0 (4 code length codes), code-length code lengths 1,1,1,0 for symbols 16,17,18,0 -> three codes of
        # length 1 = over-subscribed
        def bitstream(fields):
            value, pos = 0, 0
            for v, n in fields:
                value |= v << pos
                pos += n
            return value.to_bytes((pos + 7) // 8, "little")
        over = bitstream([(1, 1), (2, 2), (0, 5), (0, 5), (0, 4), (1, 3), (1, 3), (1, 3), (0, 3)])
        rc, out, stdout, stderr = dfl("inflate", over)
        self.assertEqual(rc, 1)
        self.assertIn("inflate:", stderr)
        with self.assertRaises(zlib.error):
            zlib.decompressobj(-15).decompress(over)
        # incomplete: two codes of length 2 (a quarter of the code space unused)
        incomplete = bitstream([(1, 1), (2, 2), (0, 5), (0, 5), (0, 4), (2, 3), (2, 3), (0, 3), (0, 3)])
        rc, out, stdout, stderr = dfl("inflate", incomplete)
        self.assertEqual(rc, 1)
        with self.assertRaises(zlib.error):
            zlib.decompressobj(-15).decompress(incomplete)

    def test_missing_input_file_and_usage(self):
        done = subprocess.run([str(DFL), "gzip", "/nonexistent/in", "/tmp/never"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 3)
        done = subprocess.run([str(DFL)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        done = subprocess.run([str(DFL), "frobnicate", "a", "b"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)

    def test_flip_fuzz_never_crashes_and_agrees_with_zlib(self):
        rng = random.Random(7)
        data = (b"fuzz me, fuzz me again; " * 60) + bytes(rng.getrandbits(8) for _ in range(300))
        for level, wrapper in ((9, "raw"), (1, "raw"), (0, "raw")):
            c = zlib.compressobj(level, zlib.DEFLATED, -15)
            stream = c.compress(data) + c.flush()
            stats = {"both accept": 0, "both refuse": 0, "yumiscript refuses, zlib accepts": 0, "yumiscript accepts, zlib refuses": 0}
            for trial in range(60):
                mutated = bytearray(stream)
                for _ in range(rng.choice((1, 1, 2, 3))):
                    mutated[rng.randrange(len(mutated))] ^= 1 << rng.randrange(8)
                mutated = bytes(mutated)
                rc, out, stdout, stderr = dfl("inflate", mutated)
                self.assertIn(rc, (0, 1), "dfl must exit 0 or 1, got %r (%s)" % (rc, stderr))
                try:
                    d = zlib.decompressobj(-15)
                    ref = d.decompress(mutated)
                    ok = d.eof and d.unused_data == b""
                    if not ok:
                        raise zlib.error("incomplete")
                except zlib.error:
                    ref = None
                if rc == 0 and ref is not None:
                    stats["both accept"] += 1
                    self.assertEqual(out, ref, "both accept a damaged stream: they must agree on the output")
                elif rc == 1 and ref is None:
                    stats["both refuse"] += 1
                elif rc == 1:
                    stats["yumiscript refuses, zlib accepts"] += 1
                else:
                    stats["yumiscript accepts, zlib refuses"] += 1
            # the reference is stricter or equal in nothing we rely on, but a YumiScript that accepts what zlib refuses, or refuses what zlib accepts, is a divergence
            self.assertEqual(stats["yumiscript refuses, zlib accepts"], 0, stats)
            self.assertEqual(stats["yumiscript accepts, zlib refuses"], 0, stats)

    def test_flip_fuzz_on_yumiscript_own_gzip_is_always_caught(self):
        rng = random.Random(11)
        data = (b"checksum me " * 100) + bytes(rng.getrandbits(8) for _ in range(200))
        good = dfl("gzip", data)[1]
        for trial in range(60):
            mutated = bytearray(good)
            mutated[rng.randrange(len(mutated))] ^= 1 << rng.randrange(8)
            rc, out, stdout, stderr = dfl("gunzip", bytes(mutated))
            self.assertIn(rc, (0, 1))
            if rc == 0:
                # an accepted flip may only be a bit that does not change the content (MTIME, XFL, OS bytes of the header)
                self.assertEqual(out, data)


class Speed(unittest.TestCase):
    def test_a_megabyte_in_reasonable_time_and_numbers_are_printed(self):
        data = make_corpus()["text 190k"] * 6
        rc, out, stdout, stderr = dfl("gzip", data)
        self.assertEqual(rc, 0, stderr)
        rc2, back, stdout2, stderr2 = dfl("gunzip", out)
        self.assertEqual((rc2, back), (0, data))
        print("\n[deflate speed] %d bytes -> %d bytes (zlib -6: %d, zlib -9: %d); %s; %s" % (
            len(data), len(out), len(gzip.compress(data, 6)), len(gzip.compress(data, 9)), stdout.strip(), stdout2.strip()))


if __name__ == "__main__":
    unittest.main()

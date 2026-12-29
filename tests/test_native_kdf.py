"""std.crypto.pbkdf2_hmac_sha256 / random_bytes / equal and the faster SHA-256 of the native runtime (selfhost/native/rt/kdf.yus, hash.yus).

Oracles: Python hashlib.pbkdf2_hmac / hashlib.sha256 / hmac.compare_digest / the RFC 7914 vector written out below.  The compiler is built from
this tree with the bootstrap seed; the probe is tests/g2_programs/kdf_probe.yus.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_kdf
"""
import hashlib
import hmac
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
SOURCE = ROOT / "tests" / "g2_programs" / "kdf_probe.yus"
PROBE = None
FSX_PROBE = None
_tmp = None


def setUpModule():
    global PROBE, _tmp, FSX_PROBE
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-kdf-")
    work = Path(_tmp.name)
    plan = ((SEED, ROOT / "selfhost" / "yumic.yus", work / "yumic"), (work / "yumic", SOURCE, work / "probe"),
            (work / "yumic", ROOT / "tests" / "g2_programs" / "fs_probe.yus", work / "fsx"))
    for compiler, source, output in plan:
        r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))
    PROBE = str(work / "probe")
    FSX_PROBE = str(work / "fsx")


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def probe(*args, timeout=300):
    r = subprocess.run([PROBE, *map(str, args)], capture_output=True, timeout=timeout, env={})
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


class Pbkdf2(unittest.TestCase):
    def check(self, password, salt, iterations, length=None):
        args = ["pbkdf2", password, salt, iterations] + ([] if length is None else [length])
        code, out, err = probe(*args)
        self.assertEqual(code, 0, err)
        expected = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), iterations, length).hex()
        self.assertEqual(out.strip(), expected, (password, salt, iterations, length))

    def test_rfc_7914_vector(self):
        # RFC 7914 section 11: PBKDF2-HMAC-SHA-256 (P = "passwd", S = "salt", c = 1, dkLen = 64)
        self.assertEqual(probe("pbkdf2", "passwd", "salt", 1, 64)[1].strip(),
                         "55ac046e56e3089fec1691c22544b605f94185216dde0465e68b9d57c20dacbc49ca9cccf179b645991664b39d77ef317c71b845b1e30bd509112041d3a19783")
        self.check("Password", "NaCl", 80000, 64)

    def test_iteration_counts_lengths_and_inputs_against_hashlib(self):
        for iterations in (1, 2, 3, 10, 1000):
            self.check("password", "salt", iterations)
        for length in (1, 16, 31, 32, 33, 63, 64, 65, 100, 1024):
            self.check("secret", "NaCl", 7, length)
        self.check("", "salt", 5)
        self.check("password", "", 5)
        self.check("", "", 1)
        self.check("p" * 63, "s", 3)
        self.check("p" * 64, "s", 3)
        self.check("p" * 65, "s", 3)  # longer than a block: the key is its digest
        self.check("p" * 300, "s" * 200, 4)
        self.check("pässwörd日本", "sält\U0001f600", 9)

    def test_bytes_arguments_and_embedded_zero_bytes(self):
        for password, salt in ((bytes(range(256)), b"\x00\x01\xff"), (b"\x00" * 10, b"\x00"), (b"abc", bytes(range(100)))):
            code, out, err = probe("pbkdf2_bytes", password.hex(), salt.hex(), 11, 40)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.strip(), hashlib.pbkdf2_hmac("sha256", password, salt, 11, 40).hex())

    def test_a_large_iteration_count_and_the_measured_speed(self):
        code, out, err = probe("bench", 100000)
        self.assertEqual(code, 0, err)
        digest, seconds = out.split("\n")[:2]
        self.assertEqual(digest, hashlib.pbkdf2_hmac("sha256", b"password", b"salt", 100000).hex())
        print("\npbkdf2_hmac_sha256, 100000 iterations: %s" % seconds)
        self.assertLess(float(seconds.split()[1]), 20)

    def test_bad_arguments(self):
        code, out, err = probe("bad_args")
        self.assertEqual(code, 0, err)
        # a caught library failure carries the call site (FILE:LINE:COL, as the reference's caught errors do; a native build names the module relative to the
        # main program, docs/BUILD_ON_YUMISCRIPT.md); the reference has no pbkdf2_hmac_sha256
        at = lambda pos: "ERR %s:%s: std.crypto.pbkdf2_hmac_sha256: " % (SOURCE.name, pos)
        it = "iterations must be an integer in 1..100000000"
        ln = "length must be an integer in 1..1024"
        self.assertEqual(out.splitlines(), [at("64:19") + it, at("64:19") + it, at("66:15") + it, at("68:19") + ln, at("68:19") + ln,
                                            at("70:15") + "password: data must be text or a list of bytes",
                                            at("71:15") + "salt: bytes must be integers in 0..255", at("72:15") + it])


class Sha256Speed(unittest.TestCase):
    def test_digests_of_every_length_around_the_block_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n in (0, 1, 55, 56, 57, 63, 64, 65, 119, 120, 128, 1000, 65536, 1 << 20, (1 << 20) + 3):
                data = os.urandom(n)
                path = Path(tmp) / ("f%d" % n)
                path.write_bytes(data)
                code, out, err = probe_sha(path)
                self.assertEqual(code, 0, err)
                self.assertEqual(out.strip(), hashlib.sha256(data).hexdigest(), n)


def probe_sha(path):
    # the build tool's own probe has no sha256 command: use the file probe of test_native_fsx
    r = subprocess.run([FSX_PROBE, "sha256file", str(path)], capture_output=True, timeout=120, env={})
    return r.returncode, r.stdout.decode(), r.stderr.decode()




class WithoutTheInstructions(unittest.TestCase):
    """The rounds written in YumiScript, which run where the processor has no instructions for SHA-256 (sys(-15) answers 0): built with a runtime that believes that."""

    def test_the_same_digests(self):
        with tempfile.TemporaryDirectory(prefix="yumiscript-kdf-plain-") as d:
            rt = Path(d) / "rt"
            shutil.copytree(ROOT / "selfhost" / "native" / "rt", rt)
            text = (rt / "hash.yus").read_text()
            self.assertEqual(text.count("if sys(-15) == 1 {"), 1)
            (rt / "hash.yus").write_text(text.replace("if sys(-15) == 1 {", "if 0 == 1 {"))
            exe = Path(d) / "probe"
            r = subprocess.run([str(Path(_tmp.name) / "yumic"), "build", str(SOURCE), "-o", str(exe), "--profile=v3"], capture_output=True, text=True, cwd=ROOT,
                               env=dict(os.environ, YUMI_RT=str(rt) + "/"))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for password, salt, rounds, length in (("password", "salt", 1, 32), ("p" * 200, "s" * 100, 3, 100), ("", "", 1000, 20), ("\u0436" * 40, "x", 77, 64)):
                out = subprocess.run([str(exe), "pbkdf2", password, salt, str(rounds), str(length)], capture_output=True, text=True)
                self.assertEqual(out.stdout.strip(), hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), rounds, length).hex(), out.stderr)


class RandomBytes(unittest.TestCase):
    def test_length_range_and_difference(self):
        code, out, err = probe("random", 32)
        self.assertEqual(code, 0, err)
        first = out.splitlines()
        self.assertEqual(first[0], "32 true")
        again = probe("random", 32)[1].splitlines()
        self.assertNotEqual(first[1], again[1])
        self.assertEqual(probe("random", 0)[1].splitlines(), ["0 true", "[]"])
        code, out, err = probe("random_hist", 262144)
        self.assertEqual(code, 0, err)
        total, rest = out.strip().split(" ", 1)
        counts = [int(x) for x in rest.strip("[]").split(", ")]
        self.assertEqual(sum(counts), 262144)
        expected = 262144 / 256
        chi2 = sum((c - expected) ** 2 / expected for c in counts)
        self.assertLess(chi2, 360, chi2)  # 255 degrees of freedom: p of exceeding 360 is below 1e-4

    def test_bad_sizes(self):
        code, out, err = probe("random_bad")
        self.assertEqual(code, 0, err)
        # the call site of each refused call (FILE:LINE:COL, relative to the main program in a native build); the reference has no random_bytes
        message = ": std.crypto.random_bytes: size must be an integer in 0..1048576"
        self.assertEqual(out.splitlines(), ["ERR kdf_probe.yus:53:19" + message, "ERR kdf_probe.yus:53:19" + message, "ERR kdf_probe.yus:55:15" + message])


class ConstantTimeEqual(unittest.TestCase):
    def test_results_match_compare_digest(self):
        cases = [("", ""), ("a", "a"), ("a", "b"), ("abc", "abd"), ("abc", "abcd"), ("abcd", "abc"), ("é", "é"), ("é", "e"), ("日本", "日本"), ("x" * 1000, "x" * 1000)]
        for a, b in cases:
            code, out, err = probe("equal", a, b)
            self.assertEqual(code, 0, err)
            self.assertEqual(out.strip(), str(hmac.compare_digest(a.encode(), b.encode())).lower(), (a, b))

    def test_type_errors_and_unicode_cases(self):
        code, out, err = probe("equal_types")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0], "ERR kdf_probe.yus:59:15: std.crypto.equal: 'int' object has no attribute 'encode'")
        self.assertEqual(lines[1], "ERR kdf_probe.yus:60:15: std.crypto.equal: 'NoneType' object has no attribute 'encode'")
        self.assertEqual(lines[2], "true true false false false")
        # the whole text equals the reference's run of the same probe, positions included; the reference's `yumiscript run` names the absolute path, a native build
        # the path relative to the main program (docs/BUILD_ON_YUMISCRIPT.md): the directory is taken out of the reference's text
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(SOURCE), "--", "equal_types"], capture_output=True, text=True, cwd=ROOT, timeout=300)
        self.assertEqual(ref.returncode, 0, ref.stderr)
        self.assertIn(str(SOURCE) + ":59:15: ", ref.stdout)
        self.assertEqual(out, ref.stdout.replace(str(SOURCE.parent) + "/", ""))

    def test_time_does_not_depend_on_where_the_texts_differ(self):
        def times():
            code, out, err = probe("equal_timing")
            self.assertEqual(code, 0, err)
            return [float(line.split()[1]) for line in out.splitlines()]
        runs = [times() for _ in range(3)]
        first = min(r[0] for r in runs)
        last = min(r[1] for r in runs)
        same = min(r[2] for r in runs)
        slowest, fastest = max(first, last, same), min(first, last, same)
        self.assertLess(slowest, fastest * 1.5, (first, last, same))


if __name__ == "__main__":
    unittest.main()

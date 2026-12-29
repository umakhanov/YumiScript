"""std.crypto.sha1 / md5 / sha1_bytes / md5_bytes / sha256_bytes / hmac_sha256 (texts and byte lists), std.encoding.base64 / unbase64 / base64url /
unbase64url and std.system.executable: the Python reference and the native profile must print the same results and the same error texts, and the
valid results must equal Python's hashlib / hmac / base64.

The probe is tests/g2_programs/digest_probe.yus (one JSON array per line on standard input).  The compiler is built from this tree with the
bootstrap seed.  The decoder's error texts are those of CPython 3.13's binascii (the reference calls base64.b64decode(validate=True)); the
URL-safe forms take their errors from the same decoder.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_native_digest
"""
import base64
import hashlib
import hmac
import itertools
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
SOURCE = ROOT / "tests" / "g2_programs" / "digest_probe.yus"
_tmp = None
PROBE = None
VM = None


def setUpModule():
    global _tmp, PROBE, VM
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-digest-")
    work = Path(_tmp.name)
    for compiler, source, output in ((SEED, ROOT / "selfhost" / "yumic.yus", work / "stage"), (work / "stage", SOURCE, work / "probe")):
        r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))
    PROBE = str(work / "probe")
    for compiler, source, output in ((work / "stage", ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", work / "yumiscript-vm"),):
        r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))
    r = subprocess.run([str(work / "stage"), "compile", str(SOURCE), "-o", str(work / "probe.ybc")], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    VM = [str(work / "yumiscript-vm"), str(work / "probe.ybc"), "--"]


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def run_both(cases):
    data = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases).encode("utf-8")
    ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(SOURCE)], input=data, capture_output=True, timeout=900, cwd=tempfile.gettempdir())
    nat = subprocess.run([PROBE], input=data, capture_output=True, timeout=900, env={})
    assert (ref.returncode, ref.stderr) == (0, b""), ref.stderr.decode()
    assert (nat.returncode, nat.stderr) == (0, b""), nat.stderr.decode()
    a = ref.stdout.decode("utf-8").split("\n")[:-1]
    b = nat.stdout.decode("utf-8").split("\n")[:-1]
    assert len(a) == len(b) == len(cases), (len(a), len(b), len(cases))
    return a, b


class Agree(unittest.TestCase):
    def check(self, cases, expected=None):
        a, b = run_both(cases)
        for case, x, y in zip(cases, a, b):
            self.assertEqual(x, y, str(case)[:200])
        if expected is not None:
            for case, x, want in zip(cases, a, expected):
                self.assertEqual(json.loads(x), want, str(case)[:200])
        return a

    def test_digests_of_texts(self):
        rng = random.Random(1)
        texts = ["", "abc", "a" * 55, "a" * 56, "a" * 63, "a" * 64, "a" * 65, "é日本語😀", "x" * 1000, "The quick brown fox jumps over the lazy dog"]
        texts += ["".join(rng.choice("abcé日 \n\0") for _ in range(rng.randint(0, 200))) for _ in range(60)]
        cases = [[f, t] for t in texts for f in ("sha1", "md5", "sha256")]
        expected = [hashlib.new(f, t.encode()).hexdigest() for t in texts for f in ("sha1", "md5", "sha256")]
        self.check(cases, expected)

    def test_digests_of_byte_lists(self):
        rng = random.Random(2)
        lengths = [0, 1, 3, 54, 55, 56, 57, 63, 64, 65, 119, 120, 127, 128, 129, 300, 1000, 5000]
        blobs = [[rng.randrange(256) for _ in range(n)] for n in lengths] + [[0] * 70, [255] * 130]
        algos = ("sha1", "md5", "sha256")
        cases = [[a + "_bytes", blob] for blob in blobs for a in algos]
        expected = [hashlib.new(a, bytes(blob)).hexdigest() for blob in blobs for a in algos]
        self.check(cases, expected)

    def test_known_vectors(self):
        self.check([["sha1", "abc"], ["md5", ""], ["md5", "The quick brown fox jumps over the lazy dog"], ["sha1", ""]],
                   ["a9993e364706816aba3e25717850c26c9cd0d89d", "d41d8cd98f00b204e9800998ecf8427e", "9e107d9d372bb6826bd81d3542a419d6",
                    "da39a3ee5e6b4b0d3255bfef95601890afd80709"])

    def test_wrong_argument_kinds_and_bad_bytes(self):
        bad = [None, 5, True, 1.5, [1, 2], {"a": 1}]
        cases = [[f, v] for f in ("sha1", "md5", "sha256") for v in bad]
        cases += [[f + "_bytes", v] for f in ("sha1", "md5", "sha256") for v in ["text", None, 5, {"a": 1}, [256], [-1], [1.5], [True], ["a"], [[1]], [None]]]
        a = self.check(cases)
        self.assertTrue(all(x.startswith("error: ") for x in a))

    def test_hmac_texts_and_byte_lists(self):
        rng = random.Random(3)
        keys = ["", "key", "k" * 64, "k" * 65, "é" * 50, "K" * 200]
        messages = ["", "msg", "m" * 100, "日本語"]
        cases, expected = [], []
        for k in keys:
            for m in messages:
                for kk, mm in ((k, m), (list(k.encode()), m), (k, list(m.encode())), (list(k.encode()), list(m.encode()))):
                    cases.append(["hmac", kk, mm])
                    expected.append(hmac.digest(k.encode(), m.encode(), "sha256").hex())
        for _ in range(30):
            k = bytes(rng.randrange(256) for _ in range(rng.randint(0, 150)))
            m = bytes(rng.randrange(256) for _ in range(rng.randint(0, 300)))
            cases.append(["hmac", list(k), list(m)])
            expected.append(hmac.digest(k, m, "sha256").hex())
        self.check(cases, expected)

    def test_hmac_errors(self):
        cases = [["hmac", None, "x"], ["hmac", "k", 5], ["hmac", 5, 5], ["hmac", [256], "x"], ["hmac", "k", [1, "a"]], ["hmac", "k", [True]], ["hmac", {"a": 1}, "x"]]
        a = self.check(cases)
        self.assertTrue(all(x.startswith("error: ") for x in a))

    def test_base64_round_trips(self):
        rng = random.Random(4)
        blobs = [[rng.randrange(256) for _ in range(n)] for n in list(range(0, 40)) + [100, 255, 256, 1000]] + [[251, 255, 254], [250, 63, 62]]
        cases, expected = [], []
        for blob in blobs:
            raw = bytes(blob)
            std = base64.b64encode(raw).decode()
            url = base64.urlsafe_b64encode(raw).decode().rstrip("=")
            cases += [["base64", blob], ["base64url", blob], ["unbase64", std], ["unbase64url", url], ["unbase64url", std.replace("+", "-").replace("/", "_")]]
            expected += [std, url, blob, blob, blob]
        self.check(cases, expected)

    def test_base64_decoder_errors_follow_binascii(self):
        cases = []
        for length in range(0, 7):
            for t in itertools.product("AQ=! ", repeat=length):
                cases.append(["unbase64", "".join(t)])
        rng = random.Random(5)
        for _ in range(1500):
            cases.append(["unbase64", "".join(rng.choice("AQgz09+/=-_! \n") for _ in range(rng.randint(0, 14)))])
        cases += [["unbase64", v] for v in (None, 5, [1], True, "é", "QQ==é", "QUJD\n")]
        a = self.check(cases)
        self.assertTrue(any("Incorrect padding" in x for x in a))
        self.assertTrue(any("Excess data after padding" in x for x in a))
        self.assertTrue(any("number of data characters" in x for x in a))
        self.assertTrue(any("Leading padding" in x for x in a))

    def test_base64url_decoder_errors(self):
        cases = []
        for length in range(0, 6):
            for t in itertools.product("A-_+/=!", repeat=length):
                cases.append(["unbase64url", "".join(t)])
        cases += [["unbase64url", v] for v in (None, 5, [1], "é", "QQ", "QQ=", "QQ==", "Q", "QUJDR", "a+b", "a/b")]
        a = self.check(cases)
        self.assertIn('[65]', a[cases.index(["unbase64url", "QQ"])])

    def test_base64_encoder_errors(self):
        cases = [[f, v] for f in ("base64", "base64url") for v in ["text", None, 5, {"a": 1}, [256], [-1], [1.5], [True], ["a"], [[1]]]]
        a = self.check(cases)
        self.assertTrue(all(x.startswith("error: ") for x in a))

    def test_executable_is_a_path(self):
        self.check([["executable"]], [True])
        out = subprocess.run([PROBE], input=b'["executable"]\n', capture_output=True, env={}).stdout
        self.assertEqual(out, b"true\n")


class VmAgrees(unittest.TestCase):
    """the YumiScript VM (yumiscript-vm) runs the same probe: the valid cases and the errors it shares with the reference"""

    def test_valid_results_and_shared_errors(self):
        rng = random.Random(7)
        cases = []
        for n in (0, 1, 55, 56, 64, 65, 200):
            blob = [rng.randrange(256) for _ in range(n)]
            cases += [["sha1_bytes", blob], ["md5_bytes", blob], ["sha256_bytes", blob], ["base64", blob], ["base64url", blob],
                      ["hmac", blob, blob], ["hmac", "k", blob], ["hmac", blob, "m"],
                      ["unbase64", base64.b64encode(bytes(blob)).decode()], ["unbase64url", base64.urlsafe_b64encode(bytes(blob)).decode().rstrip("=")]]
        cases += [["sha1", "abc"], ["md5", "é日本語"], ["sha1_bytes", [256]], ["md5_bytes", "text"], ["base64url", [1.5]],
                  ["unbase64url", "a+b"], ["unbase64url", "QQ=="], ["unbase64url", "Q"], ["unbase64url", "QQ==="], ["executable"]]
        data = "".join(json.dumps(c) + "\n" for c in cases).encode()
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(SOURCE)], input=data, capture_output=True, timeout=600, cwd=tempfile.gettempdir())
        vm = subprocess.run(VM, input=data, capture_output=True, timeout=600, env={})
        self.assertEqual((vm.returncode, vm.stderr), (0, b""))
        a, b = ref.stdout.decode().split("\n")[:-1], vm.stdout.decode().split("\n")[:-1]
        self.assertEqual(len(a), len(b))
        for case, x, y in zip(cases, a, b):
            self.assertEqual(x, y, str(case)[:120])


class SystemExecutable(unittest.TestCase):
    def test_native_returns_the_path_of_the_running_file(self):
        src = Path(_tmp.name) / "exe.yus"
        src.write_text("import std.system as system\nprint(system.executable())\n")
        exe = Path(_tmp.name) / "exe-prog"
        r = subprocess.run([str(Path(_tmp.name) / "stage"), "build", str(src), "-o", str(exe), "--profile=v3"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = subprocess.run([str(exe)], capture_output=True, text=True, env={}, cwd="/")
        self.assertEqual(out.stdout.strip(), os.path.realpath(exe))
        link = Path(_tmp.name) / "exe-link"
        os.symlink(exe, link)
        out = subprocess.run([str(link)], capture_output=True, text=True, env={}, cwd="/")
        self.assertEqual(out.stdout.strip(), os.path.realpath(exe))
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True)
        self.assertEqual(ref.stdout.strip(), os.path.realpath(sys.executable))


if __name__ == "__main__":
    unittest.main()

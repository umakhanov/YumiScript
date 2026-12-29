"""Native programs on an x86-64 processor without SHA, SSE4 and AVX: the slower paths give the same results, and no other new instruction is used.

`qemu-x86_64 -cpu qemu64,...` plays the old processor; an instruction that it lacks ends the program with signal 4.  YUMI_QEMU_X86_64 names qemu when it is not in PATH.

Run:  cd tests && python3 -m unittest test_native_old_processor
"""
import hashlib
import hmac
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
QEMU = os.environ.get("YUMI_QEMU_X86_64") or shutil.which("qemu-x86_64-static") or shutil.which("qemu-x86_64")
OLD = "qemu64,-sha-ni,-pni,-ssse3,-sse4.1,-sse4.2,-sse4a,-avx,-avx2,-bmi1,-bmi2,-popcnt,-abm,-aes,-pclmulqdq"
FIXTURES = ("value_methods", "ranges_and_names", "error_kinds", "contracts_in_place")
DIGESTS = """import std.crypto as crypto
for n in [0, 1, 55, 56, 63, 64, 65, 119, 128, 1000, 100000] {
    let text = "q" * n
    print(crypto.sha256(text), crypto.hmac_sha256("key", text))
}
print(crypto.pbkdf2_hmac_sha256("password", "salt", 1000, 32))
"""


@unittest.skipUnless(QEMU, "no qemu-x86_64")
class OldProcessorTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def both(self, source, name):
        out = os.path.join(self.dir.name, name)
        built = subprocess.run([YUMIC, "build", str(source), "-o", out, "--profile=v3"], capture_output=True, text=True, timeout=200)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        new = subprocess.run([out], capture_output=True, text=True, timeout=200)
        old = subprocess.run([QEMU, "-cpu", OLD, out], capture_output=True, text=True, timeout=600)
        self.assertEqual((old.returncode, old.stdout), (new.returncode, new.stdout), old.stderr)
        return old.stdout

    def test_digests(self):
        source = Path(self.dir.name, "d.yus")
        source.write_text(DIGESTS, encoding="utf-8")
        want = []
        for n in (0, 1, 55, 56, 63, 64, 65, 119, 128, 1000, 100000):
            text = b"q" * n
            want.append(hashlib.sha256(text).hexdigest() + " " + hmac.new(b"key", text, hashlib.sha256).hexdigest())
        want.append(hashlib.pbkdf2_hmac("sha256", b"password", b"salt", 1000, 32).hex())
        self.assertEqual(self.both(source, "d").split("\n")[:-1], want)

    def test_fixtures(self):
        for name in FIXTURES:
            with self.subTest(name):
                self.assertTrue(self.both(ROOT / "tests" / "fixtures" / (name + ".yus"), name))

    def test_the_compiler_itself(self):
        source = ROOT / "tests" / "fixtures" / "value_methods.yus"
        made = []
        for run in ([], [QEMU, "-cpu", OLD]):
            out = Path(self.dir.name, "c%d" % len(made))
            r = subprocess.run([*run, YUMIC, "build", str(source), "-o", str(out), "--profile=v3"], capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            made.append(out.read_bytes())
        self.assertEqual(made[0], made[1])


if __name__ == "__main__":
    unittest.main()

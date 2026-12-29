"""platform/install.sh (macOS / Linux release installer) and platform/verify_sums.py, run against a release ZIP built by scripts/release.py.

POSIX only (the installer is a shell script).  Network: none.  On Windows these tests do not apply (scripts/install_user.py is the Windows path,
not covered here).
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from yumiscript_core.version import VERSION
import unittest
import zipfile

from _support import ROOT, applicable, host_is_linux_x86_64

INSTALL = ROOT / "platform" / "install.sh"
VERIFY = ROOT / "platform" / "verify_sums.py"
POSIX = os.name == "posix"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Release:
    """A scratch directory with a real release ZIP and its SHA256SUMS."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="yumiscript-install-"))
        self.zip = self.dir / ("YumiScript-%s.zip" % VERSION)
        subprocess.run([sys.executable, str(ROOT / "scripts" / "release.py"), str(self.zip)], check=True, capture_output=True, cwd=ROOT)
        self.sums = self.dir / "SHA256SUMS"
        self.write_sums()
        self.prefix, self.bin = self.dir / "prefix", self.dir / "bin"

    def write_sums(self):
        self.sums.write_text(f"{sha256(self.zip)}  {self.zip.name}\n")

    def install(self, *args, env=None, zip=None):
        return subprocess.run(["sh", str(INSTALL), "--prefix", str(self.prefix), "--bin", str(self.bin), *args, str(zip or self.zip)],
                              capture_output=True, text=True, timeout=300, env=env)

    def installed(self):
        return self.prefix.exists() and any(p.name.startswith("yumiscript-") for p in self.prefix.iterdir())

    def cleanup(self):
        shutil.rmtree(self.dir, True)


@unittest.skipUnless(POSIX, "POSIX shell installer")
class Installer(unittest.TestCase):
    def setUp(self):
        self.rel = Release()
        self.addCleanup(self.rel.cleanup)

    def test_install_runs_hello_with_every_available_hash_tool(self):
        for hasher, program in (("sha256sum", "sha256sum"), ("shasum", "shasum"), ("openssl", "openssl"), ("python", "python3")):
            if shutil.which(program) is None:
                continue
            with self.subTest(hasher=hasher):
                shutil.rmtree(self.rel.prefix, True)
                shutil.rmtree(self.rel.bin, True)
                done = self.rel.install(env=dict(os.environ, YUMI_INSTALL_HASHER=hasher))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("sha256 ok", done.stdout)
                ran = subprocess.run([str(self.rel.bin / "yumiscript"), "run", str(ROOT / "examples" / "hello.yus")], capture_output=True, text=True)
                self.assertEqual(ran.stdout.splitlines()[0], "Hello, YumiScript!")

    def test_native_compiler_only_on_linux_x86_64(self):
        done = self.rel.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        if host_is_linux_x86_64():
            self.assertTrue((self.rel.bin / "yumic").exists())
            out = self.rel.dir / "hello"
            built = subprocess.run([str(self.rel.bin / "yumic"), "build", str(ROOT / "examples" / "hello.yus"), "-o", str(out), "--profile=v3"], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            self.assertEqual(subprocess.run([str(out)], capture_output=True, text=True).stdout.splitlines()[0], "Hello, YumiScript!")
        else:
            self.assertFalse((self.rel.bin / "yumic").exists())
            self.assertIn("native compiler: not installed", done.stdout)

    def test_works_without_unzip(self):
        applicable(self, sys.platform.startswith("linux"), "builds a restricted PATH from Linux tool names")
        stubs = self.rel.dir / "tools"
        stubs.mkdir()
        for name in ("sh", "awk", "basename", "dirname", "mktemp", "mkdir", "mv", "rm", "chmod", "ln", "uname", "sed", "cat", "head", "sha256sum", "python3", "env"):
            found = shutil.which(name, path="/usr/bin:/bin") or shutil.which(name)
            if found:
                os.symlink(found, stubs / name)
        env = {"PATH": str(stubs), "HOME": str(self.rel.dir)}
        done = self.rel.install(env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        if host_is_linux_x86_64():      # no unzip: the executable bit of the bundled compiler is restored by the installer
            self.assertTrue(os.access(self.rel.bin / "yumic", os.X_OK))

    def test_tampered_zip_is_rejected_and_nothing_is_installed(self):
        data = bytearray(self.rel.zip.read_bytes())
        data[len(data) // 2] ^= 0x01
        self.rel.zip.write_bytes(bytes(data))
        done = self.rel.install()
        self.assertEqual(done.returncode, 3)
        self.assertIn("mismatch", done.stderr)
        self.assertFalse(self.rel.installed())
        self.assertFalse((self.rel.bin / "yumiscript").exists())

    def test_missing_or_unlisted_checksum(self):
        self.rel.sums.unlink()
        done = self.rel.install()
        self.assertEqual(done.returncode, 3)
        self.assertFalse(self.rel.installed())
        self.rel.sums.write_text("0" * 64 + "  other.zip\n")
        done = self.rel.install()
        self.assertEqual(done.returncode, 3)
        self.assertIn("not listed", done.stderr)
        done = self.rel.install("--no-verify")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("verification skipped", done.stderr)

    def test_existing_installation_and_launcher_are_not_overwritten(self):
        self.assertEqual(self.rel.install().returncode, 0)
        target = next(self.rel.prefix.glob("yumiscript-*"))
        marker = target / "KEEP"
        marker.write_text("x")
        done = self.rel.install()
        self.assertEqual(done.returncode, 4)
        self.assertIn("already exists", done.stderr)
        self.assertTrue(marker.exists())
        shutil.rmtree(target)
        done = self.rel.install()           # launcher is still there
        self.assertEqual(done.returncode, 4)
        self.assertFalse(target.exists())
        self.assertEqual(self.rel.install("--force").returncode, 0)

    def test_zip_with_entries_outside_the_package_is_refused_even_with_valid_sum(self):
        for bad in ("../evil.txt", "/abs/evil.txt", "other/evil.txt"):
            with self.subTest(entry=bad):
                evil = self.rel.dir / "YumiScript-9.9.9.zip"
                with zipfile.ZipFile(evil, "w") as z:
                    z.writestr("yumiscript/yumiscript.py", "print(1)")
                    z.writestr("yumiscript/yumiscript_core/version.py", 'VERSION = "9.9.9"')
                    z.writestr(bad, "x")
                self.rel.sums.write_text(f"{sha256(evil)}  {evil.name}\n")
                done = self.rel.install(zip=evil)
                self.assertEqual(done.returncode, 4)
                self.assertFalse(self.rel.installed())
                self.assertFalse((self.rel.dir.parent / "evil.txt").exists())

    def test_hash_in_sums_may_be_uppercase_and_star_marked(self):
        self.rel.sums.write_text(f"{sha256(self.rel.zip).upper()} *{self.rel.zip.name}\n")
        self.assertEqual(self.rel.install().returncode, 0)


class VerifySums(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="yumiscript-sums-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "a.bin").write_bytes(b"alpha")
        (self.dir / "b.bin").write_bytes(b"beta")

    def run_verify(self):
        return subprocess.run([sys.executable, str(VERIFY), str(self.dir / "SHA256SUMS")], capture_output=True, text=True)

    def test_ok_mismatch_missing_unlisted(self):
        (self.dir / "extra.txt").write_text("e")
        (self.dir / "SHA256SUMS").write_text(f"{sha256(self.dir / 'a.bin')}  a.bin\n{sha256(self.dir / 'b.bin')}  b.bin\n")
        done = self.run_verify()
        self.assertEqual(done.returncode, 0)
        self.assertIn("UNLISTED  extra.txt", done.stdout)
        (self.dir / "b.bin").write_bytes(b"BETA")
        self.assertEqual(self.run_verify().returncode, 1)
        self.assertIn("MISMATCH  b.bin", self.run_verify().stdout)
        (self.dir / "b.bin").unlink()
        self.assertIn("MISSING   b.bin", self.run_verify().stdout)

    def test_refuses_paths_and_garbage(self):
        for line in (f"{'a' * 64}  ../x\n", f"{'a' * 64}  sub/x\n", "not a sum\n", ""):
            with self.subTest(line=line):
                (self.dir / "SHA256SUMS").write_text(line)
                self.assertEqual(self.run_verify().returncode, 2)


if __name__ == "__main__":
    unittest.main()

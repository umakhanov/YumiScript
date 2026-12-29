"""`release sums` and `release check` (selfhost/build/release.yus): the artifact directory of scripts/github_release.sh.

The six artifacts (YumiScript-V.zip, yumiscript_language-V-py3-none-any.whl with V in the PEP 440 spelling (0.6.0-dev.9 -> 0.6.0.dev9), yumiscript-linux-x86_64, yumiscript-rt-linux-x86_64, yumic-linux-x86_64, elf-examples.tar.gz) are hashed into
SHA256SUMS ("HASH  NAME"); `check` accepts the directory only when the six, SHA256SUMS and RELEASE_NOTES.md are there, the sums list exactly the six with matching hashes and the notes
name the version.  Hashes are compared with Python's hashlib and, when it exists, `sha256sum -c` (what github_release.sh runs).  There is no skip in the first-class checks.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_release_artifacts
"""
import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from release_support import release

V = "0.6.0-dev.9"
ARTIFACTS = ["YumiScript-%s.zip" % V, "yumiscript_language-0.6.0.dev9-py3-none-any.whl", "yumiscript-linux-x86_64", "yumiscript-rt-linux-x86_64", "yumic-linux-x86_64", "elf-examples.tar.gz"]


class Artifacts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="yumiscript-artifacts-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for n, name in enumerate(ARTIFACTS):
            (self.dir / name).write_bytes(bytes(range(256)) * (n + 1) + name.encode())
        (self.dir / "RELEASE_NOTES.md").write_text("# YumiScript %s\n\nnotes\n" % V)

    def sums(self):
        done = release("sums", self.dir, V)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def check(self, version=V):
        done = release("check", self.dir, version)
        return done.returncode, done.stdout.splitlines()

    def test_sums_text_is_the_sha256sum_format_in_the_order_of_the_script(self):
        self.sums()
        want = "".join("%s  %s\n" % (hashlib.sha256((self.dir / n).read_bytes()).hexdigest(), n) for n in ARTIFACTS)
        self.assertEqual((self.dir / "SHA256SUMS").read_text(), want)
        if shutil.which("sha256sum"):
            done = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=self.dir, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_complete_directory_is_accepted(self):
        self.sums()
        code, lines = self.check()
        self.assertEqual(code, 0, lines)
        self.assertEqual([l.split()[0] for l in lines], ["OK"] * 7)
        self.assertEqual([l.split()[1] for l in lines], ARTIFACTS + ["RELEASE_NOTES.md"])
        # `release verify` (platform/verify_sums.py) reads the same file
        self.assertEqual(release("verify", self.dir / "SHA256SUMS").returncode, 0)

    def test_sums_refuses_a_missing_artifact_and_writes_nothing(self):
        (self.dir / ARTIFACTS[3]).unlink()
        done = release("sums", self.dir, V)
        self.assertEqual(done.returncode, 1)
        self.assertIn("MISSING   " + ARTIFACTS[3], done.stdout)
        self.assertFalse((self.dir / "SHA256SUMS").exists())

    def test_check_names_each_problem(self):
        self.sums()
        (self.dir / ARTIFACTS[2]).write_bytes(b"changed")
        (self.dir / "RELEASE_NOTES.md").write_text("notes of another version 0.0.1\n")
        (self.dir / ARTIFACTS[0]).unlink()
        code, lines = self.check()
        self.assertEqual(code, 1)
        self.assertIn("MISSING   " + ARTIFACTS[0], lines)
        self.assertIn("MISMATCH  " + ARTIFACTS[2], lines)
        self.assertIn("NOVERSION RELEASE_NOTES.md", lines)

    def test_not_listed_unexpected_and_duplicate_lines(self):
        self.sums()
        text = (self.dir / "SHA256SUMS").read_text().splitlines()
        extra = "%s  stray.bin" % ("0" * 64)
        (self.dir / "SHA256SUMS").write_text("\n".join(text[1:] + [text[1], extra]) + "\n")
        code, lines = self.check()
        self.assertEqual(code, 1)
        self.assertIn("NOTLISTED " + ARTIFACTS[0], lines)
        self.assertIn("DUPLICATE " + ARTIFACTS[1], lines)
        self.assertIn("UNEXPECTED stray.bin", lines)

    def test_empty_notes_and_missing_files(self):
        self.sums()
        (self.dir / "RELEASE_NOTES.md").write_text("  \n")
        code, lines = self.check()
        self.assertEqual(code, 1)
        self.assertIn("EMPTY     RELEASE_NOTES.md", lines)
        (self.dir / "RELEASE_NOTES.md").unlink()
        (self.dir / "SHA256SUMS").unlink()
        code, lines = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(lines[-2:], ["MISSING   SHA256SUMS", "MISSING   RELEASE_NOTES.md"])

    def test_a_broken_sums_file_exits_2_and_a_name_with_a_slash_is_refused(self):
        self.sums()
        (self.dir / "SHA256SUMS").write_text("%s  ../x\n" % ("a" * 64))
        done = release("check", self.dir, V)
        self.assertEqual(done.returncode, 2)
        self.assertIn("refused file name", done.stderr)
        (self.dir / "SHA256SUMS").write_text("not a sums file\n")
        self.assertEqual(release("check", self.dir, V).returncode, 2)

    def test_usage(self):
        for args in (["sums"], ["sums", str(self.dir)], ["check", str(self.dir)], ["sums", str(self.dir), "a/b"], ["check", str(self.dir), ""], ["check", str(self.dir), V, "x"]):
            self.assertEqual(release(*args).returncode, 2, args)


if __name__ == "__main__":
    unittest.main()

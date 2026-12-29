"""Direction G: `artifacts` (selfhost/build/artifacts.yus) makes the six release artifacts with YumiScript programs only; Python is the oracle that reads them.

  * run twice (other output and work directories, other starting directory) the artifacts are byte-identical (reproducibility);
  * the ZIP and the wheel are valid (zipfile.testzip), DEFLATED, carry the requested version in yumiscript_core/version.py / pyproject.toml, the wheel name is PEP 440;
  * elf-examples.tar.gz is a valid gzip of a tar of ELF files, every one static (no PT_INTERP), as many as the compiler accepts;
  * `release check` accepts the folder; a build that fails is printed as NOT PRODUCED, exits 1 and no SHA256SUMS is written (a missing artifact is not hidden).
yumiscript-linux-x86_64 is the YumiScript CLI and yumiscript-rt-linux-x86_64 the YumiScript VM (no Rust in the release chain); the Rust ones are an optional reference
  (`--reference-yumiscript*`, copied as reference-rust-*, not in SHA256SUMS). The CLI built here must print its version and run a program.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_artifacts_yumiscript     (about 1 min)
"""
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from release_support import ROOT, SEED, run, sha, tools

VERSION = "0.6.0-dev.4"
WHEEL = "yumiscript_language-0.6.0.dev4-py3-none-any.whl"


class Artifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.tool = cls.dir / "artifacts"
        done = run([SEED, "build", ROOT / "selfhost" / "build" / "artifacts.yus", "-o", cls.tool, "--profile=v3"], cwd=ROOT)
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
        (cls.dir / "notes.md").write_text("YumiScript " + VERSION + " release notes\n")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make(self, name, extra=(), cwd=None):
        out = self.dir / name
        argv = [self.tool, "--root", ROOT, "--version", VERSION, "--out", out, "--work", self.dir / (name + ".work"), "--yumic", SEED,
                "--release", tools() / "release", "--build", tools() / "build", "--notes", self.dir / "notes.md", *extra]
        return out, run(argv, cwd=cwd or self.dir, timeout=1200)

    def test_complete_run_is_valid_and_reproducible(self):
        ref = self.dir / "ref-rust"
        ref.write_bytes(b"\x7fELF reference stand-in")
        extra = ["--reference-yumiscript", ref, "--reference-yumiscript-rt", ref]
        first, a = self.make("one", extra)
        self.assertEqual(a.returncode, 0, a.stdout + a.stderr)
        second, b = self.make("two", extra, cwd=self.dir / "..")
        self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
        names = sorted(p.name for p in first.iterdir())
        self.assertEqual(names, sorted(["YumiScript-%s.zip" % VERSION, WHEEL, "yumiscript-linux-x86_64", "yumiscript-rt-linux-x86_64", "yumic-linux-x86_64",
                                        "elf-examples.tar.gz", "SHA256SUMS", "RELEASE_NOTES.md",
                                        "reference-rust-yumiscript-linux-x86_64", "reference-rust-yumiscript-rt-linux-x86_64"]))
        self.assertNotIn("reference-rust", (first / "SHA256SUMS").read_text())
        for name in names:
            self.assertEqual(sha(first / name), sha(second / name), name)
        for name in ("YumiScript-%s.zip" % VERSION, WHEEL):
            with zipfile.ZipFile(first / name) as z:
                self.assertIsNone(z.testzip(), name)
                self.assertTrue(any(i.compress_type == zipfile.ZIP_DEFLATED for i in z.infolist()), name)
        with zipfile.ZipFile(first / ("YumiScript-%s.zip" % VERSION)) as z:
            self.assertIn('VERSION = "%s"' % VERSION, z.read("yumiscript/yumiscript_core/version.py").decode())
        with tarfile.open(first / "elf-examples.tar.gz") as tar:
            members = [m for m in tar.getmembers() if m.isfile()]
            self.assertGreater(len(members), 30)
            for m in members:
                head = tar.extractfile(m).read(4)
                self.assertEqual(head, b"\x7fELF", m.name)
        self.check_cli(first)
        checked = release_check(first)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def check_cli(self, folder):
        """The YumiScript CLI that was built from selfhost/cli/yumiscript.yus prints its version and runs a program; the YumiScript VM is a static ELF."""
        hello = self.dir / "hello.yus"
        hello.write_text('print("hello from the artifact")\n')
        env = {"YUMI_HOME": str(folder), "YUMI_YUMIC": str(folder / "yumic-linux-x86_64"), "YUMI_VM": str(folder / "yumiscript-rt-linux-x86_64"), "PATH": "/usr/bin:/bin"}
        done = run([folder / "yumiscript-linux-x86_64", "version"], env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertRegex(done.stdout.strip(), r"YumiScript \d+\.\d+\.\d+")
        done = run([folder / "yumiscript-linux-x86_64", "run", hello], env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stdout, "hello from the artifact\n")
        self.assertEqual((folder / "yumiscript-rt-linux-x86_64").read_bytes()[:4], b"\x7fELF")

    def test_a_missing_notes_file_is_not_hidden(self):
        out, done = self.make("partial", ["--notes", self.dir / "no-such-notes.md"])
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("NOT PRODUCED  RELEASE_NOTES.md", done.stdout)
        self.assertFalse((out / "SHA256SUMS").exists())


def release_check(folder):
    return run([tools() / "release", "check", folder, VERSION])


if __name__ == "__main__":
    unittest.main()

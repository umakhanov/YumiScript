"""AArch64 breadth (round 3): the tools that run a larger corpus and stage G's own suites against `--target=aarch64-linux` builds under qemu.

The FULL runs take hours on 2 vCPUs and are done by hand (numbers in docs/PLATFORMS.md, section 6.4):
    python3 platform/a64_corpus.py --report FILE                      all 375 tracked programs: x86-64 native vs AArch64 under qemu, stdout/stderr/status compared
    python3 platform/a64_run_suite.py test_native_json ...            stage G suites (tests/test_native_*.py) with the compiler replaced by the AArch64 target
Here: a deterministic sample of the corpus (every 12th program: about 30 files) must show no mismatch, the harness must actually detect a difference (negative control: a program
whose output depends on the CPU is compared and reported), and three cheap stage G suites must pass through the harness (proving that the shim and the binfmt handler work).
Needs bootstrap/yumic-seed, qemu-aarch64-static, and for the suites an unprivileged user namespace (or root) with binfmt_misc support.  A skip is not a pass."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from _support import ROOT, applicable, compiler, host_is_linux_x86_64, require, tool

CORPUS = ROOT / "platform" / "a64_corpus.py"
SUITE = ROOT / "platform" / "a64_run_suite.py"


def need(test):
    applicable(test, host_is_linux_x86_64(), "the seed compiler is a Linux x86-64 ELF")
    require(test, compiler() is not None, "native compiler not found")
    require(test, tool("qemu-aarch64-static") is not None, "qemu-aarch64-static missing (platform/fetch_test_tools.sh)")


class Corpus(unittest.TestCase):
    def test_a_sample_of_the_corpus_has_no_mismatch(self):
        need(self)
        listing = subprocess.run([sys.executable, str(CORPUS), "--list-only"], capture_output=True, text=True, check=True).stdout.split()
        self.assertGreater(len(listing), 300, "the corpus has shrunk: " + str(len(listing)))
        sample = listing[::12]
        report = Path(tempfile.mkdtemp(prefix="yumiscript-corpus-")) / "report.txt"
        done = subprocess.run([sys.executable, str(CORPUS), "--report", str(report), "--timeout", "10", *sample], capture_output=True, text=True, timeout=1500)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-1000:])
        text = report.read_text()
        self.assertNotIn("\nmismatch ", text)
        matches = sum(1 for line in text.splitlines() if line.startswith("match "))
        self.assertGreaterEqual(matches, len(sample) // 2, text[:3000])

    def test_the_comparison_detects_a_difference(self):
        """A program whose output differs between the two builds must be reported as a mismatch (and make the tool exit 1): the check is not vacuous."""
        need(self)
        probe = Path(tempfile.mkdtemp(prefix="yumiscript-corpus-")) / "cpu_dependent.yus"
        # the program reads its own ELF header: e_machine is 62 for the x86-64 build and 183 for the AArch64 build (qemu shows the guest file as /proc/self/exe)
        probe.write_text('import std.files as files\nlet header = files.read_bytes("/proc/self/exe")\nprint(header[18])\n')
        done = subprocess.run([sys.executable, str(CORPUS), "--timeout", "10", str(probe)], capture_output=True, text=True, timeout=300, cwd=ROOT,
                              env={"PATH": "/usr/bin:/bin", "YUMI_PLATFORM_TOOLS": str(Path(tool("qemu-aarch64-static")).parent.parent)})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("mismatch", done.stdout)


class StageGSuites(unittest.TestCase):
    def test_cheap_stage_g_suites_pass_against_the_aarch64_target(self):
        need(self)
        probe = subprocess.run(["unshare", "-Urm", "true"], capture_output=True)
        require(self, probe.returncode == 0 or __import__("os").getuid() == 0, "needs an unprivileged user namespace or root for the binfmt handler")
        done = subprocess.run([sys.executable, str(SUITE), "-v", "test_native_sets", "test_native_localtypes", "test_native_unions",
                               "test_native_v3.V3LibraryTests.test_repeated_growth_reuses_memory"], capture_output=True, text=True, timeout=900, cwd=ROOT / "tests")
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        ran = __import__("re").search(r"Ran (\d+) tests", done.stderr)
        self.assertIsNotNone(ran, done.stderr[-2000:])
        self.assertGreaterEqual(int(ran.group(1)), 8, done.stderr[-2000:])  # the suites it names had 8 tests when this was written; they only grow
        self.assertNotIn("skipped", done.stderr.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()

"""Stage G, round 18 (ROADMAP G criteria 1 and 7): the independence proof, selfhost/build/independence.yus, run for real.

The tool builds an EMPTY root file system (the seed compiler, the source tree of the release inventory, the driver itself; no shell, libc, coreutils, Python, Rust, gcc, go), enters it
with chroot and an empty environment and builds the six tools, runs the fixed point, the .yus tests, the release verification and the tools on a project there.  This test runs it once
(--quick: the fixed point without the example corpus) and checks the generated report; it needs root and a chroot program, otherwise every test here is SKIPPED with that reason (never passed).
It is evidence about the listed steps, not a claim of stage G.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_independence_yumiscript
"""
import datetime
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOL = None
RUN = None


def build(compiler, source, output):
    done = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, done.stdout, done.stderr))


def why_not():
    if not sys.platform.startswith("linux"):
        return "the isolated run needs Linux"
    if os.geteuid() != 0:
        return "chroot needs root (run as root to execute the independence proof)"
    if not shutil.which("chroot"):
        return "no chroot program on this host"
    return None


def setUpModule():
    global _tmp, TOOL, RUN
    if why_not():
        return
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-indep-test-")
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    TOOL = Path(_tmp.name) / "independence"
    build(stage, ROOT / "selfhost" / "build" / "independence.yus", TOOL)
    report = Path(_tmp.name) / "report.md"
    # Match the full YumiScript isolation harness budget for the complete tree.
    done = subprocess.run([str(TOOL), "--root", str(ROOT), "--out", str(report), "--work", str(Path(_tmp.name) / "work")], capture_output=True, text=True, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}, timeout=7800)
    RUN = {"code": done.returncode, "out": done.stdout, "err": done.stderr, "report": report.read_text() if report.exists() else ""}


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


class IndependenceTests(unittest.TestCase):
    def setUp(self):
        reason = why_not()
        if reason:
            self.skipTest(reason)

    def test_every_check_passes_and_the_report_says_so(self):
        failed = [line for line in RUN["report"].splitlines() if line.startswith("- FAIL")]
        self.assertEqual(failed, [], RUN["out"][-3000:])
        self.assertEqual(RUN["code"], 0, RUN["out"][-3000:] + RUN["err"])
        self.assertIn("Result: ALL CHECKS PASSED.", RUN["report"])
        self.assertIn("not a claim of stage G", RUN["report"])
        self.assertEqual(RUN["report"].count("- PASS"), RUN["out"].count("- PASS"))

    def test_the_zip_and_the_wheel_are_read_back_by_yumiscript_not_left_unmeasured(self):
        report = RUN["report"]
        self.assertNotIn("reading the ZIP and the wheel back", report)
        for text in ("- PASS  the wheel is read back by YumiScript (`release zipcheck`", "- PASS  the source ZIP is read back by YumiScript", "- PASS  the deflated ZIP of /src is read back and equals the tree",
                     "- PASS  `release unzip` extracts the wheel", "- PASS  a wheel with one damaged byte is refused"):
            self.assertIn(text, report + RUN["out"])
        self.assertRegex(report, r"zipcheck /out/art1/\S+\.whl: \d+ members \(\d+ deflated, \d+ stored\), \d+ bytes read back, 0 problems")

    def test_the_report_covers_steps_a_to_f(self):
        report = RUN["report"]
        for heading in ("### (a0) fail-closed", "negative control: a tree whose imports are missing is refused", "not followed, by design (VM corpus cases whose imports are missing on purpose): selfhost/vm/corpus/s6_missing.yus, selfhost/vm/corpus/s6_badpath.yus", "### (a) the six tools", "### (b) the build tools, and the fixed point", "### (c) the .yus test programs", "### (d) the release steps", "### (e) the built tools on a project",
                        "### (f) what was run", "## The isolated root file system", "## What the FULL release still needs from outside this chain"):
            self.assertIn(heading, report)
        for needle in ("`yumiscript dist /src -o /w/dist` builds all six tools", "s0 == s1 == s2 == s3", "`release verify` accepts it", "negative control: a SHA256SUMS with one wrong hash is refused",
                       "yumiscript fmt is idempotent", "yumiscript test runs the project's tests", "`release zip` writes the source ZIP", "has no PT_INTERP and no PT_DYNAMIC"):
            self.assertIn(needle, report)

    def test_the_root_file_system_holds_nothing_foreign(self):
        report = RUN["report"]
        self.assertRegex(report, r"top level of the root file system: dev independence out seed src tmp w")
        self.assertIn("a scan of the whole root file system", report)
        self.assertIn("none of /bin /sbin /usr /lib /lib64 /etc /proc", report)

    def test_the_external_steps_are_listed_with_their_tool(self):
        table = RUN["report"].split("## What the FULL release still needs from outside this chain")[1]
        for needle in ("unittest suites", "Python 3", "yumiscript-rt", "yhp-sqlite", "gcc", "go", "cargo", "Rust VM", "ci_check.py", "gh"):
            self.assertIn(needle, table)

    def test_the_date_in_the_report_is_today(self):
        match = re.search(r"evidence, (\d{4}-\d{2}-\d{2})\)", RUN["report"])
        self.assertIsNotNone(match)
        today = datetime.datetime.now(datetime.timezone.utc).date()
        self.assertLessEqual(abs((datetime.date.fromisoformat(match.group(1)) - today).days), 1)

    def test_negative_control_a_dynamic_binary_as_the_seed_is_detected(self):
        dynamic = shutil.which("true")
        report = Path(_tmp.name) / "negative.md"
        done = subprocess.run([str(TOOL), "--root", str(ROOT), "--seed", dynamic, "--out", str(report), "--work", str(Path(_tmp.name) / "work2")], capture_output=True, text=True,
                              env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}, timeout=600)
        self.assertNotEqual(done.returncode, 0)
        text = report.read_text()
        self.assertRegex(text, r"- FAIL  .*static ELF")
        self.assertIn("Result: FAILED", text)

    def mount_nodev(self):
        mount = Path(tempfile.mkdtemp(prefix="nodev-", dir=_tmp.name))
        done = subprocess.run(["mount", "-t", "tmpfs", "-o", "nodev,size=64m", "tmpfs", str(mount)], capture_output=True, text=True)
        if done.returncode != 0:
            self.skipTest("cannot mount a tmpfs here (%s)" % done.stderr.strip())
        self.addCleanup(lambda: subprocess.run(["umount", str(mount)], capture_output=True))
        return mount

    def test_a_nodev_work_directory_is_refused_up_front_with_one_clear_line(self):
        mount = self.mount_nodev()
        done = subprocess.run([str(TOOL), "--root", str(ROOT), "--out", str(mount / "r.md"), "--work", str(mount / "w")], capture_output=True, text=True, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}, timeout=120)
        self.assertEqual(done.returncode, 3)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
        self.assertIn("mounted nodev", done.stderr)
        self.assertNotIn("stage compiler", done.stdout + done.stderr)  # not the misleading "seed build failed"
        self.assertFalse((mount / "w").exists())

    def test_the_default_work_directory_moves_off_a_nodev_temporary_directory(self):
        mount = self.mount_nodev()
        dynamic = shutil.which("true")  # the run stops at the first check; only the chosen directory matters
        report = Path(_tmp.name) / "fallback.md"
        subprocess.run([str(TOOL), "--root", str(ROOT), "--seed", dynamic, "--out", str(report)], capture_output=True, text=True,
                       env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "TMPDIR": str(mount)}, timeout=600)
        match = re.search(r"- work directory: (\S+) \(([^;]*);", report.read_text())
        self.assertIsNotNone(match, report.read_text()[:500])
        self.assertFalse(match.group(1).startswith(str(mount)), match.group(0))
        self.assertNotIn("nodev", match.group(2))

    def test_missing_seed_is_status_3_and_bad_usage_status_2(self):
        done = subprocess.run([str(TOOL), "--root", str(ROOT), "--seed", "/nonexistent/seed"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 3)
        self.assertEqual(subprocess.run([str(TOOL), "--bogus"], capture_output=True, text=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()

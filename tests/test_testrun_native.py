"""Stage G, testing harness on YumiScript: the native test format (selfhost/build/mtest.yus) and the CPU / peak-RSS measurement (selfhost/build/procstat.yus, measure.yus, testrun --measure).

  * native tests: assert_* functions, `Ran N tests in T s` + OK / FAILED (...) in the shape of Python unittest, exit 0 / 1, 77 when every test was skipped (a SKIP, never a pass), 5 when none ran;
    the verdict is the same on the VM path (`yumiscript run`) and as a native executable (`yumic build`);
  * measurement: wall, CPU (user+sys, descendants included) and peak RSS (VmHWM) of a child, checked against numbers the kernel gives the child itself (getrusage in the child) and the parent
    (wait4), and against what testrun --measure prints.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_testrun_native
"""
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import testrun_support as S

ROOT = S.ROOT
EXAMPLES = ROOT / "examples" / "testing"
FIXTURES = ROOT / "tests" / "g2_programs" / "testrun"

BURN = """import resource, sys, time
n_mb, seconds = int(sys.argv[1]), float(sys.argv[2])
x = bytearray(n_mb * 1024 * 1024)
for i in range(0, len(x), 4096):
    x[i] = 1
t = time.process_time()
while time.process_time() - t < seconds:
    pass
ru = resource.getrusage(resource.RUSAGE_SELF)
print("%d %d" % (ru.ru_maxrss, int((ru.ru_utime + ru.ru_stime) * 1000)))
"""


def setUpModule():
    S.tools()


def normalise(text):
    """The time is not comparable; a runtime error carries file:line:column on the VM path and the bare message in a native executable (a known, intended difference)."""
    text = re.sub(r"Ran (\d+) tests? in [0-9.]+s", r"Ran \1 tests in T", text)
    return re.sub(r"^(?:\S+:\d+:\d+: )?(list index out of range)$", r"\1", text, flags=re.M)


class NativeFormatTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="nt-", dir=S.TOOLS))

    def mtest_from(self, src):
        """imports are relative paths: the path of mtest.yus as seen from the directory of src"""
        return os.path.relpath(ROOT / "selfhost" / "build" / "mtest.yus", Path(src).parent).replace(os.sep, "/")

    def vm(self, file):
        return S.run([S.TOOLS / "yumiscript", "run", "--vm", file])

    def test_passing_examples_through_the_runner(self):
        done = S.testrun(self.base / "out", "--yus", EXAMPLES, "--jobs", "3")
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertEqual(S.verdicts(summary), {"testing.test_arithmetic": "PASS", "testing.test_skips": "PASS", "testing.test_strings": "PASS"})
        self.assertIn("INNER 8 tests ran inside the jobs that report a count, 1 of them skipped (not passed)", summary)
        self.assertIn("RESULT: PASSED WITH SKIPS", summary)
        self.assertEqual(done.returncode, 0)
        strict = S.testrun(self.base / "out2", "--yus", EXAMPLES, "--strict")
        self.assertEqual(strict.returncode, 1, "an inner skip is not a pass: --strict fails")

    def test_failures_and_errors_are_told_apart(self):
        done = self.vm(FIXTURES / "native_fail.yus")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(S.inner_counts(done.stdout), (3, 1, 1, 0))
        self.assertIn("FAILED (failures=1, errors=1)", done.stdout)
        self.assertIn("FAIL: test_bad", done.stdout)
        self.assertIn("2 != 3: arithmetic", done.stdout)
        self.assertIn("ERROR: test_broken", done.stdout)
        self.assertIn("list index out of range", done.stdout)
        S.testrun(self.base / "out", "--yus", FIXTURES / "native_fail.yus")
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertEqual(S.verdicts(summary), {"native_fail": "FAIL"})
        self.assertIn("inside: 3 tests, 0 skipped", summary)

    def test_assert_raises(self):
        done = self.vm(FIXTURES / "native_raises.yus")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(S.inner_counts(done.stdout), (3, 2, 0, 0))
        self.assertIn("expected an error, none was thrown", done.stdout)
        self.assertIn('the error "bad input" does not contain "output"', done.stdout)
        self.assertIn("test_text ... ok", done.stdout)

    def test_all_skipped_is_a_skip_and_not_a_pass(self):
        done = self.vm(FIXTURES / "native_skip_all.yus")
        self.assertEqual(done.returncode, 77)
        self.assertIn("OK (skipped=2)", done.stdout)
        run = S.testrun(self.base / "out", "--yus", FIXTURES / "native_skip_all.yus")
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertEqual(S.verdicts(summary), {"native_skip_all": "SKIP"})
        self.assertIn("0 passed, 0 failed, 0 timed out, 1 skipped (not passed), 0 not run", summary)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(S.testrun(self.base / "out2", "--yus", FIXTURES / "native_skip_all.yus", "--strict").returncode, 1)

    def test_a_program_that_imports_std_net_is_refused_by_the_vm_and_runs_natively(self):
        fixture = FIXTURES / "vmrefused_net_import.yus"
        done = self.vm(fixture)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("unknown standard module: net", done.stdout + done.stderr)
        run = S.testrun(self.base / "out", "--yus", fixture)
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertEqual(S.verdicts(summary), {"vmrefused_net_import": "PASS"}, summary)
        self.assertIn("1 jobs were refused by the VM path and ran as native executables", summary)
        self.assertEqual(run.returncode, 0)

    def test_an_unknown_module_that_is_not_std_net_stays_a_failure(self):
        bad = self.base / "bad.yus"
        bad.write_text('import "%s" as mt\nimport std.nosuchmodule as nope\nimport std.system as system\nsystem.exit(mt.run())\n' % self.mtest_from(bad))
        S.testrun(self.base / "out", "--yus", bad)
        summary = (self.base / "out" / "SUMMARY").read_text()
        self.assertEqual(S.verdicts(summary), {"bad": "FAIL"}, summary)
        self.assertNotIn("1 jobs were refused by the VM path", summary)

    def test_no_tests_is_not_a_pass(self):
        done = self.vm(FIXTURES / "native_empty.yus")
        self.assertEqual(done.returncode, 5)
        self.assertIn("NO TESTS RAN", done.stdout)
        S.testrun(self.base / "out", "--yus", FIXTURES / "native_empty.yus")
        self.assertEqual(S.verdicts((self.base / "out" / "SUMMARY").read_text()), {"native_empty": "FAIL"})

    def test_two_tests_with_one_name_are_refused(self):
        src = self.base / "dup.yus"
        src.write_text('import "%s" as mt\nimport std.system as system\nfn t() { }\nmt.test("a", t)\nmt.test("a", t)\nsystem.exit(mt.run())\n' % self.mtest_from(src))
        done = self.vm(src)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("two tests are called a", done.stdout + done.stderr)

    def test_tear_down_runs_after_a_failure_too(self):
        src = self.base / "hooks.yus"
        src.write_text('import "%s" as mt\nimport std.system as system\nimport std.io as io\nfn down() { io.write("DOWN\\n") }\nfn bad() { mt.fail("boom") }\nfn ok() { }\n'
                       'mt.tear_down(down)\nmt.test("bad", bad)\nmt.test("ok", ok)\nsystem.exit(mt.run())\n' % self.mtest_from(src))
        done = self.vm(src)
        self.assertEqual(done.stdout.count("DOWN"), 2)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(S.inner_counts(done.stdout), (2, 1, 0, 0))

    def test_the_vm_path_and_the_native_executable_agree(self):
        programs = sorted(EXAMPLES.glob("*.yus")) + sorted(FIXTURES.glob("native_*.yus"))
        self.assertGreaterEqual(len(programs), 7)
        for program in programs:
            with self.subTest(program=program.name):
                exe = self.base / program.stem
                built = S.run([S.TOOLS / "yumic", "build", program, "-o", exe, "--profile=v3"])
                self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                native = S.run([exe])
                vm = self.vm(program)
                self.assertEqual(native.returncode, vm.returncode)
                self.assertEqual(normalise(native.stdout), normalise(vm.stdout))
                self.assertEqual(S.inner_counts(native.stdout), S.inner_counts(vm.stdout))


class MeasureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="meas-", dir=S.TOOLS))
        (cls.dir / "burn.py").write_text(BURN)

    def measure(self, *args, timeout=120):
        done = S.run([S.TOOLS / "measure", "--json", "--"] + [str(a) for a in args], timeout=timeout)
        lines = done.stderr.strip().splitlines()
        return done, json.loads(lines[-1]) if lines and lines[-1].startswith("{") else None

    def oracle(self, mb, seconds):
        """The kernel's numbers for the same program: wait4 of a Python parent (CPU), getrusage of the child itself (peak RSS)."""
        proc = subprocess.Popen([sys.executable, str(self.dir / "burn.py"), str(mb), str(seconds)], stdout=subprocess.PIPE, text=True)
        out = proc.stdout.read()
        proc.stdout.close()
        _, status, ru = os.wait4(proc.pid, 0)
        proc.returncode = 0
        child_maxrss, child_cpu = [int(x) for x in out.split()]
        return child_maxrss, int((ru.ru_utime + ru.ru_stime) * 1000)

    def test_cpu_and_peak_rss_agree_with_the_kernel(self):
        done, got = self.measure(sys.executable, self.dir / "burn.py", 120, 0.6)
        self.assertEqual(done.returncode, 0, done.stderr)
        want_rss, want_cpu = self.oracle(120, 0.6)
        # the child's own getrusage maximum and the sampled VmHWM are the same kernel counter; sampling can only miss growth after the last sample
        self.assertGreater(got["hwm_kb"], 120 * 1024, got)
        self.assertLessEqual(abs(got["hwm_kb"] - want_rss), max(6000, int(want_rss * 0.08)), (got, want_rss))
        # CPU time: ticks of 10 ms on both sides; interpreter start-up differs a little from run to run
        self.assertGreaterEqual(got["cpu_ms"], 500, got)
        self.assertLessEqual(abs(got["cpu_ms"] - want_cpu), 150, (got, want_cpu))
        self.assertGreaterEqual(got["wall_ms"], got["cpu_ms"] - 50)
        self.assertGreater(got["samples"], 5)
        self.assertEqual(got["exit"], 0)

    def test_the_text_line(self):
        done = S.run([S.TOOLS / "measure", "--", sys.executable, str(self.dir / "burn.py"), "40", "0.2"])
        self.assertRegex(done.stderr, r"measure: wall \d+\.\d\d s, cpu \d+\.\d\d s, peak RSS \d+ KiB, samples \d+, exit 0\n")
        self.assertRegex(done.stdout, r"^\d+ \d+\n$", "the program's own stdout passes through")

    def test_descendants_are_counted(self):
        done, got = self.measure("/bin/sh", "-c", "%s %s 60 0.4" % (sys.executable, self.dir / "burn.py"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreaterEqual(got["procs"], 2, got)
        self.assertGreater(got["hwm_kb"], 60 * 1024)
        self.assertGreaterEqual(got["tree_kb"], got["hwm_kb"])
        self.assertGreaterEqual(got["cpu_ms"], 350, "cpu of a grandchild the shell waited for is included (cutime)")

    def test_exit_status_timeout_and_missing_program(self):
        done, got = self.measure("/bin/sh", "-c", "exit 7")
        self.assertEqual((done.returncode, got["exit"]), (7, 7))
        t = time.monotonic()
        slow = S.run([S.TOOLS / "measure", "--timeout", "1", "--json", "--", "/bin/sleep", "30"])
        self.assertEqual(slow.returncode, 124)
        self.assertLess(time.monotonic() - t, 25, "the sleep was killed, not waited for")
        missing = S.run([S.TOOLS / "measure", "--", "/no/such/program"])
        self.assertEqual(missing.returncode, 127)
        self.assertIn("cannot start", missing.stderr)
        self.assertEqual(S.run([S.TOOLS / "measure"]).returncode, 2)

    def test_testrun_measure(self):
        base = Path(tempfile.mkdtemp(prefix="trm-", dir=S.TOOLS))
        plain = S.testrun(base / "plain", "--cmd", "burn", "--", sys.executable, str(self.dir / "burn.py"), "100", "0.3")
        self.assertNotIn("peak RSS", plain.stdout, "no measurement without --measure")
        self.assertIn("MEASURE NOT MEASURED (run with --measure for CPU time and memory)", plain.stdout, "the summary says it was not measured, with no numbers")
        done = S.testrun(base / "out", "--measure", "--cmd", "burn", "--", sys.executable, str(self.dir / "burn.py"), "100", "0.3")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        m = re.search(r"^PASS burn \(.*cpu (\d+)\.(\d\d) s, peak RSS (\d+) KiB", done.stdout, re.M)
        self.assertIsNotNone(m, done.stdout)
        self.assertGreater(int(m.group(3)), 100 * 1024)
        self.assertGreaterEqual(int(m.group(1)) * 100 + int(m.group(2)), 25)
        summary = (base / "out" / "SUMMARY").read_text()
        self.assertRegex(summary, r"MEASURE cpu \d+\.\d\d s in all jobs, the largest peak RSS \d+ KiB \(burn\)")
        log = (base / "out" / "logs" / "burn.log").read_text()
        self.assertRegex(log, r"--- PASS in [\d.]+ s, cpu [\d.]+ s, peak RSS \d+ KiB")


class OrderTests(unittest.TestCase):
    def test_the_longest_limits_start_first_and_the_summary_keeps_the_given_order(self):
        base = Path(tempfile.mkdtemp(prefix="tro-", dir=S.TOOLS))
        limits = [("a", 10), ("b", 900), ("c", 10), ("d", 90)]
        (base / "jobs.json").write_text(json.dumps([{"name": n, "argv": ["/bin/true"], "timeout": t} for n, t in limits]))
        done = S.testrun(base / "out", "--jobs", "1", "--spec", str(base / "jobs.json"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        started, summary = done.stdout.split("SUMMARY testrun", 1)  # the verdicts as the jobs end (one at a time: the order they ran in), then the summary again
        self.assertEqual(re.findall(r"^PASS (\w) ", started, re.M), ["b", "d", "a", "c"])
        self.assertEqual(re.findall(r"^PASS (\w) ", summary, re.M), ["a", "b", "c", "d"])
        self.assertEqual(re.findall(r"^PASS (\w) ", (base / "out" / "SUMMARY").read_text(), re.M), ["a", "b", "c", "d"])


if __name__ == "__main__":
    unittest.main()

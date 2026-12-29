"""Tests of std.time (unix, monotonic, sleep) in profile v3 of the native x86-64 backend (0.6.0 work, rt/num.yus).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_time

No test depends on the value of the wall clock: unix() is only compared with the host clock read around the run, monotonic() with the
host's time.monotonic() (the same CLOCK_MONOTONIC on Linux) read before and after the run, sleep() by the elapsed monotonic time, and the
error texts with the reference interpreter (`python3 yumiscript.py run`).  The Rust VM has no std.time yet (it stops with "not supported yet"),
so the VM is not part of these tests.
"""
import subprocess
import sys
import time
import unittest

from test_native_backend import ROOT, check_elf, run_native, run_reference
from test_native_v3 import V3Case, same_text, strip_positions
from test_native_v3 import strip_positions as _strip  # the error texts below are compared without their position (the position is covered by the differential tests)

HEAD = "import std.time as time\n"


class StdTime(V3Case):
    def test_sleep_errors_match_the_reference(self):
        cases = ["-1", "true", "false", '"x"', "86401", '(-0.5)', 'float("nan")', 'float("inf")', 'float("-inf")', "10 ** 30", "null", "[1]", "86401.0",
                 "86400.00001", "(-1) * 10 ** 30"]
        body = "".join('try { print(time.sleep(%s)) } catch e { print("ERR " + str(e)) }\n' % c for c in cases)
        source = self.snippet(HEAD + body, "time_errors")
        reference = run_reference(source)
        self.assertEqual(reference.returncode, 0, reference.stderr)
        native = run_native(self.build_v3(source, "time_errors"))
        self.assertEqual(native.returncode, 0, native.stderr)
        self.assertEqual(same_text(native.stdout), same_text(reference.stdout))
        self.assertEqual(_strip(native.stdout).count("ERR std.time.sleep: sleep seconds must be between 0 and 86400"), len(cases))

    def test_sleep_results_match_the_reference(self):
        source = self.snippet(HEAD + "print(time.sleep(0))\nprint(time.sleep(0.0))\nprint(time.sleep(0.001))\n", "time_results")
        reference = run_reference(source)
        native = run_native(self.build_v3(source, "time_results"))
        self.assertEqual(same_text(native.stdout), same_text(reference.stdout))
        self.assertEqual(native.stdout, "null\nnull\nnull\n")

    def test_types_and_ranges(self):
        text = HEAD + """let u = time.unix()
let m = time.monotonic()
print(u > 1600000000.0)
print(u < 40000000000.0)
print(m > 0.0)
print(time.monotonic() >= m)
print(time.unix() >= u)
print(str(u) == str(float(str(u))))
print(str(m) == str(float(str(m))))
print(u + 0 == u)
"""
        source = self.snippet(text, "time_types")
        reference = run_reference(source)
        native = run_native(self.build_v3(source, "time_types"))
        self.assertEqual(native.stdout, reference.stdout)
        self.assertEqual(native.stdout, "true\n" * 8)

    def test_values_are_the_host_clock(self):
        source = self.snippet(HEAD + "print(time.unix())\nprint(time.monotonic())\n", "time_clock")
        binary = self.build_v3(source, "time_clock")
        check_elf(self, binary)
        before_u, before_m = time.time(), time.monotonic()
        native = run_native(binary)
        after_u, after_m = time.time(), time.monotonic()
        self.assertEqual(native.returncode, 0, native.stderr)
        u, m = (float(x) for x in native.stdout.split())
        self.assertGreaterEqual(u, before_u - 0.001)
        self.assertLessEqual(u, after_u + 0.001)
        self.assertGreaterEqual(m, before_m - 1e-6)
        self.assertLessEqual(m, after_m + 1e-6)

    def test_sleep_waits_at_least_the_time(self):
        text = HEAD + """let a = time.monotonic()
time.sleep(0.05)
let b = time.monotonic()
time.sleep(0.2)
let c = time.monotonic()
time.sleep(1)
let d = time.monotonic()
print(b - a)
print(c - b)
print(d - c)
"""
        source = self.snippet(text, "time_sleep")
        native = run_native(self.build_v3(source, "time_sleep"))
        self.assertEqual(native.returncode, 0, native.stderr)
        x, y, z = (float(v) for v in native.stdout.split())
        self.assertTrue(0.05 <= x < 1.0, x)
        self.assertTrue(0.2 <= y < 1.5, y)
        self.assertTrue(1.0 <= z < 2.5, z)

    def test_the_whole_second_branch_prints_like_a_float(self):
        # a clock that is a whole number of seconds is printed "N.0"; the other branch prints the shortest repr: both parse back
        source = self.snippet(HEAD + "print(time.monotonic())\n", "time_repr")
        out = run_native(self.build_v3(source, "time_repr")).stdout.strip()
        self.assertEqual(repr(float(out)), out)

    def test_only_programs_that_use_time_carry_it(self):
        plain = self.build_v3(self.snippet('print("hello")\n', "time_plain"), "time_plain")
        used = self.build_v3(self.snippet(HEAD + "print(time.monotonic() > 0.0)\n", "time_used"), "time_used")
        self.assertLess(plain.stat().st_size, used.stat().st_size)
        self.assertEqual(run_native(used).stdout, "true\n")


if __name__ == "__main__":
    unittest.main()

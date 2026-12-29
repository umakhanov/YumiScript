"""`yumic build --target=x86_64-linux|aarch64-linux` (selfhost/native/driver.yus, selfhost/yumic.yus; stage I round 2).

  * the default target (and `--target=x86_64-linux`) writes exactly the bytes the compiler wrote before the switch existed: compared with the output of
    bootstrap/yumic-seed for programs of all three profiles, refusals included.  (Round 2 measured this against a seed WITHOUT the switch.  The integrator has
    rebuilt the seed since, so it contains the switch now: today this is a regression check between two builds of the same logic, not a before/after proof;
    the before/after proof is the 324-build result recorded in docs/PLATFORMS.md, section 4.)
  * `--target=aarch64-linux` writes exactly the bytes of the stand-alone `yumic-a64` (main_a64.yus), and those programs run under qemu-aarch64 like the x86-64 ones;
  * profiles v1/v2 are refused for aarch64-linux (exit 1), an unknown target is a usage error (exit 2);
  * the compiler that contains the switch is a fixed point: built by the seed, by itself, by that again, the three files are identical.
Needs bootstrap/yumic-seed (Linux x86-64) and, for the run tests, qemu-aarch64-static.  A skip is not a pass (YUMI_PLATFORM_STRICT=1 fails instead)."""
from pathlib import Path
import subprocess
import unittest

from _support import ROOT, build_native, compiler
import test_a64_backend as be

_yumic = []


def yumic():
    """selfhost/yumic.yus of this tree, built by the seed compiler."""
    if not _yumic:
        out = be.work_dir() / "yumic-tree"
        done = build_native(ROOT / "selfhost" / "yumic.yus", out)
        if done.returncode != 0:
            raise AssertionError("building yumic from the tree failed:\n" + done.stdout + done.stderr)
        _yumic.append(out)
    return _yumic[0]


def build(exe, source, out, *flags):
    return subprocess.run([str(exe), "build", str(source), "-o", str(out), *flags], capture_output=True, text=True, cwd=ROOT, timeout=600)


PROGRAMS = ["examples/hello.yus", "examples/calculator.yus", "examples/native/v3/trycatch.yus", "examples/native/v3/maps.yus", "examples/native/fib_rec.yus",
            "tests/platform/programs/a64_closures.yus", "tests/platform/programs/a64_numeric.yus"]


class TargetSwitch(unittest.TestCase):
    def setUp(self):
        be.environment(self)

    def test_default_target_is_byte_identical_to_the_compiler_without_the_switch(self):
        for source in PROGRAMS + ["examples/native/v2/lists_basic.yus", "examples/native/unsupported_float.yus"]:
            for profile in ("--profile=v1", "--profile=v2", "--profile=v3"):
                with self.subTest(source=source, profile=profile):
                    old, new = be.work_dir() / "old_out", be.work_dir() / "new_out"
                    for p in (old, new):
                        p.unlink(missing_ok=True)
                    a = build(compiler(), source, old, profile)
                    b = build(yumic(), source, new, profile)
                    c = build(yumic(), source, be.work_dir() / "explicit_out", profile, "--target=x86_64-linux")
                    self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr))
                    self.assertEqual((a.returncode, a.stdout), (c.returncode, c.stdout))
                    if a.returncode == 0:
                        self.assertEqual(old.read_bytes(), new.read_bytes())
                        self.assertEqual(old.read_bytes(), (be.work_dir() / "explicit_out").read_bytes())

    def test_aarch64_target_equals_yumic_a64(self):
        for source in PROGRAMS:
            with self.subTest(source=source):
                out = be.work_dir() / "switch_out"
                done = build(yumic(), source, out, "--profile=v3", "--target=aarch64-linux")
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertEqual(out.read_bytes(), be.build_a64(ROOT / source).read_bytes())

    def test_aarch64_target_programs_run_like_the_x86_64_ones(self):
        for source in ("examples/hello.yus", "examples/native/v3/trycatch.yus", "examples/native/fib_rec.yus", "tests/platform/programs/a64_collections.yus"):
            with self.subTest(source=source):
                out = be.work_dir() / "run_out"
                self.assertEqual(build(yumic(), source, out, "--profile=v3", "--target=aarch64-linux").returncode, 0)
                a = be.run(out, (), True, cwd=ROOT)
                x = be.run(be.build_x86(ROOT / source), (), cwd=ROOT)
                self.assertEqual((a.returncode, a.stdout, a.stderr), (x.returncode, x.stdout, x.stderr))

    def test_refusals(self):
        for profile in ("--profile=v1", "--profile=v2"):
            out = be.work_dir() / "refused_switch"
            out.unlink(missing_ok=True)
            done = build(yumic(), "examples/hello.yus", out, profile, "--target=aarch64-linux")
            self.assertEqual(done.returncode, 1)
            self.assertIn("profile v3 only", done.stdout + done.stderr)
            self.assertFalse(out.exists())
        done = build(yumic(), "examples/hello.yus", be.work_dir() / "x", "--profile=v3", "--target=riscv64-linux")
        self.assertEqual(done.returncode, 2)
        self.assertIn("unknown target riscv64-linux", done.stdout + done.stderr)

    def test_compiler_with_the_switch_is_a_fixed_point(self):
        s1 = yumic()
        s2, s3 = be.work_dir() / "yumic_s2", be.work_dir() / "yumic_s3"
        self.assertEqual(build(s1, "selfhost/yumic.yus", s2, "--profile=v3").returncode, 0)
        self.assertEqual(build(s2, "selfhost/yumic.yus", s3, "--profile=v3").returncode, 0)
        self.assertEqual(s1.read_bytes(), s2.read_bytes())
        self.assertEqual(s2.read_bytes(), s3.read_bytes())


if __name__ == "__main__":
    unittest.main()

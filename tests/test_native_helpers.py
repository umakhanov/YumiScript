"""The six development entry points that did not build natively before 0.6.0 (analyze_main, bench_main, compile_main, lex_main, parse_main,
native/probe_main) now build with `--profile=v3` (they needed std.json.encode and std.time.monotonic) and print what the reference run prints.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_helpers

Every native binary is run on the same files as the reference (`python3 yumiscript.py run selfhost/X_main.yus`) and the outputs are compared byte for byte
(bench_main prints timings: its keys, status and sizes are compared, not the times).
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from test_native_backend import ROOT, check_elf
from test_native_v3 import V3Case

SELFHOST = ROOT / "selfhost"
SAMPLES = [ROOT / "examples" / "native" / "v3" / "maps.yus", ROOT / "examples" / "native" / "v3" / "annotations.yus", SELFHOST / "std" / "math.yus"]


def reference(script, args=(), env=None):
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(script), "--", *map(str, args)], capture_output=True, text=True, cwd=ROOT,
                          env={**os.environ, **(env or {})}, timeout=900)


def native(binary, args=(), env=None):
    return subprocess.run([str(binary), *map(str, args)], capture_output=True, text=True, cwd=ROOT, env={"PATH": "/nonexistent", **(env or {})}, timeout=300)


class HelperEntryPoints(V3Case):
    binaries = {}

    def binary(self, name, script):
        if name not in self.binaries:
            self.binaries[name] = self.build_v3(script, "helper_" + name)
            check_elf(self, self.binaries[name])
        return self.binaries[name]

    def test_lex_and_parse_main(self):
        for name in ("lex", "parse"):
            binary = self.binary(name, SELFHOST / f"{name}_main.yus")
            bad = self.tmp / "bad.yus"
            bad.write_text('let x = "unterminated\n')
            for sample in SAMPLES + [bad]:
                with self.subTest(tool=name, sample=sample.name):
                    env = {"YUMI_LEX_INPUT": str(sample)}
                    ref = reference(SELFHOST / f"{name}_main.yus", env=env)
                    got = native(binary, env=env)
                    self.assertEqual(got.returncode, ref.returncode, got.stderr)
                    self.assertEqual(got.stdout, ref.stdout)
                    self.assertGreater(len(got.stdout), 20)
            self.assertEqual(native(binary).stdout, reference(SELFHOST / f"{name}_main.yus").stdout)   # no YUMI_LEX_INPUT

    def test_analyze_main(self):
        binary = self.binary("analyze", SELFHOST / "analyze_main.yus")
        for sample in SAMPLES:
            for flags in ((), ("--imports", "--lint")):
                with self.subTest(sample=sample.name, flags=flags):
                    ref = reference(SELFHOST / "analyze_main.yus", [sample, *flags])
                    got = native(binary, [sample, *flags])
                    self.assertEqual((got.returncode, got.stdout), (ref.returncode, ref.stdout), got.stderr)

    def test_compile_main_writes_the_same_bytecode(self):
        binary = self.binary("compile", SELFHOST / "compile_main.yus")
        for sample in SAMPLES:
            with self.subTest(sample=sample.name):
                a, b = self.tmp / "n.ybc", self.tmp / "r.ybc"
                for out in (a, b):
                    out.unlink(missing_ok=True)
                ref = reference(SELFHOST / "compile_main.yus", [sample, b, "--name=x.yus"])
                got = native(binary, [sample, a, "--name=x.yus"])
                self.assertEqual((got.returncode, got.stdout), (ref.returncode, ref.stdout), got.stderr)
                self.assertEqual(a.read_bytes(), b.read_bytes())
        bad = self.tmp / "bad2.yus"
        bad.write_text("let = 1\n")
        ref = reference(SELFHOST / "compile_main.yus", [bad, self.tmp / "x.ybc"])
        got = native(binary, [bad, self.tmp / "y.ybc"])
        self.assertEqual(got.stdout, ref.stdout)
        self.assertIn('"error"', got.stdout)

    def test_bench_main_reports_times(self):
        binary = self.binary("bench", SELFHOST / "bench_main.yus")
        for sample in SAMPLES:
            with self.subTest(sample=sample.name):
                ref = json.loads(reference(SELFHOST / "bench_main.yus", [sample]).stdout)
                got = json.loads(native(binary, [sample]).stdout)
                self.assertEqual(sorted(got), sorted(ref))
                for key in ("bytes", "status", "tokens", "ybc_bytes"):
                    self.assertEqual(got[key], ref[key])
                for key in ("lex_s", "parse_s", "compile_s"):
                    self.assertIsInstance(got[key], float)
                    self.assertGreaterEqual(got[key], 0.0)
                    self.assertLess(got[key], 30.0)

    def test_probe_main(self):
        binary = self.binary("probe", SELFHOST / "native" / "probe_main.yus")
        probe = SELFHOST / "native" / "probe_main.yus"
        for args in (["--json", SAMPLES[0]], [SAMPLES[0]], ["--json", SELFHOST / "std" / "json.yus"], [SELFHOST / "std" / "json.yus"]):
            with self.subTest(args=[str(a) for a in args]):
                ref = reference(probe, args)
                got = native(binary, args)
                self.assertEqual((got.returncode, got.stdout), (ref.returncode, ref.stdout), got.stderr)


if __name__ == "__main__":
    unittest.main()

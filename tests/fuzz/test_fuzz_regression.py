"""Fast regression tests of the fuzzers (fixed seeds, under 60 s in total).

Run:  python3 -m unittest discover -s tests/fuzz -t tests/fuzz -v        (or:  cd tests/fuzz && python3 -m unittest test_fuzz_regression)

* generator: deterministic by seed, valid for the Python reference;
* differential: FIXED_SEEDS must give identical stdout / exit status / first stderr line on the Python reference and on
  the native ELF (generator profile "quiet": it leaves out the constructs of the findings that are already filed);
* closed findings: each reproducer of the K/L findings list (KL-nn ids) that was a divergence and got fixed in phase 3 must now
  give the reference line on the native ELF too.  They need a compiler that carries the fixed runtime: YUMIC=<path of a
  second generation build> until the committed seed is rebuilt (default "seed");
* mutational: a few seeded mutants of examples/** must not crash or hang the compiler and must not leave output files.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "scripts"))
import mgen  # noqa: E402
import fuzz_diff  # noqa: E402
import fuzz_mutate  # noqa: E402

FIXED_SEEDS = list(range(100, 118))
MUTANT_SEEDS = list(range(7000, 7030))

# id -> (program, the line both the reference and the native ELF print); KL-01..09 were open divergences before phase 3
CLOSED_FINDINGS = {
    "KL-01": ('try { print(chr(1114112)) } catch e { print(e) }\n', "chr() argument is not a valid Unicode code point"),
    "KL-02": ('try { print(ord("ab")) } catch e { print(e) }\n', "ord() expects a string of exactly one character"),
    "KL-03": ('try { print(min([])) } catch e { print(e) }\n', "min() iterable argument is empty"),
    "KL-06": ('try { print([1][2 ** 62]) } catch e { print(e) }\n', "list index out of range"),
    "KL-07": ('try { print({"a": 1}["x\\ty"]) } catch e { print(e) }\n', "'x\\ty'"),
    "KL-08": ('try { print(int("1_000")) } catch e { print(e) }\n', "1000"),
    "KL-09": ('try { print(len(str(10 ** 5000))) } catch e { print(e) }\n',
              "Exceeds the limit (4300 digits) for integer string conversion; split the number into parts first"),
    # phase 7: error texts of the native runtime brought to the reference's
    "KL-22": ('class P(a: int) { }\nlet mk = P\ntry { print(mk(1, 2)) } catch e { print(e) }\n', "P: too many constructor arguments"),
    "KL-23": ('class T(v: int = 1) { }\ntry { print(len(T())) } catch e { print(e) }\n', "object of type 'Instance' has no len()"),
    "KL-23-enum": ('enum E { p, q }\ntry { print(len(E.p)) } catch e { print(e) }\n', "object of type 'EnumItem' has no len()"),
    "KL-24": ('class T(v: int = 1) { }\ntry { print(int(T())) } catch e { print(e) }\n',
              "int() argument must be a string, a bytes-like object or a real number, not 'Instance'"),
    "KL-25": ('class T(v: int = 1) { }\ntry { print([1, 2][T()]) } catch e { print(e) }\n', "list indices must be integers or slices, not Instance"),
    # round 7 (stage K/L): the reference's missing-key text no longer carries Python's repr (class names, memory address) -- yumiscript_core/runtime.py, `_missing_key_text`
    "KL-26": ('class T(v: int = 1) { }\ntry { print({"a": 1}[T()]) } catch e { print(e) }\n', "<T>"),
    "KL-26-enum": ('enum E { p, q }\ntry { print({"a": 1}[E.p]) } catch e { print(e) }\n', "E.p"),
    "KL-26-function": ('fn g(x) { return x }\ntry { print({"a": 1}[g]) } catch e { print(e) }\n', "<function>"),
    "KL-26-set": ('try { print({"a": 1}[@{1, 2}]) } catch e { print(e) }\n', "@{1, 2}"),
    "KL-26-tuple": ('try { print({"a": 1}[(1, "x")]) } catch e { print(e) }\n', "(1, x)"),
    # round 7: printing a function / class value shows `<function>`, not the dump of the syntax tree (KL-38)
    "KL-38": ('fn g(x) { return x }\nclass T(v: int = 1) { }\nprint(g)\nprint([g, T])\nprint(str(g))\n', "<function>"),
}

# open divergences, pinned exactly: id -> (program, (reference line, native line)); they fail on purpose when fixed.  None is open at the moment (KL-26 was closed in round 7)
OPEN_FINDINGS = {}

OOP_SEEDS = list(range(100, 112))   # scenarios of mgen_oop.py: classes, structs, interfaces, enums / match, closures, default parameters


class GeneratorTests(unittest.TestCase):
    def test_same_seed_same_program(self):
        for seed in (0, 1, 99, 12345):
            self.assertEqual(mgen.generate(seed).text(), mgen.generate(seed).text())
        self.assertNotEqual(mgen.generate(1).text(), mgen.generate(2).text())

    def test_programs_cover_the_constructs(self):
        text = "".join(mgen.generate(s).text() for s in range(60))
        for needle in ("while ", "for ", "try {", "fn ", "list_builder", "collections.sorted", "f'", "string.slice", "** "):
            self.assertIn(needle, text)
        # boundary integers appear
        self.assertTrue(any(str(2**62 - 1) in text or str(2**62) in text for _ in (0,)))


class DifferentialTests(unittest.TestCase):
    def test_fixed_seeds_agree_with_the_reference(self):
        bad = []
        for seed in FIXED_SEEDS:
            v = fuzz_diff.judge(mgen.generate(seed).text())
            if v["kind"] != "ok":
                bad.append((seed, v))
        self.assertEqual(bad, [], "divergence on fixed seeds; reproduce with: python3 scripts/fuzz_diff.py minimize SEED")

    def test_closed_findings_agree_with_the_reference(self):
        compiler = os.environ.get("YUMIC", "seed")
        d = tempfile.mkdtemp(prefix="closed_")
        self.addCleanup(shutil.rmtree, d, True)
        for fid, (program, line) in sorted(CLOSED_FINDINGS.items()):
            with self.subTest(finding=fid):
                v = fuzz_diff.judge(HEADER + program, compiler=compiler, third=False)
                self.assertEqual(v["kind"], "ok", v)
                src = Path(d) / (fid + ".yus")
                src.write_text(HEADER + program, encoding="utf-8")
                done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, timeout=60)
                self.assertEqual(fuzz_diff.strip(done.stdout.decode("utf-8")).split("\n")[0], line)


    def test_oop_scenarios_agree_with_the_reference(self):
        bad = []
        for seed in OOP_SEEDS:
            v = fuzz_diff.judge(mgen.generate(seed, oop=True).text())
            if v["kind"] != "ok":
                bad.append((seed, v))
        self.assertEqual(bad, [], "divergence; reproduce with: python3 scripts/fuzz_diff.py minimize --oop SEED")

    def test_open_findings_still_show_exactly_the_documented_difference(self):
        for fid, (program, expected) in sorted(OPEN_FINDINGS.items()):
            with self.subTest(finding=fid):
                v = fuzz_diff.judge(HEADER + program, third=False)
                if v["kind"] == "ok":
                    self.fail("%s no longer diverges: move it to CLOSED_FINDINGS and delete it from OPEN_FINDINGS" % fid)
                self.assertEqual((v["kind"], tuple(v["sig"])), ("stdout", expected), "%s changed behaviour" % fid)

class ProbeFileTests(unittest.TestCase):
    def test_hand_written_probe_files_agree_with_the_reference(self):
        """tests/fuzz/probes/*.yus: boundary-value probes (63-bit edges, BigInt, floats, `%`, `**`) written for the review."""
        files = sorted((HERE / "probes").glob("*.yus"))
        self.assertTrue(files)
        for f in files:
            with self.subTest(probe=f.name):
                v = fuzz_diff.judge(f.read_text(encoding="utf-8"), third=False)
                self.assertEqual(v["kind"], "ok", v)


HEADER = "import std.string as string\nimport std.encoding as encoding\n"


class MutationTests(unittest.TestCase):
    def test_mutants_do_not_crash_hang_or_leave_output(self):
        files = fuzz_mutate.corpus()
        compiler = fuzz_mutate.compiler_path("seed")
        problems = []
        for seed in MUTANT_SEEDS:
            _base, data = fuzz_mutate.mutate(seed, files)
            for kind, cmd, detail in fuzz_mutate.examine(data, compiler, seed % 10 == 0, 60, cross=False):
                if kind not in ("exit3-note",):
                    problems.append((seed, kind, cmd, detail))
        self.assertEqual(problems, [])

    def test_the_stress_inputs_that_are_cheap_end_cleanly(self):
        import subprocess
        compiler = fuzz_mutate.compiler_path("seed")
        cases = {"deep-parens-100000": b"print(" + b"(" * 100000 + b"1" + b")" * 100000 + b")\n",
                 "deep-lists-20000": b"print(" + b"[" * 20000 + b"]" * 20000 + b")\n",
                 "unterminated": b'print("abc', "nul": b"print(1)\x00\x00print(2)\n", "bom": b"\xef\xbb\xbfprint(1)\n"}
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name, data in cases.items():
                src = Path(d) / (name + ".yus")
                src.write_bytes(data)
                for cmd in ("check", "compile"):
                    args = [str(compiler), cmd, str(src)] + (["-o", str(Path(d) / "o.ybc")] if cmd == "compile" else [])
                    done = subprocess.run(args, capture_output=True, timeout=60)
                    self.assertIn(done.returncode, (0, 1), (name, cmd, done.returncode))


if __name__ == "__main__":
    unittest.main()

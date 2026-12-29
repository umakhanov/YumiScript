"""int(text) / float(text): the rules of the language (LANGUAGE_SPEC.md, "Conversions") on the three implementations.

Run:  YUMI_NATIVE_VM=native_runtime/target/release/yumiscript python3 -m unittest discover -s tests/fuzz -t tests/fuzz -p "test_int_text.py" -v

The rules (KL-08 / KL-09 in docs/FINDINGS_KL.md):
  * the Python reference is the model; the Rust VM (`yumiscript run`) must give the same lines;
  * AGREED rows: reference, Rust VM and the native ELF already give the same line - they must keep doing so;
  * NATIVE_ONLY rows: reference and native ELF agree (they were NATIVE_GAP rows until phase 3 fixed KL-01/07/08/09); the Rust
    VM cannot run them yet (4300-digit limit, raw repr), see VM_GAP / VM_REPR_GAP.  They need a native compiler whose runtime
    is the fixed one (YUMIC=<second generation build>); the committed seed carries the old runtime until it is rebuilt;
  * VM_GAP rows: the Rust VM still answers "not supported yet" (exit 3) for the 4300-digit limit.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import fuzz_diff  # noqa: E402

BAD_INT = "invalid literal for int() with base 10: %s"
BAD_FLOAT = "could not convert string to float: %s"
LIMIT = "Exceeds the limit (4300 digits) for integer string conversion; split the number into parts first"
LIMIT_N = ("Exceeds the limit (4300 digits) for integer string conversion: value has %d digits; "
           "split the number into parts first")


def digits(n, prefix=""):
    """predicate: a line of `prefix` followed by exactly n decimal digits"""
    return lambda s: s.startswith(prefix) and s[len(prefix):].isdigit() and len(s) - len(prefix) == n


# (YumiScript expression, line printed by the reference and the Rust VM).  Strings are raw: \u escapes are read by YumiScript.
AGREED = [
    # invalid underscores, empty and blank text
    (r'int("_1")', BAD_INT % "'_1'"),
    (r'int("1_")', BAD_INT % "'1_'"),
    (r'int("1__0")', BAD_INT % "'1__0'"),
    (r'int("1_ 0")', BAD_INT % "'1_ 0'"),
    (r'int("0x_1")', BAD_INT % "'0x_1'"),
    (r'int("")', BAD_INT % "''"),
    (r'int("   ")', BAD_INT % "'   '"),
    (r'int("1 2")', BAD_INT % "'1 2'"),
    (r'float("")', BAD_FLOAT % "''"),
    (r'float("1e")', BAD_FLOAT % "'1e'"),
    (r'float("1e_1")', BAD_FLOAT % "'1e_1'"),
    (r'float("1_e1")', BAD_FLOAT % "'1_e1'"),
    (r'float("_1.5")', BAD_FLOAT % "'_1.5'"),
    (r'float("1__0.5")', BAD_FLOAT % "'1__0.5'"),
    (r'float("1._5")', BAD_FLOAT % "'1._5'"),
    (r'float("1_.5")', BAD_FLOAT % "'1_.5'"),
    (r'float("1e+_1")', BAD_FLOAT % "'1e+_1'"),
    (r'float("1e1_")', BAD_FLOAT % "'1e1_'"),
    # underscores that native already accepts in the float mantissa (must stay)
    (r'float("1_0.5")', "10.5"),
    (r'float("1_000.0")', "1000.0"),
    (r'float("1.5_5")', "1.55"),
    # plain ASCII
    (r'int(" 12 ")', "12"),
    (r'int("-12")', "-12"),
    (r'float(" 2.5e1 ")', "25.0"),
    (r'float("inf")', "inf"),
    (r'float(" nan ")', "nan"),
    # digits other than ASCII are refused (LANGUAGE_SPEC.md); the reference used to accept them
    (r'int("\u0967\u0968")', BAD_INT % "'\u0967\u0968'"),
    (r'int("\u0661")', BAD_INT % "'\u0661'"),
    (r'int("12\u0661")', BAD_INT % "'12\u0661'"),
    (r'int("\uff11\uff12")', BAD_INT % "'\uff11\uff12'"),
    (r'float("\u0661.\u0665")', BAD_FLOAT % "'\u0661.\u0665'"),
    (r'float("1e\u0661")', BAD_FLOAT % "'1e\u0661'"),
    # up to the limit of 4300 digits everything works
    (r'len(str(10 ** 4299))', "4300"),
    (r'len(str(int("1" + "0" * 4299)))', "4300"),
    (r'len(str(-(10 ** 4299)))', "4301"),
    (r'float("1" + "0" * 4300)', "inf"),
    (r'len([10 ** 4300])', "1"),
]

# rows that the reference and the native ELF agree on but the Rust VM cannot run yet (no 4300-digit limit; raw repr of
# non-printable characters). They were the documented native gaps KL-01/07/08/09 until phase 3 fixed them.
NATIVE_ONLY = [
    # PEP 515: single underscores between digits in int(); in the exponent of float()
    (r'int("1_000")', "1000"),
    (r'int("1_0_0")', "100"),
    (r'int("-1_0")', "-10"),
    (r'int("+1_0")', "10"),
    (r'int("0_0")', "0"),
    (r'int(" 1_0 ")', "10"),
    (r'float("1e1_0")', "10000000000.0"),
    (r'float("1e+1_0")', "10000000000.0"),
    # surrounding Unicode White_Space is stripped (NBSP, EM SPACE, IDEOGRAPHIC SPACE, LS, PS, NEL), \x1c-\x1f are not
    (r'int("12\u00a0")', "12"),
    (r'int("\u00a012")', "12"),
    (r'int("\u2003 7 \u3000")', "7"),
    (r'int("\u20281\u2029")', "1"),
    (r'int("\u008512")', "12"),
    (r'float("\u00a02.5")', "2.5"),
    (r'float("\u20031e2\u2003")', "100.0"),
    # error texts show the text as Python repr does (escapes for non-printable characters; same as KL-07)
    (r'int("\x1f12")', BAD_INT % r"'\x1f12'"),
    (r'int("\x1c12")', BAD_INT % r"'\x1c12'"),
    (r'float("\u00a0")', BAD_FLOAT % r"'\xa0'"),
    # the limit of 4300 decimal digits for conversions between int and text (CPython's default)
    (r'str(10 ** 4300)', LIMIT),
    (r'str(-(10 ** 4300))', LIMIT),
    (r'str([10 ** 4300])', LIMIT),
    (r'int("1" + "0" * 4300)', LIMIT_N % 4301),
    (r'int("0" * 5000 + "7")', LIMIT_N % 5001),
    (r'int("1" + "0" * 4300 + "_0")', LIMIT_N % 4302),
]

# the Rust VM writes a non-printable non-ASCII character into an error text as it is (Python repr escapes it: KL-07 class)
VM_REPR_GAP = {r'float("\u00a0")': BAD_FLOAT % "'\u00a0'"}

# one program per row: the Rust VM answers "not supported yet" (exit 3) to the limit
VM_GAP = [
    r'str(10 ** 4300)',
    r'int("1" + "0" * 4300)',
]


def program(exprs):
    return "".join("try { print(%s) } catch e { print(e) }\n" % e for e in exprs)


def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, timeout=120, **kw)
    return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


def lines(out):
    out = fuzz_diff.strip(out)
    return out[:-1].split("\n") if out.endswith("\n") else out.split("\n")


def rust_vm():
    return os.environ.get("YUMI_NATIVE_VM") or str(fuzz_diff.RUST_VM)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="inttext_")
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def source(self, name, exprs):
        path = self.dir / (name + ".yus")
        path.write_text(program(exprs), encoding="utf-8")
        return path

    def reference(self, path):
        rc, out, err = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], cwd=str(self.dir))
        self.assertEqual(rc, 0, err)
        return lines(out)

    def vm(self, path):
        vm = rust_vm()
        self.assertTrue(os.path.exists(vm), "Rust VM not built: cd native_runtime && cargo build --release (or set YUMI_NATIVE_VM)")
        return run([vm, "run", str(path)], cwd=str(self.dir))

    def native(self, path):
        exe = self.dir / (path.stem + ".elf")
        compiler = os.environ.get("YUMIC", "seed")
        rc, out, err = run(fuzz_diff.compile_command(compiler, path, exe))
        self.assertEqual(rc, 0, out + err)
        rc, out, err = run([str(exe)], env=fuzz_diff.EMPTY_ENV, cwd="/")
        self.assertEqual(rc, 0, err)
        return lines(out)


class ReferenceAndVmTests(Base):
    def test_reference_gives_the_documented_lines(self):
        rows = [(e, x) for e, x in AGREED] + [(e, x) for e, x in NATIVE_ONLY]
        got = self.reference(self.source("ref", [e for e, _ in rows]))
        self.assertEqual(len(got), len(rows), got)
        for (expr, expected), line in zip(rows, got):
            with self.subTest(expr=expr):
                self.assertEqual(line, expected)

    def test_rust_vm_gives_the_same_lines_as_the_reference(self):
        rows = [(e, x) for e, x in AGREED] + [(e, x) for e, x in NATIVE_ONLY if "4300" not in e and "5000" not in e and e not in VM_REPR_GAP]
        path = self.source("vm", [e for e, _ in rows])
        rc, out, err = self.vm(path)
        self.assertEqual(rc, 0, err)
        got = lines(out)
        self.assertEqual(len(got), len(rows), got)
        for (expr, expected), line in zip(rows, got):
            with self.subTest(expr=expr):
                self.assertEqual(line, expected)

    def test_rust_vm_repr_gap_is_the_documented_one(self):
        for i, (expr, today) in enumerate(sorted(VM_REPR_GAP.items())):
            with self.subTest(expr=expr):
                rc, out, err = self.vm(self.source("vmrepr%d" % i, [expr]))
                self.assertEqual(rc, 0, err)
                self.assertEqual(lines(out), [today], "fixed or changed: the VM repr now differs from the documented one; move the row to AGREED if it equals the reference")

    def test_rust_vm_does_not_know_the_4300_digit_limit_yet(self):
        """expected gap: `not supported yet` (exit 3); when the VM implements the limit the test fails - move the rows to the list above"""
        for i, expr in enumerate(VM_GAP):
            with self.subTest(expr=expr):
                rc, out, err = self.vm(self.source("vmgap%d" % i, [expr]))
                if rc == 0:
                    self.fail("fixed: the Rust VM now implements the limit (%r); delete it from VM_GAP" % out)
                self.assertEqual(rc, 3, (out, err))
                self.assertIn("not supported yet", err)


class NativeTests(Base):
    def test_native_agrees_where_it_agrees(self):
        got = self.native(self.source("nat_ok", [e for e, _ in AGREED]))
        self.assertEqual(len(got), len(AGREED), got)
        for (expr, expected), line in zip(AGREED, got):
            with self.subTest(expr=expr):
                self.assertEqual(line, expected)

    def test_native_agrees_on_the_rows_the_vm_cannot_run(self):
        got = self.native(self.source("nat_only", [e for e, _ in NATIVE_ONLY]))
        self.assertEqual(len(got), len(NATIVE_ONLY), got)
        for (expr, expected), line in zip(NATIVE_ONLY, got):
            with self.subTest(expr=expr):
                self.assertEqual(line, expected)

    def test_native_refuses_a_literal_of_more_than_4300_digits_like_the_reference(self):
        """KL-09: the literal limit is `invalid numeric literal` (exit 1) for the reference and the native compiler;
        the compiler itself needs the fixed runtime (second generation build) to count digits"""
        path = self.dir / "lit.yus"
        path.write_text("print(1)\nlet x = %s\nprint(2)\n" % ("1" + "0" * 4300), encoding="utf-8")
        rc, out, err = run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], cwd=str(self.dir))
        self.assertEqual(rc, 1)
        self.assertIn("invalid numeric literal", err)
        self.assertEqual(out, "")
        exe = self.dir / "lit.elf"
        rc, out, err = run(fuzz_diff.compile_command(os.environ.get("YUMIC", "seed"), path, exe))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("invalid numeric literal", out + err)
        # 4300 digits are fine for both
        ok = self.dir / "lit4300.yus"
        ok.write_text("print(len(str(%s)))\n" % ("1" + "0" * 4299), encoding="utf-8")
        self.assertEqual(self.reference(ok), ["4300"])
        self.assertEqual(self.native(ok), ["4300"])


if __name__ == "__main__":
    unittest.main()

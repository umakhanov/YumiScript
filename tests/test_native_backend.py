"""Tests of the YumiScript-written native x86-64 backend (selfhost/native/*.yus).

Run:  cd tests && python3 -m unittest test_native_backend

The compiler under test is the YumiScript program selfhost/native/native_main.yus, run by the reference host
(`python3 yumiscript.py run`).  Set YUMI_NATIVE_VM=/path/to/yumiscript to run it on the Rust VM instead.
Every compiled program is executed with an EMPTY environment (PATH=/nonexistent) and compared with the reference
interpreter `python3 yumiscript.py run` on stdout and exit status.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "native"
DRIVER = ROOT / "selfhost" / "native" / "native_main.yus"
VM = os.environ.get("YUMI_NATIVE_VM")
EMPTY_ENV = {"PATH": "/nonexistent"}

PT_LOAD, PT_INTERP, PT_DYNAMIC, PT_GNU_STACK = 1, 3, 2, 0x6474E551
PF_X, PF_W, PF_R = 1, 2, 4


def compiler_command(source, output, flags=()):
    if VM:
        return [VM, "run", "--max-steps", "4000000000", str(DRIVER), "--", str(source), str(output), *flags]
    return [sys.executable, str(ROOT / "yumiscript.py"), "run", str(DRIVER), "--", str(source), str(output), *flags]


def compile_program(source, output, flags=()):
    return subprocess.run(compiler_command(source, output, flags), capture_output=True, text=True, cwd=ROOT, timeout=600)


def run_reference(source):
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)],
                          capture_output=True, text=True, cwd=ROOT, timeout=600)


def run_native(binary, **options):
    return subprocess.run([str(binary)], capture_output=True, text=True, env=EMPTY_ENV, cwd="/", timeout=120, **options)


def parse_elf(data):
    """Minimal ELF64 reader: returns (header dict, program header list)."""
    if data[:4] != b"\x7fELF":
        raise AssertionError("not an ELF file")
    (e_type, e_machine, _version, e_entry, e_phoff, e_shoff, _flags, e_ehsize, e_phentsize, e_phnum,
     _shentsize, e_shnum, _shstrndx) = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
    header = {"class": data[4], "data": data[5], "type": e_type, "machine": e_machine, "entry": e_entry,
              "phoff": e_phoff, "shoff": e_shoff, "ehsize": e_ehsize, "phentsize": e_phentsize, "phnum": e_phnum,
              "shnum": e_shnum}
    phdrs = []
    for i in range(e_phnum):
        kind, flags, offset, vaddr, paddr, filesz, memsz, align = struct.unpack_from("<IIQQQQQQ", data, e_phoff + 56 * i)
        phdrs.append({"type": kind, "flags": flags, "offset": offset, "vaddr": vaddr, "filesz": filesz,
                      "memsz": memsz, "align": align})
    return header, phdrs


def check_elf(test, path):
    """The static-executable invariants every emitted binary must satisfy."""
    data = Path(path).read_bytes()
    header, phdrs = parse_elf(data)
    test.assertEqual(header["class"], 2, "ELFCLASS64")
    test.assertEqual(header["data"], 1, "little endian")
    # 0.6.1 (SEC-03): a static position-independent executable, ET_DYN without PT_INTERP / PT_DYNAMIC (the kernel picks a random base);
    # before 0.6.1 it was ET_EXEC at 0x400000
    test.assertEqual(header["type"], 3, "ET_DYN (static PIE, no relocation)")
    test.assertEqual(header["machine"], 62, "x86-64")
    test.assertEqual(header["phentsize"], 56)
    test.assertTrue(phdrs, "has program headers")
    kinds = [p["type"] for p in phdrs]
    test.assertNotIn(PT_INTERP, kinds, "no dynamic loader")
    test.assertNotIn(PT_DYNAMIC, kinds, "no dynamic section")
    for p in phdrs:
        test.assertFalse(p["flags"] & PF_W and p["flags"] & PF_X, "W^X violated by %r" % (p,))
        test.assertLessEqual(p["filesz"], p["memsz"])
        if p["type"] == PT_LOAD:
            test.assertEqual(p["vaddr"] % p["align"], p["offset"] % p["align"], "offset/vaddr congruent modulo the page")
            test.assertLessEqual(p["offset"] + p["filesz"], len(data), "segment inside the file")
        if p["type"] == PT_GNU_STACK:
            test.assertFalse(p["flags"] & PF_X, "non-executable stack")
    loads = [p for p in phdrs if p["type"] == PT_LOAD]
    test.assertTrue(any(p["flags"] & PF_X for p in loads), "an executable segment exists")
    inside = [p for p in loads if p["flags"] & PF_X and p["vaddr"] <= header["entry"] < p["vaddr"] + p["filesz"]]
    test.assertEqual(len(inside), 1, "the entry point lies in the executable segment")
    # loadable segments do not overlap in memory
    spans = sorted((p["vaddr"], p["vaddr"] + p["memsz"]) for p in loads)
    for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
        test.assertLessEqual(a1, b0, "segments overlap")
    # the loader needs no libc: the image contains no interpreter path or shared-library names
    test.assertNotIn(b"ld-linux", data)
    test.assertNotIn(b"libc.so", data)
    return header, phdrs


def differential_programs():
    return sorted(p for p in EXAMPLES.glob("*.yus")
                  if not p.name.startswith(("trap_", "unsupported_", "native_only_", "bench_")))


class NativeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="native_backend_"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def build(self, source, name=None, flags=()):
        output = self.tmp / (name or (Path(source).stem + ("_noopt" if "--no-opt" in flags else "")))
        done = compile_program(source, output, flags)
        self.assertEqual(done.returncode, 0, "compile failed: %s" % done.stderr)
        self.assertTrue(output.exists())
        return output

    def build_text(self, text, name, flags=()):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        return self.build(source, name, flags)


class DifferentialTests(NativeCase):
    """native binary (empty environment) == reference interpreter, on stdout and exit status."""

    def test_at_least_25_programs(self):
        self.assertGreaterEqual(len(differential_programs()), 25)

    def test_each_program_matches_the_reference(self):
        for program in differential_programs():
            with self.subTest(program=program.name):
                reference = run_reference(program)
                binary = self.build(program)
                check_elf(self, binary)
                native = run_native(binary)
                self.assertEqual(native.stdout, reference.stdout)
                self.assertEqual(native.returncode, reference.returncode)
                self.assertEqual(native.stderr, "")
                self.assertEqual(reference.returncode, 0, "a differential program must succeed")

    def test_runs_without_any_environment_or_interpreter(self):
        binary = self.build(EXAMPLES / "fib_rec.yus")
        done = subprocess.run([str(binary)], capture_output=True, text=True, env={}, cwd="/", timeout=60)
        self.assertEqual(done.stdout, "6765\n0\n1\n")
        self.assertEqual(done.returncode, 0)

    def test_output_is_deterministic(self):
        first = self.build(EXAMPLES / "gcd.yus", "gcd_a").read_bytes()
        second = self.build(EXAMPLES / "gcd.yus", "gcd_b").read_bytes()
        self.assertEqual(first, second)

    def test_deep_recursion_beyond_the_reference_limit(self):
        # the reference interpreter stops at about 100 frames; the native stack check allows 4 MiB
        binary = self.build(EXAMPLES / "native_only_deep.yus")
        done = run_native(binary)
        self.assertEqual(done.stdout, "100000\n")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr, "YumiScript error: maximum nesting or recursion depth exceeded\n")


class ElfStructureTests(NativeCase):
    def test_layout_of_a_minimal_program(self):
        binary = self.build_text('print("x")\n', "minimal")
        header, phdrs = check_elf(self, binary)
        self.assertEqual(header["shnum"], 0)
        flags = sorted(p["flags"] for p in phdrs if p["type"] == PT_LOAD)
        self.assertEqual(flags, [PF_R, PF_R | PF_X, PF_R | PF_W])
        self.assertEqual(header["entry"] % 16, 0)
        self.assertLess(binary.stat().st_size, 16384)

    def test_file_is_executable_and_not_writable_by_others(self):
        binary = self.build_text("print(1)\n", "mode")
        mode = binary.stat().st_mode & 0o777
        self.assertTrue(mode & 0o100)
        self.assertFalse(mode & 0o022)

    def test_checker_rejects_a_writable_executable_segment(self):
        binary = self.build_text("print(1)\n", "tamper")
        data = bytearray(binary.read_bytes())
        header, phdrs = parse_elf(bytes(data))
        index = next(i for i, p in enumerate(phdrs) if p["type"] == PT_LOAD and p["flags"] & PF_X)
        struct.pack_into("<I", data, header["phoff"] + 56 * index + 4, PF_R | PF_W | PF_X)
        broken = self.tmp / "tampered"
        broken.write_bytes(bytes(data))
        with self.assertRaises(AssertionError):
            check_elf(self, broken)

    def test_checker_rejects_an_interpreter_segment(self):
        binary = self.build_text("print(1)\n", "interp")
        data = bytearray(binary.read_bytes())
        header, phdrs = parse_elf(bytes(data))
        index = next(i for i, p in enumerate(phdrs) if p["type"] == PT_GNU_STACK)
        struct.pack_into("<I", data, header["phoff"] + 56 * index, PT_INTERP)
        broken = self.tmp / "with_interp"
        broken.write_bytes(bytes(data))
        with self.assertRaises(AssertionError):
            check_elf(self, broken)


class TrapTests(NativeCase):
    """Run-time errors: exit status 1 and a one-line message on standard error."""

    def run_trap(self, name):
        binary = self.build(EXAMPLES / name)
        check_elf(self, binary)
        return run_native(binary)

    def test_addition_overflow(self):
        done = self.run_trap("trap_overflow.yus")
        self.assertEqual(done.stdout, "9223372036854775807\n")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr, "YumiScript error: integer overflow\n")

    def test_multiplication_overflow(self):
        done = self.run_trap("trap_overflow_mul.yus")
        self.assertEqual(done.stdout, "9223372030926249001\n")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr, "YumiScript error: integer overflow\n")

    def test_negation_overflow(self):
        done = self.run_trap("trap_overflow_neg.yus")
        self.assertEqual(done.stdout, "-9223372036854775808\n")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr, "YumiScript error: integer overflow\n")

    def test_modulo_by_zero_matches_the_reference(self):
        done = self.run_trap("trap_mod_zero.yus")
        reference = run_reference(EXAMPLES / "trap_mod_zero.yus")
        self.assertEqual(done.stdout, reference.stdout)
        self.assertEqual(done.returncode, reference.returncode)
        self.assertEqual(done.stderr, "YumiScript error: integer modulo by zero\n")
        # the reference adds the source position after "YumiScript error: "
        self.assertTrue(reference.stderr.startswith("YumiScript error: "))
        # CPython 3.10 words it "integer division or modulo by zero", 3.11 and later "integer modulo by zero"
        self.assertRegex(reference.stderr.splitlines()[0], "integer (division or )?modulo by zero")

    def test_runaway_recursion_matches_the_reference(self):
        done = self.run_trap("trap_recursion.yus")
        reference = run_reference(EXAMPLES / "trap_recursion.yus")
        self.assertEqual(done.stdout, reference.stdout)
        self.assertEqual(done.returncode, reference.returncode)
        self.assertEqual(done.stderr.splitlines()[0], reference.stderr.splitlines()[0])

    def test_overflow_is_not_folded_away_by_the_optimizer(self):
        text = "print(1)\nprint(9223372036854775807 + 1)\n"
        for flags in ((), ("--no-opt",)):
            with self.subTest(flags=flags):
                binary = self.build_text(text, "fold_overflow" + ("_noopt" if flags else ""), flags)
                done = run_native(binary)
                self.assertEqual(done.stdout, "1\n")
                self.assertEqual(done.returncode, 1)
                self.assertEqual(done.stderr, "YumiScript error: integer overflow\n")

    def test_modulo_by_constant_zero_is_not_folded_away(self):
        binary = self.build_text("print(2)\nprint(5 % 0)\n", "fold_modzero")
        done = run_native(binary)
        self.assertEqual(done.stdout, "2\n")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr, "YumiScript error: integer modulo by zero\n")

    def test_minimum_int_modulo_minus_one(self):
        text = "let low = 0 - 9223372036854775807 - 1\nprint(low % -1)\nprint(low % 7)\nprint(low % -7)\n"
        binary = self.build_text(text, "min_mod")
        path = self.tmp / "min_mod.yus"
        reference = run_reference(path)
        done = run_native(binary)
        self.assertEqual(done.stdout, reference.stdout)
        self.assertEqual(done.returncode, 0)


class CompileErrorTests(NativeCase):
    """Constructs outside the profile are rejected with `native: unsupported: WHAT at LINE:COL`."""

    EXPECTED = {
        "unsupported_string_var.yus": "string value outside print at 1:9",
        "unsupported_float.yus": "literal that is not an int, a bool or a string at 1:9",
        "unsupported_list.yus": "list expression at 1:10",
        "unsupported_for.yus": "for statement at 1:1",
        "unsupported_import.yus": "std_import statement at 1:1",
        "unsupported_seven_params.yus": "more than 6 parameters at 1:1",
    }

    def reject(self, source, output_name):
        output = self.tmp / output_name
        done = compile_program(source, output)
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(output.exists(), "no output file for a rejected program")
        return done.stderr

    def test_each_unsupported_construct_is_named(self):
        for name, expected in self.EXPECTED.items():
            with self.subTest(program=name):
                message = self.reject(EXAMPLES / name, name + ".out")
                self.assertIn("native: unsupported: " + expected.split(" at ")[0], message)
                self.assertRegex(message, r"at %s\b" % re.escape(expected.split(" at ")[1]))

    def test_division_is_explained(self):
        message = self.reject(EXAMPLES / "unsupported_division.yus", "division.out")
        self.assertIn("native: unsupported: division `/`", message)
        self.assertRegex(message, r"at 1:7\b")

    def test_message_has_line_and_column_of_the_construct(self):
        source = self.tmp / "positioned.yus"
        source.write_text("print(1)\nprint(2)\n    let s = \"no\"\n")
        message = self.reject(source, "positioned.out")
        self.assertRegex(message, r"native: unsupported: .* at 3:\d+")

    def test_syntax_error_is_reported_and_leaves_no_binary(self):
        source = self.tmp / "broken.yus"
        source.write_text("let = = 3\n")
        message = self.reject(source, "broken.out")
        self.assertIn("native: syntax error", message)

    def test_unknown_function_and_arity_are_rejected(self):
        for index, text in enumerate(["print(nothing(1))\n", "fn f(a) { return a }\nprint(f(1, 2))\n"]):
            source = self.tmp / ("bad_call_%d.yus" % index)
            source.write_text(text)
            message = self.reject(source, "bad_call_%d.out" % index)
            self.assertIn("native:", message)

    def test_mixed_types_are_rejected(self):
        source = self.tmp / "mixed.yus"
        source.write_text("print(1 + true)\n")
        message = self.reject(source, "mixed.out")
        self.assertIn("native: unsupported:", message)

    def test_missing_return_value_path_is_rejected(self):
        source = self.tmp / "no_return.yus"
        source.write_text("fn f(a) {\n    if a > 0 { return 1 }\n}\nprint(f(1))\n")
        message = self.reject(source, "no_return.out")
        self.assertIn("can end without returning a value", message)

    def test_usage_error_without_arguments(self):
        done = subprocess.run(compiler_command("", "")[:-2] if False else
                              [sys.executable, str(ROOT / "yumiscript.py"), "run", str(DRIVER)],
                              capture_output=True, text=True, cwd=ROOT, timeout=120)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("usage", done.stderr)


class OptimizerTests(NativeCase):
    """The optimizer must never change what a program prints; it must also visibly shrink the IR."""

    def test_optimized_and_unoptimized_binaries_behave_the_same(self):
        for program in differential_programs():
            with self.subTest(program=program.name):
                plain = run_native(self.build(program, flags=("--no-opt",)))
                tuned = run_native(self.build(program))
                self.assertEqual(plain.stdout, tuned.stdout)
                self.assertEqual(plain.returncode, tuned.returncode)
                self.assertEqual(plain.stderr, tuned.stderr)

    def test_traps_are_identical_with_and_without_the_optimizer(self):
        for name in ("trap_overflow.yus", "trap_overflow_mul.yus", "trap_overflow_neg.yus",
                     "trap_mod_zero.yus", "trap_recursion.yus"):
            with self.subTest(program=name):
                plain = run_native(self.build(EXAMPLES / name, flags=("--no-opt",)))
                tuned = run_native(self.build(EXAMPLES / name))
                self.assertEqual((plain.stdout, plain.stderr, plain.returncode),
                                 (tuned.stdout, tuned.stderr, tuned.returncode))

    def dump(self, text, name, flags=()):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        done = compile_program(source, self.tmp / (name + ".bin"), ("--dump-ir",) + tuple(flags))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_constants_are_folded(self):
        text = "let a = 2 + 3 * 4\nprint(a)\n"
        plain = self.dump(text, "fold_plain", ("--no-opt",))
        tuned = self.dump(text, "fold_tuned")
        self.assertIn("mul 3, 4", plain)
        self.assertNotIn("mul", tuned)
        self.assertNotIn("add", tuned)
        self.assertIn("pint 14", tuned)

    def test_constant_branches_and_dead_blocks_are_removed(self):
        text = "if 1 < 2 { print(1) } else { print(2) }\nwhile false { print(3) }\n"
        plain = self.dump(text, "branch_plain", ("--no-opt",))
        tuned = self.dump(text, "branch_tuned")
        self.assertIn("br <", plain)
        self.assertNotIn("br ", tuned)
        self.assertNotIn("pint 2", tuned)
        self.assertNotIn("pint 3", tuned)
        self.assertLess(tuned.count("\n"), plain.count("\n"))

    def test_dead_pure_code_is_removed_but_trapping_code_stays(self):
        text = "fn f(x) {\n    let dead = x < 3\n    let kept = x * 2\n    return x\n}\nprint(f(4))\n"
        plain = self.dump(text, "dead_plain", ("--no-opt",))
        tuned = self.dump(text, "dead_tuned")
        self.assertIn("cmp", plain)
        self.assertNotIn("cmp", tuned)     # a comparison nobody reads: gone
        self.assertNotIn("store l", tuned) # so are the stores into locals nobody reads
        self.assertIn("mul v", tuned)      # a multiplication may overflow: it stays, it is a possible trap

    def test_every_program_shrinks_or_stays_the_same(self):
        for program in differential_programs():
            with self.subTest(program=program.name):
                plain = compile_program(program, self.tmp / "s_plain", ("--dump-ir", "--no-opt")).stdout
                tuned = compile_program(program, self.tmp / "s_tuned", ("--dump-ir",)).stdout
                self.assertLessEqual(tuned.count("\n"), plain.count("\n"))


class EncoderTests(NativeCase):
    """Known byte sequences of the hand-written x86-64 encoder (checked against the Intel SDM encodings)."""

    def test_known_encodings(self):
        relative = os.path.relpath(ROOT / "selfhost" / "native" / "x86.yus", self.tmp)
        driver = self.tmp / "encode.yus"
        driver.write_text(
            'import "%s" as asm\n'
            "asm.reset()\n"
            "asm.mov_rr(asm.RAX, asm.RBX)\n"          # 48 89 D8
            "asm.mov_rr(asm.R12, asm.R9)\n"           # 4D 89 CC
            "asm.alu_rr(asm.ADD, asm.RAX, asm.RCX)\n" # 48 01 C8
            "asm.alu_ri(asm.SUB, asm.RSP, 32)\n"      # 48 83 EC 20
            "asm.mov_ri(asm.RAX, 60)\n"               # B8 3C 00 00 00
            "asm.imul_rr(asm.RAX, asm.RCX)\n"         # 48 0F AF C1
            "asm.push(asm.R13)\n"                     # 41 55
            "asm.pop(asm.RBX)\n"                      # 5B
            "asm.cqo()\n"                             # 48 99
            "asm.idiv(asm.RCX)\n"                     # 48 F7 F9
            "asm.syscall()\n"                         # 0F 05
            "print(asm.bytes())\n" % relative)
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(driver)],
                              capture_output=True, text=True, cwd=ROOT, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        expected = [0x48, 0x89, 0xD8, 0x4D, 0x89, 0xCC, 0x48, 0x01, 0xC8, 0x48, 0x83, 0xEC, 0x20,
                    0xB8, 0x3C, 0, 0, 0, 0x48, 0x0F, 0xAF, 0xC1, 0x41, 0x55, 0x5B, 0x48, 0x99,
                    0x48, 0xF7, 0xF9, 0x0F, 0x05]
        self.assertEqual(done.stdout.strip(), "[" + ", ".join(str(b) for b in expected) + "]")


class RegisterPressureTests(NativeCase):
    """Programs that force spills and callee-saved registers; native must equal the reference."""

    def check(self, text, name):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        reference = run_reference(source)
        done = run_native(self.build(source))
        self.assertEqual(reference.returncode, 0, reference.stderr)
        self.assertEqual(done.stdout, reference.stdout)
        self.assertEqual(done.returncode, 0)

    def test_many_live_values_across_a_call(self):
        lines = ["fn id(n) { return n }", "fn f(s) {"]
        names = ["a%d" % i for i in range(12)]
        for i, n in enumerate(names):
            lines.append("    let %s = s + %d" % (n, i * 7))
        lines.append("    let t = id(s)")
        lines.append("    return " + " + ".join("%s * %d" % (n, i + 1) for i, n in enumerate(names)) + " + t")
        lines.append("}")
        lines.append("print(f(3))")
        lines.append("print(f(-5))")
        self.check("\n".join(lines) + "\n", "pressure_call")

    def test_many_live_values_without_calls(self):
        lines = ["fn f(s) {"]
        names = ["b%d" % i for i in range(14)]
        for i, n in enumerate(names):
            lines.append("    let %s = s * %d - %d" % (n, i + 1, i))
        lines.append("    return " + " + ".join("%s %% %d" % (n, i + 3) for i, n in enumerate(names)))
        lines.append("}")
        lines.append("print(f(9))")
        lines.append("print(f(0 - 4))")
        self.check("\n".join(lines) + "\n", "pressure_plain")

    def test_six_arguments_in_every_order(self):
        text = ("fn g(a, b, c, d, e, f) { return a - b * 2 + c * 3 - d * 4 + e * 5 - f * 6 }\n"
                "fn h(x, y) { return g(y, x, y, x, y, x) + g(1, 2, 3, 4, 5, x) }\n"
                "print(g(1, 2, 3, 4, 5, 6))\nprint(h(7, 11))\nprint(h(0 - 3, 2))\n")
        self.check(text, "six_args")

    def test_recursion_with_live_temporaries(self):
        text = ("fn t(n) {\n    if n == 0 { return 1 }\n    let a = n * 2\n    let b = t(n - 1)\n"
                "    let c = t(n - 1)\n    return (a + b + c) % 1000003\n}\nprint(t(12))\n")
        self.check(text, "tree_rec")


if __name__ == "__main__":
    unittest.main()

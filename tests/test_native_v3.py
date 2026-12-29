"""Tests of profile v3 (dynamic tagged values, runtime written in YumiScript) of the native x86-64 backend.

Run:  python3 -m unittest discover -s tests -p "test_native*.py"      (YUMI_NATIVE_VM=native_runtime/target/release/yumiscript is much faster)

Profile v3 is opt-in (`--profile=v3`).  Every program in examples/native/v3 is compiled to a static ELF, run with an empty
environment and compared with `python3 yumiscript.py run` on stdout and exit status.  The reference prefixes the text of a
run-time error with `FILE:LINE:COL: `; the binary knows no source position, so that prefix is removed from the reference
output before comparing (only that prefix).
"""
import os
import re
import shutil
import subprocess
import sys
import types
import unittest
from pathlib import Path

from test_native_backend import (EMPTY_ENV, NativeCase, ROOT, check_elf, compile_program, run_native, run_reference)

V3 = ROOT / "examples" / "native" / "v3"
FLAGS = ("--profile=v3",)
POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")


def v3_programs():
    return sorted(p for p in V3.glob("*.yus") if not p.name.startswith(("trap_", "unsupported_", "native_only_", "bench_")))


def same_text(text):
    """the full text, positions kept (a native error carries the reference's FILE:LINE:COL); only the CPython wording of modulo by zero is unified"""
    return text.replace("integer division or modulo by zero", "integer modulo by zero")


def strip_positions(text):
    # CPython 3.10 words modulo by zero "integer division or modulo by zero", 3.11 and later "integer modulo by zero"
    return POSITION.sub("", text).replace("integer division or modulo by zero", "integer modulo by zero")


def first_line(text):
    return text.splitlines()[0] if text else ""


class V3Case(NativeCase):
    def build_v3(self, source, name=None, extra=()):
        output = self.tmp / (name or (Path(source).stem + ("_noopt" if "--no-opt" in extra else "")))
        done = compile_program(source, output, FLAGS + tuple(extra))
        self.assertEqual(done.returncode, 0, "compile failed: %s" % done.stderr)
        return output

    def snippet(self, text, name):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        return source

    def check(self, text, name):
        """Compile a snippet, run it natively and in the reference, compare stdout, status and the first error line."""
        source = self.snippet(text, name)
        reference = run_reference(source)
        binary = self.build_v3(source, name)
        check_elf(self, binary)
        native = run_native(binary)
        self.assertEqual(same_text(native.stdout), same_text(reference.stdout))
        self.assertEqual(native.returncode, reference.returncode)
        self.assertEqual(same_text(first_line(native.stderr)), same_text(first_line(reference.stderr)))
        return native


class V3DifferentialTests(V3Case):
    def test_there_are_enough_programs(self):
        self.assertGreaterEqual(len(v3_programs()), 7)

    def test_each_program_matches_the_reference(self):
        for program in v3_programs():
            with self.subTest(program=program.name):
                reference = run_reference(program)
                binary = self.build_v3(program)
                check_elf(self, binary)
                native = run_native(binary)
                self.assertEqual(same_text(native.stdout), same_text(reference.stdout))
                self.assertEqual(native.returncode, reference.returncode)
                self.assertEqual(same_text(first_line(native.stderr)), same_text(first_line(reference.stderr)))

    def test_optimized_and_unoptimized_binaries_behave_the_same(self):
        for program in v3_programs():
            with self.subTest(program=program.name):
                plain = run_native(self.build_v3(program, extra=("--no-opt",)))
                tuned = run_native(self.build_v3(program))
                self.assertEqual((plain.stdout, plain.stderr, plain.returncode), (tuned.stdout, tuned.stderr, tuned.returncode))

    def test_output_is_deterministic(self):
        first = self.build_v3(V3 / "maps.yus", "maps_a").read_bytes()
        second = self.build_v3(V3 / "maps.yus", "maps_b").read_bytes()
        self.assertEqual(first, second)

    def test_runs_with_an_empty_environment_and_no_interpreter(self):
        binary = self.build_v3(V3 / "strings.yus")
        done = subprocess.run([str(binary)], capture_output=True, text=True, env={}, cwd="/", timeout=60)
        self.assertEqual(done.returncode, 0)
        self.assertNotEqual(done.stdout, "")


class V3NativeOnlyTests(V3Case):
    """Sizes and depths the reference interpreter cannot run (or would need minutes for): expected output is computed here."""

    def test_deep_recursion_with_stack_arguments(self):
        out = run_native(self.build_v3(V3 / "native_only_deep.yus")).stdout
        self.assertEqual(out, "20008\n2 5000 2\n")

    def test_scale(self):
        done = run_native(self.build_v3(V3 / "native_only_scale.yus"))
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "1000000 999999\n100000 9999900000 199998 false\n100000\n")

    def test_runaway_recursion_traps(self):
        binary = self.build_v3(self.snippet("fn f(n) {\n    return f(n + 1) + 1\n}\nprint(f(0))\n", "runaway"), "runaway")
        done = run_native(binary)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(first_line(done.stderr), "YumiScript error: maximum nesting or recursion depth exceeded")


class V3ErrorTests(V3Case):
    def test_integer_overflow_at_63_bits_promotes_to_a_big_integer(self):
        # 0.5.0 closed the documented difference: v3 no longer traps at 63 bits, it equals the reference (arbitrary precision)
        source = V3 / "trap_overflow.yus"
        reference = run_reference(source)
        done = run_native(self.build_v3(source))
        self.assertEqual(done.stdout, "4611686018427387903\n4611686018427387904\n")
        self.assertEqual(done.stdout, reference.stdout)
        self.assertEqual(done.returncode, 0)

    def test_uncaught_index_error_matches_reference_modulo_position(self):
        source = V3 / "trap_uncaught_index.yus"
        reference = run_reference(source)
        done = run_native(self.build_v3(source))
        self.assertEqual(done.stdout, reference.stdout)
        self.assertEqual(done.returncode, reference.returncode)
        self.assertEqual(same_text(first_line(done.stderr)), same_text(first_line(reference.stderr)))

    def test_uncaught_throw_of_non_string_values(self):
        self.check('print("a")\nthrow {"code": 7}\n', "throw_map")
        self.check("throw [1, null, true]\n", "throw_list")

    def test_catch_receives_the_thrown_value_itself(self):
        self.check('try { throw [1, {"k": null}] } catch e { print(e, len(e), e[1]) }\n', "catch_value")

    def test_runtime_error_text_matches_reference(self):
        self.check("""
try { print(1 + "a") } catch e { print(e) }
try { print("a" + 1) } catch e { print(e) }
try { print([1] + 1) } catch e { print(e) }
try { print(null[0]) } catch e { print(e) }
try { print(5[0]) } catch e { print(e) }
try { print([1, 2][2]) } catch e { print(e) }
try { print("ab"[2]) } catch e { print(e) }
try { print({"a": 1}["b"]) } catch e { print(e) }
try { print({"a": 1}[3]) } catch e { print(e) }
try { print(1 % 0) } catch e { print(e) }
try { print({} < {}) } catch e { print(e) }
try { print(1 < "a") } catch e { print(e) }
try { print(int("12x")) } catch e { print(e) }
try { print(-"a") } catch e { print(e) }
try { var m = {}
 m[[1]] = 2 } catch e { print(e) }
try { var xs = [1]
 xs[3] = 2 } catch e { print(e) }
""", "error_texts")


class V3CompileErrorTests(V3Case):
    def rejected(self, source, expected):
        output = self.tmp / (Path(source).stem + ".out")
        done = compile_program(source, output, FLAGS)
        self.assertNotEqual(done.returncode, 0)
        self.assertRegex(done.stderr, r"native: unsupported: " + re.escape(expected) + r".* at \d+:\d+|\.yus:\d+:\d+: " + re.escape(expected))
        self.assertFalse(output.exists(), "no output file for a rejected program")

    def test_unsupported_programs_are_rejected_with_a_position(self):
        # (0.6.0: round and std.math.sin used to be the examples here; they are supported now, see test_native_math.py)
        # phase 6: std.regex is supported (tests/test_native_regex.py); std.python (host Python evaluation) is the example of an unsupported std module now; std.statistics became native in 0.6.0
        self.rejected(self.snippet('import std.python as py\nprint(py.eval("1"))\n', "unsup_python"), "std.python.eval")
        self.rejected(self.snippet('import std.python as py\nlet v = py.eval("2")\nprint(v)\n', "unsup_python2"), "std.python.eval")
        # 0.6.0 stage G: lambda expressions are supported now (tests/test_native_closures.py compiles examples/native/v3/unsupported_lambda.yus);
        # phase 4: named arguments are supported (tests/test_native_named.py); a name the function does not have is still rejected
        self.rejected(self.snippet("fn f(a, b = 2) { return a + b }\nprint(f(1, c = 5))\n", "unsup_named"), "f: unknown argument c")

    def test_import_of_a_missing_file_is_a_diagnostic_with_a_position(self):
        output = self.tmp / "missing_import.out"
        done = compile_program(self.snippet("import \"no_such_module.yus\" as other\nprint(other.f())\n", "missing_import"), output, FLAGS)
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stderr, r"native: cannot read imported file .*no_such_module\.yus at 1:1")
        self.assertFalse(output.exists())

    def test_more_rejections(self):
        # phase 7: r1 was `let s = range(2)` (range outside a for loop); range as a value is supported now (test_native_range.py)
        cases = {"r1": ("let s = unknown_value\n", "unknown name: unknown_value"), "r2": ("print(nosuch(1))\n", "unknown name: nosuch"),
                 "r3": ("let a = 1\na = 2\n", "a is immutable; declare with var to reassign"), "r4": ("print(zzz)\n", "unknown name: zzz"),
                 "r5": ("let t: int | str | bool | float | null = 1\n", "type annotation int | str | bool | float | null (more than four members)"), "r6": ("fn f() {\n    let m = [1]\n    return m(x=1)\n}\n", "named arguments to a function value"),
                 "r7": ("fn f(n) {\n    class A(v: int) { fn m() { return n } }\n}\n", "class A declared inside a function or a block uses the local name n"), "r8": ("fn f(a) { return a }\nprint(f(1, a = 2))\n", "f: duplicate argument a"),
                 # an unknown name among the arguments is told before the arguments themselves, as `yumiscript check` and the reference do
                 "r9": ("print(x=missing)\n", "unknown name: missing"), "r10": ("print(len(1, x=2))\n", "named arguments require a YumiScript function")}
        for name, (text, expected) in cases.items():
            with self.subTest(case=name):
                self.rejected(self.snippet(text, name), expected)

    def test_v3_programs_are_rejected_by_the_default_profile(self):
        output = self.tmp / "v1_reject.out"
        done = compile_program(V3 / "maps.yus", output)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("native: unsupported:", done.stderr)
        self.assertFalse(output.exists())


class V3FeatureTests(V3Case):
    def test_value_semantics_corner_cases(self):
        self.check("""
var a = [[1, 2], [3]]
let b = a
let c = a[0]
a[0][0] = 9
a[1] = [4]
print(a, b, c)
var m = {"l": [1]}
let n = m
m["l"][0] = 2
let l = m["l"]
m["l"] = l + [3]
print(m, n, l)
fn grow(xs) {
    var ys = xs
    ys[0] = ys[0] + 1
    return ys
}
var z = [1]
var r = grow(grow(z))
print(z, r)
var rows = [[0], [0]]
for row in rows { print(row) }
let copy = rows
rows[1][0] = 5
print(rows, copy)
""", "cow_corner")

    def test_bool_int_equivalence_in_keys_and_comparisons(self):
        self.check('var m = {1: "a"}\nm[true] = "b"\nm[0] = "z"\nm[false] = "y"\nprint(m, len(m), 1 == true, 0 == false, true < 2)\n', "bool_keys")

    def test_f_strings_and_templates(self):
        self.check('let a = 1\nlet b = [1, "x"]\nlet c = null\nprint(f"a=$a b=$b c=$c $$ end")\n', "fstring")

    def test_lists_of_everything(self):
        self.check('let xs = [1, "a", null, true, false, [], {}, [[]], {"k": {"j": []}}]\nprint(xs, len(xs))\nfor x in xs { print(x) }\n', "mixed")

    def test_long_argument_lists_in_expressions_with_logic(self):
        self.check("""
fn f(a, b, c, d, e, g, h, i) { return [a, b, c, d, e, g, h, i] }
print(f(1 and 2, 0 or 3, not 1, 4, 5 == 5 and 6 != 7, "x", null, [1 or 0]))
fn g(a, b) { return str(a) + str(b) }
print(g(1 < 2 and 2 < 3, "z" or "q"))
""", "args_logic")

    def test_try_finally(self):
        self.check("""
fn work(n) {
    var log = []
    try {
        log = log + ["body"]
        if n > 0 { throw "boom" }
        log = log + ["ok"]
    } catch e {
        log = log + ["caught " + e]
    } finally {
        log = log + ["finally"]
    }
    return log
}
print(work(0), work(1))
try {
    try {
        throw "a"
    } finally {
        print("cleanup")
    }
} catch e { print("outer", e) }
try {
    try {
        throw "first"
    } catch e {
        throw e + "+second"
    } finally {
        print("fin after rethrow")
    }
} catch e { print(e) }
var i = 0
while i < 3 {
    try { i = i + 1 } finally { print("tick", i) }
}
try { print("x") } finally { print("y") }
""", "finally")

    def test_finally_with_uncaught_error_runs_finally_first(self):
        native = self.check('try {\n    throw "lost"\n} finally {\n    print("cleanup")\n}\nprint("not reached")\n', "fin_uncaught")
        self.assertEqual(native.stdout, "cleanup\n")


class V3LibraryTests(V3Case):
    def test_user_functions_may_shadow_builtins(self):
        # in an imported module (the entry module may not redeclare a builtin; the project's lexer does it with chr)
        (self.tmp / "shadow_lib.yus").write_text('fn chr(x) {\n    return "<" + str(x) + ">"\n}\nfn len(x) {\n    return 42\n}\n')
        self.check('import "shadow_lib.yus" as lib\nprint(lib.chr(65), lib.len("abc"), len("abc"), chr(66))\n', "shadow")

    def test_ascii_character_classes_match_reference(self):
        self.check("""
import std.string as string
for t in ["a", "Z", "5", " ", "_", "ab1", "", "a b", "\\t", "9a", "_x1", "1x", "a-b"] {
    print(string.is_letter(t), string.is_digit(t), string.is_alnum(t), string.is_space(t), string.is_identifier(t))
}
""", "classes")

    def test_non_ascii_character_classes_match_reference(self):
        # was: "fail loudly" while the Unicode tables were not part of the runtime; now exact (tests/test_native_unicode.py has the full coverage)
        self.check("""
import std.string as string
for t in ["é", "Ж", "中", "٣", "\u00a0", "a\u0301", "😀", "_é", "é1"] {
    print(string.is_letter(t), string.is_digit(t), string.is_alnum(t), string.is_space(t), string.is_identifier(t))
}
""", "uni")

    def test_free_lists_never_corrupt_data(self):
        self.check("""
import std.collections as collections
var check = 0
var pass_no = 0
while pass_no < 60 {
    let lb = collections.list_builder()
    let bb = collections.byte_buffer()
    var m = {}
    var i = 0
    while i < 40 + pass_no * 13 {
        lb.push(i * pass_no)
        bb.push(i % 256)
        m["k" + str(i % 97)] = i
        i = i + 1
    }
    let sorted_items = collections.sorted(lb.to_list())
    check = check + sorted_items[len(sorted_items) - 1] + bb.len() + len(m) + m["k5"] + lb.get(3)
    pass_no = pass_no + 1
}
print(check)
""", "free_lists")

    def test_repeated_growth_reuses_memory(self):
        source = self.snippet("""
import std.collections as collections
var pass_no = 0
var total = 0
while pass_no < 150 {
    let lb = collections.list_builder()
    let bb = collections.byte_buffer()
    var i = 0
    while i < 60000 {
        lb.push(i)
        bb.push(i % 256)
        i = i + 1
    }
    total = total + lb.len() + bb.len()
    pass_no = pass_no + 1
}
print(total)
""", "reuse")
        binary = self.build_v3(source, "reuse")
        # measured by a small helper process: a child's peak resident set also counts what its parent held at fork time,
        # and the test process itself is large after hundreds of other tests
        helper = (
            "import os, subprocess, sys\n"
            "p = subprocess.Popen([sys.argv[1]], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={})\n"
            "out = p.stdout.read(); p.stderr.read()\n"
            "_, status, usage = os.wait4(p.pid, 0)\n"
            "sys.stdout.write(out.decode() + 'MAXRSS %d\\n' % usage.ru_maxrss)\n")
        done = subprocess.run([sys.executable, "-I", "-c", helper, str(binary)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        out_text, rss_line = done.stdout.rsplit("MAXRSS ", 1)
        usage = types.SimpleNamespace(ru_maxrss=int(rss_line))
        out = out_text.encode()
        self.assertEqual(out.decode(), "%d\n" % (150 * 120000))
        # 0.5.0: dead builders and replaced arrays are collected (mark-sweep, rt/mem.yus); measured peak 13 MiB (it was about 100 MiB
        # when only replaced arrays were reused), so the bound is now much stricter
        self.assertLess(usage.ru_maxrss // 1024, 40, "peak resident set (MiB)")

    def test_out_of_memory_with_a_small_heap_limit(self):
        # the data must stay reachable: the collector frees garbage, so only live data can exhaust the heap
        source = self.snippet("var m = {}\nvar i = 0\nwhile i < 200000 {\n    m[str(i)] = [i, i, i, i]\n    i = i + 1\n}\nprint(len(m))\n", "oom")
        binary = self.build_v3(source, "oom", extra=("--heap-limit=8388608",))
        done = run_native(binary)
        self.assertEqual(done.returncode, 1)
        # 0.6.1 (SEC-02): the catchable "out of memory" error, uncaught, carries its position like every runtime error (0.6.0: the bare text)
        self.assertRegex(first_line(done.stderr), r"\AYumiScript error: \S+:\d+:\d+: out of memory\Z")


class V3SystemTests(V3Case):
    def test_readelf_agrees_that_no_segment_is_writable_and_executable(self):
        if not shutil.which("readelf"):
            self.skipTest("readelf is not installed")
        binary = self.build_v3(V3 / "trycatch.yus")
        out = subprocess.run(["readelf", "-lW", str(binary)], capture_output=True, text=True).stdout
        rows = [l for l in out.splitlines() if l.strip().startswith(("LOAD", "GNU_STACK"))]
        self.assertEqual(len([r for r in rows if r.split()[0] == "LOAD"]), 3)
        for row in rows:
            self.assertNotRegex(row, r"RWE|\sWE\s")

    def test_objdump_decodes_the_whole_code_segment_without_a_bad_opcode(self):
        if not shutil.which("objdump"):
            self.skipTest("objdump is not installed")
        binary = self.build_v3(V3 / "selfhost_encoder.yus")
        header, phdrs = check_elf(self, binary)
        code = [p for p in phdrs if p["type"] == 1 and p["flags"] & 1][0]
        raw = self.tmp / "v3_code.bin"
        raw.write_bytes(Path(binary).read_bytes()[code["offset"] + 288:code["offset"] + code["filesz"]])
        out = subprocess.run(["objdump", "-D", "-b", "binary", "-m", "i386:x86-64", str(raw)], capture_output=True, text=True).stdout
        self.assertNotIn("(bad)", out)
        self.assertGreater(out.count("\n"), 2000)

    @unittest.skipUnless(shutil.which("strace"), "strace is not installed")
    def test_strace_shows_only_write_exit_and_a_plain_rw_mmap(self):
        binary = self.build_v3(V3 / "trycatch.yus")
        trace = self.tmp / "v3_strace.txt"
        done = subprocess.run([shutil.which("strace"), "-f", "-o", str(trace), str(binary)], capture_output=True, text=True,
                              env=EMPTY_ENV, cwd="/", timeout=120)
        if not trace.exists() or "execve" not in trace.read_text():
            self.skipTest("strace could not trace here: " + done.stderr[:200])
        lines = [l.split("(")[0].split()[-1] for l in trace.read_text().splitlines() if "(" in l]
        # getrlimit(RLIMIT_STACK) once at start: the recursion limit follows the stack limit of the process (KL-19); getrandom once, at the first key of a map (SEC-28)
        self.assertTrue(set(lines) - {"execve", "+++"} <= {"write", "exit", "exit_group", "mmap", "getrlimit", "getrandom"}, set(lines))
        self.assertLessEqual(lines.count("getrandom"), 1, lines)
        self.assertEqual(lines.count("getrlimit"), 1, lines)
        for line in [l for l in trace.read_text().splitlines() if " mmap(" in l or l.startswith("mmap(")]:
            self.assertIn("PROT_READ|PROT_WRITE,", line)
            self.assertNotIn("PROT_EXEC", line)

    def test_python_host_and_rust_vm_emit_identical_binaries(self):
        # the compiler is run by the Python host here, whatever YUMI_NATIVE_VM says
        import sys
        rust = Path(os.environ.get("YUMI_NATIVE_VM") or ROOT / "native_runtime" / "target" / "release" / "yumiscript")
        if not rust.exists():
            self.skipTest("no Rust VM")
        source = V3 / "int_division.yus"
        a = self.tmp / "host_py"
        b = self.tmp / "host_rs"
        subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "selfhost/native/native_main.yus"), "--",
                        str(source), str(a), "--profile=v3"], check=True, capture_output=True, cwd=ROOT, timeout=600)
        subprocess.run([str(rust), "run", "--max-steps", "4000000000", str(ROOT / "selfhost/native/native_main.yus"), "--",
                        str(source), str(b), "--profile=v3"], check=True, capture_output=True, cwd=ROOT, timeout=600)
        self.assertEqual(a.read_bytes(), b.read_bytes())


class V3ModuleTests(V3Case):
    def test_import_cycle_is_rejected(self):
        a = self.tmp / "cyc_a.yus"
        b = self.tmp / "cyc_b.yus"
        a.write_text('import "cyc_b.yus" as b\nprint(1)\n')
        b.write_text('import "cyc_a.yus" as a\nprint(2)\n')
        done = compile_program(a, self.tmp / "cyc.out", FLAGS)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("native: unsupported: import cycle", done.stderr)

    def test_modules_run_once_in_dependency_order(self):
        native = run_native(self.build_v3(V3 / "modules_basic.yus"))
        self.assertEqual(native.stdout.splitlines()[:3], ["shared init 100", "helper init 100", "main start 3 helper"])

    def test_unknown_module_function_is_rejected(self):
        d = self.tmp
        (d / "lib1.yus").write_text("fn f() { return 1 }\n")
        main = d / "uses_lib1.yus"
        main.write_text('import "lib1.yus" as lib\nprint(lib.g())\n')
        done = compile_program(main, d / "uses_lib1.out", FLAGS)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("unknown public module member: g", done.stderr)


if __name__ == "__main__":
    unittest.main()

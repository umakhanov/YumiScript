"""Tests of profile v2 of the YumiScript-written native x86-64 backend (strings, lists, for, heap).

Run:  python3 -m unittest discover -s tests -p "test_native_backend*.py"

Profile v2 is opt-in (`--profile=v2`); the default profile is still v1 and tests/test_native_backend.py is unchanged.
The compiler under test is selfhost/native/native_main.yus, run by the reference host (`python3 yumiscript.py run`);
YUMI_NATIVE_VM=/path/to/yumiscript runs it on the Rust VM instead (the tests of both hosts must agree, see
HostAgreementTests).  Every compiled program runs with PATH=/nonexistent and an otherwise empty environment and is
compared with `python3 yumiscript.py run FILE` on stdout and exit status.
"""
import os
import re
import resource
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from test_native_backend import (EMPTY_ENV, NativeCase, ROOT, check_elf, compile_program, parse_elf, run_native,
                                 run_reference)

V2 = ROOT / "examples" / "native" / "v2"
FLAGS = ("--profile=v2",)
RUST_VM = ROOT / "native_runtime" / "target" / "release" / "yumiscript"


def v2_programs():
    return sorted(p for p in V2.glob("*.yus") if not p.name.startswith(("trap_", "unsupported_", "bench_")))


def first_error_line(text):
    return text.splitlines()[0] if text else ""


def strip_position(line):
    """'YumiScript error: /path/x.yus:4:7: list index out of range' -> 'YumiScript error: list index out of range'."""
    return re.sub(r"^(YumiScript error: )\S+:\d+:\d+: ", r"\1", line)


class V2Case(NativeCase):
    def build_v2(self, source, name=None, extra=()):
        flags = FLAGS + tuple(extra)
        output = self.tmp / (name or (Path(source).stem + ("_noopt" if "--no-opt" in extra else "")))
        done = compile_program(source, output, flags)
        self.assertEqual(done.returncode, 0, "compile failed: %s" % done.stderr)
        return output

    def build_v2_text(self, text, name, extra=()):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        return self.build_v2(source, name, extra)

    def check_against_reference(self, text, name):
        """Compile a snippet, run it natively and in the reference interpreter, compare stdout and exit status."""
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        reference = run_reference(source)
        binary = self.build_v2(source, name)
        check_elf(self, binary)
        native = run_native(binary)
        self.assertEqual(native.stdout, reference.stdout)
        self.assertEqual(native.returncode, reference.returncode)
        if reference.returncode == 0:
            self.assertEqual(native.stderr, "")
        else:
            self.assertEqual(strip_position(first_error_line(reference.stderr)), first_error_line(native.stderr))
        return native


class V2DifferentialTests(V2Case):
    def test_there_are_enough_v2_programs(self):
        self.assertGreaterEqual(len(v2_programs()), 6)

    def test_each_v2_program_matches_the_reference(self):
        for program in v2_programs():
            with self.subTest(program=program.name):
                reference = run_reference(program)
                self.assertEqual(reference.returncode, 0, reference.stderr)
                binary = self.build_v2(program)
                check_elf(self, binary)
                native = run_native(binary)
                self.assertEqual(native.stdout, reference.stdout)
                self.assertEqual(native.returncode, 0)
                self.assertEqual(native.stderr, "")

    def test_optimized_and_unoptimized_v2_binaries_behave_the_same(self):
        for program in v2_programs():
            with self.subTest(program=program.name):
                plain = run_native(self.build_v2(program, extra=("--no-opt",)))
                tuned = run_native(self.build_v2(program))
                self.assertEqual((plain.stdout, plain.stderr, plain.returncode),
                                 (tuned.stdout, tuned.stderr, tuned.returncode))

    def test_v2_output_is_deterministic(self):
        first = self.build_v2(V2 / "lists_basic.yus", "lists_a").read_bytes()
        second = self.build_v2(V2 / "lists_basic.yus", "lists_b").read_bytes()
        self.assertEqual(first, second)

    def test_v2_programs_are_rejected_by_the_default_profile(self):
        # the default profile is still v1: strings in variables, lists and `for` stay unsupported there
        snippets = (('let s = "no"\n', "string value outside print"), ("let xs = [1]\n", "list expression"),
                    ("for i in range(2) { print(i) }\n", "for statement"),
                    ("print(len(3))\n", "call of unknown function len"), ("var xs = 1\nxs[0] = 2\n", "index_assign statement"))
        for index, (text, expected) in enumerate(snippets):
            with self.subTest(snippet=text):
                source = self.tmp / ("v1_snippet_%d.yus" % index)
                source.write_text(text)
                output = self.tmp / ("v1_snippet_%d.out" % index)
                done = compile_program(source, output)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("native: unsupported: " + expected, done.stderr)
                self.assertFalse(output.exists())
        for program in v2_programs():
            with self.subTest(program=program.name):
                output = self.tmp / ("v1_" + program.name)
                done = compile_program(program, output)
                self.assertNotEqual(done.returncode, 0, "a v2 program must not compile in the default profile")
                self.assertIn("native: unsupported:", done.stderr)
                self.assertFalse(output.exists())


class V2StringTests(V2Case):
    SNIPPETS = {
        "concat_chain": 'var s = ""\nfor i in range(20) { s = s + str(i) + "," }\nprint(s, len(s))\n',
        "unicode_len": 'print(len("é"), len("日本語"), len("😀"), len("a😀é日"), len("") )\n'
                       'print("日本" + "語", len("日本" + "語"))\n',
        "equality": 'print("" == "", "a" == "", "ab" == "ab", "ab" != "ac", "é" == "é", "abc" == "abd", "abc" != "abc")\n',
        "empty_operands": 'let e = ""\nprint(e + e == "", len(e + "x" + e), "[" + e + "]")\n',
        "str_of_int": 'print(str(0), str(-1), str(10), str(9223372036854775807), str(-9223372036854775807 - 1))\n'
                      'print(len(str(-9223372036854775807 - 1)), str(5) + str(6) == "56")\n',
        "value_semantics": 'var a = "x"\nlet b = a\na = a + "y"\nlet c = a\na = a + "z"\nprint(a, b, c)\n',
        "functions": 'fn twice(s: str) -> str { return s + s }\nfn pick(flag: bool, a: str, b: str) -> str {\n'
                     '    if flag { return a }\n    return b\n}\nprint(twice("ab"), pick(true, "t", "f"), pick(1 > 2, "t", "f"))\n'
                     'print(twice(twice(twice("q"))))\n',
        "globals_and_locals": 'var g = "g"\nfn grow() -> str {\n    g = g + "!"\n    return g\n}\n'
                              'print(grow(), grow(), g)\n',
        "conditions": 'let s = "go"\nvar n = 0\nwhile n < 3 and s == "go" { n = n + 1 }\nprint(n)\n'
                      'if s != "go" { print("no") } else if s == "go" { print("yes") }\n',
        "escapes": 'print("tab\\t|", "quote\\"", \'single\\\'\', "line\\nbreak", len("a\\nb"))\n',
        "print_mixed": 'print("n=" + str(3), 4, true, "end")\nprint()\n',
        "many_live_strings": "\n".join(
            ["fn f(s: str) -> str {"]
            + ['    let a%d = s + "%d"' % (i, i) for i in range(12)]
            + ['    let t = s + s', "    return " + " + ".join("a%d" % i for i in range(12)) + " + t", "}",
               'print(f("<"))', 'print(len(f("ab")))']) + "\n",
    }

    def test_string_snippets_match_the_reference(self):
        for name, text in self.SNIPPETS.items():
            with self.subTest(snippet=name):
                self.check_against_reference(text, "str_" + name)

    def test_length_counts_code_points_not_bytes(self):
        # documented difference to a naive byte string: len() follows the reference (code points)
        native = self.check_against_reference('print(len("日本語"), len("😀"))\n', "str_len_code_points")
        self.assertEqual(native.stdout, "3 1\n")


class V2ListTests(V2Case):
    SNIPPETS = {
        "kinds": 'let a = [1, -2, 3]\nlet b = [true, false]\nlet c = ["x", "yy", ""]\n'
                 'print(len(a), len(b), len(c), a[0], a[-1], b[1], c[1], len(c[2]))\n',
        "value_semantics_copy": 'var a = [1, 2, 3]\nlet b = a\na[0] = 100\nprint(a[0], b[0])\n'
                                'var c = a\nc[1] = 7\nprint(a[1], c[1], b[1])\n',
        "param_is_not_aliased": 'fn change(xs: list[int]) -> list[int] {\n    var y = xs\n    y[0] = -1\n    return y\n}\n'
                                'let orig = [5, 6]\nlet changed = change(orig)\nprint(orig[0], changed[0], orig[1], changed[1])\n',
        "for_snapshot": 'var xs = [1, 2, 3]\nfor x in xs {\n    xs[2] = 50\n    print(x)\n}\nprint(xs[2])\n',
        "for_break_continue": 'var out = ""\nfor x in [1, 2, 3, 4, 5, 6] {\n    if x % 2 == 0 { continue }\n'
                              '    if x > 4 { break }\n    out = out + str(x)\n}\nprint(out)\n',
        "negative_indexes": 'let xs = [10, 20, 30]\nlet i = 0 - 1\nprint(xs[-3], xs[-1], xs[i], xs[i - 1], xs[i - 2])\n',
        "assign_negative": 'var xs = ["a", "b", "c"]\nxs[-1] = "z"\nxs[-3] = "y"\nprint(xs[0] + xs[1] + xs[2])\n',
        "list_of_computed": 'fn sq(n: int) -> int { return n * n }\nlet xs = [sq(2), sq(3) + 1, len([1, 2]) * 4]\n'
                            'print(xs[0], xs[1], xs[2])\n',
        "empty_with_annotation": 'let e: list[str] = []\nvar f: list[int] = []\nprint(len(e), len(f))\n'
                                 'f = f + [1]\nprint(len(f), f[0])\nfor x in e { print(x) }\n',
        "nested_loops_over_lists": 'let rows = [1, 2, 3]\nlet cols = ["a", "b"]\nvar out = ""\n'
                                   'for r in rows { for c in cols { out = out + c + str(r) + " " } }\nprint(out)\n',
        "append_and_concat": 'var xs: list[int] = []\nfor i in range(6) { xs = append(xs, i) }\nlet ys = xs + xs\n'
                             'print(len(xs), len(ys), ys[6], ys[-1])\n',
        "list_global_modified_in_function": 'var log: list[str] = []\nfn note(s: str) {\n    log = append(log, s)\n}\n'
                                            'note("a")\nnote("b")\nprint(len(log), log[0] + log[1])\n',
        "many_live_lists": "\n".join(
            ["fn f(n: int) -> int {"]
            + ["    let l%d = [n + %d, n * %d, %d]" % (i, i, i + 1, i) for i in range(10)]
            + ["    let t = len([n, n])", "    return " + " + ".join("l%d[%d]" % (i, i % 3) for i in range(10)) + " + t", "}",
               "print(f(3))", "print(f(-4))"]) + "\n",
    }

    def test_list_snippets_match_the_reference(self):
        for name, text in self.SNIPPETS.items():
            with self.subTest(snippet=name):
                self.check_against_reference(text, "list_" + name)

    def test_index_errors_match_the_reference_modulo_position(self):
        cases = {
            "read_past_end": 'let xs = [1, 2]\nprint("before")\nprint(xs[2])\n',
            "read_negative_past_start": 'let xs = ["a"]\nprint(xs[-2])\n',
            "read_empty": 'let e: list[bool] = []\nprint(e[0])\n',
            "write_past_end": 'var xs = [1, 2]\nxs[2] = 3\n',
            "write_negative_past_start": 'var xs = [1, 2]\nxs[-3] = 3\n',
            "read_computed": 'fn f() -> int { return 9 }\nlet xs = [1]\nprint(xs[f()])\n',
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                native = self.check_against_reference(text, "list_err_" + name)
                self.assertEqual(native.returncode, 1)

    def test_error_messages_text(self):
        for name in ("trap_index", "trap_index_negative", "trap_index_empty"):
            with self.subTest(program=name):
                binary = self.build_v2(V2 / (name + ".yus"))
                done = run_native(binary)
                self.assertEqual(done.returncode, 1)
                self.assertEqual(done.stderr, "YumiScript error: list index out of range\n")
                reference = run_reference(V2 / (name + ".yus"))
                self.assertEqual(done.stdout, reference.stdout)
                self.assertEqual(strip_position(first_error_line(reference.stderr)), first_error_line(done.stderr))
        for name in ("trap_assign_index", "trap_assign_negative"):
            with self.subTest(program=name):
                binary = self.build_v2(V2 / (name + ".yus"))
                done = run_native(binary)
                self.assertEqual(done.returncode, 1)
                self.assertEqual(done.stderr, "YumiScript error: list assignment index out of range\n")
                reference = run_reference(V2 / (name + ".yus"))
                self.assertEqual(done.stdout, reference.stdout)
                self.assertEqual(strip_position(first_error_line(reference.stderr)), first_error_line(done.stderr))


class V2ForTests(V2Case):
    SNIPPETS = {
        "range_forms": 'for i in range(3) { print(i) }\nfor i in range(2, 5) { print(i) }\nfor i in range(5, 2) { print(i) }\n'
                       'for i in range(0) { print(i) }\nfor i in range(-2, 1) { print(i) }\n',
        "bounds_evaluated_once": 'var n = 3\nvar seen = 0\nfor i in range(0, n) {\n    n = n + 5\n    seen = seen + 1\n}\nprint(seen, n)\n',
        "loop_variable_is_fresh": 'var total = 0\nfor i in range(4) {\n    let doubled = i * 2\n    total = total + doubled\n}\nprint(total)\n',
        "nested_with_break": 'var pairs = 0\nfor i in range(1, 8) {\n    for j in range(1, 8) {\n        if j > i { break }\n'
                             '        if (i + j) % 3 == 0 { continue }\n        pairs = pairs + 1\n    }\n}\nprint(pairs)\n',
        "for_in_function_with_return": 'fn first_over(xs: list[int], limit: int) -> int {\n    for x in xs {\n'
                                       '        if x > limit { return x }\n    }\n    return -1\n}\n'
                                       'print(first_over([1, 5, 9], 4), first_over([1, 2], 4))\n',
        "range_with_len": 'let xs = ["a", "b", "c"]\nvar out = ""\nfor i in range(len(xs)) { out = out + str(i) + xs[i] }\nprint(out)\n',
        "range_bound_with_logic": 'var n = 0\nfor i in range(1, 4) { for j in range(i, 4) { if i < j and j < 3 or i == 3 { n = n + 1 } } }\nprint(n)\n',
        "top_level_loop_variable_does_not_leak": 'for i in range(2) { print(i) }\nlet i = 10\nprint(i)\n',
    }

    def test_for_snippets_match_the_reference(self):
        for name, text in self.SNIPPETS.items():
            with self.subTest(snippet=name):
                self.check_against_reference(text, "for_" + name)

    def test_loop_variable_is_immutable_like_in_the_reference(self):
        source = self.tmp / "for_assign.yus"
        source.write_text("for i in range(3) { i = 5 }\n")
        output = self.tmp / "for_assign.out"
        done = compile_program(source, output, FLAGS)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("native: unsupported: assignment to immutable i", done.stderr)
        self.assertNotEqual(run_reference(source).returncode, 0)


class V2EvaluationOrderTests(V2Case):
    def test_print_evaluates_all_arguments_before_printing(self):
        # the reference evaluates every argument first; native used to interleave evaluation and output
        text = ('fn tag(s: str) -> str {\n    print("eval " + s)\n    return s\n}\n'
                'print(tag("p"), tag("q"), tag("r"))\n')
        native = self.check_against_reference(text, "order_print")
        self.assertEqual(native.stdout, "eval p\neval q\neval r\np q r\n")

    def test_trap_in_a_later_argument_prevents_earlier_output(self):
        text = 'let xs = [1]\nprint("first", xs[3])\n'
        native = self.check_against_reference(text, "order_trap")
        self.assertEqual(native.stdout, "")

    def test_index_assignment_evaluates_index_before_value(self):
        text = ('fn t(tag: str, n: int) -> int {\n    print(tag)\n    return n\n}\nvar xs = [1, 2]\n'
                'xs[t("index", 1)] = t("value", 9)\nprint(xs[1])\n')
        native = self.check_against_reference(text, "order_index_assign")
        self.assertEqual(native.stdout, "index\nvalue\n9\n")

    def test_arguments_are_evaluated_left_to_right_with_logic_inside(self):
        text = ('fn t(tag: str, ok: bool) -> bool {\n    print(tag)\n    return ok\n}\n'
                'print(t("a", true) == (t("b", false) or t("c", true)), t("d", false) and t("e", true))\n')
        self.check_against_reference(text, "order_logic")


class V2HeapTests(V2Case):
    def test_heap_is_a_read_write_anonymous_mmap_and_elf_stays_w_xor_x(self):
        binary = self.build_v2(V2 / "strings_basic.yus")
        header, phdrs = check_elf(self, binary)       # includes the W^X check on every program header
        self.assertEqual(sorted(p["flags"] for p in phdrs if p["type"] == 1), [4, 5, 6])
        # code bytes of the allocator: mov edx, 3 (PROT_READ|PROT_WRITE) and mov r10d, 0x22 (MAP_PRIVATE|MAP_ANONYMOUS)
        data = binary.read_bytes()
        self.assertIn(bytes([0xBA, 3, 0, 0, 0, 0x41, 0xBA, 0x22, 0, 0, 0]), data)
        self.assertNotIn(bytes([0xBA, 7, 0, 0, 0, 0x41, 0xBA]), data, "no PROT_EXEC")

    @unittest.skipUnless(shutil.which("readelf"), "readelf is not installed")
    def test_readelf_agrees_that_no_segment_is_writable_and_executable(self):
        # independent of our own ELF reader: binutils' readelf lists the program headers
        for name in ("strings_basic.yus", "lists_basic.yus"):
            binary = self.build_v2(V2 / name, "readelf_" + name)
            done = subprocess.run([shutil.which("readelf"), "-lW", str(binary)], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            # 0.6.1 (SEC-03): a static position-independent executable (ET_DYN); 0.6.0 wrote ET_EXEC
            self.assertIn("DYN (", done.stdout)
            self.assertNotIn("INTERP", done.stdout)
            self.assertNotIn("DYNAMIC", done.stdout)
            rows = [line for line in done.stdout.splitlines() if line.lstrip().startswith(("LOAD", "GNU_STACK"))]
            self.assertEqual(len(rows), 4)
            for row in rows:
                self.assertNotRegex(row, r"\bRWE\b", row)
            self.assertEqual(sum(1 for row in rows if re.search(r"\sR E\s", row)), 1)
            self.assertEqual(sum(1 for row in rows if re.search(r"\sRW\s+0x1000", row)), 1)

    @unittest.skipUnless(shutil.which("strace"), "strace is not installed")
    def test_strace_shows_only_write_exit_and_a_plain_rw_mmap(self):
        binary = self.build_v2(V2 / "algorithms.yus")
        trace = self.tmp / "strace.txt"
        done = subprocess.run([shutil.which("strace"), "-f", "-o", str(trace), str(binary)], capture_output=True, text=True,
                              env=EMPTY_ENV, cwd="/", timeout=120)
        if not trace.exists() or "execve" not in trace.read_text():
            self.skipTest("strace could not trace here: " + done.stderr[:200])
        lines = [l.split("(")[0].split()[-1] for l in trace.read_text().splitlines() if "(" in l]
        names = set(lines) - {"execve", "+++"}
        # getrlimit(RLIMIT_STACK) once at start: the recursion limit follows the stack limit of the process (KL-19)
        self.assertTrue(names <= {"write", "exit", "exit_group", "mmap", "getrlimit"}, names)
        self.assertEqual(lines.count("getrlimit"), 1, lines)
        mmaps = [l for l in trace.read_text().splitlines() if " mmap(" in l or l.startswith("mmap(")]
        self.assertTrue(mmaps, "the program allocates")
        for line in mmaps:
            self.assertIn("PROT_READ|PROT_WRITE,", line)
            self.assertNotIn("PROT_EXEC", line)
            self.assertIn("MAP_PRIVATE|MAP_ANONYMOUS", line)

    @unittest.skipUnless(shutil.which("strace"), "strace is not installed")
    def test_a_program_that_does_not_allocate_never_calls_mmap(self):
        binary = self.build_v2_text('let n = 3\nvar i = 0\nwhile i < n { i = i + 1 }\nprint(i, len("abc"), "x" == "x")\n', "no_alloc")
        trace = self.tmp / "strace_noalloc.txt"
        subprocess.run([shutil.which("strace"), "-f", "-o", str(trace), str(binary)], capture_output=True, text=True,
                       env=EMPTY_ENV, cwd="/", timeout=60)
        if not trace.exists() or "execve" not in trace.read_text():
            self.skipTest("strace could not trace here")
        self.assertNotIn("mmap(", trace.read_text())

    def test_out_of_memory_trap_with_a_small_heap_limit(self):
        binary = self.build_v2(V2 / "trap_oom.yus", "oom_small", extra=("--heap-limit=1048576",))
        done = run_native(binary)
        self.assertEqual(done.stderr, "YumiScript error: out of memory\n")
        self.assertEqual(done.returncode, 1)
        lines = done.stdout.splitlines()
        self.assertGreater(len(lines), 5)
        # the string doubled `rounds` times: lengths printed are exactly 2, 4, 8, ...
        for index, line in enumerate(lines):
            self.assertEqual(line, "%d %d" % (index + 1, 2 ** (index + 1)))
        self.assertLessEqual(2 ** len(lines), 1048576)

    def test_a_limit_smaller_than_the_first_request_traps_at_once(self):
        # a 64-byte ceiling: the first allocation (16 bytes) fits no chunk, nothing is mapped, nothing is printed
        binary = self.build_v2(V2 / "trap_oom.yus", "oom_tiny", extra=("--heap-limit=64",))
        done = run_native(binary)
        self.assertEqual(done.stderr, "YumiScript error: out of memory\n")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, "")

    def test_out_of_memory_when_the_kernel_refuses_mmap(self):
        binary = self.build_v2(V2 / "trap_oom.yus", "oom_rlimit")      # default 2 GiB limit

        def limit_address_space():
            resource.setrlimit(resource.RLIMIT_AS, (48 * 1024 * 1024, 48 * 1024 * 1024))

        done = subprocess.run([str(binary)], capture_output=True, text=True, env=EMPTY_ENV, cwd="/", timeout=120,
                              preexec_fn=limit_address_space)
        self.assertEqual(done.stderr, "YumiScript error: out of memory\n")
        self.assertEqual(done.returncode, 1)
        self.assertGreater(len(done.stdout.splitlines()), 5)

    def test_allocation_counts_against_the_limit_across_chunks(self):
        # 45 strings of 128 KiB are about 6 MiB of heap: that fits 256 MiB and does not fit 4 MiB
        text = ('var s = "x"\nfor i in range(17) { s = s + s }\nvar keep: list[str] = []\n'
                'for i in range(45) { keep = append(keep, s + str(i)) }\nprint(len(keep), len(keep[44]))\n')
        fits = self.build_v2_text(text, "chunks_fit", extra=("--heap-limit=268435456",))
        done = run_native(fits)
        self.assertEqual((done.stdout, done.returncode), ("45 131074\n", 0))
        tight = self.build_v2_text(text, "chunks_tight", extra=("--heap-limit=4194304",))
        done = run_native(tight)
        self.assertEqual((done.stderr, done.returncode), ("YumiScript error: out of memory\n", 1))

    def test_memory_is_never_reused_so_the_limit_is_a_hard_ceiling(self):
        # documented behaviour: no garbage collection; a loop that allocates garbage forever stops at the limit
        text = 'var i = 0\nwhile true {\n    let junk = str(i) + "............................................."\n    i = i + 1\n}\n'
        binary = self.build_v2_text(text, "garbage", extra=("--heap-limit=8388608",))
        done = run_native(binary)
        self.assertEqual((done.stderr, done.returncode), ("YumiScript error: out of memory\n", 1))


class V2CompileErrorTests(V2Case):
    EXPECTED = {
        "unsupported_map.yus": ("map expression", "1:9"),
        "unsupported_string_index.yus": ("indexing a string", "2:7"),
        "unsupported_for_string.yus": ("for over a string", "1:10"),
        "unsupported_nested_list.yus": ("list of list[int]", "1:10"),
        "unsupported_range_step.yus": ("range with 3 arguments", "1:10"),
        "unsupported_range_value.yus": ("range outside a for loop", "1:9"),
        "unsupported_string_order.yus": ("ordering of strings", "1:7"),
        "unsupported_list_equality.yus": ("comparison of lists", "1:7"),
        "unsupported_str_of_bool.yus": ("str of bool", "1:7"),
        "unsupported_mixed_list.yus": ("list with elements of different types", "1:10"),
        "unsupported_empty_list.yus": ("empty list literal without a type annotation", "1:10"),
        "unsupported_string_arith.yus": ("arithmetic on str", "1:7"),
        "unsupported_string_condition.yus": ("str as a condition", "2:4"),
        "unsupported_float.yus": ("literal that is not an int, a bool or a string", "1:9"),
        "unsupported_import.yus": ("import statement", "1:1"),
        "unsupported_nested_assign.yus": ("nested indexed assignment", "2:1"),
        "unsupported_assign_let_list.yus": ("assignment to immutable xs", "2:1"),
        "unsupported_fstring.yus": ("template expression", "2:7"),
        "unsupported_wrong_element.yus": ("storing str into list[int] xs", "2:1"),
        "unsupported_string_plus_int.yus": ("arithmetic on str", "1:7"),
        "unsupported_variable_named_len.yus": ("variable named len", "1:1"),
    }

    def test_each_unsupported_v2_construct_is_named_with_its_position(self):
        for name, (what, where) in self.EXPECTED.items():
            with self.subTest(program=name):
                output = self.tmp / (name + ".out")
                done = compile_program(V2 / name, output, FLAGS)
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(output.exists(), "no output file for a rejected program")
                self.assertIn("native: unsupported: " + what, done.stderr)
                self.assertRegex(done.stderr, r"at %s\b" % re.escape(where))

    def test_every_unsupported_example_is_listed(self):
        on_disk = {p.name for p in V2.glob("unsupported_*.yus")}
        self.assertEqual(on_disk, set(self.EXPECTED))

    def test_unsupported_programs_are_valid_in_the_reference_or_clearly_outside_the_profile(self):
        # honesty check: the rejected programs really are YumiScript programs the reference accepts
        for name in ("unsupported_map.yus", "unsupported_string_index.yus", "unsupported_for_string.yus",
                     "unsupported_range_step.yus", "unsupported_string_order.yus", "unsupported_list_equality.yus",
                     "unsupported_str_of_bool.yus", "unsupported_string_arith.yus", "unsupported_float.yus"):
            with self.subTest(program=name):
                self.assertEqual(run_reference(V2 / name).returncode, 0)

    def test_unknown_profile_is_an_error(self):
        output = self.tmp / "bad_profile.out"
        done = compile_program(V2 / "lists_basic.yus", output, ("--profile=v9",))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("unknown profile", done.stderr)
        self.assertFalse(output.exists())

    def test_mixed_up_types_are_rejected_not_miscompiled(self):
        cases = {
            "str_param_as_int": 'fn f(s: str) -> int { return s }\nprint(f("a"))\n',
            "int_for_str_param": 'fn f(s: str) -> str { return s }\nprint(f(3))\n',
            "unannotated_str_param": 'fn f(s) { return s }\nprint(f("a"))\n',
            "list_for_int": 'let xs = [1]\nprint(xs + 1)\n',
            "int_list_for_str_list": 'let xs: list[str] = [1]\n',
            "compare_str_int": 'print("a" == 1)\n',
            "return_mixed": 'fn f(n: int) {\n    if n > 0 { return "x" }\n    return 1\n}\nprint(f(1))\n',
            "print_a_list": 'print([1, 2])\n',
            "len_of_int": 'print(len(5))\n',
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                source = self.tmp / (name + ".yus")
                source.write_text(text)
                output = self.tmp / (name + ".out")
                done = compile_program(source, output, FLAGS)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("native: unsupported:", done.stderr)
                self.assertFalse(output.exists())


class V2OptimizerTests(V2Case):
    def dump(self, text, name, extra=()):
        source = self.tmp / (name + ".yus")
        source.write_text(text)
        done = compile_program(source, self.tmp / (name + ".bin"), FLAGS + ("--dump-ir",) + tuple(extra))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_checked_list_operations_are_never_removed(self):
        text = "let xs = [1, 2]\nlet unused = xs[5]\nvar ys = xs\nys[7] = 1\n"
        tuned = self.dump(text, "keep_checks")
        self.assertIn("lget", tuned)
        self.assertIn("lset", tuned)
        binary = self.tmp / "keep_checks.bin"
        done = run_native(binary)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr, "YumiScript error: list index out of range\n")

    def test_dead_pure_string_and_list_code_is_removed(self):
        text = "fn f(s: str, xs: list[int]) -> int {\n    let a = len(s)\n    let b = s == \"x\"\n    let c = len(xs)\n    return 1\n}\nprint(f(\"q\", [1]))\n"
        plain = self.dump(text, "dead_v2_plain", ("--no-opt",))
        tuned = self.dump(text, "dead_v2_tuned")
        self.assertIn("slen", plain)
        self.assertIn("seq", plain)
        self.assertIn("llen", plain)
        function = tuned.split("function f_f")[1].split("function main")[0]
        self.assertNotIn("slen", function)
        self.assertNotIn("seq", function)
        self.assertNotIn("llen", function)

    def test_operands_of_v2_instructions_are_forwarded(self):
        # a literal stored in a variable and then concatenated must reach `sadd` as the constant itself
        text = 'let a = "x"\nlet b = a + "y"\nprint(b)\n'
        plain = self.dump(text, "fwd_plain", ("--no-opt",))
        tuned = self.dump(text, "fwd_tuned")
        self.assertIn("load", plain)
        self.assertRegex(tuned, r"sadd s\d+, s\d+")
        self.assertNotIn("load g", tuned.split("function main")[1].split("sadd")[0])

    def test_v2_programs_do_not_grow_under_optimization(self):
        for program in v2_programs():
            with self.subTest(program=program.name):
                plain = compile_program(program, self.tmp / "p_plain", FLAGS + ("--dump-ir", "--no-opt")).stdout
                tuned = compile_program(program, self.tmp / "p_tuned", FLAGS + ("--dump-ir",)).stdout
                self.assertLessEqual(tuned.count("\n"), plain.count("\n"))


class V2EncoderTests(V2Case):
    """Byte sequences of the new encoder forms, worked out by hand from the Intel SDM (and cross-checked with objdump)."""

    PROGRAM = (
        'import "%s" as asm\n'
        "asm.reset()\n"
        "asm.mov_rm(asm.RAX, asm.RBX, 8)\n"                      # 48 8B 43 08
        "asm.mov_mr(asm.RSP, 8, asm.RCX)\n"                      # 48 89 4C 24 08
        "asm.mov_rm_index8(asm.RAX, asm.RAX, asm.RCX, 8)\n"      # 48 8B 44 C8 08
        "asm.movzx_rm8(asm.RAX, asm.RDI, 0)\n"                   # 0F B6 07
        "asm.lea_rm(asm.RSI, asm.RDI, 8)\n"                      # 48 8D 77 08
        "asm.rep_movsb()\n"                                      # F3 A4
        "asm.rep_movsq()\n"                                      # F3 48 A5
        "asm.shl_ri(asm.RDI, 3)\n"                               # 48 C1 E7 03
        "asm.mov_mr(asm.R12, 0, asm.RAX)\n"                      # 49 89 04 24
        "asm.mov_rm(asm.RAX, asm.R13, 0)\n"                      # 49 8B 45 00
        "asm.alu_rm(asm.CMP, asm.RCX, asm.RSI, 0)\n"             # 48 3B 0E
        "asm.mov_mr_index8(asm.R8, asm.R10, 8, asm.RDX)\n"       # 4B 89 54 D0 08
        "asm.mov_m8r(asm.RSI, 0, asm.RDX)\n"                     # 88 16
        "print(asm.bytes())\n"
    )
    EXPECTED = [0x48, 0x8B, 0x43, 0x08, 0x48, 0x89, 0x4C, 0x24, 0x08, 0x48, 0x8B, 0x44, 0xC8, 0x08, 0x0F, 0xB6, 0x07,
                0x48, 0x8D, 0x77, 0x08, 0xF3, 0xA4, 0xF3, 0x48, 0xA5, 0x48, 0xC1, 0xE7, 0x03, 0x49, 0x89, 0x04, 0x24,
                0x49, 0x8B, 0x45, 0x00, 0x48, 0x3B, 0x0E, 0x4B, 0x89, 0x54, 0xD0, 0x08, 0x88, 0x16]

    def test_new_encodings(self):
        relative = os.path.relpath(ROOT / "selfhost" / "native" / "x86.yus", self.tmp)
        driver = self.tmp / "encode_v2.yus"
        driver.write_text(self.PROGRAM % relative)
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(driver)],
                              capture_output=True, text=True, cwd=ROOT, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "[" + ", ".join(str(b) for b in self.EXPECTED) + "]")

    @unittest.skipUnless(shutil.which("ndisasm"), "ndisasm is not installed")
    def test_expected_bytes_disassemble_to_the_intended_instructions(self):
        # independent check of the table above: a disassembler (not our encoder) reads the expected bytes
        raw = self.tmp / "expected.bin"
        raw.write_bytes(bytes(self.EXPECTED))
        done = subprocess.run(["ndisasm", "-b", "64", str(raw)], capture_output=True, text=True, timeout=60)
        text = done.stdout.lower()
        for fragment in ("mov rax,[rbx+0x8]", "mov [rsp+0x8],rcx", "mov rax,[rax+rcx*8+0x8]", "movzx eax,byte [rdi]",
                         "lea rsi,[rdi+0x8]", "rep movsb", "rep movsq", "shl rdi,byte 0x3", "mov [r12],rax",
                         "mov rax,[r13+0x0]", "cmp rcx,[rsi]", "mov [r8+r10*8+0x8],rdx", "mov [rsi],dl"):
            self.assertIn(fragment, text)

    @unittest.skipUnless(shutil.which("objdump"), "objdump is not installed")
    def test_the_whole_code_segment_of_a_v2_binary_disassembles_without_bad_opcodes(self):
        binary = self.build_v2(V2 / "algorithms.yus", "disasm_all")
        data = binary.read_bytes()
        header, phdrs = parse_elf(data)
        code = next(p for p in phdrs if p["type"] == 1 and p["flags"] & 1)
        done = subprocess.run(["objdump", "-D", "-b", "binary", "-mi386:x86-64", "-M", "intel",
                               "--start-address=%d" % 0x120, "--stop-address=%d" % code["filesz"], str(binary)],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(done.stdout.count("\n"), 500)
        self.assertNotIn("(bad)", done.stdout)


class V2RegisterPressureTests(V2Case):
    def test_six_string_and_list_arguments(self):
        text = ('fn g(a: str, b: list[int], c: str, d: int, e: list[str], f: str) -> str {\n'
                '    return a + c + f + str(b[0] + d) + e[1] + str(len(b) + len(e))\n}\n'
                'fn h(x: str, y: list[int]) -> str { return g(x, y, x + x, len(x), [x, "z"], "!") + g("p", [7], "q", 3, ["r", "s"], "t") }\n'
                'print(g("a", [1, 2], "c", 3, ["d", "e"], "f"))\nprint(h("w", [9, 8, 7]))\n')
        self.check_against_reference(text, "pressure_args")

    def test_values_live_across_allocating_calls_in_a_loop(self):
        lines = ["fn build(n: int) -> str {"]
        names = ["s%d" % i for i in range(9)]
        for i, name in enumerate(names):
            lines.append('    let %s = str(n + %d) + "-"' % (name, i))
        lines += ['    var out = ""', "    var k = 0", "    while k < 3 {",
                  "        out = out + " + " + ".join(names), "        k = k + 1", "    }",
                  "    return out + str(len(out))", "}", "print(build(1))", "print(build(-20))"]
        self.check_against_reference("\n".join(lines) + "\n", "pressure_loop")

    def test_recursion_that_allocates(self):
        text = ('fn depth(n: int) -> str {\n    if n == 0 { return "" }\n    return depth(n - 1) + str(n % 10)\n}\n'
                'fn weave(n: int, xs: list[int]) -> list[int] {\n    if n == 0 { return xs }\n    return weave(n - 1, xs + [n * n])\n}\n'
                'print(depth(40))\nprint(len(depth(90)))\nlet w = weave(30, [0])\nprint(len(w), w[30], w[-1])\n')
        self.check_against_reference(text, "recursion_alloc")

    def test_deep_recursion_with_strings_beyond_the_reference_limit(self):
        # native only: the reference interpreter stops at about 100 frames
        binary = self.build_v2_text('fn d(n: int) -> str {\n    if n == 0 { return "" }\n    return "a" + d(n - 1)\n}\n'
                                    'print(len(d(5000)))\n', "deep_strings")
        done = run_native(binary)
        self.assertEqual((done.stdout, done.returncode, done.stderr), ("5000\n", 0, ""))


class V2PerformanceSanityTests(V2Case):
    def test_quadratic_append_of_a_few_thousand_elements_completes(self):
        # no growth strategy: each append copies the list (O(n^2) time and memory); 3000 elements is about 36 MB
        text = ('var xs: list[int] = []\nfor i in range(3000) { xs = append(xs, i) }\n'
                'var total = 0\nfor x in xs { total = total + x }\nprint(len(xs), total)\n')
        binary = self.build_v2_text(text, "append_3000")
        done = run_native(binary)
        self.assertEqual((done.stdout, done.returncode), ("3000 4498500\n", 0))


class RandomProgramGenerator:
    """Seeded generator of small well-typed v2 programs (ints, strings, int lists, loops, branches).
    Values are kept small (assignments are reduced with `% 1000`) so the reference's big integers never matter."""

    WORDS = ['""', '"a"', '"bc"', '"\u00e9"', '"\u65e5\u672c"', '"x y"']

    def __init__(self, rng):
        self.rng = rng
        self.ints, self.strs, self.lists, self.mut = [], [], [], []      # mut: assignable (var) int names
        self.lines = []
        self.serial = 0
        self.loop_depth = 0

    def name(self, prefix):
        self.serial += 1
        return "%s%d" % (prefix, self.serial)

    def int_expr(self, depth=0):
        r = self.rng
        kinds = ["lit", "lit"] + (["var"] * 3 if self.ints else []) + (["len_s", "len_l", "get"] if depth < 2 else [])
        kind = r.choice(kinds + (["bin", "bin", "mod"] if depth < 2 else []))
        if kind == "lit":
            return str(r.randint(0, 20))
        if kind == "var":
            return r.choice(self.ints)
        if kind == "len_s":
            return "len(%s)" % self.str_expr(depth + 1)
        if kind == "len_l" and self.lists:
            return "len(%s)" % r.choice(self.lists)
        if kind == "get" and self.lists:
            xs = r.choice(self.lists)
            return "%s[(%s) %% len(%s)]" % (xs, self.int_expr(depth + 1), xs)
        if kind == "bin":
            return "(%s %s %s)" % (self.int_expr(depth + 1), r.choice(["+", "-", "*"]), self.int_expr(depth + 1))
        if kind == "mod":
            return "(%s %% %d)" % (self.int_expr(depth + 1), r.randint(1, 9))
        return str(r.randint(0, 9))

    def str_expr(self, depth=0):
        r = self.rng
        kind = r.choice(["lit", "lit"] + (["var"] * 3 if self.strs else []) + (["str", "cat"] if depth < 2 else []))
        if kind == "lit":
            return r.choice(self.WORDS)
        if kind == "var":
            return r.choice(self.strs)
        if kind == "str":
            return "str(%s)" % self.int_expr(depth + 1)
        return "(%s + %s)" % (self.str_expr(depth + 1), self.str_expr(depth + 1))

    def bool_expr(self, depth=0):
        r = self.rng
        kind = r.choice(["lt", "eq_i", "eq_s", "ne_s"] + (["and", "or", "not"] if depth < 2 else []))
        if kind == "lt":
            return "%s %s %s" % (self.int_expr(1), r.choice(["<", "<=", ">", ">="]), self.int_expr(1))
        if kind == "eq_i":
            return "%s %s %s" % (self.int_expr(1), r.choice(["==", "!="]), self.int_expr(1))
        if kind == "eq_s":
            return "%s == %s" % (self.str_expr(1), self.str_expr(1))
        if kind == "ne_s":
            return "%s != %s" % (self.str_expr(1), self.str_expr(1))
        if kind == "not":
            return "not (%s)" % self.bool_expr(depth + 1)
        return "(%s) %s (%s)" % (self.bool_expr(depth + 1), kind, self.bool_expr(depth + 1))

    def emit(self, indent, text):
        self.lines.append("    " * indent + text)

    def statement(self, indent):
        r = self.rng
        kind = r.choice(["let_i", "let_s", "let_l", "print", "print", "assign", "set", "append", "if", "for_range", "for_list"])
        if kind == "let_i":
            n = self.name("i")
            self.emit(indent, "var %s = %s %% 1000" % (n, self.int_expr()))
            self.ints.append(n)
            self.mut.append(n)
        elif kind == "let_s":
            n = self.name("s")
            self.emit(indent, "var %s = %s" % (n, self.str_expr()))
            self.strs.append(n)
        elif kind == "let_l":
            n = self.name("l")
            items = ", ".join(self.int_expr(1) + " % 1000" for _ in range(r.randint(1, 4)))
            self.emit(indent, "var %s = [%s]" % (n, items))
            self.lists.append(n)
        elif kind == "print":
            parts = [self.str_expr(), self.int_expr(), self.bool_expr()]
            r.shuffle(parts)
            self.emit(indent, "print(%s)" % ", ".join(parts[: r.randint(1, 3)]))
        elif kind == "assign":
            if self.mut and r.random() < 0.5:
                self.emit(indent, "%s = %s %% 1000" % (r.choice(self.mut), self.int_expr()))
            elif self.strs:
                target = r.choice(self.strs)
                self.emit(indent, "%s = %s + %s" % (target, self.str_expr(1), r.choice(self.WORDS)))
        elif kind == "set" and self.lists:
            xs = r.choice(self.lists)
            self.emit(indent, "%s[(%s) %% len(%s)] = %s %% 1000" % (xs, self.int_expr(1), xs, self.int_expr(1)))
        elif kind == "append" and self.lists and self.loop_depth < 2:
            xs = r.choice(self.lists)
            self.emit(indent, "%s = append(%s, %s %% 1000)" % (xs, xs, self.int_expr(1)))
        elif kind == "if" and indent < 3:
            self.emit(indent, "if %s {" % self.bool_expr())
            self.block(indent + 1, r.randint(1, 3))
            if r.random() < 0.5:
                self.emit(indent, "} else {")
                self.block(indent + 1, r.randint(1, 2))
            self.emit(indent, "}")
        elif kind == "for_range" and indent < 3:
            v = self.name("k")
            self.emit(indent, "for %s in range(%s, %s) {" % (v, r.randint(0, 2), r.randint(1, 5)))
            self.ints.append(v)
            self.loop_depth += 1
            self.block(indent + 1, r.randint(1, 3))
            self.loop_depth -= 1
            self.ints.remove(v)
            self.emit(indent, "}")
        elif kind == "for_list" and self.lists and indent < 3:
            xs = r.choice(self.lists)
            v = self.name("e")
            self.emit(indent, "for %s in %s {" % (v, xs))
            self.ints.append(v)
            self.loop_depth += 1
            self.block(indent + 1, r.randint(1, 3))
            self.loop_depth -= 1
            self.ints.remove(v)
            self.emit(indent, "}")

    def block(self, indent, count):
        # names declared inside a block are not visible after it
        saved = (list(self.ints), list(self.strs), list(self.lists), list(self.mut))
        for _ in range(count):
            self.statement(indent)
        self.ints, self.strs, self.lists, self.mut = saved
        self.emit(indent, "print(%s)" % self.int_expr(1)) if indent else None

    def program(self, size=25):
        self.emit(0, 'var seed = %d' % self.rng.randint(0, 99))
        self.ints.append("seed")
        self.mut.append("seed")
        for _ in range(size):
            self.statement(0)
        return "\n".join(self.lines) + "\n"


class V2RandomProgramTests(V2Case):
    SEEDS = range(20)

    def test_seeded_random_programs_match_the_reference(self):
        import random
        for seed in self.SEEDS:
            with self.subTest(seed=seed):
                text = RandomProgramGenerator(random.Random(seed)).program()
                native = self.check_against_reference(text, "random_%d" % seed)
                self.assertEqual(native.returncode, 0)
                self.assertGreater(len(native.stdout), 0)

    def test_generator_is_deterministic(self):
        import random
        self.assertEqual(RandomProgramGenerator(random.Random(3)).program(), RandomProgramGenerator(random.Random(3)).program())


class HostAgreementTests(V2Case):
    @unittest.skipUnless(RUST_VM.exists(), "the Rust runtime is not built")
    def test_python_host_and_rust_vm_emit_identical_binaries(self):
        for name in ("strings_basic.yus", "lists_basic.yus", "range_for.yus", "algorithms.yus"):
            with self.subTest(program=name):
                python_out = self.tmp / ("host_py_" + name)
                rust_out = self.tmp / ("host_rs_" + name)
                a = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "selfhost/native/native_main.yus"),
                                    "--", str(V2 / name), str(python_out), *FLAGS], capture_output=True, text=True, cwd=ROOT, timeout=600)
                b = subprocess.run([str(RUST_VM), "run", "--max-steps", "4000000000", str(ROOT / "selfhost/native/native_main.yus"),
                                    "--", str(V2 / name), str(rust_out), *FLAGS], capture_output=True, text=True, cwd=ROOT, timeout=600)
                self.assertEqual(a.returncode, 0, a.stderr)
                self.assertEqual(b.returncode, 0, b.stderr)
                self.assertEqual(python_out.read_bytes(), rust_out.read_bytes())


if __name__ == "__main__":
    unittest.main()

"""The AArch64 backend of the YumiScript native compiler (selfhost/native/targets/aarch64/codegen_a64.yus, driver main_a64.yus), profile v3.

What is compared with what (nothing here is a claim about real AArch64 hardware: the AArch64 programs run under qemu-aarch64 user-mode emulation, or
natively when the test runs on an AArch64 Linux host with a prepared reference):
  * every program is compiled twice from the same source, with the x86-64 seed compiler and with the AArch64 compiler (itself a native x86-64 ELF
    built from main_a64.yus by the seed); the x86-64 binary runs natively, the AArch64 binary under qemu; standard output, standard error, exit status
    must be equal (and for the programs written for this test also equal to the Python reference, after removing its `FILE:LINE:COL: ` prefixes);
  * the compiler for the YumiScript language, built for AArch64 and run under qemu, compiles programs to x86-64 ELF files that are BYTE-IDENTICAL to
    the ones the x86-64 compiler writes (including the compiler compiling itself);
  * the system-call layer (files, directories, processes, pipes, signals, sockets, poll) is exercised with the probe programs of the repository.
Needs: bootstrap/yumic-seed (a Linux x86-64 ELF), qemu-aarch64-static (platform/fetch_test_tools.sh).  Without them the tests SKIP (a skip is not a pass;
YUMI_PLATFORM_STRICT=1 turns a missing tool into a failure).
"""
import atexit
from yumiscript_core.version import VERSION
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from _support import EM_AARCH64, PT_INTERP, PT_LOAD, ROOT, applicable, build_native, compiler, elf_info, host_is_linux_x86_64, llvm_tool, require, tool

TARGET = ROOT / "selfhost" / "native" / "targets" / "aarch64"
PROGRAMS = Path(__file__).resolve().parent / "programs"
POSITION = re.compile(r"(?<!\S)[^\s:]+\.yus:\d+:\d+: ")

_work = None
_a64c = []
_built = {}


def work_dir():
    global _work
    if _work is None:
        _work = Path(tempfile.mkdtemp(prefix="yumiscript-a64be-"))
        atexit.register(shutil.rmtree, str(_work), True)
    return _work


def qemu():
    if platform.machine() in ("aarch64", "arm64") and sys.platform.startswith("linux"):
        return None
    return tool("qemu-aarch64-static")


def environment(test):
    applicable(test, host_is_linux_x86_64(), "the seed compiler and the reference binaries are Linux x86-64 ELF files")
    require(test, compiler() is not None, "native compiler not found (bootstrap/yumic-seed or $YUMIC)")
    require(test, qemu() is not None or platform.machine() in ("aarch64", "arm64"), "qemu-aarch64-static missing (platform/fetch_test_tools.sh)")


def a64c():
    """The AArch64 compiler: a native x86-64 ELF built once from main_a64.yus by the x86-64 compiler."""
    if not _a64c:
        out = work_dir() / "yumic-a64"
        done = build_native(TARGET / "main_a64.yus", out)
        if done.returncode != 0:
            raise AssertionError("building main_a64.yus failed:\n" + done.stdout + done.stderr)
        _a64c.append(out)
    return _a64c[0]


def build_x86(source, extra=()):
    key = ("x86", str(source), tuple(extra))
    if key not in _built:
        out = work_dir() / ("x86_%d" % len(_built))
        done = build_native(source, out, *extra)
        if done.returncode != 0:
            raise AssertionError("x86-64 build of %s failed:\n%s%s" % (source, done.stdout, done.stderr))
        _built[key] = out
    return _built[key]


def build_a64(source, extra=()):
    key = ("a64", str(source), tuple(extra))
    if key not in _built:
        out = work_dir() / ("a64_%d" % len(_built))
        done = subprocess.run([str(a64c()), "build", str(source), "-o", str(out), *extra], capture_output=True, text=True, timeout=600)
        if done.returncode != 0:
            raise AssertionError("AArch64 build of %s failed:\n%s%s" % (source, done.stdout, done.stderr))
        _built[key] = out
    return _built[key]


def launch(exe, args, aarch64):
    return [str(exe), *args] if not aarch64 or qemu() is None else [qemu(), str(exe), *args]


def run(exe, args=(), aarch64=False, **kw):
    kw.setdefault("timeout", 600)
    kw.setdefault("capture_output", True)
    kw.setdefault("env", {})
    return subprocess.run(launch(exe, args, aarch64), **kw)


def tree_listing(root):
    """(relative path, kind, mode, size, sha256 of the contents) of everything under root."""
    rows = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in sorted(dirnames + filenames):
            path = Path(dirpath) / name
            st = path.lstat()
            kind = "link" if stat.S_ISLNK(st.st_mode) else "dir" if stat.S_ISDIR(st.st_mode) else "file"
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if kind == "file" else (os.readlink(path) if kind == "link" else "")
            rows.append((str(path.relative_to(root)), kind, stat.S_IMODE(st.st_mode), st.st_size if kind == "file" else 0, digest))
    return sorted(rows)


class Differential(unittest.TestCase):
    """Mixin: compare the x86-64 build with the AArch64 build of a program."""

    def setUp(self):
        environment(self)

    def compare(self, source, args=(), env=None, stdin=None, setup=None, norm=None, extra=()):
        x86, a64 = build_x86(source, extra), build_a64(source, extra)
        results = []
        for aarch64, exe in ((False, x86), (True, a64)):
            cwd = Path(tempfile.mkdtemp(prefix="cwd-", dir=work_dir()))
            if setup:
                setup(cwd)
            done = run(exe, args, aarch64, env=dict(env or {}), input=stdin, cwd=cwd)
            out, err = done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")
            if norm:
                out, err = norm(out), norm(err)
                out, err = out.replace(str(cwd), "<cwd>"), err.replace(str(cwd), "<cwd>")
            else:
                out, err = out.replace(str(cwd), "<cwd>"), err.replace(str(cwd), "<cwd>")
            results.append((done.returncode, out, err, tree_listing(cwd)))
        self.assertEqual(results[0][0], results[1][0], "exit status (x86 %r / aarch64 %r) stderr %r" % (results[0][0], results[1][0], results[1][2][:300]))
        self.assertEqual(results[0][1], results[1][1], "standard output")
        self.assertEqual(results[0][2], results[1][2], "standard error")
        self.assertEqual(results[0][3], results[1][3], "files left in the working directory")
        return results[1]


# ------------------------------------------------------------------------------------------------------------------------------ the toolchain

class Toolchain(unittest.TestCase):
    def setUp(self):
        environment(self)

    def test_elf_structure_and_static_linking(self):
        exe = build_a64(PROGRAMS / "a64_scalars.yus")
        info = elf_info(exe)
        self.assertEqual(info["machine"], EM_AARCH64)
        self.assertNotIn(PT_INTERP, [h["type"] for h in info["phdrs"]])
        for h in info["phdrs"]:
            if h["type"] == PT_LOAD:
                self.assertEqual(h["align"], 0x10000)
                self.assertEqual(h["offset"] % 0x10000, h["vaddr"] % 0x10000)
                self.assertNotEqual(h["flags"] & 3, 3, "a segment is writable and executable")

    def test_every_code_word_disassembles(self):
        objdump = llvm_tool("llvm-objdump")
        require(self, objdump is not None, "llvm-objdump with the AArch64 target is missing")
        exe = build_a64(PROGRAMS / "a64_closures.yus")
        text = subprocess.run([objdump, "-d", "--triple=aarch64", str(exe)], capture_output=True, text=True, timeout=300).stdout
        instructions = [l for l in text.splitlines() if re.match(r"\s+[0-9a-f]+:\s", l) and int(l.split(":")[0], 16) >= 0x400120]
        self.assertGreater(len(instructions), 5000)
        bad = [l for l in instructions if "<unknown>" in l or "\t.inst" in l or "\t.word" in l]
        self.assertEqual(bad[:5], [], "words that are not instructions")

    def test_profiles_other_than_v3_are_refused(self):
        for profile in ("--profile=v1", "--profile=v2"):
            done = subprocess.run([str(a64c()), "build", str(ROOT / "examples" / "hello.yus"), "-o", str(work_dir() / "refused"), profile], capture_output=True, text=True)
            self.assertEqual(done.returncode, 1)
            self.assertIn("profile v3 only", done.stdout + done.stderr)
        self.assertFalse((work_dir() / "refused").exists())

    def test_an_untranslated_system_call_is_refused_at_compile_time(self):
        rt = work_dir() / "rt_with_unknown_call"
        shutil.copytree(ROOT / "selfhost" / "native" / "rt", rt)
        core = (rt / "core.yus").read_text()
        self.assertIn("sys(60, code)", core)
        (rt / "core.yus").write_text(core.replace("sys(60, code)", "sys(999, code)"))
        done = subprocess.run([str(a64c()), "build", str(ROOT / "examples" / "hello.yus"), "-o", str(work_dir() / "refused2"), "--runtime-dir=" + str(rt)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("system call number 999", done.stdout + done.stderr)
        self.assertFalse((work_dir() / "refused2").exists())

    def test_every_system_call_number_of_the_runtime_has_a_translation(self):
        # the numbers are scanned in the runtime sources (stage G's files): when G adds a call, this test says which number the AArch64 backend lacks
        text = (TARGET / "codegen_a64.yus").read_text()
        direct = re.search(r"let DIRECT = \{([^}]*)\}", text).group(1)
        known = {int(k) for k in re.findall(r"(\d+):", direct)}
        start = text.index("fn emit_syscall")
        known |= {int(n) for n in re.findall(r"n == (\d+)", text[start:text.index("fn gen_sys")])}
        used = {}
        for path in sorted((ROOT / "selfhost" / "native" / "rt").glob("*.yus")):
            for number in re.findall(r"\bsys\((\d+)", path.read_text()):
                used.setdefault(int(number), path.name)
        self.assertGreater(len(used), 40)
        self.assertEqual({n: f for n, f in used.items() if n not in known}, {})

    def test_syntax_error_is_reported_like_the_x86_compiler(self):
        bad = work_dir() / "bad.yus"
        bad.write_text("let x = \n")
        a = subprocess.run([str(a64c()), "build", str(bad), "-o", str(work_dir() / "bad_a64")], capture_output=True, text=True)
        x = subprocess.run([str(compiler()), "build", str(bad), "-o", str(work_dir() / "bad_x86"), "--profile=v3"], capture_output=True, text=True)
        self.assertEqual((a.returncode, a.stdout), (x.returncode, x.stdout))
        self.assertNotEqual(a.returncode, 0)


# ------------------------------------------------------------------------------------------------------------------------------ programs

NEW_PROGRAMS = ["a64_scalars", "a64_strings", "a64_collections", "a64_closures", "a64_exceptions", "a64_numeric", "a64_gc"]
NO_REFERENCE = {"a64_gc"}                  # uses native_gc / native_mem_stats, which the reference does not have

EXAMPLES = ["ackermann", "arith", "bool_fn", "break_continue", "collatz", "compare", "deep_recursion", "digit_sum", "early_return", "expr_stmt_call",
            "factorial", "fib_rec", "gcd", "globals_fn", "hello", "if_else", "logic", "many_args", "mod_python", "mutual", "native_only_deep",
            "nested_loops", "power", "prime_count", "print_multi", "shadow_scope", "short_circuit", "squares", "trap_mod_zero", "trap_overflow",
            "trap_overflow_mul", "trap_overflow_neg", "trap_recursion", "vars", "while_sum"]
EXAMPLES_V3 = ["annotations", "builders", "calls", "cow_values", "float_division", "float_literal", "int_division", "maps", "modules_basic", "native_only_deep",
               "native_only_scale", "scalars", "selfhost_encoder", "strings", "trap_overflow", "trap_uncaught_index", "trycatch"]
EXAMPLES_V2 = ["algorithms", "lists_basic", "logic_in_operands", "range_for", "strings_basic", "trap_assign_index", "trap_assign_negative", "trap_index",
               "trap_index_empty", "bench_sieve", "list_growth"]


class Programs(Differential):
    def test_new_programs_equal_x86_and_reference(self):
        for name in NEW_PROGRAMS:
            with self.subTest(program=name):
                source = PROGRAMS / (name + ".yus")
                code, out, err, _ = self.compare(source)
                if name == "a64_exceptions":
                    self.assertEqual(code, 1)
                    self.assertIn("uncaught exception: uncaught at the end", err)
                else:
                    self.assertEqual(code, 0, err)
                self.assertGreater(len(out), 50)
                if name not in NO_REFERENCE and sys.version_info[:2] == (3, 13):
                    ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], capture_output=True, text=True, timeout=600)
                    # full texts, positions included: the reference names the real path, the default build the file name (directory-independent)
                    plain = ref.stdout.replace(str(source.resolve().parent) + "/", "").replace(str(source.parent) + "/", "")
                    self.assertEqual(plain, out, "differs from the Python reference")

    def test_examples_native(self):
        for name in EXAMPLES:
            with self.subTest(program=name):
                self.compare(ROOT / "examples" / "native" / (name + ".yus"))

    def test_examples_v3(self):
        for name in EXAMPLES_V3:
            with self.subTest(program=name):
                self.compare(ROOT / "examples" / "native" / "v3" / (name + ".yus"))

    def test_examples_v2(self):
        for name in EXAMPLES_V2:
            with self.subTest(program=name):
                self.compare(ROOT / "examples" / "native" / "v2" / (name + ".yus"))

    def test_garbage_collector_under_stress(self):
        # YUMI_GC_STRESS=3 collects at every third allocation: a live value held only in a register or on the stack must survive
        for name in ("a64_collections", "a64_closures", "a64_strings", "a64_numeric"):
            with self.subTest(program=name):
                source = PROGRAMS / (name + ".yus")
                a = run(build_a64(source), (), True, env={"YUMI_GC_STRESS": "3"})
                plain = run(build_x86(source), ())
                self.assertEqual((a.returncode, a.stdout, a.stderr), (plain.returncode, plain.stdout, plain.stderr))

    def test_long_branch_form_gives_the_same_results(self):
        # --far-branches emits every conditional branch between blocks as `b.!cc skip; b target` (the form used automatically when a function is over 1 MiB)
        for name in ("a64_closures", "a64_collections", "a64_exceptions"):
            with self.subTest(program=name):
                source = PROGRAMS / (name + ".yus")
                near = run(build_a64(source), (), True)
                far = run(build_a64(source, ("--far-branches",)), (), True)
                self.assertNotEqual(build_a64(source).read_bytes(), build_a64(source, ("--far-branches",)).read_bytes())
                self.assertEqual((far.returncode, far.stdout, far.stderr), (near.returncode, near.stdout, near.stderr))

    def test_huge_frames_and_many_arguments(self):
        # a function with 4500 locals has a frame over 32 KiB (offsets that no single load / store can reach), another takes 40 arguments
        lines = ["fn big(n) {"] + ["    var v%d = n + %d" % (i, i) for i in range(4500)]
        lines += ["    return " + " + ".join("v%d" % i for i in range(0, 4500, 250)), "}", "print(big(1))", "print(big(7) - big(1))"]
        params = ", ".join("p%d" % i for i in range(40))
        lines += ["fn wide(%s) {" % params, "    return " + " + ".join("p%d * %d" % (i, i + 1) for i in range(40)), "}",
                  "print(wide(%s))" % ", ".join(str(i) for i in range(40)), "let w = wide", "print(w(%s))" % ", ".join(str(2 * i) for i in range(40))]
        src = work_dir() / "frames.yus"
        src.write_text("\n".join(lines) + "\n")
        code, out, err, _ = self.compare(src)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "%d\n%d\n%d\n%d\n" % (sum(1 + i for i in range(0, 4500, 250)), 6 * 18, sum(i * (i + 1) for i in range(40)), sum(2 * i * (i + 1) for i in range(40))))

    def test_heap_limit_is_enforced(self):
        src = work_dir() / "oom.yus"
        src.write_text('var keep = []\nvar i = 0\nwhile i < 100000000 {\n    keep = keep + ["x" * 1000 + str(i)]\n    i = i + 1\n}\n')
        a = build_a64(src, ("--heap-limit=33554432",))
        done = run(a, (), True)
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"out of memory", done.stderr)

    def test_stack_depth_limit_and_exit_status(self):
        src = work_dir() / "recur.yus"
        src.write_text("fn f(n) {\n    return f(n + 1) + 1\n}\nprint(f(0))\n")
        done = run(build_a64(src), (), True)
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"maximum nesting or recursion depth exceeded", done.stderr)


# ------------------------------------------------------------------------------------------------------------------------------ the compiler on AArch64

class CompilerOnAarch64(unittest.TestCase):
    """selfhost/yumic.yus compiled to AArch64 and run under qemu: a large YumiScript program (maps, strings, lists, files, closures, exceptions, GC)."""

    def setUp(self):
        environment(self)

    def compiler_a64(self):
        return build_a64(ROOT / "selfhost" / "yumic.yus")

    def test_version(self):
        done = run(self.compiler_a64(), ("version",), True)
        self.assertEqual((done.returncode, done.stdout), (0, ("yumic %s (written in YumiScript)\n" % VERSION).encode()))

    def test_output_is_byte_identical_to_the_x86_compiler(self):
        exe = self.compiler_a64()
        for source in ("examples/hello.yus", "examples/calculator.yus", "examples/native/v3/trycatch.yus", "examples/native/v3/maps.yus"):
            with self.subTest(source=source):
                out_a = work_dir() / ("by_a64_" + Path(source).stem)
                out_x = work_dir() / ("by_x86_" + Path(source).stem)
                a = run(exe, ("build", source, "-o", str(out_a), "--profile=v3"), True, cwd=ROOT)
                x = subprocess.run([str(compiler()), "build", source, "-o", str(out_x), "--profile=v3"], capture_output=True, cwd=ROOT)
                self.assertEqual((a.returncode, a.stdout, a.stderr), (x.returncode, x.stdout, x.stderr))
                self.assertEqual(out_a.read_bytes(), out_x.read_bytes())

    def test_diagnostics_are_identical(self):
        exe = self.compiler_a64()
        bad = work_dir() / "diag.yus"
        bad.write_text('let x = 1\nlet y = [1, 2\n')
        a = run(exe, ("check", str(bad)), True)
        x = subprocess.run([str(compiler()), "check", str(bad)], capture_output=True)
        self.assertEqual((a.returncode, a.stdout, a.stderr), (x.returncode, x.stdout, x.stderr))
        self.assertNotEqual(a.returncode, 0)

    def test_compiler_compiles_itself_to_the_same_file(self):
        # without the store of the runtime (docs/FAST_BUILD_RU.md): a compiler fills it only for the system on which it runs
        out_a = work_dir() / "yumic_by_a64"
        a = run(self.compiler_a64(), ("build", "selfhost/yumic.yus", "-o", str(out_a), "--profile=v3", "--store-for=none"), True, cwd=ROOT)
        self.assertEqual(a.returncode, 0, a.stderr)
        out_x = work_dir() / "yumic_by_x86"
        x = subprocess.run([str(compiler()), "build", "selfhost/yumic.yus", "-o", str(out_x), "--profile=v3", "--store-for=none"], capture_output=True, cwd=ROOT)
        self.assertEqual(x.returncode, 0)
        self.assertEqual(out_a.read_bytes(), out_x.read_bytes())

    def test_aarch64_generator_run_on_aarch64_builds_the_same_aarch64_compiler(self):
        # the AArch64 code generator, itself compiled for AArch64 and run under qemu, writes the same AArch64 executable as the x86-64 build of the generator
        gen = build_a64(TARGET / "main_a64.yus")
        out_a = work_dir() / "a64c_by_a64"
        a = run(gen, ("build", "examples/hello.yus", "-o", str(out_a)), True, cwd=ROOT)
        self.assertEqual(a.returncode, 0, a.stderr)
        out_x = work_dir() / "hello_by_x86_gen"
        x = subprocess.run([str(a64c()), "build", "examples/hello.yus", "-o", str(out_x)], capture_output=True, cwd=ROOT)
        self.assertEqual(x.returncode, 0)
        self.assertEqual(out_a.read_bytes(), out_x.read_bytes())


# ------------------------------------------------------------------------------------------------------------------------------ system call layer

def fixture(cwd):
    (cwd / "d1").mkdir()
    (cwd / "d1" / "inner.txt").write_text("inner\n")
    (cwd / "d3").mkdir()
    (cwd / "d3" / "other.txt").write_text("other\n")
    (cwd / "d4").mkdir()
    (cwd / "a.txt").write_bytes(b"alpha\nbeta\n" * 100)
    (cwd / "empty").write_bytes(b"")
    (cwd / "ro.txt").write_text("read only\n")
    (cwd / "ro.txt").chmod(0o444)
    (cwd / "link").symlink_to("a.txt")
    (cwd / "dir link").symlink_to("d1")
    (cwd / "unicode é日本").write_text("u\n")
    for p in sorted(cwd.rglob("*"), key=lambda p: -len(p.parts)):
        if not p.is_symlink():
            os.utime(p, ns=(1700000000 * 10**9, 1700000123 * 10**9 + 456))


def strip_mtime(text):
    return re.sub(r"\b1\d{18}\b", "<mtime>", text)


class SystemLayer(Differential):
    FS = ROOT / "tests" / "g2_programs" / "fs_probe.yus"

    def test_files_and_directories(self):
        cases = [("list", "."), ("listlines", "d1"), ("list", "nothere"), ("list", "a.txt"), ("stat", "a.txt"), ("stat", "d1"), ("stat", "link"), ("lstat", "link"),
                 ("lstat", "nothere"), ("size", "a.txt"), ("size", "d1"), ("chmod", "a.txt", "420"), ("chmod", "nothere", "420"), ("remove", "a.txt"),
                 ("remove", "nothere"), ("remove", "d1"), ("rmdir", "d4"), ("rmdir", "d1"), ("rmdir", "nothere"), ("mkdirp", "x/y/z"), ("mkdirp", "a.txt/q"),
                 ("mkdirp", "d1"), ("realpath", "link"), ("realpath", "dir link/inner.txt"), ("realpath", "nothere"), ("chunk", "a.txt", "3", "50"),
                 ("chunk", "a.txt", "5000", "10"), ("sha256file", "a.txt"), ("sha256bytes", "a.txt"), ("sha256file", "empty"), ("readbytes", "unicode é日本"),
                 ("readbytes", "ro.txt"), ("hmac", "key", "msg"), ("write_err", "to stderr"), ("write",)]
        for case in cases:
            with self.subTest(case=case):
                self.compare(self.FS, case, setup=fixture, norm=strip_mtime)

    def test_stdin_reading(self):
        for mode, data in (("lines", b"one\ntwo\r\nthree"), ("lines", b""), ("lines", b"x" * 100000 + b"\n" + b"y\n")):
            with self.subTest(mode=mode, size=len(data)):
                self.compare(self.FS, (mode,), stdin=data)
        probe = ROOT / "tests" / "g2_programs" / "stdio_probe.yus"
        for args, data in ((("frames",), b"Content-Length: 5\r\n\r\nhelloContent-Length: 2\r\n\r\nab"), (("exact", "4"), b"abcdef"), (("lines",), b"a\nb\n"), (("errors",), b"")):
            with self.subTest(args=args):
                self.compare(probe, args, stdin=data)

    def test_std_files_probe(self):
        probe = ROOT / "examples" / "native" / "system" / "files_probe.yus"
        text = ROOT / "examples" / "native" / "system" / "files_probe.yus"
        self.assertTrue(text.exists())
        for args in (("read_text", "a.txt"), ("read_text", "nothere"), ("write_text", "w.txt", "hello"), ("write_text", "d1/w.txt", "é"), ("write_text", "d1", "x"),
                     ("read_bytes", "ro.txt"), ("write_bytes", "b.bin", "1,2,255"), ("exists", "a.txt"), ("exists", "nothere"), ("exists", "d1"),
                     ("write_text", "ro.txt", "overwrite a read-only file"), ("write_text", "link", "through a symlink"), ("make_executable", "a.txt"),
                     ("make_executable", "nothere")):
            with self.subTest(args=args):
                self.compare(probe, args, setup=fixture, norm=strip_mtime)

    def test_rename(self):
        probe = ROOT / "tests" / "g2_programs" / "rename_probe.yus"
        self.compare(probe, (), setup=fixture, norm=strip_mtime)

    def test_directory_listing_helpers(self):
        probe = ROOT / "tests" / "g2_programs" / "list_probe.yus"
        self.compare(probe, (), setup=fixture, norm=strip_mtime)
        self.compare(ROOT / "tests" / "g2_programs" / "probe_dirs.yus", ("d1", "a.txt", "nothere", "link"), setup=fixture)

    def test_cli_environment_exit_and_log(self):
        cli = ROOT / "examples" / "native" / "system" / "cli_probe.yus"
        # the probe prints system.platform() and system.architecture(): each build names its own processor, everything else is equal
        lines = {}
        for aarch64, exe in ((False, build_x86(cli)), (True, build_a64(cli))):
            out = run(exe, (), aarch64, env={}).stdout.decode()
            lines[aarch64] = [line for line in out.splitlines() if line.startswith("Linux ")]
        self.assertEqual(lines, {False: ["Linux x86_64"], True: ["Linux aarch64"]})
        self.compare(cli, ("a", "--flag", "--opt=v", "é", "--", "-x"), env={"HOME": "/h", "EMPTY": ""}, norm=lambda text: text.replace("\nLinux aarch64\n", "\nLinux x86_64\n"))
        exit_probe = ROOT / "examples" / "native" / "system" / "exit_probe.yus"
        for args in (("code", "0"), ("code", "7"), ("code", "255"), ("code", "256"), ("code", "-1")):
            with self.subTest(args=args):
                self.compare(exit_probe, args)
        self.compare(ROOT / "examples" / "native" / "system" / "log_probe.yus")
        self.compare(ROOT / "tests" / "g2_programs" / "log_probe.yus")

    def test_transform_executable_creates_an_executable_file(self):
        probe = ROOT / "examples" / "native" / "system" / "transform_executable.yus"
        _, _, _, listing = self.compare(probe, ("a.txt", "out.sh", "transform"), setup=fixture)
        self.assertTrue(any(row[0] == "out.sh" and row[2] & 0o111 for row in listing))
        self.compare(probe, ("a.txt", "copy.bin", "copy"), setup=fixture)

    def test_crypto_probes(self):
        digest = ROOT / "tests" / "g2_programs" / "digest_probe.yus"
        lines = b'["sha1","abc"]\n["md5","abc"]\n["hmac_sha256","k","m"]\n["base64","hello"]\n["unbase64","aGVsbG8="]\n["sha1_bytes",[1,2,3]]\n'
        self.compare(digest, (), stdin=lines)
        kdf = ROOT / "tests" / "g2_programs" / "kdf_probe.yus"
        for args in (("pbkdf2", "password", "salt", "10"), ("pbkdf2", "password", "salt", "200", "20"), ("equal", "a", "a"), ("equal", "a", "b"), ("random_bad",), ("equal_types",)):
            with self.subTest(args=args):
                self.compare(kdf, args)
        out = run(build_a64(kdf), ("random", "32"), True)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_time(self):
        src = work_dir() / "clock.yus"
        src.write_text('import std.time as time\nlet a = time.unix()\nlet m0 = time.monotonic()\ntime.sleep(0.2)\nlet m1 = time.monotonic()\n'
                       'print(a > 1700000000, m1 - m0 >= 0.19, m1 - m0 < 2.0)\nprint(time.sleep(0))\n')
        code, out, err, _ = self.compare(src)
        self.assertEqual((code, out), (0, "true true true\nnull\n"))


class ProcessesAndSockets(Differential):
    PROC = ROOT / "experiments" / "syslib" / "probes" / "proc_probe.yus"
    NET = ROOT / "experiments" / "syslib" / "probes" / "net_probe.yus"
    POLL = ROOT / "tests" / "g2_programs" / "poll_probe.yus"
    G7 = ROOT / "tests" / "g2_programs" / "g7_probe.yus"

    def test_process_spawn_pipes_signals(self):
        for case in ("cat", "exit_codes", "signal", "poll", "failures", "stderr", "inherit_stdout", "big", "broken_pipe", "path", "cwd", "env"):
            args = (case, str(work_dir())) if case == "cwd" else (case,)
            with self.subTest(case=case):
                self.compare(self.PROC, args, env={"FOO": "bar", "KEEP": "1"} if case == "env" else None)

    def test_process_twenty_children_and_spawn_errors(self):
        self.compare(self.PROC, ("spawn_error", "/bin/true"))
        self.compare(self.PROC, ("spawn_error", "/nonexistent/prog"))

    def test_std_process_run(self):
        probe = ROOT / "experiments" / "syslib" / "probes" / "run_probe.yus"
        self.compare(probe, (), env={"PATH": "/usr/bin:/bin"})

    def test_sockets_loopback(self):
        for case in ("loopback", "big", "http_self", "fd_leak", "not_inherited"):
            with self.subTest(case=case):
                self.compare(self.NET, (case,))

    def test_socket_failures(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.compare(self.NET, ("failures", str(port)))

    def test_poll_api(self):
        self.compare(self.POLL, ("api",))
        self.compare(self.POLL, ("fd_leak",))
        self.compare(self.G7, ("api",))

    def test_poll_echo_server_with_clients(self):
        def session(exe, aarch64):
            proc = subprocess.Popen(launch(exe, ("server", "0"), aarch64), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={})
            try:
                line = proc.stdout.readline()
                m = re.fullmatch(r"port (\d+)\n", line)
                self.assertTrue(m, line)
                port = int(m.group(1))
                replies = []
                clients = [socket.create_connection(("127.0.0.1", port), timeout=60) for _ in range(5)]
                for i, c in enumerate(clients):
                    c.sendall(("hello %d\n" % i).encode())
                for c in clients:
                    data = b""
                    while not data.endswith(b"\n"):
                        data += c.recv(100)
                    replies.append(data)
                for c in clients:
                    c.close()
                quit_ = socket.create_connection(("127.0.0.1", port), timeout=60)
                quit_.sendall(b"quit\n")
                quit_.close()
                out, err = proc.communicate(timeout=60)
                return replies, proc.returncode, re.sub(r"port \d+", "port N", re.sub(r"max_conns \d+", "max_conns N", out)), err
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        environment(self)
        x86 = session(build_x86(self.POLL), False)
        a64 = session(build_a64(self.POLL), True)
        self.assertEqual(x86, a64)
        self.assertEqual(a64[0], [b"echo:hello %d\n" % i for i in range(5)])

    def test_die_with_parent_uses_prctl(self):
        sleep = shutil.which("sleep")
        require(self, sleep is not None, "no sleep binary")

        def state(pid):
            try:
                return Path("/proc/%d/stat" % pid).read_text().rsplit(")", 1)[1].split()[0]
            except (FileNotFoundError, ProcessLookupError):
                return None

        for option, dies in (("true", True), ("false", False)):
            with self.subTest(die_with_parent=option):
                src = work_dir() / ("pd_%s.yus" % option)
                src.write_text('import std.process as process\nlet child = process.spawn(["%s", "60"], {"die_with_parent": %s})\nprint(process.pid(child))\n' % (sleep, option))
                done = run(build_a64(src), (), True, capture_output=False, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                self.assertEqual(done.returncode, 0)
                pid = int(done.stdout.split()[0])
                try:
                    end = time.time() + 5
                    while time.time() < end and state(pid) not in (None, "Z"):
                        time.sleep(0.05)
                    if dies:
                        self.assertIn(state(pid), (None, "Z"), "the child outlived its parent")
                    else:
                        time.sleep(0.5)
                        self.assertNotIn(state(pid), (None, "Z"), "the control child died with its parent")
                finally:
                    try:
                        os.kill(pid, 9)
                    except ProcessLookupError:
                        pass

    def test_sigterm_ends_a_signal_watching_server(self):
        # std.signal (signalfd + sigprocmask), std.net.peer and the accept loop: one client is served, then SIGTERM is delivered
        def session(exe, aarch64):
            proc = subprocess.Popen(launch(exe, ("server", "T", "0"), aarch64), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={})
            try:
                m = re.fullmatch(r"port (\d+)\n", proc.stdout.readline())
                self.assertTrue(m)
                client = socket.create_connection(("127.0.0.1", int(m.group(1))), timeout=60)
                reply = client.makefile().readline()
                client.close()
                proc.terminate()
                out, err = proc.communicate(timeout=60)
                return proc.returncode, re.sub(r"127\.0\.0\.1:\d+", "PEER", reply), out, err
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        environment(self)
        x86 = session(build_x86(self.G7), False)
        a64 = session(build_a64(self.G7), True)
        self.assertEqual(x86, a64)
        self.assertEqual(a64[0], 0)
        self.assertIn("signal TERM", a64[2])


if __name__ == "__main__":
    unittest.main()

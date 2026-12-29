"""Round 4: the AArch64 TOOLCHAIN under qemu: `yumic` itself built for aarch64-linux and run under qemu-aarch64 user-mode EMULATION (never AArch64 hardware).

  * A0 = selfhost/yumic.yus built by the x86-64 seed with `--target=aarch64-linux`;
  * A0 (under qemu) compiles hello world for aarch64: the same bytes as the x86-64 compiler writes for that target; the result runs under qemu and prints the expected text;
  * A1 = A0 compiling yumic.yus for aarch64, A2 = A1 compiling it again: A0 == A1 == A2 byte for byte (an aarch64 fixed point under emulation, equal to the x86-64
    build's output for the aarch64 target);
  * A1 compiling for the default x86-64 target gives the bytes of the x86-64 compiler's own build (the cross direction);
  * std.sqlite with a helper of the right architecture: the AArch64 `yhp-sqlite` (platform/build_a64_helpers.sh: clang, lld, Alpine aarch64 sysroot) started by an emulated AArch64
    program through binfmt_misc (platform/with_binfmt.sh); results equal the Python reference's.
Needs bootstrap/yumic-seed, qemu-aarch64-static; the helper test needs clang+lld, apk.static and the package archive (sh platform/build_a64_helpers.sh) and a user namespace with
binfmt_misc.  A skip is not a pass (YUMI_PLATFORM_STRICT=1 fails instead)."""
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

from _support import ROOT, TOOLS, applicable, build_native, compiler, host_is_linux_x86_64, llvm_tool, require
import test_a64_backend as be

YUMIC_SRC = ROOT / "selfhost" / "yumic.yus"
HELLO = ROOT / "examples" / "hello.yus"
_state = {}


def seed(*args, timeout=600):
    return subprocess.run([str(compiler()), *map(str, args)], capture_output=True, text=True, timeout=timeout)


def under_qemu(*args, timeout=900, env=None):
    return subprocess.run([be.qemu(), *map(str, args)], capture_output=True, text=True, timeout=timeout, env=env)


def a0():
    if "a0" not in _state:
        out = be.work_dir() / "A0"
        done = seed("build", YUMIC_SRC, "-o", out, "--profile=v3", "--target=aarch64-linux")
        assert done.returncode == 0, done.stdout + done.stderr
        _state["a0"] = out
    return _state["a0"]


class Fixpoint(unittest.TestCase):
    def setUp(self):
        be.environment(self)

    def test_the_aarch64_compiler_compiles_hello_world_and_the_result_runs(self):
        w = be.work_dir()
        done = under_qemu(a0(), "build", HELLO, "-o", w / "hello_from_a0", "--profile=v3", "--target=aarch64-linux")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        ref = seed("build", HELLO, "-o", w / "hello_ref", "--profile=v3", "--target=aarch64-linux")
        self.assertEqual(ref.returncode, 0, ref.stderr)
        self.assertEqual((w / "hello_from_a0").read_bytes(), (w / "hello_ref").read_bytes())
        run = under_qemu(w / "hello_from_a0")
        self.assertEqual(run.stdout, "Hello, YumiScript!\nSum: 15\nFactorial: 120\nYumiScript\n")

    def test_fixed_point_under_emulation(self):
        w = be.work_dir()
        first = a0()
        a1, a2 = w / "A1", w / "A2"
        done = under_qemu(first, "build", YUMIC_SRC, "-o", a1, "--profile=v3", "--target=aarch64-linux")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = under_qemu(a1, "build", YUMIC_SRC, "-o", a2, "--profile=v3", "--target=aarch64-linux")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(first.read_bytes(), a1.read_bytes(), "A0 (built by the x86-64 seed) != A1 (built by A0 under qemu)")
        self.assertEqual(a1.read_bytes(), a2.read_bytes(), "A1 != A2")
        # the cross direction: the aarch64 compiler writes the x86-64 compiler's bytes for the default target
        x86 = w / "x86_yumic"
        self.assertEqual(seed("build", YUMIC_SRC, "-o", x86, "--profile=v3").returncode, 0)
        cross = w / "x86_by_a1"
        done = under_qemu(a1, "build", YUMIC_SRC, "-o", cross, "--profile=v3")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(cross.read_bytes(), x86.read_bytes())

    def test_the_aarch64_compiler_refuses_what_the_x86_one_refuses(self):
        w = be.work_dir()
        bad = w / "bad.yus"
        bad.write_text("let a = unknown_value\nprint(a)\n")
        ours = under_qemu(a0(), "build", bad, "-o", w / "bad_out", "--profile=v3", "--target=aarch64-linux")
        theirs = seed("build", bad, "-o", w / "bad_out2", "--profile=v3", "--target=aarch64-linux")
        self.assertEqual((ours.returncode, ours.stdout.replace(str(bad), "F")), (theirs.returncode, theirs.stdout.replace(str(bad), "F")))
        self.assertEqual(ours.returncode, 1)
        self.assertIn("unknown name: unknown_value", ours.stdout)


SQLITE_PROGRAM = '''import std.sqlite as db
let P = "@@DB@@"
print(db.execute(P, "CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, v REAL)"))
print(db.execute(P, "INSERT INTO t (name, v) VALUES (?, ?)", ["x", 1.5]))
print(db.execute(P, "INSERT INTO t (name) VALUES (?), (?)", ["y", "z"]))
print(db.query(P, "SELECT * FROM t ORDER BY id"))
print(db.query(P, "SELECT 1 AS a, 'é' AS c, 2.5 AS d"))
try { print(db.query(P, "SELECT * FROM nosuch")) } catch e { print("ERR", e) }
'''


class Helper(unittest.TestCase):
    def test_sqlite_with_an_aarch64_helper(self):
        be.environment(self)
        clang = llvm_tool("clang")
        require(self, clang is not None and llvm_tool("ld.lld") is not None, "clang and ld.lld are needed to cross-build the helper")
        require(self, subprocess.run(["unshare", "-Urm", "true"], capture_output=True).returncode == 0 or os.getuid() == 0, "needs a user namespace (or root) for binfmt_misc")
        tools = Path(os.environ.get("YUMI_PLATFORM_TOOLS") or TOOLS)
        require(self, (tools / "bin" / "apk.static").is_file(), "apk.static missing (platform/fetch_test_tools.sh)")
        w = be.work_dir()
        helpers = w / "helpers"
        done = subprocess.run(["sh", str(ROOT / "platform" / "build_a64_helpers.sh"), str(helpers)], capture_output=True, text=True, timeout=900,
                              env=dict(os.environ, YUMI_PLATFORM_TOOLS=str(tools)))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        header = (helpers / "yhp-sqlite").read_bytes()[:20]
        self.assertEqual(header[:4], b"\x7fELF")
        self.assertEqual(int.from_bytes(header[18:20], "little"), 183)
        database = w / "sq.db"
        source = w / "sq.yus"
        source.write_text(SQLITE_PROGRAM.replace("@@DB@@", str(database)))
        exe = w / "sq_a64"
        built = seed("build", source, "-o", exe, "--profile=v3", "--target=aarch64-linux", "--absolute-paths")
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        database.unlink(missing_ok=True)
        run = subprocess.run(["sh", str(ROOT / "platform" / "with_binfmt.sh"), str(exe)], capture_output=True, text=True, timeout=300,
                             env=dict(os.environ, YUMI_HELPER_DIR=str(helpers), YUMI_PLATFORM_TOOLS=str(tools)))
        database.unlink(missing_ok=True)
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], capture_output=True, text=True, timeout=300)
        database.unlink(missing_ok=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        # full texts, positions included (both name the real path of sq.yus)
        self.assertEqual(run.stdout, ref.stdout)
        self.assertIn("ERR %s:8:13: std.sqlite.query: no such table: nosuch" % source, run.stdout)
        # without binfmt a foreign helper cannot be started by the emulated program: the failure is a clean message, not a wrong answer
        plain = subprocess.run([str(be.qemu()), str(exe)], capture_output=True, text=True, timeout=300, env=dict(os.environ, YUMI_HELPER_DIR=str(helpers)))
        if plain.returncode != 0:
            self.assertIn("Exec format error", plain.stdout + plain.stderr)
        else:
            # a newer qemu-user runs a foreign program started by the emulated one itself, without binfmt: then the answer must be the right one, never a wrong one
            database.unlink(missing_ok=True)
            self.assertEqual(plain.stdout, ref.stdout)


if __name__ == "__main__":
    unittest.main()

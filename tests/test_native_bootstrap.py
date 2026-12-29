"""Native bootstrap: a compiler written in YumiScript, built to an ELF by the Rust VM once (stage 0), then compiles itself without any VM.

Checks (each builds real files; nothing is assumed): the embedded runtime bundle is current; s0 (built by the VM-hosted yumic) rebuilds
itself to the same bytes (s0 without the store of the runtime, docs/FAST_BUILD_RU.md, which the VM does not fill, then s1 == s2); the self-built compiler produces the same ELF bytes and the same diagnostics as the VM-hosted one
on a corpus; it works from any directory with no rt/ directory (embedded runtime) and with an empty environment; a user program compiled by it
runs like the reference. scripts/native_bootstrap.py is the full version (chroot, strace, cost) and writes reports/NATIVE_BOOTSTRAP_0.5.0.md."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import nativebuild
from yumiscript_core.version import VERSION

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")
ENV = {"PATH": "/nonexistent", "LANG": "C.UTF-8"}
PROGRAM = 'import "lib.yus" as lib\nprint(lib.cube(3), 2 ** 70, 7 / 2, "naïve " + "日本")\nvar m = {"a": [1, 2]}\nm["b"] = [3]\nprint(m)\n'
LIB = "fn cube(x) {\n    return x * x * x\n}\n"


def sh(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, env=ENV, timeout=600, **kw)


@unittest.skipUnless(CARGO, "cargo is not installed")
class NativeBootstrap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.yumiscript = nativebuild.binaries()[1]
        cls.reference = cls.root / "yumic-vm"
        assert sh([cls.yumiscript, "build", ROOT / "selfhost" / "yumic.yus", "-o", cls.reference]).returncode == 0
        cls.s0 = cls.root / "s0"
        done = sh([cls.reference, "build", ROOT / "selfhost" / "yumic.yus", "-o", cls.s0, "--profile=v3"])
        assert done.returncode == 0, done.stdout
        cls.s1 = cls.root / "s1"
        cls.s2 = cls.root / "s2"
        assert sh([cls.s0, "build", ROOT / "selfhost" / "yumic.yus", "-o", cls.s1, "--profile=v3"]).returncode == 0
        assert sh([cls.s1, "build", ROOT / "selfhost" / "yumic.yus", "-o", cls.s2, "--profile=v3"]).returncode == 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_runtime_bundle_is_current(self):
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "gen_rt_bundle.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_the_compiler_reproduces_itself_byte_for_byte(self):
        for builder in (self.s0, self.s2):
            plain = self.root / "plain"
            done = sh([builder, "build", ROOT / "selfhost" / "yumic.yus", "-o", plain, "--profile=v3", "--store-for=none"])
            self.assertEqual(done.returncode, 0, done.stdout)
            self.assertTrue(self.s0.read_bytes() == plain.read_bytes(), builder)
        self.assertTrue(self.s1.read_bytes() == self.s2.read_bytes())

    def test_the_compiler_is_a_static_elf_without_foreign_runtime(self):
        data = self.s2.read_bytes()
        self.assertEqual(data[:4], b"\x7fELF")
        for word in (b"rustc", b"cargo", b"python3", b"libpython", b"PYTHONPATH", b"site-packages", b"GLIBC", b"libc.so"):
            self.assertNotIn(word, data)
        self.assertNotIn(b"PT_INTERP", data)
        if shutil.which("readelf"):
            out = subprocess.run(["readelf", "-lW", str(self.s2)], capture_output=True, text=True).stdout
            self.assertNotIn("INTERP", out)
            self.assertNotRegex(out, r"RWE|\sWE\s")

    def test_a_program_compiled_without_vm_runs_like_the_reference(self):
        d = self.root / "prog"
        d.mkdir()
        (d / "main.yus").write_text(PROGRAM, encoding="utf-8")
        (d / "lib.yus").write_text(LIB, encoding="utf-8")
        built = sh([self.s2, "build", d / "main.yus", "-o", d / "native", "--profile=v3"], cwd=self.root)
        self.assertEqual(built.returncode, 0, built.stdout)
        have = sh([d / "native"])
        want = subprocess.run([str(self.yumiscript), "run", str(d / "main.yus")], capture_output=True, env=ENV, timeout=60)
        self.assertEqual((have.returncode, have.stdout), (want.returncode, want.stdout))
        self.assertEqual(have.stdout.decode().splitlines()[0], "27 1180591620717411303424 3.5 naïve 日本")

    def test_the_self_built_compiler_agrees_with_the_vm_hosted_one(self):
        corpus = [ROOT / "examples" / "hello.yus", ROOT / "examples" / "calculator.yus", ROOT / "examples" / "native" / "fib_rec.yus",
                  ROOT / "examples" / "native" / "v3" / "float_literal.yus", ROOT / "selfhost" / "lexer.yus", ROOT / "selfhost" / "native" / "x86.yus"]
        for src in corpus:
            for opts in (["--profile=v3"], ["--profile=v3", "--no-opt"], ["--profile=v2"], ["--profile=v1"]):
                a, b = self.root / "a.elf", self.root / "b.elf"
                a.unlink(missing_ok=True)
                b.unlink(missing_ok=True)
                ra = sh([self.s2, "build", src, "-o", a] + opts, cwd=ROOT)
                rb = sh([self.reference, "build", src, "-o", b] + opts, cwd=ROOT)
                self.assertEqual(ra.returncode, rb.returncode, (src, opts))
                if ra.returncode == 0:
                    self.assertEqual(a.read_bytes(), b.read_bytes(), (src, opts))
            for cmd in (["check", "--lint"],):
                ra, rb = sh([self.s2] + cmd + [src], cwd=ROOT), sh([self.reference] + cmd + [src], cwd=ROOT)
                self.assertEqual((ra.returncode, ra.stdout), (rb.returncode, rb.stdout), src)

    def test_the_bytecode_it_writes_equals_the_vm_hosted_compilers(self):
        for src in (ROOT / "selfhost" / "lexer.yus", ROOT / "selfhost" / "compiler.yus"):
            a, b = self.root / "a.ybc", self.root / "b.ybc"
            name = f"--name={src.relative_to(ROOT)}"
            self.assertEqual(sh([self.s2, "compile", src, "-o", a, name], cwd=ROOT).returncode, 0)
            self.assertEqual(sh([self.reference, "compile", src, "-o", b, name], cwd=ROOT).returncode, 0)
            self.assertEqual(a.read_bytes(), b.read_bytes(), src)

    def test_it_builds_from_another_directory_with_the_embedded_runtime(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "p.yus").write_text('print(len("héllo"), 10 ** 25)\n', encoding="utf-8")
        done = sh([self.s2, "build", "p.yus", "-o", "p", "--profile=v3"], cwd=elsewhere)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(sh([elsewhere / "p"]).stdout, b"5 10000000000000000000000000\n")

    def test_a_wrong_runtime_directory_is_still_an_error(self):
        (self.root / "ok.yus").write_text("print(1)\n")
        done = sh([self.s2, "build", self.root / "ok.yus", "-o", self.root / "ok", "--profile=v3", f"--runtime-dir={self.root}/nope"])
        self.assertEqual(done.returncode, 3)

    def test_exit_codes_and_diagnostics(self):
        self.assertEqual(sh([self.s2, "version"]).stdout.decode().strip(), "yumic %s (written in YumiScript)" % VERSION)
        self.assertEqual(sh([self.s2]).returncode, 2)
        self.assertEqual(sh([self.s2, "build", self.root / "missing.yus", "-o", self.root / "x"]).returncode, 3)
        bad = self.root / "bad.yus"
        bad.write_text("fn f( {\n")
        a, b = sh([self.s2, "check", bad]), sh([self.reference, "check", bad])
        self.assertEqual((a.returncode, a.stdout), (b.returncode, b.stdout))
        self.assertEqual(a.returncode, 1)


if __name__ == "__main__":
    unittest.main()

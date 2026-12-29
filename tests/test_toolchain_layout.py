"""The toolchain directory a user gets, assembled without scripts: `yumiscript dist SOURCE_TREE -o DIR`, and what runs from it with an empty environment.

Chain (no Rust, no Python, no gcc/go at any step after the seed): the bootstrap seed builds a compiler from this tree, the compiler builds the five
tools (yumic, yumiscript-vm, yumiscript-ypm, yumiscript-edit, yumiscript-sim, yumiscript) into A; `A/yumiscript dist TREE -o B` builds them again with A's own compiler and copies the
templates (and the helpers when it is given them); B is then copied to C and used from there.  Everything runs in an empty directory with an
EMPTY environment (no PATH, no HOME): hello world (run, compile + run of the bytecode, build + run of the ELF), ypm init (plain and with a template),
fmt, test, add/install with a path dependency, and the commands that are refused with status 3.

The documented layout (docs/stages/g.md, "Раздел G2, раунд 5"):

    DIR/yumiscript  DIR/yumic  DIR/yumiscript-vm  DIR/yumiscript-ypm  DIR/yumiscript-edit  DIR/yumiscript-sim      static ELF files, found by /proc/self/exe
    DIR/templates/<name>/...                                                       copy of yumiscript_core/templates (init --template)
    DIR/helpers/yhp-sqlite  DIR/helpers/yhp-tls                                     optional prebuilt helpers (std sqlite / https)

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_toolchain_layout
"""
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
TOOLS = ("yumiscript", "yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim")
SOURCES = {"yumic": "selfhost/yumic.yus", "yumiscript-vm": "selfhost/vm/yumiscript_vm.yus", "yumiscript-ypm": "selfhost/ypm/main.yus",
           "yumiscript-edit": "selfhost/cli/edit.yus", "yumiscript-sim": "selfhost/cli/sim.yus", "yumiscript": "selfhost/cli/yumiscript.yus"}
_tmp = None
A = B = C = None
DIST_OUT = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, A, B, C, DIST_OUT
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-layout-")
    work = Path(_tmp.name)
    A, B, C = work / "A", work / "B", work / "C"
    A.mkdir()
    build(SEED, ROOT / "selfhost" / "yumic.yus", work / "stage")
    for name, source in SOURCES.items():
        build(work / "stage", ROOT / source, A / name)
    helpers = work / "helpers-in"
    helpers.mkdir()
    (helpers / "yhp-sqlite").write_bytes(b"\x7fELF fake sqlite helper")
    (helpers / "yhp-tls").write_bytes(b"\x7fELF fake tls helper")
    r = subprocess.run([str(A / "yumiscript"), "dist", str(ROOT), "-o", str(B), "--helpers", str(helpers)], capture_output=True, text=True, env={}, cwd=work, timeout=900)
    DIST_OUT = (r.returncode, r.stdout, r.stderr)
    if r.returncode == 0:
        shutil.copytree(B, C, symlinks=True)


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def sh(tool_dir, args, cwd, stdin=b""):
    """one tool of a toolchain directory, EMPTY environment"""
    r = subprocess.run([str(tool_dir / "yumiscript"), *args], cwd=cwd, input=stdin, capture_output=True, timeout=300, env={})
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def has_interpreter(path):
    """PT_INTERP present in the program headers of a 64-bit ELF file (a dynamically linked program)"""
    data = Path(path).read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 2:
        raise AssertionError("%s is not a 64-bit ELF file" % path)
    phoff, = struct.unpack_from("<Q", data, 32)
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    kinds = [struct.unpack_from("<I", data, phoff + i * phentsize)[0] for i in range(phnum)]
    return 3 in kinds


class Layout(unittest.TestCase):
    def test_dist_succeeded_and_listed_what_it_built(self):
        code, out, err = DIST_OUT
        self.assertEqual((code, err), (0, ""), out)
        for name in TOOLS:
            self.assertIn("built %s" % (B / name), out)
        self.assertIn("copied %s" % (B / "templates"), out)
        self.assertEqual(out.strip().splitlines()[-1], str(B))

    def test_the_directory_holds_exactly_the_documented_files(self):
        names = sorted(p.name for p in B.iterdir())
        self.assertEqual(names, sorted([*TOOLS, "templates", "helpers"]))
        self.assertEqual(sorted(p.name for p in (B / "helpers").iterdir()), ["yhp-sqlite", "yhp-tls"])
        for name in ("yhp-sqlite", "yhp-tls"):
            self.assertTrue(os.access(B / "helpers" / name, os.X_OK))
        expected = sorted(p.relative_to(ROOT / "yumiscript_core" / "templates").as_posix() for p in (ROOT / "yumiscript_core" / "templates").rglob("*") if p.is_file())
        found = sorted(p.relative_to(B / "templates").as_posix() for p in (B / "templates").rglob("*") if p.is_file())
        self.assertEqual(found, expected)

    def test_tools_are_static_executables(self):
        for name in TOOLS:
            self.assertTrue(os.access(B / name, os.X_OK), name)
            self.assertFalse(has_interpreter(B / name), name + " is dynamically linked")

    def test_the_compiler_reproduces_itself(self):
        """the compiler that dist ran (built by the seed's descendant) and the compiler it produced are the same file: a fixed point"""
        self.assertEqual((A / "yumic").read_bytes(), (B / "yumic").read_bytes())

    def test_every_tool_of_the_copy_is_identical(self):
        for name in TOOLS:
            self.assertEqual((B / name).read_bytes(), (C / name).read_bytes())

    def test_dist_refuses_a_directory_that_is_not_a_source_tree(self):
        empty = Path(tempfile.mkdtemp(dir=_tmp.name))
        code, out, err = sh(A, ["dist", str(empty), "-o", str(empty / "out")], empty)
        self.assertEqual(code, 1)
        self.assertIn("not a YumiScript source tree", err)
        self.assertFalse((empty / "out").exists())


class FromTheCopy(unittest.TestCase):
    """C is a copy of B in another place, every command runs with an empty environment in an empty directory"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="work-", dir=_tmp.name))

    def run_cmd(self, *args, stdin=b""):
        return sh(C, list(args), self.dir, stdin)

    def test_version_and_hello_world(self):
        code, out, err = self.run_cmd("version")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("YumiScript "))
        (self.dir / "hello.yus").write_text('print("hello")\n')
        self.assertEqual(self.run_cmd("run", "hello.yus"), (0, "hello\n", ""))
        self.assertEqual(self.run_cmd("hello.yus"), (0, "hello\n", ""))    # round 9: a bare file name is `run`, like the Python CLI
        self.assertEqual(self.run_cmd("compile", "hello.yus", "-o", "hello.ybc")[0], 0)
        self.assertEqual(self.run_cmd("run", "hello.ybc"), (0, "hello\n", ""))
        self.assertEqual(self.run_cmd("check", "hello.yus")[0], 0)

    def test_build_makes_a_program_that_needs_nothing(self):
        (self.dir / "hello.yus").write_text('import std.json as json\nprint(json.encode({"x": [1, 2]}))\n')
        code, out, err = self.run_cmd("build", "hello.yus", "-o", "hello")
        self.assertEqual((code, err), (0, ""))
        self.assertFalse(has_interpreter(self.dir / "hello"))
        r = subprocess.run([str(self.dir / "hello")], capture_output=True, env={}, cwd=self.dir)
        self.assertEqual((r.returncode, r.stdout), (0, b'{"x":[1,2]}\n'))

    def test_init_test_fmt(self):
        self.assertEqual(self.run_cmd("init", "proj")[0], 0)
        proj = self.dir / "proj"
        code, out, err = sh(C, ["test"], proj)
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "1/1 passed"))
        self.assertEqual(sh(C, ["run", "src/main.yus"], proj), (0, "Hello, YumiScript!\n", ""))
        self.assertEqual(sh(C, ["fmt", "--check", "src/main.yus", "tests/test_main.yus"], proj)[0], 0)
        (proj / "src" / "main.yus").write_text("fn f() {\n  return 1\n}\nprint(f())\n")
        self.assertEqual(sh(C, ["fmt", "--check", "src/main.yus"], proj)[:2], (1, "src/main.yus: formatting differs\n"))
        self.assertEqual(sh(C, ["fmt", "src/main.yus"], proj)[0], 0)
        self.assertEqual((proj / "src" / "main.yus").read_text(), "fn f() {\n    return 1\n}\nprint(f())\n")
        self.assertEqual(sh(C, ["run", "src/main.yus"], proj), (0, "1\n", ""))

    def test_init_with_a_template_finds_the_templates_next_to_the_tools(self):
        code, out, err = self.run_cmd("init", "--template", "notes", "app")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((self.dir / "app" / "yumiscript.toml").exists())
        self.assertGreater(len(list((self.dir / "app").rglob("*.yus"))), 0)

    def test_path_dependency_add_run_install_remove(self):
        (self.dir / "lib" / "src").mkdir(parents=True)
        (self.dir / "lib" / "yumiscript.toml").write_text('[package]\nentry = "src/main.yus"\nname = "libx"\nversion = "1.0.0"\n\n[dependencies]\n')
        (self.dir / "lib" / "src" / "main.yus").write_text("fn answer() { return 42 }\n")
        self.assertEqual(self.run_cmd("init", "app")[0], 0)
        app = self.dir / "app"
        self.assertEqual(sh(C, ["add", "libx", "--path", "../lib"], app), (0, "1 packages locked\n", ""))
        (app / "src" / "main.yus").write_text("import pkg.libx as l\nprint(l.answer())\n")
        self.assertEqual(sh(C, ["run", "src/main.yus"], app), (0, "42\n", ""))
        self.assertEqual(sh(C, ["install"], app)[:2], (0, "1 packages locked\n"))
        self.assertEqual(sh(C, ["remove", "libx"], app)[:2], (0, "0 packages locked\n"))
        # no HOME: a command that needs the registry directory stops with 3, the others did not need it
        code, out, err = sh(C, ["add", "elsewhere"], app)
        self.assertEqual(code, 3)
        self.assertIn("HOME is not set", err)

    def test_refused_commands_exit_3(self):
        (self.dir / "a.yus").write_text("let a = 1\n")
        # round 9: repl and doctor are implemented (tests/test_cli_yumiscript.py ToolCommandTests); round 16: compile --web / --native and playground are too
        # (tests/test_cli_web.py, tests/test_cli_playground.py); these stay refused (round 20: `run --workers` is implemented, tests/test_cli_yumiscript.py WorkersArgumentTests)
        for args in (["build", "a.yus", "--with", "x.ybc"],):
            code, out, err = self.run_cmd(*args)
            self.assertEqual((code, out), (3, ""), args)
            self.assertIn("not available in the YumiScript command line", err)

    def test_helpers_are_found_next_to_the_tools(self):
        """the sqlite client looks for yhp-sqlite in YUMI_HELPER_DIR, then next to the executable, then ./helpers: the layout has ./helpers"""
        self.assertTrue((C / "helpers" / "yhp-sqlite").exists())

    def test_dist_from_the_copy_builds_the_same_directory(self):
        again = Path(_tmp.name) / "D"
        code, out, err = sh(C, ["dist", str(ROOT), "-o", str(again)], self.dir)
        self.assertEqual((code, err), (0, ""), out)
        for name in TOOLS:
            self.assertEqual((again / name).read_bytes(), (B / name).read_bytes(), name)
        # G.7: without --helpers the helpers are built from selfhost/helpers (YumiScript programs over sqlite3 / openssl), no gcc and no go
        self.assertIn("helpers: built from selfhost/helpers", out)
        for name in ("yhp-sqlite", "yhp-sqlite-lib", "yhp-tls", "yhp-tlsd"):
            self.assertTrue((again / "helpers" / name).is_file(), name)
        self.assertTrue((again / "helpers" / "SHA256SUMS").is_file())


if __name__ == "__main__":
    unittest.main()

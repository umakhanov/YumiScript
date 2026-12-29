"""Source extension: `.yus` is the only ending of the sources of YumiScript.

Both runtimes (Python reference, independent Rust `yumiscript`), the import system, the package manager, `yumiscript test`,
the watcher, the VS Code extension and the templates know this one; an import with another ending is refused with the same words."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import nativebuild

ROOT = Path(__file__).resolve().parents[1]
CARGO = shutil.which("cargo")
PY = [sys.executable, str(ROOT / "yumiscript.py")]


def run(cmd, cwd=None, env=None):
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=cwd, env=env)
    return done.stdout, done.stderr, done.returncode


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class PythonReference(Base):
    def test_an_import_with_another_ending_is_refused(self):
        self.write("new_lib.yus", "fn twice(x) { return x * 2 }\n")
        self.write("old_lib.mnts", "fn thrice(x) { return x * 3 }\n")
        main = self.write("main.yus", 'import "new_lib.yus" as n\nprint(n.twice(4))\n')
        old = self.write("other.yus", 'import "old_lib.mnts" as o\nprint(o.thrice(4))\n')
        for vm in ([], ["--vm"]):
            self.assertEqual(run([*PY, "run", *vm, str(main)])[:1], ("8\n",))
            out, err, code = run([*PY, "run", *vm, str(old)])
            self.assertEqual((out, code), ("", 1))
            self.assertIn("expected a relative .yus path", err)
        self.assertEqual(run([*PY, str(main)])[:1], ("8\n",))


    def test_other_suffixes_cannot_be_imported(self):
        self.write("lib.txt", "let a = 1\n")
        main = self.write("main.yus", 'import "lib.txt" as t\n')
        out, err, code = run([*PY, "run", str(main)])
        self.assertEqual(code, 1)
        self.assertIn("expected a relative .yus path", err)

    def test_compile_default_output_and_ybc_roundtrip(self):
        main = self.write("prog.yus", 'print("hello")\n')
        out, err, code = run([*PY, "compile", str(main)])
        self.assertEqual(code, 0, err)
        ybc = self.root / "prog.ybc"
        self.assertTrue(ybc.exists())
        self.assertEqual(run([*PY, "run", str(ybc)])[:1], ("hello\n",))

    def test_source_root(self):
        for suffix in (".yus",):
            with self.subTest(suffix):
                work = self.root / ("w" + suffix[1:])
                work.mkdir()
                src = work / ("app" + suffix)
                src.write_text('print("from source root")\n')
                run([*PY, "compile", str(src), "-o", str(work / "app.ybc")])
                moved = self.root / ("m" + suffix[1:])
                moved.mkdir()
                shutil.copy(src, moved / src.name)
                out, err, code = run([*PY, "run", str(work / "app.ybc"), "--source-root", str(moved)])
                self.assertEqual((out, code), ("from source root\n", 0), err)

    def test_test_command_finds_only_yus(self):
        tests = self.root / "tests"
        self.write("tests/test_a.yus", "import std.testing as t\nt.equal(1 + 1, 2)\n")
        self.write("tests/test_b.mnts", "import std.testing as t\nt.equal(2 + 2, 4)\n")
        out, err, code = run([*PY, "test", str(tests)])
        self.assertEqual(code, 0, err + out)
        self.assertIn("test_a.yus", out)
        self.assertNotIn("test_b", out)


    def test_diagnostic_shows_the_source_line(self):
        for suffix in (".yus",):
            with self.subTest(suffix):
                path = self.write("bad" + suffix, "let x = 1\nprint(undefined_name)\n")
                out, err, code = run([*PY, "run", str(path)])
                self.assertEqual(code, 1)
                self.assertIn("print(undefined_name)", err)

    def test_project_init_uses_the_new_extension(self):
        project = self.root / "demo"
        out, err, code = run([*PY, "init", str(project)])
        self.assertEqual(code, 0, err)
        self.assertTrue((project / "src" / "main.yus").is_file())
        self.assertTrue((project / "tests" / "test_main.yus").is_file())
        self.assertIn('entry = "src/main.yus"', (project / "yumiscript.toml").read_text())
        out, err, code = run([*PY, "run"], cwd=project)
        self.assertEqual((out, code), ("Hello, YumiScript!\n", 0), err)
        out, err, code = run([*PY, "test"], cwd=project)
        self.assertEqual(code, 0, err + out)

    def test_a_project_with_another_ending_is_refused(self):
        project = self.root / "legacy"
        (project / "src").mkdir(parents=True)
        (project / "src" / "main.mnts").write_text('print("old project")\n')
        (project / "yumiscript.toml").write_text('[package]\nname = "legacy"\nversion = "0.1.0"\nentry = "src/main.mnts"\n')
        out, err, code = run([*PY, "run"], cwd=project)
        self.assertEqual((out, code), ("", 1), err)
        self.assertIn("src/main.mnts", err)


    def test_a_package_takes_only_yus(self):
        from yumiscript_core import ypm
        self.assertEqual(ypm.source_name("src/lib.yus"), "src/lib.yus")
        for name in ("src/lib.txt", "src/lib.mnts"):
            with self.assertRaises(ypm.PackageError):
                ypm.source_name(name)
        project = self.root / "pkg"
        (project / "src").mkdir(parents=True)
        (project / "src" / "main.yus").write_text('print("a")\n')
        (project / "src" / "extra.mnts").write_text('let v = 1\n')
        (project / "yumiscript.toml").write_text('[package]\nname = "pkg"\nversion = "0.1.0"\nentry = "src/main.yus"\n')
        archive = ypm.project_archive(project)
        names = archive[0] if isinstance(archive, tuple) else archive
        text = json.dumps(names, default=str)
        self.assertIn("src/main.yus", text)
        self.assertNotIn("extra", text)


    def test_watcher_sees_the_sources(self):
        from yumiscript_core.watch import inventory
        self.write("src/a.yus", "let a = 1\n")
        self.write("tests/b.yus", "let b = 1\n")
        self.write("tests/c.mnts", "let c = 1\n")
        found = {p.name for p in inventory(self.root)}
        self.assertEqual(found, {"a.yus", "b.yus"})


    def test_templates_ship_new_extension_only(self):
        base = ROOT / "yumiscript_core" / "templates"
        for template in sorted(p for p in base.iterdir() if p.is_dir()):
            with self.subTest(template.name):
                self.assertTrue(list(template.rglob("*.yus")), "no .yus source")
                self.assertFalse(list(template.rglob("*.mnts")), "another ending in a template")

    def test_repository_sources_use_the_new_extension(self):
        other = [p for p in ROOT.rglob("*.mnts")
                  if not {"vendor", "target", "build", "dist", ".git", "node_modules"} & set(p.parts)]
        self.assertEqual(other, [], "repository sources must be .yus")

    def test_vscode_extension_declares_the_ending(self):
        package = json.loads((ROOT / "editors/vscode/package.json").read_text())
        language = package["contributes"]["languages"][0]
        self.assertEqual(language["id"], "yumiscript")
        self.assertEqual(language["extensions"], [".yus"])
        self.assertEqual(package["contributes"]["grammars"][0]["language"], "yumiscript")

    def test_package_data_lists_the_sources(self):
        text = (ROOT / "pyproject.toml").read_text()
        self.assertIn("templates/*/src/*.yus", text)
        self.assertIn("templates/*/tests/*.yus", text)


@unittest.skipUnless(CARGO, "cargo not installed")
class IndependentRuntime(Base):
    @classmethod
    def setUpClass(cls):
        cls.rt, cls.binary = nativebuild.binaries()

    def test_run_refuses_an_import_with_another_ending(self):
        self.write("new_lib.yus", "fn twice(x) { return x * 2 }\n")
        self.write("old_lib.mnts", "fn thrice(x) { return x * 3 }\n")
        main = self.write("main.yus", 'import "new_lib.yus" as n\nprint(n.twice(4))\n')
        old = self.write("other.yus", 'import "old_lib.mnts" as o\nprint(o.thrice(4))\n')
        self.assertEqual(run([str(self.binary), "run", str(main)])[:1], ("8\n",))
        out, err, code = run([str(self.binary), "run", str(old)])
        self.assertEqual((out, code), ("", 1))
        self.assertIn("expected a relative .yus path", err)


    def test_import_of_other_suffix_is_refused_with_the_reference_message(self):
        self.write("lib.txt", "let a = 1\n")
        main = self.write("main.yus", 'import "lib.txt" as t\n')
        py = run([*PY, "run", str(main)])
        rs = run([str(self.binary), "run", str(main)])
        self.assertEqual(py[1].replace(str(main), "F").splitlines()[0], rs[1].replace(str(main), "F").splitlines()[0])  # the Python CLI adds a source excerpt
        self.assertEqual((py[2], rs[2]), (1, 1))

    def test_compile_is_byte_identical(self):
        text = 'let a = 1\nprint(a + 2)\n'
        blobs = {}
        for suffix in (".yus",):
            path = self.write("same" + suffix, text)
            out = self.root / ("out" + suffix[1:] + ".ybc")
            self.assertEqual(run([str(self.binary), "compile", str(path), "-o", str(out)])[2], 0)
            ref = self.root / ("ref" + suffix[1:] + ".ybc")
            self.assertEqual(run([*PY, "compile", str(path), "-o", str(ref)])[2], 0)
            self.assertEqual(out.read_bytes(), ref.read_bytes())
            blobs[suffix] = out.read_bytes()
        self.assertEqual(run([str(self.binary), "run", str(self.root / "outyus.ybc")])[:1], ("3\n",))

    def test_build_bundles_the_files(self):
        self.write("new_lib.yus", "fn twice(x) { return x * 2 }\n")
        self.write("old_lib.yus", "fn thrice(x) { return x * 3 }\n")
        main = self.write("main.yus", 'import "new_lib.yus" as n\nimport "old_lib.yus" as o\nprint(n.twice(4), o.thrice(4))\n')
        exe = self.root / "app"
        out, err, code = run([str(self.binary), "build", str(main), "-o", str(exe)])
        self.assertEqual(code, 0, err)
        for name in ("new_lib.yus", "old_lib.yus"):
            (self.root / name).unlink()
        done = run([str(exe)], env={"PATH": "/nonexistent"})
        self.assertEqual(done[:1], ("8 12\n",), done[1])

    def test_usage_names_the_new_extension(self):
        out, err, code = run([str(self.binary)])
        self.assertEqual(code, 2)
        self.assertIn("FILE.yus", err)


class SelfHosted(Base):
    @unittest.skipUnless(CARGO, "cargo not installed")
    def test_selfhosted_compiler_writes_the_same_bytes(self):
        rt, binary = nativebuild.binaries()
        for suffix in (".yus",):
            with self.subTest(suffix):
                src = self.write("prog" + suffix, 'import "lib.yus" as l\nprint(l.value)\n')
                self.write("lib.yus", "let value = 42\n")
                mine = self.root / ("mine" + suffix[1:] + ".ybc")
                out, err, code = run([str(binary), "run", "--max-steps", "2000000000", str(ROOT / "selfhost" / "compile_main.yus"),
                                      "--", str(src), str(mine), f"--name={src}"])
                self.assertEqual((out.strip(), code), ("ok", 0), err)
                ref = self.root / ("ref" + suffix[1:] + ".ybc")
                run([*PY, "compile", str(src), "-o", str(ref)])
                self.assertEqual(mine.read_bytes(), ref.read_bytes())


if __name__ == "__main__":
    unittest.main()

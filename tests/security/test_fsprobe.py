"""KL-16 / KL-17: file-system probes of the reference behave the same on CPython 3.10 - 3.14.

CPython 3.14 changed pathlib (`Path.exists()` and friends no longer raise for a name longer than 255 bytes); the reference keeps the
3.13 rule through yumiscript_core/fsprobe.py.  Run:  cd tests/security && python3 -m unittest test_fsprobe
"""
import ast
import errno
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from yumiscript_core import fsprobe  # noqa: E402

LONG = "a" * 300


class ProbeRuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "f.txt").write_text("x")
        (self.dir / "sub").mkdir()
        os.symlink("f.txt", self.dir / "link")
        os.symlink("loop", self.dir / "loop")
        os.symlink("nowhere", self.dir / "dangling")

    def tearDown(self):
        self.tmp.cleanup()

    def test_ordinary_answers(self):
        d = self.dir
        self.assertEqual([fsprobe.exists(d / n) for n in ("f.txt", "sub", "link", "missing", "dangling", "loop", "f.txt/x")],
                         [True, True, True, False, False, False, False])
        self.assertEqual([fsprobe.is_file(d / n) for n in ("f.txt", "sub", "link", "missing", "loop")], [True, False, True, False, False])
        self.assertEqual([fsprobe.is_dir(d / n) for n in ("f.txt", "sub", "link", "missing")], [False, True, False, False])
        self.assertEqual([fsprobe.is_symlink(d / n) for n in ("f.txt", "link", "dangling", "loop", "missing")], [False, True, True, True, False])

    def test_embedded_nul_is_false(self):
        for probe in (fsprobe.exists, fsprobe.is_file, fsprobe.is_dir, fsprobe.is_symlink):
            self.assertFalse(probe(self.dir / "a\0b"))

    def test_a_name_longer_than_255_bytes_raises_enametoolong_on_every_python(self):
        for probe in (fsprobe.exists, fsprobe.is_file, fsprobe.is_dir):
            with self.assertRaises(OSError) as cm:
                probe(self.dir / LONG)
            self.assertEqual(cm.exception.errno, errno.ENAMETOOLONG)
        with self.assertRaises(OSError) as cm:
            fsprobe.is_symlink(self.dir / LONG)
        self.assertEqual(cm.exception.errno, errno.ENAMETOOLONG)


class YumiScriptLevelTests(unittest.TestCase):
    def run_ref(self, body):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "t.yus"
            src.write_text("import std.files as files\n" + body)
            done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, cwd=d, timeout=60)
            done.stdout = re.sub(r"[^\s:]+\.yus:\d+:\d+: ", "", done.stdout)      # the reference prefixes caught errors with FILE:LINE:COL
            return done

    def test_files_exists_with_a_300_character_name(self):
        done = self.run_ref('try {\n    print(files.exists("%s"))\n} catch e {\n    print("ERR", e)\n}\nprint(files.exists("nope"), files.exists("."))\n' % LONG)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ERR std.files.exists: [Errno 36] File name too long: '%s'" % LONG, done.stdout)
        self.assertTrue(done.stdout.rstrip().endswith("false true"), done.stdout)

    def test_make_executable_with_a_300_character_name(self):
        done = self.run_ref('try {\n    files.make_executable("%s")\n} catch e {\n    print("ERR", e)\n}\ntry {\n    files.make_executable("nope")\n} catch e {\n    print("ERR2", e)\n}\n' % LONG)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ERR std.files.make_executable: [Errno 36] File name too long: '%s'" % LONG, done.stdout)
        self.assertIn("ERR2 std.files.make_executable: not a regular file", done.stdout)


class NoDirectPathlibProbeTests(unittest.TestCase):
    def test_reference_sources_use_fsprobe_for_path_probes(self):
        """A bare `x.exists()` / `.is_file()` / `.is_dir()` / `.is_symlink()` in yumiscript_core or yumiscript.py brings the 3.14 difference back."""
        offenders = []
        files = sorted((ROOT / "yumiscript_core").glob("*.py")) + [ROOT / "yumiscript.py"]
        for f in files:
            if f.name == "fsprobe.py":
                continue
            for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if (isinstance(n, ast.Call) and not n.args and not n.keywords and isinstance(n.func, ast.Attribute)
                        and n.func.attr in ("exists", "is_file", "is_dir", "is_symlink")):
                    offenders.append("%s:%d" % (f.name, n.lineno))
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()

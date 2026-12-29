"""`release wheel` (selfhost/build/wheelwriter.yus): the wheel of `pip wheel .` written without Python.

  * the wheel is valid on its own: ZIP integrity, RECORD (every member hashed with hashlib, sizes, RECORD itself unhashed), WHEEL and METADATA fields, entry points, top_level;
  * the members are the ones the setuptools rules give (yumiscript.py, yumiscript_core/*.py, the package-data globs with Python's glob, which skips dotfiles), with the bytes of the tree;
  * pip installs it offline and `import yumiscript` works from the install;
  * against setuptools: the same members, the same bytes for every member except WHEEL (Generator line) and RECORD (hashes of those) -- a named skip only when setuptools/wheel are absent;
  * refusals: a wrong file name (2), a version that differs from yumiscript_core/version.py, an unsupported [project] key, a multi-line array (1);
  * `release zip --wheel` adds yumiscript/dist/NAME as the last member, byte for byte.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_release_wheel
"""
import base64
import csv
import email
import glob
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from release_support import ROOT, release, run, sha, tools

from yumiscript_core.version import VERSION  # the wheel carries the version of the tree (PEP 440 spelling: 0.6.0-dev.4 -> 0.6.0.dev4)
WHEEL_VERSION = VERSION.replace("-dev.", ".dev").replace("-rc.", "rc")
NAME = "yumiscript_language-%s-py3-none-any.whl" % WHEEL_VERSION
DIST = "yumiscript_language-%s.dist-info/" % WHEEL_VERSION
# the files of the licences, in the order in which setuptools names them in METADATA; written out here so that a computer without setuptools checks them too
LICENCES = ["LICENSE", "LICENSE-APACHE-2.0", "NOTICE", "AUTHORS"]
_cache = {}


def published(name):
    """the file that stands under this name in the public copy of the tree (scripts/export_public.py)"""
    own = ROOT / "governance" / "public" / name
    return own if own.is_file() else ROOT / name


def wheel():
    if "wheel" not in _cache:
        tmp = tempfile.TemporaryDirectory(prefix="yumiscript-wheel-")
        _cache["tmp"] = tmp
        out = Path(tmp.name) / NAME
        done = release("wheel", "-o", out, "--root", ROOT)
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
        _cache["wheel"] = out
    return _cache["wheel"]


def tearDownModule():
    if "tmp" in _cache:
        _cache["tmp"].cleanup()


def expected_members():
    """What setuptools puts in the wheel for this pyproject.toml (read independently here with tomllib / glob)."""
    import tomllib
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]
    names = {m + ".py" for m in cfg["py-modules"]}
    for package in cfg["packages"]:
        patterns = [package + "/*.py"] + [package + "/" + p for p in cfg["package-data"].get(package, [])]
        for pattern in patterns:
            names.update(Path(p).relative_to(ROOT).as_posix() for p in glob.glob(str(ROOT / pattern)) if os.path.isfile(p))
    return sorted(n for n in names if "__pycache__" not in n)


class WheelValid(unittest.TestCase):
    def test_zip_record_and_members(self):
        with zipfile.ZipFile(wheel()) as z:
            self.assertIsNone(z.testzip())
            names = z.namelist()
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual([n for n in names if not n.startswith(DIST)], expected_members())
            self.assertEqual(names[-1], DIST + "RECORD")
            for info in z.infolist():
                self.assertEqual((info.compress_type, info.date_time, info.create_system, info.external_attr >> 16), (zipfile.ZIP_STORED, (2026, 1, 1, 0, 0, 0), 3, 0o100644), info.filename)
            for n in expected_members():
                self.assertEqual(z.read(n), (ROOT / n).read_bytes(), n)
            rows = list(csv.reader(io.StringIO(z.read(DIST + "RECORD").decode())))
            self.assertEqual([r[0] for r in rows], names)
            for path, digest, size in rows:
                if path == DIST + "RECORD":
                    self.assertEqual((digest, size), ("", ""))
                    continue
                data = z.read(path)
                want = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
                self.assertEqual((digest, size), (want, str(len(data))), path)
            self.assertEqual([n for n in names if n.startswith(DIST + "licenses/")], [DIST + "licenses/" + n for n in sorted(LICENCES)])
            for n in LICENCES:
                self.assertEqual(z.read(DIST + "licenses/" + n), published(n).read_bytes(), n)
            wheel_file = email.message_from_bytes(z.read(DIST + "WHEEL"))
            self.assertEqual((wheel_file["Wheel-Version"], wheel_file["Root-Is-Purelib"], wheel_file["Tag"]), ("1.0", "true", "py3-none-any"))
            meta = email.message_from_bytes(z.read(DIST + "METADATA"))
            import tomllib
            project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
            self.assertEqual((meta["Metadata-Version"], meta["Name"], meta["Version"], meta["Summary"], meta["Requires-Python"]), ("2.4", project["name"], WHEEL_VERSION, project["description"], project["requires-python"]))
            self.assertEqual((meta.get_all("License-File"), meta.get_all("Dynamic")), (LICENCES, ["license-file"]))
            self.assertEqual(sorted(meta.get_all("Provides-Extra")), sorted(project["optional-dependencies"]))
            self.assertEqual(len(meta.get_all("Requires-Dist")), sum(len(v) for v in project["optional-dependencies"].values()))
            self.assertIn('Requires-Dist: uvicorn<1,>=0.30; extra == "web"', z.read(DIST + "METADATA").decode())
            self.assertEqual(z.read(DIST + "entry_points.txt"), b"[console_scripts]\nyumiscript = yumiscript:main\n")
            self.assertEqual(z.read(DIST + "top_level.txt"), b"yumiscript\nyumiscript_core\n")

    def test_pip_installs_it_offline_and_the_install_imports(self):
        with tempfile.TemporaryDirectory(prefix="yumiscript-wheel-pip-") as tmp:
            done = subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-index", "--disable-pip-version-check", "--target", tmp, str(wheel())], capture_output=True, text=True)
            if "No module named pip" in done.stderr:
                self.skipTest("this Python has no pip (the wheel structure is checked by the test above)")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            code = "import yumiscript, yumiscript_core.version as v; print(v.VERSION, yumiscript.__file__)"
            ran = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import yumiscript, yumiscript_core.version as v; print(v.VERSION, yumiscript.__file__)" % tmp], capture_output=True, text=True, cwd=tmp)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertTrue(ran.stdout.startswith(VERSION + " " + tmp), ran.stdout)
            self.assertTrue((Path(tmp) / ("yumiscript_language-%s.dist-info" % WHEEL_VERSION) / "RECORD").is_file())

    def test_the_files_of_the_licences_are_in_the_inventory(self):
        """the wheel of a release is made from a copy of the files that the inventory names (artifacts.yus)"""
        done = release("inventory", "--root", ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(sorted(set(LICENCES) - set(done.stdout.splitlines())), [])

    def test_deterministic_across_runs(self):
        with tempfile.TemporaryDirectory(prefix="yumiscript-wheel-again-") as tmp:
            again = Path(tmp) / NAME
            self.assertEqual(release("wheel", "-o", again, "--root", ROOT, cwd=tmp).returncode, 0)
            self.assertEqual(sha(again), sha(wheel()))


class WheelAgainstSetuptools(unittest.TestCase):
    def test_same_members_and_bytes_as_pip_wheel(self):
        try:
            import setuptools, wheel as _wheel  # noqa: F401
        except ImportError:
            self.skipTest("setuptools and wheel are not installed on this host (the independent checks in WheelValid ran)")
        with tempfile.TemporaryDirectory(prefix="yumiscript-wheel-ref-") as tmp:
            src = Path(tmp) / "src"
            shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "target", "__pycache__", "build", "*.egg-info"))
            for n in LICENCES:                                       # the wheel is that of the public copy
                shutil.copy2(published(n), src / n)
            done = subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-build-isolation", "--no-deps", "--disable-pip-version-check", "-w", str(Path(tmp) / "dist")], cwd=src, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            ref = Path(tmp) / "dist" / NAME
            with zipfile.ZipFile(ref) as r, zipfile.ZipFile(wheel()) as m:
                self.assertEqual(sorted(r.namelist()), sorted(m.namelist()))
                differ = sorted(n for n in r.namelist() if r.read(n) != m.read(n))
                self.assertEqual(differ, [DIST + "RECORD", DIST + "WHEEL"])
                records = lambda z: {line.rsplit(",", 2)[0]: line for line in z.read(DIST + "RECORD").decode().splitlines()}
                self.assertEqual({k: v for k, v in records(r).items() if "WHEEL" not in k and "RECORD" not in k}, {k: v for k, v in records(m).items() if "WHEEL" not in k and "RECORD" not in k})
                self.assertEqual(email.message_from_bytes(r.read(DIST + "WHEEL"))["Tag"], email.message_from_bytes(m.read(DIST + "WHEEL"))["Tag"])


class WheelRefusals(unittest.TestCase):
    def tree(self, pyproject=None, version=None):
        tmp = tempfile.TemporaryDirectory(prefix="yumiscript-wheel-tree-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "yumiscript_core").mkdir()
        (base / "yumiscript.py").write_text("x = 1\n")
        (base / "yumiscript_core" / "__init__.py").write_text("")
        (base / "yumiscript_core" / ".hidden.py").write_text("")
        (base / "yumiscript_core" / "version.py").write_text('VERSION = "%s"\n' % (version or "1.2.3"))
        (base / "pyproject.toml").write_text(pyproject or '[project]\nname = "demo-pkg"\nversion = "1.2.3"\n\n[tool.setuptools]\npy-modules = ["yumiscript"]\npackages = ["yumiscript_core"]\n')
        return base

    def test_a_small_tree_makes_the_wheel_of_its_name_and_skips_dotfiles(self):
        base = self.tree()
        out = base / "demo_pkg-1.2.3-py3-none-any.whl"
        done = release("wheel", "-o", out, "--root", base)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.namelist(), ["yumiscript.py", "yumiscript_core/__init__.py", "yumiscript_core/version.py", "demo_pkg-1.2.3.dist-info/METADATA", "demo_pkg-1.2.3.dist-info/WHEEL",
                                            "demo_pkg-1.2.3.dist-info/top_level.txt", "demo_pkg-1.2.3.dist-info/RECORD"])
            self.assertEqual(z.read("demo_pkg-1.2.3.dist-info/METADATA"), b"Metadata-Version: 2.4\nName: demo-pkg\nVersion: 1.2.3\n")

    def test_a_pre_release_version_is_spelled_as_pep_440_in_the_name_and_the_metadata(self):
        for version, spelled in (("0.6.0-dev.4", "0.6.0.dev4"), ("1.0.0-rc.1", "1.0.0rc1"), ("2.0.0", "2.0.0"), ("1.0-devx", "1.0-devx")):
            pyproject = '[project]\nname = "demo-pkg"\nversion = "%s"\n\n[tool.setuptools]\npy-modules = ["yumiscript"]\npackages = ["yumiscript_core"]\n' % version
            base = self.tree(pyproject=pyproject, version=version)
            out = base / ("demo_pkg-%s-py3-none-any.whl" % spelled)
            done = release("wheel", "-o", out, "--root", base)
            self.assertEqual(done.returncode, 0, version + done.stdout + done.stderr)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(z.read("demo_pkg-%s.dist-info/METADATA" % spelled), ("Metadata-Version: 2.4\nName: demo-pkg\nVersion: %s\n" % spelled).encode())
            if version == "0.6.0-dev.4":
                done = subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-index", "--disable-pip-version-check", "--target", str(base / "site"), str(out)], capture_output=True, text=True)
                if "No module named pip" not in done.stderr:
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            wrong = base / ("demo_pkg-%s-py3-none-any.whl" % version)
            if spelled != version:
                self.assertEqual(release("wheel", "-o", wrong, "--root", base).returncode, 2)

    def test_wrong_file_name_is_a_usage_error(self):
        base = self.tree()
        done = release("wheel", "-o", base / "other-1.0-py3-none-any.whl", "--root", base)
        self.assertEqual(done.returncode, 2)
        self.assertIn("expected wheel demo_pkg-1.2.3-py3-none-any.whl", done.stderr)

    def test_version_differing_from_version_py_is_refused(self):
        base = self.tree(version="9.9.9")
        done = release("wheel", "-o", base / "demo_pkg-1.2.3-py3-none-any.whl", "--root", base)
        self.assertEqual(done.returncode, 1)
        self.assertIn("differs from VERSION 9.9.9", done.stderr)

    def test_unsupported_input_is_refused_not_dropped(self):
        for text, why in (('[project]\nname = "d"\nversion = "1.2.3"\nreadme = "README.md"\n[tool.setuptools]\npackages = ["yumiscript_core"]\n', 'key "readme"'),
                          ('[project]\nname = "d"\nversion = "1.2.3"\ndependencies = [\n  "a",\n]\n[tool.setuptools]\npackages = ["yumiscript_core"]\n', "multi-line arrays"),
                          ('[project]\nname = "d"\nversion = "1.2.3"\n[tool.setuptools]\npackages = ["yumiscript_core"]\n[tool.other]\nx = "y"\n', "table [tool.other]"),
                          ('[project]\nname = "d"\nversion = "1.2.3"\n[tool.setuptools]\n', "no py-modules")):
            with self.subTest(why=why):
                base = self.tree(text)
                done = release("wheel", "-o", base / "d-1.2.3-py3-none-any.whl", "--root", base)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(why, done.stderr)

    def test_usage(self):
        for args in (["wheel"], ["wheel", "--root", "."], ["zip", "-o", "x.zip", "--wheel"]):
            self.assertEqual(release(*args).returncode, 2, args)


class ZipWithWheel(unittest.TestCase):
    def test_the_wheel_is_the_last_member_with_its_bytes(self):
        with tempfile.TemporaryDirectory(prefix="yumiscript-zipwheel-") as tmp:
            out = Path(tmp) / "with.zip"
            done = release("zip", "-o", out, "--root", ROOT, "--wheel", wheel())
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            with zipfile.ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(z.namelist()[-1], "yumiscript/dist/" + NAME)
                self.assertEqual(z.read("yumiscript/dist/" + NAME), wheel().read_bytes())
                self.assertEqual(oct(z.getinfo("yumiscript/dist/" + NAME).external_attr >> 16), "0o100644")
            wrong = Path(tmp) / "other.whl"
            wrong.write_bytes(b"x")
            self.assertEqual(release("zip", "-o", Path(tmp) / "w.zip", "--root", ROOT, "--wheel", wrong).returncode, 2)
            self.assertEqual(release("zip", "-o", Path(tmp) / "w.zip", "--root", ROOT, "--wheel", Path(tmp) / NAME).returncode, 3)


if __name__ == "__main__":
    unittest.main()

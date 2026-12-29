"""selfhost/ypm/package.yus (package import resolution in YumiScript) against yumiscript_core.ypm.package_entry (the oracle).

Projects are made with the reference package manager (init, add --path); the probe (tests/g2_programs/ypm_probe.yus, compiled with a
compiler built from this tree) must give the same entry path, or the same PackageError text, for the same directory and name.
Cases the port reports as `unsupported` (Python-internal wording) are listed in the test that creates them.
"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from yumiscript_core import ypm

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
PROBE = None
SKIP_REASON = None
_tmp = None


def setUpModule():
    global PROBE, SKIP_REASON, _tmp
    if not SEED.exists():
        SKIP_REASON = "bootstrap compiler missing"
        return
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-ypm-")
    compiler = Path(_tmp.name) / "yumic"
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(compiler), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    probe = Path(_tmp.name) / "probe"
    r = subprocess.run([str(compiler), "build", str(ROOT / "tests" / "g2_programs" / "ypm_probe.yus"), "-o", str(probe), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    PROBE = str(probe)


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


class Resolution(unittest.TestCase):
    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.registry = self.base / "registry"
        self.app = ypm.initialize(self.base / "app", "demo")

    def invoke(self, *args, cwd=None):
        old = Path.cwd()
        try:
            os.chdir(cwd or self.app)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = ypm.dispatch([*args, "--registry", str(self.registry)])
            self.assertEqual(status, 0, out.getvalue())
        finally:
            os.chdir(old)

    def lib(self, name, ver="1.0.0", deps=None, body="let number = 42\n"):
        root = ypm.initialize(self.base / (name + "-" + ver), name)
        info = ypm.manifest(root)
        info["package"]["version"] = ver
        info["dependencies"] = deps or {}
        (root / "yumiscript.toml").write_text(ypm.manifest_text(info), encoding="utf-8")
        (root / "src/main.yus").write_text(body, encoding="utf-8")
        return root

    def reference(self, directory, name):
        try:
            return "ok " + str(ypm.package_entry(directory, name))
        except (ValueError, OSError) as exc:
            return "error " + str(exc)

    def mine(self, directory, name):
        r = subprocess.run([PROBE, str(directory), name], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.rstrip("\n")

    def same(self, directory, name):
        expected = self.reference(directory, name)
        got = self.mine(directory, name)
        self.assertEqual(got, expected, (str(directory), name))
        return got

    def test_declared_package(self):
        dep = self.lib("mathbox")
        self.invoke("add", "mathbox", "--path", str(dep))
        self.assertTrue(self.same(self.app / "src", "mathbox").startswith("ok "))
        self.assertTrue(self.same(self.app, "mathbox").startswith("ok "))
        self.assertTrue(self.same(self.app / "src", "other").startswith("error undeclared dependency"))
        for bad in ("Mathbox", "", "a-b", "x" * 70, "con", "9a", "mathbox "):
            self.same(self.app / "src", bad)

    def test_not_installed_and_no_project(self):
        self.same(self.app / "src", "mathbox")
        outside = self.base / "outside"
        outside.mkdir()
        self.same(outside, "mathbox")
        self.assertEqual(self.mine(outside, "mathbox"), "error yumiscript.toml not found")

    def test_transitive_dependency_rules(self):
        inner = self.lib("inner", body="let n = 1\n")
        outer = self.lib("outer", deps={"inner": "path:" + str(inner)}, body="let m = 2\n")
        self.invoke("add", "outer", "--path", str(outer))
        store = self.app / ".yumiscript" / "packages"
        lock = ypm.load_lock(self.app)
        outer_dir = store / lock["packages"]["outer"]["sha256"] / "src"
        inner_dir = store / lock["packages"]["inner"]["sha256"] / "src"
        self.same(self.app / "src", "outer")
        self.same(self.app / "src", "inner")  # undeclared in the project, declared only by `outer`
        self.same(outer_dir, "inner")
        self.same(outer_dir, "outer")
        self.same(inner_dir, "inner")
        self.same(store, "outer")

    def test_manifest_changes_and_broken_lock(self):
        dep = self.lib("mathbox")
        self.invoke("add", "mathbox", "--path", str(dep))
        toml = (self.app / "yumiscript.toml").read_text()
        (self.app / "yumiscript.toml").write_text(toml + "\n# a comment changes nothing\n")
        self.assertTrue(self.same(self.app, "mathbox").startswith("ok "))
        (self.app / "yumiscript.toml").write_text(toml.replace('version = "0.1.0"', 'version = "0.1.1"'))
        self.assertEqual(self.same(self.app, "mathbox"), "error manifest changed; run update")
        for bad in ('[package]\nname = "demo"\n', "garbage line\n", '[package]\nname = "demo"\nname = "x"\n', '[package]\n[package]\n',
                    '[package]\nname = "Demo"\nversion = "0.1.0"\nentry = "src/main.yus"\n',
                    '[package]\nname = "demo"\nversion = "1.0"\nentry = "src/main.yus"\n',
                    '[package]\nname = "demo"\nversion = "0.1.0"\nentry = "lib/main.yus"\n',
                    '[package]\nname = "demo"\nversion = "0.1.0"\nentry = "src/../main.yus"\n',
                    '[package]\nname = "demo"\nversion = "0.1.0"\nentry = "src/main.yus"\n[dependencies]\nmathbox = "bogus"\n',
                    '[package]\nname = "demo"\nversion = "0.1.0"\nentry = "src/main.yus"\n[dependencies]\nBad = "1.0.0"\n'):
            (self.app / "yumiscript.toml").write_text(bad)
            self.same(self.app, "mathbox")
        (self.app / "yumiscript.toml").write_text(toml)
        self.assertTrue(self.same(self.app, "mathbox").startswith("ok "))
        lock = json.loads((self.app / "yumiscript.lock").read_text())
        for mutate in (lambda d: d.update(format=2), lambda d: d.update(manifest="zz"), lambda d: d.pop("packages"),
                       lambda d: d["packages"]["mathbox"].update(sha256="short"), lambda d: d["packages"]["mathbox"].update(version="x"),
                       lambda d: d["packages"]["mathbox"].update(entry="main.yus"), lambda d: d["packages"]["mathbox"].update(deps=["ghost"]),
                       lambda d: d["packages"]["mathbox"].update(deps="no"), lambda d: d.update(packages=[])):
            broken = json.loads(json.dumps(lock))
            mutate(broken)
            (self.app / "yumiscript.lock").write_text(json.dumps(broken))
            self.same(self.app, "mathbox")
        (self.app / "yumiscript.lock").write_text(json.dumps(lock))
        self.assertTrue(self.same(self.app, "mathbox").startswith("ok "))

    def test_symlinks_and_missing_entries_are_refused(self):
        dep = self.lib("mathbox")
        self.invoke("add", "mathbox", "--path", str(dep))
        lock = ypm.load_lock(self.app)
        folder = self.app / ".yumiscript" / "packages" / lock["packages"]["mathbox"]["sha256"]
        entry = folder / "src" / "main.yus"
        data = entry.read_bytes()
        entry.unlink()
        self.same(self.app, "mathbox")  # entry missing
        entry.symlink_to(self.base / "elsewhere.yus")
        self.same(self.app, "mathbox")  # symlink prohibited
        entry.unlink()
        entry.write_bytes(data)
        src = folder / "src"
        moved = folder / "src_real"
        src.rename(moved)
        src.symlink_to(moved)
        self.same(self.app, "mathbox")
        src.unlink()
        moved.rename(src)
        self.assertTrue(self.same(self.app, "mathbox").startswith("ok "))
        # a symlinked package store or state directory
        state = self.app / ".yumiscript"
        real_state = self.base / "real_state"
        state.rename(real_state)
        state.symlink_to(real_state)
        self.same(self.app, "mathbox")
        state.unlink()
        real_state.rename(state)
        store = state / "packages"
        real_store = self.base / "real_store"
        store.rename(real_store)
        store.symlink_to(real_store)
        self.same(self.app, "mathbox")
        store.unlink()
        real_store.rename(store)
        folder.rename(folder.with_name("moved"))
        folder.symlink_to(folder.with_name("moved"))
        self.same(self.app, "mathbox")

    def test_manifest_syntax_variants(self):
        dep = self.lib("mathbox")
        self.invoke("add", "mathbox", "--path", str(dep))
        text = (self.app / "yumiscript.toml").read_text()
        for variant in (text.replace(" = ", "="), text.replace(" = ", "\t=\t"), text.replace('"', "'"), "# lead\n" + text, text.replace("\n", "\r\n"),
                        "\n\n" + text + "\n\n", text.replace("[package]", "[package]   # c"), text.replace('name = "demo"', 'name = "demo"  # note')):
            (self.app / "yumiscript.toml").write_text(variant, newline="")
            self.same(self.app, "mathbox")


if __name__ == "__main__":
    unittest.main()

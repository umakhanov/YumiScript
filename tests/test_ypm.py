import contextlib
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from yumiscript_core import ypm


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


class PackageManagerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.registry = self.base / "registry"
        self.app = ypm.initialize(self.base / "app", "demo")

    def invoke(self, *args, cwd=None, ok=True, registry=None):
        old = Path.cwd()
        try:
            os.chdir(cwd or self.app)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = ypm.dispatch([*args, "--registry", str(registry or self.registry)])
            self.assertEqual(status, 0 if ok else 1, out.getvalue())
            return out.getvalue()
        finally:
            os.chdir(old)

    def lib(self, name, ver="1.0.0", deps=None):
        root = ypm.initialize(self.base / (name + "-" + ver), name)
        info = ypm.manifest(root)
        info["package"]["version"] = ver
        info["dependencies"] = deps or {}
        (root / "yumiscript.toml").write_text(ypm.manifest_text(info), encoding="utf-8")
        (root / "src/main.yus").write_text('let number = 42\n', encoding="utf-8")
        return root

    def publish(self, name, ver="1.0.0", deps=None):
        root = self.lib(name, ver, deps)
        self.invoke("publish", cwd=root)
        return root

    def test_init_existing_entry_and_manifest(self):
        path = self.base / "new"
        (path / "src").mkdir(parents=True)
        (path / "src/main.yus").write_text("print(7)", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ypm.dispatch(["init", str(path)]), 0)
        self.assertEqual(ypm.project_entry(path / "src").read_text(), "print(7)")
        with self.assertRaisesRegex(ypm.PackageError, "already"):
            ypm.initialize(path, "new")

    def test_local_install_run_and_remove(self):
        dep = self.lib("mathbox")
        self.invoke("add", "mathbox", "--path", str(dep))
        path = ypm.package_entry(self.app / "src", "mathbox")
        self.assertEqual(path.read_text().strip(), "let number = 42")
        from yumiscript import execute_file
        entry = ypm.project_entry(self.app)
        entry.write_text("import pkg.mathbox as m; let answer = m.number", encoding="utf-8")
        self.assertEqual(execute_file(entry).get("answer"), 42)
        self.invoke("remove", "mathbox")
        with self.assertRaisesRegex(ypm.PackageError, "undeclared"):
            ypm.package_entry(self.app, "mathbox")

    def test_semver(self):
        for spec, match, reject in [("^1.2.3", "1.9.9", "2.0.0"),
                                     ("^0.2.1", "0.2.8", "0.3.0"),
                                     ("^0.0.7", "0.0.7", "0.0.8"),
                                     ("1.1.3", "1.1.3", "1.1.4")]:
            self.assertTrue(ypm.matches(spec, match))
            self.assertFalse(ypm.matches(spec, reject))
        for bad in ["1", "01.0.0", "-1.0.0", "stable"]:
            with self.assertRaises(ypm.PackageError):
                ypm.matches(bad, "1.2.3")

    def test_resolution_backtracks_and_conflicts_are_atomic(self):
        self.publish("z", "1.0.0")
        self.publish("z", "2.0.0")
        self.publish("a", "1.0.0", {"z": "^1.0.0"})
        self.publish("a", "1.1.0", {"z": "^2.0.0"})
        self.invoke("add", "a", "^1.0.0")
        self.invoke("add", "z", "1.0.0")
        self.assertEqual(ypm.load_lock(self.app)["packages"]["a"]["version"], "1.0.0")
        manifest = (self.app / "yumiscript.toml").read_bytes()
        lock = (self.app / "yumiscript.lock").read_bytes()
        self.invoke("add", "z", "5.0.0", ok=False)
        self.assertEqual(manifest, (self.app / "yumiscript.toml").read_bytes())
        self.assertEqual(lock, (self.app / "yumiscript.lock").read_bytes())

    def test_install_pinned_update_advances(self):
        self.publish("dep", "1.0.0")
        self.invoke("add", "dep", "^1.0.0")
        self.publish("dep", "1.1.0")
        self.invoke("clean")
        self.invoke("install")
        self.assertEqual(ypm.load_lock(self.app)["packages"]["dep"]["version"], "1.0.0")
        self.invoke("update")
        self.assertEqual(ypm.load_lock(self.app)["packages"]["dep"]["version"], "1.1.0")

    def test_reject_cache_and_registry_tamper(self):
        root = self.publish("dep")
        self.invoke("add", "dep")
        cache = next((self.app / ".yumiscript/cache").glob("*.ypkg"))
        cache.write_bytes(b"invalid")
        self.assertIn("integrity", self.invoke("install", ok=False))
        self.invoke("clean")
        archive = self.registry / "dep/1.0.0.ypkg"
        (root / "src/main.yus").write_text("print(2)", encoding="utf-8")
        archive.write_bytes(ypm.project_archive(root))
        self.assertIn("integrity", self.invoke("install", ok=False))

    def test_reject_installed_tamper(self):
        root = self.lib("dep")
        self.invoke("add", "dep", "--path", str(root))
        ypm.package_entry(self.app, "dep").write_text("print(2)", encoding="utf-8")
        self.assertIn("modified", self.invoke("install", ok=False))

    def test_snapshot_and_cached_offline_install(self):
        root = self.lib("dep")
        self.invoke("add", "dep", "--path", str(root))
        (root / "src/main.yus").unlink()
        self.invoke("install")
        self.assertTrue(ypm.package_entry(self.app, "dep").exists())

    def test_publish_immutable_and_no_local_dependency(self):
        root = self.publish("dep")
        self.invoke("publish", cwd=root, ok=False)
        self.invoke("publish", cwd=self.lib("other", deps={"dep": "path:../dep"}), ok=False)

    def test_transitive_declared_only(self):
        self.publish("z")
        self.publish("a", deps={"z": "1.0.0"})
        self.invoke("add", "a")
        with self.assertRaisesRegex(ypm.PackageError, "undeclared"):
            ypm.package_entry(self.app, "z")
        self.assertTrue(ypm.package_entry(ypm.package_entry(self.app, "a").parent, "z").exists())

    def test_payload_validation(self):
        obj = ypm.decode(ypm.project_archive(self.app))
        for path in ["../bad.yus", "src/../file.yus", "src/CON.yus", "src/s\\a.yus"]:
            with self.subTest(path=path), self.assertRaises(ypm.PackageError):
                ypm.decode(ypm.packed({**obj, "files": {path: "x"}}))
        for url in ["http://registry.example", "https://name:password@registry.example"]:
            with self.assertRaises(ypm.PackageError):
                ypm.registry_path(url)

    def test_remote_registry_with_local_http_fixture(self):
        self.publish("netlib")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(
            QuietHandler, directory=str(self.registry)))
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{httpd.server_port}"
            self.invoke("add", "netlib", registry=url)
            self.invoke("clean", registry=url)
            self.invoke("install", registry=url)
            index = self.registry / "netlib/index.json"
            index.write_text(json.dumps({"1.0.0": "0"*64}), encoding="utf-8")
            self.assertIn("digest", self.invoke("update", registry=url, ok=False))
        finally:
            httpd.shutdown()
            thread.join()
            httpd.server_close()

    def test_recover_interrupted_commit(self):
        self.invoke("install")
        lock = ypm.load_lock(self.app)
        tx = {"manifest": (self.app / "yumiscript.toml").read_text(), "lock": lock}
        (self.app / ".yumiscript/pending.json").write_bytes(ypm.packed(tx))
        (self.app / "yumiscript.lock").write_text("broken")
        self.invoke("install")
        self.assertEqual(ypm.load_lock(self.app), lock)
        self.assertFalse((self.app / ".yumiscript/pending.json").exists())

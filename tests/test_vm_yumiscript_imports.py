"""Imports in the VM written in YumiScript: `import pkg.NAME` (package imports) and relative imports that must not depend on $PWD or on
symbolic links being ignored.  Oracle: the Python reference (`python3 yumiscript.py run ENTRY`).

Programs are compiled with the Rust tool (`yumiscript compile`) the way the VM tests do, and run with `yumiscript-vm`.  Environment: YUMI_VM=PATH
uses an existing build; YUMI_NATIVE_VM=PATH overrides the Rust tool.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from yumiscript_core import ypm

ROOT = Path(__file__).resolve().parent.parent
RUST = Path(os.environ.get("YUMI_NATIVE_VM", str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")))
SEED = ROOT / "bootstrap" / "yumic-seed"
VM = None
SKIP_REASON = None
_tmp = None


def setUpModule():
    global VM, SKIP_REASON, _tmp
    if not RUST.exists():
        SKIP_REASON = "Rust tool not built: %s" % RUST
        return
    if os.environ.get("YUMI_VM"):
        VM = os.environ["YUMI_VM"]
        return
    if not SEED.exists():
        SKIP_REASON = "bootstrap compiler missing"
        return
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-vmi-")
    work = Path(_tmp.name)
    for src, out, tool in (("selfhost/yumic.yus", "yumic", SEED), ("selfhost/vm/yumiscript_vm.yus", "yumiscript-vm", work / "yumic")):
        r = subprocess.run([str(tool), "build", str(ROOT / src), "-o", str(work / out), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError(r.stdout + r.stderr)
    VM = str(work / "yumiscript-vm")


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


class Base(unittest.TestCase):
    def setUp(self):
        if SKIP_REASON:
            self.skipTest(SKIP_REASON)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def both(self, entry, cwd, env=None):
        """Run ENTRY (a path as given on the command line, relative to cwd) with the reference and with the VM; compare."""
        env = dict(os.environ, **(env or {}))
        ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(entry)], capture_output=True, text=True, cwd=cwd, env=env, timeout=60)
        ybc = self.base / "out.ybc"
        comp = subprocess.run([str(RUST), "compile", str(entry), "-o", str(ybc)], capture_output=True, text=True, cwd=cwd, env=env)
        self.assertEqual(comp.returncode, 0, comp.stderr)
        mine = subprocess.run([VM, str(ybc)], capture_output=True, text=True, cwd=cwd, env=env, timeout=60)
        mine_err = mine.stderr.replace("YumiScript error: uncaught exception: ", "YumiScript error: ", 1)
        self.assertEqual(mine.stdout, ref.stdout, (mine.stderr, ref.stderr))
        self.assertEqual(mine.returncode, ref.returncode, (mine.stderr, ref.stderr))
        if ref.returncode:
            self.assertEqual(mine_err, ref.stderr)
        return ref


class Packages(Base):
    def project(self):
        app = ypm.initialize(self.base / "app", "demo")
        self.registry = self.base / "registry"
        return app

    def invoke(self, app, *args):
        old = Path.cwd()
        try:
            os.chdir(app)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = ypm.dispatch([*args, "--registry", str(self.registry)])
            self.assertEqual(status, 0, out.getvalue())
        finally:
            os.chdir(old)

    def lib(self, name, deps=None, body="let number = 42\n"):
        root = ypm.initialize(self.base / ("lib_" + name), name)
        info = ypm.manifest(root)
        info["dependencies"] = deps or {}
        (root / "yumiscript.toml").write_text(ypm.manifest_text(info), encoding="utf-8")
        (root / "src/main.yus").write_text(body, encoding="utf-8")
        return root

    def test_package_import_runs(self):
        app = self.project()
        dep = self.lib("mathbox", body="fn double(x) { return x * 2 }\nlet number = 42\nprint(\"mathbox loaded\")\n")
        self.invoke(app, "add", "mathbox", "--path", str(dep))
        (app / "src" / "main.yus").write_text("import pkg.mathbox as m\nimport pkg.mathbox as again\nprint(m.number, m.double(21), again.number)\n")
        ref = self.both(app / "src" / "main.yus", app)
        self.assertEqual(ref.stdout, "mathbox loaded\n42 42 42\n")
        self.both("src/main.yus", app)

    def test_nested_packages_and_relative_imports_inside_a_package(self):
        app = self.project()
        inner = self.lib("inner", body="let n = 7\n")
        outer = self.lib("outer", deps={"inner": "path:" + str(inner)}, body='import "util.yus" as util\nimport pkg.inner as inner\nlet total = inner.n + util.k\n')
        (outer / "src" / "util.yus").write_text("let k = 5\n")
        self.invoke(app, "add", "outer", "--path", str(outer))
        (app / "src" / "main.yus").write_text("import pkg.outer as o\nprint(o.total)\n")
        self.assertEqual(self.both(app / "src" / "main.yus", app).stdout, "12\n")

    def test_package_errors(self):
        app = self.project()
        (app / "src" / "main.yus").write_text("import pkg.mathbox as m\nprint(m.number)\n")
        self.both(app / "src" / "main.yus", app)  # not installed
        dep = self.lib("mathbox")
        self.invoke(app, "add", "mathbox", "--path", str(dep))
        (app / "src" / "main.yus").write_text("import pkg.other as m\n")
        self.both(app / "src" / "main.yus", app)  # undeclared
        (app / "src" / "main.yus").write_text("import pkg.mathbox as m\n")
        (app / "yumiscript.toml").write_text((app / "yumiscript.toml").read_text().replace('"0.1.0"', '"0.2.0"'))
        self.both(app / "src" / "main.yus", app)  # manifest changed
        loose = self.base / "loose"
        loose.mkdir()
        (loose / "main.yus").write_text("import pkg.mathbox as m\n")
        self.both(loose / "main.yus", loose)  # no yumiscript.toml


class RelativeImports(Base):
    def tree(self):
        root = self.base / "proj"
        (root / "lib").mkdir(parents=True)
        (root / "lib" / "util.yus").write_text('import "../shared.yus" as shared\nlet name = "util"\nlet both = shared.value + 1\nprint("util loaded")\n')
        (root / "shared.yus").write_text("let value = 10\n")
        (root / "main.yus").write_text('import "lib/util.yus" as util\nimport "shared.yus" as shared\nprint(util.name, util.both, shared.value)\n')
        return root

    def test_relative_entry_name_and_other_cwd(self):
        root = self.tree()
        self.both("main.yus", root)
        self.both("./main.yus", root)
        self.both("proj/main.yus", self.base)
        self.both("../main.yus", root / "lib")

    def test_pwd_is_not_trusted(self):
        root = self.tree()
        for pwd in ("/nonexistent", "", "/tmp", str(self.base)):
            self.both("main.yus", root, env={"PWD": pwd})

    def test_symbolic_links(self):
        root = self.tree()
        link = self.base / "linkdir"
        link.symlink_to(root)
        self.both(link / "main.yus", self.base)
        self.both("linkdir/main.yus", self.base)
        # a link to a module file; the module resolves its own imports beside the link target
        other = self.base / "other"
        (other / "deep").mkdir(parents=True)
        (other / "deep" / "real.yus").write_text('import "sibling.yus" as s\nlet v = s.x\n')
        (other / "deep" / "sibling.yus").write_text("let x = 3\n")
        (other / "main.yus").write_text('import "alias.yus" as a\nimport "deep/real.yus" as r\nprint(a.v, r.v)\n')
        (other / "alias.yus").symlink_to("deep/real.yus")
        self.both(other / "main.yus", self.base)

    def test_circular_import_through_a_link(self):
        d = self.base / "cyc"
        d.mkdir()
        (d / "a.yus").write_text('import "b.yus" as b\n')
        (d / "b.yus").write_text('import "link_a.yus" as a\n')
        (d / "link_a.yus").symlink_to("a.yus")
        (d / "main.yus").write_text('import "a.yus" as a\n')
        self.both(d / "main.yus", self.base)
        self.both("cyc/main.yus", self.base)

    def test_missing_module_and_bad_specs(self):
        d = self.base / "bad"
        d.mkdir()
        for spec in ("missing.yus", "../nowhere/x.yus", "dir/../x.yus", "/etc/x.yus", "x.txt", "a\\\\b.yus"):
            (d / "main.yus").write_text('import "%s" as m\n' % spec)
            self.both("main.yus", d)

    def test_entry_reached_through_a_link_reports_the_real_path(self):
        root = self.tree()
        (root / "boom.yus").write_text('print("before")\nlet x = 1 / 0\n')
        link = self.base / "l2"
        link.symlink_to(root)
        self.both(link / "boom.yus", self.base)


if __name__ == "__main__":
    unittest.main()

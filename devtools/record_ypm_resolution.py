#!/usr/bin/env python3
"""record_ypm_resolution.py: records ONCE what the reference answers in tests/test_ypm_yumiscript.py (test_declared_package, test_transitive_dependency_rules, test_symlinks_and_missing_entries_are_refused)
into tests/manifests/ypm_resolution.json.  Each scenario is a list of OPERATIONS that tests/g2_programs/test_net5_ypm_resolution.yus replays with the native yumiscript-ypm and the native probe
(tests/g2_programs/ypm_probe.yus): ["lib", dir, toml, main], ["init_app"], ["add", name, dir], ["same", dir, name, expected, starts], ["unlink", p], ["symlink", target, link], ["rename", a, b],
["write", p, text].  Paths hold {BASE} (the scratch directory) and {SHA:name} (the sha-256 of a package in the lock); expected texts are the reference's package_entry result with the same masks.
Run: cd tests && PYTHONPATH=..:. python3 ../devtools/record_ypm_resolution.py"""
import contextlib, io, json, os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from yumiscript_core import ypm


class Scenario:
    def __init__(self):
        self.base = Path(tempfile.mkdtemp()).resolve()
        self.registry = self.base / "registry"
        self.app = ypm.initialize(self.base / "app", "demo")
        self.ops = [["init_app"]]
        self.shas = {}

    def mask(self, text):
        text = str(text).replace(str(self.base), "{BASE}")
        for name, sha in self.shas.items():
            text = text.replace(sha, "{SHA:%s}" % name)
        return text

    def invoke(self, *args):
        old = Path.cwd()
        try:
            os.chdir(self.app)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                status = ypm.dispatch([*args, "--registry", str(self.registry)])
            assert status == 0, out.getvalue()
        finally:
            os.chdir(old)

    def lib(self, name, ver="1.0.0", deps=None, body="let number = 42\n"):
        root = ypm.initialize(self.base / (name + "-" + ver), name)
        info = ypm.manifest(root)
        info["package"]["version"] = ver
        info["dependencies"] = deps or {}
        (root / "yumiscript.toml").write_text(ypm.manifest_text(info), encoding="utf-8")
        (root / "src/main.yus").write_text(body, encoding="utf-8")
        self.ops.append(["lib", name + "-" + ver, name, self.mask((root / "yumiscript.toml").read_text()), body])
        return root

    def add(self, name, dep):
        self.invoke("add", name, "--path", str(dep))
        self.ops.append(["add", name, self.mask(dep)])
        lock = ypm.load_lock(self.app)
        for pkg, info in lock["packages"].items():
            self.shas[pkg] = info["sha256"]

    def same(self, directory, name, starts=None):
        try:
            expected = "ok " + str(ypm.package_entry(directory, name))
        except (ValueError, OSError) as exc:
            expected = "error " + str(exc)
        self.ops.append(["same", self.mask(directory), name, self.mask(expected), starts])
        return expected

    def fs(self, *op):
        self.ops.append([op[0]] + [self.mask(x) if isinstance(x, (str, Path)) else x for x in op[1:]])


out = {}
# ---- test_declared_package
s = Scenario()
dep = s.lib("mathbox")
s.add("mathbox", dep)
assert s.same(s.app / "src", "mathbox", "ok ").startswith("ok ")
assert s.same(s.app, "mathbox", "ok ").startswith("ok ")
assert s.same(s.app / "src", "other", "error undeclared dependency").startswith("error undeclared dependency")
for bad in ("Mathbox", "", "a-b", "x" * 70, "con", "9a", "mathbox "):
    s.same(s.app / "src", bad)
out["test_declared_package"] = s.ops
# ---- test_transitive_dependency_rules
s = Scenario()
inner = s.lib("inner", body="let n = 1\n")
outer = s.lib("outer", deps={"inner": "path:" + str(inner)}, body="let m = 2\n")
s.add("outer", outer)
store = s.app / ".yumiscript" / "packages"
outer_dir = store / s.shas["outer"] / "src"
inner_dir = store / s.shas["inner"] / "src"
for d, n in ((s.app / "src", "outer"), (s.app / "src", "inner"), (outer_dir, "inner"), (outer_dir, "outer"), (inner_dir, "inner"), (store, "outer")):
    s.same(d, n)
out["test_transitive_dependency_rules"] = s.ops
# ---- test_symlinks_and_missing_entries_are_refused
s = Scenario()
dep = s.lib("mathbox")
s.add("mathbox", dep)
folder = s.app / ".yumiscript" / "packages" / s.shas["mathbox"]
entry = folder / "src" / "main.yus"
data = entry.read_bytes()
entry.unlink(); s.fs("unlink", entry)
s.same(s.app, "mathbox")  # entry missing
entry.symlink_to(s.base / "elsewhere.yus"); s.fs("symlink", s.base / "elsewhere.yus", entry)
s.same(s.app, "mathbox")  # symlink prohibited
entry.unlink(); s.fs("unlink", entry)
entry.write_bytes(data); s.fs("write", entry, data.decode())
src = folder / "src"
moved = folder / "src_real"
src.rename(moved); s.fs("rename", src, moved)
src.symlink_to(moved); s.fs("symlink", moved, src)
s.same(s.app, "mathbox")
src.unlink(); s.fs("unlink", src)
moved.rename(src); s.fs("rename", moved, src)
assert s.same(s.app, "mathbox", "ok ").startswith("ok ")
state = s.app / ".yumiscript"
real_state = s.base / "real_state"
state.rename(real_state); s.fs("rename", state, real_state)
state.symlink_to(real_state); s.fs("symlink", real_state, state)
s.same(s.app, "mathbox")
state.unlink(); s.fs("unlink", state)
real_state.rename(state); s.fs("rename", real_state, state)
store = state / "packages"
real_store = s.base / "real_store"
store.rename(real_store); s.fs("rename", store, real_store)
store.symlink_to(real_store); s.fs("symlink", real_store, store)
s.same(s.app, "mathbox")
store.unlink(); s.fs("unlink", store)
real_store.rename(store); s.fs("rename", real_store, store)
folder.rename(folder.with_name("moved")); s.fs("rename", folder, folder.with_name("moved"))
folder.symlink_to(folder.with_name("moved")); s.fs("symlink", folder.with_name("moved"), folder)
s.same(s.app, "mathbox")
out["test_symlinks_and_missing_entries_are_refused"] = s.ops
(ROOT / "tests/manifests/ypm_resolution.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
for k, ops in out.items():
    print(k, len(ops), [o[3] for o in ops if o[0] == "same"][:4])

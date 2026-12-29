"""Differential tests of the commands that the YumiScript command line took over from the Python CLI (yumiscript.py): init, clean (package manager),
fmt and test, against `python3 yumiscript.py` as the reference.  Compared: standard output, exit status and the files written (names and bytes).
Standard error is compared where the text is the reference's by design (init, clean, fmt); `yumiscript test` compares the PASS/FAIL lines.
The commands that are not ported (add, remove, install, update, publish; init --template without template files) must exit with status 3 and name a
reason on standard error, and must not touch the files.

All tools are built from this tree: the bootstrap seed builds a compiler, which builds yumic, yumiscript-vm, yumiscript-ypm, yumiscript-edit and yumiscript.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_ypm_commands
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOLS = None
CLI = None


def build(compiler, source, output):
    r = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError("building %s failed:\n%s%s" % (source, r.stdout, r.stderr))


def setUpModule():
    global _tmp, TOOLS, CLI
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-cmds-")
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    build(stage, ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", TOOLS / "yumiscript-vm")
    build(stage, ROOT / "selfhost" / "ypm" / "main.yus", TOOLS / "yumiscript-ypm")
    build(stage, ROOT / "selfhost" / "cli" / "edit.yus", TOOLS / "yumiscript-edit")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")
    CLI = TOOLS / "yumiscript"


def tearDownModule():
    if _tmp is not None:
        _tmp.cleanup()


def snapshot(base, ignore=()):
    """{relative path: bytes | 'dir' | 'link -> target'} of everything below base"""
    out = {}
    for current, dirs, names in os.walk(base):
        for name in dirs + names:
            full = Path(current) / name
            rel = str(full.relative_to(base))
            if rel in ignore:
                continue
            if full.is_symlink():
                out[rel] = "link -> " + os.readlink(full).replace(str(base), "<D>")
            elif full.is_dir():
                out[rel] = "dir"
            else:
                out[rel] = full.read_bytes()
    return out


def _choices_unquoted(text):
    import re
    return re.sub(r"\(choose from ([^)]*)\)", lambda m: "(choose from %s)" % m.group(1).replace("'", ""), text)


class Case(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="case-", dir=_tmp.name))
        self.count = 0

    def twin(self):
        """two identical working directories: one for the reference, one for the YumiScript tool"""
        self.count += 1
        a, b = self.base / ("ref%d" % self.count) / "work", self.base / ("nat%d" % self.count) / "work"
        a.mkdir(parents=True)
        b.mkdir(parents=True)
        return a, b

    def run_both(self, args, setup=None, subdir="", stderr=True, env=None, mask_stdout=True, tool=None):
        """tool: the program behind `yumiscript`; `yumiscript COMMAND --help` itself answers from help.yus (tests/test_cli_help.py)"""
        a, b = self.twin()
        if setup:
            setup(a)
            setup(b)
        results = []
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(TOOLS / tool) if tool else str(CLI)])):
            cwd = work / subdir if subdir else work
            environment = {"PATH": "/usr/bin:/bin", "HOME": str(work), "PYTHONDONTWRITEBYTECODE": "1"}
            environment.update(env or {})
            r = subprocess.run(command + list(args), cwd=cwd, capture_output=True, timeout=300, env=environment)
            out = r.stdout.decode("utf-8", "replace").replace(str(work), "<D>")
            err = r.stderr.decode("utf-8", "replace").replace(str(work), "<D>")
            results.append((r.returncode, out, err, snapshot(work)))
        ref, nat = results
        self.assertEqual(ref[0], nat[0], "exit status\nref stderr: %s\nnat stderr: %s" % (ref[2], nat[2]))
        self.assertEqual(ref[1], nat[1], "stdout")
        if stderr:
            # argparse of Python 3.14 prints the choices of an invalid choice without quotes, older versions with quotes
            self.assertEqual(_choices_unquoted(ref[2]), _choices_unquoted(nat[2]), "stderr")
        self.assertEqual(ref[3], nat[3], "files written")
        return ref, nat

    def refused(self, args, setup=None, word=None):
        """a command that is not ported: status 3, a reason on stderr, no file written"""
        a, b = self.twin()
        if setup:
            setup(b)
        before = snapshot(b, ignore=(".yumiscript/write.lock",))
        r = subprocess.run([str(CLI)] + list(args), cwd=b, capture_output=True, timeout=300, env={"PATH": "/usr/bin:/bin", "HOME": str(b)})
        err = r.stderr.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 3, err)
        self.assertIn("not available", err)
        if word:
            self.assertIn(word, err)
        self.assertEqual(r.stdout, b"")
        self.assertEqual(snapshot(b, ignore=(".yumiscript/write.lock",)), before)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class InitTests(Case):
    def test_init_in_empty_directory(self):
        self.run_both(["init"])

    def test_init_new_directory_with_name_derived(self):
        self.run_both(["init", "My-Project"])

    def test_init_nested_directory(self):
        self.run_both(["init", "a/b/c"])

    def test_init_with_name(self):
        self.run_both(["init", "--name", "tool"])
        self.run_both(["init", "--name=tool2", "sub"])

    def test_init_bad_names(self):
        self.run_both(["init", "--name", "Bad-Name"])
        self.run_both(["init", "--name", "con"])
        self.run_both(["init", "--name", "9lives"])
        self.run_both(["init", "Upper-Case"])
        self.run_both(["init", "123"])

    def test_init_twice(self):
        def setup(d):
            write(d / "yumiscript.toml", "[package]\nname = \"x\"\n")
        self.run_both(["init"], setup)

    def test_init_keeps_existing_entry_and_tests(self):
        def setup(d):
            write(d / "src" / "main.yus", "print(1)\n")
        self.run_both(["init"], setup)

    def test_init_keeps_existing_test(self):
        def setup(d):
            write(d / "tests" / "test_main.yus", "print(2)\n")
        self.run_both(["init"], setup)

    def test_init_target_is_a_file(self):
        def setup(d):
            write(d / "occupied", "x")
        self.run_both(["init", "occupied"], setup)

    def test_init_symlinked_state(self):
        def setup(d):
            (d / "elsewhere").mkdir()
            os.symlink(d / "elsewhere", d / ".yumiscript")
        self.run_both(["init"], setup)

    def test_init_symlinked_entry(self):
        def setup(d):
            (d / "src").mkdir()
            os.symlink("nowhere", d / "src" / "main.yus")
        self.run_both(["init"], setup)

    def test_init_usage(self):
        self.run_both(["init", "a", "b"])
        self.run_both(["init", "--bogus"])
        self.run_both(["init", "--name"])
        self.run_both(["init", "--template", "nonsense"])
        self.run_both(["init", "--help"], tool="yumiscript-ypm")

    def test_init_every_template(self):
        env = {"YUMI_TEMPLATES": str(ROOT / "yumiscript_core" / "templates")}
        for template in sorted(p.name for p in (ROOT / "yumiscript_core" / "templates").iterdir()):
            self.run_both(["init", "--template", template, "proj"], env=env)

    def test_init_template_in_current_directory_and_with_name(self):
        env = {"YUMI_TEMPLATES": str(ROOT / "yumiscript_core" / "templates")}
        self.run_both(["init", "--template=api", "--name", "svc"], env=env)

    def test_init_template_would_overwrite(self):
        env = {"YUMI_TEMPLATES": str(ROOT / "yumiscript_core" / "templates")}
        def setup(d):
            write(d / "src" / "main.yus", "mine\n")
        self.run_both(["init", "--template", "notes"], setup, env=env)
        def link(d):
            (d / "src").mkdir()
            os.symlink("nowhere", d / "src" / "main.yus")
        self.run_both(["init", "--template", "notes"], link, env=env)

    def test_init_template_without_template_files_is_refused(self):
        self.refused(["init", "--template", "notes"], word="YUMI_TEMPLATES")


class CleanTests(Case):
    def project(self, d):
        write(d / "yumiscript.toml", "[package]\nentry = \"src/main.yus\"\nname = \"p\"\nversion = \"0.1.0\"\n\n[dependencies]\n")
        write(d / "src" / "main.yus", "print(1)\n")

    def test_clean_without_project(self):
        self.run_both(["clean"])

    def test_clean_without_cache(self):
        self.run_both(["clean"], self.project)

    def test_clean_removes_cache_only(self):
        def setup(d):
            self.project(d)
            write(d / ".yumiscript" / "cache" / "x.ypkg", "data")
            write(d / ".yumiscript" / "cache" / "deep" / "y", "data")
            write(d / ".yumiscript" / "packages" / "abc" / "src" / "m.yus", "keep")
            write(d / "yumiscript.lock", "{}")
        self.run_both(["clean"], setup)

    def test_clean_from_a_subdirectory(self):
        def setup(d):
            self.project(d)
            write(d / ".yumiscript" / "cache" / "x.ypkg", "data")
            (d / "src" / "deeper").mkdir()
        self.run_both(["clean"], setup, subdir="src/deeper")

    def test_clean_with_bad_manifest(self):
        def setup(d):
            write(d / "yumiscript.toml", "[package]\nname = \"p\"\n")
        self.run_both(["clean"], setup)
        def setup2(d):
            write(d / "yumiscript.toml", "nonsense\n")
        self.run_both(["clean"], setup2)

    def test_clean_cache_is_a_symlink(self):
        def setup(d):
            self.project(d)
            (d / ".yumiscript").mkdir()
            os.symlink("elsewhere", d / ".yumiscript" / "cache")
        self.run_both(["clean"], setup)

    def test_clean_registry_option(self):
        self.run_both(["clean", "--registry", "somewhere"], self.project)
        self.run_both(["clean", "--bogus"], self.project)
        self.run_both(["clean", "--registry"], self.project)

    def test_clean_remote_registry_is_validated_like_the_reference(self):
        # round 10: the URL is checked and `clean` needs no network, so it works (it exited 3 before)
        self.run_both(["clean", "--registry", "https://example.invalid/x"], self.project)
        self.run_both(["clean", "--registry", "http://127.0.0.1:1"], self.project)
        self.run_both(["clean", "--registry", "http://example.invalid/x"], self.project)


def manifest(name, version, deps=None, entry="src/main.yus"):
    text = '[package]\nentry = "%s"\nname = "%s"\nversion = "%s"\n\n[dependencies]\n' % (entry, name, version)
    for k, v in (deps or {}).items():
        text += '%s = "%s"\n' % (k, v)
    return text


def make_package(root, name, version, deps=None, body=None):
    write(root / "yumiscript.toml", manifest(name, version, deps))
    write(root / "src" / "main.yus", body or "fn %s_version() { return \"%s\" }\n" % (name, version))


class DependencyTests(Case):
    """add, remove, install, update and publish against the reference, with path dependencies and a local registry directory"""

    def app(self, d, deps=None, lock=False):
        make_package(d / "app", "app", "0.1.0", deps)
        make_package(d / "lib", "libx", "1.2.0")
        make_package(d / "lib2", "liby", "0.3.1", {"libx": "path:../lib"})

    def test_add_path_dependency(self):
        self.run_both(["add", "libx", "--path", "../lib"], self.app, subdir="app")

    def test_add_path_with_dependencies_of_its_own(self):
        self.run_both(["add", "liby", "--path", "../lib2"], self.app, subdir="app")

    def test_add_path_variants(self):
        self.run_both(["add", "libx", "--path=../lib/"], self.app, subdir="app")
        self.run_both(["add", "libx", "--path", "./../lib/./"], self.app, subdir="app")
        self.run_both(["add", "libx", "--path", "../x/../lib"], self.app, subdir="app")

    def test_add_then_remove(self):
        def setup(d):
            self.app(d)
        self.run_both(["add", "libx", "--path", "../lib"], setup, subdir="app")
        a, b = self.base / ("ref%d" % self.count) / "work", self.base / ("nat%d" % self.count) / "work"
        results = []
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(CLI)])):
            r = subprocess.run(command + ["remove", "libx"], cwd=work / "app", capture_output=True, timeout=300,
                               env={"PATH": "/usr/bin:/bin", "HOME": str(work)})
            results.append((r.returncode, r.stdout.decode().replace(str(work), "<D>"), snapshot(work)))
        self.assertEqual(results[0], results[1])

    def test_add_errors(self):
        self.run_both(["add", "Bad-Name", "--path", "../lib"], self.app, subdir="app")
        self.run_both(["add", "libx", "1.0.0", "--path", "../lib"], self.app, subdir="app")
        self.run_both(["add", "libx", "--path", "../missing"], self.app, subdir="app")
        self.run_both(["add", "wrongname", "--path", "../lib"], self.app, subdir="app")
        self.run_both(["add", "libx", "nonsense"], self.app, subdir="app")
        self.run_both(["add", "app", "--path", "../app"], self.app, subdir="app")
        self.run_both(["add", "libx"], self.app, subdir="app")

    def test_add_usage(self):
        self.run_both(["add"], self.app, subdir="app")
        self.run_both(["add", "a", "b", "c"], self.app, subdir="app")
        self.run_both(["add", "--help"], self.app, subdir="app", tool="yumiscript-ypm")
        self.run_both(["remove", "--help"], self.app, subdir="app", tool="yumiscript-ypm")
        self.run_both(["install", "--help"], self.app, subdir="app", tool="yumiscript-ypm")

    def test_remove_errors(self):
        self.run_both(["remove", "libx"], self.app, subdir="app")
        self.run_both(["remove"], self.app, subdir="app")

    def test_install_and_update_with_paths_in_the_manifest(self):
        def setup(d):
            self.app(d, {"libx": "path:../lib", "liby": "path:../lib2"})
        self.run_both(["install"], setup, subdir="app")
        self.run_both(["update"], setup, subdir="app")

    def test_install_twice_uses_the_lock(self):
        def setup(d):
            self.app(d, {"libx": "path:../lib"})
        self.run_both(["install"], setup, subdir="app")
        # the second run reads the lock and the cached archive
        a, b = self.base / ("ref%d" % self.count) / "work", self.base / ("nat%d" % self.count) / "work"
        results = []
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(CLI)])):
            r = subprocess.run(command + ["install"], cwd=work / "app", capture_output=True, timeout=300, env={"PATH": "/usr/bin:/bin", "HOME": str(work)})
            results.append((r.returncode, r.stdout, r.stderr.decode().replace(str(work), "<D>"), snapshot(work)))
        self.assertEqual(results[0], results[1])

    def test_install_without_dependencies(self):
        self.run_both(["install"], self.app, subdir="app")

    def test_install_with_a_changed_manifest_asks_for_update(self):
        def setup(d):
            self.app(d, {"libx": "path:../lib"})
            write(d / "app" / "yumiscript.lock", '{"format":1,"manifest":"%s","packages":{}}\n' % ("0" * 64))
        self.run_both(["install"], setup, subdir="app")

    def test_installed_snapshot_modified(self):
        def setup(d):
            self.app(d, {"libx": "path:../lib"})
        self.run_both(["install"], setup, subdir="app")
        a, b = self.base / ("ref%d" % self.count) / "work", self.base / ("nat%d" % self.count) / "work"
        outs = []
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(CLI)])):
            snaps = list((work / "app" / ".yumiscript" / "packages").iterdir())
            (snaps[0] / "src" / "main.yus").write_text("tampered\n")
            r = subprocess.run(command + ["install"], cwd=work / "app", capture_output=True, timeout=300, env={"PATH": "/usr/bin:/bin", "HOME": str(work)})
            outs.append((r.returncode, r.stdout, r.stderr.decode().replace(str(work), "<D>").replace(snaps[0].name, "<S>")))
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(outs[0][0], 1)

    def test_source_files_and_case_collisions(self):
        def setup(d):
            self.app(d, {"libx": "path:../lib"})
            write(d / "lib" / "src" / "util" / "more.yus", "let a = 1\n")
            write(d / "lib" / "src" / "notes.txt", "ignored\n")
        self.run_both(["install"], setup, subdir="app")

    def test_invalid_source_name_and_missing_entry(self):
        def setup(d):
            self.app(d, {"libx": "path:../lib"})
            write(d / "lib" / "src" / "bad name.yus", "let a = 1\n")
        self.run_both(["install"], setup, subdir="app")
        def noentry(d):
            self.app(d, {"libx": "path:../lib"})
            (d / "lib" / "src" / "main.yus").unlink()
        self.run_both(["install"], noentry, subdir="app")

    def test_dependency_cycle_and_conflicts(self):
        def setup(d):
            make_package(d / "app", "app", "0.1.0", {"libx": "path:../lib"})
            make_package(d / "lib", "libx", "1.0.0", {"app": "path:../app"})
        self.run_both(["install"], setup, subdir="app")
        def conflict(d):
            make_package(d / "app", "app", "0.1.0", {"libx": "path:../lib", "liby": "path:../lib2"})
            make_package(d / "lib", "libx", "1.0.0")
            make_package(d / "other" / "lib", "libx", "1.0.0")
            make_package(d / "lib2", "liby", "0.3.1", {"libx": "path:../other/lib"})
        self.run_both(["install"], conflict, subdir="app")

    def test_publish_and_install_from_the_registry(self):
        def setup(d):
            make_package(d / "regx", "regx", "1.0.0")
            make_package(d / "app", "app", "0.1.0")
        self.run_both(["publish", "--registry", "../reg"], setup, subdir="regx")

    def test_publish_twice_and_with_path_dependencies(self):
        def setup(d):
            make_package(d / "regx", "regx", "1.0.0")
        a, b = self.twin()
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(CLI)])):
            make_package(work / "regx", "regx", "1.0.0")
        outs = []
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(CLI)])):
            step = []
            for args in (["publish", "--registry", "../reg"], ["publish", "--registry", "../reg"]):
                r = subprocess.run(command + args, cwd=work / "regx", capture_output=True, timeout=300, env={"PATH": "/usr/bin:/bin", "HOME": str(work)})
                step.append((r.returncode, r.stdout.decode().replace(str(work), "<D>"), r.stderr.decode().replace(str(work), "<D>")))
            outs.append((step, snapshot(work)))
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(outs[0][0][0][0], 0)
        self.assertEqual(outs[0][0][1][0], 1)
        def with_path(d):
            make_package(d / "lib", "libx", "1.0.0")
            make_package(d / "regz", "regz", "1.0.0", {"libx": "path:../lib"})
        self.run_both(["publish", "--registry", "../reg"], with_path, subdir="regz")

    def test_registry_dependencies(self):
        """resolution against a local registry: newest version that satisfies every constraint, transitive constraints, backtracking"""
        def setup(d):
            reg = d / "reg"
            for name, version, deps in (("regx", "1.0.0", {}), ("regx", "1.4.2", {}), ("regx", "2.0.0", {}), ("regx", "1.10.0", {}),
                                        ("regy", "0.2.0", {"regx": "^1.0.0"}), ("regy", "0.3.0", {"regx": "2.0.0"})):
                package = d / "build" / (name + version)
                make_package(package, name, version, deps)
                folder = reg / name
                folder.mkdir(parents=True, exist_ok=True)
                sys.path.insert(0, str(ROOT))
                try:
                    from yumiscript_core.ypm import project_archive, sha
                finally:
                    sys.path.pop(0)
                raw = project_archive(package)
                (folder / (version + ".ypkg")).write_bytes(raw)
            make_package(d / "app", "app", "0.1.0", {"regy": "^0.2.0", "regx": "*"})
        ref, _ = self.run_both(["install", "--registry", "../reg"], setup, subdir="app")
        self.assertEqual((ref[0], ref[1]), (0, "2 packages locked\n"))
        self.run_both(["update", "--registry", "../reg"], setup, subdir="app")
        def backtrack(d):
            setup(d)
            make_package(d / "app", "app", "0.1.0", {"regx": "^1.0.0", "regy": "*"})
        ref, _ = self.run_both(["install", "--registry", "../reg"], backtrack, subdir="app")
        self.assertEqual(ref[0], 0)
        self.assertIn("0.2.0", (self.base / ("ref%d" % self.count) / "work" / "app" / "yumiscript.lock").read_text())
        def impossible(d):
            setup(d)
            make_package(d / "app", "app", "0.1.0", {"regx": "^1.0.0", "regy": "0.3.0"})
        ref, _ = self.run_both(["install", "--registry", "../reg"], impossible, subdir="app")
        self.assertEqual(ref[0], 1)
        def pinned(d):
            setup(d)
            make_package(d / "app", "app", "0.1.0", {"regx": "1.4.2", "regy": "0.3.0"})
        self.run_both(["install", "--registry", "../reg"], pinned, subdir="app")
        def add_from_registry(d):
            setup(d)
            make_package(d / "app", "app", "0.1.0")
        self.run_both(["add", "regx", "^1.0.0", "--registry", "../reg"], add_from_registry, subdir="app")
        self.run_both(["add", "regx", "9.9.9", "--registry", "../reg"], add_from_registry, subdir="app")
        self.run_both(["add", "missing", "--registry", "../reg"], add_from_registry, subdir="app")

    def test_pending_transaction_is_recovered(self):
        def setup(d):
            self.app(d)
            sys.path.insert(0, str(ROOT))
            try:
                from yumiscript_core.ypm import packed, sha, parse_manifest
            finally:
                sys.path.pop(0)
            text = manifest("app", "0.1.0")
            info = parse_manifest(text.encode())
            lock = {"format": 1, "manifest": sha(packed(info)), "packages": {}}
            write(d / "app" / ".yumiscript" / "pending.json", packed({"manifest": text, "lock": lock}).decode())
        self.run_both(["clean"], setup, subdir="app")
        def broken(d):
            self.app(d)
            write(d / "app" / ".yumiscript" / "pending.json", '{"manifest": 3}')
        self.run_both(["clean"], broken, subdir="app")

    def test_remote_registry_is_refused_when_it_would_be_used(self):
        # round 10: an https registry is checked and, when the yhp-tls helper is missing (round 16: std.http looks for it), refused (3) only when a request would be made; without dependencies nothing is requested
        self.run_both(["install", "--registry", "https://example.invalid/x"], lambda d: make_package(d, "app", "0.1.0"))
        a, b = self.twin()
        make_package(b, "app", "0.1.0")
        before = snapshot(b, ignore=(".yumiscript", ".yumiscript/write.lock"))
        r = subprocess.run([str(CLI), "add", "greet", "--registry", "https://example.invalid/x"], cwd=b, capture_output=True, timeout=300, env={"PATH": "/usr/bin:/bin", "HOME": str(b)})
        err = r.stderr.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 3, err)
        self.assertIn("helper yhp-tls not found", err)
        self.assertEqual(r.stdout, b"")
        # like the reference after a failed resolution: the state directory exists, the manifest and the lock are as they were
        self.assertEqual(snapshot(b, ignore=(".yumiscript", ".yumiscript/write.lock")), before)


class WorkflowTests(Case):
    """init, add, run and test with only the YumiScript tools: the way a user of the examples uses them"""

    def test_project_workflow(self):
        work = self.base / "flow"
        work.mkdir()
        env = {"PATH": "/usr/bin:/bin", "HOME": str(work)}

        def yumiscript(args, cwd):
            r = subprocess.run([str(CLI), *args], cwd=cwd, capture_output=True, timeout=300, env=env)
            return r.returncode, r.stdout.decode(), r.stderr.decode()

        write(work / "lib" / "yumiscript.toml", manifest("libx", "1.0.0"))
        write(work / "lib" / "src" / "main.yus", "fn answer() { return 42 }\n")
        self.assertEqual(yumiscript(["init", "app"], work)[0], 0)
        app = work / "app"
        self.assertEqual(yumiscript(["test"], app)[1].splitlines()[-1], "1/1 passed")
        self.assertEqual(yumiscript(["run", "src/main.yus"], app)[1], "Hello, YumiScript!\n")
        self.assertEqual(yumiscript(["add", "libx", "--path", "../lib"], app), (0, "1 packages locked\n", ""))
        write(app / "src" / "main.yus", "import pkg.libx as l\nprint(l.answer())\n")
        self.assertEqual(yumiscript(["run", "src/main.yus"], app)[:2], (0, "42\n"))
        self.assertEqual(yumiscript(["install"], app)[:2], (0, "1 packages locked\n"))
        self.assertEqual(yumiscript(["fmt", "--check", "src/main.yus"], app)[0], 0)
        code, out, err = yumiscript(["build", "src/main.yus", "-o", "prog"], app)
        self.assertEqual(code, 3)
        self.assertIn("pkg_import", err)
        self.assertEqual(yumiscript(["remove", "libx"], app)[:2], (0, "0 packages locked\n"))


class LintTests(Case):
    """`yumiscript lint` (native, yumiscript-edit over selfhost/analyzer.yus) against `python3 yumiscript.py lint` / `check`"""

    SOURCES = {
        "clean.yus": "let a: int = 1\nfn f(x: int) -> int {\n    return x + a\n}\nprint(f(2))\n",
        "trailing.yus": "let a = 1   \nlet b = 2\t\n\n  \n",
        "duplicate.yus": "let a = 1\nlet a = 2\nfn f() { return 1 }\nfn f() { return 2 }\n",
        "immutable.yus": "let a = 1\na = 2\nvar b = 1\nb = 2\n",
        "types.yus": "let a: int = \"text\"\nlet b: str = 3\nfn f(x: int) -> str {\n    return x\n}\nfn g() -> int {\n    return null\n}\n",
        "calls.yus": "fn f(a, b) { return a + b }\nf(1)\nf(1, 2, 3)\nfn g(a: int) { return a }\ng(\"x\")\n",
        "syntax.yus": "let = 3\n",
        "unclosed.yus": "fn f() {\n",
        "imports.yus": "import \"lib.yus\" as lib\nimport \"missing.yus\" as gone\nlib.known()\nlib.unknown()\nlib.known(1)\n",
        "lib.yus": "fn known() { return 1 }\nfn _hidden() { return 2 }\n",
        "badimport.yus": "import \"../outside.yus\" as x\nimport \"lib.txt\" as y\nimport pkg.nothing as z\n",
        "lambda.yus": "let f = (a, b) => a + b\nf(1)\nlet g = (x: int) => x\ng(\"s\")\n",
    }

    def setup(self, d):
        for name, text in self.SOURCES.items():
            write(d / name, text)
        (d / "binary.yus").write_bytes(b"let a = 1\n\xff\xfe\n")

    def both(self, args, setup=None, edit=False):
        """CLI (lint) or yumiscript-edit (check) against the reference"""
        a, b = self.twin()
        for work in (a, b):
            (setup or self.setup)(work)
        results = []
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(TOOLS / "yumiscript-edit")] if edit else [str(CLI)])):
            r = subprocess.run(command + list(args), cwd=work, capture_output=True, timeout=300, env={"PATH": "/usr/bin:/bin", "HOME": str(work)})
            results.append((r.returncode, r.stdout.decode("utf-8", "replace").replace(str(work), "<D>"), r.stderr.decode("utf-8", "replace").replace(str(work), "<D>")))
        self.assertEqual(results[0], LintTests.without_the_checker(results[1]) if args[0] in ("lint", "check") else results[1])
        return results[0]

    @staticmethod
    def without_the_checker(result):
        """What the native tool says without the checker of YEP-0020, which the reference does not have: its own codes are left out, and where it words an E201 or E203 of both
        better, the reference's words stand (test_the_analyzer_word_for_word compares those words with nothing taken away)."""
        code, out, err = result
        kept = [line for line in out.split("\n") if not re.search(r": (E22\d|W40\d|W50\d) ", line)]
        for i, line in enumerate(kept):
            line = re.sub(r"(: E203 )(\w+) (?:needs|takes|has no argument) .*", r"\1arguments do not match \2 signature", line)
            kept[i] = re.sub(r"(: E201 )\w+: expected", r"\1expected", line)
        return (code if any(kept) or code != 1 or err or not out else 0), "\n".join(kept), err

    def test_the_analyzer_word_for_word(self):
        work = self.twin()[0]
        self.setup(work)
        for name in self.SOURCES:
            for option in ([], ["--lint"]):
                mine = subprocess.run([str(TOOLS / "yumic"), "check", *option, str(work / name)], capture_output=True, text=True, timeout=300)
                reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "lint" if option else "check", str(work / name)], capture_output=True, text=True, timeout=300)
                self.assertEqual((mine.returncode, mine.stdout), (reference.returncode, reference.stdout), (name, option))

    def test_each_source_lint_and_check(self):
        for name in list(self.SOURCES) + ["binary.yus"]:
            lint = self.both(["lint", name])
            self.both(["check", name], edit=True)
            if name == "clean.yus":
                self.assertEqual(lint, (0, "", ""))
            elif name not in ("lib.yus",):
                self.assertEqual(lint[0], 1, name)

    def test_codes_are_reported(self):
        seen = set()
        for name in self.SOURCES:
            seen.update(re.findall(r": ([EW]\d{3}) ", self.both(["lint", name])[1]))
        self.assertEqual(seen, {"E001", "E101", "E102", "E201", "E203", "E210", "E211", "W301"})

    def test_several_files_and_paths(self):
        self.both(["lint", "clean.yus", "trailing.yus", "missing.yus", ".", "./types.yus", "binary.yus"])
        self.both(["check", "./clean.yus", "duplicate.yus", "nothing"], edit=True)
        self.both(["lint", "sub/../clean.yus"])

    def test_usage(self):
        self.both(["lint"])
        self.both(["lint", "--bogus", "clean.yus"])
        self.both(["lint", "--help"], edit=True)
        self.both(["lint", "--check", "clean.yus"])

    def test_package_imports(self):
        def setup(d):
            self.setup(d)
            make_package(d / "pkgs" / "libx", "libx", "1.0.0")
            make_package(d / "app", "app", "0.1.0", {"libx": "path:../pkgs/libx"})
            write(d / "app" / "src" / "main.yus", "import pkg.libx as l\nl.libx_version()\nl.nothing()\nimport pkg.absent as z\n")
        self.both(["lint", "app/src/main.yus"], setup)
        # after install the packages are resolved
        a, b = self.twin()
        for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(CLI)])):
            setup(work)
            env = {"PATH": "/usr/bin:/bin", "HOME": str(work)}
            subprocess.run(command + ["install"], cwd=work / "app", capture_output=True, env=env, check=True)
        outs = [subprocess.run(command + ["lint", "src/main.yus"], cwd=work / "app", capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(work)})
                for work, command in ((a, [sys.executable, str(ROOT / "yumiscript.py")]), (b, [str(CLI)]))]
        self.assertEqual((outs[0].returncode, outs[0].stdout.replace(str(a), "<D>"), outs[0].stderr.replace(str(a), "<D>")),
                         self.without_the_checker((outs[1].returncode, outs[1].stdout.replace(str(b), "<D>"), outs[1].stderr.replace(str(b), "<D>"))))
        self.assertIn("unknown public module member: nothing", outs[0].stdout)

    def test_repository_sources(self):
        names = ["selfhost/analyzer.yus", "selfhost/cli/yumiscript.yus", "selfhost/ypm/sync.yus", "selfhost/lexer.yus", "tests/g2_programs/digest_probe.yus",
                 "ecosystem/http/http.yus", "examples/apps/notes_api/notes_api.yus"]
        for name in names:
            for command in ("lint", "check"):
                a = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), command, name], cwd=ROOT, capture_output=True, text=True)
                b = subprocess.run([str(TOOLS / "yumiscript-edit"), command, name], cwd=ROOT, capture_output=True, text=True)
                self.assertEqual((a.returncode, a.stdout, a.stderr), self.without_the_checker((b.returncode, b.stdout, b.stderr)), (command, name))


class DocTests(Case):
    """`yumiscript doc` (native, yumiscript-edit over the module-level bindings of selfhost/analyzer.yus) against `python3 yumiscript.py doc`"""

    SOURCES = dict(LintTests.SOURCES)
    SOURCES.update({
        "api.yus": "// plain comment\n/// Adds numbers.\n## second line\nfn add(a: int, b: int = 2) -> int {\n    return a + b\n}\nimport std.json as json\nimport \"lib.yus\" as lib\n"
                    "##tight\nlet LIMIT: int = 3\nvar counter = 0\nlet _hidden = 1\n/// unit\nfn run(items: list[int], m: map[str, int | null]) { return items }\n"
                    "fn bare(x, y: str) { return x }\nlet t: int | str = 1\n   ///   indented spaced note\nfn f2() { }\n\n/// detached by a blank line\n\nlet last = 1\n",
        "unicode.yus": "/// caf\u00e9 \u0436\u0436\nfn caf\u00e9() { }\n\u00a0/// no-break space indent\nlet x = 1\n",
        "crlf.yus": "/// first\r\n## second\r\nfn a() { }\r\n///\r\nlet b: str = \"x\"\r\n",
        "separators.yus": "/// one\x0b/// two\x0clet a = 1\n/// note\u2028let b = 2\n",
        "empty.yus": "",
        "comments_only.yus": "/// nothing here\n",
        "records.yus": "record Point { x: int, y: int }\nenum Color { Red, Green }\nlet p = 1\n/// after\nfn show(p: Point) -> str { return \"\" }\n",
    })
    setup = LintTests.setup
    both = LintTests.both

    def test_each_source(self):
        for name in list(self.SOURCES) + ["binary.yus"]:
            result = self.both(["doc", name])
            if name in ("api.yus", "crlf.yus", "empty.yus"):
                self.assertEqual(result[0], 0, name)
                self.assertTrue(result[1].startswith("# " + name), name)

    def test_notes_are_attached(self):
        out = self.both(["doc", "api.yus"])[1]
        self.assertIn("## `fn add(a: int, b: int) -> int`\n\nAdds numbers.\nsecond line\n", out)
        self.assertIn("## `fn run(items: list[int], m: map[str, int | null])`", out)
        self.assertNotIn("_hidden", out)
        self.assertNotIn("detached", out)

    def test_several_files_paths_and_usage(self):
        self.both(["doc", "api.yus", "types.yus", "missing.yus", ".", "./lib.yus", "binary.yus", "sub/../clean.yus"])
        self.both(["doc"])
        self.both(["doc", "--help"], edit=True)
        self.both(["doc", "--bogus", "api.yus"])

    def test_repository_sources(self):
        for name in ("selfhost/analyzer.yus", "selfhost/cli/edit.yus", "selfhost/ypm/sync.yus", "ecosystem/http/http.yus", "stdlib/README.md"):
            if not (ROOT / name).exists() or not name.endswith(".yus"):
                continue
            a = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "doc", name], cwd=ROOT, capture_output=True, text=True)
            b = subprocess.run([str(TOOLS / "yumiscript-edit"), "doc", name], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr), name)


class LspTests(Case):
    """`yumiscript lsp` (yumiscript-edit: the loop of editors/lsp/yumiscript_lsp.yus over lsp_core.yus) in a real framed session, against the reference
    interpreter running editors/lsp/yumiscript_lsp.yus and against the Python CLI's own server"""

    @staticmethod
    def framed(messages):
        data = b""
        for m in messages:
            body = (m if isinstance(m, str) else json.dumps(m, ensure_ascii=False)).encode("utf-8")
            data += b"Content-Length: %d\r\n\r\n" % len(body) + body
        return data

    def session(self, command, data, cwd):
        r = subprocess.run(command, input=data, capture_output=True, timeout=300, cwd=cwd, env={"PATH": "/usr/bin:/bin", "HOME": str(cwd)})
        return r.returncode, r.stdout, r.stderr

    def compare(self, messages, raw=None, same_stderr=True):
        a, b = self.twin()
        data = raw if raw is not None else self.framed(messages)
        native = self.session([str(CLI), "lsp"], data, b)
        edit = self.session([str(TOOLS / "yumiscript-edit"), "lsp", "ignored", "args"], data, b)
        reference = self.session([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "editors" / "lsp" / "yumiscript_lsp.yus")], data, a)
        if same_stderr:
            self.assertEqual(native, reference)
            self.assertEqual(edit, reference)
        else:
            # an uncaught error: both name the call site (FILE:LINE:COL) of the failing library call, the reference in editors/lsp/yumiscript_lsp.yus (absolute
            # path, plus the source line), the native tools in their own port selfhost/cli/edit.yus (a toolchain build: the path relative, no build directory)
            self.assertEqual((native[0], native[1]), (reference[0], reference[1]))
            self.assertEqual((edit[0], edit[1]), (reference[0], reference[1]))
            self.assertEqual(edit[2], native[2])
            got = re.fullmatch(r"YumiScript error: (edit\.yus):(\d+):(\d+): (.*)\n", native[2].decode())
            self.assertIsNotNone(got, native[2])
            ref = re.match(r"YumiScript error: (\S+):(\d+):(\d+): (.*)\n", reference[2].decode())
            self.assertIsNotNone(ref, reference[2])
            self.assertEqual(ref.group(1), str(ROOT / "editors" / "lsp" / "yumiscript_lsp.yus"))
            self.assertEqual(got.group(4), ref.group(4))
        return native

    def test_a_full_session(self):
        uri = "file:///tmp/s.yus"
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, {"jsonrpc": "2.0", "method": "initialized", "params": {}},
                    {"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {"uri": uri, "languageId": "yumiscript", "version": 1, "text": "let x = \"\u00e9\"\nlet x = 2\n"}}},
                    {"jsonrpc": "2.0", "method": "textDocument/didChange", "params": {"textDocument": {"uri": uri, "version": 2}, "contentChanges": [{"text": "let y = 1   \n"}]}},
                    {"jsonrpc": "2.0", "method": "textDocument/didClose", "params": {"textDocument": {"uri": uri}}},
                    {"jsonrpc": "2.0", "id": 2, "method": "shutdown"}, {"jsonrpc": "2.0", "method": "exit", "params": {}}]
        code, out, err = self.compare(messages)
        self.assertEqual((code, err), (0, b""))
        answers = []
        rest = out
        while rest:
            head, _, rest = rest.partition(b"\r\n\r\n")
            n = int(re.search(rb"Content-Length: (\d+)", head).group(1))
            answers.append(json.loads(rest[:n].decode("utf-8")))
            rest = rest[n:]
        self.assertEqual([m.get("id", m.get("method")) for m in answers], [1, "textDocument/publishDiagnostics", "textDocument/publishDiagnostics", "textDocument/publishDiagnostics", 2])
        self.assertEqual(answers[1]["params"]["diagnostics"][0]["range"]["start"], {"line": 1, "character": 4})
        self.assertEqual([d["code"] for d in answers[2]["params"]["diagnostics"]], ["W301"])
        self.assertEqual(answers[3]["params"]["diagnostics"], [])

    def test_protocol_errors_and_exit_codes(self):
        bad = [{"jsonrpc": "2.0", "id": 1, "method": "no/such"}, "{not json", "[1, 2]", '{"id": 9}']
        self.assertEqual(self.compare(bad)[0], 1)
        self.assertEqual(self.compare(bad + [{"jsonrpc": "2.0", "id": 2, "method": "shutdown"}])[0], 0)
        self.assertEqual(self.compare([{"jsonrpc": "2.0", "method": "exit", "params": {}}])[0], 1)
        self.assertEqual(self.compare([])[0], 1)

    def test_framing_edge_cases(self):
        body = b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'
        # lower-case header name, an extra header, a body in two writes' worth of bytes, a header without a length, a truncated body
        data = b"content-length: %d\r\nContent-Type: x\r\n\r\n" % len(body) + body
        self.compare(None, raw=data)
        self.compare(None, raw=b"X-Other: 1\r\n\r\n" + data)
        code, out, err = self.compare(None, raw=b"Content-Length: 500\r\n\r\n" + body, same_stderr=False)
        self.assertEqual((code, out), (1, b""))
        self.assertRegex(err, rb"^YumiScript error: edit\.yus:\d+:\d+: std\.io\.read_exact: unexpected end of stream after 58 of 500 bytes\n$")
        self.compare(None, raw=b"Content-Length: abc\r\n\r\n" + data)

    def test_large_message(self):
        text = "let a = 1\n" * 7000
        messages = [{"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {"uri": "file:///tmp/big.yus", "languageId": "yumiscript", "version": 1, "text": text}}},
                    {"jsonrpc": "2.0", "id": 3, "method": "shutdown"}]
        code, out, err = self.compare(messages)
        self.assertEqual(code, 0)
        self.assertIn(b"publishDiagnostics", out)


GOOD = 'fn f(a) {\n    return [1,\n        2]\n}\n'
UGLY = 'fn f(a) {\n  return [1,\n 2]\n}\n\n\nlet x = {\n"a": 1,\n  "b": [\n2],\n}\n'


class FmtTests(Case):
    def test_a_line_of_fifty_thousand_terms_is_formatted_in_linear_time(self):
        """KL-28: `xs = xs + [x]` per line made fmt quadratic (50,000 terms took 58 s); the reference needs about a second"""
        line = "let x = " + " + ".join(["1"] * 50000) + "\n"
        ragged = "fn f() {\n  return [\n" + "1, " * 3000 + "2]\n    }\n" + line
        a, b = self.twin()
        for work in (a, b):
            write(work / "long.yus", ragged)
        start = time.monotonic()
        native = subprocess.run([str(CLI), "fmt", "long.yus"], cwd=b, capture_output=True, timeout=120)
        elapsed = time.monotonic() - start
        reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "fmt", "long.yus"], cwd=a, capture_output=True, timeout=300)
        self.assertEqual((native.returncode, native.stdout), (reference.returncode, reference.stdout))
        self.assertEqual((b / "long.yus").read_bytes(), (a / "long.yus").read_bytes())
        self.assertNotEqual((b / "long.yus").read_text(), ragged)
        self.assertLess(elapsed, 10.0, elapsed)

    def test_formatted_file_is_unchanged(self):
        self.run_both(["fmt", "a.yus"], lambda d: write(d / "a.yus", GOOD))
        self.run_both(["fmt", "--check", "a.yus"], lambda d: write(d / "a.yus", GOOD))

    def test_unformatted_file_is_rewritten(self):
        self.run_both(["fmt", "a.yus"], lambda d: write(d / "a.yus", UGLY))

    def test_check_reports_and_keeps_the_file(self):
        self.run_both(["fmt", "--check", "a.yus"], lambda d: write(d / "a.yus", UGLY))
        self.run_both(["fmt", "a.yus", "--check"], lambda d: write(d / "a.yus", UGLY))

    def test_several_files(self):
        def setup(d):
            write(d / "a.yus", UGLY)
            write(d / "b.yus", GOOD)
            write(d / "c.yus", "let = 3\n")
        self.run_both(["fmt", "a.yus", "b.yus", "c.yus", "missing.yus", "."], setup)
        self.run_both(["fmt", "--check", "a.yus", "b.yus", "c.yus"], setup)

    def test_syntax_errors(self):
        for source in ("let = 3\n", "fn (\n", "x = \"abc\n", "fn f() {\n", "let x = (1 + \n"):
            self.run_both(["fmt", "a.yus"], lambda d, s=source: write(d / "a.yus", s))

    def test_blank_lines_and_trailing_space(self):
        self.run_both(["fmt", "a.yus"], lambda d: write(d / "a.yus", "\n\nlet a = 1   \n\n\t\nlet b = 2\n\n\n"))
        self.run_both(["fmt", "a.yus"], lambda d: write(d / "a.yus", "   \n"))
        self.run_both(["fmt", "a.yus"], lambda d: write(d / "a.yus", ""))
        self.run_both(["fmt", "a.yus"], lambda d: write(d / "a.yus", "let a = 1"))

    def test_strings_and_comments_across_lines(self):
        source = 'let s = """\n   keep\n  me\n"""\n// comment\nfn f() {\n// c\n  let t = "}"\n}\n'
        self.run_both(["fmt", "a.yus"], lambda d: write(d / "a.yus", source))

    def test_crlf(self):
        def setup(d):
            (d / "a.yus").write_bytes(b"fn f() {\r\n  return 1\r\n}\r\n")
        self.run_both(["fmt", "a.yus"], setup)

    def test_missing_file_and_directory(self):
        self.run_both(["fmt", "nothing.yus"])
        self.run_both(["fmt", "."])

    def test_usage(self):
        self.run_both(["fmt"])
        self.run_both(["fmt", "--bogus", "a.yus"])
        self.run_both(["fmt", "--help"], tool="yumiscript-edit")

    def test_repository_sources(self):
        """the compiler and runtime sources of this tree: same decisions and same bytes"""
        names = ["selfhost/lexer.yus", "selfhost/cli/yumiscript.yus", "selfhost/ypm/package.yus", "selfhost/vm/loader.yus",
                 "selfhost/std/string.yus", "selfhost/native/rt/poll.yus", "tests/g2_programs/poll_probe.yus"]
        for name in names:
            source = (ROOT / name).read_text()
            for mode in (["--check"], []):
                self.run_both(["fmt", *mode, "a.yus"], lambda d, s=source: write(d / "a.yus", s))


PASSING = 'import std.testing as test\ntest.equal(2 + 2, 4)\nprint("ran pass")\n'
FAILING = 'import std.testing as test\nprint("before")\ntest.equal(1, 2)\n'


class TestCommandTests(Case):
    def lines(self, args, setup, subdir=""):
        ref, nat = self.run_both(args, setup, subdir=subdir, stderr=False)
        keep = lambda text: [l.split(" ")[0:2] for l in text.splitlines() if l.startswith(("FAIL", "YumiScript error"))]
        self.assertEqual([x for x in keep(ref[2]) if x[0] == "FAIL"], [x for x in keep(nat[2]) if x[0] == "FAIL"])
        return ref, nat

    def test_project_tests(self):
        def setup(d):
            write(d / "yumiscript.toml", "[package]\nentry = \"src/main.yus\"\nname = \"p\"\nversion = \"0.1.0\"\n\n[dependencies]\n")
            write(d / "tests" / "test_a.yus", PASSING)
            write(d / "tests" / "test_b.yus", PASSING)
            write(d / "tests" / "sub" / "test_c.yus", PASSING)
            write(d / "tests" / "helper.yus", "print(1)\n")
        ref, _ = self.lines(["test"], setup)
        self.assertEqual(ref[0], 0)
        self.assertIn("3/3 passed", ref[1])

    def test_failure_sets_the_status(self):
        def setup(d):
            write(d / "tests" / "test_a.yus", PASSING)
            write(d / "tests" / "test_b.yus", FAILING)
        ref, _ = self.lines(["test", "tests"], setup)
        self.assertEqual(ref[0], 1)
        self.assertIn("1/2 passed", ref[1])

    def test_single_file(self):
        self.lines(["test", "t.yus"], lambda d: write(d / "t.yus", PASSING))
        self.lines(["test", "./t.yus"], lambda d: write(d / "t.yus", FAILING))

    def test_order_of_files(self):
        def setup(d):
            for name in ("tests/test_z.yus", "tests/test_a.yus", "tests/a-b/test_x.yus", "tests/a/test_y.yus", "tests/test_m/test_n.yus"):
                write(d / name, PASSING)
        self.lines(["test", "tests"], setup)
        self.lines(["test", "./tests/"], setup)

    def test_compile_error_is_a_failure(self):
        def setup(d):
            write(d / "tests" / "test_a.yus", "let = 3\n")
            write(d / "tests" / "test_b.yus", PASSING)
        ref, _ = self.lines(["test", "tests"], setup)
        self.assertEqual(ref[0], 1)

    def test_no_tests(self):
        self.run_both(["test"], stderr=False)
        self.run_both(["test", "nothing"], stderr=False)
        self.run_both(["test", "tests"], lambda d: (d / "tests").mkdir(), stderr=False)

    def test_usage(self):
        self.run_both(["test", "a", "b"], stderr=False)


if __name__ == "__main__":
    unittest.main()

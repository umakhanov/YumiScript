"""`yumiscript deploy`, `rollback` and `run --release` written in YumiScript (selfhost/ypm/releases.yus, reached through the `yumiscript` command line) against
yumiscript_core/releases.py (the oracle).  Every case builds two identical worlds (`ref/work`, `nat/work`: the project `app`, an optional dependency `lib`, an
empty `out` for the deployment), runs the same sequence of commands in each (Python CLI in one, the YumiScript tools in the other) and compares, step by step,
the exit status, standard output and standard error (the world's path masked) and, at the end, every file below `work` (names and bytes): releases,
selection.json, the installed packages inside a release, write.lock.

Not compared, documented in docs/stages/g.md: a selection.json that is not valid JSON (the reference prints the JSON decoder's text, the YumiScript tool ends
with status 3 and says so), and the write lock being held with flock (it is created and left in place by both).

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_releases_native
      (G2_TOOLS=DIRECTORY uses tools that are already built there: yumiscript, yumic, yumiscript-vm, yumiscript-ypm)
"""
import re
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_ypm_commands import snapshot, build, write

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
_tmp = None
TOOLS = None
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}


def setUpModule():
    global _tmp, TOOLS
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-rel-")
    if os.environ.get("G2_TOOLS"):
        TOOLS = Path(os.environ["G2_TOOLS"])
        return
    TOOLS = Path(_tmp.name) / "tools"
    TOOLS.mkdir()
    stage = Path(_tmp.name) / "stage"
    build(SEED, ROOT / "selfhost" / "yumic.yus", stage)
    build(stage, ROOT / "selfhost" / "yumic.yus", TOOLS / "yumic")
    build(stage, ROOT / "selfhost" / "vm" / "yumiscript_vm.yus", TOOLS / "yumiscript-vm")
    build(stage, ROOT / "selfhost" / "ypm" / "main.yus", TOOLS / "yumiscript-ypm")
    build(stage, ROOT / "selfhost" / "cli" / "yumiscript.yus", TOOLS / "yumiscript")


def tearDownModule():
    _tmp.cleanup()


def package(d, name, files, deps=None):
    body = '[package]\nentry = "src/main.yus"\nname = "%s"\nversion = "0.1.0"\n\n[dependencies]\n' % name
    for k, v in (deps or {}).items():
        body += '%s = "%s"\n' % (k, v)
    write(d / "yumiscript.toml", body)
    for rel, text in files.items():
        write(d / rel, text)


def reference(*args, cwd, env=None):
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *args], cwd=cwd, capture_output=True, timeout=300, env=dict(ENV, **(env or {})))


class World:
    def __init__(self, case, kind, n):
        self.kind = kind
        self.work = case.base / ("%s%d" % (kind, n)) / "work"
        self.work.mkdir(parents=True)
        self.cmd = [sys.executable, str(ROOT / "yumiscript.py")] if kind == "ref" else [str(TOOLS / "yumiscript")]

    def run(self, args, cwd="app", stdin=None):
        r = subprocess.run(self.cmd + list(args), cwd=self.work / cwd, capture_output=True, timeout=300, env=dict(ENV, HOME=str(self.work)))
        mask = lambda b: b.decode("utf-8", "replace").replace(str(self.work), "<D>")
        return r.returncode, mask(r.stdout), mask(r.stderr)


class Case(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="case-", dir=_tmp.name))
        self.count = 0

    def both(self, setup, steps, check_files=True):
        """setup(work) prepares a world; steps: [("run", args) | ("do", callable(work)) ...]; returns the list of (status, stdout, stderr) of the native world"""
        self.count += 1
        worlds = [World(self, "ref", self.count), World(self, "nat", self.count)]
        results = []
        for w in worlds:
            setup(w.work)
            out = []
            for step in steps:
                if callable(step):
                    step(w.work)
                else:
                    args, cwd = (step, "app") if isinstance(step, list) else step
                    out.append(w.run(args, cwd))
            results.append(out)
        for i, (ref, nat) in enumerate(zip(*results)):
            self.assertEqual(ref[0], nat[0], "step %d %s: status\nref: %s\nnat: %s" % (i, steps[i] if not callable(steps[i]) else "", ref, nat))
            self.assertEqual(ref[1], nat[1], "step %d: stdout" % i)
            # how `yumiscript run` is written is told in the words of help.yus (tests/test_cli_help.py)
            said = [re.sub(r"(?s)\Ausage: yumiscript run.*?\n(?=yumiscript run: error: )", "", x[2]) for x in (ref, nat)]
            self.assertEqual(said[0], said[1], "step %d: stderr" % i)
        if check_files:
            self.assertEqual(snapshot(worlds[0].work), snapshot(worlds[1].work), "files written")
        return results[1]


def simple(work, text='print("one")\n'):
    package(work / "app", "app", {"src/main.yus": text, "src/util.yus": "fn twice(x) { return x * 2 }\n"})


def edit(path, text):
    return lambda work: write(work / path, text)


def current(work):
    return json.loads((work / "out" / "selection.json").read_text())


DEPLOY = ["deploy", "--to", "../out"]
ROLLBACK = ["rollback", "--to", "../out"]
RUN = ["run", "--release", "../out"]


class Basics(Case):
    def test_deploy_twice_edit_rollback_cycle(self):
        out = self.both(simple, [DEPLOY, DEPLOY, edit("app/src/main.yus", 'print("two")\n'), DEPLOY, RUN, ROLLBACK, RUN, ROLLBACK, RUN, ROLLBACK, DEPLOY, RUN])
        self.assertEqual(out[0][0], 0)
        self.assertEqual(out[0][1], out[1][1])
        self.assertIn("Selected ", out[0][1])
        self.assertEqual(out[3][1], "two\n")
        self.assertEqual(out[5][1], "one\n")
        self.assertEqual(out[7][1], "two\n")

    def test_nothing_deployed(self):
        out = self.both(simple, [ROLLBACK, RUN, ["rollback", "--to", "../nowhere"], ["run", "--release", "../nowhere"]])
        self.assertEqual([r[0] for r in out], [1, 1, 1, 1])

    def test_one_release_has_no_previous(self):
        out = self.both(simple, [DEPLOY, ROLLBACK, RUN])
        self.assertEqual(out[1][0], 1)
        self.assertIn("no previous release", out[1][2])

    def test_deployment_relative_and_nested_directories(self):
        self.both(simple, [["deploy", "--to", "../a/b/c"], ["deploy", "--to", "../a/b/./c/../c"], ["run", "--release", "../a/b/c"]])

    def test_deployment_directory_through_a_link(self):
        def setup(work):
            simple(work)
            (work / "real").mkdir()
            os.symlink("real", work / "link")
        self.both(setup, [["deploy", "--to", "../link/out"], ["run", "--release", "../link/out"], ["rollback", "--to", "../link/out"]])

    def test_deployment_directory_is_a_file(self):
        def setup(work):
            simple(work)
            write(work / "out", "x")
        self.both(setup, [DEPLOY])

    def test_project_and_directory_must_be_separate(self):
        self.both(simple, [["deploy", "--to", "."], ["deploy", "--to", "out"], ["deploy", "--to", ".."], ["deploy", "--to", "../app/src"], ["deploy", "--to", "/"]])

    def test_not_in_a_project(self):
        def setup(work):
            (work / "app").mkdir()
        self.both(setup, [DEPLOY, ROLLBACK, RUN])

    def test_deploy_from_a_subdirectory(self):
        self.both(simple, [(DEPLOY, "app/src"), (RUN, "app/src")])

    def test_run_release_and_a_file(self):
        self.both(simple, [DEPLOY, ["run", "--release", "../out", "src/main.yus"]])

    def test_release_arguments_are_passed(self):
        text = 'import std.cli as cli\nprint(cli.args())\n'
        out = self.both(lambda w: simple(w, text), [DEPLOY, RUN + ["--", "a", "b"]])
        self.assertIn("a", out[1][1])

    def test_only_source_files_and_nested_directories(self):
        def setup(work):
            simple(work)
            write(work / "app/src/pkg/deep/mod.yus", "let v = 1\n")
            write(work / "app/src/old.yumiscript", "let w = 2\n")
            write(work / "app/src/readme.txt", "ignored")
            write(work / "app/tests/test_x.yus", "print(0)\n")
        self.both(setup, [DEPLOY, RUN])


class Mixed(Case):
    def test_each_implementation_accepts_what_the_other_wrote(self):
        self.count += 1
        w = World(self, "nat", self.count)
        simple(w.work)
        native = lambda *a: w.run(list(a))
        python = lambda *a: reference(*a, cwd=w.work / "app")
        self.assertEqual(native(*DEPLOY)[0], 0)
        write(w.work / "app/src/main.yus", 'print("two")\n')
        self.assertEqual(python(*DEPLOY).returncode, 0)
        r = python(*RUN)
        self.assertEqual((r.returncode, r.stdout), (0, b"two\n"))
        self.assertEqual(native(*ROLLBACK)[0], 0)
        r = python(*RUN)
        self.assertEqual((r.returncode, r.stdout), (0, b"one\n"))
        self.assertEqual(python(*ROLLBACK).returncode, 0)
        self.assertEqual(native(*RUN)[1], "two\n")


class Syntax(Case):
    BAD = {
        "bad expression": "let x = )\n",
        "tab": "\tlet x = )\n",
        "tabs in the middle": "let\tx\t=\t)\n",
        "unterminated block": "if true {\n  print(1)\n",
        "stray brace": "}\n",
        "bracket hint": "let a = [1, 2\nprint(a)\n",
        "paren hint": "print(1\n",
        "brace hint": "let m = {'a': 1\n",
        "cyrillic": "let привет = )\n",
        "wide line": "let long = " + "1 + " * 80 + ")\n",
        "very wide": "x" * 300 + " )\n",
        "no newline": "let x =",
        "crlf": "let a = 1\r\nlet b = )\r\n",
        "lone cr": "let a = 1\rlet b = )\r",
        "nonprintable": "let x = \u200b)\n",
        "bell": "let x = \x07 )\n",
        "unknown type": "let x: foo = 1\n",
        "return outside": "return 1\n",
        "duplicate parameter": "fn f(a, a) { }\n",
        "string": "let s = 'abc\n",
        "comment only line": "// fine\nlet x = )\n",
        "dollar": "let x = $\n",
    }

    def test_every_error_is_the_same_text_and_leaves_nothing_behind(self):
        for name, text in self.BAD.items():
            with self.subTest(name):
                out = self.both(lambda w, t=text: simple(w, t), [DEPLOY, RUN])
                self.assertEqual(out[0][0], 1, out[0])
                self.assertEqual(out[0][1], "")

    def test_the_first_bad_file_in_archive_order(self):
        def setup(work):
            simple(work)
            write(work / "app/src/zeta.yus", "let a = )\n")
            write(work / "app/src/alpha/b.yus", "let b = ]\n")
        out = self.both(setup, [DEPLOY])
        self.assertIn("alpha/b.yus", out[0][2])

    def test_a_valid_project_with_every_construct(self):
        text = "class A(x: int) { fn m() -> int { return x } }\nenum C { R, G }\nlet f = fn(a, b = 1) => a + b\nmatch 1 { case 1 { print(f(2)) } else { } }\ntry { throw 1 } catch e { print(e) }\n"
        self.both(lambda w: simple(w, text), [DEPLOY, RUN])

    def test_a_file_the_lexer_reads_differently_is_refused_with_a_reason(self):
        self.count += 1
        w = World(self, "nat", self.count)
        simple(w.work, 'print("\\N{BULLET}")\n')
        code, out, err = w.run(DEPLOY)
        self.assertEqual(code, 3, err)
        self.assertIn("not available", err)
        self.assertFalse((w.work / "out").exists())


class Tampering(Case):
    def deployed(self, work):
        simple(work)

    def selection(self, text):
        return lambda work: (work / "out" / "selection.json").write_text(text)

    def test_selection_shapes(self):
        good = "a" * 64
        for text in ('[]', '{}', '{"current": null, "previous": null}', '{"current": "%s"}' % good, '{"current": "%s", "previous": null, "x": 1}' % good,
                     '{"current": "%s", "previous": 5}' % good, '{"current": "ABCDEF", "previous": null}', '{"current": "%s", "previous": null}' % good,
                     '{"current": "%s", "previous": "%s"}' % (good, "b" * 64), '{"current": "%s", "previous": "%s"}' % (good, "G" * 64), '"text"', '5', 'null',
                     '{"current": "%s", "previous": "%s"}' % (good, good[:63]), '{"current": "%s\\n", "previous": null}' % good):
            with self.subTest(text):
                self.both(self.deployed, [DEPLOY, self.selection(text), DEPLOY, ROLLBACK, RUN])

    def test_selection_too_large_and_not_a_file(self):
        self.both(self.deployed, [DEPLOY, self.selection(" " * 5000 + "{}"), ROLLBACK, RUN])

        def as_directory(work):
            (work / "out" / "selection.json").unlink()
            (work / "out" / "selection.json").mkdir()
        self.both(self.deployed, [DEPLOY, as_directory, ROLLBACK, RUN, DEPLOY])

        def as_link(work):
            (work / "out" / "selection.json").rename(work / "out" / "real.json")
            os.symlink("real.json", work / "out" / "selection.json")
        self.both(self.deployed, [DEPLOY, as_link, ROLLBACK, RUN, DEPLOY])

    def test_invalid_json_selection_is_refused_with_a_reason(self):
        self.count += 1
        w = World(self, "nat", self.count)
        simple(w.work)
        self.assertEqual(w.run(DEPLOY)[0], 0)
        (w.work / "out" / "selection.json").write_text("{")
        for args in (DEPLOY, ROLLBACK, RUN):
            code, out, err = w.run(args)
            self.assertEqual(code, 3, err)
            self.assertIn("selection.json", err)

    def test_the_snapshot_is_verified(self):
        def release(work):
            return next((work / "out" / "releases").iterdir())
        cases = {
            "file changed": lambda w: (release(w) / "src" / "main.yus").write_text('print("evil")\n'),
            "file added": lambda w: write(release(w) / "src" / "extra.yus", "let x = 1\n"),
            "file removed": lambda w: (release(w) / "src" / "util.yus").unlink(),
            "manifest changed": lambda w: (release(w) / "yumiscript.toml").write_text("[package]\nentry = \"src/main.yus\"\nname = \"other\"\nversion = \"0.1.0\"\n"),
            "manifest removed": lambda w: (release(w) / "yumiscript.toml").unlink(),
            "release is a file": lambda w: (shutil.rmtree(release(w)), (w / "out" / "releases" / "x").write_text("x"), None)[-1],
            "release removed": lambda w: shutil.rmtree(release(w)),
            "src is a link": lambda w: (shutil.move(str(release(w) / "src"), str(w / "elsewhere")), os.symlink(str(w / "elsewhere"), release(w) / "src")),
            "releases is a link": lambda w: (shutil.move(str(w / "out" / "releases"), str(w / "elsewhere")), os.symlink(str(w / "elsewhere"), w / "out" / "releases")),
            "other files ignored": lambda w: write(release(w) / "notes.txt", "hello"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                out = self.both(self.deployed, [DEPLOY, change, RUN, DEPLOY, edit("app/src/main.yus", 'print("two")\n'), DEPLOY, ROLLBACK, RUN])
                if name not in ("other files ignored",):
                    self.assertEqual(out[1][0], 1, out[1])

    def test_previous_release_is_verified_before_a_rollback(self):
        def spoil(work):
            first = sorted((work / "out" / "releases").iterdir())
            for item in first:
                (item / "src" / "main.yus").write_text('print("evil")\n')
        self.both(self.deployed, [DEPLOY, edit("app/src/main.yus", 'print("two")\n'), DEPLOY, spoil, ROLLBACK, RUN])

    def test_a_released_snapshot_deploys_again_when_it_is_intact(self):
        self.both(self.deployed, [DEPLOY, edit("app/src/main.yus", 'print("two")\n'), DEPLOY, edit("app/src/main.yus", 'print("one")\n'), DEPLOY, RUN, ROLLBACK, RUN])

    def test_write_lock_is_a_link(self):
        def link(work):
            (work / "out" / "write.lock").unlink()
            os.symlink("x", work / "out" / "write.lock")
        self.both(self.deployed, [DEPLOY, link, DEPLOY, ROLLBACK])


def with_dependency(work, deps=True):
    package(work / "lib", "libx", {"src/main.yus": "fn hello() { return 'lib' }\n"})
    package(work / "app", "app", {"src/main.yus": "import pkg.libx as l\nprint(l.hello())\n"})
    if deps:
        for args in (["add", "libx", "--path", "../lib"], ["install"]):
            r = reference(*args, cwd=work / "app")
            assert r.returncode == 0, r.stderr


class Dependencies(Case):
    def test_deploy_with_a_path_dependency(self):
        out = self.both(with_dependency, [DEPLOY, RUN, edit("app/src/main.yus", "import pkg.libx as l\nprint(l.hello() + '!')\n"), DEPLOY, RUN, ROLLBACK, RUN])
        self.assertEqual(out[1][1], "lib\n")
        self.assertEqual(out[3][1], "lib!\n")

    def test_digest_includes_the_lock(self):
        self.both(with_dependency, [DEPLOY, DEPLOY])

    def test_not_installed(self):
        def setup(work):
            with_dependency(work)
            shutil.rmtree(work / "app" / ".yumiscript")
        self.both(setup, [DEPLOY])

        def no_cache(work):
            with_dependency(work)
            shutil.rmtree(work / "app" / ".yumiscript" / "cache")
        self.both(no_cache, [DEPLOY])

        def empty_cache(work):
            with_dependency(work)
            for f in (work / "app" / ".yumiscript" / "cache").iterdir():
                f.unlink()
        self.both(empty_cache, [DEPLOY])

    def test_no_lock_and_changed_manifest(self):
        def no_lock(work):
            with_dependency(work)
            (work / "app" / "yumiscript.lock").unlink()
        self.both(no_lock, [DEPLOY])

        def changed(work):
            with_dependency(work)
            package(work / "lib2", "liby", {"src/main.yus": "let y = 1\n"})
            text = (work / "app" / "yumiscript.toml").read_text() + 'liby = "path:../lib2"\n'
            (work / "app" / "yumiscript.toml").write_text(text)
        self.both(changed, [DEPLOY])

    def test_installed_package_inside_a_release_is_verified(self):
        def package_dir(work):
            return next((next((work / "out" / "releases").iterdir()) / ".yumiscript" / "packages").iterdir())
        cases = {
            "changed": lambda w: (package_dir(w) / "src" / "main.yus").write_text("fn hello() { return 'evil' }\n"),
            "added": lambda w: write(package_dir(w) / "src" / "more.yus", "let z = 1\n"),
            "removed": lambda w: (package_dir(w) / "src" / "main.yus").unlink(),
            "directory link": lambda w: (shutil.move(str(package_dir(w) / "src"), str(w / "elsewhere")), os.symlink(str(w / "elsewhere"), package_dir(w) / "src")),
            "store is a link": lambda w: (shutil.move(str(package_dir(w).parent), str(w / "elsewhere")), os.symlink(str(w / "elsewhere"), next((w / "out" / "releases").iterdir()) / ".yumiscript" / "packages")),
            "lock removed": lambda w: (next((w / "out" / "releases").iterdir()) / "yumiscript.lock").unlink(),
            "cache entry removed": lambda w: [f.unlink() for f in (next((w / "out" / "releases").iterdir()) / ".yumiscript" / "cache").iterdir()],
        }
        for name, change in cases.items():
            with self.subTest(name):
                out = self.both(with_dependency, [DEPLOY, change, RUN, ROLLBACK, DEPLOY])
                self.assertEqual(out[1][0], 1, out[1])

    def test_dependency_that_depends_on_another(self):
        def setup(work):
            package(work / "base", "basep", {"src/main.yus": "fn b() { return 'base' }\n"})
            package(work / "lib", "libx", {"src/main.yus": "import pkg.basep as b\nfn hello() { return 'lib+' + b.b() }\n"}, {"basep": "path:../base"})
            package(work / "app", "app", {"src/main.yus": "import pkg.libx as l\nprint(l.hello())\n"})
            for args in (["add", "libx", "--path", "../lib"], ["install"]):
                assert reference(*args, cwd=work / "app").returncode == 0
        out = self.both(setup, [DEPLOY, RUN])
        self.assertEqual(out[1][1], "lib+base\n")


def with_folders(work):
    simple(work, 'import std.files as files\nprint(files.read_text(system.getenv("YUMI_APP_FILES", "?") + "/migrations/001.sql"))\n')
    for name in ("migrations/001.sql", "public/css/a.css", "public/.hidden", "public/uploads/face.png", "public/old.sqlite", "public/old.sqlite-wal", "templates/k.pem", "uploads/passport.png", "data/people.csv",
                 "node_modules/x/index.js", "fonts/a.ttf", "fonts/b.ttf", "tests/test_x.yus", "build/x", ".git/config", "notes.txt"):
        write(work / "app" / name, name)
    with open(work / "app/public/film.mp4", "wb") as film:
        film.truncate(21 << 20)


def take(text):
    return lambda work: write(work / "app/yumiscript.toml", (work / "app/yumiscript.toml").read_text().split("\n[deploy]")[0] + "\n[deploy]\ntake = %s\n" % text)


class Folders(Case):
    """what goes with the program besides src, and what `deploy` says about the rest"""
    NOT = 'If the program needs one of them, write in yumiscript.toml:  [deploy]  and on the next line  take = "NAME, NAME"\n'

    def taken(self, work):
        root = work / "out/releases" / current(work)["current"]
        return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())

    def test_what_is_taken_and_what_is_said(self):
        seen = []
        look = lambda work: seen.append(self.taken(work))
        out = self.both(with_folders, [DEPLOY, look, RUN, take('"fonts/, public/film.mp4"'), DEPLOY, look, RUN, DEPLOY, ROLLBACK, RUN])
        package = ["yumiscript.toml", "src/main.yus", "src/util.yus"]
        self.assertEqual(seen[0], sorted(["migrations/001.sql", "public/css/a.css"] + package))
        self.assertEqual(seen[1], sorted(["fonts/a.ttf", "fonts/b.ttf", "migrations/001.sql", "public/css/a.css", "public/film.mp4"] + package))
        self.assertTrue(out[0][1].startswith("Goes with the program: migrations, public, templates (2 files)\nNot taken: data/, fonts/, node_modules/, public/film.mp4 (21 MB), public/old.sqlite, "
                                             "public/old.sqlite-wal, public/uploads/, templates/k.pem and 1 more\n" + self.NOT + "Selected "), out[0][1])
        self.assertEqual(out[1][1], "migrations/001.sql\n")
        self.assertIn("Goes with the program: migrations, public, templates, fonts, public/film.mp4 (5 files)\nNot taken: data/, node_modules/, public/old.sqlite, ", out[2][1])
        self.assertNotEqual(out[0][1].split("Selected ")[1], out[2][1].split("Selected ")[1])
        self.assertEqual(out[6 - 1][0], 0)

    def test_a_project_without_folders_says_nothing_new(self):
        out = self.both(simple, [DEPLOY])
        self.assertRegex(out[0][1], r"^Selected [0-9a-f]{64}\. Restart the application to use it\.\n$")

    def test_a_changed_or_added_file_is_seen(self):
        def spoil(change):
            return lambda work: change(work / "out/releases" / current(work)["current"])
        for change in (lambda root: (root / "migrations/001.sql").write_text("DROP"), lambda root: (root / "migrations/001.sql").unlink(), lambda root: write(root / "public/new.js", "x"),
                       lambda root: write(root / "other/new.js", "x"), lambda root: write(root / "src/new.js", "x"), lambda root: (root / "public/link").symlink_to("/etc/passwd")):
            out = self.both(with_folders, [DEPLOY, spoil(change), RUN])
            self.assertEqual(out[1][0], 1)
            self.assertIn("release snapshot was modified", out[1][2])

    def test_mistakes_in_take(self):
        for given, words in (('"nothing"', "there is no nothing"), ('"../secrets"', "expected a folder or a file of the project"), ('"/etc/passwd"', "expected a folder or a file"), ('".git"', "expected a folder or a file"),
                             ('"public/old.sqlite"', "a database or a key does not go into a release: public/old.sqlite"), ('"a\\\\b"', "expected a folder or a file"), ('""\nmore = "x"', 'expected take = "NAME, NAME" under [deploy]')):
            out = self.both(with_folders, [take(given), DEPLOY])
            self.assertEqual(out[0][0], 1, given)
            self.assertIn(words, out[0][2])
            self.assertNotIn("Selected", out[0][1])

    def test_links_do_not_lead_out_of_the_project(self):
        for name in ("public/link", "fonts/link", "link"):
            out = self.both(with_folders, [take('"fonts, %s"' % name), lambda work: (work / "app" / name).symlink_to("/etc/hostname"), DEPLOY])
            self.assertEqual(out[0][0], 1)
            self.assertIn("not an ordinary file: " + name, out[0][2])

    def test_take_is_only_for_deploy(self):
        """the package, its lock and a new dependency know nothing of [deploy], and `yumiscript add` keeps it"""
        def setup(work):
            with_dependency(work)
            write(work / "app/fonts/a.ttf", "a")
        out = self.both(setup, [DEPLOY, take('"fonts"'), DEPLOY, ["remove", "libx"], edit("app/src/main.yus", "print(1)\n"), DEPLOY, RUN])
        self.assertEqual([step[0] for step in out], [0] * 5, out)
        self.assertIn("Goes with the program: fonts (1 file)\n", out[3][1])


class Arguments(Case):
    def test_argparse_texts(self):
        for args in ([], ["--to"], ["--to", "a", "b"], ["--t", "../out"], ["--to=../out"], ["-h"], ["--help"], ["--he"], ["--bogus"], ["x"], ["--to", "-x"], ["--to", "-5"],
                     ["--to", "../out", "--to", "../out2"], ["--", "--to", "../out"], ["--to", "--"], ["--to", "a b"], ["-h", "--to"], ["--to="], ["--h=1"],
                     ["--to", "../out", "-x", "y"]):
            for command in ("deploy", "rollback"):
                with self.subTest(command=command, args=args):
                    if "-h" in args or "--help" in args:             # selfhost/cli/help.yus answers, tests/test_cli_help.py
                        continue
                    self.both(simple, [[command] + args], check_files=True)

    def test_run_release_without_a_value(self):
        self.both(simple, [["run", "--release"]])


if __name__ == "__main__":
    unittest.main()

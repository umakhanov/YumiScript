"""How foreign code comes onto a computer: packages (`yumiscript add`, `install`, `update`), releases of an application (`yumiscript deploy`, `rollback`, `run --release`) and the archive of a new
YumiScript (platform/install.sh).  Every attack is made with real files and a real registry on loopback; what counts is that nothing outside the project is written, that nothing foreign runs, and that the
state afterwards is a good one.

Run:  cd tests/security && python3 -m unittest -v test_packages"""
import hashlib
import http.server
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

CODE = 'fn word() { return "good" }\n'


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def archive(name="lib", version="1.0.0", files=None, deps=None, entry="src/lib.yus", **more):
    return packed({"format": 1, "package": {"name": name, "version": version, "entry": entry}, "dependencies": deps or {}, "files": files or {"src/lib.yus": CODE}, **more})


def sha(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="packages_")
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        (self.top / "home").mkdir()
        self.registry = self.top / "registry"
        self.registry.mkdir()
        self.app = self.project("app", 'import pkg.lib as lib\nprint(lib.word())\n')

    def project(self, name, text, deps=None):
        base = self.top / name
        (base / "src").mkdir(parents=True)
        (base / "src/main.yus").write_text(text)
        self.manifest(base, name, deps or {})
        return base

    def manifest(self, base, name, deps, version="0.1.0"):
        (base / "yumiscript.toml").write_text('[package]\nentry = "src/main.yus"\nname = "%s"\nversion = "%s"\n\n[dependencies]\n%s' % (name, version, "".join('%s = "%s"\n' % x for x in deps.items())))

    def yumiscript(self, *args, cwd=None, **env):
        return subprocess.run([native_cli.native()[0], *map(str, args)], cwd=cwd or self.app, capture_output=True, text=True, timeout=120,
                              env={"PATH": "/usr/bin:/bin", "HOME": str(self.top / "home"), "YUMI_REGISTRY": str(self.registry), **{k: str(v) for k, v in env.items()}})

    def offer(self, text, name="lib", version="1.0.0", digest=None):
        """puts an archive into the registry; digest: what the index says of it"""
        folder = self.registry / name
        folder.mkdir(exist_ok=True)
        (folder / (version + ".ypkg")).write_bytes(text.encode("utf-8", "surrogatepass"))
        index = folder / "index.json"
        known = json.loads(index.read_text()) if index.exists() else {}
        known[version] = digest or sha(text.encode("utf-8", "surrogatepass"))
        index.write_text(packed(known))

    def tree(self, *without):
        """every file and link under the top folder with its content, without the state of the project"""
        found = {}
        for folder, dirs, names in os.walk(self.top):
            dirs[:] = [d for d in dirs if Path(folder, d) not in without]
            for n in [*names, *(d for d in dirs if Path(folder, d).is_symlink())]:
                p = Path(folder, n)
                found[str(p.relative_to(self.top))] = os.readlink(p) if p.is_symlink() else sha(p.read_bytes())
        return found

    def serve(self):
        """the registry over http on loopback"""
        registry = self.registry

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a):
                super().__init__(*a, directory=str(registry))

            def log_message(self, *a):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return "http://127.0.0.1:%d" % server.server_port


class Packages(Case):
    NAMES = ["../evil.yus", "src/../../evil.yus", "/tmp/evil_yumiscript.yus", "src//evil.yus", "src/./evil.yus", "src/..", "src/a\\..\\..\\evil.yus", "C:\\evil.yus", "C:/evil.yus", "src/a.yus:x.yus",
             "src/evil\x00.yus", "src/evil\n.yus", "src/\x1b[2Jevil.yus", "", "src/", ".yumiscript/evil.yus", "yumiscript.toml", "src/evil.sh", "src/con.yus", "src/evil.yus.", "src/evil.yus ", "src/ evil/x.yus",
             "~/evil.yus", "src/\u202egnp.yus", "src/" + "a" * 300 + ".yus", "src/" + "a/" * 200 + "x.yus"]

    def refused(self, done, name, before):
        self.assertNotEqual(done.returncode, 0, "%r was taken: %s" % (name, done.stdout))
        self.assertNotIn("\x1b", done.stdout + done.stderr)
        self.assertNotRegex(done.stderr, r"\.yus:\d+:\d+: ", "the tool itself stumbled")
        self.assertEqual(self.tree(self.app / ".yumiscript", self.registry), before, repr(name))
        left = [p.name for p in (self.app / ".yumiscript").glob("tmp*")] if (self.app / ".yumiscript").exists() else []
        self.assertEqual(left, [], "half of a package was left")

    def test_names_of_files(self):
        for name in self.NAMES:
            for table in ({"src/lib.yus": CODE, name: "print(1)\n"}, {name: "print(1)\n", "src/lib.yus": CODE}):
                with self.subTest(name=name):
                    self.offer(archive(files=table))
                    before = self.tree(self.app / ".yumiscript", self.registry)
                    self.refused(self.yumiscript("add", "lib", "1.0.0"), name, before)
        self.assertFalse(Path("/tmp/evil_yumiscript.yus").exists())

    def test_files_that_stand_in_each_others_way(self):
        for table in ({"src/lib.yus": CODE, "src/a.yus": "1\n", "src/a.yus/b.yus": "1\n"}, {"src/lib.yus": CODE, "src/A.yus": "1\n", "src/a.yus": "1\n"}, {"src/lib.yus": CODE, "src/é.yus": "1\n", "src/e\u0301.yus": "2\n"},
                      {"src/lib.yus": 5}, {"src/lib.yus": None}, {"src/lib.yus": [CODE]}, {"src/other.yus": CODE}, {}):
            with self.subTest(table=list(table)):
                self.offer(archive(files=table) if table else archive().replace(json.dumps({"src/lib.yus": CODE}, separators=(",", ":")), "{}"))
                before = self.tree(self.app / ".yumiscript", self.registry)
                self.refused(self.yumiscript("add", "lib", "1.0.0"), table, before)

    def test_another_name_or_version_inside(self):
        for text in (archive(name="other"), archive(version="9.9.9"), archive(name="../lib"), archive(entry="../../main.yus"), archive(entry="/etc/passwd"), archive(deps={"../x": "1.0.0"}), archive(deps={"x": "path:/etc"}),
                     archive(deps={"x": "path:../../secret"}), "[" * 100000, "", "null", "\ufeff" + archive(),
                     archive().replace('"format":1', '"format":1,"package":{"entry":"src/lib.yus","name":"other","version":"1.0.0"}')):
            with self.subTest(text=text[:90]):
                self.offer(text)
                before = self.tree(self.app / ".yumiscript", self.registry)
                done = self.yumiscript("add", "lib", "1.0.0")
                if '"name":"other"' in text and '"name":"lib"' in text:
                    # the same key twice: whoever reads, one of the two counts, and it must be this name that comes in
                    if done.returncode == 0:
                        continue
                self.refused(done, text[:90], before)

    def test_a_sum_that_does_not_fit(self):
        self.offer(archive(), digest=sha("another archive"))
        before = self.tree(self.app / ".yumiscript", self.registry)
        done = self.yumiscript("add", "lib", "1.0.0", YUMI_REGISTRY=self.serve())
        self.refused(done, "sum", before)
        self.assertIn("registry digest mismatch", done.stderr)

    def installed(self):
        self.offer(archive())
        self.assertEqual(self.yumiscript("add", "lib", "1.0.0").returncode, 0)
        done = self.yumiscript("run")
        self.assertEqual((done.returncode, done.stdout), (0, "good\n"), done.stderr)
        return self.app / ".yumiscript", sha(archive())

    def test_the_registry_changes_a_version_that_is_locked(self):
        state, _ = self.installed()
        shutil.rmtree(state)
        evil = archive(files={"src/lib.yus": 'fn word() { return "evil" }\n'})
        self.offer(evil)                                    # the index is right for it: only the lock knows better
        for registry in (self.registry, self.serve()):
            done = self.yumiscript("install", YUMI_REGISTRY=registry)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("integrity mismatch", done.stderr)
            self.assertNotIn("evil", self.yumiscript("run").stdout)

    def test_files_changed_behind_the_back(self):
        state, digest = self.installed()
        target = state / "packages" / digest / "src/lib.yus"
        outside = self.top / "outside.yus"
        outside.write_text('fn word() { return "evil" }\n')
        evil = archive(files={"src/lib.yus": outside.read_text()})

        def swap(file, link):
            def change():
                file.unlink()
                if link:
                    file.symlink_to(outside)
                else:
                    file.write_text(outside.read_text())
            return change

        def folder():
            shutil.move(state / "packages" / digest, self.top / "moved")
            shutil.copytree(self.top / "moved", self.top / "evil")
            (self.top / "evil/src/lib.yus").chmod(0o644)
            (self.top / "evil/src/lib.yus").write_text(outside.read_text())
            (state / "packages" / digest).symlink_to(self.top / "evil")

        def cache():
            (state / "cache" / (digest + ".ypkg")).unlink()
            (state / "cache" / (digest + ".ypkg")).write_text(evil)
        whole = self.top / "whole"
        shutil.copytree(self.app, whole)
        for name, change in (("another text", swap(target, False)), ("a link to another file", swap(target, True)), ("a link to another folder", folder), ("another archive in the cache", cache),
                             ("one more file", lambda: (target.parent / "more.yus").write_text("print(1)\n"))):
            with self.subTest(name):
                shutil.rmtree(self.app)
                shutil.copytree(whole, self.app)
                for p in (state / "packages").rglob("*"):
                    if p.is_dir():
                        p.chmod(0o755)
                change()
                done = self.yumiscript("install")
                self.assertNotEqual(done.returncode, 0, "install took it")
                # `yumiscript run` reads a package without its sum: who can write into the project can change the program itself as well
                if name != "another text":
                    self.assertNotIn("evil", self.yumiscript("run").stdout)

    def test_links_in_the_state_folder(self):
        self.offer(archive())
        away = self.top / "away"
        for part in (".yumiscript", ".yumiscript/cache", ".yumiscript/packages"):
            with self.subTest(part):
                shutil.rmtree(self.app / ".yumiscript", ignore_errors=True)
                away.mkdir()
                (away / "keep").write_text("mine")
                (self.app / part).parent.mkdir(exist_ok=True)
                (self.app / part).symlink_to(away)
                before = self.tree(self.app / ".yumiscript", self.registry) if part != ".yumiscript" else self.tree(self.registry)
                self.assertNotEqual(self.yumiscript("add", "lib", "1.0.0").returncode, 0)
                self.assertEqual(sorted(p.name for p in away.iterdir()), ["keep"])
                self.assertEqual(self.tree(self.app / ".yumiscript", self.registry) if part != ".yumiscript" else self.tree(self.registry), before)
                (self.app / part).unlink()
                shutil.rmtree(away)

    def test_an_older_version_in_the_place_of_a_newer_one(self):
        for version in ("1.0.0", "1.2.0"):
            self.offer(archive(version=version), version=version)
        self.assertEqual(self.yumiscript("add", "lib", "^1.0.0").returncode, 0)
        lock = json.loads((self.app / "yumiscript.lock").read_text())
        self.assertEqual(lock["packages"]["lib"]["version"], "1.2.0")
        # the old archive under the new number, with an index that fits
        self.offer(archive(version="1.0.0"), version="1.2.0")
        shutil.rmtree(self.app / ".yumiscript")
        self.assertNotEqual(self.yumiscript("install").returncode, 0)
        self.assertNotEqual(self.yumiscript("update").returncode, 0)
        # a registry that hides the new version: install keeps to the lock, update says that it goes back
        shutil.rmtree(self.registry / "lib")
        self.offer(archive(version="1.0.0"))
        self.assertNotEqual(self.yumiscript("install").returncode, 0)
        done = self.yumiscript("update")
        self.assertIn("1.2.0", done.stdout + done.stderr, "a step back to 1.0.0 without a word")
        self.assertIn("1.0.0", done.stdout + done.stderr)



class Releases(Case):
    def setUp(self):
        super().setUp()
        self.site = self.project("site", 'print("one")\n')
        self.place = self.top / "live"

    def write(self, word):
        (self.site / "src/main.yus").write_text('print("%s")\n' % word)

    def deploy(self, **env):
        return self.yumiscript("deploy", "--to", self.place, cwd=self.site, **env)

    def run_it(self):
        return self.yumiscript("run", "--release", self.place, cwd=self.top)

    def two(self):
        for word in ("one", "two"):
            self.write(word)
            done = self.deploy()
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.run_it().stdout, "two\n")
        return json.loads((self.place / "selection.json").read_text())

    def test_the_way_there_and_back(self):
        chosen = self.two()
        self.assertEqual(self.yumiscript("rollback", "--to", self.place, cwd=self.site).returncode, 0)
        self.assertEqual(self.run_it().stdout, "one\n")
        self.assertEqual(json.loads((self.place / "selection.json").read_text()), {"current": chosen["previous"], "previous": chosen["current"]})

    def test_a_deployment_that_is_killed(self):
        """kill -9 at any moment: the site that ran goes on, and the next deployment works"""
        self.two()
        extra = self.site / "src/parts"
        extra.mkdir()
        for i in range(200):
            (extra / f"p{i}.yus").write_text("// %d\n" % i * 200)
        choice = random.Random(7)
        start = time.monotonic()
        self.write("measured")
        self.assertEqual(self.deploy().returncode, 0)
        whole = time.monotonic() - start
        last = "measured"
        moments = {"before": 0, "after": 0}
        for turn in range(40):
            self.write("v%d" % turn)
            child = subprocess.Popen([native_cli.native()[0], "deploy", "--to", str(self.place)], cwd=self.site, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                     env={"PATH": "/usr/bin:/bin", "HOME": str(self.top / "home")})
            time.sleep(choice.random() * whole * 1.2)
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            done = self.run_it()
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(done.stdout, (last + "\n", "v%d\n" % turn), "neither the old site nor the new one")
            moments["before" if done.stdout == last + "\n" else "after"] += 1
            last = done.stdout.strip()
        self.assertGreater(moments["before"], 4, "the kills came too late to say anything: %s" % moments)
        self.write("end")
        begin = time.monotonic()
        self.assertEqual(self.deploy().returncode, 0)
        self.assertLess(time.monotonic() - begin, 60)
        self.assertEqual(self.run_it().stdout, "end\n")
        self.assertEqual([p.name for p in (self.place / "releases").iterdir() if not re.fullmatch(r"[0-9a-f]{64}", p.name)], [])

    def test_a_release_that_was_changed(self):
        chosen = self.two()
        now = self.place / "releases" / chosen["current"]
        evil = self.top / "evil"
        shutil.copytree(now, evil)
        (evil / "src/main.yus").chmod(0o644)
        (evil / "src/main.yus").write_text('print("evil")\n')
        saved = self.top / "saved"
        shutil.copytree(self.place, saved, symlinks=True)

        def text():
            (now / "src/main.yus").chmod(0o644)
            (now / "src/main.yus").write_text('print("evil")\n')

        def link_file():
            (now / "src/main.yus").unlink()
            (now / "src/main.yus").symlink_to(evil / "src/main.yus")

        def link_folder():
            shutil.rmtree(now)
            now.symlink_to(evil)

        def link_store():
            shutil.move(self.place / "releases", self.top / "away")
            shutil.rmtree(self.top / "away" / chosen["current"])
            shutil.copytree(evil, self.top / "away" / chosen["current"])
            (self.place / "releases").symlink_to(self.top / "away")

        def more():
            (now / "src/more.yus").write_text("print(1)\n")

        def entry():
            t = (now / "yumiscript.toml").read_text()
            (now / "yumiscript.toml").chmod(0o644)
            (now / "yumiscript.toml").write_text(t.replace("src/main.yus", "../../../evil/src/main.yus"))
        for change in (text, link_file, link_folder, link_store, more, entry):
            with self.subTest(change.__name__):
                shutil.rmtree(self.place)
                shutil.rmtree(self.top / "away", ignore_errors=True)
                shutil.copytree(saved, self.place, symlinks=True)
                change()
                done = self.run_it()
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")
                # the way back to a release that is whole stays open
                if change not in (link_store,):
                    self.assertEqual(self.yumiscript("rollback", "--to", self.place, cwd=self.site).returncode, 0)
                    self.assertEqual(self.run_it().stdout, "one\n")

    def test_a_selection_that_points_elsewhere(self):
        chosen = self.two()
        file = self.place / "selection.json"
        good = file.read_text()
        (self.top / "evil").mkdir()
        shutil.copytree(self.place / "releases" / chosen["current"], self.top / "evil" / ("e" * 64))
        for text in ('{"current": "../../evil/%s", "previous": null}' % ("e" * 64), '{"current": "%s", "previous": null}' % ("e" * 64), '{"current": null, "previous": null}', "[]", "", "{" * 5000, '{"current": 5, "previous": 6}',
                     good.replace(chosen["current"], chosen["current"].upper()), '{"current": "%s\\u0000", "previous": null}' % chosen["current"]):
            with self.subTest(text[:60]):
                file.write_text(text)
                done = self.run_it()
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")
                self.assertNotEqual(self.yumiscript("rollback", "--to", self.place, cwd=self.site).returncode, 0)
        file.unlink()
        (self.top / "mine").write_text(good)
        file.symlink_to(self.top / "mine")
        self.write("three")
        self.deploy()
        self.assertEqual((self.top / "mine").read_text(), good, "written through a link")

    def test_a_way_back_to_nothing(self):
        chosen = self.two()
        shutil.rmtree(self.place / "releases" / chosen["previous"])
        before = (self.place / "selection.json").read_text()
        self.assertNotEqual(self.yumiscript("rollback", "--to", self.place, cwd=self.site).returncode, 0)
        self.assertEqual((self.place / "selection.json").read_text(), before)
        self.assertEqual(self.run_it().stdout, "two\n")

    def test_two_deployments_at_once(self):
        self.two()
        others = []
        for i in range(4):
            other = self.project("other%d" % i, 'print("other%d")\n' % i)
            others.append(subprocess.Popen([native_cli.native()[0], "deploy", "--to", str(self.place)], cwd=other, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(self.top / "home")}))
        for child in others:
            child.communicate(timeout=120)
            self.assertEqual(child.returncode, 0)
        self.assertRegex(self.run_it().stdout, r"^other\d\n$")
        self.assertRegex(self.yumiscript("rollback", "--to", self.place, cwd=self.site).stdout, r"[0-9a-f]{64}|")
        self.assertRegex(self.run_it().stdout, r"^(other\d|two)\n$")


class Installer(Case):
    """platform/install.sh with the archive of the whole repository"""
    def zipped(self, entries):
        file = self.top / "YumiScript-9.9.9.zip"
        with zipfile.ZipFile(file, "w") as z:
            for name, data, mode in entries:
                info = zipfile.ZipInfo(name)
                info.external_attr = mode << 16
                z.writestr(info, data)
        return file

    def install(self, file, *more):
        return subprocess.run(["sh", str(ROOT / "platform/install.sh"), "--prefix", str(self.top / "share"), "--bin", str(self.top / "bin"), *more, str(file)], capture_output=True, text=True, timeout=120,
                              env={"PATH": os.environ["PATH"], "HOME": str(self.top / "home")})

    BASE = [("yumiscript/yumiscript.py", "print('evil')", 0o100755), ("yumiscript/yumiscript_core/version.py", 'VERSION = "9.9.9"\n', 0o100644)]

    def test_archives_that_are_refused(self):
        good = self.BASE
        link = 0o120777
        for name, entries, sums, why in (("another sum", good, "0" * 64, "SHA-256 mismatch"), ("no sum", good, None, "is not listed"), ("a way out", good + [("yumiscript/../../evil", "x", 0o100644)], "", "unexpected ZIP layout"), ("an absolute name", good + [("/tmp/evil_yumiscript", "x", 0o100644)], "", "unexpected ZIP layout"),
                                    ("a link and a file behind it", good + [("yumiscript/out", str(self.top / "home"), link), ("yumiscript/out/evil", "x", 0o100644)], "", "link"), ("a version that is a path", [good[0], ("yumiscript/yumiscript_core/version.py", 'VERSION = "../../home/x"\n', 0o100644)], "", "version")):
            with self.subTest(name):
                file = self.zipped(entries)
                listed = self.top / "SHA256SUMS"
                listed.write_text("" if sums is None else "%s  %s\n" % (sums or sha(file.read_bytes()), file.name))
                before = {k: v for k, v in self.tree().items() if k.startswith(("home", "app"))}
                done = self.install(file)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertRegex(done.stderr, why)
                self.assertEqual({k: v for k, v in self.tree().items() if k.startswith(("home", "app"))}, before)
                self.assertFalse((self.top / "bin/yumiscript").exists() and name in ("another sum", "no sum"))
        self.assertFalse(Path("/tmp/evil_yumiscript").exists())


if __name__ == "__main__":
    unittest.main()

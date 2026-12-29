"""The archive for somebody who only wants to unpack and start: `release archive 0.8` of the tools of `yumiscript dist`.  It is unpacked into an empty folder and used without any other program
(PATH names an empty folder): the first program, a site, a native program, a project from a template; `doctor` says what is missing and how to get it.

Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_archive"""
import hashlib
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

SEED = ROOT / "bootstrap" / "yumic-seed"


def published(name):
    """the file that stands under this name in the public copy of the tree (scripts/export_public.py)"""
    own = ROOT / "governance" / "public" / name
    return own if own.is_file() else ROOT / name


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="archive_")
        cls.addClassCleanup(folder.cleanup)
        cls.home = Path(folder.name)
        (cls.home / "nothing").mkdir()
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": folder.name, "YUMI_YUMIC": str(SEED)}
        for tool in ("release", "build"):
            subprocess.run([SEED, "build", ROOT / f"selfhost/build/{tool}.yus", "-o", cls.home / tool, "--profile=v3"], check=True, capture_output=True, env=env)
        subprocess.run([*native_cli.native(), "dist", str(ROOT), "-o", str(cls.home / "dist")], check=True, capture_output=True, env=env, timeout=600)
        cls.archives = [cls.home / f"yumiscript-0.8-linux-x86_64{n}.tar.gz" for n in ("", ".again")]
        for name in cls.archives:
            subprocess.run([cls.home / "release", "archive", "0.8", "--dist", cls.home / "dist", "--root", ROOT, "-o", name], check=True, capture_output=True, env=env, timeout=600)
        cls.user = cls.home / "user"
        cls.user.mkdir()
        # command 1 of the page
        subprocess.run(["tar", "xzf", str(cls.archives[0])], cwd=cls.user, check=True)
        shutil.rmtree(cls.home / "dist")

    def yumiscript(self, *args, where=None, **env):
        return subprocess.run([str((where or self.user) / "yumiscript-0.8" / "yumiscript"), *args], cwd=where or self.user, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120,
                              env={"PATH": str(self.home / "nothing"), "HOME": str(where or self.user), "TMPDIR": str(self.home), **env})

    def test_the_same_files_give_the_same_archive(self):
        self.assertEqual(*[hashlib.sha256(a.read_bytes()).hexdigest() for a in self.archives])
        with tarfile.open(self.archives[0]) as tar:
            members = tar.getmembers()
            for name in ("LICENSE", "LICENSE-APACHE-2.0", "NOTICE", "AUTHORS"):
                self.assertEqual(tar.extractfile("yumiscript-0.8/" + name).read(), published(name).read_bytes(), name)
        self.assertTrue(all(m.isfile() and m.name.startswith("yumiscript-0.8/") and ".." not in m.name for m in members))
        programs = {m.name.split("/", 1)[1] for m in members if m.mode & 0o100}
        self.assertEqual(programs, {"yumiscript", "yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim", "helpers/yhp-sqlite", "helpers/yhp-sqlite-lib", "helpers/yhp-tls", "helpers/yhp-tlsd"})
        self.assertEqual([m.name for m in members if m.name.endswith((".py", ".pyc"))], [])
        self.assertLess(self.archives[0].stat().st_size, 12_000_000)

    def test_the_first_program_is_the_second_command(self):
        (self.user / "first.yus").write_text('print("Привет!")\n', encoding="utf-8")
        done = self.yumiscript("run", "first.yus")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "Привет!\n", ""))

    def test_a_site_is_the_third_command(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        site = (self.user / "yumiscript-0.8/examples/first_day/4_site.yus").read_text(encoding="utf-8")
        self.assertIn("web.run(app, 8000)", site)
        (self.user / "site.yus").write_text(site.replace("8000", str(port)), encoding="utf-8")
        server = subprocess.Popen([str(self.user / "yumiscript-0.8/yumiscript"), "run", "site.yus"], cwd=self.user, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  env={"PATH": str(self.home / "nothing"), "HOME": str(self.user), "TMPDIR": str(self.home)}, start_new_session=True)
        try:
            for _ in range(300):
                try:
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    c.request("GET", "/")
                    answer = c.getresponse()
                    text = answer.read().decode()
                    break
                except OSError:
                    time.sleep(0.1)
            else:
                self.fail("the site does not answer")
            self.assertEqual(answer.status, 200)
            self.assertIn("Guest book", text)
        finally:
            os.killpg(server.pid, 15)
            server.wait(20)

    def test_the_folder_can_be_moved_and_builds_programs(self):
        other = self.home / "другая папка"
        shutil.copytree(self.user / "yumiscript-0.8", other / "yumiscript-0.8")
        (other / "p.yus").write_text("print(6 * 7)\n", encoding="utf-8")
        built = self.yumiscript("build", "p.yus", "-o", "p", where=other)
        self.assertEqual(built.returncode, 0, built.stderr)
        self.assertEqual(subprocess.run([other / "p"], capture_output=True, env={}).stdout, b"42\n")
        made = self.yumiscript("init", "site", "--template", "website", where=other)
        self.assertEqual(made.returncode, 0, made.stderr)

    def test_doctor_names_what_is_missing(self):
        said = self.yumiscript("doctor").stdout
        for tool in ("yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim"):
            self.assertIn(f"  {tool}: ok", said)
        self.assertRegex(said, r"Helpers: .*/yumiscript-0\.8/helpers")
        # nothing is missing for a database where the system has the library; without it the program sqlite3 is needed, and the way to both is said
        if "\nSQLite: the library of the system, 3." in said:
            self.assertIn("sqlite3 not found (not needed: databases use the library)", said)
        said = self.yumiscript("doctor", YUMI_SQLITE_LIBRARY="/nowhere/libsqlite3.so").stdout
        self.assertIn("\nSQLite: the program sqlite3, several times slower than the library (libsqlite3.so.0 was not found; Debian and Ubuntu: sudo apt install libsqlite3-0", said)
        self.assertIn("sqlite3 not found (databases need it; Debian and Ubuntu: sudo apt install sqlite3", said)
        self.assertIn("openssl not found (https:// addresses and bots need it; Debian and Ubuntu: sudo apt install openssl", said)
        with_system = self.yumiscript("doctor", PATH="/usr/bin:/bin").stdout
        for name in ("sqlite3", "openssl"):
            if shutil.which(name, path="/usr/bin:/bin"):
                self.assertNotIn(f"{name} not found", with_system)

    def test_the_page_says_the_same_commands(self):
        text = (self.user / "yumiscript-0.8/README.txt").read_text(encoding="utf-8")
        self.assertNotIn("VERSION", text)
        self.assertEqual(text.count("./yumiscript-0.8/yumiscript run first.yus"), 2)
        for name in ("yumiscript.vsix", "examples/first_day/4_site.yus", "docs/FIRST_DAY_RU.md", "docs/FIRST_DAY_EN.md"):
            self.assertIn(name, text)
            self.assertTrue((self.user / "yumiscript-0.8" / name).is_file())


if __name__ == "__main__":
    unittest.main()

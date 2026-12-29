"""The pages for a newcomer, done word for word on a Linux that has never seen YumiScript (clean_system.py): an ordinary user, the usual commands, no Python, no compiler, none of our files.
The only thing that comes from us is what the release page offers.  Every command block is copied, every file is written, every shown answer is compared (rules: doc_script.py); one page is
one person, who begins with an empty home folder and the downloaded archive.

Run (as root, some minutes):  YUMI_RELEASE=FOLDER python3 -m unittest discover -s tests/docs -t tests/docs -p test_clean_system.py -v
FOLDER is out/release-assets of governance/internal/release/release.sh; without it every test is a skip, and a skip is not a pass.  YUMI_CLEAN_TOOLS names a folder with programs that
this machine lacks (unzip).  Not done here, and counted: blocks with the word `login` (they need the
systemd of a whole computer)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import clean_system  # noqa: E402
import doc_script  # noqa: E402

FILES = Path(os.environ["YUMI_RELEASE"]) if os.environ.get("YUMI_RELEASE") else None
UNPACKED = 'tar xzf yumiscript-*-linux-x86_64.tar.gz\ncd yumiscript-*/ && export PATH="$PWD:$PATH" && cd ..\n'       # step 1 of QUICKSTART.md, where a page begins behind it
DONE, NOT_DONE = [], []


class Person(doc_script.Runner):
    """copies a page into the clean system; paths and ports are those of the page"""

    def __init__(self, system):
        self.system, self.port, self.servers, self.services = system, 8123, [], None
        self.cwd, self.env = Path("/home/you"), system.environment(YUMI_HINTS="1")          # what a terminal shows; here the output goes to a file
        self.browser = lambda runner: NOT_DONE.append("a look with a browser")
        self.state = Path("/tmp/state")
        system.run("mkdir", "-p", "/tmp/state", check=True)

    def to_real(self, text):
        return text

    def to_page(self, text):
        return text

    def outside(self, path):
        return self.system.root / str(path).lstrip("/")

    def put(self, path, text):
        self.outside(path).write_text(text, encoding="utf-8")
        os.chown(self.outside(path), clean_system.UID, clean_system.UID)

    def write(self, item):
        target = Path(item.file.replace("~", "/home/you")) if item.file.startswith("~") else self.cwd / item.file
        if not self.outside(target.parent).is_dir():
            raise doc_script.PageError("line %d: the page writes %s, but nobody has made its folder" % (item.line, item.file))
        self.put(target, item.text)

    def shell(self, commands, timeout=240, answers=None):
        self.put("/tmp/state/block.sh", "trap 'rc=$?; pwd > /tmp/state/cwd; env -0 > /tmp/state/env; exit $rc' EXIT\nset -e\ncd \"%s\"\n%s\n" % (self.cwd, commands))
        r = subprocess.run(self.system.command("bash", "/tmp/state/block.sh"), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
                           **({"stdin": subprocess.DEVNULL} if answers is None else {"input": answers.encode()}))
        self.cwd = Path(self.outside("/tmp/state/cwd").read_text().strip())
        self.env = dict(item.decode().split("=", 1) for item in self.outside("/tmp/state/env").read_bytes().split(b"\0") if b"=" in item)
        return r.returncode, r.stdout.decode("utf-8", "replace")

    def start_server(self, command, timeout=120):
        self.put("/tmp/state/server.sh", "cd \"%s\"\n%s\n" % (self.cwd, command))
        log = open(self.outside("/tmp/state/server.log"), "wb")
        p = subprocess.Popen(self.system.command("bash", "/tmp/state/server.sh"), env=self.env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.servers.append((p, log))
        said = lambda: self.outside("/tmp/state/server.log").read_text(errors="replace")      # noqa: E731
        end = time.time() + timeout
        while time.time() < end and not (said().strip() and self.system.answers(self.port)):
            if p.poll() is not None:
                raise doc_script.PageError("the server stopped (status %s): %s" % (p.returncode, said()[-1500:]))
            time.sleep(0.3)
        if time.time() >= end:
            raise doc_script.PageError("no answer on port %d: %s" % (self.port, said()[-1500:]))
        time.sleep(0.2)
        return said()

    def stop_servers(self):
        while self.servers:
            p, log = self.servers.pop()
            # Ctrl+C goes to everything that the window started
            self.system.run("bash", "-c", "for p in /proc/[0-9]*; do n=${p#/proc/}; [ $n -gt 1 ] && [ $n != $$ ] && kill -INT $n 2>/dev/null; done; true")
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                self.system.run("bash", "-c", "kill -9 -1")
                p.wait()
                raise doc_script.PageError("the server does not end with Ctrl+C")
            finally:
                log.close()

    def sh(self, item, expected, label):
        if "login" in item.words or "systemd" in item.words and self.services is None:
            NOT_DONE.append("%s line %d: %s" % (label, item.line, item.text.split("\n")[0]))
            return
        if "systemd" in item.words and self.services.manager is None:
            self.services.start()
            self.env["XDG_RUNTIME_DIR"] = self.services.RUNTIME          # what the login of a person sets
        super().sh(item, expected, label)
        DONE.append((label, item.line))


@unittest.skipUnless(FILES, "NOT MEASURED: YUMI_RELEASE does not name the files of a release")
class CleanLinux(unittest.TestCase):
    def setUp(self):
        why = clean_system.missing()
        if why:
            self.skipTest("NOT MEASURED: " + why)
        folder = tempfile.TemporaryDirectory(prefix="clean_")
        self.addCleanup(folder.cleanup)
        self.system = clean_system.CleanSystem(Path(folder.name) / "root")
        self.addCleanup(self.system.close)
        self.home = self.system.root / "home/you"
        self.person = Person(self.system)
        self.addCleanup(self.person.stop_servers)

    def give(self, pattern, where=""):
        found = [f for f in FILES.glob(pattern)]
        self.assertEqual(len(found), 1, "%s in %s" % (pattern, FILES))
        shutil.copy(found[0], self.home / where / found[0].name)
        os.chmod(self.home / where / found[0].name, 0o644)          # a browser saves without the right to run
        self.system.own(self.home)

    def follow(self, page, before="", choose=lambda item: True):
        for where in ("", "Downloads"):
            self.give("yumiscript-[0-9]*-linux-x86_64.tar.gz", where)
        if before:
            code, said = self.person.shell(before)
            self.assertEqual(code, 0, said)
        items = [i for i in doc_script.parse(ROOT / page) if choose(i)]
        self.assertGreater(len(items), 0)
        try:
            self.person.run_page(items, page)
        except doc_script.PageError as problem:
            self.fail(str(problem))

    def test_the_system_is_clean(self):
        said = self.system.run("bash", "-c", "id -u; for c in python3 python gcc cc g++ clang yumiscript yumic; do command -v $c; done; ls -A ~; touch /etc/x 2>&1", capture_output=True, text=True).stdout.split("\n")
        self.assertEqual(said[:2], ["1000", "Downloads"], said)
        self.assertIn("ermission denied", said[2])

    def test_the_first_page_of_the_repository(self):
        """governance/public/README.md becomes README.md of the public repository: its lines for Linux and the guest book at its top"""
        own = ROOT / "governance/public/README.md"                      # in the public copy it stands at the top already
        page = (own if own.exists() else ROOT / "README.md").read_text(encoding="utf-8")
        self.give("yumiscript-[0-9]*-linux-x86_64.tar.gz")
        unpack, start = re.search(r"(?s)\*\*Linux x86-64\*\*\n\n```sh\n(.*?)\n(.*?)\n```", page).groups()
        code, said = self.person.shell(unpack)
        self.assertEqual(code, 0, said)
        self.person.put("/home/you/book.yus", re.search(r"(?s)```yumiscript[^\n]*\n(.*?)```", page).group(1))
        folder = start.split()[0].rpartition("/")[0]
        self.person.port = 8000
        for command in (start, folder + "/yumiscript run book.yus"):
            with self.subTest(command):
                here = "http://127.0.0.1:8000"
                try:
                    self.person.start_server(command)
                    code, said = self.person.shell("curl -fsS %s/ > page; grep -q 'Guest book' page; curl -fsS -L -d 'words=a+good+day' %s/add > page; grep -q 'a good day' page" % (here, here))
                finally:
                    self.person.stop_servers()
                self.assertEqual((code, said), (0, ""))
                DONE.append(("README.md " + command, 0))

    def test_quickstart(self):
        self.follow("QUICKSTART.md")
        # what was written for good is there in a new window
        self.assertRegex(self.system.run("bash", "-c", ". ~/.bashrc; yumiscript version", capture_output=True, text=True).stdout, r"^YumiScript \d")

    def test_getting_started(self):
        self.follow("docs/GETTING_STARTED.md", choose=lambda i: "source" not in i.words)

    def test_getting_started_from_the_source(self):
        if not (self.system.root / "usr/bin/unzip").exists():
            self.skipTest("NOT MEASURED: no unzip here (YUMI_CLEAN_TOOLS)")
        for name in ("YumiScript-[0-9]*.zip", "yumiscript-linux-x86_64", "yumic-linux-x86_64"):
            self.give(name, "Downloads")
        self.person.cwd = Path("/home/you/Downloads")
        self.follow("docs/GETTING_STARTED.md", choose=lambda i: "source" in i.words)

    def test_tutorial_ru(self):
        self.follow("TUTORIAL_RU.md", choose=lambda i: i.kind == "directive" or i.tag != "yumiscript" or i.file)

    def test_tutorial_en(self):
        self.follow("docs/TUTORIAL_EN.md", choose=lambda i: i.kind == "directive" or i.tag != "yumiscript" or i.file)

    def test_a_web_application_in_an_hour(self):
        self.follow("docs/TUTORIAL_WEBAPP_RU.md")

    def test_a_bot(self):
        self.follow("docs/TUTORIAL_BOT_RU.md", before=UNPACKED, choose=lambda i: i.kind == "directive" or "fragment" not in i.info)     # a piece of a program: test_doc_blocks reads it

    def test_deployment(self):
        self.follow("DEPLOYMENT.md", before=UNPACKED)

    def test_deployment_with_services(self):
        """the same page with the real `systemd --user`; then the program dies, the computer starts again, a key is added"""
        why = clean_system.UserSystemd.missing()
        if why:
            self.skipTest("NOT MEASURED: " + why)
        services = self.person.services = clean_system.UserSystemd(self.system)
        self.addCleanup(services.stop)
        self.follow("DEPLOYMENT.md", before=UNPACKED)

        def answers(what, path="/health"):
            code, said = self.person.shell("curl -fsS --retry 30 --retry-delay 1 --retry-connrefused http://127.0.0.1:8123" + path)
            self.assertEqual(code, 0, said + services.control("status", "notes.service").stdout)
            self.assertIn(what, said)

        def number():
            return services.control("show", "-P", "MainPID", "notes.service").stdout.strip()
        answers("<h1>", "/")
        self.assertNotIn("<h1>My notes</h1>", self.person.shell("curl -fsS http://127.0.0.1:8123/")[1])       # the rollback
        first = number()
        self.assertEqual(self.person.shell("kill -9 " + first)[0], 0)
        time.sleep(2.5)                                                                                       # RestartSec=2
        answers("ok")
        self.assertNotIn(number(), ("0", first))
        services.stop()
        self.assertFalse(self.system.answers(8123))
        services.start()
        answers("ok")
        self.person.shell("printf 'NOTES_KEY=not-a-real-key\\n' > ~/data/notes/keys.env; chmod 600 ~/data/notes/keys.env; "
                          "sed -i 's|^\\[Service\\]|&\\nEnvironmentFile=%h/data/notes/keys.env|' ~/.config/systemd/user/notes.service")
        self.assertEqual(services.control("daemon-reload").returncode, 0)
        self.assertEqual(services.control("restart", "notes.service").returncode, 0)
        answers("ok")
        self.assertIn("NOTES_KEY=not-a-real-key", self.person.shell("tr '\\0' '\\n' < /proc/%s/environ" % number())[1])

    def test_packages(self):
        self.follow("PACKAGE_MANAGER.md", before=UNPACKED)

    def programs(self, page, answers=None):
        """every program of a page is saved as first.yus and run; the ```text block below it is what it prints"""
        self.give("yumiscript-[0-9]*-linux-x86_64.tar.gz")
        self.person.shell(UNPACKED)
        items = [i for i in doc_script.parse(ROOT / page) if i.kind == "block"]
        count = 0
        for item, after in zip(items, items[1:] + [None]):
            if item.tag != "yumiscript":
                continue
            with self.subTest(line=item.line):
                self.person.put("/home/you/first.yus", item.text)
                code, said = self.person.shell("cd ~; yumiscript run first.yus", answers=(answers or {}).get(count))
                self.assertEqual(code, 0, said)
                if after is not None and after.tag == "text":
                    self.assertEqual(said, after.text)
                DONE.append((page, item.line))
            count += 1
        self.assertGreater(count, 0)

    def test_first_day_ru(self):
        self.programs("docs/FIRST_DAY_RU.md", {5: "Ann\n31\n"})
        self.the_five()

    def test_first_day_en(self):
        self.programs("docs/FIRST_DAY_EN.md", {5: "Ann\n31\n"})

    def the_five(self):
        """the programs that the page names are in the archive, and the way to start one is right"""
        said = re.search(r"`(yumiscript run yumiscript-\*/examples/first_day/1_calculator\.yus)`", (ROOT / "docs/FIRST_DAY_RU.md").read_text())
        self.assertEqual(self.person.shell("cd ~; " + said[1], answers="2 + 3\n\n"), (0, "> 5.0\n> "))

    def test_links_in_the_archive(self):
        """a page of the archive leads to a file of the archive or to the address of the release"""
        self.give("yumiscript-[0-9]*-linux-x86_64.tar.gz")
        self.person.shell(UNPACKED)
        top = next(self.home.glob("yumiscript-*/"))
        pages = list(top.rglob("*.md"))
        self.assertGreater(len(pages), 10)
        for page in pages:
            if "templates" in page.parts:
                continue
            for target in re.findall(r"\]\(([^)#\s]+)", re.sub(r"(?s)```.*?```", "", page.read_text(encoding="utf-8"))):
                with self.subTest(page=str(page.relative_to(top)), target=target):
                    self.assertTrue(re.match(r"https?://", target) or (page.parent / target).exists())


def tearDownModule():
    if FILES:
        done = {"%s line %d" % one for one in DONE}
        NOT_DONE[:] = [one for one in NOT_DONE if one.partition(": ")[0] not in done]          # done in another test of the same page
        print("\nCLEAN-SYSTEM %d commands and programs of the pages work as they stand; NOT MEASURED: %s" % (len(DONE), "; ".join(sorted(set(NOT_DONE))) or "nothing"), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()

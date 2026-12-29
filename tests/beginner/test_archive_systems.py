"""The archives of the other systems: `release archives 0.8` makes them on Linux in one command.  The Mac archive is used under the project's model of macOS (an emulated Apple processor,
no /proc), the Windows archive under Wine: the commands of a beginner's first day, each with its result.  Neither is the real system: that is said on the pages inside.

Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_archive_systems
MACHORUN / YUMI_PLATFORM_TOOLS (macOS) and YUMI_WINE_DIR (Windows) name the tools; without them a class is skipped (NOT MEASURED)."""
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tests" / "platform"), str(ROOT)]
import native_cli  # noqa: E402
from test_pe import tool_wine  # noqa: E402

SEED = ROOT / "bootstrap" / "yumic-seed"
# the programs of kits/openssl; without them the archives are made without an openssl, and what it does is NOT MEASURED
FILES = os.environ.get("YUMI_OPENSSL_FILES", "")
BROUGHT = ["openssl", "cacert.pem", "openssl-LICENSE.txt"]
SYSTEMS = {"linux-x86_64": "tar.gz", "macos-arm64": "tar.gz", "windows-x86_64": "zip"}
_made = {}


def published(name):
    """the file that stands under this name in the public copy of the tree (scripts/export_public.py)"""
    own = ROOT / "governance" / "public" / name
    return own if own.is_file() else ROOT / name


def made():
    """The three archives, once for the module."""
    if not _made:
        folder = tempfile.TemporaryDirectory(prefix="systems_", ignore_cleanup_errors=True)
        unittest.addModuleCleanup(folder.cleanup)
        unittest.addModuleCleanup(time.sleep, 6)                       # the server of Wine writes its files when the last program has ended
        home = Path(folder.name)
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": folder.name, "YUMI_YUMIC": str(SEED)}
        for tool in ("release", "build"):
            subprocess.run([SEED, "build", ROOT / f"selfhost/build/{tool}.yus", "-o", home / tool, "--profile=v3"], check=True, capture_output=True, env=env)
        for name in ("one", "two"):
            done = subprocess.run([home / "release", "archives", "0.8", *(["--openssl", FILES] if FILES else ["--without-openssl"]), "--yumiscript", *native_cli.native(), "--root", ROOT, "-o", home / name], capture_output=True, text=True, env=env, timeout=1800)
            assert done.returncode == 0, done.stdout + done.stderr
        _made["home"] = home
    return _made["home"]


class Files(unittest.TestCase):
    def test_one_command_makes_all_and_twice_the_same_bytes(self):
        home = made()
        names = [f"yumiscript-0.8-{kind}.{end}" for kind, end in SYSTEMS.items()]
        self.assertEqual(sorted(p.name for p in (home / "one").iterdir()), sorted([*names, "ARCHIVES.sha256"]))
        sums = {n: hashlib.sha256((home / "one" / n).read_bytes()).hexdigest() for n in names}
        self.assertEqual({n: hashlib.sha256((home / "two" / n).read_bytes()).hexdigest() for n in names}, sums)
        self.assertEqual((home / "one/ARCHIVES.sha256").read_text(), "".join(f"{sums[n]}  {n}\n" for n in names))

    def test_what_is_inside(self):
        home = made()
        with tarfile.open(home / "one/yumiscript-0.8-macos-arm64.tar.gz") as tar:
            mac = {m.name: (m.mode, tar.extractfile(m).read()) for m in tar.getmembers()}
        with zipfile.ZipFile(home / "one/yumiscript-0.8-windows-x86_64.zip") as z:
            self.assertIsNone(z.testzip())
            windows = {n: z.read(n) for n in z.namelist()}
        tools = ["yumiscript", "yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim", "helpers/yhp-sqlite", "helpers/yhp-sqlite-lib", "helpers/yhp-tls", "helpers/yhp-tlsd"]
        self.assertEqual(sorted(n for n, (mode, _) in mac.items() if mode & 0o111), sorted("yumiscript-0.8/" + t for t in tools + ["helpers/openssl"] * bool(FILES)))
        self.assertEqual(sorted(n for n in windows if n.endswith(".exe")), sorted(f"yumiscript-0.8/{t}.exe" for t in tools + ["helpers/openssl"] * bool(FILES)))
        for names, end in ((mac, ""), (windows, ".exe")):
            self.assertEqual([n for n in BROUGHT if "yumiscript-0.8/helpers/" + n + end * (n == "openssl") in names], BROUGHT if FILES else [])
        for name in ("LICENSE", "LICENSE-APACHE-2.0", "NOTICE", "AUTHORS"):
            self.assertEqual((mac["yumiscript-0.8/" + name][1], windows["yumiscript-0.8/" + name]), (published(name).read_bytes(),) * 2, name)
        for t in tools:
            self.assertEqual(mac["yumiscript-0.8/" + t][1][:8], bytes.fromhex("cffaedfe0c000001"), t)
            self.assertEqual(windows[f"yumiscript-0.8/{t}.exe"][:2], b"MZ", t)
        for names in (mac, windows):
            for n in ("yumiscript.vsix", "first.yus", "README.txt", "docs/FIRST_DAY_RU.md", "examples/first_day/4_site.yus", "templates/ui/README.md"):
                self.assertIn("yumiscript-0.8/" + n, names)
            self.assertFalse([n for n in names if ".." in n or not n.startswith("yumiscript-0.8/")])
        start = windows["yumiscript-0.8/start.cmd"].decode("utf-8")
        self.assertEqual(start.count("\n"), start.count("\r\n"))
        self.assertNotRegex(start.lower(), r"setx|reg add|powershell|unblock")                  # nothing of the system is changed
        page = mac["yumiscript-0.8/README.txt"][1].decode("utf-8") + windows["yumiscript-0.8/README.txt"].decode("utf-8")
        self.assertNotIn("VERSION", page)
        self.assertNotRegex(page, r"spctl|csrutil|master-disable|Set-MpPreference")             # and nobody is told to switch a protection off


class FirstDay:
    """What both systems do; the class of a system gives start(), native() and the names."""
    end = ""

    def yumiscript(self, *args, where=None, data=b"", limit=240):
        going = self.start(*args, where=where or self.user)
        try:
            out, _ = going.communicate(data, timeout=limit)
        except subprocess.TimeoutExpired:
            self.end_all(going)
            self.fail(f"{args}: no end after {limit} s")
        return going.returncode, out.decode("utf-8").replace("\r", "")

    def start(self, *args, where):
        return subprocess.Popen([*self.runner, str(self.user / "yumiscript-0.8" / ("yumiscript" + self.end)), *args], cwd=where, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True)

    def processes(self, going):
        found = []
        for entry in Path("/proc").iterdir():
            if entry.name.isdigit():
                try:
                    if os.getsid(int(entry.name)) == going.pid:
                        found.append((int(entry.name), (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")))
                except OSError:
                    pass
        return found

    def end_all(self, going):
        for pid, _ in self.processes(going):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def address(self, going, text=b""):
        os.set_blocking(going.stdout.fileno(), False)
        until = time.time() + 240
        while time.time() < until and going.poll() is None:
            text += going.stdout.read() or b""
            found = re.search(rb"http://127\.0\.0\.1:\d+", text)
            if found:
                return found.group().decode()
            time.sleep(0.1)
        self.fail("no address: " + text.decode(errors="replace"))

    def ctrl_c(self, going):
        """Ctrl+C reaches every program of the window."""
        for pid, line in self.processes(going):
            if "yumiscript-0.8" in line or "yumiscript-" in line.split(" ")[0]:
                if "with_macho_model" not in line and "wine_run" not in line and "unshare" not in line:
                    os.kill(pid, signal.SIGINT)
        return going.wait(60)

    def test_doctor_finds_every_part(self):
        code, said = self.yumiscript("doctor")
        self.assertEqual(code, 0, said)
        for tool in ("yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim"):
            self.assertIn(f"  {tool}: ok", said)
        self.assertRegex(said, r"Helpers: .*/yumiscript-0\.8/helpers")
        self.assertIn("Platform: " + self.platform, said)
        self.assertNotIn("sudo apt", said)
        if FILES and self.end:                                         # the model of macOS cannot start a program of Apple's compiler
            self.assertRegex(said, r"openssl OpenSSL 3[^;\n]*\(comes with YumiScript\)")

    def test_a_program_that_asks_https_takes_its_openssl_along(self):
        if not FILES:
            self.skipTest("NOT MEASURED: YUMI_OPENSSL_FILES does not name the programs of kits/openssl")
        (self.user / "ask.yus").write_text('import std.api as api\ntry { api.get("https://127.0.0.1:1/") } catch e { print(e.message) }\n')
        code, said = self.yumiscript("build", "ask.yus", "-o", "given/ask")
        self.assertEqual((code, said.splitlines()[-1]), (0, "given/ask" + self.end))
        self.assertEqual(sorted(p.name for p in (self.user / "given/helpers").iterdir()), sorted(["yhp-tls" + self.end, "openssl" + self.end, *BROUGHT[1:]]))
        self.assertEqual(self.yumiscript("build", "ask.yus", "-o", "yumiscript-0.8/ask")[1].splitlines(), ["yumiscript-0.8/ask" + self.end])          # there they are already
        if self.end:
            self.assertRegex(self.native(self.user / "given/ask.exe"), r"127\.0\.0\.1:1: ERR handshake: .*(connect|errno)")

    def test_the_first_program_and_a_mistake_in_it(self):
        self.assertEqual(self.yumiscript("run", "yumiscript-0.8/first.yus"), (0, "Hello! Привет!\n"))
        (self.user / "bad.yus").write_text("print(nme)\n")
        code, said = self.yumiscript("run", "bad.yus")
        self.assertEqual(code, 1)
        self.assertRegex(said, r"bad\.yus:1:7: unknown name: nme")
        self.assertNotRegex(said, r"/[A-Z]:/")
        self.assertEqual(self.yumiscript("check", "bad.yus"), (1, "bad.yus:1:7: E103 unknown name: nme\n"))

    def test_a_project_run_test_build_fmt_and_a_package(self):
        self.assertEqual(self.yumiscript("init", "first")[0], 0)
        self.assertEqual(self.yumiscript("init", "lib", "--name", "lib")[0], 0)
        project = self.user / "first"
        self.assertEqual(self.yumiscript("run", where=project), (0, "Hello, YumiScript!\n"))
        code, said = self.yumiscript("test", where=project)
        self.assertEqual((code, said.splitlines()[-1]), (0, "1/1 passed"))
        self.assertEqual(self.yumiscript("build", where=project), (0, f"build/main{self.end}\n"))
        self.assertEqual(self.native(project / f"build/main{self.end}"), "Hello, YumiScript!\n")
        (project / "src/main.yus").write_text("if true {\nprint(1)\n}\n")
        self.assertEqual(self.yumiscript("fmt", "src/main.yus", where=project)[0], 0)
        self.assertEqual((project / "src/main.yus").read_text(), "if true {\n    print(1)\n}\n")
        self.assertEqual(self.yumiscript("add", "lib", "--path", "../lib", where=project), (0, "1 packages locked\n"))

    def test_programs_for_every_system_are_the_ones_linux_builds(self):
        (self.user / "p.yus").write_text("print(6 * 7)\n")
        for target in ("x86_64-linux", "aarch64-macos", "x86_64-windows"):
            with self.subTest(target=target):
                self.assertEqual(self.yumiscript("build", "p.yus", f"--target={target}", "-o", "p.out"), (0, "p.out\n"))
                here = self.user / "here"
                subprocess.run([SEED, "build", "p.yus", "-o", here, "--profile=v3", f"--target={target}"], cwd=self.user, check=True, capture_output=True)
                self.assertEqual((self.user / "p.out").read_bytes(), here.read_bytes())
        self.assertEqual(self.yumiscript("init", "win", "--template", "ui")[0], 0)
        self.assertEqual(self.yumiscript("build", "src/main.yus", "--web", "-o", "page.html", where=self.user / "win"), (0, "page.html\n"))
        self.assertIn("YumiScriptUI.wasm(", (self.user / "win/page.html").read_text(encoding="utf-8"))

    def test_a_site_answers_dev_starts_it_again_and_ctrl_c_ends_it(self):
        self.assertEqual(self.yumiscript("init", "web")[0], 0)
        main = self.user / "web/src/main.yus"
        main.write_text('import std.web as web\nlet app = web.app()\nweb.get(app, "/", fn() => web.html("<h1>one</h1>"))\nweb.run(app, 0)\n')
        alone = self.start("run", "web/src/main.yus", where=self.user)
        self.addCleanup(self.end_all, alone)
        self.addCleanup(alone.stdout.close)
        with urllib.request.urlopen(self.address(alone), timeout=60) as answer:
            self.assertIn(b"one", answer.read())
        self.assertEqual(self.ctrl_c(alone), 0, "a site closes and ends without an error")
        dev = self.start("dev", where=self.user / "web")
        self.addCleanup(self.end_all, dev)
        self.addCleanup(dev.stdout.close)
        self.address(dev)
        main.write_text(main.read_text().replace("one", "two"))
        with urllib.request.urlopen(self.address(dev), timeout=60) as answer:
            self.assertIn(b"two", answer.read())
        self.assertEqual(self.ctrl_c(dev), 130)

    def test_the_language_server_underlines_a_mistake(self):
        def message(value):
            body = json.dumps(value).encode()
            return b"Content-Length: %d\r\n\r\n" % len(body) + body
        uri = self.uri + "/a.yus"
        data = b"".join(message({"jsonrpc": "2.0", **m}) for m in (
            {"id": 1, "method": "initialize", "params": {"capabilities": {}, "rootUri": self.uri}}, {"method": "initialized", "params": {}},
            {"method": "textDocument/didOpen", "params": {"textDocument": {"uri": uri, "languageId": "yumiscript", "version": 1, "text": "print(nme)\n"}}}, {"id": 2, "method": "shutdown"}, {"method": "exit"}))
        code, said = self.yumiscript("lsp", data=data)
        self.assertEqual(code, 0)
        self.assertIn('"code":"E103"', said)


    def test_the_debugger_stops_at_a_red_dot(self):
        """The messages of VS Code, with a path as this system writes it."""
        program = self.user / "stop.yus"
        program.write_text("let n = 8\nprint(n)\nprint(9)\n")
        name = self.path(program)
        going = self.start("debug", "--dap", where=self.user)
        self.addCleanup(self.end_all, going)
        self.addCleanup(going.stdout.close)
        self.addCleanup(going.stdin.close)
        os.set_blocking(going.stdout.fileno(), False)
        got = [b"", 0]

        def say(command, **arguments):
            got[1] += 1
            body = json.dumps({"seq": got[1], "type": "request", "command": command, "arguments": arguments}).encode()
            going.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
            going.stdin.flush()

        def wait_for(kind, value):
            until = time.time() + 120
            while time.time() < until:
                got[0] += going.stdout.read() or b""
                for text in re.split(rb"Content-Length: \d+\r\n\r\n", got[0]):
                    try:
                        one = json.loads(text)
                    except ValueError:
                        continue
                    if one.get(kind) == value:
                        return one
                time.sleep(0.05)
            self.fail(f"no {value}: {got[0].decode(errors='replace')}")
        say("initialize", adapterID="yumiscript")
        say("launch", program=name)
        wait_for("event", "initialized")
        say("setBreakpoints", source={"path": name}, breakpoints=[{"line": 2}])
        self.assertEqual(wait_for("command", "setBreakpoints")["body"], {"breakpoints": [{"verified": True, "line": 2}]})
        say("configurationDone")
        self.assertEqual(wait_for("event", "stopped")["body"]["reason"], "breakpoint")
        say("stackTrace", threadId=1)
        frame = wait_for("command", "stackTrace")["body"]["stackFrames"][0]
        self.assertEqual((frame["line"], frame["source"]["path"].lower()), (2, name.lower()))
        say("continue", threadId=1)
        wait_for("event", "terminated")


class Mac(FirstDay, unittest.TestCase):
    platform = "Darwin arm64"

    @classmethod
    def setUpClass(cls):
        model = ROOT / "platform/with_macho_model.sh"
        if not os.environ.get("MACHORUN") or subprocess.run(["bash", str(model), "true"], capture_output=True).returncode != 0:
            raise unittest.SkipTest("NOT MEASURED: the model of macOS is not here (MACHORUN, YUMI_PLATFORM_TOOLS)")
        cls.user = made() / "mac"
        cls.user.mkdir()
        (cls.user / "tmp").mkdir()
        subprocess.run(["tar", "xzf", str(made() / "one/yumiscript-0.8-macos-arm64.tar.gz")], cwd=cls.user, check=True)          # the line of the page
        cls.runner = ["bash", str(model)]
        cls.env = dict(os.environ, YUMI_MODEL_NO_PROC="1", TMPDIR=str(cls.user / "tmp"), LANG="C")
        cls.uri = "file://" + str(cls.user)

    def native(self, program):
        return subprocess.run([*self.runner, str(program)], capture_output=True, text=True, env=self.env).stdout

    def path(self, file):
        return str(file)

    def test_nothing_is_left_behind(self):
        self.yumiscript("run", "yumiscript-0.8/first.yus")
        (self.user / "native.yus").write_text("import std.web as w\nprint(1)\n")          # goes through a program in the scratch folder
        self.assertEqual(self.yumiscript("run", "native.yus"), (0, "1\n"))
        self.assertEqual([p.name for p in (self.user / "tmp").iterdir() if p.name.endswith((".ybc", ".elf"))], [])


class Windows(FirstDay, unittest.TestCase):
    platform = "Windows x86_64"
    end = ".exe"

    @classmethod
    def setUpClass(cls):
        if tool_wine() is None:
            raise unittest.SkipTest("NOT MEASURED: wine is not prepared (sh platform/fetch_wine.sh)")
        runner, tools = tool_wine()
        cls.user = made() / "windows"
        cls.user.mkdir()
        with zipfile.ZipFile(made() / "one/yumiscript-0.8-windows-x86_64.zip") as z:
            z.extractall(cls.user)
        for program in cls.user.rglob("*.exe"):
            program.chmod(0o755)
        cls.runner = ["sh", str(runner)]
        cls.env = dict(os.environ, YUMI_PLATFORM_TOOLS=tools, YUMI_WINE_PREFIX=str(made() / "prefix"))
        cls.uri = "file:///z%3A" + str(cls.user)

    def native(self, program):
        return subprocess.run([*self.runner, str(program)], capture_output=True, env=self.env).stdout.decode().replace("\r", "")

    def path(self, file):
        return "z:" + str(file).replace("/", "\\")

    def test_paths_with_backslashes(self):
        (self.user / "in").mkdir()
        (self.user / "in/a.yus").write_text("import std.cli as cli\nprint(cli.args())\n")
        self.assertEqual(self.yumiscript("run", "in\\a.yus", "x\\y"), (0, "[x\\y]\n"))
        self.assertEqual(self.yumiscript("run", self.path(self.user / "in/a.yus"), "C:\\q"), (0, "[C:\\q]\n"))
        self.assertEqual(self.yumiscript("build", "in\\a.yus", "-o", "in\\b"), (0, "in/b.exe\n"))

    def test_start_cmd_opens_a_window_that_knows_yumiscript(self):
        """What a double click does, with the keyboard replaced by a pipe; the current folder is another one."""
        file = "Z:" + str(self.user / "yumiscript-0.8/start.cmd").replace("/", "\\")
        for typed in ("yumiscript run first.yus", "yumiscript build first.yus -o mine", "mine"):              # Wine's cmd takes one line of a pipe
            done = subprocess.run([*self.runner, "cmd", "/c", file], input=typed.encode() + b"\r\n", capture_output=True, cwd=self.user, env=self.env, timeout=240)
            said = done.stdout.decode("utf-8").replace("\r", "")
            self.assertIn("  yumiscript run first.yus        первая программа / the first program\n", said)
            self.assertIn("mine.exe\n" if "build" in typed else "Hello! Привет!\n", said)
        self.assertTrue((self.user / "yumiscript-0.8/mine.exe").is_file())


if __name__ == "__main__":
    unittest.main()

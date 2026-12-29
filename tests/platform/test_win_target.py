"""`yumic build --target=x86_64-windows` (selfhost/native/targets/pe/{pe_link,winrt}.yus, codegen.yus, driver.yus): PARTIAL, executed under WINE only, never on Windows.
Checked here:
  * the generated files are current, the import numbers of the two sources agree, every system-call number the runtime uses has an answer in the Windows layer;
  * the image is a well-formed PE32+ file (the independent reader of test_pe.py): imports, address-space randomisation with a relocation directory, no writable code;
  * the Linux target is not affected: the compiler of this tree writes the bytes the seed writes;
  * under Wine (platform/fetch_wine.sh; Wine is a reimplementation of the Windows API, not Windows) the programs of tests/platform/programs print what their Linux builds print:
    values, strings, lists, maps, closures, exceptions, the collector, files, arguments, environment, exit status, time, child processes, TCP, green threads, standard input;
  * what the layer lacks ends the program with a message that names the system call;
  * yumic.exe compiles hello to the same bytes as the Linux compiler, and rebuilds itself identically;
  * the kit for a real Windows computer (platform/make_windows_kit.py) passes its own judge under Wine, and the judge fails when an expectation is changed.
Not measured here: memory exhaustion and unlimited recursion on this target, a real console window, Windows itself.  A skip is not a pass (YUMI_PLATFORM_STRICT=1 fails instead)."""
import os
import signal
from pathlib import Path
import re
import struct
import shutil
import subprocess
import sys
import tempfile
import unittest

from _support import PROGRAMS, ROOT, applicable, build_native, compiler, host_is_linux_x86_64, require
from test_pe import parse, problems, tool_wine

PE = ROOT / "selfhost" / "native" / "targets" / "pe"
WINDOWS = "--target=x86_64-windows"
SAME = ["a64_scalars", "a64_numeric", "a64_strings", "a64_collections", "a64_closures", "a64_exceptions", "a64_gc", "sys_files", "sys_process", "sys_net", "sys_tasks"]
_state = {}


def work():
    if "work" not in _state:
        _state["work"] = tempfile.TemporaryDirectory(prefix="yumiscript-win-target-")
    return Path(_state["work"].name)


def tearDownModule():
    if "work" in _state:
        _state.pop("work").cleanup()


def tree_compiler():
    """selfhost/yumic.yus of this tree, built by the seed (the seed itself may be older than the target)."""
    if "yumic" not in _state:
        out = work() / "yumic-tree"
        done = build_native(ROOT / "selfhost" / "yumic.yus", out)
        assert done.returncode == 0, done.stdout + done.stderr
        _state["yumic"] = out
    return _state["yumic"]


def build(source, output, *flags, exe=None):
    return subprocess.run([str(exe or tree_compiler()), "build", str(source), "-o", str(output), "--profile=v3", *flags], capture_output=True, text=True, cwd=ROOT, timeout=600)


def wine(argv, cwd, data=b"", timeout=300, env=None):
    runner, tools = tool_wine()
    return subprocess.run(["sh", str(runner), *map(str, argv)], input=data, capture_output=True, cwd=cwd, env=dict(os.environ, YUMI_PLATFORM_TOOLS=tools, **(env or {})), timeout=timeout)


class NativeCase(unittest.TestCase):
    def setUp(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, compiler() is not None, "native compiler not found")

    def compiled(self, source, name, *flags):
        out = work() / name
        done = build(source, out, *flags)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return out

    def fresh(self):
        return Path(tempfile.mkdtemp(dir=work()))


class Sources(unittest.TestCase):
    def test_the_embedded_layer_is_current(self):
        done = subprocess.run([sys.executable, str(ROOT / "platform" / "gen_winrt_bundle.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_import_numbers_agree(self):
        link, layer = (PE / "pe_link.yus").read_text(), (PE / "winrt.yus").read_text()
        block = link[link.index("// <imports>"):link.index("// </imports>")]
        names = [n for n in re.findall(r'"([A-Za-z0-9_.]+)"', block) if not n.endswith(".dll")]
        self.assertGreater(len(names), 50)
        numbers = {n: int(v) for n, v in re.findall(r"^let W_(\w+) = (-\d+)$", layer, re.M)}
        self.assertEqual(numbers, {n: -100 - k for k, n in enumerate(names)})
        self.assertEqual(set(re.findall(r"\b[WA]_([A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*)\b", layer)) - set(names), set())

    def test_every_system_call_of_the_runtime_has_an_answer(self):
        used = {}
        for path in sorted((ROOT / "selfhost" / "native" / "rt").glob("*.yus")):
            for line in path.read_text().splitlines():
                for number in re.findall(r"\bsys\((\d+)[,)]", line.split("//")[0]):
                    used.setdefault(int(number), path.name)
        self.assertGreater(len(used), 40)
        layer = (PE / "winrt.yus").read_text()
        body = layer[layer.index("fn win_syscall("):]
        answered = {int(n) for n in re.findall(r"\bn == (\d+)\b", body[:body.index("\n}\n")])}
        self.assertEqual({n: f for n, f in used.items() if n not in answered}, {})


class Image(NativeCase):
    def test_structure(self):
        info = parse(self.compiled(ROOT / "examples" / "hello.yus", "hello.exe", WINDOWS))
        self.assertEqual(problems(info, lld=True), [])
        self.assertEqual([s["name"] for s in info["sections"]], [".text", ".rdata", ".data", ".reloc"])
        self.assertEqual(info["characteristics"], 0x22)
        self.assertEqual(info["dll_chars"], 0x8160, "NX, ASLR (64-bit)")
        self.assertEqual(sorted(info["imports"]), ["ADVAPI32.dll", "KERNEL32.dll", "WS2_32.dll"])
        for s in info["sections"]:
            self.assertFalse(s["flags"] & 0x20000000 and s["flags"] & 0x80000000, s["name"] + " is writable and executable")
        reloc = info["sections"][3]
        self.assertEqual(struct.unpack_from("<III", info["data"], reloc["rawptr"]), (info["sections"][0]["rva"], 12, 0))

    def test_no_system_call_instruction_is_emitted(self):
        exe = self.compiled(ROOT / "examples" / "hello.yus", "hello_nosys.exe", WINDOWS)
        info = parse(exe)
        text = info["sections"][0]
        code = info["data"][text["rawptr"]:text["rawptr"] + text["vsize"]]
        # mov eax, 60 ; syscall (the exit of the Linux _start) must not be there; the same bytes ARE in the Linux build (the check is not vacuous)
        pattern = bytes([0xb8, 60, 0, 0, 0, 0x0f, 0x05])
        self.assertNotIn(pattern, code)
        self.assertIn(pattern, self.compiled(ROOT / "examples" / "hello.yus", "hello_linux").read_bytes())

    def test_other_profiles_are_refused(self):
        for profile in ("--profile=v1", "--profile=v2"):
            done = subprocess.run([str(tree_compiler()), "build", str(ROOT / "examples" / "hello.yus"), "-o", str(work() / "no.exe"), profile, WINDOWS], capture_output=True, text=True)
            self.assertEqual(done.returncode, 1)
            self.assertIn("profile v3 only", done.stdout + done.stderr)


class LinuxUnaffected(NativeCase):
    def test_same_bytes_as_the_seed(self):
        for source in ["examples/hello.yus", "selfhost/yumic.yus", "tests/platform/programs/sys_process.yus", "tests/platform/programs/a64_gc.yus"]:
            for flags in ([], ["--no-opt"]):
                with self.subTest(source=source, flags=flags):
                    a, b = work() / "seed_out", work() / "tree_out"
                    self.assertEqual(build(ROOT / source, a, *flags, exe=compiler()).returncode, 0)
                    self.assertEqual(build(ROOT / source, b, *flags).returncode, 0)
                    self.assertEqual(a.read_bytes(), b.read_bytes())


class UnderWine(NativeCase):
    def setUp(self):
        super().setUp()
        require(self, tool_wine() is not None, "wine is not prepared (sh platform/fetch_wine.sh)")

    def both(self, source, name, args=(), data=b""):
        linux, windows = self.compiled(source, name), self.compiled(source, name + ".exe", WINDOWS)
        a = subprocess.run([str(linux), *args], input=data, capture_output=True, cwd=self.fresh(), timeout=120)
        b = wine([windows, *args], self.fresh(), data)
        return (a.returncode, a.stdout.decode(), a.stderr.decode()), (b.returncode, b.stdout.decode(), b.stderr.decode())

    def test_programs_print_what_the_linux_build_prints(self):
        for source in [ROOT / "examples" / "hello.yus"] + [PROGRAMS / (n + ".yus") for n in SAME]:
            with self.subTest(program=source.stem):
                a, b = self.both(source, source.stem)
                self.assertTrue(a[1])
                self.assertEqual(a, b)

    def test_arguments_and_standard_input(self):
        args = ["a", "b c", 'q"x', "юни", "", "end\\"]
        for data in (b"", "one\nдва\n\nlast".encode(), b"x" * 200000 + b"\n" + b"y\n" * 5000):
            with self.subTest(size=len(data)):
                a, b = self.both(PROGRAMS / "sys_lines.yus", "sys_lines", args, data)
                self.assertEqual(a, b)

    def test_the_language_of_the_person(self):
        """LANG is made from GetUserDefaultLocaleName (Wine here: en-US), unless somebody has set LANG; no console is behind the standard error of this test"""
        source = work() / "language.yus"
        source.write_text('fn behind(n) { try { return files.realpath("/proc/self/fd/" + str(n)) } catch e { return "" } }\nprint(system.getenv("LANG"), behind(2) == "/dev/console")\n', encoding="utf-8")
        exe = self.compiled(source, "language.exe", WINDOWS)
        folder = self.fresh()
        for given, wanted in (("", "en_US.UTF-8 false"), ("set LANG=ru_RU\r\n", "ru_RU false")):
            with self.subTest(given=given):
                (Path(folder) / "t.cmd").write_text("@echo off\r\nset LC_ALL=\r\n" + given + f"Z:{exe}\r\n".replace("/", "\\"), encoding="utf-8")
                self.assertEqual(wine(["cmd", "/c", "t.cmd"], folder).stdout.decode().strip(), wanted)

    def test_missing_parts_are_named(self):
        exe = self.compiled(PROGRAMS / "win_named_limits.yus", "named.exe", WINDOWS)
        done = wine([exe], self.fresh())
        self.assertEqual(done.returncode, 70)
        self.assertEqual(done.stdout.decode().splitlines(), ["before"])
        self.assertEqual(done.stderr.decode(), "YumiScript error: not supported on Windows: system call 59 (a socket as a standard stream of a child process)\n")

    def test_real_paths_of_what_people_write(self):
        done = wine([self.compiled(PROGRAMS / "win_paths.yus", "win_paths.exe", WINDOWS)], self.fresh())
        self.assertEqual(done.stdout.decode().replace("\r", "").splitlines(), ["C:/windows -> /C:/windows", "C:\\windows -> /C:/windows", "/C:/windows -> /C:/windows", "C:/windows/../users -> /C:/users",
                                                                              "c: -> /c:", "C:/not/here -> /C:/not/here", "a\\b -> HERE/a/b", "C:x refused", "\\\\host\\share\\a\\..\\b -> //host/share/b", "//host/share -> //host/share"])

    def home_of_its_own(self):
        """A Windows of this test alone, with the drives D: and E: and the share \\\\host\\share; people without rights can make folders in the root of C: there, as on a real one."""
        if "drives" not in _state:
            prefix = work() / "prefix"
            env = {"YUMI_WINE_PREFIX": str(prefix)}
            wine(["cmd", "/c", "exit 0"], work(), env=env)
            drives = prefix / "dosdevices"
            self.assertTrue((prefix / "drive_c" / "windows" / "system32").is_dir())
            for letter in "de":
                (work() / ("drive_" + letter)).mkdir()
                (drives / (letter + ":")).symlink_to(work() / ("drive_" + letter))
            (work() / "share").mkdir()
            (drives / "unc" / "host").mkdir(parents=True)
            (drives / "unc" / "host" / "share").symlink_to(work() / "share")
            _state["drives"] = (prefix / "drive_c", work() / "drive_d", work() / "drive_e", work() / "share", env)
        return _state["drives"]

    def started(self, path, cases, where="C:\\", program="win_path_list", more=""):
        """What `cases` start in a program that has this PATH and stands in this folder"""
        env = self.home_of_its_own()[-1]
        exe = self.compiled(PROGRAMS / (program + ".yus"), program + ".exe", WINDOWS)
        folder = self.fresh()
        (folder / "cases.txt").write_text("\n".join(cases) + "\n", encoding="utf-8")
        given = f"set PATH={path}\r\n" if path is not None else "set PATH=\r\n"
        shown = "Z:" + str(folder).replace("/", "\\")
        (folder / "t.cmd").write_text(f"@echo off\r\n{where[:2]}\r\ncd {where}\r\n{given}{more}Z:{exe} {shown}\\cases.txt\r\n".replace("/", "\\"), encoding="utf-8")
        done = wine(["cmd", "/c", shown + "\\t.cmd"], folder, env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout.decode().replace("\r", "").splitlines()

    def put(self, *places):
        exe = self.compiled(PROGRAMS / "win_path_list.yus", "win_path_list.exe", WINDOWS)
        for place in places:
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(exe, place)

    def test_a_name_starts_only_what_lies_in_a_folder_of_path(self):
        """PATH is "/C:/tools:/D:/bin" for a program.  Cut at every colon it named \\C, \\tools, \\D and \\bin of the current drive, where anybody can put a program (SEC-43)."""
        c, d, e, share, _ = self.home_of_its_own()
        self.put(c / "tools" / "own.exe", d / "bin" / "openssl.exe", e / "own.exe", e / "a;b" / "semi.exe", share / "bin" / "net.exe", c / "both" / "twice.exe", d / "both" / "twice.exe")
        # the strangers: in the folders that the wrong cuts name, in the current folder, in the folders of the usual PATH of Linux, and beside the relative parts
        for name in ("openssl.exe", "stranger.exe"):
            for place in ("C", "D", "E", "bin", "usr/bin", "near", "x", "work", "work/near"):
                self.put(c / place / name)
            for place in ("C", "D", "bin/near", "work", "work/near", "tools"):
                if name == "stranger.exe": self.put(d / place / name)
            self.put(e / "C" / name, e / "D" / name, c / name)
        long = r"C:\tools;D:\bin;E:\;\\host\share\bin;" + '"E:\\a;b"'
        weak = r".;;near;\near;\x;C:near;C:;D:work;" + long + r";.\near;"
        for path in (long, weak):
            for where in ("C:\\", "C:\\work", "D:\\work", "E:\\"):
                with self.subTest(path=path, where=where):
                    self.assertEqual(self.started(path, ["openssl", "openssl.exe", "own", "semi", "net", "stranger", "stranger.exe"], where),
                                     ["/D:/bin/openssl.exe", "/D:/bin/openssl.exe", "/C:/tools/own.exe", "/E:/a;b/semi.exe", "//host/share/bin/net.exe"] + ["none", "none"])
        with self.subTest("no PATH"):
            self.assertEqual(self.started(None, ["stranger", "openssl"]), ["none", "none"])
        with self.subTest("the order"):
            self.assertEqual(self.started(r"D:\both;C:\both", ["twice"]) + self.started(r"C:\both;D:\both", ["twice"]), ["/D:/both/twice.exe", "/C:/both/twice.exe"])
        with self.subTest("the whole name, and PATH for the child"):
            self.assertEqual(self.started(r"C:\both", [r"D:\both\twice.exe", "D:/both/twice", r"both\twice.exe", "twice|PATH|/D:/both:/C:/both", r"twice|PATH|D:\both;C:\both", r"twice|Path|D:\both", "twice|PATH|D:/both",
                                                          "stranger|PATH|/bin:/usr/bin:bin:"]),
                             ["/D:/both/twice.exe", "/D:/both/twice.exe", "/C:/both/twice.exe", "/D:/both/twice.exe", "/D:/both/twice.exe", "/D:/both/twice.exe", "/D:/both/twice.exe", "none"])
        with self.subTest("PATH as a program and its child see it"):
            told = r"/C:/both:/E:/a\";\"b:/./x:near:/D:.:/C:/z://host/share/bin"
            self.assertEqual(self.started(r'C:\both;"E:\a;b";\x;near;D:;\\?\C:\z;\\host\share\bin', ["itself", r"itself|PATH|C:\a;D:\b"]), [told.replace("\\", ""), "/C:/a:/D:/b"])

    def test_the_tools_look_in_the_same_places(self):
        c, d, _, _, _ = self.home_of_its_own()
        self.put(d / "bin" / "openssl.exe", c / "C" / "openssl.exe", c / "D" / "openssl.exe", c / "C" / "stranger.exe", c / "bin" / "stranger.exe", c / "stranger.exe")
        path = r'C:\tools;.;;near;\bin;\x;C:near;D:;D:\bin;"E:\a;b";\\host\share\bin'
        folders = "/C:/tools|/D:/bin|/E:/a;b|//host/share/bin"
        for more, folder in (("set TEMP=D:\\t\\", "/D:/t"), (r"set TMPDIR=E:\t", "/E:/t"), ("set TEMP=\r\nset TMP=\r\nset USERPROFILE=C:\\users\\ann", "/C:/users/ann"), (r"set TEMP=\\host\share\t", "//host/share/t")):
            with self.subTest(temp=more):
                self.assertEqual(self.started(path, ["-"], program="win_places", more=more + "\r\n"), [folders, "/D:/bin/openssl.exe stranger", folder, "getent"])

    def test_a_program_killed_while_it_ends(self):
        """Wine never says "access denied" here, so this only shows that nothing else broke; the real case needs a real Windows (programs/win_kill.yus)"""
        self.assertEqual(self.both(PROGRAMS / "win_kill.yus", "win_kill"), ((0, "[] []\n", ""), (0, "[] []\n", "")))

    def test_ctrl_c_reaches_a_watcher(self):
        """Wine turns SIGINT of a program's process into Ctrl+C of its console, which calls the console handler of pe_link.yus on a thread of its own."""
        exe = self.compiled(PROGRAMS / "win_signal.yus", "win_signal.exe", WINDOWS)
        runner, tools = tool_wine()
        going = subprocess.Popen(["sh", str(runner), str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=self.fresh(), env=dict(os.environ, YUMI_PLATFORM_TOOLS=tools), start_new_session=True)
        try:
            text = b""
            while b"ready" not in text:
                piece = os.read(going.stdout.fileno(), 4096)
                self.assertTrue(piece, text)
                text += piece
            for entry in Path("/proc").iterdir():
                if entry.name.isdigit():
                    try:
                        if os.getsid(int(entry.name)) == going.pid and b"win_signal.exe" in (entry / "cmdline").read_bytes() and b"wine_run" not in (entry / "cmdline").read_bytes(): os.kill(int(entry.name), signal.SIGINT)
                    except OSError:
                        pass
            text += going.communicate(timeout=60)[0]
        finally:
            going.kill()
            going.wait()
        self.assertEqual(text.decode().replace("\r", "").splitlines(), ["nothing yet: 0 null", "ready", "woken: 1 INT null", "in time: true"])
        self.assertEqual(going.returncode, 0)

    def test_the_compiler_runs_and_rebuilds_itself(self):
        exe = self.compiled(ROOT / "selfhost" / "yumic.yus", "yumic.exe", WINDOWS)
        for source, flags in (("examples/hello.yus", [WINDOWS]), ("examples/hello.yus", []), ("selfhost/yumic.yus", [WINDOWS])):
            with self.subTest(source=source, flags=flags):
                here, there = work() / "by_linux", work() / "by_wine"
                self.assertEqual(build(ROOT / source, here, *flags).returncode, 0)
                done = wine([exe, "build", source, "-o", str(there), "--profile=v3", *flags], ROOT)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""))
                self.assertEqual(here.read_bytes(), there.read_bytes())
        done = wine([exe, "build", "examples\\native\\v3\\modules_basic.yus", "-o", str(work() / "slashes.exe"), "--profile=v3", WINDOWS], ROOT)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""), "imports next to a file named with backslashes")
        bad = self.fresh() / "bad.yus"
        bad.write_text("let x = (\n")
        done = wine([exe, "build", "bad.yus", "-o", "bad.exe", "--profile=v3", WINDOWS], bad.parent)
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"bad.yus:", done.stdout + done.stderr)

    def test_the_kit_passes_its_judge_and_the_judge_can_fail(self):
        out = self.fresh()
        done = subprocess.run([sys.executable, str(ROOT / "platform" / "make_windows_kit.py"), str(out)], capture_output=True, text=True, env=dict(os.environ, YUMIC=str(tree_compiler())), timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        kit = out / "yumiscript-windows-kit"
        self.assertTrue((out / "yumiscript-windows-kit.zip").is_file())
        wine(["cmd", "/c", "RUN_ME.cmd", "auto"], kit)
        report = (kit / "YUMI_RESULT.txt").read_text()
        self.assertIn("RESULT: 43 of 43 checks passed", report)
        self.assertNotIn("FAIL", report)
        self.assertRegex((kit / "YUMI_LINE.txt").read_text(encoding="utf-8"), r"^YUMISCRIPT WINDOWS .+ \| прошло 43, не прошло 0 \| сайт в браузере: нет\n$")
        (kit / "expected" / "hello.out").write_text("something else\n")
        wine(["cmd", "/c", "RUN_ME.cmd", "auto"], kit)
        report = (kit / "YUMI_RESULT.txt").read_text()
        self.assertIn("FAIL  hello: out", report)
        self.assertIn("RESULT: 42 of 43 checks passed", report)
        # an antivirus took a program away: the line comes and names it; it took the judge: a person reads what to do
        (kit / "bin" / "a64_gc.exe").unlink()
        wine(["cmd", "/c", "RUN_ME.cmd", "auto"], kit)
        self.assertIn("a64_gc: exit status", (kit / "YUMI_LINE.txt").read_text(encoding="utf-8"))
        (kit / "bin" / "kit_check.exe").unlink()
        said = wine(["cmd", "/c", "RUN_ME.cmd", "auto"], kit).stdout
        self.assertIn("Проверка не дошла до конца", said.decode("utf-8", "replace"))
        self.assertFalse((kit / "YUMI_LINE.txt").exists())
        # a double click inside the archive starts the script without its folder
        alone = self.fresh()
        shutil.copy(kit / "RUN_ME.cmd", alone)
        self.assertIn(b"Unpack the archive first", wine(["cmd", "/c", "RUN_ME.cmd"], alone).stdout)
        self.assertEqual([f.name for f in alone.iterdir()], ["RUN_ME.cmd"])


if __name__ == "__main__":
    unittest.main()

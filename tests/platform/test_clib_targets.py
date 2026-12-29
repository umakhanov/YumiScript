"""std.clib (docs/yep/YEP-0019-c-libraries.md) away from Linux x86-64 with glibc: the same source calls C libraries by the rules of every target.

  * Linux ARM64: SQLite of Alpine under qemu-aarch64, started by the loader of musl; the same file has the name of glibc's loader in it (its tests need a glibc for ARM64: NOT RUN here);
  * Linux x86-64 with musl: the program that glibc starts, started by the loader of musl;
  * Windows x86-64: msvcrt.dll under Wine (Wine has no winsqlite3.dll; YUMI_TEST_SQLITE_DLL names a sqlite3.dll to try);
  * macOS ARM64: a library of the model machorun.c, also arguments on the stack, which take only their own size there.  Not macOS.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from _support import PROGRAMS, TOOLS, applicable, build_native, host_is_linux_x86_64, require, tool
from test_macos_target import model
from test_pe import tool_wine

SQLITE = ["0", "0", "0 0 0 0", "100", "1099511627777 2.5 AB щ 3", "[0, 1, 255]", '1 near "SELEC": syntax error']


class Targets(unittest.TestCase):
    def setUp(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        folder = tempfile.TemporaryDirectory(prefix="clib-targets-")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)

    def built(self, name, target):
        out = self.dir / (name + "-" + target)
        done = build_native(PROGRAMS / (name + ".yus"), out, "--target=" + target)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return str(out)

    def lines(self, argv, **more):
        done = subprocess.run([str(a) for a in argv], capture_output=True, text=True, encoding="utf-8", timeout=120, **more)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout.replace("\r", "").splitlines()

    def alpine(self, processor):
        root = TOOLS / ("alpine-" + processor)
        loader = root / "lib" / ("ld-musl-%s.so.1" % processor)
        require(self, loader.is_file() and (root / "usr/lib/libsqlite3.so.0").exists(), "no Alpine with SQLite for " + processor)
        return root, loader

    def test_linux_arm64(self):
        root, loader = self.alpine("aarch64")
        qemu = tool("qemu-aarch64-static")
        require(self, qemu is not None, "qemu-aarch64-static not found")
        exe = self.built("clib_sqlite", "aarch64-linux")
        got = self.lines([qemu, "-E", "LD_LIBRARY_PATH=%s/usr/lib" % root, loader, exe, "libsqlite3.so.0"])
        self.assertEqual(got[2:], SQLITE)
        self.assertTrue(got[0].startswith("Linux"), got)

    def test_linux_x86_64_with_musl(self):
        root, loader = self.alpine("x86_64")
        got = self.lines([loader, self.built("clib_sqlite", "x86_64-linux"), "libsqlite3.so.0"], env={"LD_LIBRARY_PATH": "%s/usr/lib" % root})
        self.assertEqual(got[2:], SQLITE)

    def wine(self, exe, *args):
        require(self, tool_wine() is not None, "wine is not prepared")
        runner, tools = tool_wine()
        return self.lines(["sh", runner, exe, *args], cwd=self.dir, env=dict(os.environ, YUMI_PLATFORM_TOOLS=tools))

    def test_windows(self):
        got = self.wine(self.built("clib_msvcrt", "x86_64-windows"))
        self.assertEqual(got[0], "0.8775825618903728 1024.0 7 6")
        self.assertEqual(bytes(eval(got[1])), b"1 2.50 3 4.5 5 6 end")                    # a function with `...` finds its doubles
        self.assertIn("there is no library nothing_here", got[2])
        self.assertEqual(got[3], "true false")

    def test_windows_with_a_sqlite_dll(self):
        dll = os.environ.get("YUMI_TEST_SQLITE_DLL")
        require(self, dll is not None, "YUMI_TEST_SQLITE_DLL names no sqlite3.dll")
        (self.dir / "sqlite3.dll").write_bytes(Path(dll).read_bytes())
        self.assertEqual(self.wine(self.built("clib_sqlite", "x86_64-windows"), "sqlite3.dll")[2:], SQLITE)

    def test_the_sqlite_helper_of_windows(self):
        """the whole helper over winsqlite3.dll in the system folder of a Wine of its own (the DLL of sqlite.org stands for the one of Windows)"""
        dll = os.environ.get("YUMI_TEST_SQLITE_DLL")
        require(self, dll is not None, "YUMI_TEST_SQLITE_DLL names no sqlite3.dll")
        require(self, tool_wine() is not None, "wine is not prepared")
        folder = self.dir / "prefix/drive_c/windows/system32"
        folder.mkdir(parents=True)
        (folder / "winsqlite3.dll").write_bytes(Path(dll).read_bytes())
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(build_native(root / "selfhost/helpers/yhp_sqlite_lib.yus", self.dir / "yhp-sqlite-lib.exe", "--target=x86_64-windows").returncode, 0)
        runner, tools = tool_wine()
        asked = ["open\t:memory:", "exec\tcreate table t(a, b)", "exec\tinsert into t values(?, ?)\ttaщ\\n\\0z\tx00ff", "query\tselect *, 1.5 as c, null as d from t", "query\tselect nope", "close"]
        done = subprocess.run(["sh", runner, str(self.dir / "yhp-sqlite-lib.exe")], input="".join("%d\t%s\n" % (n, a) for n, a in enumerate(asked, 1)), cwd=self.dir, capture_output=True, text=True,
                              encoding="utf-8", timeout=120, env=dict(os.environ, YUMI_PLATFORM_TOOLS=tools, YUMI_WINE_PREFIX=str(self.dir / "prefix")))
        said = done.stdout.replace("\r", "").splitlines()
        self.assertRegex(said[0], r"^HELLO\tyhp-sqlite\tYHP1\tsqlite 3\.\d+\.\d+ \(system library\)$")
        self.assertEqual(said[1:], ["1\tok", "2\tok\t0\t0", "3\tok\t1\t1", "4\tcols\ta\tb\tc\td", "4\trow\ttaщ\\n\\0z\tx00ff\tf1.5\tn", "4\tok\t1", "5\terr\t1\tno such column: nope", "6\tok"])

    def test_windows_does_not_take_a_planted_dll(self):
        """a DLL named without a folder: the one of the system first, then the one beside the program, never one from the current folder; the SQLite helper takes that of the system only"""
        require(self, tool_wine() is not None, "wine is not prepared")
        some = next(Path(tool_wine()[1]).parent.glob("wine/root/usr/lib/*/wine/x86_64-windows/version.dll"), None)
        require(self, some is not None, "no DLL of Wine to plant")
        source, home, here = self.dir / "open.yus", self.dir / "home", self.dir / "here"
        source.write_text('import std.clib\nimport std.cli\nfor name in cli.args() { try { clib.open(name)\n print("opened") } catch e { print("not") } }\n')
        home.mkdir()
        here.mkdir()
        self.assertEqual(build_native(source, home / "open.exe", "--target=x86_64-windows").returncode, 0)
        (here / "stranger.dll").write_bytes(some.read_bytes())
        (home / "friend.dll").write_bytes(some.read_bytes())
        # version.dll beside the program is no DLL at all: that of the system is taken
        (home / "version.dll").write_text("no DLL")
        (here / "version.dll").write_text("no DLL")
        runner, tools = tool_wine()
        env = dict(os.environ, YUMI_PLATFORM_TOOLS=tools)
        ask = lambda *args: self.lines(["sh", runner, *args], cwd=here, env=env)
        self.assertEqual(ask(str(home / "open.exe"), "stranger.dll", "stranger", "friend.dll", "version.dll", "./stranger.dll"), ["not", "not", "opened", "opened", "opened"])
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(build_native(root / "selfhost/helpers/yhp_sqlite_lib.yus", home / "yhp-sqlite-lib.exe", "--target=x86_64-windows").returncode, 0)
        for folder in (home, here):
            for name in ("winsqlite3.dll", "sqlite3.dll"):
                (folder / name).write_bytes(some.read_bytes())
        done = subprocess.run(["sh", runner, str(home / "yhp-sqlite-lib.exe")], cwd=here, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.stdout.split("\n")[0].strip(), "HELLO\tyhp-sqlite\tYHP1\tnone", done.stdout + done.stderr)       # Wine has none

    def test_macos_in_the_model(self):
        qemu = tool("qemu-aarch64-static")
        require(self, qemu is not None and tool("clang") is not None, "qemu-aarch64-static or clang not found")
        got = self.lines([qemu, model(), self.built("clib_model", "aarch64-macos"), "clib_model"])
        self.assertEqual(got[:5], ["hello, мир", "204", "1701.0", "-2929958", "true false"])
        self.assertIn("/usr/lib/libnothing.dylib", got[5])


if __name__ == "__main__":
    unittest.main()

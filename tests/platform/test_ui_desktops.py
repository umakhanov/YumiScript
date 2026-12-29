"""The window of a std.ui program on Windows, macOS and Linux without WebKitGTK (selfhost/std/_ui_desktop.yus, _ui_host.yus).

NEITHER Windows NOR macOS is used here.  Checked:
  * the answers of _ui_desktop.yus for every desktop: directories, browsers, commands that open an address or show a message;
  * `yumiscript build --desktop --target=...`: a Windows program without a console window (subsystem 2 in the PE header), a Mach-O file, an ELF file for ARM64;
  * a stand-in browser (tests/fixtures/ui/stand_in_browser.yus) is found where the real one is installed, gets the page and the first event, and when it ends the program ends
    with its status and removes the browser's directory: on Linux, the Windows program under Wine with `msedge.exe` under Program Files (x86), the macOS program under the model
    of tests/platform/programs/machorun.c with `Google Chrome.app`;
  * macOS without such a browser: the page goes to /usr/bin/open (a stand-in), and the program ends by itself after the page has gone.
Not measured: Edge, Chrome or Safari themselves on those systems.  A skip is not a pass (YUMI_PLATFORM_STRICT=1 fails instead)."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import unittest

from _support import PROGRAMS, ROOT, TOOLS, applicable, build_native, compiler, host_is_linux_x86_64, require, tool
from test_pe import tool_wine

FIXTURES = ROOT / "tests" / "fixtures" / "ui"
_state = {}


def setUpModule():
    if not host_is_linux_x86_64() or compiler() is None:
        raise unittest.SkipTest("needs the native compiler on Linux x86-64")
    _state["dir"] = tempfile.TemporaryDirectory(prefix="yumiscript-desktops-")
    unittest.addModuleCleanup(_state["dir"].cleanup)
    made = build_native(ROOT / "selfhost/cli/yumiscript.yus", work() / "yumiscript")
    assert made.returncode == 0, made.stdout + made.stderr


def work():
    return Path(_state["dir"].name)


def program(target):
    out = work() / ("notes-" + target + (".exe" if "windows" in target else ""))
    if not out.exists():
        env = dict(os.environ, YUMI_YUMIC=str(compiler()))
        r = subprocess.run([work() / "yumiscript", "build", ROOT / "examples/ui/notes.yus", "--desktop", f"--target={target}", "-o", out], capture_output=True, text=True, env=env, timeout=300)
        assert r.returncode == 0, r.stdout + r.stderr
    return out


def stand_in(place, *flags):
    place.parent.mkdir(parents=True, exist_ok=True)
    r = build_native(FIXTURES / "stand_in_browser.yus", place, *flags)
    assert r.returncode == 0, r.stdout + r.stderr
    return place.parent / "stand_in.json"


class Rules(unittest.TestCase):
    def test_the_answers_for_every_desktop(self):
        self.assertEqual(build_native(FIXTURES / "desktop_rules.yus", work() / "rules").returncode, 0)
        r = subprocess.run([work() / "rules"], capture_output=True, text=True, timeout=30)
        linux, bare, windows, mac = map(json.loads, r.stdout.splitlines())
        self.assertEqual((linux["data"], bare["data"]), ("/home/ann/.local/share", "/tmp/.local/share"))
        self.assertEqual(linux["browsers"][:2], ["/usr/bin/google-chrome", "/opt/b/google-chrome"])
        self.assertEqual((windows["home"], windows["data"], windows["temporary"][0]), ("C:/Users/Ann", "C:/Users/Ann/AppData/Roaming", "C:/Users/Ann/AppData/Local"))
        self.assertEqual(windows["browsers"][0], "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
        self.assertLess(max(i for i, b in enumerate(windows["browsers"]) if "msedge" in b), min(i for i, b in enumerate(windows["browsers"]) if "chrome.exe" in b))
        self.assertEqual(windows["openers"], [["C:/Windows/System32/rundll32.exe", "url.dll,FileProtocolHandler", "https://example.org/?a=1&b=2"]])
        self.assertEqual(windows["messengers"], [])
        self.assertEqual((mac["data"], mac["openers"]), ("/Users/ann/Library/Application Support", [["/usr/bin/open", "https://example.org/?a=1&b=2"]]))
        self.assertIn("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", mac["browsers"])
        # the user's text is an argument of the script and never part of it
        self.assertEqual(mac["messengers"][0][-3:], ["--", "Tea", 'it\'s "ready"'])
        self.assertFalse(any("ready" in word for word in mac["messengers"][0][:-1]))


class Builds(unittest.TestCase):
    def test_a_windows_program_has_no_console(self):
        data = program("x86_64-windows").read_bytes()
        pe = struct.unpack_from("<I", data, 60)[0]
        self.assertEqual((data[:2], data[pe:pe + 4], struct.unpack_from("<H", data, pe + 24 + 68)[0]), (b"MZ", b"PE\0\0", 2))

    def test_the_other_targets(self):
        self.assertEqual(program("aarch64-macos").read_bytes()[:8], bytes.fromhex("cffaedfe0c000001"))
        elf = program("aarch64-linux").read_bytes()
        self.assertEqual((elf[:4], struct.unpack_from("<H", elf, 18)[0]), (b"\x7fELF", 183))

    def test_a_target_goes_with_desktop_only(self):
        r = subprocess.run([work() / "yumiscript", "build", ROOT / "examples/ui/notes.yus", "--web", "--target=aarch64-linux", "-o", work() / "x.html"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("--target= names the system of a program: it goes with --desktop or alone, not with --web", r.stderr)


class StandIns(unittest.TestCase):
    def seen(self, log):
        self.assertTrue(log.is_file(), "the browser was not started")
        said = json.loads(log.read_text())
        self.assertEqual((said["status"], said["page"], said["started"]), (200, True, 200), said["answer"])
        self.assertIn("Notes", said["answer"])
        self.assertEqual(said["flags"], ["--no-first-run", "--no-default-browser-check"])
        return said

    def test_linux(self):
        home = Path(tempfile.mkdtemp(dir=work()))
        log = stand_in(home / "bin" / "google-chrome")
        env = {"HOME": str(home), "PATH": str(home / "bin"), "YUMI_UI_BROWSER": str(home / "bin" / "google-chrome"), "LC_ALL": "C.UTF-8"}
        # ARM64 has no window of its own yet, on x86-64 a machine with WebKitGTK would open that one: the named browser is for both only the second choice
        if list(Path("/usr/lib/x86_64-linux-gnu").glob("libwebkit2gtk-4.1.so.0")):
            self.skipTest("WebKitGTK is installed here")
        r = subprocess.run([program("x86_64-linux")], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        said = self.seen(log)
        self.assertFalse(Path(said["profile"]).parent.exists(), "the browser's directory is still there")

    def test_a_browser_that_does_not_start(self):
        home = Path(tempfile.mkdtemp(dir=work()))
        if list(Path("/usr/lib/x86_64-linux-gnu").glob("libwebkit2gtk-4.1.so.0")):
            self.skipTest("WebKitGTK is installed here")
        r = subprocess.run([program("x86_64-linux")], capture_output=True, text=True, env={"HOME": str(home), "YUMI_UI_BROWSER": "/no/such"}, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("YumiScript error: no window: the browser /no/such does not start", r.stdout)
        self.assertEqual(list((home / ".cache").iterdir()), [])

    def test_windows_under_wine(self):
        require(self, tool_wine() is not None, "wine is not prepared (sh platform/fetch_wine.sh)")
        runner, tools = tool_wine()
        prefix = work() / "wine-prefix"
        log = stand_in(prefix / "drive_c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "--target=x86_64-windows")
        env = dict(os.environ, YUMI_PLATFORM_TOOLS=str(tools), YUMI_WINE_PREFIX=str(prefix))
        r = subprocess.run(["sh", str(runner), str(program("x86_64-windows"))], capture_output=True, env=env, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        said = self.seen(log)
        left = [p for p in prefix.glob("drive_c/users/*/AppData/Local/yumiscript-*")]
        self.assertEqual(left, [], said["profile"])

    def model(self, *command, env):
        qemu = tool("qemu-aarch64-static")
        clang = shutil.which("clang")
        require(self, qemu and clang and shutil.which("ld.lld"), "clang, lld or qemu-aarch64-static is not there")
        machorun = work() / "machorun"
        if not machorun.exists():
            made = subprocess.run([clang, "--target=aarch64-linux-gnu", "-static", "-nostdlib", "-ffreestanding", "-O1", "-fno-stack-protector", "-fuse-ld=lld", str(PROGRAMS / "machorun.c"), "-o", str(machorun)], capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr)
        probe = subprocess.run(["sh", str(ROOT / "platform/with_macho_model.sh"), "true"], capture_output=True, env=dict(os.environ, MACHORUN=str(machorun)))
        require(self, probe.returncode == 0, "no private binfmt_misc here")
        full = dict(env, MACHORUN=str(machorun), YUMI_PLATFORM_TOOLS=str(TOOLS), PATH="/usr/sbin:/usr/bin:/sbin:/bin", LC_ALL="C.UTF-8")
        return subprocess.run(["sh", str(ROOT / "platform/with_macho_model.sh"), *map(str, command)], capture_output=True, text=True, env=full, timeout=300)

    def test_macos_under_the_model(self):
        home = Path(tempfile.mkdtemp(dir=work()))
        log = stand_in(home / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        r = self.model(program("aarch64-macos"), env={"HOME": str(home)})
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        said = self.seen(log)
        self.assertIn("/Library/Caches/yumiscript-", said["profile"])
        self.assertFalse(Path(said["profile"]).parent.exists())

    def test_macos_with_the_users_own_browser(self):
        home = Path(tempfile.mkdtemp(dir=work()))
        log = stand_in(home / "real" / "browser")
        (home / "bin").mkdir()
        (home / "bin" / "open").write_text(f'#!/bin/sh\nexec "{home}/real/browser" "--app=$1" "--user-data-dir={home}/profile" --no-first-run --no-default-browser-check\n')
        (home / "bin" / "open").chmod(0o755)
        t = time.monotonic()
        r = self.model("sh", "-c", 'mount -t overlay overlay -o "lowerdir=$1:/usr/bin" /usr/bin && exec "$2"', "sh", home / "bin", program("aarch64-macos"), env={"HOME": str(home)})
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        self.seen(log)
        self.assertGreater(time.monotonic() - t, 5)
        self.assertEqual(list((home / "Library/Caches").iterdir()), [])


if __name__ == "__main__":
    unittest.main()

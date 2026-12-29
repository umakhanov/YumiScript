"""std.files.append_text / append_bytes: the same results, rights and error texts on the reference, natively, on the YumiScript and the Rust virtual machine and on Linux ARM64.

Run:  cd tests && YUMI_RUST_SOURCE=... PYTHONPATH=$PWD/.. python3 -m unittest test_files_append        (YUMI_RUST_SOURCE: a `yumiscript` built from native_runtime/ of this tree)
Windows: tests/platform/programs/sys_files.yus under Wine (tests/platform/test_win_target.py)."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest

from test_native_closures import ClosureCase

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap/yumic-seed"
PROGRAM = '''import std.files as files
files.append_text("new.txt", "one\\n")
files.append_text("new.txt", "")
files.append_text("new.txt", "два ☃\\n")
files.append_bytes("new.txt", [51, 10])
files.append_bytes("new.txt", [])
print(files.read_text("new.txt"))
files.append_bytes("bytes.bin", [0, 255, 13, 10])
files.append_bytes("bytes.bin", [128])
print(files.read_bytes("bytes.bin"))
files.write_text("kept.txt", "a")
files.append_text("kept.txt", "b")
files.write_text("kept.txt", files.read_text("kept.txt") + "c")
files.append_text("./kept.txt", "d")
print(files.read_text("kept.txt"))
files.append_text("link.txt", "through the link")
print(files.read_text("target.txt"))
files.append_text("fifo", "into the pipe\\n")
for case in range(8) {
    try {
        if case == 0 { files.append_text("nowhere/x.txt", "x") }
        if case == 1 { files.append_text("folder", "x") }
        if case == 2 { files.append_text("new.txt/x", "x") }
        if case == 3 { files.append_text("new.txt", 5) }
        if case == 4 { files.append_bytes("new.txt", [1, 256]) }
        if case == 5 { files.append_bytes("new.txt", "text") }
        if case == 6 { files.append_text("a\\x00b", "x") }
        if case == 7 { files.append_bytes("nowhere/x.txt", [1]) }
        print(case, "no error")
    } catch e { print(case, e) }
}
print(files.read_text("new.txt"))
'''
EXPECTED = '''one
два ☃
3

[0, 255, 13, 10, 128]
abcd
old through the link
0 AT21:24: std.files.append_text: [Errno 2] No such file or directory: 'nowhere/x.txt'
1 AT22:24: std.files.append_text: [Errno 21] Is a directory: 'folder'
2 AT23:24: std.files.append_text: [Errno 20] Not a directory: 'new.txt/x'
3 AT24:24: std.files.append_text: expected text
4 AT25:24: std.files.append_bytes: expected list of bytes (integers in 0..255)
5 AT26:24: std.files.append_bytes: expected list of bytes (integers in 0..255)
6 AT27:24: std.files.append_text: embedded null byte
7 AT28:24: std.files.append_bytes: [Errno 2] No such file or directory: 'nowhere/x.txt'
one
два ☃
3

'''


class Append(ClosureCase):
    maxDiff = None

    def scene(self, command, env=None):
        """run `command` in a folder with a link, a folder and a pipe; its output with every "FILE:" as AT, and what came out of the pipe"""
        folder = Path(tempfile.mkdtemp(dir=self.tmp))
        (folder / "target.txt").write_text("old ")
        (folder / "link.txt").symlink_to("target.txt")
        (folder / "folder").mkdir()
        os.mkfifo(folder / "fifo")
        got = []
        reader = threading.Thread(target=lambda: got.append((folder / "fifo").read_bytes()), daemon=True)
        reader.start()
        done = subprocess.run([str(c) for c in command], capture_output=True, text=True, cwd=folder, timeout=120, env=env)
        reader.join(20)
        self.assertEqual((done.returncode, got), (0, [b"into the pipe\n"]), done.stdout + done.stderr)
        self.assertTrue(stat.S_ISFIFO((folder / "fifo").stat().st_mode), "the pipe is still a pipe")
        self.assertTrue((folder / "link.txt").is_symlink(), "the link is still a link")
        self.assertEqual(stat.S_IMODE((folder / "new.txt").stat().st_mode), stat.S_IMODE((folder / "kept.txt").stat().st_mode), "the rights of write_text")
        self.assertEqual(stat.S_IMODE((folder / "new.txt").stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["bytes.bin", "fifo", "folder", "kept.txt", "link.txt", "new.txt", "target.txt"])
        import re
        return re.sub(r"(?m)^(\d) \S*?append\.yus:", r"\1 AT", done.stdout)

    def test_every_executor(self):
        source = self.snippet(PROGRAM, "append")
        code, binary = self.tmp / "append.ybc", self.build_v3(source, "append-native")
        subprocess.run([SEED, "compile", source, "-o", code], check=True, capture_output=True)
        self.assertEqual(self.scene([sys.executable, ROOT / "yumiscript.py", "run", source]), EXPECTED, "the reference")
        self.assertEqual(self.scene([sys.executable, ROOT / "yumiscript.py", "run", code]), EXPECTED, "its bytecode machine")
        self.assertEqual(self.scene([binary], env={}), EXPECTED, "native")
        self.assertEqual(self.scene([binary], env={"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}), EXPECTED, "native, with the collector at every third allocation")
        self.assertEqual(self.scene([self.build_v3(ROOT / "selfhost/vm/yumiscript_vm.yus", "yumiscript-vm"), code]), EXPECTED, "the YumiScript virtual machine")

    def test_rust(self):
        rust = os.environ.get("YUMI_RUST_SOURCE")
        if not rust:
            self.skipTest("YUMI_RUST_SOURCE is not set")
        self.assertEqual(self.scene([rust, "run", self.snippet(PROGRAM, "append")]), EXPECTED)

    def test_arm64(self):
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        if not qemu:
            self.skipTest("no qemu-aarch64")
        out = self.tmp / "append.a64"
        subprocess.run([SEED, "build", self.snippet(PROGRAM, "append"), "-o", out, "--profile=v3", "--target=aarch64-linux"], check=True, capture_output=True)
        self.assertEqual(self.scene([qemu, out]), EXPECTED)

    def test_two_programs_that_append_lose_nothing(self):
        source = self.snippet('import std.files as files\nimport std.cli as cli\nlet who = cli.args()[1]\nfor i in range(400) { files.append_text(cli.args()[0], who * 50 + "\\n") }\n', "many")
        binary, log = self.build_v3(source, "many"), self.tmp / "many.log"
        running = [subprocess.Popen([str(binary), str(log), who]) for who in "abcd"]
        self.assertEqual([p.wait(60) for p in running], [0] * 4)
        self.assertEqual(sorted(log.read_text().splitlines()), sorted(who * 50 for who in "abcd" for _ in range(400)))


if __name__ == "__main__":
    unittest.main()

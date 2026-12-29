"""Round 4: the Windows runtime layer (selfhost/native/targets/pe/winlayer.yus, demos in winrt_main.yus): PARTIAL, never executed on Windows.
Checked here:
  * the structure of heapdemo.exe and catdemo.exe with the independent reader of test_pe.py (seven kernel32 imports, alignments, no W+X section);
  * both RUN under Wine (NOT Windows; platform/fetch_wine.sh): heapdemo allocates with HeapAlloc, computes in that memory, prints 285 through WriteFile and exits 0;
    catdemo reads standard input with ReadFile into a HeapAlloc'd buffer and echoes it with a byte count: empty input, text, binary bytes, and more input than the
    buffer holds (4096 are kept);
  * the generator run by the Python reference and as a native ELF writes identical bytes; platform/verify_pe_on_windows.ps1 embeds exactly these files.
Needs the same tools as test_pe.py (Wine from platform/fetch_wine.sh for the run tests; a skip is not a pass, YUMI_PLATFORM_STRICT=1 fails instead)."""
import base64
import hashlib
import subprocess
import sys
import tempfile
import unittest
import os
from pathlib import Path

from _support import ROOT, applicable, build_native, compiler, host_is_linux_x86_64, require
from test_pe import parse, problems, tool_wine

TARGET = ROOT / "selfhost" / "native" / "targets" / "pe"
_state = {}


def generated():
    if "dir" not in _state:
        out = Path(tempfile.mkdtemp(prefix="yumiscript-winrt-"))
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(TARGET / "winrt_main.yus"), "--", str(out)], capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr
        _state["dir"] = out
    return _state["dir"]


def run_wine(path, data=b""):
    runner, tools = tool_wine()
    env = dict(os.environ, YUMI_PLATFORM_TOOLS=tools)
    return subprocess.run(["sh", str(runner), str(path)], input=data, capture_output=True, env=env, timeout=300)


class Structure(unittest.TestCase):
    def test_both_demos_are_well_formed_pe_files(self):
        for name in ("heapdemo.exe", "catdemo.exe"):
            info = parse(generated() / name)
            self.assertEqual(problems(info), [], name)
            self.assertEqual(info["imports"], {"KERNEL32.dll": ["ExitProcess", "GetStdHandle", "WriteFile", "ReadFile", "GetProcessHeap", "HeapAlloc", "HeapFree"]})
            self.assertEqual([s["name"] for s in info["sections"]], [".text", ".rdata", ".data"])


class RunUnderWine(unittest.TestCase):
    def setUp(self):
        require(self, tool_wine() is not None, "wine is not prepared (sh platform/fetch_wine.sh)")

    def test_heapdemo(self):
        done = run_wine(generated() / "heapdemo.exe")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, b"sum of squares 0..9 = 285\r\n")

    def test_catdemo_echoes_what_it_reads(self):
        exe = generated() / "catdemo.exe"
        done = run_wine(exe, b"")
        self.assertEqual((done.returncode, done.stdout), (0, b"\r\n0 bytes\r\n"))
        done = run_wine(exe, b"hello wine\nline two")
        self.assertEqual((done.returncode, done.stdout), (0, b"hello wine\nline two\r\n19 bytes\r\n"))
        binary = bytes(range(256)) * 3
        done = run_wine(exe, binary)
        self.assertEqual((done.returncode, done.stdout), (0, binary + b"\r\n768 bytes\r\n"))

    def test_catdemo_keeps_at_most_the_buffer(self):
        data = bytes((i * 7) % 251 for i in range(6000))
        done = run_wine(generated() / "catdemo.exe", data)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout, data[:4096] + b"\r\n4096 bytes\r\n")

    def test_a_damaged_heapdemo_does_not_print_the_sum(self):
        good = (generated() / "heapdemo.exe").read_bytes()
        broken = bytearray(good)
        info = parse(generated() / "heapdemo.exe")
        # turn the comparison constant 285 (imm32 0x0000011d) into 286: the program must then exit with status 1 (negative control: the status check is not vacuous)
        at = bytes(broken).find(bytes([0x81, 0xfd, 0x1d, 0x01, 0x00, 0x00]))
        if at < 0:
            at = bytes(broken).find(bytes([0x1d, 0x01, 0x00, 0x00]))
        self.assertGreater(at, 0, "the comparison constant was not found")
        pos = bytes(broken).find(bytes([0x1d, 0x01, 0x00, 0x00]), at)
        broken[pos] = 0x1e
        path = Path(tempfile.mkdtemp(prefix="yumiscript-winrt-bad-")) / "heapdemo_bad.exe"
        path.write_bytes(bytes(broken))
        done = run_wine(path)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, b"sum of squares 0..9 = 285\r\n")


class Generator(unittest.TestCase):
    def test_native_generator_writes_the_same_bytes_as_the_reference(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, compiler() is not None, "native compiler not found")
        work = Path(tempfile.mkdtemp(prefix="yumiscript-winrt-gen-"))
        gen = work / "winrt_gen"
        done = build_native(TARGET / "winrt_main.yus", gen)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = work / "native"
        out.mkdir()
        run = subprocess.run([str(gen), str(out)], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        for name in ("heapdemo.exe", "catdemo.exe"):
            self.assertEqual((out / name).read_bytes(), (generated() / name).read_bytes(), name)

    def test_the_windows_script_embeds_exactly_these_files(self):
        script = (ROOT / "platform" / "verify_pe_on_windows.ps1").read_text()
        for name in ("heapdemo.exe", "catdemo.exe"):
            data = (generated() / name).read_bytes()
            self.assertIn(base64.b64encode(data).decode(), script, name + " is out of date: python3 platform/make_verify_pe.py")
            self.assertIn(hashlib.sha256(data).hexdigest(), script)
        self.assertIn("11 of 11 checks", script)


if __name__ == "__main__":
    unittest.main()

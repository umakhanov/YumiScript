"""Measured Linux ABI differences between x86-64 and AArch64 that the native runtime (selfhost/native/rt/sys.yus, proc.yus, net.yus) hard-codes.

programs/abi_probe.c is built twice with clang (freestanding, raw system calls, no libc): for x86-64 (run natively) and for AArch64 (run under
qemu-aarch64 user-mode emulation).  The assertions are the facts docs/PLATFORMS.md uses for its effort estimate; if one changes, the document is wrong.
Needs clang with both backends, ld.lld and, for the AArch64 half, qemu-aarch64-static.
"""
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import unittest

from _support import PROGRAMS, applicable, host_is_linux_x86_64, llvm_tool, require, tool


class AbiDifferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="yumiscript-abi-"))
        data = cls.work / "d"
        data.mkdir()
        (data / "file").write_text("x")
        os.chmod(data / "file", 0o640)
        os.symlink("file", data / "link")
        cls.data = data

    def probe(self, target, runner):
        clang = llvm_tool("clang")
        require(self, clang is not None and llvm_tool("ld.lld") is not None, "clang and ld.lld needed")
        exe = self.work / target
        built = subprocess.run([clang, f"--target={target}-linux-gnu", "-O1", "-static", "-nostdlib", "-fuse-ld=lld", "-ffreestanding", "-fno-stack-protector",
                                f'-DDIR="{self.data}"', str(PROGRAMS / "abi_probe.c"), "-o", str(exe)], capture_output=True, text=True)
        if built.returncode != 0 and ("unable to find" in built.stderr or "No available targets" in built.stderr):
            self.skipTest("clang cannot target " + target)
        self.assertEqual(built.returncode, 0, built.stderr)
        done = subprocess.run([*runner, str(exe)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_x86_64_numbering_used_by_the_runtime(self):
        applicable(self, host_is_linux_x86_64(), "runs the x86-64 probe natively")
        out = self.probe("x86_64", [])
        self.assertIn("st_mode (0100640) at offset 24", out)               # rt_stat_mode reads ld(buf, 24)
        self.assertIn("open(symlink, 0x20000) = -40 (refused)", out)       # O_TEMP = 655553 contains 0x20000 = O_NOFOLLOW
        self.assertIn("open(symlink, 0x8000)  = 3 (followed the link)", out)

    def test_aarch64_numbering_differs(self):
        qemu = tool("qemu-aarch64-static")
        require(self, qemu is not None or platform.machine() in ("aarch64", "arm64"), "qemu-aarch64-static needed")
        out = self.probe("aarch64", [qemu] if qemu and platform.machine() not in ("aarch64", "arm64") else [])
        self.assertIn("st_mode (0100640) at offset 16", out)
        self.assertIn("open(symlink, 0x20000) = 3 (followed the link)", out)    # 0x20000 is O_LARGEFILE there: the atomic write would follow links
        self.assertIn("open(symlink, 0x8000)  = -40 (refused)", out)


if __name__ == "__main__":
    unittest.main()

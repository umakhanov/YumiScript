"""Programs for aarch64-linux at the addresses of a real ARM64 machine.  Linux gives a program there addresses up to 2 ** 48 (0xffff...), on x86-64 up to 2 ** 47.  qemu-user, which the other tests use,
takes the addresses of its x86-64 host, so that no test saw a table of the heap that ended at 2 ** 47: every program ended with SIGSEGV at its start on a real machine.
  * Table: the first table of the heap (rt/mem.yus) covers 2 ** 48; always checked, by its numbers;
  * Machine: a kernel for ARM64 in qemu-system-aarch64 (sh platform/fetch_arm_system.sh, or YUMI_ARM_SYSTEM=DIR) starts the programs of tests/platform/programs, also with a collection at every
    few allocations, and yumic for ARM64.  They print what the x86-64 builds print here.  The addresses that the kernel gave are looked at, too.  A skip is not a pass (YUMI_PLATFORM_STRICT=1)."""
import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from _support import PROGRAMS, ROOT, TOOLS, applicable, build_native, compiler, host_is_linux_x86_64, require

NAMES = ["a64_scalars", "a64_numeric", "a64_strings", "a64_collections", "a64_closures", "a64_exceptions", "a64_gc", "sys_files", "sys_process", "sys_net", "sys_tasks", "sys_lines", "new_in_100"]
INPUT = "one\nдва\n\nlast"
SYSTEM = Path(os.environ.get("YUMI_ARM_SYSTEM") or TOOLS / "arm-system")
ALPINE = TOOLS / "alpine-aarch64"


def archive(files):
    """an initial file system for the kernel (cpio, "newc"): [name, mode, bytes]"""
    out = bytearray()
    for number, (name, mode, data) in enumerate([*files, ("TRAILER!!!", 0, b"")], 1):
        head = [number, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0]
        out += b"070701" + b"".join(b"%08X" % v for v in head) + name.encode() + b"\0"
        out += b"\0" * (-len(out) % 4) + data
        out += b"\0" * (-len(out) % 4)
    return bytes(out)


def start(folder, programs, commands):
    """starts the machine; what it writes to its console while `commands` run there"""
    script = "\n".join(["#!/bin/busybox sh", "B=/bin/busybox", "$B mount -t proc proc /proc", "$B mount -t devtmpfs dev /dev 2>/dev/null", "$B mount -t tmpfs tmp /tmp", "$B ip link set lo up", *commands,
                        "$B poweroff -f", ""])
    files = [(d, 0o40755, b"") for d in ("bin", "lib", "proc", "sys", "dev", "tmp", "w")]
    files += [("bin/busybox", 0o100755, (ALPINE / "bin/busybox").read_bytes()), ("lib/ld-musl-aarch64.so.1", 0o100755, (ALPINE / "lib/ld-musl-aarch64.so.1").read_bytes()), ("init", 0o100755, script.encode())]
    files += [("w/" + name, 0o100755, Path(path).read_bytes()) for name, path in programs.items()]
    (folder / "initrd").write_bytes(archive(files))
    done = subprocess.run([str(SYSTEM / "root/usr/bin/qemu-system-aarch64"), "-M", "virt", "-cpu", "max", "-smp", "2", "-m", "2048", "-nographic", "-nodefaults", "-serial", "stdio", "-no-reboot",
                           "-kernel", str(SYSTEM / "vmlinuz-virt"), "-initrd", str(folder / "initrd"), "-append", "console=ttyAMA0 quiet panic=-1 rdinit=/init"], stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=900, env={"LD_LIBRARY_PATH": str(SYSTEM / "root/usr/lib/x86_64-linux-gnu"), "PATH": "/usr/bin:/bin"})
    return done.stdout.decode("utf-8", "replace").replace("\r", "") + done.stderr.decode("utf-8", "replace")


class Table(unittest.TestCase):
    def test_the_first_table_of_the_heap_covers_every_address(self):
        text = (ROOT / "selfhost/native/rt/mem.yus").read_text(encoding="utf-8")
        size = re.search(r"\bmem_l1 = mem_meta\((\w+)\)", text)[1]
        size = int(size) if size.isdigit() else int(re.search(r"^let %s = (\d+)$" % size, text, re.M)[1])
        places = re.findall(r"let p = shr\(pg, (\d+)\)\n\s*(?:let|var) l2 = ld\(mem_l1, shr\(p, (\d+)\) \* 8\)", text)
        self.assertEqual(len(places), 3)
        for page, group in places: self.assertGreaterEqual(size // 8 << int(page) + int(group), 2 ** 48)


class Machine(unittest.TestCase):
    def setUp(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, compiler() is not None, "native compiler not found")
        require(self, (SYSTEM / "vmlinuz-virt").is_file() and (SYSTEM / "root/usr/bin/qemu-system-aarch64").is_file(), "no ARM64 system (sh platform/fetch_arm_system.sh)")
        require(self, (ALPINE / "bin/busybox").exists(), "no busybox for ARM64 (sh platform/fetch_test_tools.sh)")
        held = tempfile.TemporaryDirectory(prefix="yumiscript-a64-high-")
        self.addCleanup(held.cleanup)
        self.dir = Path(held.name)

    def built(self, source, name, *flags):
        out = self.dir / name
        done = build_native(source, out, *flags)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return out

    def test_programs_at_high_addresses(self):
        arm, wanted, commands = {}, {}, ["$B grep -m 1 stack /proc/self/maps"]
        for name in NAMES:
            arm[name] = self.built(PROGRAMS / (name + ".yus"), name, "--target=aarch64-linux")
            here = self.built(PROGRAMS / (name + ".yus"), name + ".x86")
            for word, extra in (("plain", {}), ("stress", {"YUMI_GC_STRESS": "9973" if name in ("a64_gc", "new_in_100") else "7", "YUMI_HEAP_CHECK": "1"})):
                folder = self.dir / (name + "." + word)
                folder.mkdir()
                done = subprocess.run([str(here)], input=INPUT.encode(), capture_output=True, cwd=folder, env=extra, timeout=300)
                wanted[name, word] = f"{done.returncode} {hashlib.md5(done.stdout).hexdigest()}"
                settings = " ".join(f"{k}={v}" for k, v in extra.items())
                commands += [f"$B mkdir -p /tmp/{name}.{word}", f"cd /tmp/{name}.{word}", f"$B printf '{INPUT}' | $B env -i {settings} /w/{name} >/tmp/o 2>/tmp/e", "code=$?",
                             f'echo "== {name} {word} $code $($B md5sum </tmp/o)"', "[ $code = 0 ] || $B head -c 400 /tmp/e"]
        # the compiler for ARM64, on that machine, writes the same bytes as the one here
        arm["yumic"] = self.built(ROOT / "selfhost/yumic.yus", "yumic", "--target=aarch64-linux")
        source = ROOT / "examples/hello.yus"
        arm["hello.yus"] = source
        same = hashlib.md5(self.built(source, "hello", "--reproducible").read_bytes()).hexdigest()
        commands += ["cd /w", "/w/yumic build hello.yus -o /tmp/hello --profile=v3 --reproducible", 'echo "== yumic build $? $($B md5sum </tmp/hello)"']
        wanted["yumic", "build"] = "0 " + same
        text = start(self.dir, arm, commands)
        self.assertRegex(text, r"(?m)^ffff[0-9a-f]{8}-.*\[stack\]", "the addresses are those of a real machine")
        got = {(a, b): c for a, b, c in re.findall(r"(?m)^== (\S+) (\S+) (\d+ [0-9a-f]{32})", text)}
        self.assertEqual(got, wanted, text[-4000:])


if __name__ == "__main__":
    unittest.main()

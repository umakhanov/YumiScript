#!/usr/bin/env python3
"""Run stage G's native test suites (tests/test_native_*.py) against `--target=aarch64-linux` builds, unchanged, as a differential check:

    python3 platform/a64_run_suite.py [-v] test_native_numeric [test_native_json ...]

The suites compile with the Rust VM running selfhost/native/native_main.yus (YUMI_NATIVE_VM) and execute the result.  Here YUMI_NATIVE_VM is platform/a64_vm_shim.py, which builds the same
program for AArch64 with `yumic --target=aarch64-linux`; the whole run happens inside a private user+mount namespace (`unshare -Urm`; as root without user namespaces `unshare -m`) in which a
binfmt_misc handler for AArch64 ELF files is registered, so that every AArch64 program that any process of the suite starts (also from helper processes) runs under qemu-aarch64-static.  The expected values of the suites come from the Python reference, so a pass means the AArch64 build under qemu behaves like the reference on that test.
One helper of tests/test_native_backend.py is replaced for this run: `check_elf` accepts an AArch64 ELF64 (it asserts x86-64 otherwise).  Nothing else is changed (the variable YUMI_EMULATED_TARGET=aarch64-linux is set for the suites; they ignore it until the patch of request 16 is applied); tests that look at the x86-64
machine code, that need the Rust VM to run native programs, run under chroot/strace or compare compiler error texts fail by construction and are reported as such, not hidden.
Environment: YUMIC (default bootstrap/yumic-seed), YUMI_PLATFORM_TOOLS (qemu), A64_REAL_VM (default native_runtime/target/release/yumiscript of this tree or of $YUMI_NATIVE_VM_REAL)."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
tools = Path(os.environ.get("YUMI_PLATFORM_TOOLS") or Path.home() / ".cache" / "yumiscript-platform-tools")
QEMU = str(tools / "bin" / "qemu-aarch64-static")
if not Path(QEMU).is_file():
    sys.exit("qemu-aarch64-static not found (sh platform/fetch_test_tools.sh)")
real_vm = os.environ.get("A64_REAL_VM") or str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")
if not Path(real_vm).is_file():
    print("note: no Rust VM at %s; suites that start it for anything but compiling will fail (build native_runtime or set A64_REAL_VM)" % real_vm, file=sys.stderr)
os.environ.setdefault("A64_YUMIC", os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed"))
os.environ["A64_REAL_VM"] = real_vm
os.environ["YUMI_NATIVE_VM"] = str(ROOT / "platform" / "a64_vm_shim.py")
# names the emulated target for the suites: a test that needs a native process of the host's architecture (strace, objdump of x86-64 code, setuid, ru_maxrss without qemu's
# footprint, a one-second wall-clock window) can skip itself with a reason when this is set (the patch of request 16 in docs/stages/i.md adds that to stage G's suites)
os.environ["YUMI_EMULATED_TARGET"] = "aarch64-linux"
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


if not os.environ.get("A64_INNER"):
    os.environ["A64_INNER"] = "1"
    probe = subprocess.run(["unshare", "-Urm", "true"], capture_output=True)
    if probe.returncode == 0:
        os.execvp("unshare", ["unshare", "-Urm", sys.executable] + sys.argv)
    if os.getuid() == 0:
        os.execvp("unshare", ["unshare", "-m", sys.executable] + sys.argv)
    sys.exit("needs an unprivileged user namespace (kernel 6.7+ for binfmt_misc inside it) or root")
if not os.path.exists("/proc/sys/fs/binfmt_misc/qemu-aarch64"):
    if subprocess.run(["mountpoint", "-q", "/proc/sys/fs/binfmt_misc"]).returncode != 0:
        subprocess.run(["mount", "-t", "binfmt_misc", "none", "/proc/sys/fs/binfmt_misc"], check=True)
    magic = (r":qemu-aarch64:M::\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00:"
             r"\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff:" + QEMU + ":PF")
    with open("/proc/sys/fs/binfmt_misc/register", "w") as f:
        f.write(magic)

import test_native_backend as backend   # noqa: E402

_original_parse = backend.parse_elf


def check_elf_aarch64(test, path):
    data = Path(path).read_bytes()
    test.assertEqual(data[:4], b"\x7fELF")
    test.assertEqual(struct.unpack_from("<H", data, 18)[0], 183, "EM_AARCH64")
    return _original_parse(data)


backend.check_elf = check_elf_aarch64

if __name__ == "__main__":
    names = [a for a in sys.argv[1:] if not a.startswith("-")]
    unittest.main(module=None, argv=[sys.argv[0], "-v"] + names if "-v" in sys.argv[1:] else [sys.argv[0]] + names)

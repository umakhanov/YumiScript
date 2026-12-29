"""Shared helpers of tests/platform: tool discovery, compilation with the native compiler, chroot and emulator runners, ELF parsing.

Environment:
  YUMIC                   native compiler to use (default: bootstrap/yumic-seed; it is a static Linux x86-64 ELF)
  YUMI_PLATFORM_TOOLS     directory prepared by platform/fetch_test_tools.sh (default: ~/.cache/yumiscript-platform-tools)
  YUMI_PLATFORM_STRICT=1  a missing tool fails the test instead of skipping it (CI sets this: a SKIP is not a PASS)
"""
import glob
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
STRICT = os.environ.get("YUMI_PLATFORM_STRICT") == "1"
TOOLS = Path(os.environ.get("YUMI_PLATFORM_TOOLS") or Path.home() / ".cache" / "yumiscript-platform-tools")
PROGRAMS = Path(__file__).resolve().parent / "programs"


def applicable(test, condition, reason):
    """Skip the test because it does not apply to this OS / CPU (never a failure, also under YUMI_PLATFORM_STRICT=1).  Not applicable is
    not 'passed': docs/PLATFORMS.md lists such combinations as not covered."""
    if not condition:
        test.skipTest("not applicable here: " + reason)


def require(test, condition, reason):
    """Skip the test (or fail it under YUMI_PLATFORM_STRICT=1) when `condition` is false."""
    if not condition:
        if STRICT:
            test.fail("required by YUMI_PLATFORM_STRICT=1 but not available: " + reason)
        test.skipTest(reason)


def host_is_linux_x86_64():
    return sys.platform.startswith("linux") and platform.machine() in ("x86_64", "AMD64")


def compiler():
    given = os.environ.get("YUMIC")
    path = Path(given) if given else ROOT / "bootstrap" / "yumic-seed"
    return path if path.is_file() else None


def build_native(source, output, *extra):
    """Compile `source` with the native compiler (profile v3); returns the CompletedProcess."""
    return subprocess.run([str(compiler()), "build", str(source), "-o", str(output), "--profile=v3", *extra],
                          capture_output=True, text=True, timeout=300)


def tool(name):
    """A tool from the prepared directory or from PATH (None when absent)."""
    candidate = TOOLS / "bin" / name
    if candidate.is_file():
        return str(candidate)
    return shutil.which(name)


def llvm_tool(name):
    found = shutil.which(name)
    if found:
        return found
    for candidate in sorted(glob.glob(f"/usr/lib/llvm-*/bin/{name}"), reverse=True):
        return candidate
    return None


def rootfs(name):
    path = TOOLS / name
    return path if path.is_dir() else None


_CHROOT = []


def chroot_prefix():
    """Command prefix that runs a program inside a directory as its root: plain chroot as root, else an unprivileged user
    namespace, else passwordless sudo.  None when none of them works here."""
    if _CHROOT:
        return _CHROOT[0]
    choice = None
    candidates = []
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        candidates.append(["chroot"])
    candidates += [["unshare", "-Ur", "chroot"], ["sudo", "-n", "chroot"]]
    for prefix in candidates:
        if shutil.which(prefix[0]) is None:
            continue
        with tempfile.TemporaryDirectory() as root:
            busy = tool("busybox")
            if not busy:
                break
            shutil.copy(busy, Path(root) / "busybox")
            try:
                done = subprocess.run([shutil.which(prefix[0]), *prefix[1:], root, "/busybox", "true"], capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                continue
            if done.returncode == 0:
                choice = [shutil.which(part) if part in ("unshare", "chroot", "sudo") else part for part in prefix]
                break
    _CHROOT.append(choice)
    return choice


def run_in_root(root, argv, env=None, timeout=300, input=None):
    prefix = chroot_prefix()
    return subprocess.run([*prefix, str(root), *argv], capture_output=True, timeout=timeout, env=env if env is not None else {}, input=input)


def run_in_rootfs(root, argv, qemu=None, timeout=900):
    """Run a program in a full root filesystem (with /proc and /dev) through platform/rootfs_run.sh; `qemu` (a qemu-aarch64-static
    binary) is needed when the root filesystem is AArch64."""
    script = ROOT / "platform" / "rootfs_run.sh"
    return subprocess.run(["sh", str(script), str(root), qemu or "-", *argv], capture_output=True, timeout=timeout, env={"PATH": os.environ.get("PATH", "")})


def copy_source_tree(destination, items=("yumiscript.py", "yumiscript_core", "examples")):
    for item in items:
        src = ROOT / item
        if src.is_dir():
            shutil.copytree(src, Path(destination) / item, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy(src, destination)


def reference_output(source, cwd, python=None):
    """stdout of the Python reference (yumiscript.py run) for `source`, run in `cwd`."""
    done = subprocess.run([python or sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], cwd=cwd, capture_output=True, text=True, timeout=300)
    if done.returncode != 0:
        raise RuntimeError(done.stderr)
    return done.stdout


def elf_info(path):
    """Minimal ELF64 reader: machine, type, entry, flags, program headers (type, flags, offset, vaddr, filesz, memsz, align)."""
    data = Path(path).read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError("not a little-endian ELF64 file")
    etype, machine, _version, entry, phoff, _shoff, flags, _eh, phentsize, phnum = struct.unpack_from("<HHIQQQIHHH", data, 16)
    headers = []
    for i in range(phnum):
        kind, pflags, offset, vaddr, _paddr, filesz, memsz, align = struct.unpack_from("<IIQQQQQQ", data, phoff + i * phentsize)
        headers.append({"type": kind, "flags": pflags, "offset": offset, "vaddr": vaddr, "filesz": filesz, "memsz": memsz, "align": align})
    return {"type": etype, "machine": machine, "entry": entry, "flags": flags, "phdrs": headers}


PT_LOAD, PT_INTERP, PT_DYNAMIC = 1, 3, 2
EM_X86_64, EM_AARCH64 = 62, 183

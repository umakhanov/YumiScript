"""Distribution independence of the static x86-64 ELF files made by the native compiler, and of the Python reference on other libc / CPU.

What each test proves (and what it does not) is written in docs/PLATFORMS.md.  Every test runs on the SAME kernel as the host except where an
emulator is named; different root filesystems prove independence from the distribution's files and libc, not from the kernel.

Needs (Linux): the native compiler (bootstrap/yumic-seed or $YUMIC), a way to chroot (root, unprivileged user namespaces or sudo) and the
tools of platform/fetch_test_tools.sh.  Missing tools skip the test, or fail it under YUMI_PLATFORM_STRICT=1.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from _support import (EM_X86_64, PROGRAMS, PT_DYNAMIC, PT_INTERP, PT_LOAD, ROOT, build_native, chroot_prefix, compiler, copy_source_tree,
                      elf_info, host_is_linux_x86_64, reference_output, applicable, require, rootfs, run_in_rootfs, run_in_root, tool)

HELLO = ROOT / "examples" / "hello.yus"
PROBE = PROGRAMS / "portable_probe.yus"
PY_MODULES = ("test_yumiscript", "test_stdlib")      # pure-Python reference tests that need no host services
_TMP = tempfile.TemporaryDirectory(prefix="yumiscript-platform-")
WORK = Path(_TMP.name)
BUILT = {}


def setUpModule():
    if not (host_is_linux_x86_64() and compiler()):
        return
    for name, source in (("hello", HELLO), ("probe", PROBE)):
        out = WORK / name
        done = build_native(source, out)
        if done.returncode != 0:
            raise RuntimeError(f"cannot build {source}: {done.stderr}")
        BUILT[name] = out
    with tempfile.TemporaryDirectory() as cwd:
        BUILT["hello_text"] = reference_output(HELLO, cwd)
        BUILT["probe_text"] = reference_output(PROBE, cwd)


def tearDownModule():
    _TMP.cleanup()


class Base(unittest.TestCase):
    def setUp(self):
        applicable(self, host_is_linux_x86_64(), "needs a Linux x86-64 host (the compiler and its output are Linux x86-64 ELF)")
        require(self, compiler() is not None, "native compiler not found (bootstrap/yumic-seed or $YUMIC)")
        require(self, chroot_prefix() is not None, "cannot chroot here (not root, no user namespaces, no passwordless sudo) or busybox missing")

    def new_root(self, *files):
        root = Path(tempfile.mkdtemp(dir=WORK))
        for source, name in files:
            shutil.copy(source, root / name)
        return root


class StaticElfShape(unittest.TestCase):
    """No interpreter, no dynamic section, no segment that is both writable and executable, entry inside the code segment."""

    def test_hello_is_a_static_non_dynamic_elf(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, "hello" in BUILT, "hello was not built (native compiler not found)")
        info = elf_info(BUILT["hello"])
        self.assertEqual(info["machine"], EM_X86_64)
        kinds = [h["type"] for h in info["phdrs"]]
        self.assertNotIn(PT_INTERP, kinds)
        self.assertNotIn(PT_DYNAMIC, kinds)
        for h in info["phdrs"]:
            if h["type"] == PT_LOAD:
                self.assertNotEqual(h["flags"] & 3, 3, "a segment is writable and executable")
        code = [h for h in info["phdrs"] if h["type"] == PT_LOAD and h["flags"] & 1][0]
        self.assertTrue(code["vaddr"] <= info["entry"] < code["vaddr"] + code["memsz"])


class EmptyRoot(Base):
    """A root filesystem that contains nothing but the program: no libc, no loader, no /proc, /dev, /tmp, no shell."""

    def test_hello_in_empty_root(self):
        root = self.new_root((BUILT["hello"], "hello"))
        done = run_in_root(root, ["/hello"])
        self.assertEqual((done.returncode, done.stdout.decode(), done.stderr), (0, BUILT["hello_text"], b""))

    def test_library_probe_in_empty_root_matches_the_reference(self):
        root = self.new_root((BUILT["probe"], "probe"))
        done = run_in_root(root, ["/probe"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), BUILT["probe_text"])
        self.assertEqual((root / "probe.txt").read_text(encoding="utf-8"), "line1\nline2 é\n")

    def test_compiler_runs_in_empty_root_and_builds_identical_bytes(self):
        """The compiler itself needs nothing from the host: compile inside the empty root, run the result, compare it with the host build."""
        root = self.new_root((compiler(), "mc"), (HELLO, "hello.yus"))
        os.chmod(root / "mc", 0o755)
        done = run_in_root(root, ["/mc", "build", "/hello.yus", "-o", "/hello", "--profile=v3"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((root / "hello").read_bytes(), BUILT["hello"].read_bytes(), "output depends on the build environment")
        ran = run_in_root(root, ["/hello"])
        self.assertEqual(ran.stdout.decode(), BUILT["hello_text"])

    def test_empty_environment_and_arguments(self):
        root = self.new_root((BUILT["hello"], "hello"))
        done = run_in_root(root, ["/hello"], env={})
        self.assertEqual(done.returncode, 0)


class BusyboxRoot(Base):
    """Ubuntu busybox-static (glibc build, static) as the only userland."""

    def test_hello_from_busybox_shell(self):
        busy = tool("busybox")
        require(self, busy is not None, "busybox not available (platform/fetch_test_tools.sh)")
        root = self.new_root((busy, "busybox"), (BUILT["hello"], "hello"))
        (root / "bin").mkdir()
        os.symlink("/busybox", root / "bin" / "sh")
        done = run_in_root(root, ["/bin/sh", "-c", "/hello; echo status=$?"])
        self.assertEqual(done.stdout.decode(), BUILT["hello_text"] + "status=0\n")


class AlpineMuslRoot(Base):
    """Alpine Linux (musl libc, busybox userland): a different libc and a different file layout from the Ubuntu host."""

    def setUp(self):
        super().setUp()
        self.root = rootfs("alpine-x86_64")
        require(self, self.root is not None, "alpine-x86_64 root filesystem missing (platform/fetch_test_tools.sh)")
        self.work = Path(tempfile.mkdtemp(dir=self.root / "tmp", prefix="mt-"))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.inside = "/tmp/" + self.work.name

    def test_hello_and_probe(self):
        shutil.copy(BUILT["hello"], self.work / "hello")
        shutil.copy(BUILT["probe"], self.work / "probe")
        done = run_in_rootfs(self.root, ["/bin/sh", "-c", f"cd {self.inside} && ./hello && ./probe"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode(), BUILT["hello_text"] + BUILT["probe_text"])

    def test_python_reference_on_musl(self):
        require(self, (self.root / "usr/bin/python3").exists(), "python3 not installed in the Alpine root filesystem")
        copy_source_tree(self.work)
        for module in PY_MODULES:
            shutil.copy(ROOT / "tests" / (module + ".py"), self.work)
        done = run_in_rootfs(self.root, ["/usr/bin/python3", f"{self.inside}/yumiscript.py", "run", f"{self.inside}/examples/hello.yus"])
        self.assertEqual(done.stdout.decode(), BUILT["hello_text"], done.stderr)
        for module in PY_MODULES:
            code = f"import sys,unittest;sys.path[:0]=['{self.inside}'];unittest.main(module='{module}',argv=['x'])"
            done = run_in_rootfs(self.root, ["/usr/bin/python3", "-c", code])
            self.assertEqual(done.returncode, 0, module + ": " + done.stderr.decode()[-800:])


class Aarch64UnderQemu(unittest.TestCase):
    """The Python reference inside an AArch64 (musl) root filesystem, executed by qemu-user.  Emulated CPU: this proves the code runs on an
    AArch64 Python, not that it runs on real AArch64 hardware or on any other AArch64 OS."""

    def setUp(self):
        applicable(self, sys.platform.startswith("linux"), "Linux only")
        self.qemu = tool("qemu-aarch64-static")
        require(self, self.qemu is not None, "qemu-aarch64-static missing (platform/fetch_test_tools.sh)")
        self.root = rootfs("alpine-aarch64")
        require(self, self.root is not None and (self.root / "usr/bin/python3").exists(), "alpine-aarch64 root filesystem with python3 missing")
        require(self, shutil.which("unshare") is not None, "unshare missing")
        self.work = Path(tempfile.mkdtemp(dir=self.root / "tmp", prefix="mt-"))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.inside = "/tmp/" + self.work.name
        copy_source_tree(self.work)
        for module in PY_MODULES:
            shutil.copy(ROOT / "tests" / (module + ".py"), self.work)

    def test_machine_is_aarch64(self):
        done = run_in_rootfs(self.root, ["/usr/bin/python3", "-c", "import platform;print(platform.machine())"], self.qemu)
        self.assertEqual(done.stdout.decode().strip(), "aarch64", done.stderr)

    def test_python_reference_runs_hello_and_tests(self):
        with tempfile.TemporaryDirectory() as cwd:
            expected = reference_output(HELLO, cwd)
        done = run_in_rootfs(self.root, ["/usr/bin/python3", f"{self.inside}/yumiscript.py", "run", f"{self.inside}/examples/hello.yus"], self.qemu)
        self.assertEqual(done.stdout.decode(), expected, done.stderr)
        for module in PY_MODULES:
            code = f"import sys,unittest;sys.path[:0]=['{self.inside}'];unittest.main(module='{module}',argv=['x'])"
            done = run_in_rootfs(self.root, ["/usr/bin/python3", "-c", code], self.qemu)
            self.assertEqual(done.returncode, 0, module + ": " + done.stderr.decode()[-800:])


class X86UnderQemu(Base):
    """The same x86-64 ELF under qemu-x86_64 (a second, independent implementation of the Linux system-call interface)."""

    def test_hello_under_qemu_x86_64(self):
        qemu = tool("qemu-x86_64-static")
        require(self, qemu is not None, "qemu-x86_64-static missing (platform/fetch_test_tools.sh)")
        done = subprocess.run([qemu, str(BUILT["hello"])], capture_output=True, timeout=120)
        self.assertEqual((done.returncode, done.stdout.decode()), (0, BUILT["hello_text"]))


if __name__ == "__main__":
    unittest.main()

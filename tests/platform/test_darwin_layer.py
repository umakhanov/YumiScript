"""Darwin (macOS) arm64 system-call layer (selfhost/native/targets/macho/darwin_layer.yus): STRUCTURE-LEVEL checks only.  Nothing here runs on macOS and
nothing here claims the layer works there: platform/verify_macho_on_mac.sh runs the `sysdemo` program on a Mac, which is the only execution evidence that
can exist.  What is checked on Linux:
  * the generated tables (darwin_tables.yus) are exactly what platform/gen_darwin_tables.py derives from the committed reference data, and that data
    agrees with itself: every Darwin number the layer uses is the same in the Go release's table (made from the macOS SDK header) and in Apple's xnu
    syscalls.master (two independent sources); the errno table agrees with the by-name pairs of both errno lists;
  * every system call number the runtime (selfhost/native/rt/*.yus) makes is classified (direct / flags / shim / unsupported), none is forgotten;
  * the machine code of the layer is byte-identical to what LLVM's assembler makes of an assembly text written for this test from the same design (the text
    is generated from the reference data, not from the YumiScript tables); `svc #0x80` and the x16 numbers are the Darwin ones;
  * the refused classes are refused with the "native: unsupported: darwin target" message;
  * sysdemo is a valid Mach-O (llvm-objdump --macho reads it, and its code disassembles to the layer);
  * the verify script lists the sysdemo checks.
Needs python3 and clang + llvm-objcopy (AArch64 backend) for the encoding test, llvm-objdump for the Mach-O test."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, build_native, compiler, host_is_linux_x86_64, llvm_tool, require

TARGET = ROOT / "selfhost" / "native" / "targets" / "macho"
sys.path.insert(0, str(ROOT / "platform"))
import gen_darwin_tables as gen  # noqa: E402


_built = {}


def run_yumiscript(path, *args):
    """Run a YumiScript program: as a native ELF built by the seed compiler (fast; the result is the same bytes, test_macho.py and test_pe.py check that the native
    generator equals the Python reference) when the host can, else with the Python reference."""
    if compiler() is not None and host_is_linux_x86_64():
        if path not in _built:
            out = Path(tempfile.mkdtemp(prefix="yumiscript-darwin-gen-")) / "gen"
            done = build_native(path, out)
            _built[path] = out if done.returncode == 0 else None
        if _built[path] is not None:
            return subprocess.run([str(_built[path]), *map(str, args)], capture_output=True, text=True, timeout=300)
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path), "--", *map(str, args)], capture_output=True, text=True, timeout=300)


class Tables(unittest.TestCase):
    def test_generated_tables_equal_the_reference_data(self):
        self.assertEqual(gen.OUT.read_text(), gen.render(), "darwin_tables.yus is stale: run python3 platform/gen_darwin_tables.py")

    def test_the_two_independent_sources_agree_on_every_darwin_number(self):
        sysnum, xnu, errno, flags, numbers, table = gen.tables()
        used = [d for d in sysnum["darwin"]]
        self.assertGreater(len(used), 25)
        for name in used:
            self.assertIn(name, xnu, name)
            self.assertEqual(sysnum["darwin"][name], xnu[name], "Go table and xnu syscalls.master disagree on " + name)
        # spot values written down independently of the tables (the numbers of the BSD calls everyone knows)
        for name, value in {"exit": 1, "fork": 2, "read": 3, "write": 4, "open": 5, "close": 6, "wait4": 7, "mmap": 197, "munmap": 73, "gettimeofday": 116,
                            "getentropy": 500, "pipe": 42, "select": 93, "fcntl": 92}.items():
            self.assertEqual(sysnum["darwin"][name], value, name)

    def test_errno_table(self):
        sysnum, xnu, errno, flags, numbers, table = gen.tables()
        self.assertEqual(len(table), 107)
        for name, d, l in errno:
            self.assertEqual(table[d], 0 if d == l else l, name)
        # a few the layer exists for: EAGAIN, EINPROGRESS, ECONNREFUSED, ETIMEDOUT, ENOSYS, ENOTEMPTY, ELOOP, ENAMETOOLONG, EOPNOTSUPP (102 on Darwin!)
        for darwin, linux in {35: 11, 36: 115, 61: 111, 60: 110, 78: 38, 66: 39, 62: 40, 63: 36, 102: 95, 11: 35}.items():
            self.assertEqual(table[darwin], linux, darwin)
        for same in (1, 2, 4, 9, 13, 17, 22, 32):
            self.assertEqual(table[same], 0, same)

    def test_open_flag_values(self):
        sysnum, xnu, errno, flags, numbers, table = gen.tables()
        self.assertEqual(flags["O_CREAT"], (0x200, 0x40))
        self.assertEqual(flags["O_NONBLOCK"], (0x4, 0x800))
        self.assertEqual(flags["O_CLOEXEC"], (0x1000000, 0x80000))
        self.assertEqual(flags["MAP_ANON"], (0x1000, 0x20))
        self.assertEqual(flags["F_DUPFD_CLOEXEC"], (67, 1030))

    def test_every_runtime_system_call_is_classified(self):
        sysnum, xnu, errno, flags, numbers, table = gen.tables()
        used = set()
        for path in (ROOT / "selfhost" / "native" / "rt").glob("*.yus"):
            used |= {int(n) for n in re.findall(r"\bsys\((\d+)", path.read_text())}
        self.assertGreater(len(used), 40)
        self.assertEqual(sorted(used - set(numbers)), [], "runtime system calls the Darwin layer does not mention")
        classes = {n: numbers[n][1] for n in used}
        self.assertEqual({numbers[n][2] for n in used if classes[n] == "unsupported"},
                         {"stat", "lstat", "getdents64", "rt_sigaction", "rt_sigprocmask", "prctl", "signalfd4", "memfd_create", "getcwd", "socket", "connect", "sendto", "recvfrom",
                          "shutdown", "bind", "listen", "getsockname", "getpeername", "setsockopt", "accept4",
                          # 0.6.2: the kernel memory limit (rt/mem.yus) and the CPU-time timer of std.coro (rt/coro.yus); the Darwin layer refuses
                          # both, so a program there keeps the heap limit only and a CPU budget is refused (docs/PLATFORMS.md);
                          # 0.7.0-dev.1 (H4): setrlimit raises the soft descriptor limit of a listening server (rt/net.yus, rt_nofile_raise); the Darwin
                          # layer refuses it too and a server there keeps the limit it was started with (docs/PLATFORMS.md)
                          "getrlimit", "setitimer", "setrlimit"})


class Encoding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clang, cls.objcopy = llvm_tool("clang"), llvm_tool("llvm-objcopy")
        cls.tmp = tempfile.TemporaryDirectory(prefix="yumiscript-darwin-")
        cls.work = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        require(self, self.clang and self.objcopy, "clang and llvm-objcopy with the AArch64 backend are needed")

    def yumiscript_bytes(self):
        out = self.work / "layer.bin"
        done = run_yumiscript(TARGET / "darwin_layer_dump.yus", out)
        self.assertEqual(done.returncode, 0, done.stderr)
        return out.read_bytes()

    def oracle(self):
        sysnum, xnu, errno, flags, numbers, table = gen.tables()
        dn = sysnum["darwin"]
        o = []
        emit = o.append
        pos = [0]      # not tracked: the ADRP/ADD pairs are `.inst` words computed below from the byte offset of the instruction

        def lea(reg):
            emit("LEA %s" % reg)

        def raw(nr):
            emit("mov x16, #%d" % nr)
            emit("svc #0x80")

        def check_inline(n):
            emit("b.lo 1%d_f" % n)
            emit("bl l_errno")
            emit("1%d:" % n)

        def check_tail(n):
            emit("b.lo 1%d_f" % n)
            emit("b l_errno")
            emit("1%d:" % n)

        counter = [0]

        def fresh():
            counter[0] += 1
            return counter[0]

        def inline_check():
            k = fresh()
            emit("b.lo L%d" % k)
            emit("bl l_errno")
            emit("L%d:" % k)

        def tail_check():
            k = fresh()
            emit("b.lo L%d" % k)
            emit("b l_errno")
            emit("L%d:" % k)

        # the emit_call sequences: 1 write, 0 read (direct), 2 open, 9 mmap, 72 fcntl, 57 fork, 293 pipe2, 35 nanosleep, 228 clock_gettime, 318 getrandom, 60 exit
        for nr in (1, 0):
            raw(dn["write" if nr == 1 else "read"])
            inline_check()
        for label in ("l_open", "l_mmap", "l_fcntl", "l_fork", "l_pipe2", "l_nanosleep", "l_clock", "l_getrandom"):
            emit("bl " + label)
        raw(dn["exit"])
        inline_check()

        open_flags = [n for n in ["O_CREAT", "O_EXCL", "O_TRUNC", "O_APPEND", "O_NONBLOCK", "O_CLOEXEC", "O_DIRECTORY", "O_NOFOLLOW", "O_NOCTTY"]]
        pairs = [(flags[n][1], flags[n][0]) for n in open_flags if bin(flags[n][0]).count("1") == 1 and bin(flags[n][1]).count("1") == 1]

        # l_errno
        emit("l_errno:")
        emit("cmp x0, #%d" % len(table))
        k = fresh()
        emit("b.hs L%d" % k)
        lea("x1")
        emit("add x1, x1, x0")
        emit("ldrb w2, [x1]")
        emit("cbz x2, L%d" % k)
        emit("neg x0, x2")
        emit("ret")
        emit("L%d:" % k)
        emit("neg x0, x0")
        emit("ret")
        # flags_to / flags_back
        for name, src, mapping in (("l_flags_to", "x1", [(l, d) for l, d in pairs]), ("l_flags_back", "x0", [(d, l) for l, d in pairs])):
            emit(name + ":")
            emit("and x9, %s, #3" % src)
            for have, give in mapping:
                k = fresh()
                emit("and x10, %s, #%d" % (src, have))
                emit("cbz x10, L%d" % k)
                emit("orr x9, x9, #%d" % give)
                emit("L%d:" % k)
            if name == "l_flags_back":
                emit("mov x0, x9")
            emit("ret")
        # open
        emit("l_open:")
        emit("stp x29, x30, [sp, #-16]!")
        emit("bl l_flags_to")
        emit("mov x1, x9")
        raw(dn["open"])
        emit("ldp x29, x30, [sp], #16")
        tail_check()
        emit("ret")
        # mmap
        emit("l_mmap:")
        emit("mov x11, #19")
        emit("and x9, x3, x11")
        emit("and x10, x3, #%d" % flags["MAP_ANON"][1])
        k = fresh()
        emit("cbz x10, L%d" % k)
        emit("orr x9, x9, #%d" % flags["MAP_ANON"][0])
        emit("L%d:" % k)
        emit("mov x3, x9")
        raw(dn["mmap"])
        tail_check()
        emit("ret")
        # fcntl
        go, getfl, setfl, dupcl, done, failed = ("F%s" % x for x in "go getfl setfl dupcl done failed".split())
        emit("l_fcntl:")
        emit("stp x29, x30, [sp, #-16]!")
        for plain in (0, 1, 2):
            emit("cmp x1, #%d" % plain)
            emit("b.eq " + go)
        emit("cmp x1, #3")
        emit("b.eq " + getfl)
        emit("cmp x1, #4")
        emit("b.eq " + setfl)
        emit("cmp x1, #%d" % flags["F_DUPFD_CLOEXEC"][1])
        emit("b.eq " + dupcl)
        emit("mov x0, #-22")
        emit("b " + done)
        emit(dupcl + ":")
        emit("mov x1, #%d" % flags["F_DUPFD_CLOEXEC"][0])
        emit("b " + go)
        emit(setfl + ":")
        emit("stp x0, x1, [sp, #-16]!")
        emit("mov x1, x2")
        emit("bl l_flags_to")
        emit("ldp x0, x1, [sp], #16")
        emit("mov x2, x9")
        emit(go + ":")
        raw(dn["fcntl"])
        inline_check()
        emit("b " + done)
        emit(getfl + ":")
        raw(dn["fcntl"])
        emit("b.hs " + failed)
        emit("bl l_flags_back")
        emit("b " + done)
        emit(failed + ":")
        emit("bl l_errno")
        emit(done + ":")
        emit("ldp x29, x30, [sp], #16")
        emit("ret")
        # fork
        emit("l_fork:")
        raw(dn["fork"])
        tail_check()
        k = fresh()
        emit("cbz x1, L%d" % k)
        emit("mov x0, xzr")
        emit("L%d:" % k)
        emit("ret")
        # pipe2
        emit("l_pipe2:")
        emit("stp x29, x30, [sp, #-16]!")
        emit("stp x0, x1, [sp, #-16]!")
        raw(dn["pipe"])
        k = fresh()
        emit("b.lo L%d" % k)
        emit("add sp, sp, #16")
        emit("ldp x29, x30, [sp], #16")
        emit("b l_errno")
        emit("L%d:" % k)
        emit("ldr x2, [sp]")
        emit("str w0, [x2]")
        emit("str w1, [x2, #4]")
        for side in (0, 1):
            for test_bit, cmd, arg in ((flags["O_CLOEXEC"][1], 2, 1), (flags["O_NONBLOCK"][1], 4, flags["O_NONBLOCK"][0])):
                k = fresh()
                emit("ldr x3, [sp, #8]")
                emit("and x4, x3, #%d" % test_bit)
                emit("cbz x4, L%d" % k)
                emit("ldr x2, [sp]")
                emit("ldr w0, [x2, #%d]" % (4 * side))
                emit("mov x1, #%d" % cmd)
                emit("mov x2, #%d" % arg)
                raw(dn["fcntl"])
                emit("L%d:" % k)
        emit("mov x0, #0")
        emit("add sp, sp, #16")
        emit("ldp x29, x30, [sp], #16")
        emit("ret")
        # nanosleep
        emit("l_nanosleep:")
        emit("ldr x1, [x0]")
        emit("ldr x2, [x0, #8]")
        emit("mov x3, #1000")
        emit("udiv x2, x2, x3")
        emit("stp x1, x2, [sp, #-16]!")
        for r in (0, 1, 2, 3):
            emit("mov x%d, #0" % r)
        emit("add x4, sp, #0")
        raw(dn["select"])
        emit("add sp, sp, #16")
        tail_check()
        emit("mov x0, #0")
        emit("ret")
        # clock_gettime
        emit("l_clock:")
        emit("stp x29, x30, [sp, #-16]!")
        emit("stp x1, x0, [sp, #-16]!")
        emit("mov x0, x1")
        emit("mov x1, #0")
        emit("mov x2, #0")
        raw(dn["gettimeofday"])
        k = fresh()
        emit("b.lo L%d" % k)
        emit("add sp, sp, #16")
        emit("ldp x29, x30, [sp], #16")
        emit("b l_errno")
        emit("L%d:" % k)
        emit("ldr x1, [sp]")
        emit("ldr w2, [x1, #8]")
        emit("mov x3, #1000")
        emit("mul x2, x2, x3")
        emit("str x2, [x1, #8]")
        emit("mov x0, #0")
        emit("add sp, sp, #16")
        emit("ldp x29, x30, [sp], #16")
        emit("ret")
        # getrandom
        loop, ldone, lfailed = fresh(), fresh(), fresh()
        emit("l_getrandom:")
        emit("stp x29, x30, [sp, #-16]!")
        emit("sub sp, sp, #48")
        emit("str x0, [sp]")
        emit("str x1, [sp, #8]")
        emit("str x1, [sp, #16]")
        emit("L%d:" % loop)
        emit("ldr x1, [sp, #8]")
        emit("cbz x1, L%d" % ldone)
        emit("mov x2, #256")
        emit("cmp x1, x2")
        emit("csel x1, x1, x2, lo")
        emit("str x1, [sp, #24]")
        emit("ldr x0, [sp]")
        raw(dn["getentropy"])
        emit("b.hs L%d" % lfailed)
        emit("ldr x1, [sp, #24]")
        emit("ldr x2, [sp]")
        emit("add x2, x2, x1")
        emit("str x2, [sp]")
        emit("ldr x3, [sp, #8]")
        emit("sub x3, x3, x1")
        emit("str x3, [sp, #8]")
        emit("b L%d" % loop)
        emit("L%d:" % ldone)
        emit("ldr x0, [sp, #16]")
        emit("add sp, sp, #48")
        emit("ldp x29, x30, [sp], #16")
        emit("ret")
        emit("L%d:" % lfailed)
        emit("add sp, sp, #48")
        emit("ldp x29, x30, [sp], #16")
        emit("b l_errno")
        return o

    def assemble(self, lines, base_ro=65536):
        """LLVM's bytes for the oracle text.  `LEA xN` = adrp + add with the constants at `base_ro` (the code is at 0): the two words are computed here, from
        the architecture manual's formulas, because an absolute adrp target needs a linker."""
        expanded, offset = [], 0
        for line in lines:
            if line.startswith("LEA "):
                reg = int(line.split()[1][1:])
                page = (base_ro >> 12) - (offset >> 12)
                immlo, immhi = page & 3, (page >> 2) & 0x7FFFF
                expanded.append(".inst 0x%08x" % (0x90000000 | (immlo << 29) | (immhi << 5) | reg))
                expanded.append(".inst 0x%08x" % (0x91000000 | ((base_ro & 0xFFF) << 10) | (reg << 5) | reg))
                offset += 8
            elif line.endswith(":"):
                expanded.append(line)
            else:
                expanded.append(line)
                offset += 4
        text = "\n".join("    " + x if not x.endswith(":") else x for x in expanded) + "\n"
        text = re.sub(r"\bL(\d+)\b", r"Lbl\1", text)
        src = self.work / "oracle.s"
        src.write_text(".text\n" + text)
        obj, raw = self.work / "oracle.o", self.work / "oracle.bin"
        done = subprocess.run([self.clang, "--target=aarch64-linux-gnu", "-c", str(src), "-o", str(obj)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        subprocess.run([self.objcopy, "-O", "binary", "--only-section=.text", str(obj), str(raw)], check=True, capture_output=True)
        return raw.read_bytes()

    def test_the_layer_assembles_to_the_bytes_llvm_makes_of_the_matching_text(self):
        ours = self.yumiscript_bytes()
        theirs = self.assemble(self.oracle())
        self.assertEqual(len(ours), len(theirs))
        if ours != theirs:
            for i in range(0, len(ours), 4):
                if ours[i:i + 4] != theirs[i:i + 4]:
                    self.fail("first difference at byte %d: ours %s llvm %s" % (i, ours[i:i + 4].hex(), theirs[i:i + 4].hex()))
        self.assertEqual(ours, theirs)

    def test_every_trap_is_the_darwin_one(self):
        words = [int.from_bytes(self.yumiscript_bytes()[i:i + 4], "little") for i in range(0, 4096, 4)]
        svc = [w for w in words if (w & 0xFFE0001F) == 0xD4000001]
        self.assertGreater(len(svc), 15)
        self.assertEqual({(w >> 5) & 0xFFFF for w in svc}, {0x80})
        self.assertFalse([w for w in words if w == 0xD4000001], "svc #0 (the Linux trap) must not appear")


class Refusal(unittest.TestCase):
    def test_unsupported_classes_are_refused_at_compile_time(self):
        driver = TARGET / "darwin_layer_probe.yus"
        for n, expect in ((4, "stat"), (217, "getdents64"), (41, "socket"), (13, "rt_sigaction"), (79, "getcwd"), (999, "number 999")):
            done = run_yumiscript(driver, n)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("native: unsupported: darwin target", done.stdout)
            self.assertIn(expect, done.stdout)
        done = run_yumiscript(driver, 1)
        self.assertEqual(done.stdout.strip(), "emitted")


class MachO(unittest.TestCase):
    def test_sysdemo_is_a_mach_o_whose_code_is_the_layer(self):
        objdump = llvm_tool("llvm-objdump")
        require(self, objdump, "llvm-objdump is needed")
        out = Path(tempfile.mkdtemp(prefix="yumiscript-darwin-demo-"))
        done = run_yumiscript(TARGET / "macho_main.yus", out)
        self.assertEqual(done.returncode, 0, done.stderr)
        text = subprocess.run([objdump, "--macho", "-d", str(out / "sysdemo")], capture_output=True, text=True).stdout
        self.assertIn("svc\t#0x80", text)
        self.assertNotIn("svc\t#0x0", text)
        for number in (3, 4, 5, 197, 92, 2, 42, 93, 116, 500, 7, 1):
            self.assertIn("mov\tx16, #0x%x" % number, text)
        self.assertIn("ok fork and wait4", text)

    def test_the_verify_script_checks_sysdemo(self):
        script = (ROOT / "platform" / "verify_macho_on_mac.sh").read_text()
        for line in ("ok write", "ok getrandom", "ok clock_gettime seconds", "ok errno EAGAIN to -11", "ok fork and wait4", "ok nanosleep", "9 of 9 checks"):
            self.assertIn(line, script)
        done = subprocess.run(["sh", "-n", str(ROOT / "platform" / "verify_macho_on_mac.sh")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()

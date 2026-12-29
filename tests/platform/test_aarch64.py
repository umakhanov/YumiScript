"""AArch64 prototype (selfhost/native/targets/aarch64/): encoder checked against LLVM, demo programs run under qemu-user.

NOT a claim of aarch64 support: the YumiScript compiler pipeline (ir3 -> codegen.yus) still produces x86-64 only.  What is checked here:
  * every instruction form of a64.yus encodes to the same bytes as LLVM's assembler (clang + ld.lld + llvm-objcopy);
  * the three demo ELF files written by hello_main.yus have a valid AArch64 ELF structure and are byte-identical whether the generator
    runs on the Python reference or as a native ELF built by the YumiScript compiler (needs a Linux x86-64 host);
  * they run under qemu-aarch64 (user-mode emulation) with the expected exit status and output (or natively on an AArch64 Linux host);
  * the Go TLS helper cross-builds for AArch64 and works against a local TCP server under qemu-aarch64.
"""
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

from _support import (EM_AARCH64, PT_INTERP, PT_LOAD, ROOT, build_native, compiler, elf_info, applicable, host_is_linux_x86_64, llvm_tool, require, tool)

TARGET = ROOT / "selfhost" / "native" / "targets" / "aarch64"
HELPERS = ROOT / "experiments" / "syslib" / "helpers"

# name -> LLVM assembly equivalent of the instruction sequence of the same name in encodings_main.yus
ASM = {
    "fmov_dd": "fmov d20, d3",
    "fcmp_zero": "fcmp d17, #0.0",
    "ldr_d": "ldr d18, [x9, #24]",
    "str_d": "str d2, [sp, #40]",
    "ldr_index": "ldr x5, [x9, x10, lsl #3]",
    "str_index": "str x5, [x9, x10, lsl #3]",
    "ldr_d_index": "ldr d5, [x9, x10, lsl #3]",
    "str_d_index": "str d31, [x9, x10, lsl #3]",
    "ldr_sum": "ldr x5, [x9, x10]",
    "str_sum": "str x5, [x9, x10]",
    "add_shifted": "add x1, x2, x3, lsl #3",
    "cmp_asr63": "cmp x12, x11, asr #63",
    "cmp_sp": "cmp sp, x9",
    "tst_imm": "tst x10, #0xfffffffffffffffd",
    "ldr_q": "ldr q6, [x10, #96]",
    "str_q": "str q5, [x9, #48]",
    "mov_q": "mov v16.16b, v1.16b",
    "uzp1_4s": "uzp1 v3.4s, v6.4s, v7.4s",
    "add_4s": "add v0.4s, v1.4s, v16.4s",
    "widen_low": "ushll v2.2d, v0.2s, #0",
    "widen_high": "ushll2 v3.2d, v1.4s, #0",
    "sha256h": ".arch armv8-a+crypto\nsha256h q0, q1, v6.4s",
    "sha256h2": ".arch armv8-a+crypto\nsha256h2 q1, q7, v6.4s",
    "sha256su0": ".arch armv8-a+crypto\nsha256su0 v2.4s, v3.4s",
    "sha256su1": ".arch armv8-a+crypto\nsha256su1 v2.4s, v4.4s, v5.4s",
    "movz": "movz x5, #1234",
    "movz_shift48": "movz x0, #65535, lsl #48",
    "movk_shift16": "movk x9, #0xabcd, lsl #16",
    "movn": "movn x3, #7",
    "mov_imm_small": "movz x0, #5",
    "mov_imm_wide": "movz x4, #0x6789\nmovk x4, #0x2345, lsl #16\nmovk x4, #0x1, lsl #32",
    "mov_imm_hw1_only": "movz x7, #0x3, lsl #16",
    "mov_imm_negative": "movn x2, #4",
    "mov_imm_zero": "movz x6, #0",
    "mov": "mov x1, x2",
    "add_imm": "add x1, x2, #100",
    "add_imm_from_sp": "add x1, sp, #16",
    "sub_imm_sp": "sub sp, sp, #32",
    "cmp_imm": "cmp x7, #10",
    "add": "add x1, x2, x3",
    "sub": "sub x1, x2, x3",
    "cmp": "cmp x4, x5",
    "and": "and x1, x2, x3",
    "orr": "orr x1, x2, x3",
    "eor": "eor x1, x2, x3",
    "mul": "mul x1, x2, x3",
    "udiv": "udiv x1, x2, x3",
    "sdiv": "sdiv x10, x11, x12",
    "lsl": "lsl x1, x2, x3",
    "lsr": "lsr x1, x2, x3",
    "asr": "asr x1, x2, x3",
    "cset_eq": "cset x0, eq",
    "cset_lt": "cset x1, lt",
    "cset_hi": "cset x2, hi",
    "cset_le": "cset x3, le",
    "ldr": "ldr x1, [x2, #16]",
    "str": "str x1, [sp, #8]",
    "ldrb": "ldrb w1, [x2, #3]",
    "strb": "strb w0, [sp]",
    "stp_pre": "stp x29, x30, [sp, #-16]!",
    "ldp_post": "ldp x29, x30, [sp], #16",
    "stp_pre_big": "stp x19, x20, [sp, #-64]!",
    "ret": "ret",
    "br": "br x16",
    "blr": "blr x8",
    "svc": "svc #0",
    "nop": "nop",
    "branches": "start:\nnop\nb fwd\nnop\nfwd:\nbl start\nb.eq fwd\nb.lt start\ncbz x1, fwd\ncbnz x2, start",
    "mov_imm64_full": "movz x0, #0xdef0\nmovk x0, #0x9abc, lsl #16\nmovk x0, #0x5678, lsl #32\nmovk x0, #0x1234, lsl #48",
    "mov_imm64_minus1": "movn x1, #0",
    "mov_imm64_negative_wide": "movn x2, #1, lsl #16",
    "mov_imm64_min": "movz x3, #0x8000, lsl #48",
    "mov_imm64_max": "movn x4, #0x8000, lsl #48",
    "mov_imm64_sparse": "movz x5, #0xffff\nmovk x5, #0xffff, lsl #32",
    "adds": "adds x1, x2, x3",
    "subs": "subs x1, x2, x3",
    "cmn_imm": "cmn x4, #7",
    "adds_imm": "adds x1, x2, #100",
    "subs_imm": "subs x3, x4, #4095",
    "add_imm_hi": "add x1, x2, #5, lsl #12",
    "sub_imm_hi_sp": "sub sp, sp, #9, lsl #12",
    "add_ext_sp": "add x1, sp, x16, uxtx",
    "sub_ext_sp": "sub sp, sp, x17, uxtx",
    "neg": "neg x1, x2",
    "mvn": "mvn x1, x2",
    "madd": "madd x1, x2, x3, x4",
    "msub": "msub x1, x2, x3, x4",
    "smulh": "smulh x1, x2, x3",
    "umulh": "umulh x1, x2, x3",
    "csel_eq": "csel x1, x2, x3, eq",
    "csel_vs": "csel x4, x5, x6, vs",
    "cset_mi": "cset x7, mi",
    "cset_vs": "cset x8, vs",
    "lsl_imm_1": "lsl x1, x2, #1",
    "lsl_imm_14": "lsl x1, x2, #14",
    "lsr_imm": "lsr x1, x2, #14",
    "asr_imm": "asr x1, x2, #63",
    "and_imm_1": "and x1, x2, #1",
    "and_imm_ff": "and x1, x2, #255",
    "and_imm_minus8": "and x1, x2, #-8",
    "and_imm_mid": "and x1, x2, #0x3c000",
    "orr_imm_bit": "orr x1, x2, #256",
    "eor_imm": "eor x1, x2, #4096",
    "orr_imm_wrapping": "orr x3, x4, #0xffff00000000ffff",
    "ldr_w": "ldr w1, [x2, #16]",
    "str_wzr": "str wzr, [x2, #24]",
    "ldur": "ldur x1, [x2, #-8]",
    "stur": "stur x1, [sp, #-256]",
    "ldurb": "ldurb w1, [x2, #-1]",
    "sturb": "sturb w1, [x2, #255]",
    "ldr_post": "ldr x1, [x2], #8",
    "str_post": "str x1, [x2], #8",
    "ldrb_post": "ldrb w1, [x2], #1",
    "strb_post": "strb w1, [x2], #1",
    "stp": "stp x19, x20, [sp, #16]",
    "ldp": "ldp x9, x10, [x3, #-16]",
    "fmov_dx": "fmov d0, x9",
    "fmov_xd": "fmov x9, d1",
    "fadd": "fadd d0, d0, d1",
    "fsub": "fsub d0, d0, d1",
    "fmul": "fmul d0, d0, d1",
    "fdiv": "fdiv d0, d0, d1",
    "fsqrt": "fsqrt d0, d0",
    "fcmp": "fcmp d0, d1",
    "scvtf": "scvtf d0, x9",
    "fcvtzs": "fcvtzs x9, d0",
    "tbz": "t0:\ntbz x9, #0, t1\ntbnz x9, #63, t0\ntbz x10, #33, t1\nt1:\nnop",
    "lea_label": "adrp x5, target\nadd x5, x5, :lo12:target\nnop\nnop\ntarget:\nnop",
    "lea_data": "adrp x3, rodata_sym\nadd x3, x3, :lo12:rodata_sym\nadrp x4, bss_sym\nadd x4, x4, :lo12:bss_sym",
}
# the lea_data case is linked with code at 0x400120, read-only data symbol at 0x410000 + 0x24, bss symbol at 0x42000f + 0x40
LEA_EXTRA = ".section .rodata,\"a\"\n.space 0x24\nrodata_sym:\n.byte 0\n.bss\n.space 0x40\nbss_sym:\n.space 1\n"


def llvm_bytes(name, text, work):
    clang, lld, objcopy = llvm_tool("clang"), llvm_tool("ld.lld"), llvm_tool("llvm-objcopy")
    src = work / (name + ".s")
    body = ".text\n.globl _start\n_start:\n" + text + "\n"
    if name == "lea_data":
        body += LEA_EXTRA
    src.write_text(body)
    obj, elf, raw = work / (name + ".o"), work / (name + ".elf"), work / (name + ".bin")
    subprocess.run([clang, "--target=aarch64-linux-gnu", "-c", str(src), "-o", str(obj)], check=True, capture_output=True)
    link = [lld, "-static", "-nostdlib", "-Ttext=0x400120", "-e", "_start", "-o", str(elf), str(obj)]
    if name == "lea_data":
        link[4:4] = ["--section-start=.rodata=0x410000", "--section-start=.bss=0x42000f"]
        # symbols sit at offset 0x24 / 0x40 inside the sections: the .space directives above place them there
    subprocess.run(link, check=True, capture_output=True)
    subprocess.run([objcopy, "-O", "binary", "--only-section=.text", str(elf), str(raw)], check=True, capture_output=True)
    return raw.read_bytes().hex()


def parse_table(text):
    return dict(line.split("\t") for line in text.splitlines() if "\t" in line)


class EncoderAgainstLLVM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.have_llvm = all(llvm_tool(n) for n in ("clang", "ld.lld", "llvm-objcopy"))
        cls.work = Path(tempfile.mkdtemp(prefix="yumiscript-a64-"))
        cls.table = None
        if cls.have_llvm:
            done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(TARGET / "encodings_main.yus")], capture_output=True, text=True, timeout=300)
            assert done.returncode == 0, done.stderr
            cls.table = parse_table(done.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, True)

    def setUp(self):
        require(self, self.have_llvm, "clang, ld.lld and llvm-objcopy with the AArch64 backend are needed")

    def test_every_case_is_covered_both_ways(self):
        self.assertEqual(set(self.table), set(ASM))

    def test_encodings_match_llvm(self):
        for name, text in ASM.items():
            with self.subTest(case=name):
                self.assertEqual(self.table[name], llvm_bytes(name, text, self.work))

    def test_encoder_rejects_out_of_range_fields(self):
        for body in ("a.movz(32, 1, 0)", "a.movz(1, 65536, 0)", "a.add_imm(1, 2, 4096)", "a.ldr(1, 2, 12)", "a.cmp_imm(1, -1)", "a.b_cond(14, a.new_label())"):
            with self.subTest(body=body):
                shutil.copy(TARGET / "a64.yus", self.work / "a64.yus")
                src = self.work / "bad.yus"
                src.write_text(f'import "a64.yus" as a\n{body}\n')
                done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, timeout=60)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("a64:", done.stdout + done.stderr)


class Demos(unittest.TestCase):
    EXPECTED = {"exit42": (42, ""), "hello": (0, "Hello, YumiScript!\n"), "digits": (0, "0123456789\n")}

    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix="yumiscript-a64demo-"))
        cls.by_reference = cls.work / "ref"
        cls.by_reference.mkdir()
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(TARGET / "hello_main.yus"), "--", str(cls.by_reference)],
                              capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, True)

    def test_elf_structure(self):
        for name in self.EXPECTED:
            with self.subTest(program=name):
                info = elf_info(self.by_reference / name)
                self.assertEqual(info["machine"], EM_AARCH64)
                kinds = [h["type"] for h in info["phdrs"]]
                self.assertNotIn(PT_INTERP, kinds)
                for h in info["phdrs"]:
                    if h["type"] == PT_LOAD:
                        self.assertEqual(h["align"], 0x10000)
                        self.assertEqual(h["offset"] % 0x10000, h["vaddr"] % 0x10000)
                        self.assertNotEqual(h["flags"] & 3, 3)
                code = [h for h in info["phdrs"] if h["type"] == PT_LOAD and h["flags"] & 1][0]
                self.assertTrue(code["vaddr"] <= info["entry"] < code["vaddr"] + code["memsz"])

    def test_disassembly_ends_in_exit_system_call(self):
        objdump = llvm_tool("llvm-objdump")
        require(self, objdump is not None, "llvm-objdump missing")
        text = subprocess.run([objdump, "-d", "--triple=aarch64", str(self.by_reference / "exit42")], capture_output=True, text=True).stdout
        lines = [l.split("\t", 1)[1].strip() for l in text.splitlines() if "\t" in l and l.strip()[:1].isalnum() and ":" in l.split("\t")[0]]
        tail = [l for l in lines if l.startswith(("mov", "svc"))][-3:]
        self.assertEqual([t.split()[0] for t in tail], ["mov", "mov", "svc"])
        self.assertIn("#0x2a", tail[0])         # exit status 42
        self.assertIn("#0x5d", tail[1])         # __NR_exit on aarch64 = 93

    def test_generator_as_native_elf_writes_identical_files(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, compiler() is not None, "native compiler not found (bootstrap/yumic-seed or $YUMIC)")
        gen = self.work / "gen"
        done = build_native(TARGET / "hello_main.yus", gen)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = self.work / "native"
        out.mkdir()
        done = subprocess.run([str(gen), str(out)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        for name in self.EXPECTED:
            self.assertEqual((out / name).read_bytes(), (self.by_reference / name).read_bytes(), name)

    def run_program(self, name):
        path = self.by_reference / name
        if platform.machine() in ("aarch64", "arm64") and sys.platform.startswith("linux"):
            return subprocess.run([str(path)], capture_output=True, timeout=60)
        qemu = tool("qemu-aarch64-static")
        require(self, qemu is not None, "qemu-aarch64-static missing (platform/fetch_test_tools.sh) and the host is not AArch64 Linux")
        return subprocess.run([qemu, str(path)], capture_output=True, timeout=60)

    def test_programs_run_under_qemu(self):
        for name, (code, text) in self.EXPECTED.items():
            with self.subTest(program=name):
                done = self.run_program(name)
                self.assertEqual((done.returncode, done.stdout.decode()), (code, text))


class GoHelperForAarch64(unittest.TestCase):
    """experiments/syslib/helpers/tls_pipe.go (plain mode: no TLS, no external network) cross-built for linux/arm64 and run under qemu-aarch64."""

    def test_cross_build_and_local_echo(self):
        go = shutil.which("go") or ("/usr/local/go/bin/go" if os.path.exists("/usr/local/go/bin/go") else None)
        require(self, go is not None, "go toolchain missing")
        qemu = tool("qemu-aarch64-static")
        require(self, qemu is not None, "qemu-aarch64-static missing")
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "yhp-tls-arm64"
            env = dict(os.environ, CGO_ENABLED="0", GOOS="linux", GOARCH="arm64", GOFLAGS="-mod=mod", GOCACHE=os.path.join(tempfile.gettempdir(), "yumiscript-platform-gocache"))
            subprocess.run([go, "build", "-trimpath", "-ldflags=-s -w", "-o", str(exe), "tls_pipe.go"], cwd=HELPERS, env=env, check=True, capture_output=True, timeout=900)
            self.assertEqual(elf_info(exe)["machine"], EM_AARCH64)
            server = socket.socket()
            server.bind(("127.0.0.1", 0))
            server.listen(1)

            def serve():
                conn, _ = server.accept()
                conn.sendall(b"echo:" + conn.recv(100))
                conn.close()

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            done = subprocess.run([qemu, str(exe), "--plain", "127.0.0.1", str(server.getsockname()[1])], input=b"ping\n", capture_output=True, timeout=60)
            server.close()
            self.assertEqual(done.stdout, b"OK plain\necho:ping\n", done.stderr)


if __name__ == "__main__":
    unittest.main()

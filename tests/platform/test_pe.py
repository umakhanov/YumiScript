"""PE32+ (Windows x86-64) executable writer (selfhost/native/targets/pe/): a PROTOTYPE, Windows is NOT a supported platform.
Checked here:
  * an independent Python reader (written for this test, not derived from the writer) parses DOS/COFF/optional headers, section table and import directory and checks the invariants the
    Windows loader relies on (alignments, RVA order and non-overlap, SizeOfImage/SizeOfHeaders, entry inside an executable section, imports resolving to the expected names, IAT directory);
    the same reader accepts an executable linked by lld-link from clang's object (independent oracle), and rejects damaged copies of ours;
  * llvm-readobj --coff-imports and llvm-objdump -p -d read the files and disassemble the code to the intended instructions;
  * the two demos RUN under Wine 9.0 (platform/fetch_wine.sh; NOT Windows): exit status 42, the hello text on stdout; the lld-link build of the same program behaves identically (control);
  * the generator run by the Python reference and as a native ELF writes identical bytes; platform/verify_pe_on_windows.ps1 embeds exactly these files.
Needs python3, llvm-readobj/llvm-objdump (+ clang, lld-link, llvm-dlltool for the oracle), Wine from platform/fetch_wine.sh for the run tests (a skip is not a pass:
YUMI_PLATFORM_STRICT=1 fails instead)."""
import base64
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from _support import ROOT, TOOLS, applicable, build_native, compiler, host_is_linux_x86_64, llvm_tool, require

TARGET = ROOT / "selfhost" / "native" / "targets" / "pe"
HELLO_TEXT = "Hello from YumiScript on Windows x86-64\r\n"
_state = {}


def work():
    if "dir" not in _state:
        d = Path(tempfile.mkdtemp(prefix="yumiscript-pe-"))
        import atexit
        atexit.register(shutil.rmtree, str(d), True)
        _state["dir"] = d
    return _state["dir"]


def generated():
    if "gen" not in _state:
        out = work() / "ref"
        out.mkdir()
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(TARGET / "pe_main.yus"), "--", str(out)], capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr
        _state["gen"] = out
    return _state["gen"]


def parse(path):
    """Independent PE32+ reader.  Returns a dict; raises AssertionError on anything the loader would reject."""
    data = Path(path).read_bytes()
    assert data[:2] == b"MZ", "no MZ"
    lfanew = struct.unpack_from("<I", data, 60)[0]
    assert data[lfanew:lfanew + 4] == b"PE\0\0", "no PE signature"
    machine, nsections, stamp, symptr, nsyms, optsize, characteristics = struct.unpack_from("<HHIIIHH", data, lfanew + 4)
    opt = lfanew + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    assert magic == 0x20b, "not PE32+"
    (entry, base_of_code) = struct.unpack_from("<II", data, opt + 16)
    (image_base, section_align, file_align) = struct.unpack_from("<QII", data, opt + 24)
    (size_of_image, size_of_headers, checksum, subsystem, dll_chars) = struct.unpack_from("<IIIHH", data, opt + 56)
    (stack_reserve, stack_commit, heap_reserve, heap_commit, loader_flags, ndirs) = struct.unpack_from("<QQQQII", data, opt + 72)
    dirs = [struct.unpack_from("<II", data, opt + 112 + 8 * i) for i in range(ndirs)]
    sections = []
    table = opt + optsize
    for i in range(nsections):
        name, vsize, rva, rawsize, rawptr, _r, _l, _rn, _ln, flags = struct.unpack_from("<8sIIIIIIHHI", data, table + 40 * i)
        sections.append({"name": name.rstrip(b"\0").decode(), "vsize": vsize, "rva": rva, "rawsize": rawsize, "rawptr": rawptr, "flags": flags})
    info = {"data": data, "machine": machine, "characteristics": characteristics, "entry": entry, "image_base": image_base, "section_align": section_align, "file_align": file_align,
            "size_of_image": size_of_image, "size_of_headers": size_of_headers, "subsystem": subsystem, "dll_chars": dll_chars, "dirs": dirs, "sections": sections,
            "opt_size": optsize, "headers_end": table + 40 * nsections, "stack_reserve": stack_reserve}
    info["imports"] = imports(info)
    return info


def rva_to_offset(info, rva):
    for s in info["sections"]:
        if s["rva"] <= rva < s["rva"] + max(s["vsize"], s["rawsize"]):
            assert rva - s["rva"] < s["rawsize"], "RVA 0x%x is in the zero-fill of %s" % (rva, s["name"])
            return s["rawptr"] + rva - s["rva"]
    raise AssertionError("RVA 0x%x is in no section" % rva)


def cstring(info, rva):
    off = rva_to_offset(info, rva)
    return info["data"][off:info["data"].index(b"\0", off)].decode()


def imports(info):
    """{dll: [function names]} from the import directory (directory 1), also checking that the IAT equals the lookup table."""
    rva, size = info["dirs"][1]
    result = {}
    if rva == 0:
        return result
    off = rva_to_offset(info, rva)
    data = info["data"]
    while True:
        ilt, stamp, forwarder, name_rva, iat = struct.unpack_from("<IIIII", data, off)
        off += 20
        if ilt == 0 and name_rva == 0 and iat == 0:
            break
        names = []
        k = 0
        while True:
            entry = struct.unpack_from("<Q", data, rva_to_offset(info, (ilt or iat) + 8 * k))[0]
            if entry == 0:
                break
            assert entry >> 63 == 0, "import by ordinal"
            names.append(cstring(info, (entry & 0x7fffffff) + 2))
            if ilt:
                assert struct.unpack_from("<Q", data, rva_to_offset(info, iat + 8 * k))[0] == entry, "IAT differs from the lookup table before binding"
            k += 1
        result[cstring(info, name_rva)] = names
    return result


def problems(info, lld=False):
    bad = []
    data = info["data"]
    if info["machine"] != 0x8664:
        bad.append("not AMD64")
    if info["subsystem"] != 3:
        bad.append("not console")
    if info["section_align"] != 0x1000 or info["file_align"] % 512 or info["file_align"] > info["section_align"]:
        bad.append("alignments")
    if info["image_base"] % 0x10000:
        bad.append("image base not 64 KiB aligned")
    if info["size_of_headers"] % info["file_align"] or info["size_of_headers"] < info["headers_end"]:
        bad.append("SizeOfHeaders")
    previous_end = info["size_of_headers"]
    previous_rva_end = info["section_align"]
    for s in info["sections"]:
        if s["rva"] % info["section_align"] or s["rawptr"] % info["file_align"] or s["rawsize"] % info["file_align"]:
            bad.append("section %s alignment" % s["name"])
        if s["rva"] < previous_rva_end:
            bad.append("section %s overlaps the previous one in memory" % s["name"])
        if s["rawsize"] and s["rawptr"] < previous_end:
            bad.append("section %s overlaps the previous one in the file" % s["name"])
        if s["rawptr"] + s["rawsize"] > len(data):
            bad.append("section %s extends beyond the file" % s["name"])
        previous_rva_end = s["rva"] + -(-max(s["vsize"], s["rawsize"]) // info["section_align"]) * info["section_align"]
        if s["rawsize"]:
            previous_end = s["rawptr"] + s["rawsize"]
    if info["size_of_image"] != previous_rva_end:
        bad.append("SizeOfImage 0x%x != end of the last section 0x%x" % (info["size_of_image"], previous_rva_end))
    if not any(s["flags"] & 0x20000000 and s["rva"] <= info["entry"] < s["rva"] + s["vsize"] for s in info["sections"]):
        bad.append("entry point not inside an executable section")
    if not lld:
        if len(data) != previous_end:
            bad.append("file has bytes after the last section")
        if info["characteristics"] != 0x23:
            bad.append("characteristics 0x%x" % info["characteristics"])
        if info["dll_chars"] & 0x40:
            bad.append("DYNAMIC_BASE set although there are no relocations")
        for s in info["sections"]:
            if s["flags"] & 0x20000000 and s["flags"] & 0x80000000:
                bad.append("section %s is writable and executable" % s["name"])
    iat_rva, iat_size = info["dirs"][12]
    if info["dirs"][1][0] and not (iat_rva and iat_size):
        bad.append("no IAT directory")
    return bad


def tool_wine():
    runner = ROOT / "platform" / "wine_run.sh"
    tools = os.environ.get("YUMI_PLATFORM_TOOLS") or str(TOOLS)
    wine = Path(os.environ.get("YUMI_WINE_DIR") or Path(tools) / "wine")
    if (wine / "root" / "usr" / "lib" / "wine" / "wine64").is_file():
        return runner, tools
    layout = wine / "layout"       # written by fetch_wine.sh with the paths it found (other Ubuntu releases lay the packages out differently)
    if layout.is_file():
        for line in layout.read_text().splitlines():
            if line.startswith("WINE_LOADER=") and Path(line.split("=", 1)[1].strip("'")).is_file():
                return runner, tools
    return None


def run_wine(path):
    runner, tools = tool_wine()
    env = dict(os.environ, YUMI_PLATFORM_TOOLS=tools)
    return subprocess.run(["sh", str(runner), str(path)], capture_output=True, env=env, timeout=300)


class Reader(unittest.TestCase):
    def test_structure_of_both_demos(self):
        for demo in ("exit42.exe", "hello.exe"):
            with self.subTest(demo=demo):
                info = parse(generated() / demo)
                self.assertEqual(problems(info), [])
                self.assertEqual([s["name"] for s in info["sections"]], [".text", ".rdata", ".data"])
                self.assertEqual(info["imports"], {"KERNEL32.dll": ["ExitProcess", "GetStdHandle", "WriteFile"]})
                self.assertEqual(info["image_base"], 0x140000000)
                self.assertEqual([s["flags"] for s in info["sections"]], [0x60000020, 0x40000040, 0xC0000040])
                self.assertEqual(len((generated() / demo).read_bytes()), 2048)

    def test_reader_rejects_damaged_files(self):
        good = (generated() / "hello.exe").read_bytes()
        info = parse(generated() / "hello.exe")
        lfanew = struct.unpack_from("<I", good, 60)[0]
        opt = lfanew + 24
        cases = {
            "SizeOfImage": (opt + 56, struct.pack("<I", info["size_of_image"] + 0x1000)),
            "entry outside .text": (opt + 16, struct.pack("<I", info["sections"][1]["rva"])),
            "section alignment": (opt + 32, struct.pack("<I", 0x800)),
            "image base": (opt + 24, struct.pack("<Q", 0x140000800)),
            "machine": (lfanew + 4, struct.pack("<H", 0x14c)),
        }
        for label, (offset, patch) in cases.items():
            with self.subTest(case=label):
                broken = bytearray(good)
                broken[offset:offset + len(patch)] = patch
                path = work() / "broken.exe"
                path.write_bytes(bytes(broken))
                self.assertNotEqual(problems(parse(path)), [], label)
        path = work() / "truncated.exe"
        path.write_bytes(good[:1500])
        self.assertNotEqual(problems(parse(path)), [])
        # a broken import table is found by following the RVAs
        broken = bytearray(good)
        ilt_off = rva_to_offset(info, info["dirs"][1][0])
        broken[ilt_off:ilt_off + 4] = struct.pack("<I", 0x7000)
        path.write_bytes(bytes(broken))
        with self.assertRaises(AssertionError):
            parse(path)


class AgainstLlvm(unittest.TestCase):
    def test_llvm_tools_read_and_disassemble_the_files(self):
        readobj, objdump = llvm_tool("llvm-readobj"), llvm_tool("llvm-objdump")
        require(self, readobj is not None and objdump is not None, "llvm-readobj / llvm-objdump missing")
        for demo, expected in (("exit42.exe", ["movl\t$0x2a, %ecx", "callq\t*"]), ("hello.exe", ["movl\t$0xfffffff5, %ecx", "movl\t$0x29, %r8d", "movq\t$0x0, 0x20(%rsp)", "leaq", "callq\t*"])):
            with self.subTest(demo=demo):
                done = subprocess.run([readobj, "--coff-imports", str(generated() / demo)], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                for needle in ("Format: COFF-x86-64", "Name: KERNEL32.dll", "Symbol: ExitProcess", "Symbol: GetStdHandle", "Symbol: WriteFile"):
                    self.assertIn(needle, done.stdout)
                headers = subprocess.run([objdump, "-p", str(generated() / demo)], capture_output=True, text=True)
                self.assertEqual(headers.returncode, 0, headers.stderr)
                for needle in ("(PE32+)", "ImageBase               0000000140000000", "SectionAlignment 00001000", "FileAlignment 00000200", "Subsystem               00000003", "relocations stripped", "NX_COMPAT"):
                    self.assertIn(" ".join(needle.split()), " ".join(headers.stdout.split()))
                dis = subprocess.run([objdump, "-d", str(generated() / demo)], capture_output=True, text=True)
                self.assertEqual(dis.returncode, 0, dis.stderr)
                for needle in expected:
                    self.assertIn(needle, dis.stdout)
                self.assertNotIn("(bad)", dis.stdout)

    def test_rip_relative_operands_point_at_the_import_table_and_the_message(self):
        objdump = llvm_tool("llvm-objdump")
        require(self, objdump is not None, "llvm-objdump missing")
        info = parse(generated() / "hello.exe")
        dis = subprocess.run([objdump, "-d", str(generated() / "hello.exe")], capture_output=True, text=True).stdout
        targets = [int(line.split("# 0x")[1], 16) - info["image_base"] for line in dis.splitlines() if "# 0x" in line and "(%rip)" in line]
        iat = {name: info["dirs"][12][0] + 8 * i for i, name in enumerate(["ExitProcess", "GetStdHandle", "WriteFile"])}
        text = info["data"]
        message_rva = [s for s in info["sections"] if s["name"] == ".rdata"][0]["rva"]
        self.assertEqual(targets[0], iat["GetStdHandle"])
        self.assertEqual(targets[2] , [s for s in info["sections"] if s["name"] == ".data"][0]["rva"])
        self.assertEqual(targets[3], iat["WriteFile"])
        self.assertEqual(targets[4], iat["ExitProcess"])
        message = info["data"][rva_to_offset(info, targets[1]):][:len(HELLO_TEXT)]
        self.assertEqual(message.decode(), HELLO_TEXT)

    def oracle(self):
        """The same two programs linked by lld-link from clang's objects against an import library made by llvm-dlltool: an independent PE writer."""
        if "oracle" in _state:
            return _state["oracle"]
        clang, lld, dlltool = llvm_tool("clang"), llvm_tool("lld-link"), llvm_tool("llvm-dlltool")
        require(self, clang and lld and dlltool, "clang, lld-link and llvm-dlltool are needed as the independent oracle")
        d = work() / "oracle"
        d.mkdir()
        (d / "k32.def").write_text("LIBRARY KERNEL32.dll\nEXPORTS\nExitProcess\nGetStdHandle\nWriteFile\n")
        subprocess.run([dlltool, "-m", "i386:x86-64", "-d", str(d / "k32.def"), "-l", str(d / "kernel32.lib")], check=True, capture_output=True)
        sources = {"exit42": ".globl start\n.text\nstart:\n subq $40, %rsp\n movl $42, %ecx\n callq *__imp_ExitProcess(%rip)\n int3\n",
                   "hello": ".globl start\n.text\nstart:\n subq $40, %rsp\n movl $-11, %ecx\n callq *__imp_GetStdHandle(%rip)\n movq %rax, %rcx\n leaq msg(%rip), %rdx\n movl $41, %r8d\n"
                            " leaq written(%rip), %r9\n movq $0, 32(%rsp)\n callq *__imp_WriteFile(%rip)\n xorl %ecx, %ecx\n callq *__imp_ExitProcess(%rip)\n int3\n"
                            ".section .rdata,\"dr\"\nmsg: .ascii \"Hello from YumiScript on Windows x86-64\\r\\n\"\n.lcomm written, 8\n"}
        out = {}
        for name, text in sources.items():
            (d / (name + ".s")).write_text(text)
            subprocess.run([clang, "--target=x86_64-pc-windows-msvc", "-c", str(d / (name + ".s")), "-o", str(d / (name + ".obj"))], check=True, capture_output=True)
            done = subprocess.run([lld, "/entry:start", "/subsystem:console", "/nodefaultlib", "/out:" + str(d / (name + ".exe")), str(d / (name + ".obj")), str(d / "kernel32.lib")],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            out[name] = d / (name + ".exe")
        _state["oracle"] = out
        return out

    def test_reader_accepts_the_executable_lld_link_writes_and_headers_agree(self):
        oracle = self.oracle()
        theirs = parse(oracle["hello"])
        self.assertEqual(problems(theirs, lld=True), [])
        self.assertEqual(theirs["imports"], {"KERNEL32.dll": ["ExitProcess", "GetStdHandle", "WriteFile"]})
        ours = parse(generated() / "hello.exe")
        for key in ("machine", "subsystem", "section_align", "image_base"):
            self.assertEqual(ours[key], theirs[key], key)
        self.assertEqual(ours["opt_size"], theirs["opt_size"])
        self.assertEqual(ours["file_align"], theirs["file_align"])
        self.assertEqual(ours["dirs"][1][1] > 0 and ours["dirs"][12][1] > 0, True)


class RunUnderWine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if tool_wine() is not None and "wine_ready" not in _state:
            run_wine(generated() / "exit42.exe")      # creates the Wine prefix (noisy on stderr the first time)
            _state["wine_ready"] = True

    def setUp(self):
        require(self, tool_wine() is not None, "wine is not prepared (sh platform/fetch_wine.sh)")

    def test_demos_run(self):
        done = run_wine(generated() / "exit42.exe")
        self.assertEqual((done.returncode, done.stdout), (42, b""))
        done = run_wine(generated() / "hello.exe")
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout.decode().replace("\r\n", "\n"), HELLO_TEXT.replace("\r\n", "\n"))

    def test_the_lld_link_build_of_the_same_program_behaves_identically(self):
        oracle = AgainstLlvm("test_reader_accepts_the_executable_lld_link_writes_and_headers_agree").oracle()
        for name, code in (("exit42", 42), ("hello", 0)):
            ours = run_wine(generated() / (name + ".exe"))
            theirs = run_wine(oracle[name])
            self.assertEqual((ours.returncode, ours.stdout), (theirs.returncode, theirs.stdout), name)
            self.assertEqual(ours.returncode, code)

    def test_wine_rejects_a_damaged_file(self):
        good = (generated() / "hello.exe").read_bytes()
        info = parse(generated() / "hello.exe")
        broken = bytearray(good)
        lfanew = struct.unpack_from("<I", good, 60)[0]
        broken[lfanew + 24 + 16:lfanew + 24 + 20] = struct.pack("<I", 0x9000)       # entry point outside the image
        path = work() / "bad_entry.exe"
        path.write_bytes(bytes(broken))
        done = run_wine(path)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, b"")
        self.assertIn(b"page fault", done.stderr)


class Generator(unittest.TestCase):
    def test_native_generator_writes_the_same_bytes_as_the_reference(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, compiler() is not None, "native compiler not found")
        gen = work() / "pe_gen"
        done = build_native(TARGET / "pe_main.yus", gen)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = work() / "native"
        out.mkdir(exist_ok=True)
        run = subprocess.run([str(gen), str(out)], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        for name in ("exit42.exe", "hello.exe"):
            self.assertEqual((out / name).read_bytes(), (generated() / name).read_bytes(), name)

    def test_the_windows_script_embeds_exactly_these_files(self):
        script = (ROOT / "platform" / "verify_pe_on_windows.ps1").read_text()
        for name in ("exit42.exe", "hello.exe"):
            data = (generated() / name).read_bytes()
            self.assertIn(base64.b64encode(data).decode(), script, name + " is out of date: python3 platform/make_verify_pe.py")
            self.assertIn(hashlib.sha256(data).hexdigest(), script)
        self.assertIn("RESULT: PASS ($pass of $total checks)", script)
        self.assertIn("RESULT: NOT RUN", script)
        self.assertNotIn("\r", script)
        sys.path.insert(0, str(ROOT / "platform"))
        import make_verify_pe
        self.assertEqual(make_verify_pe.render(make_verify_pe.generated_files()), script)


if __name__ == "__main__":
    unittest.main()

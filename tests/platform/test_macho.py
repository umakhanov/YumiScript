"""Mach-O arm64 writer (selfhost/native/targets/macho/): STRUCTURE-LEVEL checks only.  Nothing here runs on macOS and nothing here says macOS is supported:
the executables are never executed.  What is checked:
  * an independent Python reader (written for this test, not derived from the writer) parses header, load commands, segments, sections, LC_UNIXTHREAD
    and the code signature, and checks the invariants the macOS kernel and dyld rely on (16 KiB alignment, contiguous segments, entry inside __text,
    __LINKEDIT ending at the end of the file, signature inside __LINKEDIT);
  * the SHA-256 page hashes of the ad-hoc signature are recomputed with hashlib; the same verifier is run against a signature written by ld64.lld (an
    independent implementation) so the verifier itself is checked, and a flipped byte is detected;
  * the shape of the CodeDirectory (version, flags, hash type, page size, exec-segment fields) equals lld's;
  * llvm-objdump --macho and llvm-otool read the files and disassemble the code to the expected instructions;
  * the generator gives the same bytes when run by the Python reference and as a native ELF;
  * platform/verify_macho_on_mac.sh refuses to run anywhere but on Apple Silicon (exit 2), and is the one command an owner runs on a Mac.
Needs python3, llvm-objdump/llvm-otool (and clang + ld64.lld for the oracle), bootstrap/yumic-seed for the last identity test."""
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from _support import ROOT, applicable, build_native, compiler, host_is_linux_x86_64, llvm_tool, require

TARGET = ROOT / "selfhost" / "native" / "targets" / "macho"
BASE = 0x100000000
MH_FLAGS_DYLD = 0x200085       # NOUNDEFS | DYLDLINK | TWOLEVEL | PIE: what ld64 and lld write for every executable that runs on Apple Silicon
LC = {0x19: "SEGMENT_64", 0x5: "UNIXTHREAD", 0x32: "BUILD_VERSION", 0x1d: "CODE_SIGNATURE", 0x80000028: "MAIN", 0x2: "SYMTAB", 0xb: "DYSYMTAB",
      0xe: "LOAD_DYLINKER", 0x1b: "UUID", 0x80000022: "DYLD_INFO_ONLY", 0x26: "FUNCTION_STARTS", 0x29: "DATA_IN_CODE", 0x80000034: "DYLD_EXPORTS_TRIE",
      0x80000033: "DYLD_CHAINED_FIXUPS", 0xc: "LOAD_DYLIB"}
_work = []


def work():
    if not _work:
        d = Path(tempfile.mkdtemp(prefix="yumiscript-macho-"))
        import atexit
        atexit.register(shutil.rmtree, str(d), True)
        _work.append(d)
    return _work[0]


def generate(outdir, style=None):
    outdir.mkdir(exist_ok=True)
    argv = [sys.executable, str(ROOT / "yumiscript.py"), "run", str(TARGET / "macho_main.yus"), "--", str(outdir)] + ([style] if style else [])
    done = subprocess.run(argv, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    return outdir


def demos(style=None):
    """The demo executables of the default style ("dyld") or of a diagnostic style ("static", "static_pie")."""
    if not hasattr(demos, "dirs"):
        demos.dirs = {}
    if style not in demos.dirs:
        demos.dirs[style] = generate(work() / ("ref-" + (style or "default")), style)
    return demos.dirs[style]


def name(raw):
    return raw.split(b"\0")[0].decode()


def parse(path):
    data = Path(path).read_bytes()
    magic, cputype, cpusub, filetype, ncmds, sizeofcmds, flags, _res = struct.unpack_from("<IIIIIIII", data, 0)
    info = {"data": data, "magic": magic, "cputype": cputype, "cpusubtype": cpusub, "filetype": filetype, "flags": flags, "ncmds": ncmds, "sizeofcmds": sizeofcmds,
            "cmds": [], "segments": {}, "sections": {}}
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        entry = {"cmd": cmd, "name": LC.get(cmd, hex(cmd)), "size": size, "offset": off}
        if cmd == 0x19:
            segname, vmaddr, vmsize, fileoff, filesize, maxprot, initprot, nsects, _f = struct.unpack_from("<16sQQQQiiII", data, off + 8)
            seg = {"name": name(segname), "vmaddr": vmaddr, "vmsize": vmsize, "fileoff": fileoff, "filesize": filesize, "maxprot": maxprot, "initprot": initprot, "nsects": nsects}
            assert size == 72 + 80 * nsects
            for i in range(nsects):
                sname, sseg, addr, ssize, soffset, align, reloff, nreloc, sflags = struct.unpack_from("<16s16sQQIIIII", data, off + 72 + 80 * i)
                sec = {"name": name(sname), "segname": name(sseg), "addr": addr, "size": ssize, "offset": soffset, "align": align, "flags": sflags}
                info["sections"][sec["name"]] = sec
                seg.setdefault("sections", []).append(sec)
            info["segments"][seg["name"]] = seg
            entry["segment"] = seg
        elif cmd == 0x5:
            flavor, count = struct.unpack_from("<II", data, off + 8)
            state = struct.unpack_from("<%dI" % count, data, off + 16)
            entry.update(flavor=flavor, count=count, pc=state[64] | state[65] << 32, regs=state)
        elif cmd == 0x1d:
            entry["dataoff"], entry["datasize"] = struct.unpack_from("<II", data, off + 8)
        elif cmd == 0x80000028:
            entry["entryoff"], entry["stacksize"] = struct.unpack_from("<QQ", data, off + 8)
        elif cmd in (0xe, 0xc):
            nameoff = struct.unpack_from("<I", data, off + 8)[0]
            entry["path"] = data[off + nameoff: off + size].split(b"\0")[0].decode()
            if cmd == 0xc:
                entry["timestamp"], entry["current"], entry["compat"] = struct.unpack_from("<III", data, off + 12)
        elif cmd == 0x2:
            entry["symoff"], entry["nsyms"], entry["stroff"], entry["strsize"] = struct.unpack_from("<IIII", data, off + 8)
        elif cmd == 0x80000022:
            entry["export_off"], entry["export_size"] = struct.unpack_from("<II", data, off + 8 + 4 * 8)
            entry["rebase_size"], entry["bind_size"] = struct.unpack_from("<I", data, off + 12)[0], struct.unpack_from("<I", data, off + 20)[0]
        elif cmd in (0x26, 0x29):
            entry["dataoff"], entry["datasize"] = struct.unpack_from("<II", data, off + 8)
        elif cmd == 0x1b:
            entry["uuid"] = data[off + 8: off + 24]
        info["cmds"].append(entry)
        off += size
    assert off == 32 + sizeofcmds
    return info


def code_directory(info):
    """Parse the ad-hoc signature: returns the CodeDirectory fields and the list of page hashes."""
    sig = [c for c in info["cmds"] if c["cmd"] == 0x1d][0]
    blob = info["data"][sig["dataoff"]:sig["dataoff"] + sig["datasize"]]
    magic, length, count = struct.unpack_from(">III", blob, 0)
    assert magic == 0xfade0cc0 and length <= len(blob) and count >= 1
    cd = None
    for i in range(count):
        kind, offset = struct.unpack_from(">II", blob, 12 + 8 * i)
        if kind == 0:
            cd = blob[offset:]
    assert cd is not None
    (cmagic, clen, version, flags, hash_off, ident_off, nspecial, nslots, limit) = struct.unpack_from(">IIIIIIIII", cd, 0)
    hash_size, hash_type, platform, page_size = struct.unpack_from(">BBBB", cd, 36)
    spare2, scatter, team, spare3, limit64, seg_base, seg_limit, seg_flags = struct.unpack_from(">IIIIQQQQ", cd, 40)
    ident = cd[ident_off:cd.index(b"\0", ident_off)].decode()
    hashes = [cd[hash_off + 32 * i: hash_off + 32 * (i + 1)] for i in range(nslots)]
    return {"magic": cmagic, "length": clen, "version": version, "flags": flags, "nspecial": nspecial, "nslots": nslots, "limit": limit, "hash_size": hash_size,
            "hash_type": hash_type, "platform": platform, "page_size": page_size, "seg_base": seg_base, "seg_limit": seg_limit, "seg_flags": seg_flags,
            "ident": ident, "hashes": hashes, "sig_offset": sig["dataoff"], "sig_size": sig["datasize"]}


def signature_problems(info):
    """Everything the signature must satisfy; an empty list means valid."""
    cd = code_directory(info)
    bad = []
    if cd["magic"] != 0xfade0c02:
        bad.append("not a CodeDirectory")
    if cd["hash_type"] != 2 or cd["hash_size"] != 32 or cd["page_size"] != 12:
        bad.append("not SHA-256 over 4 KiB pages")
    if cd["limit"] != cd["sig_offset"]:
        bad.append("codeLimit %d is not the signature offset %d" % (cd["limit"], cd["sig_offset"]))
    if cd["nslots"] != -(-cd["limit"] // 4096):
        bad.append("wrong number of page slots")
    for i, h in enumerate(cd["hashes"]):
        page = info["data"][i * 4096: min((i + 1) * 4096, cd["limit"])]
        if hashlib.sha256(page).digest() != h:
            bad.append("page %d hash differs" % i)
            break
    if cd["flags"] & 2 == 0:
        bad.append("not ad-hoc")
    return bad


def trie_symbols(data, off, size):
    """The names and addresses an export trie holds (an independent reader of the format)."""
    found = {}

    def uleb(pos):
        value = shift = 0
        while True:
            byte = data[pos]
            pos += 1
            value |= (byte & 0x7f) << shift
            shift += 7
            if not byte & 0x80:
                return value, pos

    def walk(node, prefix):
        pos = off + node
        terminal, pos = uleb(pos)
        if terminal:
            _flags, p = uleb(pos)
            address, _ = uleb(p)
            found[prefix] = address
        pos += terminal if terminal else 0
        count = data[pos]
        pos += 1
        for _ in range(count):
            end = data.index(b"\0", pos)
            label = data[pos:end].decode()
            child, pos = uleb(end + 1)
            assert 0 < child < size, "trie edge outside the trie"
            walk(child, prefix + label)

    walk(0, "")
    return found


def layout_problems(info, style="dyld"):
    bad = []
    data, segs = info["data"], info["segments"]
    if (info["magic"], info["cputype"], info["filetype"]) != (0xfeedfacf, 0x0100000c, 2):
        bad.append("header")
    order = [c["segment"]["name"] for c in info["cmds"] if "segment" in c]
    if order[:2] != ["__PAGEZERO", "__TEXT"] or order[-1] != "__LINKEDIT":
        bad.append("segment order %s" % order)
    text, linkedit = segs["__TEXT"], segs["__LINKEDIT"]
    if text["vmaddr"] != BASE or text["fileoff"] != 0:
        bad.append("__TEXT must start the file at 0x100000000")
    if segs["__PAGEZERO"]["vmaddr"] != 0 or segs["__PAGEZERO"]["vmsize"] != BASE or segs["__PAGEZERO"]["initprot"] != 0:
        bad.append("__PAGEZERO")
    for s in segs.values():
        # lld leaves __LINKEDIT's vmsize unaligned (the kernel rounds it); we align it, but only the start has to be aligned
        if s["name"] != "__PAGEZERO" and (s["vmaddr"] % 16384 or (s["name"] != "__LINKEDIT" and s["vmsize"] % 16384) or s["fileoff"] % 16384 or s["filesize"] > s["vmsize"]):
            bad.append("%s is not 16 KiB aligned" % s["name"])
    if text["vmaddr"] + text["vmsize"] != linkedit["vmaddr"]:
        bad.append("segments are not contiguous in memory")
    if text["fileoff"] + text["filesize"] != linkedit["fileoff"]:
        bad.append("segments are not contiguous in the file")
    if linkedit["fileoff"] + linkedit["filesize"] != len(data):
        bad.append("__LINKEDIT does not end at the end of the file")
    if text["initprot"] != 5 or text["maxprot"] != 5:
        bad.append("__TEXT must be r-x")
    sig = [c for c in info["cmds"] if c["cmd"] == 0x1d][0]
    if not (linkedit["fileoff"] <= sig["dataoff"] and sig["dataoff"] + sig["datasize"] <= len(data)):
        bad.append("signature outside __LINKEDIT")
    for sec in info["sections"].values():
        if not (text["fileoff"] <= sec["offset"] and sec["offset"] + sec["size"] <= text["filesize"] and sec["addr"] - text["vmaddr"] == sec["offset"]):
            bad.append("section %s outside __TEXT or address != vmaddr + offset" % sec["name"])
    thread = [c for c in info["cmds"] if c["cmd"] == 0x5]
    main = [c for c in info["cmds"] if c["cmd"] == 0x80000028]
    t = info["sections"]["__text"]
    if style == "dyld":
        # the format macOS accepts: the kernel starts dyld, dyld loads libSystem and calls LC_MAIN's entry (the first real run on a Mac, macOS 27.2, killed the static format)
        if info["flags"] != MH_FLAGS_DYLD:
            bad.append("header flags %#x, expected NOUNDEFS|DYLDLINK|TWOLEVEL|PIE = %#x" % (info["flags"], MH_FLAGS_DYLD))
        if thread:
            bad.append("LC_UNIXTHREAD in a dyld executable")
        if len(main) != 1 or main[0]["size"] != 24 or main[0]["stacksize"] != 0:
            bad.append("LC_MAIN")
        elif not (t["offset"] <= main[0]["entryoff"] < t["offset"] + t["size"]) or main[0]["entryoff"] % 4:
            bad.append("LC_MAIN entry outside __text")
        dyld = [c for c in info["cmds"] if c["cmd"] == 0xe]
        if len(dyld) != 1 or dyld[0]["path"] != "/usr/lib/dyld":
            bad.append("LC_LOAD_DYLINKER must name /usr/lib/dyld")
        libs = [c for c in info["cmds"] if c["cmd"] == 0xc]
        if len(libs) != 1 or libs[0]["path"] != "/usr/lib/libSystem.B.dylib" or libs[0]["compat"] != 0x10000:
            bad.append("LC_LOAD_DYLIB must link /usr/lib/libSystem.B.dylib (compatibility 1.0.0): dyld refuses an executable without libSystem")
        if len([c for c in info["cmds"] if c["cmd"] == 0x1b]) != 1:
            bad.append("LC_UUID")
        # every linkedit blob lies inside __LINKEDIT, before the signature, and they do not overlap
        spans = []
        for c in info["cmds"]:
            if c["cmd"] == 0x80000022:
                spans.append(("export trie", c["export_off"], c["export_size"]))
                if c["rebase_size"] or c["bind_size"]:
                    bad.append("this writer has nothing to rebase or bind")
            if c["cmd"] == 0x2:
                spans += [("symtab", c["symoff"], 16 * c["nsyms"]), ("strtab", c["stroff"], c["strsize"])]
            if c["cmd"] in (0x26, 0x29):
                spans.append((c["name"], c["dataoff"], c["datasize"]))
        spans.sort(key=lambda x: (x[1], x[2]))
        end = linkedit["fileoff"]
        for label, off, size in spans:
            if off < end or off + size > sig["dataoff"] or off % 8:
                bad.append("%s at %d (+%d) overlaps or lies outside the linkedit area" % (label, off, size))
            end = max(end, off + size)
        if sig["dataoff"] % 16 or sig["datasize"] % 16:
            bad.append("the signature is not 16-byte aligned")
        dyld_info = [c for c in info["cmds"] if c["cmd"] == 0x80000022][0]
        symbols = trie_symbols(info["data"], dyld_info["export_off"], dyld_info["export_size"])
        if symbols.get("__mh_execute_header") != 0 or symbols.get("_start") != main[0]["entryoff"]:
            bad.append("export trie %r does not describe the header and the entry" % symbols)
    else:
        if info["flags"] != (1 if style == "static" else 0x200001):
            bad.append("flags of a %s file" % style)
        if len(thread) != 1 or thread[0]["flavor"] != 6 or thread[0]["count"] != 68 or thread[0]["size"] != 8 + 8 + 4 * 68:
            bad.append("LC_UNIXTHREAD")
        elif not (t["addr"] <= thread[0]["pc"] < t["addr"] + t["size"]) or thread[0]["pc"] % 4:
            bad.append("entry point outside __text")
        if any(c["cmd"] in (0xe, 0xc, 0x80000028) for c in info["cmds"]):
            bad.append("dyld load commands present")
    return bad


class Reader(unittest.TestCase):
    def test_structure_of_both_demos(self):
        for demo in ("exit42", "hello", "sysdemo"):
            with self.subTest(demo=demo):
                info = parse(demos() / demo)
                self.assertEqual(layout_problems(info), [])
                # the same sequence of load commands as ld64.lld writes for an executable that links libSystem (AgainstLlvm checks that against the real linker)
                self.assertEqual([c["name"] for c in info["cmds"]], ["SEGMENT_64", "SEGMENT_64", "SEGMENT_64", "DYLD_INFO_ONLY", "SYMTAB", "DYSYMTAB", "LOAD_DYLINKER", "UUID",
                                                                     "BUILD_VERSION", "MAIN", "LOAD_DYLIB", "FUNCTION_STARTS", "DATA_IN_CODE", "CODE_SIGNATURE"])
                self.assertEqual(info["flags"], MH_FLAGS_DYLD)

    def test_diagnostic_styles_keep_the_old_structure(self):
        """"static" is the format the first Mac run (macOS 27.2) killed; "static_pie" adds only MH_PIE.  Both stay as diagnostics for verify_macho_on_mac.sh."""
        for style, flags in (("static", 1), ("static_pie", 0x200001)):
            for demo in ("exit42", "hello", "sysdemo"):
                with self.subTest(style=style, demo=demo):
                    info = parse(demos(style) / demo)
                    self.assertEqual(layout_problems(info, style), [])
                    self.assertEqual(signature_problems(info), [])
                    self.assertEqual([c["name"] for c in info["cmds"]], ["SEGMENT_64", "SEGMENT_64", "SEGMENT_64", "UNIXTHREAD", "BUILD_VERSION", "CODE_SIGNATURE"])
                    self.assertEqual(info["flags"], flags)

    def test_the_default_is_never_the_format_macos_killed(self):
        """Regression for the Mac run on f816fa8: no LC_UNIXTHREAD, no missing dyld, no missing PIE, no missing libSystem in the default executables."""
        for demo in ("exit42", "hello", "sysdemo"):
            info = parse(demos() / demo)
            kinds = {c["cmd"] for c in info["cmds"]}
            self.assertNotIn(0x5, kinds, "LC_UNIXTHREAD")
            self.assertIn(0xe, kinds, "LC_LOAD_DYLINKER")
            self.assertIn(0xc, kinds, "LC_LOAD_DYLIB (libSystem)")
            self.assertIn(0x80000028, kinds, "LC_MAIN")
            self.assertTrue(info["flags"] & 0x200000, "MH_PIE")
            self.assertTrue(info["flags"] & 0x4, "MH_DYLDLINK")

    def test_signature_is_valid_and_has_the_shape_of_a_linker_signature(self):
        for demo in ("exit42", "hello", "sysdemo"):
            with self.subTest(demo=demo):
                info = parse(demos() / demo)
                self.assertEqual(signature_problems(info), [])
                cd = code_directory(info)
                self.assertEqual((cd["version"], cd["flags"], cd["nspecial"], cd["platform"], cd["seg_base"], cd["seg_limit"], cd["seg_flags"]),
                                 (0x20400, 0x20002, 0, 0, 0, info["segments"]["__TEXT"]["filesize"], 1))
                self.assertEqual(cd["ident"], "yumiscript-" + demo)
                self.assertEqual(cd["limit"], cd["sig_offset"])      # the signature covers __LINKEDIT as well as __TEXT
                self.assertEqual(cd["nslots"], 5)

    def test_verifier_detects_damage(self):
        info = parse(demos() / "hello")
        for position in (700, 736, 770, 4096 + 5, 16383, 16390, 16440, 16500):
            with self.subTest(position=position):
                broken = bytearray(info["data"])
                broken[position] ^= 1
                path = work() / "broken"
                path.write_bytes(bytes(broken))
                try:
                    problems = signature_problems(parse(path)) + layout_problems(parse(path))
                except (AssertionError, ValueError, KeyError, IndexError, struct.error):
                    continue    # a damaged load command is detected by the reader itself
                self.assertNotEqual(problems, [])

    def test_code_is_what_the_demo_says(self):
        info = parse(demos() / "hello")
        text = info["sections"]["__text"]
        code = info["data"][text["offset"]:text["offset"] + text["size"]]
        words = struct.unpack("<%dI" % (len(code) // 4), code)
        self.assertEqual(words[2:], (0xD2800020, 0xD28004A2, 0xD2800090, 0xD4001001, 0xD2800000, 0xD2800030, 0xD4001001))   # mov x0,#1; mov x2,#37; mov x16,#4; svc #0x80; mov x0,#0; mov x16,#1; svc
        const = info["sections"]["__cstring"]
        self.assertEqual(info["data"][const["offset"]:const["offset"] + const["size"]], b"Hello from YumiScript on macOS arm64\n\0")
        # the adrp/add pair addresses exactly that string
        adrp, add = words[0], words[1]
        immlo, immhi = (adrp >> 29) & 3, (adrp >> 5) & 0x7FFFF
        page = ((immhi << 2 | immlo) << 12) + (text["addr"] & ~0xFFF)
        self.assertEqual(page + ((add >> 10) & 0xFFF), const["addr"])


class AgainstLlvm(unittest.TestCase):
    def test_llvm_tools_read_and_disassemble_the_files(self):
        objdump, otool = llvm_tool("llvm-objdump"), llvm_tool("llvm-otool")
        require(self, objdump is not None, "llvm-objdump missing")
        for demo, expected in (("exit42", ["mov\tx0, #0x2a", "mov\tx16, #0x1", "svc\t#0x80"]), ("hello", ["adrp\tx1, 0", "mov\tx2, #0x25", "mov\tx16, #0x4", "svc\t#0x80", "mov\tx16, #0x1"])):
            with self.subTest(demo=demo):
                headers = subprocess.run([objdump, "--macho", "--private-headers", str(demos() / demo)], capture_output=True, text=True)
                self.assertEqual(headers.returncode, 0, headers.stderr)
                for needle in ("MH_MAGIC_64   ARM64", "EXECUTE", "LC_MAIN", "LC_LOAD_DYLINKER", "LC_LOAD_DYLIB", "/usr/lib/libSystem.B.dylib", "LC_CODE_SIGNATURE", "LC_BUILD_VERSION",
                               "__PAGEZERO", "NOUNDEFS", "DYLDLINK", "TWOLEVEL", "PIE"):
                    self.assertIn(needle, headers.stdout)
                dis = subprocess.run([objdump, "--macho", "-d", "--triple=arm64-apple-macos", str(demos() / demo)], capture_output=True, text=True)
                self.assertEqual(dis.returncode, 0, dis.stderr)
                for needle in expected:
                    self.assertIn(needle, dis.stdout)
                self.assertNotIn("<unknown>", dis.stdout)
                if otool:
                    listing = subprocess.run([otool, "-l", str(demos() / demo)], capture_output=True, text=True)
                    self.assertEqual(listing.returncode, 0, listing.stderr)
                    self.assertIn("LC_CODE_SIGNATURE", listing.stdout)

    def link_oracle(self, libsystem):
        """A real linker's executable for the same one-instruction-sequence program: ld64.lld, or `lld -flavor darwin`.  With libsystem=True it links the stub /usr/lib/libSystem."""
        clang = llvm_tool("clang")
        ld = llvm_tool("ld64.lld")
        lld = llvm_tool("lld")
        require(self, clang is not None and (ld is not None or lld is not None), "clang and lld (ld64.lld or lld -flavor darwin) are needed as the independent oracle")
        src = work() / "oracle.s"
        src.write_text(".text\n.globl _start\n.p2align 2\n_start:\n  mov x0, #42\n  mov x16, #1\n  svc #0x80\n")
        obj, exe = work() / "oracle.o", work() / ("oracle-sys" if libsystem else "oracle")
        subprocess.run([clang, "--target=arm64-apple-macos11", "-c", str(src), "-o", str(obj)], check=True, capture_output=True)
        command = [ld] if ld is not None else [lld, "-flavor", "darwin"]
        command += ["-arch", "arm64", "-platform_version", "macos", "11.0.0", "11.0.0", "-e", "_start", "-o", str(exe), str(obj)]
        if libsystem:
            (work() / "libSystem.tbd").write_text("--- !tapi-tbd\ntbd-version:     4\ntargets:         [ arm64-macos ]\ninstall-name:    '/usr/lib/libSystem.B.dylib'\n"
                                                 "current-version: 1311\nexports:\n  - targets:         [ arm64-macos ]\n    symbols:         [ dyld_stub_binder ]\n...\n")
            command += ["-L", str(work()), "-lSystem"]
        subprocess.run(command, check=True, capture_output=True)
        return parse(exe)

    def test_signature_shape_equals_ld64_lld(self):
        oracle = self.link_oracle(False)
        # the verifier accepts a signature that a real linker wrote ...
        self.assertEqual(signature_problems(oracle), [])
        ours = code_directory(parse(demos() / "exit42"))
        theirs = code_directory(oracle)
        # ... and our CodeDirectory has the same shape
        for key in ("magic", "version", "flags", "nspecial", "hash_size", "hash_type", "platform", "page_size", "seg_base", "seg_flags"):
            self.assertEqual(ours[key], theirs[key], key)
        self.assertEqual(theirs["seg_limit"], 16384)
        self.assertEqual(ours["seg_limit"], 16384)
        self.assertEqual(theirs["limit"], theirs["sig_offset"])
        self.assertEqual(ours["limit"], ours["sig_offset"])
        self.assertEqual(ours["sig_size"] % 16, theirs["sig_size"] % 16)
        self.assertEqual(oracle["segments"]["__TEXT"]["vmaddr"], BASE)
        self.assertEqual(oracle["segments"]["__TEXT"]["initprot"], parse(demos() / "exit42")["segments"]["__TEXT"]["initprot"])

    def test_header_and_load_commands_equal_ld64_lld(self):
        """The test that was missing when the first Mac run killed the static format: a real linker never writes LC_UNIXTHREAD, never omits MH_PIE | MH_DYLDLINK,
        never omits dyld and libSystem for an arm64 executable.  Header flags, the sequence of load commands, the dyld and libSystem paths, the segment protections
        and the section layout of our files must equal what the linker writes for the same program linked against libSystem."""
        oracle = self.link_oracle(True)
        self.assertEqual(layout_problems(oracle), [])        # the reader's rules accept the real linker's file ...
        self.assertEqual(oracle["flags"], MH_FLAGS_DYLD)
        self.assertFalse(any(c["cmd"] == 0x5 for c in oracle["cmds"]))
        for demo in ("exit42", "hello", "sysdemo"):
            with self.subTest(demo=demo):
                ours = parse(demos() / demo)
                self.assertEqual(ours["flags"], oracle["flags"])
                self.assertEqual((ours["magic"], ours["cputype"], ours["cpusubtype"], ours["filetype"]), (oracle["magic"], oracle["cputype"], oracle["cpusubtype"], oracle["filetype"]))
                self.assertEqual([c["cmd"] for c in ours["cmds"]], [c["cmd"] for c in oracle["cmds"]])
                self.assertEqual([c["size"] for c in ours["cmds"] if c["cmd"] != 0x32 and "segment" not in c], [c["size"] for c in oracle["cmds"] if c["cmd"] != 0x32 and "segment" not in c])
                for kind in (0xe, 0xc):
                    a = [c for c in ours["cmds"] if c["cmd"] == kind][0]
                    b = [c for c in oracle["cmds"] if c["cmd"] == kind][0]
                    self.assertEqual(a["path"], b["path"])
                self.assertEqual([c["compat"] for c in ours["cmds"] if c["cmd"] == 0xc], [c["compat"] for c in oracle["cmds"] if c["cmd"] == 0xc])
                for seg in ("__PAGEZERO", "__TEXT", "__LINKEDIT"):
                    for key in ("vmaddr", "maxprot", "initprot"):
                        self.assertEqual(ours["segments"][seg][key], oracle["segments"][seg][key], "%s %s" % (seg, key))
                self.assertEqual(ours["sections"]["__text"]["flags"], oracle["sections"]["__text"]["flags"])
                self.assertEqual(ours["sections"]["__text"]["align"], oracle["sections"]["__text"]["align"])
                # LC_MAIN: same field layout; the entry is the first byte of __text in both kinds of file
                self.assertEqual([c["stacksize"] for c in ours["cmds"] if c["cmd"] == 0x80000028], [0])
                self.assertEqual([c["entryoff"] for c in ours["cmds"] if c["cmd"] == 0x80000028], [ours["sections"]["__text"]["offset"]])
                # symbols and strings: the same two external symbols as the linker's file
                sym = [c for c in ours["cmds"] if c["cmd"] == 0x2][0]
                osym = [c for c in oracle["cmds"] if c["cmd"] == 0x2][0]
                self.assertEqual(sym["nsyms"], osym["nsyms"] - 1)           # the linker adds the undefined dyld_stub_binder that libSystem's stub exports
                self.assertEqual(sym["symoff"] % 8, 0)


class Generator(unittest.TestCase):
    def test_native_generator_writes_the_same_files_as_the_reference(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        require(self, compiler() is not None, "native compiler not found")
        gen = work() / "macho_gen"
        done = build_native(TARGET / "macho_main.yus", gen)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = work() / "native"
        out.mkdir(exist_ok=True)
        run = subprocess.run([str(gen), str(out)], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        for demo in ("exit42", "hello", "sysdemo"):
            self.assertEqual((out / demo).read_bytes(), (demos() / demo).read_bytes(), demo)
        for style in ("static", "static_pie"):
            out = work() / ("native-" + style)
            out.mkdir(exist_ok=True)
            run = subprocess.run([str(gen), str(out), style], capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stderr)
            for demo in ("exit42", "hello", "sysdemo"):
                self.assertEqual((out / demo).read_bytes(), (demos(style) / demo).read_bytes(), "%s %s" % (style, demo))

    def test_verification_script_refuses_to_run_off_a_mac(self):
        script = ROOT / "platform" / "verify_macho_on_mac.sh"
        self.assertTrue(script.exists())
        done = subprocess.run(["sh", str(script)], capture_output=True, text=True)
        if sys.platform == "darwin":
            self.skipTest("on a Mac the script is the thing to run, not to test")
        self.assertEqual(done.returncode, 2)
        self.assertIn("RESULT: NOT RUN", done.stdout)


if __name__ == "__main__":
    unittest.main()

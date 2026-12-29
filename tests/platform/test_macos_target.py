"""The target `aarch64-macos` (selfhost/native/targets/macho/darwin_rt.yus, macho_image.yus) and what the AArch64 code generator gained with it (green threads, tick
handler, names of the target, --symbols, --coverage).

NOTHING HERE RUNS ON macOS.  Two kinds of evidence:
  * structure: an independent reader and LLVM's tools read the files; load commands and bind information are compared with a file ld64.lld writes;
  * behaviour under a MODEL: tests/platform/programs/machorun.c loads the Mach-O file on Linux AArch64 (qemu-aarch64) and plays dyld and libSystem.  It is written from Darwin's
    documented ABI, separately from the code it checks, and destroys every caller-saved register; it is not Apple's system.  Only the Mac kit (platform/make_mac_kit.py) answers for that.
The programs of the kit also run as Linux AArch64 executables under qemu-aarch64.
Needs qemu-aarch64-static, clang, lld, llvm (sh platform/fetch_test_tools.sh) and binfmt_misc in a user namespace."""
import atexit
import os
from pathlib import Path
import re
import shutil
import time
import signal
import struct
import subprocess
import tempfile
import unittest

import test_macho as macho
from _support import PROGRAMS, ROOT, applicable, build_native, compiler, host_is_linux_x86_64, llvm_tool, require, tool

TARGETS = ROOT / "selfhost" / "native" / "targets"
MODEL_SOURCE = PROGRAMS / "machorun.c"
LANGUAGE = ["a64_scalars", "a64_numeric", "a64_strings", "a64_collections", "a64_closures", "a64_exceptions", "a64_gc"]
SYSTEM = ["mac_system", "mac_parallel", "mac_net", "mac_green", "mac_web", "mac_sqlite"]
_cache = {}


def work():
    if "work" not in _cache:
        _cache["work"] = Path(tempfile.mkdtemp(prefix="yumiscript-mactarget-"))
        atexit.register(shutil.rmtree, str(_cache["work"]), True)
    return _cache["work"]


def built(source, target, *flags):
    key = (str(source), target, flags)
    if key not in _cache:
        out = work() / ("p%d" % len(_cache)) / Path(source).stem
        out.parent.mkdir()
        done = build_native(source, out, "--target=" + target, *flags)
        assert done.returncode == 0, done.stdout + done.stderr
        _cache[key] = out
    return _cache[key]


def variant(source, *flags):
    """A build of the stand-alone driver main_a64.yus, which knows the variants of the kit."""
    if "driver" not in _cache:
        exe = work() / "main_a64"
        done = build_native(TARGETS / "aarch64" / "main_a64.yus", exe)
        assert done.returncode == 0, done.stdout + done.stderr
        _cache["driver"] = exe
    key = (str(source), flags)
    if key not in _cache:
        out = work() / ("v%d" % len(_cache))
        done = subprocess.run([str(_cache["driver"]), "build", str(source), "-o", str(out), "--os=macos", "--runtime-dir=" + str(ROOT / "selfhost" / "native" / "rt"), *flags],
                              capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        _cache[key] = out
    return _cache[key]


def model():
    if "model" not in _cache:
        out = work() / "machorun"
        done = subprocess.run(["clang", "--target=aarch64-linux-gnu", "-static", "-nostdlib", "-ffreestanding", "-O1", "-fno-stack-protector", "-fuse-ld=lld", str(MODEL_SOURCE), "-o", str(out)],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        _cache["model"] = out
    return _cache["model"]


def helpers(target):
    """The directory with the SQLite helper for a target."""
    key = "helpers " + target
    if key not in _cache:
        d = work() / ("helpers-" + target)
        d.mkdir()
        done = build_native(ROOT / "selfhost" / "helpers" / "yhp_sqlite.yus", d / "yhp-sqlite", "--target=" + target)
        assert done.returncode == 0, done.stdout + done.stderr
        _cache[key] = d
    return _cache[key]


def run(exe, *argv, how="native", env=None, timeout=300, helper_target=None):
    """how: native | qemu (Linux AArch64 executables, also as child processes) | model (Mach-O executables, also as child processes)"""
    scratch = Path(tempfile.mkdtemp(dir=work()))
    full = {"PATH": os.environ.get("PATH", ""), "YUMI_KIT_VALUE": "значение 1", **(env or {})}
    for name in ("YUMI_PLATFORM_TOOLS", "HOME", "LD_LIBRARY_PATH"):
        if name in os.environ:
            full[name] = os.environ[name]
    if helper_target:
        full["YUMI_HELPER_DIR"] = str(helpers(helper_target))
    prefix = []
    if how == "qemu":
        prefix = ["sh", str(ROOT / "platform" / "with_binfmt.sh")]
    if how == "model":
        prefix = ["sh", str(ROOT / "platform" / "with_macho_model.sh")]
        full["MACHORUN"] = str(model())
    return subprocess.run([*prefix, str(exe), *argv], capture_output=True, text=True, cwd=scratch, env=full, stdin=subprocess.DEVNULL, timeout=timeout)


class Case(unittest.TestCase):
    def setUp(self):
        applicable(self, host_is_linux_x86_64(), "the compiler used here is a Linux x86-64 executable")
        require(self, compiler() is not None, "native compiler")

    def need_emulator(self, with_model=True):
        require(self, tool("qemu-aarch64-static") is not None, "qemu-aarch64-static")
        if with_model:
            require(self, shutil.which("clang") is not None and shutil.which("ld.lld") is not None, "clang and lld for the model of libSystem")
            require(self, subprocess.run(["unshare", "-Urm", "true"], capture_output=True).returncode == 0, "an unprivileged user namespace")


def u32(data, at):
    return struct.unpack_from("<I", data, at)[0]


def bound_pointers(info):
    """[(address, symbol)] from the bind opcodes or the chained fixups, decoded here from the format's description."""
    data = info["data"]
    segs = [c["segment"] for c in info["cmds"] if "segment" in c]
    found = []
    for c in info["cmds"]:
        if c["cmd"] == 0x80000022 and c["bind_size"]:
            at = u32(data, c["offset"] + 16)
            end, symbol, address = at + c["bind_size"], None, None
            while at < end:
                op, imm = data[at] & 0xf0, data[at] & 15
                at += 1
                if op == 0:
                    break
                if op == 0x40:
                    stop = data.index(b"\0", at)
                    symbol, at = data[at:stop].decode(), stop + 1
                elif op == 0x70:
                    shift = value = 0
                    while True:
                        value |= (data[at] & 127) << shift
                        shift, at = shift + 7, at + 1
                        if not data[at - 1] & 128:
                            break
                    address = segs[imm]["vmaddr"] + value
                elif op == 0x90:
                    found.append((address, symbol))
                    address += 8
                elif (op, imm) not in ((0x10, 1), (0x50, 1)):
                    raise AssertionError("bind opcode %#x" % (op | imm))
        if c["cmd"] == 0x80000034:
            base = u32(data, c["offset"] + 8)
            starts, imports, names, count = base + u32(data, base + 4), base + u32(data, base + 8), base + u32(data, base + 12), u32(data, base + 16)
            assert u32(data, starts) == len(segs)
            for i, seg in enumerate(segs):
                if u32(data, starts + 4 + 4 * i):
                    s = starts + u32(data, starts + 4 + 4 * i)
                    at = seg["fileoff"] + struct.unpack_from("<H", data, s + 22)[0]
                    while True:
                        value = struct.unpack_from("<Q", data, at)[0]
                        assert value >> 63 == 1 and value & 0xffffff < count
                        entry = u32(data, imports + 4 * (value & 0xffffff))
                        assert entry & 0x1ff == 1
                        name = names + (entry >> 9)
                        found.append((seg["vmaddr"] + at - seg["fileoff"], data[name:data.index(b"\0", name)].decode()))
                        step = value >> 51 & 0xfff
                        if not step:
                            break
                        at += 4 * step
    return found


class Structure(Case):
    HELLO = ROOT / "examples" / "hello.yus"

    def files(self):
        return {"info": built(self.HELLO, "aarch64-macos"), "chained": variant(self.HELLO, "--mac-fixups=chained"), "raw": variant(self.HELLO, "--mac-access=raw")}

    def test_segments_signature_and_entry(self):
        for name, path in self.files().items():
            with self.subTest(variant=name):
                info = macho.parse(path)
                self.assertEqual(macho.signature_problems(info), [])
                self.assertEqual(info["flags"], macho.MH_FLAGS_DYLD)
                order = [c["segment"]["name"] for c in info["cmds"] if "segment" in c]
                self.assertEqual(order, ["__PAGEZERO", "__TEXT", "__DATA", "__LINKEDIT"])
                where, at = 0, 0
                for seg in list(info["segments"].values())[1:]:
                    self.assertEqual((seg["vmaddr"] - macho.BASE, seg["fileoff"]), (where, at), seg["name"])
                    self.assertEqual((seg["vmaddr"] % 16384, seg["vmsize"] % 16384, seg["fileoff"] % 16384), (0, 0, 0))
                    self.assertLessEqual(seg["filesize"], seg["vmsize"])
                    where, at = where + seg["vmsize"], at + seg["filesize"]
                self.assertEqual(at, len(info["data"]))
                self.assertEqual([(s["initprot"], s["maxprot"]) for s in info["segments"].values()], [(0, 0), (5, 5), (3, 3), (1, 1)], "nothing is writable and executable")
                text, const, bss = info["sections"]["__text"], info["sections"]["__const"], info["sections"]["__bss"]
                main = [c for c in info["cmds"] if c["cmd"] == 0x80000028][0]
                self.assertEqual(main["entryoff"], text["offset"])
                self.assertEqual((const["addr"] % 16, bss["addr"] % 16, bss["flags"], bss["offset"]), (0, 0, 1, 0))
                self.assertLessEqual(bss["addr"] + bss["size"], info["segments"]["__DATA"]["vmaddr"] + info["segments"]["__DATA"]["vmsize"])

    def test_imports_are_bound_and_declared(self):
        seen = {}
        for name, path in self.files().items():
            with self.subTest(variant=name):
                info = macho.parse(path)
                got = info["sections"]["__got"]
                pointers = bound_pointers(info)
                self.assertEqual([p[0] for p in pointers], [got["addr"] + 8 * i for i in range(got["size"] // 8)])
                symtab = [c for c in info["cmds"] if c["cmd"] == 2][0]
                undefined = []
                for i in range(symtab["nsyms"]):
                    strx, kind, _sect, desc, _value = struct.unpack_from("<IBBHQ", info["data"], symtab["symoff"] + 16 * i)
                    if kind == 1:
                        self.assertEqual(desc, 0x100, "library ordinal 1")
                        start = symtab["stroff"] + strx
                        undefined.append(info["data"][start:info["data"].index(b"\0", start)].decode())
                self.assertEqual([p[1] for p in pointers], undefined)
                self.assertEqual(len(set(undefined)), len(undefined))
                seen[name] = undefined
        self.assertEqual(seen["info"], seen["chained"])
        self.assertEqual(seen["raw"], [])
        self.assertIn("_write", seen["info"])
        self.assertLess(len(seen["info"]), 20, "hello imports only what it uses")

    def test_load_commands_equal_ld64_lld(self):
        require(self, shutil.which("clang") is not None and shutil.which("ld64.lld") is not None, "clang and ld64.lld")
        import importlib.util
        os.environ.setdefault("YUMIC", str(compiler()))
        os.environ.setdefault("A64C", "")
        spec = importlib.util.spec_from_file_location("make_mac_kit", ROOT / "platform" / "make_mac_kit.py")
        kit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kit)
        d = work() / "lld"
        d.mkdir(exist_ok=True)
        (d / "c.s").write_text(kit.CONTROL_S)
        (d / "libSystem.tbd").write_text(kit.CONTROL_TBD)
        subprocess.run(["clang", "--target=arm64-apple-macos11", "-c", str(d / "c.s"), "-o", str(d / "c.o")], check=True)
        for ours, flag in (("info", "-no_fixup_chains"), ("chained", "-fixup_chains")):
            with self.subTest(variant=ours):
                subprocess.run(["ld64.lld", "-arch", "arm64", "-platform_version", "macos", "11.0", "11.0", "-adhoc_codesign", flag, "-o", str(d / "out"), str(d / "c.o"), str(d / "libSystem.tbd")], check=True)
                theirs, mine = macho.parse(d / "out"), macho.parse(self.files()[ours])
                self.assertEqual(theirs["flags"], mine["flags"])
                # the linker has one more segment (__DATA_CONST for the pointers); everything after the segments is the same list
                self.assertEqual([c["cmd"] for c in theirs["cmds"] if c["cmd"] != 0x19], [c["cmd"] for c in mine["cmds"] if c["cmd"] != 0x19])
                self.assertEqual([p[1] for p in bound_pointers(theirs)], ["__exit", "_write"], "the reader of this test understands the linker's file")
                self.assertEqual({k: v for k, v in macho.code_directory(theirs).items() if k in ("version", "flags", "hash_type", "page_size", "seg_flags")},
                                 {k: v for k, v in macho.code_directory(mine).items() if k in ("version", "flags", "hash_type", "page_size", "seg_flags")})

    def test_llvm_reads_the_bind_information(self):
        objdump = llvm_tool("llvm-objdump")
        require(self, objdump is not None, "llvm-objdump")
        for name, option in (("info", "--bind"), ("chained", "--dyld-info")):
            text = subprocess.run([objdump, "--macho", option, str(self.files()[name])], capture_output=True, text=True, check=True).stdout
            rows = re.findall(r"__(?:got|bss)\s+0x([0-9A-Fa-f]+).*libSystem\s+(\S+)", text)
            info = macho.parse(self.files()[name])
            data = next(c["segment"] for c in info["cmds"] if c.get("segment", {}).get("name") == "__DATA")
            # llvm-objdump adds the offset in the segment to the first SECTION of the segment, dyld adds it to the segment itself (ImageLoaderMachO: segActualLoadAddress).  The two differ
            # by the 8 bytes before __got when the number of imported functions is odd; the last pointer is then printed as one of __bss
            ahead = data["sections"][0]["addr"] - data["vmaddr"]
            self.assertIn(ahead, (0, 8))
            self.assertEqual([(int(at, 16) - ahead, symbol) for at, symbol in rows], bound_pointers(info))
            got = data["sections"][0]
            self.assertEqual([at for at, _ in bound_pointers(info)], list(range(got["addr"], got["addr"] + got["size"], 8)), "every pointer lies in __got")

    def test_every_system_call_of_the_runtime_has_a_macos_translation(self):
        text = (TARGETS / "macho" / "darwin_rt.yus").read_text()
        known = set()
        for table in ("DIRECT", "SHIMS"):
            body = re.search(r"let %s = \{(.*?)\}\n" % table, text).group(1)
            known |= {int(n) for n in re.findall(r"(?:^|, )(\d+):", body)}
        used = set()
        for path in (ROOT / "selfhost" / "native" / "rt").glob("*.yus"):
            code = "\n".join(line.split("//")[0] for line in path.read_text().splitlines())
            used |= {int(n) for n in re.findall(r"\bsys\((\d+)\b", code)}
        self.assertGreater(len(used), 45)
        self.assertEqual(sorted(used - known), [])

    def test_a_profile_other_than_v3_and_an_unknown_target_are_refused(self):
        for flags, code, words in ((["--profile=v1", "--target=aarch64-macos"], 1, "aarch64-macos target implements profile v3 only"), (["--profile=v3", "--target=arm-macos"], 2, "unknown target arm-macos")):
            done = subprocess.run([str(compiler()), "build", str(self.HELLO), "-o", str(work() / "no"), *flags], capture_output=True, text=True)
            self.assertEqual(done.returncode, code)
            self.assertIn(words, done.stdout)


class UnderTheModel(Case):
    """Mach-O executables under machorun (a model of libSystem on qemu-aarch64; not macOS)."""

    def setUp(self):
        super().setUp()
        self.need_emulator()

    def test_language_programs(self):
        for name in LANGUAGE:
            source = PROGRAMS / (name + ".yus")
            wanted = run(built(source, "x86_64-linux"))
            for label, exe in (("libsystem", built(source, "aarch64-macos")), ("raw", variant(source, "--mac-access=raw")), ("chained", variant(source, "--mac-fixups=chained"))):
                with self.subTest(program=name, variant=label):
                    seen = run(exe, how="model")
                    self.assertEqual((seen.returncode, seen.stdout, seen.stderr), (wanted.returncode, wanted.stdout, wanted.stderr))

    def test_a_child_dies_with_its_parent(self):
        """die_with_parent: the watcher of darwin_rt.yus ends the child of a killed program, goes when the child has ended, and is not there without the option."""
        exe = built(PROGRAMS / "mac_parent.yus", "aarch64-macos")

        def alive():
            found = {}
            for entry in Path("/proc").iterdir():
                if entry.name.isdigit():
                    try:
                        words = (entry / "cmdline").read_bytes().split(b"\0")
                    except OSError:
                        continue
                    if str(exe).encode() in words and b"unshare" not in words[0]:
                        found[int(entry.name)] = words
            return found

        def until(count, seconds=20):
            end = time.time() + seconds
            while time.time() < end and len(alive()) != count:
                time.sleep(0.1)
            return len(alive())
        done = run(exe, "1", how="model")
        self.assertRegex(done.stdout, r"^child \d+\nthe end of its output: true 0\n$")
        self.assertEqual(until(0), 0, "the watcher has ended with the child")
        env = {**os.environ, "MACHORUN": str(model())}
        for options, processes, left in (([], 3, 0), (["plain"], 2, 1)):
            with self.subTest(options=options):
                going = subprocess.Popen(["sh", str(ROOT / "platform" / "with_macho_model.sh"), str(exe), "60", *options], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env)
                try:
                    child = int(going.stdout.readline().split()[1])
                    self.assertEqual(until(processes), processes)
                    os.kill(going.pid, signal.SIGKILL)             # the shell and unshare have become the program
                    going.wait()
                    self.assertEqual(until(left), left)
                    self.assertEqual(list(alive()), [child] * left)
                finally:
                    going.stdout.close()
                    for pid in alive():
                        os.kill(pid, signal.SIGKILL)

    def test_system_programs(self):
        for name in SYSTEM:
            with self.subTest(program=name):
                source = PROGRAMS / (name + ".yus")
                argv = ["one", "two words", "три"] if name == "mac_system" else []
                wanted = run(built(source, "x86_64-linux"), *argv, helper_target="x86_64-linux")
                seen = run(built(source, "aarch64-macos"), *argv, how="model", helper_target="aarch64-macos")
                self.assertNotIn("FAIL", wanted.stdout)
                self.assertTrue(wanted.stdout.endswith("done\n"), wanted.stderr)
                self.assertEqual(seen.stdout, wanted.stdout.replace("platform Linux x86_64", "platform Darwin arm64"), seen.stderr)
                self.assertEqual((seen.returncode, seen.stderr), (0, wanted.stderr))

    def test_the_compiler_reaches_its_fixed_point(self):
        source = ROOT / "selfhost" / "yumic.yus"
        first = built(source, "aarch64-macos")
        second = work() / "second"
        done = run(first, "build", str(source), "-o", str(second), "--profile=v3", "--target=aarch64-macos", how="model", timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_the_model_notices_a_broken_file(self):
        good = built(ROOT / "examples" / "hello.yus", "aarch64-macos").read_bytes()
        broken = work() / "broken"
        broken.write_bytes(good.replace(b"_write\0", b"_wrote\0"))
        broken.chmod(0o755)
        done = run(broken, how="model")
        self.assertEqual(done.returncode, 99)
        self.assertIn("symbol not found in libSystem: _wrote", done.stderr)


class LinuxAarch64(Case):
    """The same programs as Linux AArch64 executables under qemu-aarch64 (user mode)."""

    def test_system_programs_and_green_threads(self):
        self.need_emulator(False)
        for name in SYSTEM:
            with self.subTest(program=name):
                source = PROGRAMS / (name + ".yus")
                argv = ["one", "two words", "три"] if name == "mac_system" else []
                wanted = run(built(source, "x86_64-linux"), *argv, helper_target="x86_64-linux")
                seen = run(built(source, "aarch64-linux"), *argv, how="qemu", helper_target="aarch64-linux")
                self.assertEqual(seen.stdout, wanted.stdout.replace("platform Linux x86_64", "platform Linux aarch64"), seen.stderr)
                self.assertEqual((seen.returncode, seen.stderr), (0, wanted.stderr))

    def test_green_threads_with_a_collection_at_every_allocation(self):
        self.need_emulator(False)
        source = work() / "stress.yus"
        source.write_text('import std.async as aa\nimport std.tasks as tasks\nfn f(n) {\n    var keep = []\n    for i in range(12) {\n        keep = keep + ["t" + str(n * i)]\n        tasks.sleep(0)\n    }\n    return keep\n}\n'
                          'print(aa.gather([fn() => f(1), fn() => f(2), fn() => f(3)]))\n')
        wanted = run(built(source, "x86_64-linux"), env={"YUMI_GC_STRESS": "1"})
        seen = run(built(source, "aarch64-linux"), how="qemu", env={"YUMI_GC_STRESS": "1"})
        self.assertEqual((seen.returncode, seen.stdout, seen.stderr), (0, wanted.stdout, ""))
        self.assertIn("t33", seen.stdout)

    def test_symbols_and_coverage(self):
        self.need_emulator(False)
        source = PROGRAMS / "a64_closures.yus"
        maps = {}
        for target, how in (("x86_64-linux", "native"), ("aarch64-linux", "qemu")):
            listing = work() / ("symbols-" + target)
            exe = built(source, target, "--symbols=" + str(listing), "--coverage")
            maps[target] = (work() / ("coverage-" + target), [line.split()[1] for line in listing.read_text().splitlines()])
            done = run(exe, how=how, env={"YUMI_COVERAGE_OUT": str(maps[target][0])})
            self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(maps["x86_64-linux"][1], maps["aarch64-linux"][1], "the same functions")
        self.assertEqual(maps["x86_64-linux"][0].read_bytes(), maps["aarch64-linux"][0].read_bytes(), "the same blocks were reached")


class Kit(Case):
    SCRIPT = ROOT / "platform" / "mac_kit" / "run.sh"

    def test_the_script_refuses_to_run_off_a_mac(self):
        done = subprocess.run(["sh", str(self.SCRIPT)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("только на Mac", done.stdout)

    def test_the_script_needs_nothing_installed(self):
        text = self.SCRIPT.read_text()
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for word in ("sudo", "brew", "xcode-select", "python", "curl", "spctl", "csrutil"):
            self.assertNotRegex(code, r"\b%s\b" % word)
        for shell in (["sh", "-n"], ["bash", "--posix", "-n"]):
            self.assertEqual(subprocess.run([*shell, str(self.SCRIPT)], capture_output=True).returncode, 0)

    def broken_kit(self, folder, how):
        """A kit in which every program answers with the shell commands of `how`."""
        kit = folder / "yumiscript-mac-kit"
        for name in ("bin", "expected/corpus", "src", "archive", "a/yumiscript-1"):
            (kit / name).mkdir(parents=True)
        (kit / "run.sh").write_bytes(self.SCRIPT.read_bytes())
        (kit / "KIT_ID").write_text("1.0.0, kit test\n")
        names = set(re.findall(r'"\$bin/([\w$-]+)"', self.SCRIPT.read_text())) - {"token"}
        for file in [*(kit / "bin" / n for n in names if "$" not in n), kit / "a/yumiscript-1/yumiscript"]:
            file.write_text("#!/bin/sh\n" + how + "\n")
            file.chmod(0o755)
        (kit / "expected/corpus/LIST").write_text("".join(f"{i:03d} x.yus\n" for i in range(41)))
        subprocess.run(["tar", "czf", kit / "archive/yumiscript-1-macos-arm64.tar.gz", "-C", kit / "a", "yumiscript-1"], check=True)
        return kit

    def environment(self):
        return {"PATH": "/usr/bin:/bin", "KIT_MODEL": "1", "HOME": "/nonexistent", "KIT_OPEN": "true"}

    def test_every_line_is_for_a_person_also_when_nothing_works(self):
        with tempfile.TemporaryDirectory() as d:
            kit = self.broken_kit(Path(d), "echo Segmentation fault >&2; exit 1")
            done = subprocess.run(["sh", kit / "run.sh"], capture_output=True, text=True, env=self.environment(), timeout=300)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            for line in done.stdout.splitlines():
                if line.strip(" .×"):
                    self.assertRegex(line, "[А-Яа-я]")
            self.assertEqual(done.stdout.count("Это не ваша ошибка"), 1)
            self.assertRegex(done.stdout, r"\nГотово: прошло \d+, не прошло \d\d\.")
            self.assertRegex(done.stdout, r"\nYUMISCRIPT MAC 1\.0\.0 .*\| НЕТ: control: exit42")
            self.assertIn("Segmentation fault", (kit / "yumiscript-mac-result.txt").read_text())
            self.assertFalse((kit / "work").exists())

    def test_ctrl_c_stops_it_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as d:
            kit = self.broken_kit(Path(d), "exec sleep 77")
            run = subprocess.Popen(["sh", kit / "run.sh"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.environment(), start_new_session=True,
                                   preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))      # a test run in the background inherits an ignored Ctrl+C, a Terminal does not
            time.sleep(1.5)
            os.killpg(run.pid, signal.SIGINT)
            self.addCleanup(lambda: run.poll() is None and os.killpg(run.pid, signal.SIGKILL))
            out, err = run.communicate(timeout=20)
            self.assertEqual((run.returncode, err), (130, ""))
            self.assertIn("Проверка остановлена", out)
            self.assertFalse((kit / "work").exists())

    def test_a_kit_that_was_not_unpacked_whole(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "run.sh").write_bytes(self.SCRIPT.read_bytes())
            done = subprocess.run(["sh", Path(d) / "run.sh"], capture_output=True, text=True, env=self.environment())
            self.assertEqual((done.returncode, done.stderr), (1, ""))
            self.assertIn("распакован не полностью", done.stdout)


if __name__ == "__main__":
    unittest.main()

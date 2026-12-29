#!/usr/bin/env python3
"""Build the Mac kit: one zip with every program that has to run once on a real Apple Silicon Mac, their expected output and one script (platform/mac_kit/run.sh).

    YUMISCRIPT=<yumiscript with its tools> YUMIC=<compiler of this tree> A64C=<main_a64.yus built by it> python3 platform/make_mac_kit.py OUTPUT_DIRECTORY --archive yumiscript-VERSION-macos-arm64.tar.gz [--corpus-log FILE]

Everything is built on Linux; the expected output comes from the x86-64 Linux build of the same source (texts that name the system are written here).  --corpus-log: a log of
platform/a64_corpus.py --target aarch64-macos; the programs of examples/native and selfhost/vm/corpus it calls `match` are added as sources that the Mac compiles itself.
Development tool (not shipped).  Needs ld64.lld and clang for the two control files of an independent linker."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_phone_kit  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "tests" / "platform" / "programs"
MACHO = ROOT / "selfhost" / "native" / "targets" / "macho"
YUMIC, A64C = os.environ["YUMIC"], os.environ["A64C"]
CONTROL_S = """.globl _main
.p2align 2
_main:
    stp x29, x30, [sp, #-16]!
    mov w0, #1
    adrp x1, msg@PAGE
    add x1, x1, msg@PAGEOFF
    mov x2, #32
    adrp x16, _write@GOTPAGE
    ldr x16, [x16, _write@GOTPAGEOFF]
    blr x16
    mov w0, #0
    adrp x16, __exit@GOTPAGE
    ldr x16, [x16, __exit@GOTPAGEOFF]
    blr x16
.cstring
msg: .asciz "Hello from the ld64.lld control\\n"
"""
CONTROL_TBD = """--- !tapi-tbd
tbd-version:     4
targets:         [ arm64-macos ]
install-name:    '/usr/lib/libSystem.B.dylib'
current-version: 1311
exports:
  - targets:     [ arm64-macos ]
    symbols:     [ _write, __exit ]
...
"""
SYSDEMO = ["write", "getrandom", "clock_gettime result", "clock_gettime seconds", "clock_gettime nanoseconds", "mmap anonymous", "open /dev/null", "O_CLOEXEC kept", "errno ENOENT", "pipe2",
           "errno EAGAIN to -11", "fork and wait4", "nanosleep"]
SYSTEM_ARGS = ["one", "two words", "три"]


def sh(argv, **kw):
    done = subprocess.run([str(a) for a in argv], capture_output=True, **kw)
    if done.returncode != 0:
        sys.exit("failed: %s\n%s" % (" ".join(map(str, argv)), (done.stdout + done.stderr).decode("utf-8", "replace")[-2000:]))
    return done


def closure(start):
    """The files a program imports by path, itself included."""
    seen, todo = set(), [start.resolve()]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        for name in re.findall(r'^\s*import "([^"]+)"', f.read_text(), re.M):
            todo.append((f.parent / name).resolve())
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--corpus-log")
    ap.add_argument("--archive", required=True, help="yumiscript-VERSION-macos-arm64.tar.gz of `release archives`")
    args = ap.parse_args()
    out = Path(args.out)
    kit, tmp = out / "yumiscript-mac-kit", out / "build"
    for d in (kit, tmp):
        shutil.rmtree(d, ignore_errors=True)
    for d in ("bin", "expected/corpus", "src/examples"):
        (kit / d).mkdir(parents=True)
    tmp.mkdir()
    binary, want, src = kit / "bin", kit / "expected", kit / "src"

    def mac(source, name, *variant):
        base = [A64C, "build", source, "-o", binary / name, "--runtime-dir=" + str(ROOT / "selfhost" / "native" / "rt"), "--os=macos", *variant]
        sh(base if variant else [YUMIC, "build", source, "-o", binary / name, "--profile=v3", "--target=aarch64-macos"])

    def expect(name, stdout, rc=0, stderr=b""):
        (want / (name + ".out")).write_bytes(stdout)
        (want / (name + ".rc")).write_text("%d\n" % rc)
        if stderr is not None:
            (want / (name + ".err")).write_bytes(stderr)

    def native(source, name, argv=(), env=None, edit=None, keep_err=True):
        """expected output = what the x86-64 Linux build prints"""
        exe = tmp / name
        sh([YUMIC, "build", source, "-o", exe, "--profile=v3"])
        run = tmp / (name + ".run")
        run.mkdir()
        done = subprocess.run([str(exe), *argv], capture_output=True, cwd=run, env={"PATH": "/usr/bin:/bin", **(env or {})}, stdin=subprocess.DEVNULL, timeout=120)
        text = done.stdout
        if edit:
            text = edit(text)
        expect(name, text, done.returncode, done.stderr if keep_err else None)
        return text

    # 1. controls
    sh([YUMIC, "build", MACHO / "macho_main.yus", "-o", tmp / "old", "--profile=v3"])
    (tmp / "olddir").mkdir()
    sh([tmp / "old", tmp / "olddir"])
    for f in ("exit42", "hello", "sysdemo"):
        shutil.copy(tmp / "olddir" / f, binary / ("old-" + f))
    expect("exit42", b"", 42)
    expect("old-hello", b"Hello from YumiScript on macOS arm64\n")
    expect("old-sysdemo", "".join("ok %s\n" % x for x in SYSDEMO).encode())
    (tmp / "c.s").write_text(CONTROL_S)
    (tmp / "libSystem.tbd").write_text(CONTROL_TBD)
    sh(["clang", "--target=arm64-apple-macos11", "-c", tmp / "c.s", "-o", tmp / "c.o"])
    for name, flag in (("info", "-no_fixup_chains"), ("chained", "-fixup_chains")):
        sh(["ld64.lld", "-arch", "arm64", "-platform_version", "macos", "11.0", "11.0", "-adhoc_codesign", flag, "-o", binary / ("lld-hello-" + name), tmp / "c.o", tmp / "libSystem.tbd"])
    expect("lld-hello", b"Hello from the ld64.lld control\n")

    # 2. hello
    hello = ROOT / "examples" / "hello.yus"
    mac(hello, "hello")
    mac(hello, "hello-chained", "--mac-fixups=chained")
    mac(hello, "hello-raw", "--mac-access=raw")
    native(hello, "hello")
    sh([YUMIC, "build", MACHO / "x64_hello_main.yus", "-o", tmp / "x64", "--profile=v3"])
    for name in ("info", "chained"):
        sh([tmp / "x64", binary / ("hello-x64-" + name), name])
    expect("hello-x64", b"Hello from YumiScript on macOS x86-64\n")

    # 3. language
    for p in ("scalars", "numeric", "strings", "collections", "closures", "exceptions", "gc"):
        source = PROGRAMS / ("a64_%s.yus" % p)
        mac(source, "a64_" + p)
        native(source, "a64_" + p)
        if p in ("exceptions", "gc"):
            mac(source, "a64_%s-chained" % p, "--mac-fixups=chained")
            mac(source, "a64_%s-raw" % p, "--mac-access=raw")

    # 4. system
    helpers = {"YUMI_HELPER_DIR": str(tmp), "YUMI_KIT_VALUE": "значение 1"}
    for h in ("yhp_sqlite", "yhp_tls"):
        mac(ROOT / "selfhost" / "helpers" / (h + ".yus"), h.replace("_", "-"))
        sh([YUMIC, "build", ROOT / "selfhost" / "helpers" / (h + ".yus"), "-o", tmp / h.replace("_", "-"), "--profile=v3"])
    darwin = lambda text: text.replace(b"platform Linux x86_64", b"platform Darwin arm64")
    for p in ("mac_system", "mac_net", "mac_green", "mac_web", "mac_sqlite", "mac_json"):
        mac(PROGRAMS / (p + ".yus"), p)
        text = native(PROGRAMS / (p + ".yus"), p, SYSTEM_ARGS if p == "mac_system" else (), helpers, darwin)
        if b"FAIL" in text:
            sys.exit("%s fails on Linux:\n%s" % (p, text.decode()))
        if p == "mac_system":
            # what the variant with raw system calls cannot do (macho/darwin_rt.yus): getcwd and signalfd answer -ENOSYS, the executable is found through argv[0] (there is no /proc on a Mac, and the model hides it: YUMI_MODEL_NO_PROC=1)
            raw = text.decode()
            for name, seen in (("working directory", "threw mac_system.yus:48:38: std.files.realpath: cannot determine the working directory instead of true"),
                               ("symbolic link", "threw mac_system.yus:87:74: std.files.realpath: cannot determine the working directory instead of [symlink, file, true]"),
                               ("signals as events", "threw mac_system.yus:154:13: std.signal.watch: [Errno 38] Function not implemented instead of [null, 1, USR1, null, HUP]")):
                raw = raw.replace("ok %s\n" % name, "FAIL %s: %s\n" % (name, seen))
            expect("mac_system-raw", raw.encode())
    for p in ("mac_system", "mac_net"):
        mac(PROGRAMS / (p + ".yus"), p + "-raw", "--mac-access=raw")

    # 8. what 1.0 brought
    mac(ROOT / "platform" / "kit_common" / "new_tool.yus", "new_tool")
    mac(PROGRAMS / "new_in_100.yus", "new_in_100")
    native(PROGRAMS / "new_in_100.yus", "new_in_100")
    (tmp / "token.yus").write_text("import std.crypto as crypto\nprint(crypto.token_hex(32))\n")
    mac(tmp / "token.yus", "token")
    for name, commands in (("debug", "break 4\nc\np sum\nlocals\nc\n"), ("debug_site", "break 5\nc\nnext\nlocals\nc\n")):
        shutil.copy(ROOT / "platform" / "kit_common" / (name + ".yus"), src)
        expect(name, sh([os.environ["YUMISCRIPT"], "debug", src / (name + ".yus")], input=commands.encode()).stdout)

    # 4b. a window through the browser: an application and the two games of kits/phone, built as desktop programs
    make_phone_kit.programs([os.environ["YUMISCRIPT"]], binary, "--desktop", "--target=aarch64-macos")
    make_phone_kit.programs([os.environ["YUMISCRIPT"]], tmp, "--desktop")
    mac(PROGRAMS / "mac_window.yus", "mac_window")
    if b"FAIL" in native(PROGRAMS / "mac_window.yus", "mac_window", [str(tmp / n) for n in ("app", "game2d", "game3d")]):
        sys.exit("mac_window fails on Linux")

    # 5. the compiler
    compiler = ROOT / "selfhost" / "yumic.yus"
    mac(compiler, "yumic")
    mac(compiler, "yumic-raw", "--mac-access=raw")
    for f in closure(compiler):
        target = src / f.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(f, target)
    shutil.copy(hello, src / "examples" / "hello.yus")
    (src / "bad.yus").write_text("let x = 1\nprint(y)\n")
    sh([YUMIC, "build", hello, "-o", want / "hello-aarch64-linux", "--profile=v3", "--target=aarch64-linux"])
    expect("yumic-version", subprocess.run([YUMIC, "version"], capture_output=True).stdout)
    bad = subprocess.run([YUMIC, "build", "bad.yus", "-o", str(tmp / "bad"), "--profile=v3"], capture_output=True, cwd=src)
    expect("yumic-error", bad.stdout, bad.returncode, bad.stderr)

    # 6. sources that the Mac compiles
    listed = []
    if args.corpus_log:
        for line in Path(args.corpus_log).read_text().splitlines():
            m = re.match(r"\s*\d+/\d+ match\s+(\S+)", line)
            if m and m.group(1).startswith(("examples/native/", "selfhost/vm/corpus/")):
                listed.append(m.group(1))
    for i, name in enumerate(listed):
        for f in closure(ROOT / name):
            target = src / f.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, target)
        exe, run = tmp / "corpus-exe", tmp / ("corpus-%03d" % i)
        run.mkdir()
        sh([YUMIC, "build", ROOT / name, "-o", exe, "--profile=v3"])
        done = subprocess.run([str(exe)], capture_output=True, cwd=run, env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL, timeout=60)
        for ext, data in (("out", darwin(done.stdout).replace(b"Linux x86_64", b"Darwin arm64")), ("err", done.stderr), ("rc", b"%d\n" % done.returncode)):
            (want / "corpus" / ("%03d.%s" % (i, ext))).write_bytes(data)
    (want / "corpus" / "LIST").write_text("".join("%03d %s\n" % (i, n) for i, n in enumerate(listed)))

    # 7. the archive of the tool
    (kit / "archive").mkdir()
    shutil.copy(args.archive, kit / "archive")
    first = ROOT / "kits" / "archive" / "first.yus"
    for target in ("x86_64-linux", "x86_64-windows", "aarch64-macos"):
        sh([YUMIC, "build", first, "-o", want / ("first-" + target), "--profile=v3", "--target=" + target])
    expect("tool-first", "Hello! Привет!\n".encode())
    expect("tool-check", b"bad.yus:2:7: E103 unknown name: y\n", 1)
    expect("tool-fmt", b"if true {\n    print(1)\n}\n")
    expect("yumiscript-version", subprocess.run([os.environ["YUMISCRIPT"], "version"], capture_output=True).stdout)
    shutil.copy(ROOT / "platform" / "kit_common" / "site.yus", src / "site.yus")
    # the page with movement, which the script opens at its end
    apps = ROOT / "examples" / "reference_apps"
    shutil.copytree(apps / "landing", src / "landing", ignore=shutil.ignore_patterns("data"))
    (src / "common").mkdir()
    shutil.copy(apps / "common" / "webkit.yus", src / "common" / "webkit.yus")
    talk = b""
    for value in ({"id": 1, "method": "initialize", "params": {"capabilities": {}, "rootUri": None}}, {"method": "initialized", "params": {}},
                  {"method": "textDocument/didOpen", "params": {"textDocument": {"uri": "file:///tmp/a.yus", "languageId": "yumiscript", "version": 1, "text": "print(nme)\n"}}},
                  {"id": 2, "method": "shutdown"}, {"method": "exit"}):
        body = json.dumps({"jsonrpc": "2.0", **value}).encode()
        talk += b"Content-Length: %d\r\n\r\n" % len(body) + body
    (src / "lsp.txt").write_bytes(talk)

    for name in ("run.sh", "games.sh"):
        shutil.copy(ROOT / "platform" / "mac_kit" / name, kit / name)
    digest = hashlib.sha256()
    for f in sorted(kit.rglob("*")):
        if f.is_file():
            digest.update(str(f.relative_to(kit)).encode() + b"\0" + f.read_bytes())
    version = re.search(r"yumiscript-(.+)-macos-arm64", Path(args.archive).name)[1]
    (kit / "KIT_ID").write_text("%s, archive %s, kit %s\n" % (version, hashlib.sha256(Path(args.archive).read_bytes()).hexdigest()[:12], digest.hexdigest()[:12]))
    archive = out / "yumiscript-mac-kit.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(kit.rglob("*")):
            if f.is_file():
                info = zipfile.ZipInfo(str(f.relative_to(out)), (2026, 1, 1, 0, 0, 0))
                info.external_attr = ((0o100755 if f.parent == binary or f.suffix == ".sh" else 0o100644) << 16)
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, f.read_bytes())
    shutil.rmtree(tmp)
    print("%s  %d bytes  sha256 %s  (%d repository programs)" % (archive, archive.stat().st_size, hashlib.sha256(archive.read_bytes()).hexdigest(), len(listed)))


if __name__ == "__main__":
    main()

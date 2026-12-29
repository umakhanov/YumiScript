#!/usr/bin/env python3
"""Build the kit for a real Windows computer: a folder (and a .zip) with programs compiled by --target=x86_64-windows, the output of their Linux builds, yumic.exe and RUN_ME.cmd,
which runs everything and writes ONE file, YUMI_RESULT.txt.  Nothing has to be installed on the Windows side.  Instructions for the owner: docs/stages/I_WINDOWS_REPORT.md.

    YUMIC=path/to/yumic python3 platform/make_windows_kit.py OUTDIR [yumiscript-VERSION-windows-x86_64.zip]     -> OUTDIR/yumiscript-windows-kit/ and OUTDIR/yumiscript-windows-kit.zip

YUMIC: a Linux compiler built from selfhost/yumic.yus of this tree.  tests/platform/test_win_target.py runs the finished kit under Wine (`RUN_ME.cmd auto`)."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = ROOT / "tests" / "platform" / "programs"
KIT = ROOT / "platform" / "windows_kit"
NAMES = ["a64_scalars", "a64_numeric", "a64_strings", "a64_collections", "a64_closures", "a64_exceptions", "a64_gc", "sys_files", "sys_process", "sys_net", "sys_tasks", "sys_lines", "new_in_100"]
STDIN = {"sys_lines": "one\nдва\n\nlast"}
ARGS = ["a", "b c"]


def make(compiler, outdir, archive=None):
    kit = Path(outdir) / "yumiscript-windows-kit"
    if kit.exists():
        raise SystemExit("%s exists already: choose an empty directory" % kit)
    for name in ("bin", "expected", "stdin", "src"):
        (kit / name).mkdir(parents=True)

    def build(source, output, *flags):
        done = subprocess.run([str(compiler), "build", str(source), "-o", str(output), "--profile=v3", *flags], capture_output=True, text=True, cwd=ROOT, timeout=600)
        if done.returncode:
            raise SystemExit("cannot build %s: %s%s" % (source, done.stdout, done.stderr))

    windows = "--target=x86_64-windows"
    sources = [("hello", ROOT / "examples" / "hello.yus")] + [(n, PROGRAMS / (n + ".yus")) for n in NAMES]
    with tempfile.TemporaryDirectory() as work:
        for name, source in sources:
            build(source, kit / "bin" / (name + ".exe"), windows)
            build(source, Path(work) / name)
            here = Path(work) / (name + ".dir")
            here.mkdir()
            given = STDIN.get(name)
            if given is not None:
                (kit / "stdin" / (name + ".txt")).write_bytes(given.encode())
            done = subprocess.run([str(Path(work) / name), *(ARGS if given is not None else [])], input=(given or "").encode(), capture_output=True, cwd=here, timeout=120)
            (kit / "expected" / (name + ".out")).write_bytes(done.stdout)
            (kit / "expected" / (name + ".err")).write_bytes(done.stderr)
            (kit / "expected" / (name + ".code")).write_text("%d\n" % done.returncode)
    build(ROOT / "selfhost" / "yumic.yus", kit / "bin" / "yumic.exe", windows)
    for name in ("kit_check", "kit_console", "kit_ctrl"):
        build(KIT / (name + ".yus"), kit / "bin" / (name + ".exe"), windows)
    build(ROOT / "platform" / "kit_common" / "new_tool.yus", kit / "bin" / "new_tool.exe", windows)
    names = [n for n, _ in sources]
    shutil.copytree(KIT / "texts", kit / "texts")
    hello = kit / "texts" / "hello.txt"
    hello.write_text(hello.read_text(encoding="utf-8").replace("@@COUNT@@", str(len(names))), encoding="utf-8")
    identity = "without the tool"
    if archive:
        # the tool as it is on the page of the release
        with tempfile.TemporaryDirectory() as work, zipfile.ZipFile(archive) as z:
            z.extractall(work)
            shutil.move(next(Path(work).glob("yumiscript-*")), kit / "yumiscript")
            build(kit / "yumiscript" / "first.yus", Path(work) / "first")
            (kit / "expected" / "first-linux.sha256").write_text(hashlib.sha256((Path(work) / "first").read_bytes()).hexdigest() + "\n")
        version = re.search(r"yumiscript-(.+)-windows", Path(archive).name)[1]
        (kit / "expected" / "version.txt").write_text(version + "\n")
        identity = "%s (%s)" % (version, hashlib.sha256(Path(archive).read_bytes()).hexdigest()[:8])
        for one in (ROOT / "platform" / "kit_common").glob("*.yus"):
            shutil.copy(one, kit / "src")
    (kit / "KIT_ID").write_text(identity + "\r\n")
    (kit / "expected" / "programs.txt").write_text("\n".join(names) + "\n")
    (kit / "expected" / "hello.sha256").write_text(hashlib.sha256((kit / "bin" / "hello.exe").read_bytes()).hexdigest() + "\n")
    shutil.copy(ROOT / "examples" / "hello.yus", kit / "src" / "hello.yus")
    script = (KIT / "RUN_ME.cmd").read_text().replace("@@PROGRAMS@@", " ".join(names)).replace("@@ARGS@@", " ".join('"%s"' % a for a in ARGS))
    (kit / "RUN_ME.cmd").write_bytes(script.replace("\n", "\r\n").encode("ascii"))
    shutil.make_archive(str(kit), "zip", root_dir=outdir, base_dir=kit.name)
    return kit


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or not os.environ.get("YUMIC"):
        raise SystemExit(__doc__)
    print(make(os.environ["YUMIC"], *sys.argv[1:]))

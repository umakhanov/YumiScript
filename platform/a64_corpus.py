#!/usr/bin/env python3
"""Differential run of the whole tracked YumiScript corpus: x86-64 build run natively vs `--target=aarch64-linux` build run under qemu-aarch64.

    python3 platform/a64_corpus.py [--report FILE] [--limit N] [--timeout SECONDS] [--list-only] [files...]

For every tracked *.yus file (except the runtime/standard-library sources and the target writers) it
  1. builds with `yumic build --profile=v3` (x86-64) - a refusal here puts the file in class `refused` (same text must come from --target=aarch64-linux);
  2. builds with `--target=aarch64-linux`;
  3. runs both with an empty environment, stdin from /dev/null, in an empty scratch directory, in a network namespace when `unshare` allows it, and compares exit status,
     standard output and standard error.  The x86-64 binary is run twice: a file whose two native runs differ is `nondeterministic` and not compared.
Classes: match, mismatch, refused (both refuse with the same message), refusal-differs, timeout-both (servers, loops; nothing compared), slow-under-qemu (x86 finished, the
AArch64 run hit the longer timeout), nondeterministic, build-differs (x86 builds and aarch64 refuses, or the reverse).
Compiler: YUMIC (default bootstrap/yumic-seed); qemu: YUMI_PLATFORM_TOOLS/bin/qemu-aarch64-static or PATH.  Exit status 0 when there is no mismatch/build-differs/refusal-differs.
"""
import argparse
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PREFIXES = ("selfhost/native/rt/", "selfhost/std/", "selfhost/native/targets/", "selfhost/vm/corpus/lib/",
                     "tests/platform/programs/mac_system.yus",      # its first line names the processor
                     "tests/platform/programs/clib_",                # each asks for the library of one system; tests/platform/test_clib_targets.py runs them there
                     "tests/features/c_library.yus")                # std.clib is there on Linux x86-64 only


def tool(name):
    tools = Path(os.environ.get("YUMI_PLATFORM_TOOLS") or Path.home() / ".cache" / "yumiscript-platform-tools")
    candidate = tools / "bin" / name
    return str(candidate) if candidate.is_file() else shutil.which(name)


def corpus():
    listing = subprocess.run(["git", "ls-files", "*.yus"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return [f for f in listing if not f.startswith(EXCLUDED_PREFIXES)]


_ELAPSED = re.compile(rb"\b(in|took) \d+(\.\d+)?\s?m?s\b")


def steady(data):
    """The elapsed-time figure of a test runner ("Ran 3 tests in 0.003s") differs between two correct runs (and between x86-64 and qemu): it is masked in the comparison only.
    So is the name of the processor (std.system.architecture): it has to differ."""
    return re.sub(rb"\b(x86_64|aarch64)\b", b"<processor>", _ELAPSED.sub(rb"\1 <time>", data or b""))


def run(argv, timeout, cwd):
    started = time.time()
    try:
        done = subprocess.run(argv, capture_output=True, timeout=timeout, cwd=cwd, env={"PATH": "/nonexistent", "HOME": str(cwd)}, stdin=subprocess.DEVNULL)
        return {"rc": done.returncode, "out": done.stdout, "err": done.stderr, "time": time.time() - started}
    except subprocess.TimeoutExpired as exc:
        return {"rc": None, "out": exc.stdout or b"", "err": exc.stderr or b"", "time": time.time() - started}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--report")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--timeout", type=float, default=10)
    ap.add_argument("--list-only", action="store_true")
    ap.add_argument("--target", default="aarch64-linux", choices=["aarch64-linux", "aarch64-macos"],
                    help="aarch64-macos: the Mach-O build runs under MACHORUN (tests/platform/programs/machorun.c built for AArch64 Linux: a model of libSystem, not macOS)")
    args = ap.parse_args()
    files = args.files or corpus()
    if args.limit:
        files = files[:args.limit]
    if args.list_only:
        print("\n".join(files))
        return 0
    compiler = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
    qemu = tool("qemu-aarch64-static")
    if not qemu:
        print("qemu-aarch64-static not found (platform/fetch_test_tools.sh)", file=sys.stderr)
        return 3
    prefix = [qemu]
    if args.target == "aarch64-macos":
        model = os.environ.get("MACHORUN")
        if not model:
            print("--target=aarch64-macos needs MACHORUN", file=sys.stderr)
            return 3
        prefix = [qemu, model]
    unshare = shutil.which("unshare")
    wrap = []
    if unshare and subprocess.run([unshare, "-rn", "true"], capture_output=True).returncode == 0:
        wrap = [unshare, "-rn"]
    work = Path(tempfile.mkdtemp(prefix="yumiscript-corpus-"))
    rows = []
    for index, name in enumerate(files):
        src = ROOT / name
        x86, a64 = work / "x86", work / "a64"
        place = work / "app"

        def at_place(built):
            """both run from one path: a program may say its own name, and an error may say where it looked"""
            place.unlink(missing_ok=True)
            shutil.copy2(built, place)
            return str(place)
        for p in (x86, a64):
            p.unlink(missing_ok=True)
        bx = subprocess.run([compiler, "build", str(src), "-o", str(x86), "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=600)
        ba = subprocess.run([compiler, "build", str(src), "-o", str(a64), "--profile=v3", "--target=" + args.target], capture_output=True, text=True, cwd=ROOT, timeout=600)
        row = {"file": name}
        if bx.returncode != 0 or ba.returncode != 0:
            if bx.returncode != 0 and ba.returncode != 0:
                row["class"] = "refused" if bx.stderr == ba.stderr else "refusal-differs"
                row["detail"] = (bx.stderr or bx.stdout).strip().splitlines()[:1]
            else:
                row["class"] = "build-differs"
                row["detail"] = ["x86 rc %d, aarch64 rc %d: %s" % (bx.returncode, ba.returncode, ((bx.stderr or ba.stderr) or "").strip()[:200])]
        else:
            scratch = Path(tempfile.mkdtemp(dir=work, prefix="run"))
            def cwd():
                d = Path(tempfile.mkdtemp(dir=scratch))
                return d
            r1 = run(wrap + [at_place(x86)], args.timeout, cwd())
            if r1["rc"] is None:
                r2 = run(wrap + prefix + [at_place(a64)] * (1 if len(prefix) == 1 else 2), args.timeout * 3, cwd())
                row["class"] = "timeout-both" if r2["rc"] is None else "slow-native-only"
                row["detail"] = ["x86 timeout %.0fs" % args.timeout]
            else:
                r1b = run(wrap + [at_place(x86)], args.timeout, cwd())
                r2 = run(wrap + prefix + [at_place(a64)] * (1 if len(prefix) == 1 else 2), max(args.timeout * 6, 60), cwd())
                row["x86_time"], row["a64_time"] = round(r1["time"], 2), round(r2["time"], 2)
                if (r1["rc"], steady(r1["out"]), steady(r1["err"])) != (r1b["rc"], steady(r1b["out"]), steady(r1b["err"])):
                    row["class"] = "nondeterministic"
                elif r2["rc"] is None:
                    row["class"] = "slow-under-qemu"
                elif (r1["rc"], steady(r1["out"]), steady(r1["err"])) == (r2["rc"], steady(r2["out"]), steady(r2["err"])):
                    row["class"] = "match"
                else:
                    row["class"] = "mismatch"
                    row["detail"] = ["rc %s/%s, stdout %d/%d bytes, stderr %d/%d bytes" % (r1["rc"], r2["rc"], len(r1["out"]), len(r2["out"]), len(r1["err"]), len(r2["err"]))]
                    for label, a, b in (("stdout", steady(r1["out"]), steady(r2["out"])), ("stderr", steady(r1["err"]), steady(r2["err"]))):
                        if a != b:
                            la, lb = a.decode("utf-8", "replace").splitlines(), b.decode("utf-8", "replace").splitlines()
                            for k in range(max(len(la), len(lb))):
                                if k >= len(la) or k >= len(lb) or la[k] != lb[k]:
                                    row["detail"].append("%s line %d: x86 %r | a64 %r" % (label, k + 1, (la[k] if k < len(la) else "<end>")[:100], (lb[k] if k < len(lb) else "<end>")[:100]))
                                    break
            shutil.rmtree(scratch, ignore_errors=True)
        rows.append(row)
        print("%4d/%d %-16s %s %s" % (index + 1, len(files), row["class"], name, "; ".join(row.get("detail", []))[:160]), flush=True)
    shutil.rmtree(work, ignore_errors=True)
    counts = {}
    for row in rows:
        counts[row["class"]] = counts.get(row["class"], 0) + 1
    lines = ["# AArch64 corpus differential: %d files" % len(rows), "", ", ".join("%s %d" % kv for kv in sorted(counts.items())), ""]
    for row in rows:
        lines.append("%-16s %s %s" % (row["class"], row["file"], "; ".join(row.get("detail", []))))
    text = "\n".join(lines) + "\n"
    if args.report:
        Path(args.report).write_text(text)
    print("\n" + lines[2])
    return 1 if any(c in counts for c in ("mismatch", "build-differs", "refusal-differs")) else 0


if __name__ == "__main__":
    sys.exit(main())

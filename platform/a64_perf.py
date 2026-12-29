#!/usr/bin/env python3
"""Sanity numbers, NOT benchmarks: run time of benchmarks/cross*/*.yus built for x86-64 (native) and for AArch64 (qemu-aarch64 user-mode EMULATION on this x86-64 host).

    python3 platform/a64_perf.py [--runs 3] [files...]

The ratio measures qemu's translation overhead plus any difference in code quality; it says nothing about speed on AArch64 hardware.  Median of --runs wall-clock times, one at a time,
stdout compared (a different output is reported, not timed).  Compiler: YUMIC (default bootstrap/yumic-seed); qemu: YUMI_PLATFORM_TOOLS/bin/qemu-aarch64-static."""
import argparse
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    tools = Path(os.environ.get("YUMI_PLATFORM_TOOLS") or Path.home() / ".cache" / "yumiscript-platform-tools")
    qemu = str(tools / "bin" / "qemu-aarch64-static")
    compiler = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
    files = args.files or sorted(str(p.relative_to(ROOT)) for d in ("benchmarks/cross", "benchmarks/cross050") for p in (ROOT / d).glob("*.yus"))
    work = Path(tempfile.mkdtemp(prefix="yumiscript-perf-"))
    print("%-34s %9s %9s %7s %9s %9s" % ("program", "x86 s", "qemu s", "ratio", "x86 size", "a64 size"))
    ratios = []
    for name in files:
        x86, a64 = work / "x86", work / "a64"
        subprocess.run([compiler, "build", str(ROOT / name), "-o", str(x86), "--profile=v3"], check=True, capture_output=True)
        subprocess.run([compiler, "build", str(ROOT / name), "-o", str(a64), "--profile=v3", "--target=aarch64-linux"], check=True, capture_output=True)
        times = {"x86": [], "a64": []}
        outs = {}
        for _ in range(args.runs):
            for label, argv in (("x86", [str(x86)]), ("a64", [qemu, str(a64)])):
                started = time.time()
                done = subprocess.run(argv, capture_output=True, stdin=subprocess.DEVNULL, env={"PATH": "/nonexistent"}, timeout=900)
                times[label].append(time.time() - started)
                outs[label] = (done.returncode, done.stdout)
        if outs["x86"] != outs["a64"]:
            print("%-34s OUTPUT DIFFERS" % name)
            continue
        a, b = statistics.median(times["x86"]), statistics.median(times["a64"])
        ratios.append(b / a)
        print("%-34s %9.3f %9.3f %7.1f %9d %9d" % (name, a, b, b / a, x86.stat().st_size, a64.stat().st_size), flush=True)
    if ratios:
        print("median ratio %.1f, min %.1f, max %.1f (emulated)" % (statistics.median(ratios), min(ratios), max(ratios)))


if __name__ == "__main__":
    main()

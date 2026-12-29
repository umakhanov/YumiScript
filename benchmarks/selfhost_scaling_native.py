#!/usr/bin/env python3
"""Compile time of the NATIVE yumic (a static ELF built by itself) against source size, and the same commands on the Rust VM.

    python3 benchmarks/selfhost_scaling_native.py [--out reports/SELFHOST_SCALING_NATIVE_0.5.0.md] [--repeats 5] [--sizes 10000,100000,...]

Per size (10 KB .. 1 MB of generated functions, see `snippet`) and per command: `check` (lexer + parser + analyzer), `compile` (lexer + parser + bytecode
writer, YBC v3) and `build --profile=v3` (lexer + parser + IR + optimizer + x86-64 + ELF). Wall time, CPU time and peak RSS of the child only (tiny C
helper, so the benchmark's own memory is not counted), median of N fresh runs. The commands are timed as units: the native runtime has no clock
(`std.time` is not implemented natively), so the phases inside one command are not separated here; the older per-phase table for the VM-hosted
compiler is reports/SELFHOST_SCALING_0.4.9.md. A cell that fails (limit of the bytecode format, timeout) says so."""
import argparse
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <sys/resource.h>
int main(int argc, char **argv) {
    pid_t pid = fork();
    if (pid == 0) { int dn = open("/dev/null", O_WRONLY); dup2(dn, 1); dup2(dn, 2); alarm(900); execvp(argv[2], argv + 2); _exit(127); }
    int st; struct rusage ru; wait4(pid, &st, 0, &ru);
    FILE *f = fopen(argv[1], "w");
    fprintf(f, "%d %ld %ld %ld\n", WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st),
            (long)ru.ru_utime.tv_sec * 1000000 + ru.ru_utime.tv_usec, (long)ru.ru_stime.tv_sec * 1000000 + ru.ru_stime.tv_usec, ru.ru_maxrss);
    fclose(f); return 0; }
"""


def snippet(i):
    return f'''fn calc_{i}(a, b) {{
    var total = 0
    let items = [a, b, {i}, "item_{i}"]
    for x in items {{
        if x != null {{ total = total + 1 }}
    }}
    return total * 2 + b
}}
'''


def make(size):
    text, i = "", 0
    while len(text) < size:
        text += snippet(i)
        i += 1
    return text


def measure(cmd, helper, stats, repeats):
    walls, cpus, rss, code = [], [], [], 0
    for _ in range(repeats):
        start = time.perf_counter()
        subprocess.run([str(helper), str(stats)] + [str(c) for c in cmd], env={}, check=False)
        walls.append(time.perf_counter() - start)
        code, user, system, peak = (int(x) for x in stats.read_text().split())
        cpus.append((user + system) / 1e6)
        rss.append(peak)
        if code != 0:
            break
    return code, statistics.median(walls), min(walls), max(walls), statistics.median(cpus), statistics.median(rss)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports" / "SELFHOST_SCALING_NATIVE_0.5.0.md"))
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--sizes", default="10000,100000,250000,500000,1000000")
    ap.add_argument("--native", default=str(ROOT / "bootstrap" / "yumic-seed"))
    args = ap.parse_args()
    yumiscript = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "helper.c").write_text(HELPER_C)
        subprocess.run([shutil.which("gcc"), "-O2", "-o", str(tmp / "helper"), str(tmp / "helper.c")], check=True)
        vm = tmp / "yumic-vm"
        subprocess.run([str(yumiscript), "build", str(ROOT / "selfhost" / "yumic.yus"), "-o", str(vm)], check=True, capture_output=True)
        hosts = [("native yumic (ELF built by itself)", Path(args.native)), ("the same yumic on the Rust VM", vm)]
        rows = []
        for size in (int(x) for x in args.sizes.split(",")):
            src = tmp / f"p{size}.yus"
            src.write_text(make(size))
            for label, exe in hosts:
                for name, extra in (("check", ["check", src]), ("compile", ["compile", src, "-o", tmp / "o.ybc"]), ("build v3", ["build", src, "-o", tmp / "o.elf", "--profile=v3"])):
                    if exe == vm and size > 250000 and name == "build v3":
                        rows.append((size, label, name, None))   # the VM-hosted build of 500 KB+ takes minutes; not timed
                        continue
                    result = measure([exe] + extra, tmp / "helper", tmp / "stats", args.repeats)
                    rows.append((size, label, name, result))
                    print(size, label, name, result, flush=True)
    lines = ["# Compile time of yumic against source size (0.5.0)", "",
             f"Host: {platform.platform()}, 2 vCPU. Source: generated functions (`benchmarks/selfhost_scaling_native.py`). Median of {args.repeats} fresh runs (empty environment); wall [min-max], CPU time (user+sys), peak RSS of the child only.",
             "`check` = lexer+parser+analyzer; `compile` = lexer+parser+MBC v3 writer; `build v3` = lexer+parser+IR+optimizer+x86-64+ELF (embedded runtime included). The native runtime has no clock, so phases inside one command are not separated.", "",
             "| source bytes | host | command | wall s [min-max] | CPU s | peak RSS MiB | status |", "|---|---|---|---|---|---|---|"]
    for size, label, name, r in rows:
        if r is None:
            lines.append(f"| {size} | {label} | {name} | not timed | | | skipped: minutes per run on the VM |")
        else:
            code, wall, lo, hi, cpu, rss = r
            status = "ok" if code == 0 else f"exit {code}"
            lines.append(f"| {size} | {label} | {name} | {wall:.2f} [{lo:.2f}-{hi:.2f}] | {cpu:.2f} | {rss / 1024:.1f} | {status} |")
    Path(args.out).write_text("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

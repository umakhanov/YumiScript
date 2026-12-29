#!/usr/bin/env python3
"""bench_table.py [-n RUNS] [--before TREE] [NAME...]: YumiScript beside C++ -O2 and Python, small tasks (benchmarks/cross050) and large data (large090, arrays100, floats100): one Markdown table.

--before TREE: another tree of YumiScript (with bootstrap/yumic-seed), whose compiler gives the column "before".  YUMI_SCRATCH: where the programs are built.  CXX: the C++ compiler.
Seconds of the processor (user + system) of the whole program with its start: median of RUNS runs, taken in turn, so that other work on the machine falls on all alike.
A row whose outputs differ is marked."""
import argparse
import os
import resource
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SMALL = ["bigint", "collections", "dicts", "fib32", "files", "float", "gcd", "loop", "sieve", "sorting", "strings"]
LARGE = [("large090", n) for n in ("sieve", "numbers", "objects", "methods", "bigmul", "bigdiv", "bigadd", "bigpow", "bigsmall", "bigtext")]
LARGE += [("arrays100", n) for n in ("fields", "floats", "ints", "matrix", "params", "toplevel")]
LARGE += [("floats100", n) for n in ("mandelbrot", "nbody", "spectral_norm")]


def cpu(command, cwd):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    got = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, got.stdout, got.returncode


def build_yumiscript(tree, source, out):
    env = dict(os.environ, YUMI_ROOT=str(tree))
    subprocess.run([str(tree / "bootstrap/yumic-seed"), "build", str(source), "-o", str(out), "--profile=v3"], check=True, cwd=tree, env=env)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-n", type=int, default=7)
    parser.add_argument("--before")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    work = Path(os.environ.get("YUMI_SCRATCH", tempfile.gettempdir())) / "bench_table"
    work.mkdir(parents=True, exist_ok=True)
    tasks = [("cross050", n) for n in SMALL] + LARGE
    if args.names:
        tasks = [t for t in tasks if t[1] in args.names or "/".join(t) in args.names]
    print("| Task | before | now | C++ | Python | now / C++ | Python / now |\n|---|---|---|---|---|---|---|")
    for folder, name in tasks:
        source = ROOT / "benchmarks" / folder / name
        base = work / (folder + "_" + name)
        runs = {}
        if args.before:
            build_yumiscript(Path(args.before).resolve(), source.with_suffix(".yus"), str(base) + ".before")
            runs["before"] = [str(base) + ".before"]
        build_yumiscript(ROOT, source.with_suffix(".yus"), str(base) + ".now")
        runs["now"] = [str(base) + ".now"]
        if source.with_suffix(".cpp").exists():
            subprocess.run([os.environ.get("CXX", "g++"), "-O2", "-std=c++17", "-o", str(base) + ".cpp.x", str(source.with_suffix(".cpp"))], check=True)
            runs["cpp"] = [str(base) + ".cpp.x"]
        if source.with_suffix(".py").exists():
            runs["python"] = [sys.executable, str(source.with_suffix(".py"))]
        times = {k: [] for k in runs}
        outputs = {}
        for _ in range(args.n):
            for key, command in runs.items():
                seconds, output, code = cpu(command, work)
                times[key].append(seconds)
                outputs[key] = (output, code)
        middle = {k: statistics.median(v) for k, v in times.items()}
        same = len(set(outputs.values())) == 1 and next(iter(outputs.values()))[1] == 0
        cell = lambda k: f"{middle[k]:.3f}" if k in middle else "–"
        ratio = lambda a, b: f"{middle[a] / middle[b]:.1f}" if a in middle and b in middle and middle[b] else "–"
        label = f"{folder}/{name}" + ("" if same else " (OUTPUTS DIFFER)")
        print(f"| {label} | {cell('before')} | {cell('now')} | {cell('cpp')} | {cell('python')} | {ratio('now', 'cpp')} | {ratio('python', 'now')} |", flush=True)


if __name__ == "__main__":
    main()

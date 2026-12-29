"""Benchmark of profile v3 (dynamic values, maps, builders): native ELF vs the Rust VM vs CPython.

  python3 selfhost/native/bench_v3.py --vm /path/to/yumiscript [--repeats 5] [--only NAME ...]

Prints Markdown tables (BENCH.md holds the numbers of the last run).  Each row is the wall clock of the whole process
(time.perf_counter around fork/exec/wait) over `--repeats` runs with min/median/max; native rows also give the peak resident
set size of the child (ru_maxrss from wait4, median).  The same YumiScript source runs natively (`--profile=v3`, empty
environment) and on the Rust VM; the CPython rows are hand-written equivalents (dict, list.append): context, not a
like-for-like comparison.  The map benchmarks build maps of N string keys again and again so that total work is the same
for every N (200,000 insertions).
"""
import argparse
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DRIVER = ROOT / "selfhost" / "native" / "native_main.yus"

MAP_YUS = """var total = 0
var r = 0
while r < %(reps)d {
    var m = {}
    var i = 0
    while i < %(n)d {
        m["k" + str(i)] = i
        i = i + 1
    }
    var t = 0
    for k in m { t = t + m[k] }
    total = total + t
    r = r + 1
}
print(total)
"""
MAP_PY = """total = 0
for r in range(%(reps)d):
    m = {}
    for i in range(%(n)d):
        m["k" + str(i)] = i
    t = 0
    for k in m:
        t = t + m[k]
    total += t
print(total)
"""
CASES = {
    "fib30": ("fib(30), recursive calls", "fn fib(n) {\n    if n < 2 { return n }\n    return fib(n - 1) + fib(n - 2)\n}\nprint(fib(30))\n",
              "def fib(n):\n    return n if n < 2 else fib(n - 1) + fib(n - 2)\nprint(fib(30))\n"),
    "loop5m": ("5,000,000 loop iterations with `%`", "var i = 0\nvar s = 0\nwhile i < 5000000 {\n    s = s + i % 7\n    i = i + 1\n}\nprint(s)\n",
               "i = 0\ns = 0\nwhile i < 5000000:\n    s = s + i % 7\n    i = i + 1\nprint(s)\n"),
    "builder1m": ("1,000,000 list_builder pushes, then a sum with get()",
                 "import std.collections as collections\nlet lb = collections.list_builder()\nvar i = 0\nwhile i < 1000000 {\n    lb.push(i)\n    i = i + 1\n}\n"
                 "var t = 0\ni = 0\nwhile i < 1000000 {\n    t = t + lb.get(i)\n    i = i + 1\n}\nprint(t)\n",
                 "lb = []\ni = 0\nwhile i < 1000000:\n    lb.append(i)\n    i = i + 1\nt = 0\ni = 0\nwhile i < 1000000:\n    t = t + lb[i]\n    i = i + 1\nprint(t)\n"),
}
for n in (10, 1000, 20000, 100000):
    reps = 200000 // n
    CASES["map%d" % n] = ("maps of %d string keys, built %d times (200,000 insertions + iteration)" % (n, reps),
                          MAP_YUS % {"reps": reps, "n": n}, MAP_PY % {"reps": reps, "n": n})


def run_once(command, env=None):
    start = time.perf_counter()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    out = process.stdout.read()
    err = process.stderr.read()
    _, status, usage = os.wait4(process.pid, 0)
    elapsed = time.perf_counter() - start
    if not (os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0):
        raise SystemExit("failed: %r\n%s" % (command, err.decode()))
    return elapsed, out.decode().strip(), usage.ru_maxrss


def timed(command, env, repeats):
    samples, rss, output = [], [], None
    for _ in range(repeats):
        elapsed, out, maxrss = run_once(command, env)
        samples.append(elapsed)
        rss.append(maxrss)
        if output is not None and output != out:
            raise SystemExit("output changed between runs")
        output = out
    return samples, rss, output


def row(label, samples, output, rss=None):
    peak = "-" if rss is None else "%d" % (statistics.median(rss) // 1024)
    return "| %s | %d | %.3f | %.3f | %.3f | %s | %s |" % (label, len(samples), min(samples), statistics.median(samples), max(samples), output, peak)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--vm", required=True)
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="native_bench_v3_"))
    empty = {"PATH": "/nonexistent"}
    for name, (title, yus, py) in CASES.items():
        if args.only and name not in args.only:
            continue
        source = tmp / (name + ".yus")
        source.write_text(yus)
        binary = tmp / name
        subprocess.run([args.vm, "run", "--max-steps", "4000000000", str(DRIVER), "--", str(source), str(binary), "--profile=v3"], check=True, cwd=ROOT)
        print("### " + title, "", "| runner | repeats | min s | median s | max s | output | peak RSS MiB |", "|---|---|---|---|---|---|---|", sep="\n")
        samples, rss, out = timed([str(binary)], empty, args.repeats)
        print(row("native ELF, profile v3", samples, out, rss))
        native = statistics.median(samples)
        samples, _, out = timed([args.vm, "run", "--max-steps", "100000000000", str(source)], None, args.repeats)
        print(row("Rust VM (`yumiscript run`)", samples, out))
        vm = statistics.median(samples)
        pyfile = tmp / (name + ".py")
        pyfile.write_text(py)
        samples, _, out = timed([sys.executable, str(pyfile)], None, args.repeats)
        print(row("CPython %s (equivalent .py)" % platform.python_version(), samples, out))
        cpython = statistics.median(samples)
        print("", "Median ratio native / Rust VM = %.3f, native / CPython = %.3f (below 1 means native is faster)." % (native / vm, native / cpython), "", sep="\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()

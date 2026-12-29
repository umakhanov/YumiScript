"""Benchmark of profile v2 (lists, strings, heap): native ELF vs the Rust VM vs CPython.

  python3 selfhost/native/bench_v2.py --vm /path/to/yumiscript [--repeats 5]

Writes a Markdown table to standard output (BENCH.md holds the numbers of the last run). Each row is the wall clock of
the whole process (time.perf_counter around fork/exec/wait), repeated, with min/median/max; the native rows also report
the peak resident set size of the child (ru_maxrss from wait4), because strings and lists are copied and never freed.
The CPython rows run a hand-written equivalent that uses in-place mutation (list element writes, `s += ...`), which is
NOT the value-copy semantics of YumiScript: they are context, not a like-for-like comparison.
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
V2 = ROOT / "examples" / "native" / "v2"
DRIVER = ROOT / "selfhost" / "native" / "native_main.yus"

PYTHON = {
    "bench_list_read": "xs = []\nfor i in range(1000):\n    xs.append(i * 3 % 1000)\ntotal = 0\nfor i in range(5000000):\n    total = total + xs[i % 1000]\nprint(total)\n",
    "bench_string_build": 's = ""\nfor i in range(6000):\n    s = s + str(i) + ","\nprint(len(s))\n',
    "bench_sieve": ("flags = [i >= 2 for i in range(3001)]\nfor i in range(2, 3001):\n    if flags[i]:\n        j = i * i\n"
                    "        while j <= 3000:\n            flags[j] = False\n            j = j + i\nprint(sum(1 for f in flags if f))\n"),
}
TITLES = {
    "bench_list_read": "5,000,000 bounds-checked list reads (list of 1000 ints)",
    "bench_string_build": "6000 string concatenations (the string is copied each time)",
    "bench_sieve": "sieve of Eratosthenes on list[bool] of 3001 (every element write copies the list)",
}


def run_once(command, env=None):
    start = time.perf_counter()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    out = process.stdout.read()
    err = process.stderr.read()
    _, status, usage = os.wait4(process.pid, 0)
    elapsed = time.perf_counter() - start
    process.returncode = 0 if os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0 else 1
    if process.returncode:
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
    extra = "" if rss is None else " %d" % (statistics.median(rss) // 1024)
    return "| %s | %d | %.3f | %.3f | %.3f | %s | %s |" % (label, len(samples), min(samples), statistics.median(samples),
                                                        max(samples), output, extra.strip() or "-")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--vm", required=True)
    args = parser.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="native_bench_v2_"))
    empty = {"PATH": "/nonexistent"}
    lines = []
    for name in ("bench_list_read", "bench_string_build", "bench_sieve"):
        binary = tmp / name
        subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(DRIVER), "--", str(V2 / (name + ".yus")),
                        str(binary), "--profile=v2"], check=True, cwd=ROOT)
        lines += ["### " + TITLES[name], "", "| runner | repeats | min s | median s | max s | output | peak RSS MiB |", "|---|---|---|---|---|---|---|"]
        samples, rss, out = timed([str(binary)], empty, args.repeats)
        lines.append(row("native ELF, profile v2", samples, out, rss))
        native = statistics.median(samples)
        samples, _, out = timed([args.vm, "run", "--max-steps", "100000000000", str(V2 / (name + ".yus"))], None, args.repeats)
        lines.append(row("Rust VM (`yumiscript run`)", samples, out))
        vm = statistics.median(samples)
        py = tmp / (name + ".py")
        py.write_text(PYTHON[name])
        samples, _, out = timed([sys.executable, str(py)], None, args.repeats)
        lines.append(row("CPython %s (in-place equivalent .py)" % platform.python_version(), samples, out))
        cpython = statistics.median(samples)
        lines += ["", "Median ratio native / Rust VM = %.2f, native / CPython = %.2f (a value below 1 means native is faster)." % (native / vm, native / cpython), ""]
    print("\n".join(lines))


if __name__ == "__main__":
    main()

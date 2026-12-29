"""Benchmark of the native backend: native ELF vs the Rust VM vs the Python-hosted reference interpreter vs CPython.

  python3 selfhost/native/bench.py [--repeats 5] [--vm /path/to/yumiscript]

Writes a Markdown table to standard output (BENCH.md holds the numbers of the last run).
The Python-hosted interpreter (`python3 yumiscript.py run`) is too slow for the full sizes, so it is timed on a smaller
size and scaled linearly (fib: by the call count ratio; loop: by the iteration ratio); those rows are marked "scaled".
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
EXAMPLES = ROOT / "examples" / "native"
DRIVER = ROOT / "selfhost" / "native" / "native_main.yus"


def calls(n):
    a, b = 1, 1  # calls(0) = calls(1) = 1; calls(n) = 1 + calls(n-1) + calls(n-2)
    for _ in range(n):
        a, b = b, a + b + 1
    return a


def timed(command, env=None, repeats=5):
    samples = []
    output = None
    for _ in range(repeats):
        start = time.perf_counter()
        done = subprocess.run(command, capture_output=True, text=True, env=env, timeout=3600)
        samples.append(time.perf_counter() - start)
        if done.returncode != 0:
            raise SystemExit("failed: %r\n%s" % (command, done.stderr))
        if output is not None and output != done.stdout:
            raise SystemExit("output changed between runs: %r" % (command,))
        output = done.stdout
    return samples, output.strip()


def row(label, samples, output, scale=1.0):
    scaled = [s * scale for s in samples]
    note = "" if scale == 1.0 else " (scaled x%.0f)" % scale
    return "| %s%s | %s | %.3f | %.3f | %.3f | %s |" % (
        label, note, len(samples), min(scaled), statistics.median(scaled), max(scaled), output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--vm", default=os.environ.get("YUMI_NATIVE_VM"))
    args = parser.parse_args()
    vm = args.vm
    if vm is None:
        raise SystemExit("pass --vm /path/to/yumiscript (the Rust VM binary)")
    tmp = Path(tempfile.mkdtemp(prefix="native_bench_"))
    empty = {"PATH": "/nonexistent"}
    lines = []
    cases = [
        ("fib(32)", "bench_fib32", "fib", 32),
        ("loop, 100,000,000 iterations", "bench_loop100m", "loop", 100_000_000),
    ]
    for title, name, kind, size in cases:
        source = EXAMPLES / (name + ".yus")
        binary = tmp / name
        compile_command = [sys.executable, str(ROOT / "yumiscript.py"), "run", str(DRIVER), "--", str(source), str(binary)]
        subprocess.run(compile_command, check=True, cwd=ROOT)
        lines.append("### " + title)
        lines.append("")
        lines.append("| runner | repeats | min s | median s | max s | output |")
        lines.append("|---|---|---|---|---|---|")
        samples, out = timed([str(binary)], empty, args.repeats)
        lines.append(row("native ELF (YumiScript-written backend)", samples, out))
        native_median = statistics.median(samples)
        samples, out = timed([vm, "run", "--max-steps", "100000000000", str(source)], None, args.repeats)
        lines.append(row("Rust VM (`yumiscript run`)", samples, out))
        vm_median = statistics.median(samples)
        # CPython running the equivalent program
        if kind == "fib":
            py_source = "import sys\nsys.setrecursionlimit(10000)\ndef fib(n):\n    return n if n < 2 else fib(n-1) + fib(n-2)\nprint(fib(32))\n"
        else:
            py_source = "i = 0\ntotal = 0\nwhile i < 100000000:\n    total = total + i % 3\n    i = i + 1\nprint(total)\n"
        py_file = tmp / (name + "_cpython.py")
        py_file.write_text(py_source)
        samples, out = timed([sys.executable, str(py_file)], None, args.repeats)
        lines.append(row("CPython %s (equivalent .py)" % platform.python_version(), samples, out))
        cpython_median = statistics.median(samples)
        # the Python-hosted YumiScript interpreter on a smaller size, scaled
        if kind == "fib":
            small, scale = 18, calls(32) / calls(18)
            small_source = tmp / "small_fib.yus"
            small_source.write_text(
                "fn fib(n) {\n    if n < 2 { return n }\n    return fib(n - 1) + fib(n - 2)\n}\nprint(fib(%d))\n" % small)
        else:
            small, scale = 1_000_000, 100.0
            small_source = tmp / "small_loop.yus"
            small_source.write_text(
                "var i = 0\nvar total = 0\nwhile i < %d {\n    total = total + i %% 3\n    i = i + 1\n}\nprint(total)\n" % small)
        samples, out = timed([sys.executable, str(ROOT / "yumiscript.py"), "run", str(small_source)], None, args.repeats)
        lines.append(row("Python-hosted `yumiscript.py run` (size %s)" % format(small, ","), samples, out, scale))
        python_host = statistics.median(samples) * scale
        lines.append("")
        lines.append("Speed-up of native over: Rust VM x%.0f, CPython x%.0f, `yumiscript.py run` x%.0f (scaled)." % (
            vm_median / native_median, cpython_median / native_median, python_host / native_median))
        lines.append("")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

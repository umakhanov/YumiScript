"""Compare two builds of `yumiscript-rt` (and the independent `yumiscript` tool) on the same programs.

    python3 benchmarks/runtime_compare.py --new target/release --baseline /path/to/0.4.6/yumiscript-rt [--repeats 7] [--json out.json]

Every program is compiled once by the Python reference compiler to the same `.ybc`, so both runtimes execute identical
bytecode. Each measurement is the median of N runs of a fresh process (so it includes process start); the minimum and
maximum are kept too. Output is checked: a run whose standard output differs between the builds is reported, not timed.
Peak memory is the resident-set high-water mark (VmHWM, kB) of one extra run of each build, read from /proc, so both builds are measured the same way (resident set, not proportional set).
"""
import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PROGRAMS = {
    "hello": 'print("hello")\n',
    "fib": "fn fib(n) { if n < 2 { return n }\n return fib(n - 1) + fib(n - 2) }\nprint(fib(27))\n",
    "loop": "var s = 0\nvar i = 0\nwhile i < 3000000 { s = s + i % 7\n i = i + 1 }\nprint(s)\n",
    "text": 'var out = ""\nfor i in range(2000) { out = out + f"$i," }\nprint(len(out))\n',
    "dict": "var m = {}\nvar i = 0\nwhile i < 20000 { m[str(i)] = i\n i = i + 1 }\nvar t = 0\nfor k in m { t = t + m[k] }\nprint(t)\n",
}


def run(command, repeats):
    times, out = [], None
    for _ in range(repeats):
        start = time.perf_counter()
        done = subprocess.run(command, capture_output=True, text=True)
        times.append((time.perf_counter() - start) * 1000)
        if done.returncode:
            return None
        out = done.stdout
    return {"median_ms": statistics.median(times), "min_ms": min(times), "max_ms": max(times), "stdout": out}


def one_peak(command):
    """Peak resident memory (kB, `VmHWM`) of one run, read from /proc while it runs. A process that ends before the first
    reading (a few milliseconds) gives None. `ru_maxrss` is not used: a child started by fork inherits its parent's value."""
    process = subprocess.Popen([str(c) for c in command], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    peak = None
    while process.poll() is None:
        try:
            for line in Path(f"/proc/{process.pid}/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    reading = int(line.split()[1])
                    peak = reading if peak is None else max(peak, reading)
        except OSError:
            break
        time.sleep(0.002)
    process.wait()
    return peak


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--new", required=True, type=Path, help="directory with the new `yumiscript-rt` and `yumiscript`")
    parser.add_argument("--baseline", type=Path, help="the older `yumiscript-rt` executable")
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if args.repeats < 5:
        parser.error("at least 5 repeats are needed for a meaningful median")
    new_rt, new_cli = args.new / "yumiscript-rt", args.new / "yumiscript"
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, source in PROGRAMS.items():
            path = Path(tmp) / f"{name}.yus"
            path.write_text(source, encoding="utf-8")
            ybc = Path(tmp) / f"{name}.ybc"
            subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "compile", str(path), "-o", str(ybc)], check=True, capture_output=True)
            candidates = {"yumiscript-rt new (bytecode)": [new_rt, "--max-steps", "1000000000", ybc],
                          "yumiscript new (source: compile + run)": [new_cli, "run", "--max-steps", "1000000000", path]}
            if args.baseline:
                candidates["yumiscript-rt baseline (bytecode)"] = [args.baseline, "--max-steps", "1000000000", ybc]
            reference = None
            for label, command in candidates.items():
                result = run([str(c) for c in command], args.repeats)
                if result is None:
                    rows.append({"program": name, "build": label, "error": "failed"})
                    continue
                if reference is None:
                    reference = result["stdout"]
                result["peak_rss_kb"] = one_peak(command)
                result["output_matches"] = result["stdout"] == reference
                rows.append({"program": name, "build": label, **result})
    meta = {"platform": platform.platform(), "machine": platform.machine(), "python": platform.python_version(), "cpus": os.cpu_count(), "repeats": args.repeats}
    print(f"{'program':8} {'build':36} {'median ms':>10} {'min':>8} {'max':>8} {'peak RSS KB':>12}  output")
    for row in rows:
        if "error" in row:
            print(f"{row['program']:8} {row['build']:36} {row['error']}")
        else:
            print(f"{row['program']:8} {row['build']:36} {row['median_ms']:10.1f} {row['min_ms']:8.1f} {row['max_ms']:8.1f} {str(row['peak_rss_kb']):>12}  {'same' if row['output_matches'] else 'DIFFERENT'}")
    if args.json:
        args.json.write_text(json.dumps({"meta": meta, "rows": [{k: v for k, v in r.items() if k != "stdout"} for r in rows]}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

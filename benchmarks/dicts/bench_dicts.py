"""Dictionary benchmark: yumiscript-rt (old linear map vs hash map) against the Python reference VM.

usage: bench_dicts.py <new yumiscript-rt> <old yumiscript-rt or -> <output.json>
Each cell is the median of 5 runs (fewer when one run is already slow, and `timeout` when it exceeds the limit).
The reference copies a dictionary on every index assignment, so its 100 000-entry runs are very slow: that is its
semantics, not a measurement error. Time is the whole process (start-up included); memory is peak RSS of the child.
"""
import json, os, platform, statistics, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = [sys.executable, str(ROOT / "yumiscript.py")]
TIMEOUT = 150
STEPS = "1000000000"

PROGRAMS = {
    "int keys": """
var m = {{}}
var i = 0
while i < {n} {{ m[i] = i * 2; i = i + 1 }}
var total = 0
var j = 0
while j < {n} {{ total = total + m[j]; j = j + 1 }}
print(len(m), total)
""",
    "string keys": """
var m = {{}}
var i = 0
while i < {n} {{ m["key" + str(i)] = i; i = i + 1 }}
var total = 0
var j = 0
while j < {n} {{ total = total + m["key" + str(j)]; j = j + 1 }}
print(len(m), total)
""",
    "tuple keys": """
var m = {{}}
var i = 0
while i < {n} {{ m[(i, i % 7)] = i; i = i + 1 }}
var total = 0
var j = 0
while j < {n} {{ total = total + m[(j, j % 7)]; j = j + 1 }}
print(len(m), total)
""",
}
SIZES = [10, 1000, 100000]


def run(cmd, limit=TIMEOUT):
    start = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    try:
        out, err = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        proc.kill(); proc.communicate()
        return None
    elapsed = time.perf_counter() - start
    return elapsed, out.decode().strip(), proc.returncode


def peak_rss(cmd):
    import resource
    before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    subprocess.run(cmd, capture_output=True, timeout=TIMEOUT)
    after = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return after / 1024 if after > before else None  # MB; unknown when an earlier child was larger


def cell(cmd, reps=5):
    times, answer = [], None
    for _ in range(reps):
        r = run(cmd)
        if r is None:
            return {"status": "timeout", "limit_s": TIMEOUT}
        elapsed, answer, code = r
        if code:
            return {"status": f"exit {code}"}
        times.append(elapsed)
        if elapsed > 20:
            break
    return {"status": "ok", "median_s": statistics.median(times), "min_s": min(times), "max_s": max(times), "runs": len(times), "answer": answer}


def main():
    new, old, out = sys.argv[1], sys.argv[2], sys.argv[3]
    backends = {"yumiscript-rt hash map": [new], "Python VM (reference)": None}
    if old != "-":
        backends["yumiscript-rt 0.4.6 (linear map)"] = [old]
    results = {"environment": {"python": platform.python_version(), "machine": platform.machine(), "cpus": os.cpu_count(), "system": platform.platform()}, "cells": []}
    with tempfile.TemporaryDirectory() as tmp:
        for name, template in PROGRAMS.items():
            for n in SIZES:
                src = Path(tmp) / "p.yus"
                src.write_text(template.format(n=n))
                ybc = Path(tmp) / "p.ybc"
                subprocess.run([*CLI, "compile", str(src), "-o", str(ybc)], check=True, capture_output=True)
                for backend, base in backends.items():
                    cmd = [*base, "--max-steps", STEPS, str(ybc)] if base else [*CLI, "run", str(ybc), "--max-steps", STEPS]
                    result = cell(cmd, reps=5 if n < 100000 or base else 1)
                    if result["status"] == "ok":
                        result["peak_rss_mb"] = peak_rss(cmd) if (base and result["median_s"] < 30) else None
                    results["cells"].append({"program": name, "entries": n, "backend": backend, **result})
                    print(name, n, backend, result.get("median_s", result["status"]), flush=True)
    Path(out).write_text(json.dumps(results, indent=1))


main()

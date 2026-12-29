#!/usr/bin/env python3
"""The same source built by the old and by the new compiler, and the same program in Python:  speed.py OLDTOOLS NEWTOOLS [RUNS]

Processor time (user + system) in seconds, the best of RUNS (3): on a machine that is busy the best run is the least disturbed one.  All outputs of one program must be equal."""
import os
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROGRAMS = ["arrays100/ints", "arrays100/floats", "arrays100/fields", "arrays100/matrix", "arrays100/params", "arrays100/toplevel", "cross050/fib32", "cross050/float", "cross050/dicts",
            "cross050/strings", "cross050/collections"]
old, new, runs = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3


def took(command, folder):
    best, out = None, None
    for _ in range(runs):
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        try:
            r = subprocess.run(["nice", "-n", "10", *command], capture_output=True, text=True, timeout=120, cwd=folder, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return None, "over 120 s"
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        if r.returncode != 0:
            return None, "failed: " + r.stderr[-80:]
        spent = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
        best, out = spent if best is None else min(best, spent), r.stdout
    return best, out


print("| program | old | new | Python | old / new | outputs |\n|---|---|---|---|---|---|")
print("load", os.getloadavg(), "Python", sys.version.split()[0], file=sys.stderr)
for name in PROGRAMS:
    source = ROOT / "benchmarks" / name
    if not source.with_suffix(".yus").exists():
        continue
    with tempfile.TemporaryDirectory() as folder:
        results = []
        for tools in (old, new):
            b = subprocess.run([f"{Path(tools).resolve()}/yumic", "build", str(source.with_suffix(".yus")), "-o", f"{folder}/p", "--profile=v3"], capture_output=True, text=True, timeout=300)
            results.append(took([f"{folder}/p"], folder) if b.returncode == 0 else (None, "not built: " + b.stdout[-90:].strip()))
        results.append(took([sys.executable, str(source.with_suffix(".py"))], folder))
        cells = ["%.2f" % t if t is not None else what.replace("\n", " ") for t, what in results]
        same = {what for t, what in results if t is not None}
        ratio = "%.1f" % (results[0][0] / results[1][0]) if results[0][0] and results[1][0] else ""
        print(f"| {name} | {' | '.join(cells)} | {ratio} | {'equal' if len(same) == 1 else 'DIFFERENT'} |", flush=True)

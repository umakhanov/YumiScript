#!/usr/bin/env python3
"""Where do compile time and memory go?  Runs `yumic build PROGRAM --stats` several times and groups the phase table by kind.

    python3 benchmarks/kl/compile_profile.py --compiler PATH_TO_YUMIC PROGRAM.yus [PROGRAM.yus ...] [--runs 5] [--json OUT.json] [--per-file]

The compiler must be a native build of selfhost/yumic.yus made from a tree that has `--stats` (selfhost/native/prof.yus); a compiler that runs as a native
program also reports the allocations of its own runtime.  CPU time comes from /proc/self/schedstat of the compiler process (resolution about 4 ms; there is
no wall clock on purpose: a shared machine makes wall time useless).  Output: per group min / median / max over the runs of the CPU milliseconds, plus the
allocated MiB and the number of allocations (these are exact and identical from run to run), and the peak resident set (VmHWM).
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROW = re.compile(r"^(?P<name>.+?)\s+(?P<cpu>\d+\.\d+)\s+(?P<rss>\d+\.\d+)(?:\s+(?P<alloc>\d+\.\d+)\s+(?P<allocs>\d+)\s+(?P<gc>\d+))?$")


def group(name):
    """The kind of a phase row: the first word(s) of its name with the file name removed."""
    if name.startswith("rt lex "):
        return "runtime: lex (rt/*.yus)"
    if name.startswith("rt parse "):
        return "runtime: parse (rt/*.yus)"
    if name.startswith("lex "):
        return "program and imports: lex"
    if name.startswith("parse "):
        return "program and imports: parse"
    if name.startswith("lower: module "):
        return "lower (ir3): user modules"
    if name == "lex + parse main program (1st)":
        return "program: first lex + parse (yumic.build)"
    return name


def parse(text):
    rows = []
    for line in text.splitlines():
        m = ROW.match(line.rstrip())
        if m and m.group("name") not in ("phase",) and not m.group("name").startswith("total"):
            rows.append({"name": m.group("name").strip(), "cpu_ms": float(m.group("cpu")), "rss_mib": float(m.group("rss")),
                         "alloc_mib": float(m.group("alloc")) if m.group("alloc") else None,
                         "allocs": int(m.group("allocs")) if m.group("allocs") else None})
    return rows


def run(compiler, program, out):
    done = subprocess.run([compiler, "build", str(program), "-o", str(out), "--profile=v3", "--stats"], capture_output=True, text=True, timeout=600)
    if done.returncode != 0:
        sys.exit("compile failed: %s %s" % (done.stdout[-400:], done.stderr[-400:]))
    return parse(done.stdout), done.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("programs", nargs="+")
    ap.add_argument("--compiler", required=True)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--json")
    ap.add_argument("--per-file", action="store_true", help="also list every row (median of the runs)")
    args = ap.parse_args()
    report = {}
    with tempfile.TemporaryDirectory() as tmp:
        for program in args.programs:
            runs = []
            last_text = ""
            for i in range(args.runs + 1):
                rows, last_text = run(args.compiler, program, Path(tmp) / "out")
                if i > 0:                      # the first run is a warm-up (file cache)
                    runs.append(rows)
            names = [r["name"] for r in runs[0]]
            for rows in runs:
                if [r["name"] for r in rows] != names:
                    sys.exit("the phase rows differ between runs")
            per_row = []
            for k, name in enumerate(names):
                per_row.append({"name": name, "group": group(name),
                                "cpu": [rows[k]["cpu_ms"] for rows in runs],
                                "rss_mib": runs[0][k]["rss_mib"], "alloc_mib": runs[0][k]["alloc_mib"], "allocs": runs[0][k]["allocs"]})
            groups = {}
            order = []
            for r in per_row:
                g = r["group"]
                if g not in groups:
                    groups[g] = {"cpu": [0.0] * len(runs), "alloc_mib": 0.0, "allocs": 0, "rows": 0, "rss_mib": 0.0}
                    order.append(g)
                for i in range(len(runs)):
                    groups[g]["cpu"][i] += r["cpu"][i]
                groups[g]["alloc_mib"] += r["alloc_mib"] or 0.0
                groups[g]["allocs"] += r["allocs"] or 0
                groups[g]["rows"] += 1
                groups[g]["rss_mib"] = r["rss_mib"]
            totals = [sum(groups[g]["cpu"][i] for g in order) for i in range(len(runs))]
            total_row = re.search(r"^total .*$", last_text, re.M).group(0).split()
            peak = float(total_row[-4] if len(total_row) >= 9 else total_row[-1])      # the HWM column (it is the last one when the compiler is not native)
            print("== %s  (%d runs after a warm-up; CPU ms min / median / max; alloc MiB and allocations exact)" % (program, len(runs)))
            print("%-46s %9s %9s %9s %9s %10s %5s" % ("group", "min", "median", "max", "alloc MiB", "allocs", "rows"))
            for g in order:
                c = groups[g]["cpu"]
                print("%-46s %9.1f %9.1f %9.1f %9.1f %10d %5d" % (g, min(c), statistics.median(c), max(c), groups[g]["alloc_mib"], groups[g]["allocs"], groups[g]["rows"]))
            print("%-46s %9.1f %9.1f %9.1f %9.1f %10d" % ("TOTAL", min(totals), statistics.median(totals), max(totals),
                                                      sum(groups[g]["alloc_mib"] for g in order), sum(groups[g]["allocs"] for g in order)))
            print("peak resident set of the compiler (VmHWM, last run): %.1f MiB" % peak)
            print()
            if args.per_file:
                for r in per_row:
                    print("  %-60s %8.1f ms  rss %6.1f  alloc %7.1f MiB  %9s allocs" % (r["name"], statistics.median(r["cpu"]), r["rss_mib"], r["alloc_mib"] or 0, r["allocs"] or 0))
            report[program] = {"runs": len(runs), "groups": {g: {"cpu_ms": groups[g]["cpu"], "alloc_mib": round(groups[g]["alloc_mib"], 1), "allocs": groups[g]["allocs"]} for g in order},
                               "total_cpu_ms": totals, "peak_rss_mib": peak, "rows": per_row}
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

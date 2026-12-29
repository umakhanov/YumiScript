#!/usr/bin/env python3
"""equiv_audit.py RUN_DIR: re-checks every method G.3 counts as covered against one testrun output directory (DevEngine).

A method is counted through an `equivalent` entry of tests/manifests/equiv.json (YumiScript test program + case names).  This reads the
per-job logs of `testrun --out RUN_DIR` (lines `CASE ... ok|FAIL|ERROR|skipped`) and lists every counted entry whose cases did not all
end `ok` in that run: a case that failed, was skipped, or whose program never ran.  Exit 1 when any is found.  Use it after every
regression of the whole tree: a method that "counts" but does not pass in the current run must not be reported as covered.
--ran-only: only the entries whose test program ran in RUN_DIR (a partial run, e.g. the replay step of devengine/rerecord_tree.sh); an entry whose program did not
run is then not reported, every case of a program that ran must still be `ok`.
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINE = re.compile(r"^(\w+) \.\.\. (ok|FAIL|ERROR|skipped.*|skip.*)$")


def job_logs(run):
    logs = {}
    for p in (Path(run) / "logs").glob("*.log"):
        stem = p.stem.split(".")[-1]
        cases = {}
        for line in p.read_text(errors="replace").splitlines():
            m = LINE.match(line.strip())
            if m:
                cases[m.group(1)] = m.group(2).split()[0]
        logs.setdefault(stem, {}).update(cases)
    return logs


def main():
    args = [a for a in sys.argv[1:] if a != "--ran-only"]
    ran_only = "--ran-only" in sys.argv[1:]
    run = args[0]
    logs = job_logs(run)
    entries = json.loads((ROOT / "tests/manifests/equiv.json").read_text())["equivalents"]
    bad = []
    counted = 0
    for e in entries:
        if e.get("status") != "equivalent":
            continue
        if ran_only and Path(e["yus"]).stem not in logs:
            continue
        counted += len(e["tests"])
        stem = Path(e["yus"]).stem
        got = logs.get(stem)
        for case in e["cases"]:
            verdict = "not run" if got is None else got.get(case, "missing")
            if verdict != "ok":
                bad.append((e["yus"], case, verdict, e["tests"]))
    print("%d counted methods in %d equivalent entries; %d cases not ok in %s" % (counted, len(entries), len(bad), run))
    for yus, case, verdict, tests in bad:
        print("  %-8s %s::%s  (%s)" % (verdict, yus, case, ", ".join(tests)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Take methods whose replay FAILED out of a recording directory and its generated test files (they stay Python and stay in the TODO list; the reason goes to _native_gaps.json).

usage: prune_replay.py MANIFEST_DIR  METHOD_SUFFIX=reason [...]       (METHOD_SUFFIX: the part after the module, e.g. Differential.test_x)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv):
    directory = ROOT / argv[1]
    gaps_file = directory / "_native_gaps.json"
    gaps = json.loads(gaps_file.read_text()) if gaps_file.exists() else {}
    for item in argv[2:]:
        suffix, reason = item.split("=", 1)
        found = [f for f in directory.glob("test_*.json") if (lambda m: m.endswith("." + suffix) or m == suffix)(json.loads(f.read_text())["method"])]
        if len(found) != 1:
            raise SystemExit("not exactly one method for %s: %s" % (suffix, found))
        method = json.loads(found[0].read_text())["method"]
        found[0].unlink()
        gaps[method] = reason
        name = method.split(".")[-1]
    # the test files are generated again from what is left (devtools/regen_tests.py)
    import subprocess
    subprocess.run([sys.executable, str(ROOT / "devtools" / "regen_tests.py"), directory.parent.name, directory.name], check=True)
    gaps_file.write_text(json.dumps(gaps, indent=1, sort_keys=True) + "\n")


main(sys.argv)

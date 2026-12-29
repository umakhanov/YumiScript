#!/usr/bin/env python3
"""Generate the test files of a recording directory again from its method files, one per module (after methods were taken out with prune_replay.py).

usage: regen_tests.py FAMILY NAME      (FAMILY = cliruns | progruns | vmruns)
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devtools"))
family, name = sys.argv[1], sys.argv[2]
module = __import__({"cliruns": "record_clis", "progruns": "record_programs", "vmruns": "record_vmruns", "apiruns": "record_api"}[family])
out = ROOT / "tests" / "manifests" / family / name
if family == "apiruns":
    for old in (ROOT / "tests" / "g2_programs").glob("test_apiruns_%s.yus" % name):
        old.unlink()
    module.generate_all(str(ROOT / "tests" / "g2_programs" / "test_apiruns"), out)
    print("regenerated", name)
    sys.exit(0)
for old in (ROOT / "tests" / "g2_programs").glob("test_%s_%s_*.yus" % (family, name)):
    old.unlink()
groups = {}
import json
for f in sorted(out.glob("test_*.json")):
    method = json.loads(f.read_text(encoding="utf-8"))["method"]
    groups.setdefault(method.split(".")[0], []).append(method)
for mod, methods in groups.items():
    module.generate(ROOT / "tests" / "g2_programs" / ("test_%s_%s_%s.yus" % (family, name, mod[5:])), out, methods)
print(len(groups), "files", sum(len(v) for v in groups.values()), "methods")

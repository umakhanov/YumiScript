#!/usr/bin/env python3
"""remaining_groups.py: the MANDATORY not-covered G.3 methods grouped by test module and first blocker word (DevEngine; prints a compact table)."""
import json, collections, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "devtools"))
import classify_remaining as cr
equiv = cr.equivalents() if hasattr(cr, "equivalents") else set()
a = json.loads((ROOT / "tests/manifests/remaining_audit.json").read_text())["methods"]
ro = json.loads((ROOT / "tests/manifests/reference_only.json").read_text())
ro_ids = {m for m, v in (ro.get("methods", ro).items() if isinstance(ro, dict) else []) if isinstance(v, dict) and v.get("class") == "REFERENCE_ONLY"}
groups = collections.Counter()
for mid, info in (a.items() if isinstance(a, dict) else ((x["method"], x) for x in a)):
    if mid in ro_ids: continue
    mod = mid.split(".")[0]
    why = (info.get("why") or info.get("reason") or info.get("class") or "?") if isinstance(info, dict) else str(info)
    groups[(mod, re.split(r"[:;(]", str(why))[0][:40])] += 1
for (mod, why), n in groups.most_common(40):
    print("%3d  %-32s %s" % (n, mod, why))
print("total", sum(groups.values()))

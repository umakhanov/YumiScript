#!/usr/bin/env python3
"""mandatory_left.py: the exact MANDATORY G.3 methods not covered yet (same sources as classify_remaining.py; DevEngine)."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "devtools"))
import classify_remaining as cr
done = cr.covered()
eq = {t for e in json.loads((ROOT / "tests/manifests/equiv.json").read_text())["equivalents"] if e.get("status") == "equivalent" for t in e["tests"]}
ro = {k for k, v in json.loads((ROOT / "tests/manifests/reference_only.json").read_text())["methods"].items() if v.get("decision") == "REFERENCE_ONLY"}
left = []
for path in sorted((ROOT / "tests").glob("test_*.py")):
    for mid, text, head in cr.methods(path):
        if mid in done or mid in eq or mid in ro:
            continue
        left.append(mid)
for m in left:
    print(m)
print(len(left), "mandatory not covered")

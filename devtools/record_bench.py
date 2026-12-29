#!/usr/bin/env python3
"""Records, once, tests/manifests/bench_main.json: what the REFERENCE (`yumiscript.py run selfhost/bench_main.yus -- SAMPLE`) prints for the three samples of
tests/test_native_helpers.py::test_bench_main_reports_times: the sorted keys and bytes / status / tokens / ybc_bytes (the times are not recorded: the test checks their range)."""
import json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ["examples/native/v3/maps.yus", "examples/native/v3/annotations.yus", "selfhost/std/math.yus"]
rows = {}
for s in SAMPLES:
    r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "selfhost/bench_main.yus"), "--", str(ROOT / s)], capture_output=True, text=True, cwd=ROOT, timeout=900)
    got = json.loads(r.stdout)
    rows[s] = {"keys": sorted(got), **{k: got[k] for k in ("bytes", "status", "tokens", "ybc_bytes")}}
(ROOT / "tests/manifests/bench_main.json").write_text(json.dumps({"schema": 1, "samples": rows}, indent=1) + "\n")
print(rows)

"""Runs every example that ends by itself twice: normally, and with the runtime's sanitizer mode (YUMI_HEAP_CHECK=1) plus GC stress
(YUMI_GC_STRESS=97).  Outputs must be identical and the heap check must find nothing.

    python3 fuzzing/native/heapcheck_examples.py [--compiler PATH] [--helpers DIR] [--out DIR]
"""
import argparse
import subprocess, os, sys, pathlib, json, time
ROOT = pathlib.Path(__file__).resolve().parents[2]
ap = argparse.ArgumentParser()
ap.add_argument("--compiler", default=str(ROOT / "bootstrap/yumic-seed")); ap.add_argument("--helpers", default=""); ap.add_argument("--out", default=str(ROOT / "fuzz-out/heapcheck"))
args = ap.parse_args()
C, H = args.compiler, args.helpers
out = pathlib.Path(args.out); out.mkdir(parents=True, exist_ok=True)
res = {"built": 0, "ran": 0, "same": 0, "diff": [], "check_fail": [], "skipped_build": 0, "timeouts": 0, "not_run": []}
for src in sorted((ROOT / "examples").rglob("*.yus")):
    exe = out / (str(src.relative_to(ROOT)).replace("/", "_") + ".elf")
    b = subprocess.run([C, "build", str(src), "-o", str(exe), "--profile=v3"], capture_output=True, timeout=300)
    if b.returncode != 0:
        res["skipped_build"] += 1
        res["not_run"].append([str(src.relative_to(ROOT)), "does not build natively"])
        continue
    res["built"] += 1
    def run(extra):
        env = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": H, **extra}
        try:
            p = subprocess.run([str(exe)], capture_output=True, timeout=20, env=env, cwd=str(src.parent), stdin=subprocess.DEVNULL)
            return p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired:
            return "timeout", b"", b""
    a = run({})
    if a[0] == "timeout":
        res["timeouts"] += 1          # servers and interactive programs: not part of this campaign
        res["not_run"].append([str(src.relative_to(ROOT)), "runs longer than 20 s (server or interactive)"])
        continue
    res["ran"] += 1
    c = run({"YUMI_HEAP_CHECK": "1", "YUMI_GC_STRESS": "97"})
    if c[0] == 70 or b"YumiScript heap check" in c[2]:
        res["check_fail"].append([str(src.relative_to(ROOT)), c[2].decode(errors="replace")[-300:]])
    elif (c[0], c[1]) == (a[0], a[1]):
        res["same"] += 1
    else:
        res["diff"].append([str(src.relative_to(ROOT)), a[0], c[0]])
json.dump(res, open(out / "report.json", "w"), indent=1)
print(json.dumps({k: (v if not isinstance(v, list) else len(v)) for k, v in res.items()}))
sys.exit(1 if res["check_fail"] or res["diff"] else 0)

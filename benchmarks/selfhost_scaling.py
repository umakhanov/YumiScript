#!/usr/bin/env python3
"""(0.4.9: the bytecode envelope now fits 1 MB of this source, see reports/YBC_LIMITS_0.4.9.md; the compile column includes writing the
whole payload.) Compile time of the YumiScript-written lexer, parser and compiler against source size (1 KB .. 1 MB).

For every size it runs the stages 5 times on the independent Rust runtime, reports the median per stage, and (while the
program fits the bytecode format's limits) checks that the YumiScript compiler's .ybc equals the Python reference's, byte
for byte. Usage: python3 benchmarks/selfhost_scaling.py [--yumiscript PATH] [--out reports/SELFHOST_SCALING_0.4.9.md]"""
import argparse
import json
import platform
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZES = (1000, 10000, 50000, 100000, 250000, 500000, 1000000)


def snippet(i):
    return f'''fn calc_{i}(a, b) {{
    var total = 0
    let items = [a, b, {i}, "item_{i}"]
    for x in items {{
        if x != null {{ total = total + 1 }}
    }}
    return total * 2 + b
}}
'''


def make(size):
    text, i = "", 0
    while len(text) < size:
        text += snippet(i)
        i += 1
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yumiscript", default=str(ROOT / "native_runtime/target/release/yumiscript"))
    ap.add_argument("--out", default=str(ROOT / "reports/SELFHOST_SCALING_0.4.9.md"))
    ap.add_argument("--repeats", type=int, default=5)
    opts = ap.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for size in SIZES:
            path = Path(tmp) / f"p{size}.yus"
            path.write_text(make(size))
            runs = []
            for _ in range(opts.repeats):
                done = subprocess.run([opts.yumiscript, "run", "--max-steps", "4000000000", str(ROOT / "selfhost/bench_main.yus"), "--", str(path)],
                                      capture_output=True, text=True, timeout=1800)
                runs.append(json.loads(done.stdout))
            row = {"size": path.stat().st_size, "tokens": runs[0]["tokens"], "status": runs[0]["status"], "ybc_bytes": runs[0].get("ybc_bytes")}
            for stage in ("lex_s", "parse_s", "compile_s"):
                row[stage] = statistics.median(r[stage] for r in runs)
            row["spread_lex"] = (min(r["lex_s"] for r in runs), max(r["lex_s"] for r in runs))
            # correctness: the YumiScript compiler's bytecode against the Python reference's
            row["identical"] = None
            if runs[0]["status"] == "ok":
                mine = Path(tmp) / "mine.ybc"
                subprocess.run([opts.yumiscript, "run", "--max-steps", "4000000000", str(ROOT / "selfhost/compile_main.yus"), "--", str(path), str(mine), f"--name={path}"],
                               capture_output=True, text=True, timeout=1800, check=True)
                ref = Path(tmp) / "ref.ybc"
                subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "compile", str(path), "-o", str(ref)], capture_output=True, text=True, check=True, timeout=600)
                row["identical"] = mine.read_bytes() == ref.read_bytes()
            rows.append(row)
            print(row, flush=True)
    lines = [f"# Selfhost compile time against source size (0.4.9)", "",
             f"Environment: {platform.platform()}, {platform.processor() or platform.machine()}, Python {platform.python_version()}; {opts.repeats} runs per size, median shown.",
             "Runtime: independent Rust VM (`yumiscript run`). Source: generated functions (see `benchmarks/selfhost_scaling.py`).", "",
             "| Source bytes | Tokens | Lexer s | Parser s | Compiler s | Total s | .ybc bytes | .ybc equals Python | Note |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        note = "" if r["status"] == "ok" else r["status"]
        same = {True: "yes", False: "NO", None: "n/a (limit)"}[r["identical"]]
        total = r["lex_s"] + r["parse_s"] + r["compile_s"]
        lines.append(f"| {r['size']} | {r['tokens']} | {r['lex_s']:.3f} | {r['parse_s']:.3f} | {r['compile_s']:.3f} | {total:.3f} | {r.get('ybc_bytes', '')} | {same} | {note} |")
    Path(opts.out).write_text("\n".join(lines) + "\n")
    Path(opts.out).with_suffix(".json").write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()

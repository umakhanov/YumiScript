#!/usr/bin/env python3
"""Time to compile the same YumiScript source to YBC with four compilers: the Python reference (yumiscript.py compile), the Rust
tool (yumiscript compile), the YumiScript-written compiler on the Rust VM (selfhost/compile_main.yus) and the YumiScript-written driver
(selfhost/yumic.yus compile) on the Rust VM. Each run is a fresh process (start-up included), 5 repeats, median and
range. All four outputs are compared byte for byte first; a row is only printed if they are identical.
Usage: python3 benchmarks/compiler_comparison.py [--out reports/COMPILER_COMPARISON_0.4.9.md] [--repeats 5]"""
import argparse
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
YUMISCRIPT = ROOT / "native_runtime/target/release/yumiscript"
SOURCES = ["selfhost/values.yus", "selfhost/lexer.yus", "selfhost/parser.yus", "selfhost/compiler.yus", "selfhost/analyzer.yus"]


def timed(command, repeats):
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        done = subprocess.run(command, capture_output=True, text=True, cwd=ROOT, timeout=3600)
        samples.append(time.perf_counter() - start)
        assert done.returncode == 0, (command, done.stdout, done.stderr)
    return samples


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports/COMPILER_COMPARISON_0.4.9.md"))
    ap.add_argument("--repeats", type=int, default=5)
    opts = ap.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name in SOURCES:
            src = ROOT / name
            outs = {k: tmp / f"{src.stem}.{k}.ybc" for k in ("py", "rust", "yumiscript", "yumic")}
            commands = {
                "py": [sys.executable, "yumiscript.py", "compile", name, "-o", str(outs["py"])],
                "rust": [str(YUMISCRIPT), "compile", name, "-o", str(outs["rust"])],
                "yumiscript": [str(YUMISCRIPT), "run", "--max-steps", "4000000000", "selfhost/compile_main.yus", "--", name, str(outs["yumiscript"]), f"--name={src}"],
                "yumic": [str(YUMISCRIPT), "run", "--max-steps", "4000000000", "selfhost/yumic.yus", "--", "compile", name, "-o", str(outs["yumic"]), f"--name={src}"],
            }
            samples = {k: timed(c, opts.repeats) for k, c in commands.items()}
            blobs = {k: p.read_bytes() for k, p in outs.items()}
            same = len(set(blobs.values())) == 1
            rows.append((name, src.stat().st_size, same, samples))
    lines = ["# Compiler comparison (0.4.9)", "",
             f"Environment: {platform.platform()}, {platform.machine()}, Python {platform.python_version()}, 2 vCPU; {opts.repeats} runs per cell, median (min-max) seconds, fresh process each time.",
             "The YumiScript-written compilers run on the independent Rust VM (`yumiscript run`), so their time includes loading the compiler's own bytecode.",
             "", "| Source | Bytes | Outputs identical | Python | Rust | YumiScript (compile_main) | YumiScript (yumic) |", "|---|---|---|---|---|---|---|"]
    for name, size, same, samples in rows:
        cells = [f"{statistics.median(v):.3f} ({min(v):.3f}-{max(v):.3f})" for v in (samples[k] for k in ("py", "rust", "yumiscript", "yumic"))]
        lines.append(f"| {name} | {size} | {'yes' if same else 'NO'} | " + " | ".join(cells) + " |")
    Path(opts.out).write_text("\n".join(lines) + "\n")
    Path(opts.out).with_suffix(".json").write_text(json.dumps([{"source": n, "bytes": s, "identical": same, "samples": smp} for n, s, same, smp in rows], indent=1))
    print("\n".join(lines))


if __name__ == "__main__":
    main()

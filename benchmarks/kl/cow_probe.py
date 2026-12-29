#!/usr/bin/env python3
"""Container copying probe: how does the CPU time of small patterns grow with N on the native ELF, the Rust VM, the YumiScript VM and the reference?

    python3 benchmarks/kl/cow_probe.py --compiler PATH_TO_YUMIC [--sizes 2000,4000,8000] [--runs 3] [--engines native,rustvm,yumiscriptvm,python] [--json OUT]

Programs: benchmarks/kl/cow/*.yus (the placeholder @N@ is the size).  A pattern whose CPU time per element stays flat is linear; one that
doubles with every doubling of N copies a container on every iteration (quadratic).  For the native ELF the number of container copies of the
runtime (native_mem_stats()["collection_copies"]) is printed as well: it is exact, not a timing.  CPU time = user + system of the child
(wait4), median of --runs after one warm-up run; outputs of all engines must be equal.
"""
import argparse
import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def cpu_run(cmd, timeout):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return done, (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--compiler", required=True)
    ap.add_argument("--sizes", default="2000,4000,8000")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--engines", default="native,rustvm,yumiscriptvm,python")
    ap.add_argument("--programs", default="")
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--json")
    args = ap.parse_args()
    sizes = [int(x) for x in args.sizes.split(",")]
    engines = args.engines.split(",")
    programs = sorted(p for p in (ROOT / "benchmarks/kl/cow").glob("*.yus") if not args.programs or p.stem in args.programs.split(","))
    result = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        print("%-24s %-9s" % ("program", "engine") + "".join("%12s" % ("N=%d" % n) for n in sizes) + "   growth per doubling (last)")
        for program in programs:
            for engine in engines:
                cells = []
                outputs = []
                copies = []
                for n in sizes:
                    source = tmp / ("%s_%d.yus" % (program.stem, n))
                    text = program.read_text().replace("@N@", str(n))
                    source.write_text(text)
                    if engine == "native":
                        exe = tmp / ("%s_%d" % (program.stem, n))
                        subprocess.run([args.compiler, "build", str(source), "-o", str(exe), "--profile=v3"], check=True, capture_output=True)
                        cmd = [str(exe)]
                        counted = tmp / ("%s_%d_c.yus" % (program.stem, n))
                        counted.write_text(text + '\ntry { print("copies", native_mem_stats()["collection_copies"]) } catch e { }\n')
                        exe_c = tmp / ("%s_%d_c" % (program.stem, n))
                        subprocess.run([args.compiler, "build", str(counted), "-o", str(exe_c), "--profile=v3"], check=True, capture_output=True)
                        out_c = subprocess.run([str(exe_c)], capture_output=True, text=True, timeout=args.timeout).stdout.strip().splitlines()
                        copies.append(int(out_c[-1].split()[1]) if out_c and out_c[-1].startswith("copies") else None)
                    elif engine == "rustvm":
                        cmd = [str(ROOT / "native_runtime/target/release/yumiscript"), "run", str(source)]
                    elif engine == "yumiscriptvm":
                        ybc = tmp / ("%s_%d.ybc" % (program.stem, n))
                        subprocess.run([args.compiler, "compile", str(source), "-o", str(ybc)], check=True, capture_output=True)
                        cmd = [str(ROOT / "build/yumiscript-vm"), "--max-steps", "40000000000", str(ybc)]
                    elif engine == "python":
                        cmd = [sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)]
                    else:
                        sys.exit("unknown engine " + engine)
                    times = []
                    for i in range(args.runs + 1):
                        done, cpu = cpu_run(cmd, args.timeout)
                        if done.returncode != 0:
                            print("FAILED", program.stem, engine, n, done.stderr[:200])
                            times = None
                            break
                        if i > 0:
                            times.append(cpu)
                        out = done.stdout.strip()
                    if times is None:
                        cells.append(None)
                        outputs.append(None)
                    else:
                        cells.append(statistics.median(times))
                        outputs.append(out)
                growth = ""
                if len(cells) >= 2 and cells[-1] and cells[-2] and cells[-2] > 0.02:
                    growth = "x%.1f" % (cells[-1] / cells[-2])
                print("%-24s %-9s" % (program.stem, engine) + "".join("%12s" % ("-" if c is None else "%.3f" % c) for c in cells) + "   " + growth
                      + ("   copies: " + ", ".join(str(c) for c in copies) if engine == "native" else ""))
                result.setdefault(program.stem, {})[engine] = {"cpu_s": cells, "outputs": outputs, "copies": copies if engine == "native" else None}
            outs = {e: tuple(result[program.stem][e]["outputs"]) for e in engines}
            if len(set(outs.values())) > 1:
                print("  OUTPUTS DIFFER between engines for", program.stem, outs)
    if args.json:
        Path(args.json).write_text(json.dumps({"sizes": sizes, "runs": args.runs, "result": result}, indent=1))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Reproducible benchmark harness for the four YumiScript engines.

  python3 scripts/bench_run.py --runs 5 --size small --json /tmp/bench_small.json
  python3 scripts/bench_run.py --runs 5 --size large --engines rustvm,yumiscriptvm,native --note "dev server, idle"

Engines: native050 (the same ELF build by $YUMIC050, for before/after comparisons), python (`python3 yumiscript.py run`), rustvm (`native_runtime/target/release/yumiscript run`), yumiscriptvm (`build/yumiscript-vm X.ybc`, built
from selfhost/vm/yumiscript_vm.yus), native (ELF from `yumic build --profile=v3`).  Programs: benchmarks/kl/*.yus; the placeholder `@N@`
is replaced by the size of the chosen class (table SIZES), the same N for every engine of one table.

For every program and engine the harness runs RUNS timed executions in round-robin order (so slow drift of a shared machine hits all engines
alike) and records wall time, CPU time (user+sys of the child via wait4) and peak RSS (ru_maxrss of the child); it prints the median with
[min-max].  The output of every engine must equal the output of the first engine ("reference" column in the JSON); a mismatch marks the row
`WRONG` and its numbers must not be used.  The machine condition is recorded: nproc, load average before and after the whole run and at the
start of every timed execution, kernel, CPython, compiler sha256, git revision.  `--note` is copied verbatim; without it the harness writes
`noisy shared machine` (the condition of the sandbox).  Compile times of yumic (build, compile to .ybc) are measured and reported once per program.
Startup cost is included in every timing (processes are timed from fork to exit); the `empty` program measures it alone.
"""
import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "kl"
MAXSTEPS = "40000000000"

#            small (all engines)   large (rustvm, yumiscriptvm, native)
SIZES = {"fib": (24, 32), "loops": (600000, 30000000), "strings": (20000, 400000), "maps": (20000, 400000),
         "sort": (20000, 400000), "json_parse": (2000, 40000)}
PROGRAMS = list(SIZES) + ["empty"]


def compiler():
    env = os.environ.get("YUMIC")
    if env:
        return Path(env)
    return ROOT / "bootstrap" / "yumic-seed"


def vmhwm_kib(pid):
    try:
        with open("/proc/%d/status" % pid) as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


def run_timed(cmd, timeout=1800):
    """(wall, cpu, rss_kib or None, rc, stdout bytes).  Peak RSS is VmHWM of /proc/PID/status sampled every 2 ms until the child exits
    (ru_maxrss of wait4 would include the memory image of this Python process that fork() copies); None when the child ended before the first sample."""
    out = tempfile.TemporaryFile()
    t0 = time.perf_counter()
    pid = os.fork()
    if pid == 0:
        try:
            os.dup2(out.fileno(), 1)
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, 2)
            os.execv(cmd[0], cmd)
        finally:
            os._exit(127)
    peak = None
    while True:
        done, status, ru = os.wait4(pid, os.WNOHANG)
        if done:
            break
        h = vmhwm_kib(pid)
        if h is not None:
            peak = h
        time.sleep(0.002)
        if time.perf_counter() - t0 > timeout:
            os.kill(pid, 9)
    wall = time.perf_counter() - t0
    out.seek(0)
    data = out.read()
    out.close()
    return wall, ru.ru_utime + ru.ru_stime, peak, os.waitstatus_to_exitcode(status), data


def prepare(program, n, workdir, engines):
    """Write the source with N, compile what the engines need. Returns ({engine: cmd}, compile timing dict)."""
    if program == "empty":
        text = "print(1)\n"
    else:
        text = (BENCH / (program + ".yus")).read_text().replace("@N@", str(n))
    src = workdir / (program + ".yus")
    src.write_text(text)
    cmds, timing = {}, {}
    mc = str(compiler())
    if "python" in engines:
        cmds["python"] = [sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)]
    if "rustvm" in engines:
        cmds["rustvm"] = [str(ROOT / "native_runtime/target/release/yumiscript"), "run", "--max-steps", MAXSTEPS, str(src)]
    if "native" in engines:
        exe = workdir / program
        t = time.perf_counter()
        subprocess.run([mc, "build", str(src), "-o", str(exe), "--profile=v3"], check=True, capture_output=True)
        timing["yumic_build_s"] = round(time.perf_counter() - t, 3)
        cmds["native"] = [str(exe)]
    if "native050" in engines:      # the same program compiled by another compiler (YUMIC050, e.g. the 0.5.0 seed: `git show ade6239:bootstrap/yumic-seed`)
        exe = workdir / (program + "_050")
        t = time.perf_counter()
        subprocess.run([os.environ["YUMIC050"], "build", str(src), "-o", str(exe), "--profile=v3"], check=True, capture_output=True)
        timing["yumic050_build_s"] = round(time.perf_counter() - t, 3)
        cmds["native050"] = [str(exe)]
    if "yumiscriptvm" in engines:
        ybc = workdir / (program + ".ybc")
        t = time.perf_counter()
        subprocess.run([mc, "compile", str(src), "-o", str(ybc)], check=True, capture_output=True)
        timing["yumic_compile_s"] = round(time.perf_counter() - t, 3)
        cmds["yumiscriptvm"] = [str(ROOT / "build/yumiscript-vm"), "--max-steps", MAXSTEPS, str(ybc)]
    return cmds, timing


def machine():
    return {"nproc": os.cpu_count(), "loadavg": os.getloadavg(), "kernel": platform.platform(), "python": platform.python_version(),
            "time_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())}


def med(xs):
    return statistics.median(xs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--size", choices=["small", "large"], default="small")
    ap.add_argument("--engines", default=None)
    ap.add_argument("--programs", default=",".join(PROGRAMS))
    ap.add_argument("--json", default=None)
    ap.add_argument("--note", default="noisy shared machine")
    args = ap.parse_args()
    engines = (args.engines or ("python,rustvm,yumiscriptvm,native" if args.size == "small" else "rustvm,yumiscriptvm,native")).split(",")
    idx = 0 if args.size == "small" else 1
    result = {"size_class": args.size, "runs": args.runs, "note": args.note, "machine_before": machine(),
              "git": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
              "compiler_sha256_16": hashlib.sha256(compiler().read_bytes()).hexdigest()[:16], "rows": []}
    with tempfile.TemporaryDirectory(prefix="bench_") as d:
        workdir = Path(d)
        for program in args.programs.split(","):
            n = SIZES[program][idx] if program in SIZES else 0
            cmds, ctime = prepare(program, n, workdir, engines)
            samples = {e: [] for e in cmds}
            outputs = {}
            for run in range(args.runs + 1):             # run 0 is a warm-up and is dropped
                for e, cmd in cmds.items():
                    load = os.getloadavg()[0]
                    wall, cpu, rss, rc, out = run_timed(cmd)
                    outputs.setdefault(e, out)
                    if outputs[e] != out or rc != 0:
                        outputs[e] = b"RC%d:" % rc + out
                    if run > 0:
                        samples[e].append((wall, cpu, rss, load))
            ref = outputs[next(iter(cmds))]
            for e in cmds:
                s = samples[e]
                row = {"program": program, "n": n, "engine": e, "status": "ok" if outputs[e] == ref and not outputs[e].startswith(b"RC") else "WRONG",
                       "wall_median_s": med([x[0] for x in s]), "wall_min_s": min(x[0] for x in s), "wall_max_s": max(x[0] for x in s),
                       "cpu_median_s": med([x[1] for x in s]), "cpu_min_s": min(x[1] for x in s), "cpu_max_s": max(x[1] for x in s), "rss_median_mib": (med([x[2] for x in s if x[2] is not None]) / 1024) if any(x[2] is not None for x in s) else None,
                       "load_at_start_median": med([x[3] for x in s]), "output": outputs[e].decode("utf-8", "replace")[:80].strip()}
                row.update(ctime)
                result["rows"].append(row)
                print("%-11s %-9s n=%-9d wall %8.3f [%.3f-%.3f] cpu %8.3f [%.3f-%.3f] rss %s MiB  %s" % (
                    program, e, n, row["wall_median_s"], row["wall_min_s"], row["wall_max_s"], row["cpu_median_s"], row["cpu_min_s"], row["cpu_max_s"], ("%6.1f" % row["rss_median_mib"]) if row["rss_median_mib"] is not None else "   n/a",
                    row["status"]), flush=True)
    result["machine_after"] = machine()
    print("machine: nproc %s, load before %s, after %s; note: %s" % (result["machine_before"]["nproc"], result["machine_before"]["loadavg"],
                                                                      result["machine_after"]["loadavg"], args.note))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1))
    return 0 if all(r["status"] == "ok" for r in result["rows"]) else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Differential run of the tracked YumiScript corpus: x86-64 build run natively vs the same program compiled to WebAssembly (target wasm) and run under node.

    python3 platform/wasm_corpus.py [--report FILE] [--limit N] [--timeout SECONDS] [--list-only] [files...]

For every tracked *.yus file (except the runtime/standard-library sources and the target writers) it builds with `yumic build --profile=v3` and with the wasm compiler
(selfhost/native/targets/wasm/main_wasm.yus, built here by the same seed), runs both with a small environment, stdin from /dev/null, in an empty scratch directory and
compares exit status, standard output and standard error.  Classes: match, mismatch, host-limit (a mismatch whose wasm side stopped at a documented limit of the
host: -ENOSYS for files / processes / sockets, the engine's stack, the 1 GiB default heap limit; docs/PLATFORMS.md section 6.3), refused (both refuse with the same message),
refusal-differs, build-differs, timeout-both, slow-wasm (native finished, the wasm run hit the longer timeout), nondeterministic.
Compiler: YUMIC (default bootstrap/yumic-seed); node: YUMI_NODE, /opt/node22/bin/node or PATH.  Exit status 0 when there is no mismatch/build-differs/refusal-differs."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PREFIXES = ("selfhost/native/rt/", "selfhost/std/", "selfhost/native/targets/", "selfhost/vm/corpus/lib/")
HOST_LIMITS = (b"Function not implemented", b"maximum nesting or recursion depth exceeded", b"out of memory",
               b"cannot determine the working directory")   # getcwd is one of the calls the host answers with -ENOSYS


def node():
    for candidate in (os.environ.get("YUMI_NODE"), "/opt/node22/bin/node", shutil.which("node")):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def corpus():
    listing = subprocess.run(["git", "ls-files", "*.yus"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return [f for f in listing if not f.startswith(EXCLUDED_PREFIXES)]


def run(argv, timeout, cwd):
    started = time.time()
    try:
        done = subprocess.run(argv, capture_output=True, timeout=timeout, cwd=cwd, env={"PATH": "/nonexistent", "HOME": str(cwd)}, stdin=subprocess.DEVNULL)
        return {"rc": done.returncode, "out": done.stdout, "err": done.stderr, "time": time.time() - started}
    except subprocess.TimeoutExpired as exc:
        return {"rc": None, "out": exc.stdout or b"", "err": exc.stderr or b"", "time": time.time() - started}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--report")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--timeout", type=float, default=10)
    ap.add_argument("--list-only", action="store_true")
    args = ap.parse_args()
    files = args.files or corpus()
    if args.limit:
        files = files[:args.limit]
    if args.list_only:
        print("\n".join(files))
        return 0
    compiler = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
    nodejs = node()
    if not nodejs:
        print("node not found (set YUMI_NODE)", file=sys.stderr)
        return 3
    host = ROOT / "selfhost" / "native" / "targets" / "wasm" / "host" / "run_node.js"
    work = Path(tempfile.mkdtemp(prefix="yumiscript-wasm-corpus-"))
    wasmc = work / "yumic-wasm"
    built = subprocess.run([compiler, "build", str(ROOT / "selfhost/native/targets/wasm/main_wasm.yus"), "-o", str(wasmc), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if built.returncode != 0:
        print(built.stderr, file=sys.stderr)
        return 3
    rows = []
    for index, name in enumerate(files):
        src = ROOT / name
        x86, wasm = work / "x86", work / "prog.wasm"
        for p in (x86, wasm):
            p.unlink(missing_ok=True)
        bx = subprocess.run([compiler, "build", str(src), "-o", str(x86), "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=600)
        bw = subprocess.run([str(wasmc), "build", str(src), "-o", str(wasm)], capture_output=True, text=True, cwd=ROOT, timeout=600)
        row = {"file": name}
        if bx.returncode != 0 or bw.returncode != 0:
            if bx.returncode != 0 and bw.returncode != 0:
                row["class"] = "refused" if (bx.stderr or bx.stdout) == (bw.stderr or bw.stdout) else "refusal-differs"
                row["detail"] = (bx.stderr or bx.stdout).strip().splitlines()[:1]
            else:
                row["class"] = "build-differs"
                row["detail"] = ["x86 rc %d, wasm rc %d: %s" % (bx.returncode, bw.returncode, ((bx.stderr or bw.stderr or bw.stdout) or "").strip()[:200])]
        else:
            scratch = Path(tempfile.mkdtemp(dir=work, prefix="run"))
            cwd = lambda: Path(tempfile.mkdtemp(dir=scratch))
            r1 = run([str(x86)], args.timeout, cwd())
            if r1["rc"] is None:
                r2 = run([nodejs, str(host), str(wasm)], args.timeout * 3, cwd())
                row["class"] = "timeout-both" if r2["rc"] is None else "slow-native-only"
                row["detail"] = ["native timeout %.0fs" % args.timeout]
            else:
                r1b = run([str(x86)], args.timeout, cwd())
                r2 = run([nodejs, str(host), str(wasm)], max(args.timeout * 12, 120), cwd())
                row["native_time"], row["wasm_time"] = round(r1["time"], 2), round(r2["time"], 2)
                if (r1["rc"], r1["out"], r1["err"]) != (r1b["rc"], r1b["out"], r1b["err"]):
                    row["class"] = "nondeterministic"
                elif r2["rc"] is None:
                    row["class"] = "slow-wasm"
                elif (r1["rc"], r1["out"], r1["err"]) == (r2["rc"], r2["out"], r2["err"]):
                    row["class"] = "match"
                else:
                    row["class"] = "host-limit" if any(t in r2["err"] for t in HOST_LIMITS) or any(t in r2["out"] for t in HOST_LIMITS) else "mismatch"
                    row["detail"] = ["rc %s/%s, stdout %d/%d bytes, stderr %d/%d bytes" % (r1["rc"], r2["rc"], len(r1["out"]), len(r2["out"]), len(r1["err"]), len(r2["err"]))]
                    for label, a, b in (("stdout", r1["out"], r2["out"]), ("stderr", r1["err"], r2["err"])):
                        if a != b:
                            la, lb = a.decode("utf-8", "replace").splitlines(), b.decode("utf-8", "replace").splitlines()
                            for k in range(max(len(la), len(lb))):
                                if k >= len(la) or k >= len(lb) or la[k] != lb[k]:
                                    row["detail"].append("%s line %d: native %r | wasm %r" % (label, k + 1, (la[k] if k < len(la) else "<end>")[:100], (lb[k] if k < len(lb) else "<end>")[:100]))
                                    break
            shutil.rmtree(scratch, ignore_errors=True)
        rows.append(row)
        print("%4d/%d %-16s %s %s" % (index + 1, len(files), row["class"], name, "; ".join(row.get("detail", []))[:160]), flush=True)
    shutil.rmtree(work, ignore_errors=True)
    counts = {}
    for row in rows:
        counts[row["class"]] = counts.get(row["class"], 0) + 1
    lines = ["# WebAssembly corpus differential: %d files" % len(rows), "", ", ".join("%s %d" % kv for kv in sorted(counts.items())), ""]
    for row in rows:
        lines.append("%-16s %s %s" % (row["class"], row["file"], "; ".join(row.get("detail", []))))
    text = "\n".join(lines) + "\n"
    if args.report:
        Path(args.report).write_text(text)
    print("\n" + lines[2])
    return 1 if any(c in counts for c in ("mismatch", "build-differs", "refusal-differs")) else 0


if __name__ == "__main__":
    sys.exit(main())

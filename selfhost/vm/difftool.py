#!/usr/bin/env python3
"""Differential runner for the YumiScript VM written in YumiScript (selfhost/vm/yumiscript_vm.yus).

For every program: compile it with the Rust tool, run the .ybc on the Rust VM and on `yumiscript-vm`, compare stdout, exit status
and (normalised) stderr.  Usage:  difftool.py [--vm PATH] [--max-steps N] [--timeout S] FILE.yus...
"""
import os, subprocess, sys, tempfile, argparse, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RUST = os.environ.get("YUMI_NATIVE_VM", os.path.join(ROOT, "native_runtime", "target", "release", "yumiscript"))


def normalise_mine(err):
    # profile v3 cannot write raw stderr: an uncaught throw prefixes the report with "uncaught exception: "
    return err.replace("YumiScript error: uncaught exception: ", "YumiScript error: ", 1)


def run_one(vm, path, max_steps, timeout, workdir):
    ybc = os.path.join(workdir, "prog.ybc")
    comp = subprocess.run([RUST, "compile", path, "-o", ybc], capture_output=True, text=True)
    if comp.returncode != 0:
        return ("compile-error", comp.stderr.strip()[:200])
    ref = subprocess.run([RUST, "run", ybc, "--max-steps", str(max_steps)], capture_output=True, text=True, timeout=timeout, cwd=os.path.dirname(path), stdin=subprocess.DEVNULL)
    try:
        mine = subprocess.run([vm, "--max-steps", str(max_steps), ybc], capture_output=True, text=True, timeout=timeout, cwd=os.path.dirname(path), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return ("timeout", "")
    problems = []
    # (how long the tests of a program took is no answer of it)
    if re.sub(r"(?m)^(Ran \d+ tests? in )[0-9.]+s$", r"\1T", ref.stdout) != re.sub(r"(?m)^(Ran \d+ tests? in )[0-9.]+s$", r"\1T", mine.stdout):
        problems.append("stdout")
    if ref.returncode != mine.returncode:
        problems.append("status %d vs %d" % (ref.returncode, mine.returncode))
    me = normalise_mine(mine.stderr)
    if ref.returncode in (0,) and ref.stderr != mine.stderr:
        problems.append("stderr")
    elif ref.returncode == 1 and ref.stderr != me:
        problems.append("error text")
    elif ref.returncode == 3 and mine.returncode == 3:
        pass
    if problems:
        return ("FAIL", ", ".join(problems), ref, mine)
    return ("ok", "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vm", default=os.path.join(ROOT, "build", "yumiscript-vm"))
    ap.add_argument("--max-steps", type=int, default=1000000)
    ap.add_argument("--timeout", type=int, default=20)
    ap.add_argument("-v", action="store_true")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    counts = {}
    with tempfile.TemporaryDirectory() as td:
        for f in a.files:
            f = os.path.abspath(f)
            try:
                r = run_one(a.vm, f, a.max_steps, a.timeout, td)
            except subprocess.TimeoutExpired:
                r = ("timeout-ref", "")
            counts[r[0]] = counts.get(r[0], 0) + 1
            print("%-12s %s %s" % (r[0], os.path.relpath(f, ROOT), r[1]))
            if r[0] == "FAIL" and a.v:
                import difflib
                ref, mine = r[2], r[3]
                for name, x, y in (("stdout", ref.stdout, mine.stdout), ("stderr", ref.stderr, normalise_mine(mine.stderr))):
                    if x != y:
                        print("  --- %s diff (reference -, mine +):" % name)
                        for line in list(difflib.unified_diff(x.splitlines(), y.splitlines(), lineterm="", n=0))[2:12]:
                            print("  " + line[:300])
    print(counts)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Differential fuzzer: Python reference vs native ELF (profile v3).

  python3 scripts/fuzz_diff.py run --seeds 0:500 [--jobs 1] [--compiler seed|dev|PATH] [--ext] [--out DIR]
  python3 scripts/fuzz_diff.py one SEED [--ext]            # show one program and its verdict
  python3 scripts/fuzz_diff.py minimize SEED [--ext]       # shrink the program of one diverging seed
  python3 scripts/fuzz_diff.py replay FILE.yus            # run the comparison on a file

For every seed `tests/fuzz/mgen.py` writes a deterministic program; it is compiled (`yumic build --profile=v3`),
run with an empty environment, and compared with `python3 yumiscript.py run` on stdout, exit status and the first line of
stderr (the reference prefixes run-time errors with `FILE:LINE:COL: `, the binary has no source position: that prefix
is removed, nothing else is normalised).  The Rust VM is run as a third opinion on diverging cases only.

Verdict kinds: ok, stdout, status, stderr, native-crash (killed by a signal), native-timeout, ref-timeout,
compile-fail (compiler exit 1), compile-unsupported (exit 3: not a bug by itself, reported with the reason),
compile-crash (compiler killed or any other exit status), ref-error (the reference rejected the program: generator bug).

Compilers: `seed` = bootstrap/yumic-seed (default), `dev` = the development driver selfhost/native/native_main.yus run
by the Rust VM (current tree, ~2.5 s per compile; knows everything of the tree), or a path to a yumic-compatible ELF.
`seed` = bootstrap/yumic-seed of the checked-out tree (it knows process/net/time since 0.6.0 integration).
"""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests" / "fuzz"))
import mgen  # noqa: E402

POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")
EMPTY_ENV = {"PATH": "/nonexistent"}
OPTIONS = {"gc_stress": None, "no_opt": False}     # set by --gc-stress N / --no-opt (YUMI_GC_STRESS=N for the native run; --no-opt for the compiler)
RUST_VM = ROOT / "native_runtime" / "target" / "release" / "yumiscript"


def strip(text):
    return POSITION.sub("", text)


def first_line(text):
    return text.splitlines()[0] if text else ""


def compile_command(kind, src, out):
    if kind == "dev":
        return [str(RUST_VM), "run", "--max-steps", "4000000000", str(ROOT / "selfhost/native/native_main.yus"), "--",
                str(src), str(out), "--profile=v3"]
    exe = ROOT / "bootstrap/yumic-seed" if kind == "seed" else Path(kind)
    return [str(exe), "build", str(src), "-o", str(out), "--profile=v3"] + (["--no-opt"] if OPTIONS["no_opt"] else [])


def run_proc(cmd, timeout, env=None, cwd=None):
    """returns (returncode, stdout, stderr); returncode 'timeout' on timeout. Negative = killed by signal."""
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env, cwd=cwd)
    except subprocess.TimeoutExpired:
        return "timeout", b"", b""
    return p.returncode, p.stdout, p.stderr


def dec(b):
    return b.decode("utf-8", "replace")


def judge(source_text, compiler="seed", workdir=None, native_timeout=10, ref_timeout=60, compile_timeout=120, third=True):
    """Compare one program. Returns a dict with `kind` and details."""
    own = workdir is None
    work = Path(tempfile.mkdtemp(prefix="fz_", dir="/tmp")) if own else Path(workdir)
    try:
        src = work / "p.yus"
        src.write_text(source_text, encoding="utf-8")
        ref_rc, ref_out, ref_err = run_proc([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], ref_timeout, cwd=str(work))
        exe = work / "p.elf"
        c_rc, c_out, c_err = run_proc(compile_command(compiler, src, exe), compile_timeout)
        res = {"ref_rc": ref_rc, "compile_rc": c_rc}
        if ref_rc == "timeout":
            return dict(res, kind="ref-timeout")
        if c_rc == "timeout":
            return dict(res, kind="compile-crash", detail="compiler timeout")
        if c_rc == 3:
            return dict(res, kind="compile-unsupported", detail=first_line(dec(c_err + c_out)))
        if c_rc == 1 and "native: unsupported:" in dec(c_err + c_out):
            return dict(res, kind="compile-unsupported", detail=first_line(dec(c_err + c_out)))   # an honest refusal (exit 1 with "unsupported"), not a divergence
        if c_rc == 1:
            return dict(res, kind="compile-fail", detail=first_line(dec(c_err + c_out)))
        if c_rc != 0:
            return dict(res, kind="compile-crash", detail="exit %s %s" % (c_rc, first_line(dec(c_err + c_out))))
        if not exe.exists():
            return dict(res, kind="compile-crash", detail="exit 0 but no output")
        env = dict(EMPTY_ENV, YUMI_GC_STRESS=str(OPTIONS["gc_stress"])) if OPTIONS["gc_stress"] else EMPTY_ENV
        n_rc, n_out, n_err = run_proc([str(exe)], native_timeout * (4 if OPTIONS["gc_stress"] else 1), env=env, cwd="/")
        res.update(native_rc=n_rc)
        if n_rc == "timeout":
            return dict(res, kind="native-timeout")
        if isinstance(n_rc, int) and n_rc < 0:
            return dict(res, kind="native-crash", detail="signal %d" % -n_rc, native_stdout=dec(n_out)[-300:])
        # positions are compared: the reference names the program by its real path, the native build (default: paths relative to the main program) as p.yus
        here = str(work) + "/"
        r_out, r_errl = dec(ref_out).replace(here, ""), first_line(dec(ref_err)).replace(here, "")
        n_outs, n_errl = dec(n_out), first_line(dec(n_err))
        if ref_rc not in (0, 1):
            return dict(res, kind="ref-error", detail="ref exit %s" % ref_rc)
        if ref_rc == 1 and not dec(ref_err).startswith("YumiScript error"):
            return dict(res, kind="ref-error", detail=first_line(dec(ref_err)))
        kind = "ok"
        sig = None
        if r_out != n_outs:
            kind = "stdout"
            a, b = r_out.split("\n"), n_outs.split("\n")
            i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
            sig = (a[i] if i < len(a) else "<end>", b[i] if i < len(b) else "<end>")
        elif ref_rc != n_rc:
            kind = "status"
            sig = (str(ref_rc), str(n_rc))
        elif r_errl != n_errl:
            kind = "stderr"
            sig = (r_errl, n_errl)
        out = dict(res, kind=kind)
        if sig:
            out["sig"] = sig
            if third and RUST_VM.exists():
                t_rc, t_out, t_err = run_proc([str(RUST_VM), "run", str(src)], 60)
                out["rust_vm_agrees_with"] = ("reference" if strip(dec(t_out)) == strip(r_out) and t_rc == ref_rc else
                                              "native" if dec(t_out) == n_outs and t_rc == n_rc else "neither")
        return out
    finally:
        if own:
            shutil.rmtree(work, ignore_errors=True)


def cluster_key(v):
    """Group verdicts that are the same problem: kind plus the differing lines with quoted text and numbers removed."""
    norm = lambda t: re.sub(r"'[^']*'|\"[^\"]*\"|\d+", "#", t)
    return (v["kind"],) + tuple(norm(x) for x in v.get("sig", ())) + ((v["detail"],) if v.get("detail") and v["kind"] != "compile-unsupported" else ())


def same_divergence(a, b):
    return a["kind"] == b["kind"] and tuple(a.get("sig", ())) == tuple(b.get("sig", ())) and \
        a.get("detail") == b.get("detail")


# ---------------------------------------------------------------- minimiser
def balanced(text):
    depth = 0
    in_str = False
    esc = False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def minimize(prog, compiler, target, log=print, budget=120):
    """ddmin on top-level chunks, then single-line removal inside chunks. `target` is the original verdict."""
    chunks = list(prog.chunks)
    calls = [0]

    def holds(cs):
        if calls[0] >= budget:
            return False
        calls[0] += 1
        v = judge(prog.header + "\n".join(cs) + "\n", compiler, third=False)
        return same_divergence(v, target)

    n = 2
    while len(chunks) >= 2 and calls[0] < budget:
        size = max(1, len(chunks) // n)
        parts = [chunks[i:i + size] for i in range(0, len(chunks), size)]
        reduced = False
        for i in range(len(parts)):
            rest = [c for j, p in enumerate(parts) if j != i for c in p]
            if rest and holds(rest):
                chunks, n, reduced = rest, max(n - 1, 2), True
                break
        if not reduced:
            if size == 1:
                break
            n = min(len(chunks), n * 2)
    # one chunk at a time
    i = 0
    while i < len(chunks) and len(chunks) > 1 and calls[0] < budget:
        rest = chunks[:i] + chunks[i + 1:]
        if holds(rest):
            chunks = rest
        else:
            i += 1
    # lines inside chunks
    changed = True
    while changed and calls[0] < budget:
        changed = False
        for ci in range(len(chunks)):
            lines = chunks[ci].split("\n")
            for li in range(len(lines) - 1, -1, -1):
                if len(lines) < 2 or calls[0] >= budget:
                    break
                cand = lines[:li] + lines[li + 1:]
                text = "\n".join(cand)
                if not balanced(text):
                    continue
                if holds(chunks[:ci] + [text] + chunks[ci + 1:]):
                    lines, changed = cand, True
                    chunks[ci] = text
    log("minimiser: %d judge calls, %d chunks left" % (calls[0], len(chunks)))
    # drop header lines that are not needed
    header = prog.header
    for line in header.strip().split("\n"):
        cand = header.replace(line + "\n", "", 1)
        if calls[0] < budget:
            calls[0] += 1
            if same_divergence(judge(cand + "\n".join(chunks) + "\n", compiler, third=False), target):
                header = cand
    return header + "\n".join(chunks) + "\n"


# ---------------------------------------------------------------- campaign
def case(seed, compiler, ext, quiet=True, oop=False):
    prog = mgen.generate(seed, ext, quiet, oop)
    v = judge(prog.text(), compiler)
    v["seed"] = seed
    return v


def parse_range(s):
    a, _, b = s.partition(":")
    return range(int(a), int(b))


def cmd_run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    seeds = parse_range(args.seeds)
    t0 = time.time()
    results = []
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        futs = {pool.submit(case, s, args.compiler, args.ext, not args.noisy, args.oop): s for s in seeds}
        for n, f in enumerate(concurrent.futures.as_completed(futs), 1):
            v = f.result()
            results.append(v)
            if v["kind"] != "ok":
                print("seed %d: %s %s" % (v["seed"], v["kind"], json.dumps({k: v[k] for k in ("sig", "detail", "rust_vm_agrees_with") if k in v}, ensure_ascii=False)), flush=True)
            if n % 100 == 0:
                print("... %d/%d cases, %.0fs, load %s" % (n, len(seeds), time.time() - t0, os.getloadavg()[0]), flush=True)
    results.sort(key=lambda v: v["seed"])
    counts = {}
    for v in results:
        counts[v["kind"]] = counts.get(v["kind"], 0) + 1
    clusters = {}
    for v in results:
        if v["kind"] != "ok":
            clusters.setdefault(json.dumps(cluster_key(v), ensure_ascii=False), []).append(v["seed"])
    exe = compile_command(args.compiler, "x", "y")[0]
    sha = __import__("hashlib").sha256(Path(exe).read_bytes()).hexdigest()[:16] if Path(exe).exists() and args.compiler != "dev" else "n/a"
    summary = {"seeds": args.seeds, "ext": args.ext, "compiler": args.compiler, "compiler_sha256_16": sha, "counts": counts, "seconds": round(time.time() - t0),
               "clusters": clusters, "bad": [v for v in results if v["kind"] != "ok"]}
    (out / ("campaign_%s.json" % args.seeds.replace(":", "_"))).write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps(counts))
    return 0 if all(k in ("ok", "compile-unsupported") for k in counts) else 1


def cmd_one(args):
    prog = mgen.generate(args.seed, args.ext, not args.noisy, args.oop)
    print(prog.text())
    print(json.dumps(judge(prog.text(), args.compiler), ensure_ascii=False, indent=1))


def cmd_minimize(args):
    prog = mgen.generate(args.seed, args.ext, not args.noisy, args.oop)
    v = judge(prog.text(), args.compiler)
    if v["kind"] in ("ok",):
        print("seed does not diverge")
        return 0
    print("original verdict:", json.dumps(v, ensure_ascii=False))
    text = minimize(prog, args.compiler, v)
    print(text)
    print(json.dumps(judge(text, args.compiler), ensure_ascii=False, indent=1))


def cmd_replay(args):
    print(json.dumps(judge(Path(args.file).read_text(encoding="utf-8"), args.compiler), ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("run", cmd_run), ("one", cmd_one), ("minimize", cmd_minimize), ("replay", cmd_replay)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        p.add_argument("--compiler", default="seed")
        p.add_argument("--ext", action="store_true")
        p.add_argument("--oop", action="store_true", help="scenarios with classes, structs, interfaces, enums/match, closures, default params (mgen_oop.py)")
        p.add_argument("--gc-stress", type=int, default=None, help="run the native binary with YUMI_GC_STRESS=N")
        p.add_argument("--no-opt", action="store_true", help="compile with --no-opt")
        p.add_argument("--noisy", action="store_true", help="also generate the constructs of already filed findings")
        if name == "run":
            p.add_argument("--seeds", default="0:100")
            p.add_argument("--jobs", type=int, default=1)
            p.add_argument("--out", default="/tmp/kl_fuzz")
        elif name == "replay":
            p.add_argument("file")
        else:
            p.add_argument("seed", type=int)
    args = ap.parse_args()
    OPTIONS["gc_stress"], OPTIONS["no_opt"] = args.gc_stress, args.no_opt
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())

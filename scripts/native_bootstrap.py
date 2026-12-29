#!/usr/bin/env python3
"""Native bootstrap of the YumiScript compiler (stages 0-5), measured, with a report.

    python3 scripts/native_bootstrap.py [--out reports/NATIVE_BOOTSTRAP_0.5.0.md] [--quick] [--keep DIR]

Stage 0  the Rust VM (`yumiscript`) runs selfhost/yumic.yus and builds yumic as a native ELF (s0). This is the only step that uses a
         Rust-written runtime; everything after it does not.
Stage 1  s0 (a static ELF, no VM, no Python) compiles selfhost/yumic.yus again -> s1.
Stage 2  s1 compiles user programs (examples/); every ELF runs and prints what the reference run (`yumiscript run`) prints.
Stage 3  s1 compiles its own sources: all 16 compiler files + the drivers (`build`) and the bytecode (`compile`, byte-identical to the VM-hosted yumic).
Stage 4  s2 = s1 compiled by s1; s3 = s2 compiled by s2; native_main.yus too. s1 == s2 == s3 byte for byte, and s0 without the store of the runtime (docs/FAST_BUILD_RU.md), or the report says where not.
Stage 5  behaviour of s3 against the VM-hosted yumic: diagnostics and exit codes of `check`, the ELF bytes of `build` (profiles v1/v2/v3, --no-opt),
         error exits; the cost of self-compilation (wall, CPU, peak RSS; 5 repeats median).
Isolation: the compiler runs in a chroot that holds only the compiler binary and the .yus sources (no python, no rustc, no libc, no
         shell), with an empty environment; strace lists every system call kind (no execve besides the binary itself, no fork, no socket);
         `ldd` and the ELF's strings show no dynamic dependency. A step that cannot be measured is reported as such, never assumed.
The ELF of s0 embeds YumiScript code only: the v3 runtime is written in YumiScript (selfhost/native/rt/*.yus, embedded by rtbundle.yus)."""
import argparse
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
YUMISCRIPT = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
HELPER_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <sys/resource.h>
int main(int argc, char **argv) {
    pid_t pid = fork();
    if (pid == 0) { int dn = open("/dev/null", O_WRONLY); dup2(dn, 1); dup2(dn, 2); execvp(argv[2], argv + 2); _exit(127); }
    int st; struct rusage ru; wait4(pid, &st, 0, &ru);
    FILE *f = fopen(argv[1], "w");
    fprintf(f, "%d %ld %ld %ld\n", WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st),
            (long)ru.ru_utime.tv_sec * 1000000 + ru.ru_utime.tv_usec, (long)ru.ru_stime.tv_sec * 1000000 + ru.ru_stime.tv_usec, ru.ru_maxrss);
    fclose(f); return 0; }
"""

CHROOT = shutil.which("chroot") or "/usr/sbin/chroot"
STRACE = shutil.which("strace")
GCC = shutil.which("gcc")
LINES = []
FAIL = []


def say(text=""):
    LINES.append(text)
    print(text, flush=True)


def run(cmd, cwd=None, timeout=900, env=None):
    done = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, timeout=timeout, env=env if env is not None else {})
    return done.returncode, done.stdout, done.stderr


def check(name, ok, detail=""):
    say(f"- {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))
    if not ok:
        FAIL.append(name)
    return ok


def same(a, b):
    return Path(a).read_bytes() == Path(b).read_bytes()


def sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def strip_positions(data):
    """The reference interpreter prefixes caught runtime errors with `file:line:col: `; native code has no source positions at run time."""
    return re.sub(rb"(?m)^[^\s:]*\.yus:\d+:\d+: ", b"", data)


# measured programs that keep the reference busy for minutes: compared with less to do, the same program otherwise
SHORTER = {"bench_loop100m.yus": ("100000000", "100000"), "bench_fib32.yus": ("fib(32)", "fib(16)")}


def with_less_to_do(name, work):
    """the program to compare: the file itself, or a copy of it with the smaller number"""
    if Path(name).name not in SHORTER:
        return ROOT / name
    long, short = SHORTER[Path(name).name]
    text = (ROOT / name).read_text(encoding="utf-8")
    assert text.count(long) == 1, name
    copy = work / Path(name).name
    copy.write_text(text.replace(long, short), encoding="utf-8")
    return copy


def corpus(quick):
    names = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "examples").glob("*.yus"))
    names += sorted(str(p.relative_to(ROOT)) for p in (ROOT / "examples" / "native").glob("*.yus"))
    names += sorted(str(p.relative_to(ROOT)) for p in (ROOT / "examples" / "native" / "v3").glob("*.yus"))
    return names[: (12 if quick else len(names))]


def measure(cmd, helper, repeats):
    walls, cpus, rss = [], [], []
    stats = Path(str(helper) + ".stats")
    for _ in range(repeats):
        start = time.perf_counter()
        subprocess.run([str(helper), str(stats)] + [str(c) for c in cmd], env={}, check=False)
        walls.append(time.perf_counter() - start)
        code, user, system, peak = (int(x) for x in stats.read_text().split())
        cpus.append((user + system) / 1e6)
        rss.append(peak)
    return statistics.median(walls), (min(walls), max(walls)), statistics.median(cpus), statistics.median(rss)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports" / "NATIVE_BOOTSTRAP_0.5.0.md"))
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--keep", default=None)
    args = ap.parse_args()
    work = Path(args.keep) if args.keep else Path(tempfile.mkdtemp(prefix="yumiscript-boot-"))
    work.mkdir(parents=True, exist_ok=True)
    rt = ROOT / "selfhost" / "native" / "rt"
    say("# Native bootstrap of the YumiScript compiler (stages 0-5)")
    say()
    say(f"Generated by `python3 scripts/native_bootstrap.py` on {time.strftime('%Y-%m-%d %H:%M')}; every line below is a measurement of this run.")
    say()
    code, out, err = run([sys.executable, ROOT / "scripts" / "gen_rt_bundle.py", "--check"], env=os.environ)
    check("embedded runtime bundle (rtbundle.yus) matches rt/*.yus", code == 0, out.decode().strip())

    # reference: yumic as a Rust-VM bundle (a different implementation of the same language)
    reference = work / "yumic-vm"
    code, out, err = run([YUMISCRIPT, "build", ROOT / "selfhost" / "yumic.yus", "-o", reference], env=os.environ)
    check("reference: yumic.yus as a Rust-VM program", code == 0, err.decode()[:200])

    say()
    say("## Stage 0 - the Rust VM builds the first native compiler")
    s0 = work / "s0"
    t = time.perf_counter()
    code, out, err = run([reference, "build", ROOT / "selfhost" / "yumic.yus", "-o", s0, "--profile=v3", "--reproducible"])
    check("s0 = yumic built by the VM-hosted yumic", code == 0 and s0.exists(), f"{time.perf_counter() - t:.1f} s, {s0.stat().st_size} bytes")
    if FAIL:
        return finish(args, work)

    say()
    say("## Stage 1 - s0 (no VM, no Python) compiles the compiler")
    s1 = work / "s1"
    t = time.perf_counter()
    code, out, err = run([s0, "build", ROOT / "selfhost" / "yumic.yus", "-o", s1, "--profile=v3", "--reproducible"])
    check("s1 = yumic built by s0", code == 0 and s1.exists(), f"{time.perf_counter() - t:.2f} s")
    # (the VM-hosted compiler has no code of its own runtime to give away, docs/FAST_BUILD_RU.md: without it both are the same; with it s0 makes a compiler that carries it)
    plain = work / "s1_plain"
    run([s0, "build", ROOT / "selfhost" / "yumic.yus", "-o", plain, "--profile=v3", "--reproducible", "--store-for=none"])
    check("s1 without its store is byte-identical to s0 (the VM-hosted build)", plain.exists() and same(s0, plain), f"sha256 {sha(s0)[:16]}")

    say()
    say("## Stage 2 - s1 compiles user programs; the ELF files behave like the reference")
    programs = corpus(args.quick)
    built = ok = unsupported = skipped = 0
    bad = []
    for name in programs:
        elf = work / "p.elf"
        elf.unlink(missing_ok=True)
        source = with_less_to_do(name, work)
        code, out, err = run([s1, "build", source, "-o", elf, "--profile=v3"])
        if code == 1:
            ref_code, ref_out, _ = run([reference, "build", ROOT / name, "-o", work / "ref.elf", "--profile=v3"])
            unsupported += 1
            if ref_code != 1 or ref_out.replace(b"/home/claude", b"") != out.replace(b"/home/claude", b"") and ref_out.split(b":", 2)[-1] != out.split(b":", 2)[-1]:
                bad.append(f"{name}: diagnostics differ")
            continue
        built += 1
        if "native_only" in name:
            skipped += 1  # programs that only a native binary can run (the interpreters stop at their recursion limits)
            continue
        want = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], cwd=ROOT, capture_output=True, env=dict(os.environ), timeout=600)
        have = subprocess.run([str(elf)], cwd=ROOT, capture_output=True, env={}, timeout=300)
        if (have.returncode, strip_positions(have.stdout)) != (want.returncode, strip_positions(want.stdout)):
            bad.append(f"{name}: output/exit differs")
        else:
            ok += 1
    check(f"{len(programs)} programs: {ok} compile and print what the Python reference prints, {skipped} are native-only (no reference can run them), {unsupported} are outside profile v3 (same diagnostics as the VM-hosted compiler)", not bad and ok + skipped == built, "; ".join(bad[:5]))

    say()
    say("## Stage 3 - s1 compiles its own sources")
    own = sorted((ROOT / "selfhost").glob("*.yus")) + sorted((ROOT / "selfhost" / "native").glob("*.yus"))
    own = [p for p in own if p.name != "rtbundle.yus"]
    failed = []
    for p in own:
        code, out, err = run([s1, "build", p, "-o", work / "own.elf", "--profile=v3"])
        if code != 0 or not (work / "own.elf").exists():
            failed.append(p.name)
    check(f"native build of all {len(own)} sources (the compiler, the analyzer, yumic, the native backend, its drivers and the six development entry points)", not failed,
          "not built: " + ", ".join(failed))
    mismatched = []
    for p in own[: (4 if args.quick else len(own))]:
        run([s1, "compile", p, "-o", work / "n.ybc", f"--name={p.relative_to(ROOT)}"])
        run([reference, "compile", p, "-o", work / "r.ybc", f"--name={p.relative_to(ROOT)}"])
        if not (work / "n.ybc").exists() or not same(work / "n.ybc", work / "r.ybc"):
            mismatched.append(p.name)
    check(f"bytecode (`compile`) of {len(own[: (4 if args.quick else len(own))])} sources identical to the VM-hosted yumic", not mismatched, ", ".join(mismatched))

    say()
    say("## Stage 4 - the rebuilt compiler rebuilds itself (fixed point)")
    s2, s3 = work / "s2", work / "s3"
    run([s1, "build", ROOT / "selfhost" / "yumic.yus", "-o", s2, "--profile=v3", "--reproducible"])
    run([s2, "build", ROOT / "selfhost" / "yumic.yus", "-o", s3, "--profile=v3", "--reproducible"])
    check("s2 = s1 compiled by s1, s3 = s2 compiled by s2; s1 == s2 == s3", s2.exists() and s3.exists() and same(s1, s2) and same(s2, s3), f"sha256 {sha(s3)[:16]}")
    run([s3, "build", ROOT / "selfhost" / "yumic.yus", "-o", plain, "--profile=v3", "--reproducible", "--store-for=none"])
    check("s3 makes the compiler without a store that the VM-hosted one made: s0", same(s0, plain))
    nm = [work / f"nm{i}" for i in range(3)]
    run([s0, "build", ROOT / "selfhost" / "native" / "native_main.yus", "-o", nm[0], "--profile=v3", "--reproducible"])
    run([s1, "build", ROOT / "selfhost" / "native" / "native_main.yus", "-o", nm[1], "--profile=v3", "--reproducible"])
    # native_main takes SOURCE OUTPUT: use it as the compiler once more
    run([nm[1], ROOT / "selfhost" / "native" / "native_main.yus", nm[2], "--profile=v3", "--reproducible"])
    check("native_main.yus: built by s0, by s1, and by itself - all identical", all(p.exists() for p in nm) and same(nm[0], nm[1]) and same(nm[1], nm[2]))

    say()
    say("## Stage 5 - behaviour of the self-built compiler against the VM-hosted one")
    sources = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "selfhost").glob("*.yus")) + sorted(str(p.relative_to(ROOT)) for p in (ROOT / "selfhost" / "native").glob("*.yus"))
    sources += corpus(args.quick)[: 20 if args.quick else 80]
    bad = []
    for name in sources:
        a = subprocess.run([str(s3), "check", "--lint", name], cwd=ROOT, capture_output=True, env={})
        b = subprocess.run([str(reference), "check", "--lint", name], cwd=ROOT, capture_output=True, env={})
        if (a.returncode, a.stdout) != (b.returncode, b.stdout):
            bad.append(name)
    check(f"`check --lint` on {len(sources)} files: identical diagnostics and exit codes", not bad, ", ".join(bad[:5]))
    options = [["--profile=v3"], ["--profile=v3", "--no-opt"], ["--profile=v2"], ["--profile=v1"]]
    bad, n = [], 0
    for name in corpus(args.quick)[: 12 if args.quick else 40]:
        for opts in options:
            n += 1
            for tool, target in ((s3, work / "a.elf"), (reference, work / "b.elf")):
                target.unlink(missing_ok=True)
            a = run([s3, "build", ROOT / name, "-o", work / "a.elf"] + opts, cwd=ROOT)
            b = run([reference, "build", ROOT / name, "-o", work / "b.elf"] + opts, cwd=ROOT)
            if a[0] != b[0] or (a[0] == 0 and not same(work / "a.elf", work / "b.elf")):
                bad.append(f"{name} {' '.join(opts)} exit {a[0]}/{b[0]}")
    check(f"`build` of {n} program/profile pairs: same exit status, ELF bytes identical", not bad, "; ".join(bad[:3]))
    # the runtime that a compiler carries as code against the runtime compiled again, for every target (docs/FAST_BUILD_RU.md; all programs of the tree: scripts/dev/same_bytes.py)
    bad, n = [], 0
    for target in ("x86_64-linux", "aarch64-linux", "x86_64-windows", "aarch64-macos"):
        carrier = s3
        if target != "x86_64-linux":
            carrier = work / ("carrier_" + target)
            run([s3, "build", ROOT / "selfhost" / "yumic.yus", "-o", carrier, "--profile=v3", "--store-for=" + target])
        for name in ["selfhost/yumic.yus", "selfhost/cli/yumiscript.yus"] + corpus(args.quick):
            n += 1
            made = []
            for out, extra in ((work / "a.elf", []), (work / "b.elf", ["--no-store"])):
                out.unlink(missing_ok=True)
                code, said, _ = run([carrier, "build", ROOT / name, "-o", out, "--profile=v3", "--target=" + target] + extra, cwd=ROOT)
                made.append((code, said, out.read_bytes() if out.exists() else b""))
            if made[0] != made[1]:
                bad.append(f"{name} for {target}")
    check(f"{n} builds for four targets with the runtime as code and with the runtime compiled again: identical", not bad, "; ".join(bad[:3]))
    bad = []
    for opts, expect in ((["build", "/nonexistent.yus"], 3), (["build", str(ROOT / "examples" / "hello.yus"), "--profile=v9"], 2), (["frobnicate"], 2), ([], 2)):
        a = run([s3] + opts, cwd=ROOT)[0]
        b = run([reference] + opts, cwd=ROOT)[0]
        if not (a == b == expect):
            bad.append(f"{opts}: {a}/{b}, expected {expect}")
    check("usage and file errors: exit codes 3, 2, 2, 2 as in the reference", not bad, "; ".join(bad))

    say()
    say("### What the compiler needs at run time")
    iso = work / "chroot"
    (iso / "src" / "native").mkdir(parents=True, exist_ok=True)
    for p in (ROOT / "selfhost").glob("*.yus"):
        shutil.copy(p, iso / "src" / p.name)
    for p in (ROOT / "selfhost" / "native").glob("*.yus"):
        shutil.copy(p, iso / "src" / "native" / p.name)
    (iso / "src" / "std").mkdir(parents=True, exist_ok=True)
    for p in (ROOT / "selfhost" / "std").glob("*.yus"):  # ir3.yus imports _num.yus (the exact text of numbers)
        shutil.copy(p, iso / "src" / "std" / p.name)
    for p in (ROOT / "selfhost" / "native" / "targets").glob("*/*.yus"):  # driver.yus imports the target code generators (aarch64)
        (iso / "src" / "native" / "targets" / p.parent.name).mkdir(parents=True, exist_ok=True)
        shutil.copy(p, iso / "src" / "native" / "targets" / p.parent.name / p.name)
    (iso / "tmp").mkdir(exist_ok=True)
    shutil.copy(s3, iso / "yumic")
    code, out, err = run([CHROOT, iso, "/yumic", "build", "/src/yumic.yus", "-o", "/tmp/again", "--profile=v3", "--reproducible"])
    check("in a chroot holding only the compiler binary and the .yus sources (no rt/ directory, no libc, no shell, empty environment) it rebuilds itself identically",
          code == 0 and same(iso / "tmp" / "again", s3), err.decode()[:200])
    listing = sorted(str(p.relative_to(iso)) for p in iso.rglob("*") if p.is_file() and "/src/" not in "/" + str(p.relative_to(iso)))
    say(f"- files in the chroot besides sources: {', '.join(listing)}")
    dyn = subprocess.run([shutil.which("ldd") or "ldd", str(s3)], capture_output=True, text=True)
    check("ldd: the compiler is not a dynamic executable", "not a dynamic executable" in (dyn.stdout + dyn.stderr))
    data = s3.read_bytes()
    hits = [w for w in (b"rustc", b"cargo", b"python3", b"libpython", b"PYTHONPATH", b"site-packages", b"libc.so", b"GLIBC") if w in data]
    check("the ELF contains no trace of Rust/Cargo/Python/libc", not hits, ", ".join(x.decode() for x in hits))
    if STRACE:
        trace = work / "strace.txt"
        subprocess.run([STRACE, "-f", "-o", str(trace), CHROOT, str(iso), "/yumic", "build", "/src/yumic.yus", "-o", "/tmp/traced", "--profile=v3", "--reproducible"], env={}, capture_output=True)
        lines = trace.read_text().splitlines()
        kinds = {}
        for line in lines:
            m = re.match(r"\d+\s+(\w+)\(", line)
            if m:
                kinds[m.group(1)] = kinds.get(m.group(1), 0) + 1
        execs = [l for l in lines if " execve(" in l and "chroot" not in l.split("execve(")[1][:20]]
        yumic_exec = [l for l in lines if 'execve("/yumic"' in l]
        bad_kinds = sorted(k for k in kinds if k in ("fork", "vfork", "clone", "clone3", "socket", "connect", "ptrace", "execveat"))
        check("strace of the whole self-build: the only program started is the compiler itself; no fork, clone, socket", len(yumic_exec) == 1 and not bad_kinds and len(execs) <= 1,
              ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])[:8]))
    else:
        say("- strace is not installed: system calls NOT checked")

    say()
    say("### Cost of one self-compilation (s3 compiling yumic.yus)")
    helper = work / "helper"
    (work / "helper.c").write_text(HELPER_C)
    if GCC and subprocess.run([GCC, "-O2", "-o", str(helper), str(work / "helper.c")]).returncode == 0:
        w, spread, cpu, rss = measure([s3, "build", ROOT / "selfhost" / "yumic.yus", "-o", work / "m.elf", "--profile=v3", "--reproducible"], helper, 3 if args.quick else 5)
        vw, vs, vcpu, vrss = measure([reference, "build", ROOT / "selfhost" / "yumic.yus", "-o", work / "m2.elf", "--profile=v3", "--reproducible"], helper, 3 if args.quick else 5)
        say("| compiler | wall median [min-max] | CPU | peak RSS | size |")
        say("|---|---|---|---|---|")
        say(f"| native s3 (YumiScript code only) | {w:.2f} s [{spread[0]:.2f}-{spread[1]:.2f}] | {cpu:.2f} s | {rss / 1024:.1f} MiB | {s3.stat().st_size // 1024} KiB |")
        say(f"| the same compiler on the Rust VM | {vw:.2f} s [{vs[0]:.2f}-{vs[1]:.2f}] | {vcpu:.2f} s | {vrss / 1024:.1f} MiB | {reference.stat().st_size // 1024} KiB (VM + bytecode) |")
    else:
        say("- gcc is not available for the rusage helper: cost NOT measured")
    return finish(args, work)


def finish(args, work):
    say()
    say(f"Result: {'ALL CHECKS PASSED' if not FAIL else 'FAILED: ' + ', '.join(FAIL)}.")
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    Path(args.out).write_text("\n".join(LINES) + "\n", encoding="utf-8")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())

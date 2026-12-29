#!/usr/bin/env python3
"""Cross-language benchmark for YumiScript 0.5.0: 13 scenarios plus cold start and compile, 11 rows (YumiScript native v1/v2/v3/v3 --no-opt,
YumiScript Rust VM, Python, Node.js, Go, Rust, C, C++), written to a Markdown report (and a JSON file with every raw sample next to it).

    python3 benchmarks/cross_language_050.py [--repeats 5] [--out reports/CROSS_LANGUAGE_0.5.0.md]
                                             [--only fib32,loop,...,cold,compile] [--quick] [--mcb PATH] [--timeout 600]

What is measured (every run is a fresh process; rows are interleaved within a repeat so that slow drifts of the host hit all rows alike;
there is no warm-up run, the first run is part of the sample):
  * wall time (perf_counter around the whole process, including a tiny helper's fork/exec), CPU time (user+sys) and peak RSS of the
    child only, read from wait4's rusage by a tiny C helper (so this script's own memory is not counted);
  * compile time (median of the same number of repeats, `-` for interpreters), binary size (ELF / executable) or source size;
  * the printed result of every program is compared with the output of the Python program (the reference, run once, not timed);
    a mismatch or a non-zero exit is reported as MISMATCH / ERROR and NO number is shown for that cell.
Rows: YumiScript native vN = programs compiled by the native compiler WRITTEN IN YUMISCRIPT (selfhost/yumic.yus built once with the Rust VM into a
native executable, then `mcb build FILE --profile=vN [--no-opt] --runtime-dir=selfhost/native/rt`); profiles v1/v2 reject programs outside their subset
(the compiler's message is quoted as N/A). YumiScript Rust VM = `native_runtime/target/release/yumiscript run --max-steps 4000000000 FILE`.
A "YumiScript VM written in YumiScript" does not exist (the VM is Rust); the Python-hosted `yumiscript.py run` is far too slow for these sizes and is not timed.
Allocation counts / peak heap of the v3 rows come from a SEPARATE variant of each program that calls the v3-only builtin `native_mem_stats()` after
the work (never in a timed run). Cold start = the same rows running an empty program. The `compile` pseudo-scenario times the YumiScript-written compiler
(native and on the Rust VM) compiling selfhost/native/native_main.yus; other languages only report the compile time of the fib32 program.
Sources: benchmarks/cross050/<scenario>.{yus,py,js,go,rs,c,cpp}. This script does not claim superiority of any language."""
import argparse
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "benchmarks" / "cross050"
VM = ROOT / "native_runtime/target/release/yumiscript"
RT = ROOT / "selfhost/native/rt"
YUMIC = ROOT / "selfhost/yumic.yus"
NATIVE_MAIN = ROOT / "selfhost/native/native_main.yus"
NODE = os.environ.get("YUMI_BENCH_NODE") or shutil.which("node") or "/opt/node22/bin/node"
GO = os.environ.get("YUMI_BENCH_GO") or shutil.which("go") or "/usr/local/go/bin/go"
ENV_EMPTY = {"PATH": "/nonexistent", "LANG": "C.UTF-8"}  # a native YumiScript binary needs no environment at all

SCENARIOS = [
    ("fib32", "fibonacci(32) by recursion"),
    ("loop", "numeric loop: 20,000,000 iterations of `s += i % 7`"),
    ("gcd", "gcd (Euclid, `%`): 4,000,000 calls (a, b in 1..2000)"),
    ("sieve", "sieve of Eratosthenes, n = 3000 (result 430)"),
    ("float", "float: 2,000,000 iterations of `x = x*1.0000001 + 0.5/(i+1)`, `acc += x*0.000001`"),
    ("bigint", "bigint: 1000! computed 20 times; digit count, digit sum, first 5 and last 5 digits"),
    ("dicts", "dicts: 200,000 inserts of str(i) keys, then 200,000 lookups, sum"),
    ("strings", "strings: build a 200,000-char string by single-char appends, two replace-all passes, polynomial checksum; 5 rounds"),
    ("unicode", "unicode: classify letters / digits in a Russian + CJK + emoji text, 20,000 repetitions (980,000 characters)"),
    ("sorting", "sorting: 200,000 pseudo-random ints (LCG mod 2^31), library sort, checksum"),
    ("json", "json: build a 1 MB document (30,000 objects) and parse it 3 times, summing one field"),
    ("collections", "collections: 1,000,000 appends, indexed sum, 500,000 pops (growable list)"),
    ("files", "files: write a 5.09 MB text file (100,000 lines), read it back, split into lines, compare"),
]
PSEUDO = ["cold", "compile"]
FIB_SRC = "fib32"
KNOWN = {"fib32": "2178309", "loop": "59999997", "sieve": "430"}  # independent sanity check of the Python reference

NA = {
    ("json", "rs"): "Rust's std has no JSON parser and no external crates are used",
    ("json", "c"): "libc has no JSON parser; a hand-written one would benchmark that parser, not the language",
    ("json", "cpp"): "the C++ standard library has no JSON parser; a hand-written one would benchmark that parser, not the language",
    ("unicode", "c"): "libc has no locale-independent Unicode character classes (iswalpha follows the locale); a hand-written range table would not be the same program",
    ("unicode", "cpp"): "the C++ standard library has no locale-independent Unicode character classes (iswalpha follows the locale); a hand-written range table would not be the same program",
}
# Programs where a language has no library facility and the program contains a hand-written replacement (listed in the report).
HAND = {
    ("bigint", "rs"): "hand-written base-10^9 limb vector (no bigint in std)",
    ("bigint", "c"): "hand-written base-10^9 limb array (no bigint in libc)",
    ("bigint", "cpp"): "hand-written base-10^9 limb vector (no bigint in std)",
    ("dicts", "c"): "hand-written open-addressing hash table (FNV-1a)",
    ("strings", "c"): "hand-written append buffer and replace-all",
    ("strings", "cpp"): "hand-written replace-all (std::string::find loop)",
    ("sorting", "js"): "LCG multiplication split in two parts (doubles are exact only to 2^53)",
    ("unicode", "rs"): "char::is_alphabetic / is_numeric (identical to the other languages' classes on this text)",
}
LANGS = [  # (key, label)
    ("mn1", "YumiScript native v1"),
    ("mn2", "YumiScript native v2"),
    ("mn3", "YumiScript native v3"),
    ("mn3n", "YumiScript native v3 --no-opt"),
    ("vm", "YumiScript Rust VM"),
    ("py", "Python 3.13"),
    ("js", "Node.js"),
    ("go", "Go"),
    ("rs", "Rust (rustc -O)"),
    ("c", "C (gcc -O2)"),
    ("cpp", "C++ (g++ -O2)"),
]
EXT = {"py": "py", "js": "js", "go": "go", "rs": "rs", "c": "c", "cpp": "cpp"}
EMPTY = {
    "yus": "",
    "py": "",
    "js": "",
    "go": "package main\n\nfunc main() {}\n",
    "rs": "fn main() {}\n",
    "c": "int main(void) { return 0; }\n",
    "cpp": "int main() { return 0; }\n",
}

HELPER_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <sys/resource.h>
int main(int argc, char **argv) {
    /* usage: helper STATS_FILE TIMEOUT_SECONDS STDERR_FILE CMD ARGS...
       Runs CMD (stdin /dev/null, stderr to STDERR_FILE), then writes exit code, user/sys microseconds and peak RSS (kB) of CMD only.
       A tiny parent keeps the child's peak RSS honest: a child also inherits the high-water mark of the process that forked it.
       alarm() in the child survives exec: a run that exceeds the timeout dies of SIGALRM (reported as exit 142). */
    pid_t pid = fork();
    if (pid == 0) {
        int dn = open("/dev/null", O_RDONLY); dup2(dn, 0);
        int er = open(argv[3], O_WRONLY | O_CREAT | O_TRUNC, 0644); dup2(er, 2);
        alarm((unsigned)atoi(argv[2]));
        execvp(argv[4], argv + 4);
        _exit(127);
    }
    int st; struct rusage ru;
    wait4(pid, &st, 0, &ru);
    FILE *f = fopen(argv[1], "w");
    fprintf(f, "%d %ld %ld %ld\n", WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st),
            (long)ru.ru_utime.tv_sec * 1000000 + ru.ru_utime.tv_usec, (long)ru.ru_stime.tv_sec * 1000000 + ru.ru_stime.tv_usec, ru.ru_maxrss);
    fclose(f);
    return 0;
}
"""


class Ctx:
    helper = ""
    mcb = ""
    tmp = Path()
    timeout = 600


def run_helper(cmd, env=None):
    """One fresh process. Returns dict(code, out, err, wall, cpu, rss)."""
    stats = Ctx.helper + ".stats"
    errf = Ctx.helper + ".err"
    start = time.perf_counter()
    done = subprocess.run([Ctx.helper, stats, str(Ctx.timeout), errf, *[str(c) for c in cmd]], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          env=env if env is not None else os.environ)
    wall = time.perf_counter() - start
    code, user, system, maxrss = (int(x) for x in Path(stats).read_text().split())
    return {"code": code, "out": done.stdout.decode(errors="replace").strip(), "err": Path(errf).read_text(errors="replace").strip(),
            "wall": wall, "cpu": (user + system) / 1e6, "rss": maxrss}


def first_line(text):
    for line in text.splitlines():
        if line.strip():
            line = line.strip()
            # the compiler prefixes its message with the (absolute) source path: keep only `native: ...`
            return "native:" + line.split(": native:", 1)[1] if ": native:" in line else line
    return ""


class Row:
    def __init__(self, key, label):
        self.key, self.label = key, label
        self.cmd = None
        self.env = None
        self.na = None          # reason string when the cell cannot run
        self.size = None        # (kind, bytes)
        self.compile = []       # seconds, one per repeat
        self.walls, self.cpus, self.rss = [], [], []
        self.error = None       # "ERROR: ..." or "MISMATCH: ..."
        self.tokens = []
        self.token_fn = None
        self.mem = None
        self.note = ""

    def ok(self):
        return self.na is None and self.error is None and bool(self.walls)


def build_command(key, src, out):
    if key == "go":
        return [GO, "build", "-o", out, src]
    if key == "rs":
        return ["rustc", "-O", "-o", out, src]
    if key == "c":
        return ["gcc", "-O2", "-o", out, src]
    if key == "cpp":
        return ["g++", "-O2", "-o", out, src]
    raise ValueError(key)


def yumiscript_compile_cmd(src, out, profile, no_opt):
    return [Ctx.mcb, "build", str(src), "-o", str(out), f"--profile={profile}", *(["--no-opt"] if no_opt else []), f"--runtime-dir={RT}"]


def time_compiles(row, cmd, repeats):
    """Compile `repeats` times; returns None when all succeeded, else the failing result."""
    for _ in range(repeats):
        r = run_helper(cmd)
        if r["code"] != 0:
            return r
        row.compile.append(r["wall"])
    return None


def prepare_row(key, label, scenario, src_yus, repeats, tmp, tag):
    """Compile (if needed) and return a Row with `cmd`, `size`, `compile` filled or `na` / `error` set."""
    row = Row(key, label)
    empty = scenario == "empty"
    if key in ("mn1", "mn2", "mn3", "mn3n"):
        profile = {"mn1": "v1", "mn2": "v2", "mn3": "v3", "mn3n": "v3"}[key]
        out = tmp / f"{tag}_{key}"
        failed = time_compiles(row, yumiscript_compile_cmd(src_yus, out, profile, key == "mn3n"), repeats)
        if failed:
            row.compile = []
            msg = first_line(failed["err"]) or first_line(failed["out"]) or f"compiler exit {failed['code']}"
            if failed["code"] == 1:
                row.na = f"profile {profile} cannot compile this program: {msg}"
            else:
                row.error = f"ERROR: compiler failed (exit {failed['code']}): {msg}"
            return row
        row.cmd, row.env = [str(out)], ENV_EMPTY
        row.size = ("bin", out.stat().st_size)
    elif key == "vm":
        row.cmd = [str(VM), "run", "--max-steps", "4000000000", str(src_yus)]
        row.size = ("src", src_yus.stat().st_size)
    elif key == "py":
        src = tmp / "empty.py" if empty else SRC / f"{scenario}.py"
        row.cmd = [sys.executable, "-I", str(src)]  # -I: the script directory is not on sys.path (json.py, collections.py would shadow std modules)
        row.size = ("src", src.stat().st_size)
    elif key == "js":
        src = tmp / "empty.js" if empty else SRC / f"{scenario}.js"
        row.cmd = [NODE, str(src)]
        row.size = ("src", src.stat().st_size)
    else:
        if not empty and (scenario, key) in NA:
            row.na = NA[(scenario, key)]
            return row
        src = tmp / f"empty.{EXT[key]}" if empty else SRC / f"{scenario}.{EXT[key]}"
        if not src.exists():
            row.error = f"ERROR: missing source {src}"
            return row
        out = tmp / f"{tag}_{key}"
        failed = time_compiles(row, build_command(key, str(src), str(out)), repeats)
        if failed:
            row.compile = []
            row.error = f"ERROR: compile failed: {first_line(failed['err'])}"
            return row
        row.cmd = [str(out)]
        row.size = ("bin", out.stat().st_size)
    return row


def measure_rows(rows, repeats, expect):
    """Interleaved: repeat 1 of every row, then repeat 2, ... A wrong result removes the row's numbers and ends its repeats."""
    live = [r for r in rows if r.cmd and r.error is None and r.na is None]
    for _ in range(repeats):
        for row in live:
            if row.error:
                continue
            res = run_helper(row.cmd, row.env)
            if res["code"] != 0:
                reason = "timed out" if res["code"] == 142 else f"exit status {res['code']}"
                row.error = f"ERROR: {reason}: {(first_line(res['err']) or first_line(res['out']))[:120]}"
                continue
            if row.token_fn is not None:
                row.tokens.append(row.token_fn())
                if len(set(row.tokens)) != 1:
                    row.error = "MISMATCH: output differs between runs of the same command"
                    continue
            elif expect is not None and res["out"] != expect:
                row.error = f"MISMATCH: got {res['out'][:80]!r}, expected {expect[:80]!r}"
                continue
            row.walls.append(res["wall"])
            row.cpus.append(res["cpu"])
            row.rss.append(res["rss"])
    for row in rows:
        if row.error:
            row.walls, row.cpus, row.rss = [], [], []


def mem_variant(scenario, src_yus, tmp, expect):
    """Compile the program with `native_mem_stats()` appended (v3, optimized and --no-opt), run once, parse the MEMSTATS line."""
    text = src_yus.read_text()
    text += ("\nlet _native_ms = native_mem_stats()\n"
             "print(\"MEMSTATS\", _native_ms[\"alloc_count\"], _native_ms[\"allocated_bytes\"], _native_ms[\"peak_live_bytes\"], "
             "_native_ms[\"peak_heap_bytes\"], _native_ms[\"gc_cycles\"])\n")
    variant = tmp / f"{scenario}_mem.yus"
    variant.write_text(text)
    out = {}
    for key, no_opt in (("mn3", False), ("mn3n", True)):
        exe = tmp / f"{scenario}_mem_{key}"
        c = run_helper(yumiscript_compile_cmd(variant, exe, "v3", no_opt))
        if c["code"] != 0:
            out[key] = f"compile failed: {first_line(c['err'])}"
            continue
        r = run_helper([str(exe)], ENV_EMPTY)
        lines = r["out"].splitlines()
        if r["code"] != 0 or not lines or not lines[-1].startswith("MEMSTATS "):
            out[key] = f"run failed (exit {r['code']}): {first_line(r['err'])}"
            continue
        if "\n".join(lines[:-1]).strip() != expect:
            out[key] = "MISMATCH: result of the stats variant differs"
            continue
        vals = [int(x) for x in lines[-1].split()[1:]]
        out[key] = dict(zip(("alloc_count", "allocated_bytes", "peak_live_bytes", "peak_heap_bytes", "gc_cycles"), vals))
    return out


def ref_output(scenario):
    done = subprocess.run([sys.executable, "-I", str(SRC / f"{scenario}.py")], capture_output=True, text=True, timeout=Ctx.timeout, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise SystemExit(f"reference Python program {scenario}.py failed: {done.stderr[:300]}")
    out = done.stdout.strip()
    if scenario in KNOWN and out != KNOWN[scenario]:
        raise SystemExit(f"reference output of {scenario} is {out!r}, known answer is {KNOWN[scenario]!r}")
    return out


def med(xs):
    return statistics.median(xs)


def fmt_cells(row):
    """wall, cpu, rss, size, compile, check"""
    if row.na is not None:
        return ["N/A", "", "", "", "", f"N/A: {row.na}"]
    size = f"{row.size[1]:,} B ({'binary' if row.size[0] == 'bin' else 'source'})" if row.size else ""
    comp = f"{med(row.compile):.3f}" if row.compile else "-"
    if row.error:
        return ["", "", "", size, comp, row.error]
    wall = f"{med(row.walls):.3f} [{min(row.walls):.3f}-{max(row.walls):.3f}] (n={len(row.walls)})"
    return [wall, f"{med(row.cpus):.3f}", f"{med(row.rss):,.0f}", size, comp, "OK" + (f" ({row.note})" if row.note else "")]


HEADER = ("| Row | wall s median [min-max] | CPU s (user+sys) median | peak RSS KiB median | size | compile s median | result check |\n"
          "|---|---|---|---|---|---|---|")


def table(rows):
    lines = [HEADER]
    for r in rows:
        lines.append("| " + " | ".join([r.label, *fmt_cells(r)]) + " |")
    return lines


def tool_versions():
    def run(cmd):
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            return (done.stdout or done.stderr).strip().splitlines()[0]
        except Exception as exc:  # a missing tool is reported, not fatal
            return f"unavailable ({exc})"
    return {
        "Python": platform.python_version(), "Node.js": run([NODE, "--version"]), "Go": run([GO, "version"]), "rustc": run(["rustc", "--version"]),
        "gcc": run(["gcc", "--version"]), "g++": run(["g++", "--version"]), "YumiScript Rust VM": run([str(VM), "--version"]),
        "yumic (written in YumiScript)": run([Ctx.mcb, "version"]),
    }


def cpu_model():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor()


def row_json(r):
    return {"label": r.label, "na": r.na, "error": r.error, "wall": r.walls, "cpu": r.cpus, "rss_kib": r.rss, "size": r.size, "compile": r.compile, "note": r.note}


def scenario_section(name, title, repeats, tmp, results, est):
    src_yus = SRC / f"{name}.yus"
    expect = ref_output(name)
    rows = [prepare_row(key, label, name, src_yus, repeats, tmp, name) for key, label in LANGS]
    hand_notes = []
    for row in rows:
        if (name, row.key) in HAND:
            hand_notes.append(f"- {row.label}: {HAND[(name, row.key)]}")
    measure_rows(rows, repeats, expect)
    mem = mem_variant(name, src_yus, tmp, expect)
    est["run"] += sum(sum(r.walls) for r in rows)
    est["compile"] += sum(sum(r.compile) for r in rows)
    results[name] = {"expect": expect, "rows": {r.key: row_json(r) for r in rows}, "mem": mem}
    lines = [f"## {name}", "", title, "", f"Reference output (Python 3.13; every cell must print exactly this): `{expect}`", ""]
    lines += table(rows)
    lines.append("")
    if hand_notes:
        lines += ["Hand-written replacements where the language has no library facility:", ""] + hand_notes + [""]
    lines += ["YumiScript v3 allocation counters (separate untimed run of the same program plus a trailing `native_mem_stats()` call):", "",
              "| Row | alloc_count | allocated_bytes | peak_live_bytes | peak_heap_bytes (mapped) | gc_cycles |", "|---|---|---|---|---|---|"]
    for key, label in (("mn3", "YumiScript native v3"), ("mn3n", "YumiScript native v3 --no-opt")):
        m = mem.get(key)
        if isinstance(m, dict):
            lines.append(f"| {label} | {m['alloc_count']:,} | {m['allocated_bytes']:,} | {m['peak_live_bytes']:,} | {m['peak_heap_bytes']:,} | {m['gc_cycles']:,} |")
        else:
            lines.append(f"| {label} | {m} | | | | |")
    lines.append("")
    return lines


def cold_section(repeats, tmp, results, est):
    for ext, text in EMPTY.items():
        (tmp / f"empty.{ext}").write_text(text)
    rows = [prepare_row(key, label, "empty", tmp / "empty.yus", repeats, tmp, "empty") for key, label in LANGS]
    measure_rows(rows, repeats, "")
    est["run"] += sum(sum(r.walls) for r in rows)
    est["compile"] += sum(sum(r.compile) for r in rows)
    results["cold"] = {"rows": {r.key: row_json(r) for r in rows}}
    return ["## cold start", "",
            "An empty program per row (an empty .yus file; `func main() {}`; `fn main() {}`; `int main(void) { return 0; }`; empty .py / .js), same measurement as above; expected output: nothing.", ""] \
        + table(rows) + [""]


def compile_section(repeats, tmp, results, est):
    """The YumiScript-written compiler compiling selfhost/native/native_main.yus (profile v3), natively and on the Rust VM; others: the fib32 program."""
    rows = []
    outs = {}
    for key, label in LANGS:
        row = Row(key, label)
        out = tmp / f"nm_{key}"
        outs[key] = out
        if key in ("mn1", "mn2"):
            profile = "v1" if key == "mn1" else "v2"
            probe = run_helper(yumiscript_compile_cmd(NATIVE_MAIN, out, profile, False))
            row.na = f"profile {profile} cannot compile selfhost/native/native_main.yus: {first_line(probe['err']) or first_line(probe['out'])}"
        elif key in ("mn3", "mn3n"):
            row.cmd = yumiscript_compile_cmd(NATIVE_MAIN, out, "v3", key == "mn3n")
            row.token_fn = (lambda p=out: hashlib.sha256(p.read_bytes()).hexdigest())
            row.note = "native compiler binary built from yumic.yus" + ("; compile run with --no-opt" if key == "mn3n" else "")
        elif key == "vm":
            row.cmd = [str(VM), "run", "--max-steps", "4000000000", str(YUMIC), "--", "build", str(NATIVE_MAIN), "-o", str(out), "--profile=v3", f"--runtime-dir={RT}"]
            row.token_fn = (lambda p=out: hashlib.sha256(p.read_bytes()).hexdigest())
            row.note = "yumic.yus interpreted by the Rust VM"
        elif key in ("py", "js"):
            row.na = "no ahead-of-time compile step (the interpreter compiles in-process at start-up; see cold start)"
        elif (FIB_SRC, key) in NA:
            row.na = NA[(FIB_SRC, key)]
        else:
            row.cmd = build_command(key, str(SRC / f"{FIB_SRC}.{EXT[key]}"), str(out))
            row.note = "different input: compiling the fib32 program"
        rows.append(row)
    measure_rows(rows, repeats, None)
    for row in rows:
        if row.ok() and outs[row.key].exists():
            row.size = ("bin", outs[row.key].stat().st_size)
    by = {r.key: r for r in rows}
    if by["mn3"].ok() and by["vm"].ok():
        if by["mn3"].tokens[-1] != by["vm"].tokens[-1]:
            for k in ("mn3", "vm"):
                by[k].error = "MISMATCH: native-hosted and VM-hosted compiler outputs differ"
                by[k].walls, by[k].cpus, by[k].rss = [], [], []
        else:
            by["mn3"].note += "; output byte-identical to the VM-hosted compile, and identical in all repeats"
            by["vm"].note += "; output byte-identical to the native-hosted compile, and identical in all repeats"
    est["run"] += sum(sum(r.walls) for r in rows)
    results["compile"] = {"rows": {r.key: row_json(r) for r in rows}}
    lines = ["## compile", "",
             "Time to compile `selfhost/native/native_main.yus` (the native backend's own driver, `--profile=v3`) with the compiler written in YumiScript: "
             "the compiler as a native executable (`mcb build`), with and without `--no-opt`, and `yumic.yus` interpreted by the Rust VM. "
             "The Python-hosted compiler is not timed. For Go / Rust / C / C++ the row is the compile time of the small fib32 program (a different and much smaller input: "
             "not the same amount of work). 'wall' is the whole compile command; 'output size' is the size of the produced executable.", "",
             "| Row | wall s median [min-max] | CPU s (user+sys) median | peak RSS KiB median | output size | result check |", "|---|---|---|---|---|---|"]
    for r in rows:
        c = fmt_cells(r)
        lines.append("| " + " | ".join([r.label, c[0], c[1], c[2], c[3], c[5]]) + " |")
    lines.append("")
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--out", default=None, help="Markdown report (default reports/CROSS_LANGUAGE_0.5.0.md; with --quick /tmp/cross050_quick.md)")
    ap.add_argument("--only", default="", help="comma-separated scenario names (" + ",".join(n for n, _ in SCENARIOS) + ") plus cold, compile")
    ap.add_argument("--quick", action="store_true", help="1 repeat (correctness check; the numbers are not a measurement)")
    ap.add_argument("--mcb", default="", help="path of an already built YumiScript-written compiler (default: build it into a temporary directory)")
    ap.add_argument("--timeout", type=int, default=600, help="seconds per single run before it is killed and reported as ERROR")
    opts = ap.parse_args()
    repeats = 1 if opts.quick else opts.repeats
    if repeats < 1:
        raise SystemExit("--repeats must be at least 1")
    out_path = Path(opts.out) if opts.out else (Path("/tmp/cross050_quick.md") if opts.quick else ROOT / "reports/CROSS_LANGUAGE_0.5.0.md")
    names = [n for n, _ in SCENARIOS] + PSEUDO
    chosen = [s for s in opts.only.split(",") if s] or names
    unknown = [s for s in chosen if s not in names]
    if unknown:
        raise SystemExit(f"unknown scenario(s): {', '.join(unknown)}; known: {', '.join(names)}")
    if not VM.exists():
        raise SystemExit(f"missing Rust VM {VM} (build native_runtime first)")
    Ctx.timeout = opts.timeout
    start_wall = time.time()
    load_before = os.getloadavg()
    with tempfile.TemporaryDirectory(prefix="cross050_") as tmp_name:
        tmp = Path(tmp_name)
        (tmp / "helper.c").write_text(HELPER_C)
        subprocess.run(["gcc", "-O2", "-o", str(tmp / "helper"), str(tmp / "helper.c")], check=True)
        Ctx.helper = str(tmp / "helper")
        Ctx.tmp = tmp
        if opts.mcb:
            Ctx.mcb = opts.mcb
            mcb_note = f"an already built compiler executable was given with --mcb (`{opts.mcb}`; build time not measured)"
        else:
            Ctx.mcb = str(tmp / "mcb")
            t0 = time.perf_counter()
            done = subprocess.run([str(VM), "run", str(YUMIC), "--max-steps", "4000000000", "--", "build", str(YUMIC), "-o", Ctx.mcb, "--profile=v3", f"--runtime-dir={RT}"],
                                  capture_output=True, text=True, cwd=ROOT, stdin=subprocess.DEVNULL)
            if done.returncode != 0:
                raise SystemExit(f"could not build the YumiScript-written compiler: {done.stdout[-300:]} {done.stderr[-300:]}")
            mcb_note = (f"`selfhost/yumic.yus` was built once with the Rust VM into a native v3 executable ({Path(Ctx.mcb).stat().st_size:,} B) "
                        f"in {time.perf_counter() - t0:.2f} s (a single run)")
        results, est = {}, {"run": 0.0, "compile": 0.0}
        body = []
        titles = dict(SCENARIOS)
        for name in chosen:
            t0 = time.time()
            print(f"[{time.strftime('%H:%M:%S')}] {name} ...", file=sys.stderr, flush=True)
            if name == "cold":
                body += cold_section(repeats, tmp, results, est)
            elif name == "compile":
                body += compile_section(repeats, tmp, results, est)
            else:
                body += scenario_section(name, titles[name], repeats, tmp, results, est)
            print(f"[{time.strftime('%H:%M:%S')}] {name} done in {time.time() - t0:.1f} s", file=sys.stderr, flush=True)
        versions = tool_versions()
        try:
            os.unlink("/tmp/cross050_files.dat")
        except OSError:
            pass
    total_s = time.time() - start_wall
    load_after = os.getloadavg()
    header = [
        "# Cross-language benchmark, YumiScript 0.5.0" + (" (QUICK: 1 repeat, a correctness check, not a measurement)" if opts.quick else ""), "",
        "## Method", "",
        f"- Host: {platform.platform()}, {platform.machine()}, {cpu_model()}, {os.cpu_count()} vCPU (virtualized). Load average (1/5/15 min) at start "
        f"{load_before[0]:.2f}/{load_before[1]:.2f}/{load_before[2]:.2f}, at end {load_after[0]:.2f}/{load_after[1]:.2f}/{load_after[2]:.2f}: other work on the machine, if any, is not controlled.",
        f"- Date: {time.strftime('%Y-%m-%d %H:%M %Z')}. Tools: " + "; ".join(f"{k} {v}" for k, v in versions.items()) + ".",
        f"- {repeats} run(s) per cell, every run a fresh process, rows interleaved within a repeat, no warm-up run. wall = whole process (perf_counter), CPU = user+sys of the child, "
        "peak RSS = ru_maxrss of the child from wait4 (never compared with PSS). Cells show median [min-max] and the number of runs (n).",
        "- Correctness: every program prints one line; every cell must equal the output of the Python program (run once, untimed; fib32, loop and sieve are also checked against known answers). "
        "A mismatch, a non-zero exit or a timeout is reported as MISMATCH / ERROR with no number.",
        "- Optimization flags: C `gcc -O2`, C++ `g++ -O2`, Rust `rustc -O`, Go `go build` (default, warm build cache), Node.js default JIT, Python default (no JIT flags). "
        "YumiScript native: `--profile=vN` with the optimizer, and `--profile=v3 --no-opt` for the not optimized variant. `-O2` compilers may fold constant loops; no attempt was made to prevent it.",
        f"- YumiScript native binaries are produced by the compiler written in YumiScript: {mcb_note}. The compile column is `mcb build FILE -o OUT --profile=vN [--no-opt] --runtime-dir=selfhost/native/rt` "
        "(median of the repeats) and for Go / Rust / C / C++ the median compile command; Python / Node.js / the Rust VM have no compile step (`-`).",
        "- YumiScript rows: v1 (ints and bools only) and v2 (adds strings and lists of int/bool/str) reject programs outside their subset; such a cell is N/A with the compiler's own message. "
        "YumiScript Rust VM = `native_runtime/target/release/yumiscript run --max-steps 4000000000 FILE`. A \"YumiScript VM written in YumiScript\" does not exist (the VM is the Rust one), "
        "so there is no such row; the Python-hosted `yumiscript.py run` is too slow for these sizes and is not timed.",
        "- The same YumiScript source runs on native v3 and on the Rust VM. YumiScript integers in v3 are 63-bit with promotion to big integers; v1 / v2 trap on overflow (no scenario overflows). "
        "The sorting scenario uses each language's library sort (YumiScript: `std.collections.sorted`, a bottom-up merge sort written in YumiScript inside the v3 runtime; Python `sorted`; Node `Array.sort` with a comparator; "
        "Go `slices.Sort`; Rust `sort`; C `qsort`; C++ `std::sort`), not an identical hand-written algorithm. Hash maps, string builders and growable lists are likewise each language's own.",
        "- Allocation counters (`alloc_count`, `peak_heap_bytes` ...) are v3-only (`native_mem_stats()`); they come from a separate variant that appends one call to `native_mem_stats()` and prints it after the result, "
        "run once outside the timed repeats; `peak_heap_bytes` is the peak of mapped heap pages and large objects.",
        "- The programs do their work inside functions (locals in registers / frame slots) in every language.",
        "- No superiority claim between languages is made and no historical numbers are mixed in; results depend on this host and its load.", "",
    ]
    if opts.quick:
        header += [f"- QUICK run: estimate of a full run at `--repeats 5`: about {(est['run'] * 5 + est['compile'] * 5 + total_s * 0.2) / 60:.1f} minutes "
                   f"(sum of the quick run times x5 plus compile x5, plus the setup share); this quick run took {total_s:.0f} s.", ""]
    else:
        header += [f"- This run took {total_s / 60:.1f} minutes.", ""]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(header + body) + "\n")
    out_path.with_suffix(".json").write_text(json.dumps({"repeats": repeats, "tools": versions, "results": results}, indent=1))
    print(f"wrote {out_path} and {out_path.with_suffix('.json')}", file=sys.stderr)
    problems = []
    for n, d in results.items():
        for k, v in d["rows"].items():
            if v.get("error"):
                problems.append(f"{n}/{k}: {v['error']}")
        for k, v in d.get("mem", {}).items():
            if not isinstance(v, dict):
                problems.append(f"{n}/{k} mem: {v}")
    for p in problems:
        print(f"PROBLEM {p}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

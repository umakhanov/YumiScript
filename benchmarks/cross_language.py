#!/usr/bin/env python3
"""Same four programs in YumiScript (native ELF and Rust VM), Python, JavaScript (node), Go, Rust, C and C++.

    python3 benchmarks/cross_language.py [--repeats 5] [--out reports/CROSS_LANGUAGE_0.4.9.md]

Scenarios (identical algorithm and result everywhere; int64 never overflows in these sizes): fib(32) by recursion,
a 20,000,000-iteration loop, 4,000,000 gcd calls (Euclid with %), and a sieve on a 3001-element bool list.
The YumiScript sources are benchmarks/cross/*.yus. Per run (fresh process, 5+ repeats): wall time, CPU time (user+sys) and peak
RSS as reported by the kernel for the child (wait4 rusage, taken by a tiny C helper so the benchmark's own memory is not counted). Also: compile time and executable size. Not measured and not
claimed: PSS (RSS is never compared to PSS), P50/P95/P99 (no servers here), PyPy (not installed). Native YumiScript is the
YumiScript-written backend: v1 for the three integer programs, v2 for the sieve (lists). The YumiScript "VM" rows are the Rust VM
(`yumiscript run`); the Python-hosted `yumiscript.py run` is far too slow for these sizes and is not timed."""
import argparse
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
CROSS = ROOT / "benchmarks" / "cross"
YUMISCRIPT = ROOT / "native_runtime/target/release/yumiscript"
EXPECT = {"fib32": "2178309", "loop": "59999997", "gcd": "", "sieve": "430"}

SRC = {
"py": {
 "fib32": "def fib(n):\n    return n if n < 2 else fib(n-1) + fib(n-2)\nprint(fib(32))\n",
 "loop": "s = 0\ni = 0\nwhile i < 20000000:\n    s += i % 7\n    i += 1\nprint(s)\n",
 "gcd": "def gcd(a, b):\n    while b != 0:\n        a, b = b, a % b\n    return a\ntotal = 0\nfor a in range(1, 2001):\n    for b in range(1, 2001):\n        total += gcd(a, b)\nprint(total)\n",
 "sieve": "n = 3000\nf = [True] * (n + 1)\ni = 2\nwhile i * i <= n:\n    if f[i]:\n        for j in range(i * i, n + 1, i):\n            f[j] = False\n    i += 1\nprint(sum(1 for m in range(2, n + 1) if f[m]))\n",
},
"js": {
 "fib32": "function fib(n){return n<2?n:fib(n-1)+fib(n-2)}\nconsole.log(String(fib(32)));\n",
 "loop": "let s=0;for(let i=0;i<20000000;i++){s+=i%7}\nconsole.log(String(s));\n",
 "gcd": "function gcd(a,b){while(b!==0){const t=a%b;a=b;b=t}return a}\nlet total=0;for(let a=1;a<=2000;a++)for(let b=1;b<=2000;b++)total+=gcd(a,b);\nconsole.log(String(total));\n",
 "sieve": "const n=3000;const f=new Array(n+1).fill(true);for(let i=2;i*i<=n;i++){if(f[i])for(let j=i*i;j<=n;j+=i)f[j]=false}\nlet c=0;for(let m=2;m<=n;m++)if(f[m])c++;console.log(String(c));\n",
},
"go": {
 "fib32": "package main\nimport \"fmt\"\nfunc fib(n int64) int64 { if n < 2 { return n }; return fib(n-1) + fib(n-2) }\nfunc main() { fmt.Println(fib(32)) }\n",
 "loop": "package main\nimport \"fmt\"\nfunc main() { var s, i int64; for i = 0; i < 20000000; i++ { s += i % 7 }; fmt.Println(s) }\n",
 "gcd": "package main\nimport \"fmt\"\nfunc gcd(a, b int64) int64 { for b != 0 { a, b = b, a%b }; return a }\nfunc main() { var t int64; for a := int64(1); a <= 2000; a++ { for b := int64(1); b <= 2000; b++ { t += gcd(a, b) } }; fmt.Println(t) }\n",
 "sieve": "package main\nimport \"fmt\"\nfunc main() { n := 3000; f := make([]bool, n+1); for i := range f { f[i] = true }; for i := 2; i*i <= n; i++ { if f[i] { for j := i * i; j <= n; j += i { f[j] = false } } }; c := 0; for m := 2; m <= n; m++ { if f[m] { c++ } }; fmt.Println(c) }\n",
},
"rs": {
 "fib32": "fn fib(n: i64) -> i64 { if n < 2 { n } else { fib(n - 1) + fib(n - 2) } }\nfn main() { println!(\"{}\", fib(32)); }\n",
 "loop": "fn main() { let mut s: i64 = 0; let mut i: i64 = 0; while i < 20000000 { s += i % 7; i += 1; } println!(\"{}\", s); }\n",
 "gcd": "fn gcd(mut a: i64, mut b: i64) -> i64 { while b != 0 { let t = a % b; a = b; b = t; } a }\nfn main() { let mut t: i64 = 0; for a in 1..=2000i64 { for b in 1..=2000i64 { t += gcd(a, b); } } println!(\"{}\", t); }\n",
 "sieve": "fn main() { let n = 3000usize; let mut f = vec![true; n + 1]; let mut i = 2; while i * i <= n { if f[i] { let mut j = i * i; while j <= n { f[j] = false; j += i; } } i += 1; } let c = (2..=n).filter(|&m| f[m]).count(); println!(\"{}\", c); }\n",
},
"c": {
 "fib32": "#include <stdio.h>\nlong long fib(long long n){return n<2?n:fib(n-1)+fib(n-2);}\nint main(void){printf(\"%lld\\n\",fib(32));return 0;}\n",
 "loop": "#include <stdio.h>\nint main(void){long long s=0;for(long long i=0;i<20000000;i++)s+=i%7;printf(\"%lld\\n\",s);return 0;}\n",
 "gcd": "#include <stdio.h>\nstatic long long gcd(long long a,long long b){while(b){long long t=a%b;a=b;b=t;}return a;}\nint main(void){long long t=0;for(long long a=1;a<=2000;a++)for(long long b=1;b<=2000;b++)t+=gcd(a,b);printf(\"%lld\\n\",t);return 0;}\n",
 "sieve": "#include <stdio.h>\n#include <stdbool.h>\nint main(void){enum{N=3000};static bool f[N+1];for(int i=0;i<=N;i++)f[i]=true;for(int i=2;i*i<=N;i++)if(f[i])for(int j=i*i;j<=N;j+=i)f[j]=false;int c=0;for(int m=2;m<=N;m++)if(f[m])c++;printf(\"%d\\n\",c);return 0;}\n",
},
}
SRC["cpp"] = {k: v.replace("#include <stdio.h>", "#include <cstdio>").replace("#include <stdbool.h>\n", "") for k, v in SRC["c"].items()}

BUILD = {
 "go": lambda s, o: ["go", "build", "-o", o, s],
 "rs": lambda s, o: ["rustc", "-O", "-o", o, s],
 "c": lambda s, o: ["gcc", "-O2", "-o", o, s],
 "cpp": lambda s, o: ["g++", "-O2", "-o", o, s],
}


def run_once(cmd, cwd=None, env=None):
    start = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env=env)
    out, err = proc.communicate()
    # communicate() already waited; use rusage of the child through a second path
    wall = time.perf_counter() - start
    return proc.returncode, out.decode().strip(), err.decode().strip(), wall


HELPER_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <sys/resource.h>
int main(int argc, char **argv) {
    /* usage: helper STATS_FILE CMD ARGS...  Runs CMD, then writes exit code, user/sys microseconds and peak RSS (kB) of CMD only.
       A tiny parent keeps the child's peak RSS honest: a child also inherits the high-water mark of the process that forked it. */
    pid_t pid = fork();
    if (pid == 0) {
        int dn = open("/dev/null", O_WRONLY); dup2(dn, 2);
        execvp(argv[2], argv + 2);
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
HELPER = None


def measure(cmd, repeats, expect, env=None):
    walls, cpus, rss = [], [], []
    stats = HELPER + ".stats"
    for _ in range(repeats):
        start = time.perf_counter()
        done = subprocess.run([HELPER, stats, *cmd], stdout=subprocess.PIPE, env=env if env is not None else os.environ)
        wall = time.perf_counter() - start
        code, user, system, maxrss = (int(x) for x in Path(stats).read_text().split())
        out = done.stdout.decode().strip()
        if code != 0 or (expect and out != expect):
            return None, f"wrong result or exit status: {out[:60]!r} exit {code}"
        walls.append(wall)
        cpus.append((user + system) / 1e6)
        rss.append(maxrss)  # kB on Linux
    return (statistics.median(walls), min(walls), max(walls), statistics.median(cpus), max(rss)), None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--out", default=str(ROOT / "reports/CROSS_LANGUAGE_0.4.9.md"))
    opts = ap.parse_args()
    results, builds, sizes = {}, {}, {}
    env_empty = {"PATH": "/nonexistent", "LANG": "C.UTF-8"}
    global HELPER
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "helper.c").write_text(HELPER_C)
        subprocess.run(["gcc", "-O2", "-o", str(tmp / "helper"), str(tmp / "helper.c")], check=True)
        HELPER = str(tmp / "helper")
        # expected results from the C program (the reference for correctness), not from YumiScript
        for name in EXPECT:
            if not EXPECT[name]:
                (tmp / "ref.c").write_text(SRC["c"][name])
                subprocess.run(["gcc", "-O2", "-o", str(tmp / "ref"), str(tmp / "ref.c")], check=True)
                EXPECT[name] = subprocess.run([str(tmp / "ref")], capture_output=True, text=True).stdout.strip()
        yumic = ROOT / "selfhost/yumic.yus"
        for name in EXPECT:
            runners = {}
            profile = ["--profile=v2"] if name == "sieve" else []
            elf = tmp / f"{name}.yus.elf"
            t0 = time.perf_counter()
            done = subprocess.run([str(YUMISCRIPT), "run", "--max-steps", "4000000000", str(yumic), "--", "build", str(CROSS / f"{name}.yus"), "-o", str(elf), *profile], capture_output=True, text=True)
            builds[("yumiscript-native", name)] = time.perf_counter() - t0 if done.returncode == 0 else None
            if done.returncode == 0:
                sizes[("yumiscript-native", name)] = elf.stat().st_size
                runners["yumiscript-native"] = ([str(elf)], env_empty)
            runners["yumiscript-vm(rust)"] = ([str(YUMISCRIPT), "run", "--max-steps", "4000000000", str(CROSS / f"{name}.yus")], None)
            runners["python"] = ([sys.executable, str(tmp / f"{name}.py")], None)
            (tmp / f"{name}.py").write_text(SRC["py"][name])
            runners["node"] = (["node", str(tmp / f"{name}.js")], None)
            (tmp / f"{name}.js").write_text(SRC["js"][name])
            for lang, ext in (("go", "go"), ("rs", "rs"), ("c", "c"), ("cpp", "cpp")):
                src = tmp / f"{name}_{lang}.{ext}"
                src.write_text(SRC[lang][name])
                exe = tmp / f"{name}_{lang}"
                t0 = time.perf_counter()
                done = subprocess.run(BUILD[lang](str(src), str(exe)), capture_output=True, text=True, cwd=tmp)
                builds[(lang, name)] = time.perf_counter() - t0 if done.returncode == 0 else None
                if done.returncode == 0:
                    sizes[(lang, name)] = exe.stat().st_size
                    runners[lang] = ([str(exe)], None)
            for label, (cmd, env) in runners.items():
                results[(label, name)] = measure(cmd, opts.repeats, EXPECT[name], env)
    lines = ["# Cross-language comparison (0.4.9)", "",
             f"Environment: {platform.platform()}, {platform.machine()}, 2 vCPU virtualized, shared with background work; Python {platform.python_version()}; "
             f"node {subprocess.run(['node','--version'],capture_output=True,text=True).stdout.strip()}; go {subprocess.run(['go','version'],capture_output=True,text=True).stdout.split()[2]}; "
             f"{subprocess.run(['rustc','--version'],capture_output=True,text=True).stdout.strip()}; {subprocess.run(['gcc','--version'],capture_output=True,text=True).stdout.splitlines()[0]}.",
             f"{opts.repeats} runs per cell; wall = median seconds (min-max), CPU = median user+sys seconds, RSS = peak resident set in MiB (max of runs; never compared with PSS). Every cell is checked against the C program's output.",
             "Optimization: C/C++ `-O2`, Rust `-O`, Go default. See the module docstring for scope and what is not measured.", ""]
    for name in EXPECT:
        lines += [f"## {name} (expected output {EXPECT[name]})", "", "| Implementation | Wall s (min-max) | CPU s | Peak RSS MiB | Exe KiB | Compile s |", "|---|---|---|---|---|---|"]
        for (label, n), (value, err) in results.items():
            if n != name:
                continue
            key = "yumiscript-native" if label == "yumiscript-native" else label
            if value is None:
                lines.append(f"| {label} | failed: {err} | | | | |")
                continue
            wall, lo, hi, cpu, rss = value
            size = sizes.get((key, name))
            comp = builds.get((key, name))
            lines.append(f"| {label} | {wall:.3f} ({lo:.3f}-{hi:.3f}) | {cpu:.3f} | {rss/1024:.1f} | {size//1024 if size else ''} | {f'{comp:.2f}' if comp else ''} |")
        lines.append("")
    lines += ["Notes: `yumiscript-native` compile time includes running the YumiScript-written compiler on the Rust VM; YumiScript native v1/v2 ints trap on overflow instead of promoting. Small programs are dominated by process start. No claim of overall superiority over C, C++ or Rust is made from these four programs."]
    Path(opts.out).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

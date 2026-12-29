"""bench_big.py [-n REPEATS] [-c COMPILER] [-s] [TASK...]: the 11 tasks with larger sizes, the time of an empty program subtracted. -s: only YumiScript (C++ and Python from the last full run)"""
import json, os, re, subprocess, sys, tempfile, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRATCH = os.environ.get("YUMI_SCRATCH", os.path.join(tempfile.gettempdir(), "yumiscript-dev"))
CXX = os.environ.get("CXX", "g++")
W = ROOT; S = W + "/benchmarks/cross050"; B = SCRATCH + "/big"; os.makedirs(B, exist_ok=True)
SIZE = {"sieve": [("3000", "3000000")], "sorting": [("200000", "2000000"), ("100000", "1000000"), ("199999", "1999999")], "strings": [("rep < 5|range\\(5\\)", None)],
        "bigint": [("20", "200")], "dicts": [("200000", "2000000")], "files": [("100000", "150000")], "float": [("2000000", "20000000")], "loop": [("20000000", "100000000")],
        "gcd": [("2000", "4000")], "fib32": [("32", "36")], "collections": [("1000000", "10000000"), ("500000", "5000000")]}
args = sys.argv[1:]; n = 3; comp = W + "/bootstrap/yumic-seed"; short = False
while args and args[0].startswith("-"):
    a = args.pop(0)
    if a == "-n": n = int(args.pop(0))
    elif a == "-c": comp = args.pop(0)
    elif a == "-s": short = True
tasks = args or sorted(SIZE)
def grow(text, name):
    if name == "strings": return re.sub(r"rep < 5\b", "rep < 50", re.sub(r"range\(5\)", "range(50)", text))
    for a, b in SIZE[name]: text = re.sub(r"(?<![\w.])" + a + r"(?=\b|LL|L)(?!\.)", b, text)
    if name == "gcd": text = text.replace("2001", "4001")
    return text
empty = {".yus": "print(1)\n", ".cpp": '#include <cstdio>\nint main(){std::puts("1");}\n', ".py": "print(1)\n"}
def make(name, ext, text):
    p = "%s/%s%s" % (B, name, ext); old = open(p).read() if os.path.exists(p) else None
    if old != text: open(p, "w").write(text)
    if ext == ".py": return [sys.executable, p]
    exe = p + ".bin"
    if ext == ".cpp":
        if old != text or not os.path.exists(exe): subprocess.run([CXX, "-O2", "-o", exe, p], check=True)
    else: subprocess.run([comp, "build", p, "-o", exe, "--profile=v3"], check=True)
    return [exe]
def timed(cmd):
    ts = []; out = None
    for _ in range(n):
        t = time.perf_counter(); p = subprocess.run(cmd, capture_output=True); ts.append(time.perf_counter() - t); out = (p.returncode, p.stdout)
    return min(ts), out
kept_at = B + "/kept.json"; kept = json.load(open(kept_at)) if os.path.exists(kept_at) else {}
zero = {e: timed(make("empty", e, empty[e]))[0] for e in empty}
print("empty program ms: " + " ".join("%s %.1f" % (k, v * 1000) for k, v in zero.items()))
print("%-12s %9s %9s %9s %7s %7s" % ("task", "yumiscript", "c++", "python", "m/c++", "py/m"))
for t in tasks:
    r = {}; outs = {}
    for e in (".yus", ".cpp", ".py"):
        if short and e != ".yus" and t + e in kept: r[e], outs[e] = kept[t + e]; continue
        sec, o = timed(make(t, e, grow(open(S + "/" + t + e).read(), t))); r[e] = max(sec - zero[e], 1e-6); outs[e] = [o[0], o[1].decode()]
        if e != ".yus": kept[t + e] = [r[e], outs[e]]
    print("%-12s %9.4f %9.4f %9.4f %7.2f %7.2f %s" % (t, r[".yus"], r[".cpp"], r[".py"], r[".yus"] / r[".cpp"], r[".py"] / r[".yus"], "same" if outs[".yus"] == outs[".cpp"] == outs[".py"] else "DIFFER " + repr(outs)[:300]), flush=True)
    json.dump(kept, open(kept_at, "w"))

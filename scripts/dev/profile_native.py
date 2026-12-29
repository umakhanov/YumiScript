"""profile_native.py FILE.yus [TOP [ASM]], arguments of the program in PROFILE_ARGS: share of the time per function (perf), and the hottest instructions of the ASM first functions"""
import bisect, collections, os, re, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRATCH = os.environ.get("YUMI_SCRATCH", os.path.join(tempfile.gettempdir(), "yumiscript-dev"))
src = sys.argv[1]; top = int(sys.argv[2]) if len(sys.argv) > 2 else 12; asm = int(sys.argv[3]) if len(sys.argv) > 3 else 0
comp = os.environ.get("YUMIC", ROOT + "/bootstrap/yumic-seed"); T = SCRATCH + "/prof"; os.makedirs(T, exist_ok=True)
subprocess.run([comp, "build", src, "-o", T + "/x", "--profile=v3", "--symbols=" + T + "/x.sym"], check=True)
subprocess.run(["perf", "record", "-q", "-F", "5000", "-o", T + "/p", T + "/x", *os.environ.get("PROFILE_ARGS", "").split()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
syms = sorted((int(a), n) for a, n in (l.split() for l in open(T + "/x.sym")))
at = [a for a, _ in syms]; hits = collections.Counter(); by = collections.Counter(); total = 0
out = subprocess.run(["perf", "script", "-i", T + "/p", "-F", "ip,sym,dso", "--show-mmap-events"], capture_output=True, text=True).stdout
base = None
for l in out.splitlines():
    m = re.search(r"PERF_RECORD_MMAP2? .*?\[0x([0-9a-f]+)\(0x[0-9a-f]+\) @ (?:0x)?([0-9a-f]+) .* r-xp (\S+)", l)
    if m:
        if m[3].endswith("/x"): base = int(m[1], 16) - int(m[2], 16)
        continue
    m = re.match(r"\s*([0-9a-f]+)\s+(.*)", l)
    if not m or "PERF" in l: continue
    total += 1; ip = int(m[1], 16)
    if ip >> 63: by["[kernel]"] += 1; continue
    off = ip - (base or 0); k = bisect.bisect_right(at, off) - 1
    if base is None or k < 0 or off > 1 << 28: by["?"] += 1; continue
    by[syms[k][1]] += 1; hits[off] += 1
print("samples", total)
for n, c in by.most_common(top): print("%5.1f%% %s" % (100 * c / total, n))
for n, c in [x for x in by.most_common() if x[0] not in ("[kernel]", "?")][:asm]:
    k = [s for _, s in syms].index(n); lo = at[k]; hi = at[k + 1] if k + 1 < len(at) else lo + 4000
    d = subprocess.run(["objdump", "-D", "-b", "binary", "-m", "i386:x86-64", "-M", "intel", "--no-show-raw-insn", "--start-address=%d" % lo, "--stop-address=%d" % hi, T + "/x"], capture_output=True, text=True).stdout.splitlines()
    rows = [(int(l.split(":")[0], 16), l) for l in d if re.match(r"\s+[0-9a-f]+:\t", l)]
    hot = [i for i, (a, _) in enumerate(rows) if hits[a] > total * 0.004]
    show = sorted({j for i in hot for j in range(max(0, i - 6), min(len(rows), i + 4))}); last = -1
    print("---- " + n)
    for j in show:
        if j != last + 1: print("   ...")
        last = j; a, l = rows[j]; print("%5.1f %s" % (100 * hits[a] / total, l.rstrip()))

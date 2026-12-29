"""a64_count.py [-c COMPILER] [-t N] [-s] [FILE.yus ...]: how many instructions the AArch64 build of a program executes (qemu-aarch64, exact), and which functions they are in.

This is NOT time on a processor: it compares two versions of the code generator.  Without files: benchmarks/cross050 with small sizes.  -t N: the N busiest functions.
-s: keep the numbers of this run, and compare with the kept ones.  YUMI_QEMU_AARCH64 names qemu.
"""
import bisect, collections, json, os, re, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRATCH = os.environ.get("YUMI_SCRATCH", os.path.join(tempfile.gettempdir(), "yumiscript-dev")) + "/a64"
QEMU = os.environ.get("YUMI_QEMU_AARCH64") or shutil.which("qemu-aarch64-static") or os.environ.get("YUMI_PLATFORM_TOOLS", "") + "/bin/qemu-aarch64-static"
SMALL = {"sieve": [("3000", "20000")], "sorting": [("200000", "20000"), ("100000", "10000"), ("199999", "19999")], "strings": [("rep < 5", "rep < 1"), ("range\\(5\\)", "range(1)")], "dicts": [("200000", "10000")],
         "files": [("100000", "5000")], "float": [("2000000", "50000")], "loop": [("20000000", "300000")], "gcd": [("2000", "200"), ("2001", "201")], "fib32": [("32", "20")],
         "collections": [("1000000", "20000"), ("500000", "10000")], "bigint": []}


def count(path, compiler):
    """({function: instructions}, output)"""
    exe = SCRATCH + "/x"
    subprocess.run([compiler, "build", path, "-o", exe, "--profile=v3", "--target=aarch64-linux", "--symbols=" + exe + ".sym"], check=True)
    syms = sorted((int(a), n) for a, n in (l.split() for l in open(exe + ".sym")))
    at = [a for a, _ in syms]
    with open(exe + ".out", "wb") as out:
        p = subprocess.Popen([QEMU, "-d", "in_asm,exec,nochain", exe], stdout=out, stderr=subprocess.PIPE)
    size, runs, block = {}, collections.Counter(), None
    trace = re.compile(rb"^Trace \d+: \S+ \[[0-9a-f]+/([0-9a-f]+)/")
    for line in p.stderr:
        if line.startswith(b"Trace"):
            runs[trace.match(line).group(1)] += 1
            block = None
        elif line.startswith(b"0x"):
            pc = line[2:line.index(b":")]
            if block is None:
                block = pc
                size[int(pc, 16)] = 0
            size[int(block, 16)] += 1
        elif line.startswith(b"IN:"):
            block = None
    if p.wait() != 0:
        raise SystemExit("%s ended with %d: %s" % (path, p.returncode, open(exe + ".out").read()[-300:]))
    by = collections.Counter()
    for pc, n in runs.items():
        pc = int(pc, 16)
        k = bisect.bisect_right(at, pc) - 1
        by[syms[k][1] if k >= 0 else "start"] += n * size.get(pc, 0)
    return by, open(exe + ".out", "rb").read()


def main():
    args, compiler, top, keep, files = sys.argv[1:], ROOT + "/bootstrap/yumic-seed", 0, False, []
    os.makedirs(SCRATCH, exist_ok=True)
    while args:
        a = args.pop(0)
        if a == "-c": compiler = args.pop(0)
        elif a == "-t": top = int(args.pop(0))
        elif a == "-s": keep = True
        else: files.append(a)
    if not files or not files[0].endswith(".yus"):
        chosen, files = files or sorted(SMALL), []
        for name in chosen:
            text = open(ROOT + "/benchmarks/cross050/" + name + ".yus").read()
            for a, b in SMALL[name]:
                text = re.sub(r"(?<![\w.])" + a + r"(?![\w.])" if a[0].isdigit() else a, b, text)
            files.append(SCRATCH + "/" + name + ".yus")
            open(files[-1], "w").write(text)
    kept_at = SCRATCH + "/kept.json"
    kept = json.load(open(kept_at)) if os.path.exists(kept_at) else {}
    open(SCRATCH + "/empty.yus", "w").write("print(1)\n")
    empty = sum(count(SCRATCH + "/empty.yus", compiler)[0].values())
    print("empty program: %d instructions, subtracted below" % empty)
    for path in files:
        by, _ = count(path, compiler)
        name, total = os.path.basename(path)[:-4], sum(by.values()) - empty
        old = kept.get(name)
        print("%-14s %12d%s" % (name, total, "   before %12d   %.2f times fewer" % (old, old / total) if old else ""), flush=True)
        for f, n in by.most_common(top):
            print("    %5.1f%% %s" % (100 * n / sum(by.values()), f))
        if keep: kept[name] = total
    if keep: json.dump(kept, open(kept_at, "w"))


main()

#!/usr/bin/env python3
"""Do the programs of an old release still work?  Builds and runs every runnable .yus of the old tree with the old and with the new compiler and compares.

usage (as root, on Linux: every run gets namespaces of its own and gives up root before the program starts):

  git archive 1695fc8 | tar x -C OLDTREE
  python3 devtools/compat/tools.py OLDTREE OLDTOOLS                 # the tools of the old tree, built by its own seed
  python3 devtools/compat/tools.py . NEWTOOLS                       # the tools of this tree
  python3 devtools/compat/compare.py --tree OLDTREE --old OLDTOOLS --new NEWTOOLS --work DIR [--jobs 3] [--only TEXT] [--minutes 25]
  python3 devtools/compat/compare.py ... --report                   # print the summary of DIR/results.json

With --fixed FIXEDTREE the question is another one: does a program do the same after `yumiscript fix --write`?  FIXEDTREE is a copy of OLDTREE in which the command has run, --old and --new are
the same tools (those of this tree), and the places FILE:LINE:COLUMN are masked, because fix may take a line of imports away:

  cp -a OLDTREE FIXEDTREE ; (cd FIXEDTREE ; for d in examples yumiscript_core/templates ecosystem tests/fixtures tests/g2_programs ; do NEWTOOLS/yumiscript fix --write $d ; done)
  python3 devtools/compat/compare.py --tree OLDTREE --fixed FIXEDTREE --old NEWTOOLS --new NEWTOOLS --work DIR

A run that is stopped after --minutes goes on where it stopped; --again TEXT repeats the programs whose path holds TEXT.

One program:
  build    `yumic build` of both releases; the source, its imports and the folder names are the same for both
  run      a tree of its own (overlay), /tmp of its own, no network but loopback, processes of its own; user nobody, 2 GB (ulimit -v), 60 s, input closed.
           Compared: standard output, standard error, exit status.  Times and random texts are masked; what then still differs between two runs of the OLD
           program is no difference between the releases ("varies").
  serve    a program that still runs after some seconds and listens is a server: it is asked for / and a few more addresses, the answers are compared,
           then it is stopped.  Nothing else of a server is tested here.
  check    `yumiscript check` of both releases
  test     `yumiscript test FILE` of both releases for the files test_*.yus outside of g2_programs
Left out: programs written to exhaust memory or recursion (SKIP), and what is no program of its own (recorded data).
"""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve()
FOLDERS = ("examples", "yumiscript_core/templates", "ecosystem", "tests/fixtures", "tests/g2_programs")
SKIP = re.compile(r"deep_recursion|native_only_deep|trap_recursion|limits_|deep|exhaust|oom|bomb")
TREE, TOOLS = "/mnt/tree", "/mnt/tools"
NOBODY = 65534
ADDRESSES = ("/", "/health", "/login", "/api", "/no-such-page")
MASKS = (
    (re.compile(r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?"), "<DATE>"),
    (re.compile(r"\b\w{3}, \d\d \w{3} \d{4} \d\d:\d\d:\d\d GMT"), "<DATE>"),
    (re.compile(r"\b\d+(\.\d+)?(e-\d+)? ?(ms|µs|us|s|seconds|MB|KiB|kB)\b"), "<AMOUNT>"),
    (re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{22,}={0,2}(?![A-Za-z0-9_-])"), "<LONG>"),
    (re.compile(r"\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{12,21}\b"), "<HEX>"),
    (re.compile(r"\b(pid|port)([ =:]+)\d+", re.I), r"\1\2<N>"),
    (re.compile(r"(127\.0\.0\.1|localhost):\d+"), r"\1:<PORT>"),
)


PLACES = re.compile(r"(\.yus):\d+:\d+")
places_count = True


def masked(text):
    if not places_count:
        text = PLACES.sub(r"\1:<PLACE>", text)
    for pattern, to in MASKS:
        text = pattern.sub(to, text)
    return text


# ------------------------------------------------------------------------------------------------------------------- inside the namespaces
def listening():
    ports = []
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            for line in open(name).read().split("\n")[1:]:
                cells = line.split()
                if len(cells) > 3 and cells[3] == "0A":
                    ports.append(int(cells[1].rsplit(":", 1)[1], 16))
        except OSError:
            pass
    return sorted(set(ports))


def ask(port, address):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        c.request("GET", address)
        r = c.getresponse()
        kept = sorted(f"{k.lower()}: {v}" for k, v in r.getheaders() if k.lower() not in ("date", "etag", "last-modified", "content-length", "x-request-id"))
        return [r.status, masked("\n".join(kept)), masked(r.read(200000).decode("utf-8", "replace"))]
    except Exception as e:  # noqa: BLE001 (a server of another protocol: the answer is that it does not answer)
        return ["no answer", type(e).__name__]
    finally:
        c.close()


def inside(spec):
    import resource
    for source, target in spec["binds"]:
        os.makedirs(target, exist_ok=True)
        subprocess.run(["mount", "--bind", source, target], check=True)
    if spec.get("overlay"):
        lower, upper, work = spec["overlay"]
        os.makedirs(TREE, exist_ok=True)
        subprocess.run(["mount", "-t", "overlay", "overlay", "-o", f"lowerdir={lower},upperdir={upper},workdir={work}", TREE], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)

    def lower_rights():
        os.setsid()
        os.setgroups([])
        os.setgid(NOBODY)
        os.setuid(NOBODY)
        if spec["memory"]:
            resource.setrlimit(resource.RLIMIT_AS, (spec["memory"], spec["memory"]))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 30, 1 << 30))

    env = {"PATH": "/usr/bin:/bin", "HOME": "/tmp/home", "TMPDIR": "/tmp", "LANG": "C.UTF-8", "YUMI_ROOT": TREE, "YUMI_HELPER_DIR": TOOLS + "/helpers"}
    os.makedirs("/tmp/home", exist_ok=True)
    os.chown("/tmp/home", NOBODY, NOBODY)
    out = open("/tmp/.out", "w+b")
    err = open("/tmp/.err", "w+b")
    start, answers, ended = time.time(), None, None
    p = subprocess.Popen(spec["argv"], cwd=spec["cwd"], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err, preexec_fn=lower_rights)
    while time.time() - start < spec["seconds"]:
        try:
            ended = p.wait(0.05)
            break
        except subprocess.TimeoutExpired:
            pass
        if spec["serve"] and answers is None and time.time() - start > 6:
            ports = listening()
            if ports:
                answers = {str(i): [ask(port, a) for a in ADDRESSES] for i, port in enumerate(ports)}
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(8)
                except subprocess.TimeoutExpired:
                    pass
                break
    if ended is None and p.poll() is None:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    texts = []
    for f in (out, err):
        f.seek(0)
        texts.append(f.read(3_000_000).decode("utf-8", "replace"))
    status = "server" if answers is not None else ("time" if ended is None else ended)
    sys.stdout.write(json.dumps({"status": status, "out": texts[0], "err": texts[1], "answers": answers, "seconds": round(time.time() - start, 2)}))


# ------------------------------------------------------------------------------------------------------------------------------- outside
class Side:
    def __init__(self, name, tools, args):
        self.name, self.tools, self.args = name, Path(tools).resolve(), args
        self.tree = args.fixed if args.fixed and name == "new" else args.tree


def run(side, argv, slot, seconds=60, memory=2 << 30, serve=False, keep=None):
    """one command in namespaces of its own; `keep`: a folder that stays (the built program)"""
    box = Path(slot) / side.name
    shutil.rmtree(box, ignore_errors=True)
    for part in ("tmp", "upper", "work"):
        (box / part).mkdir(parents=True)
    os.chmod(box / "tmp", 0o1777)
    os.chown(box / "upper", NOBODY, NOBODY)
    binds = [[str(box / "tmp"), "/tmp"], [str(side.tools), TOOLS]]
    if keep:
        binds.append([str(keep), "/mnt/program"])
    spec = {"binds": binds, "overlay": [str(side.tree), str(box / "upper"), str(box / "work")], "argv": argv, "cwd": TREE, "seconds": seconds,
            "memory": memory, "serve": serve}
    r = subprocess.run(["unshare", "--mount", "--net", "--pid", "--ipc", "--fork", "--kill-child", "--mount-proc", "--propagation", "private", "nice", "-n", "10",
                        sys.executable, "-I", str(HERE), "--inside", json.dumps(spec)], capture_output=True, text=True, timeout=seconds + 60)
    shutil.rmtree(box, ignore_errors=True)
    if r.returncode != 0:
        raise RuntimeError("the box failed: " + r.stderr[-800:])
    return json.loads(r.stdout)


def short(result):
    return {"status": result["status"], "out": masked(result["out"])[:4000], "err": masked(result["err"])[:4000], "answers": result["answers"], "seconds": result["seconds"]}


def same(a, b):
    return a["status"] == b["status"] and masked(a["out"]) == masked(b["out"]) and masked(a["err"]) == masked(b["err"]) and a["answers"] == b["answers"]


def one(path, old, new, slot):
    row = {"path": path}
    program = Path(slot) / "program"
    for side in (old, new):
        shutil.rmtree(program / side.name, ignore_errors=True)
        (program / side.name).mkdir(parents=True)
        os.chown(program / side.name, NOBODY, NOBODY)
    for side in (old, new):
        check = run(side, [TOOLS + "/yumiscript", "check", path], slot, memory=0)
        row["check_" + side.name] = {"status": check["status"], "text": (check["out"] + check["err"])[:6000]}
        built = run(side, [TOOLS + "/yumic", "build", path, "-o", "/mnt/program/p", "--profile=v3"], slot, seconds=240, memory=0, keep=program / side.name)
        row["build_" + side.name] = {"status": built["status"], "text": (built["out"] + built["err"])[-1500:]}
    name = path.rsplit("/", 1)[-1]
    if name.startswith("test_") and "g2_programs" not in path:
        for side in (old, new):
            row["test_" + side.name] = short(run(side, [TOOLS + "/yumiscript", "test", path], slot, memory=0))
    if row["build_old"]["status"] != 0:
        row["result"] = "not built before" if row["build_new"]["status"] != 0 else "built only now"
        return row
    if row["build_new"]["status"] != 0:
        row["result"] = "NOT BUILT NOW"
        return row
    if SKIP.search(name):
        row["result"] = "left out"
        return row
    serve = "g2_programs" not in path
    results = {side.name: run(side, ["/mnt/program/p"], slot, serve=serve, keep=program / side.name) for side in (old, new)}
    row["run_old"], row["run_new"] = short(results["old"]), short(results["new"])
    if results["old"]["status"] == results["new"]["status"] == "time":
        # both were stopped: what the slower one printed is the beginning of what the quicker one printed
        short_one, long_one = sorted((masked(r["out"]) for r in results.values()), key=len)
        if long_one.startswith(short_one) and masked(results["old"]["err"]) == masked(results["new"]["err"]):
            row["result"] = "same, stopped after the limit"
            return row
    if same(results["old"], results["new"]):
        row["result"] = {"server": "same, server", "time": "same, stopped after the limit"}.get(results["old"]["status"], "same")
        return row
    if "time" in (results["old"]["status"], results["new"]["status"]) and results["old"]["status"] != results["new"]["status"]:
        row["result"] = "faster: only the old one met the limit" if results["old"]["status"] == "time" else "NOT FINISHED NOW"
        return row
    again = [run(side, ["/mnt/program/p"], slot, serve=serve, keep=program / side.name) for side in (old, new)]
    if not same(results["old"], again[0]) or any(same(a, b) for a in (results["old"], again[0]) for b in (results["new"], again[1])):
        row["again_old"] = short(again[0])
        row["result"] = "varies" if results["old"]["status"] == results["new"]["status"] else "varies, other status"
    else:
        row["result"] = "DIFFERENT"
    return row


def programs(tree):
    out = []
    for folder in FOLDERS:
        out += [str(p.relative_to(tree)) for p in sorted((Path(tree) / folder).rglob("*.yus"))]
    return out


def errors(text):
    """the findings of `check`: the code and the words, without the place"""
    return sorted(set(re.findall(r"^(\S+?:\d+:\d+: [EW]\d+ .*)$", text, re.M)))


def report(rows):
    counts = {}
    for r in rows:
        folder = next(f for f in FOLDERS if r["path"].startswith(f + "/"))
        counts.setdefault(folder, {}).setdefault(r["result"], []).append(r["path"])
    names = sorted({k for c in counts.values() for k in c})
    print("| folder | programs | " + " | ".join(names) + " |\n|---|" + "---|" * (len(names) + 1))
    for folder, c in counts.items():
        print(f"| {folder} | {sum(map(len, c.values()))} | " + " | ".join(str(len(c.get(n, []))) for n in names) + " |")
    print(f"| all | {len(rows)} | " + " | ".join(str(sum(len(c.get(n, [])) for c in counts.values())) for n in names) + " |")
    correct = [r for r in rows if r["check_old"]["status"] == 0 and r["build_old"]["status"] == 0]
    new_errors = [r for r in correct if r["check_new"]["status"] != 0]
    failed = [r["path"] for r in new_errors if "run_old" in r and r["run_old"]["status"] not in (0, "server", "time")]
    print(f"\ncheck: {len(correct)} programs without a finding before, {len(new_errors)} of them refused now; {len(failed)} of these had ended with an error when they ran: {', '.join(failed)}")
    warned = {r["path"]: [e for e in errors(r["check_new"]["text"]) if e not in errors(r["check_old"]["text"])] for r in correct}
    codes = {}
    for path, found in warned.items():
        for e in found:
            codes.setdefault(e.split(" ")[1], []).append(e)
    print("new findings in them: " + ", ".join(f"{k} {len(v)}" for k, v in sorted(codes.items())) + f"; in {sum(1 for v in warned.values() if v)} programs")
    print("\n".join(e for path, found in warned.items() for e in found if e.split(" ")[1][0] == "W"))
    tests = [r for r in rows if "test_old" in r]
    changed = [r for r in tests if (r["test_old"]["status"], r["test_old"]["out"]) != (r["test_new"]["status"], r["test_new"]["out"])]
    print(f"yumiscript test: {len(tests)} files, {len(changed)} with another result")
    for r in new_errors:
        print("\nREFUSED", r["path"], r["check_new"]["text"][:400])
    for r in changed:
        print("\nTEST", r["path"], json.dumps([r["test_old"], r["test_new"]], ensure_ascii=False)[:900])
    for r in rows:
        if r["result"].isupper() or r["result"] in ("varies, other status", "built only now", "varies"):
            print("\n" + r["result"], r["path"])
            if r["result"] == "NOT BUILT NOW":
                print(r["build_new"]["text"][:500])
            elif "run_old" in r:
                a, b = r["run_old"], r["run_new"]
                print("  status", a["status"], b["status"])
                for part in ("out", "err"):
                    before, now = a[part].split("\n"), b[part].split("\n")
                    for i in range(max(len(before), len(now))):
                        x, y = (before + [""] * 9999)[i], (now + [""] * 9999)[i]
                        if x != y:
                            print(f"  {part} line {i + 1}\n    old {x[:220]}\n    new {y[:220]}")
                            break
                if a["answers"] != b["answers"]:
                    print("  other answers")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inside")
    ap.add_argument("--tree", type=Path)
    ap.add_argument("--fixed", type=Path)
    ap.add_argument("--old")
    ap.add_argument("--new")
    ap.add_argument("--work", type=Path)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--again")
    ap.add_argument("--minutes", type=float, default=25)
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    if args.inside:
        return inside(json.loads(args.inside))
    file = args.work / "results.json"
    done = json.loads(file.read_text()) if file.exists() else {}
    if args.report:
        return report([done[k] for k in sorted(done)])
    args.tree = args.tree.resolve()
    if args.fixed:
        global places_count
        places_count = False
        args.fixed = args.fixed.resolve()
        subprocess.run(["chown", "-R", f"{NOBODY}:{NOBODY}", str(args.fixed)], check=True)
    subprocess.run(["chown", "-R", f"{NOBODY}:{NOBODY}", str(args.tree)], check=True)
    old, new = Side("old", args.old, args), Side("new", args.new, args)
    todo = [p for p in programs(args.tree) if args.only in p and (p not in done or (args.again and args.again in p))]
    end, lock, slots = time.time() + args.minutes * 60, threading.Lock(), [args.work / f"slot{i}" for i in range(args.jobs)]

    def work(path):
        if time.time() > end:
            return
        with lock:
            slot = slots.pop()
        try:
            slot.mkdir(parents=True, exist_ok=True)
            row = one(path, old, new, slot)
        except Exception as e:  # noqa: BLE001
            row = None
            print("BROKEN", path, repr(e)[:600], flush=True)
        finally:
            with lock:
                slots.append(slot)
        if row:
            with lock:
                done[path] = row
                file.write_text(json.dumps(done, ensure_ascii=False))
                print(row["result"], path, flush=True)

    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(work, todo))
    print("left:", len([p for p in programs(args.tree) if args.only in p and p not in done]))


if __name__ == "__main__":
    sys.exit(main())

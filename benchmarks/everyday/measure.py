"""The everyday tasks in YumiScript and in Python: the same answer, and the processor time (with that of helper programs), the best of N runs.

    python3 measure.py DATA_FOLDER [--runs 5] [--only NAME,NAME] [--compiler FILE] [--python FILE]        the data are made by make.py"""
import argparse, os, resource, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TASKS = {"csv": (ROOT / "examples/reference_apps/sales_report/src/main.yus", ROOT / "benchmarks/sales_report/report.py"),
         **{n: (HERE / f"{n}.yus", HERE / f"{n}.py") for n in ("json_file", "log_lines", "records", "text", "base", "base_many")}}


def run(command, env):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    done = subprocess.run(command, capture_output=True, text=True, env=env, timeout=900)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    if done.returncode:
        sys.exit("%s: %s" % (command, done.stderr[-800:]))
    return after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, done.stdout


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data"); p.add_argument("--runs", type=int, default=5); p.add_argument("--only", default=",".join(TASKS))
    p.add_argument("--compiler", default=str(ROOT / "bootstrap/yumic-seed")); p.add_argument("--python", default=sys.executable)
    a = p.parse_args()
    env = dict(os.environ)
    with tempfile.TemporaryDirectory(prefix="everyday_", dir=a.data) as folder:
        print("%-10s %8s %8s %6s" % ("task", "YumiScript s", "Python s", "ratio"))
        for name in a.only.split(","):
            mine, other = TASKS[name]
            built = Path(folder) / name
            subprocess.run([a.compiler, "build", str(mine), "-o", str(built), "--profile=v3"], check=True, capture_output=True)
            best, said = {}, {}
            for _ in range(a.runs):
                for who, start in (("m", [str(built)]), ("p", [a.python, str(other)])):
                    out = Path(folder) / (who + ".out")
                    for f in Path(folder).glob("*.out*"):
                        f.unlink()
                    more = [a.data + "/sales.csv", "--out", str(out)] if name == "csv" else [a.data, str(out)]
                    took, text = run(start + more, env)
                    best[who] = min(best.get(who, 1e9), took)
                    said[who] = text.split(", 0 notes")[0]
            print("%-10s %8.2f %8.2f %6.2f %s" % (name, best["m"], best["p"], best["m"] / best["p"], "" if said["m"] == said["p"] else "DIFFERENT: %r %r" % (said["m"][:200], said["p"][:200])), flush=True)


main()

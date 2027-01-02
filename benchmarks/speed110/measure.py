"""The table of the many small jobs: python3 measure.py [--runs 5] [--compiler FILE] [--before FILE] [--only a,b] [--json OUT]
Milliseconds inside of the program; the programs take turns, and the middle one of three turns counts. --before builds the same tasks with an older compiler."""
import argparse, json, os, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=5); p.add_argument("--only", default=""); p.add_argument("--json")
    p.add_argument("--compiler", default=str(ROOT / "bootstrap/yumic-seed")); p.add_argument("--before"); p.add_argument("--python", default=sys.executable)
    a = p.parse_args()
    names = [n for n in a.only.split(",") if n]
    said, start = {}, {"python": [a.python, str(HERE / "tasks.py")]}
    with tempfile.TemporaryDirectory() as folder:
        for who, tool in (("before", a.before), ("now", a.compiler)):
            if tool:
                start[who] = [folder + "/" + who]
                subprocess.run([tool, "build", str(HERE / "tasks.yus"), "-o", start[who][0], "--profile=v3"], check=True, stdout=subprocess.DEVNULL)
        turns = {who: [] for who in start}
        for _ in range(3):
            for who in start:
                out = subprocess.run(start[who] + [str(a.runs)] + names, check=True, capture_output=True, text=True).stdout
                turns[who].append({l.split()[0]: l.split()[1:] for l in out.splitlines()})
        for who in start:
            said[who] = {n: sorted((t[n] for t in turns[who]), key=lambda r: float(r[0]))[1] for n in turns[who][0]}
    print("| Task | " + ("before, ms | " if a.before else "") + "YumiScript, ms | Python, ms | YumiScript / Python |")
    print("|---|" + ("---|" if a.before else "") + "---|---|---|")
    for name, (ms, answer) in said["now"].items():
        py = said["python"][name]
        row = [name] + ([said["before"][name][0]] if a.before else []) + [ms, py[0], "%.2f" % (float(ms) / float(py[0]))]
        print("| " + " | ".join(row) + " |" + ("" if answer == py[1] else "  ANOTHER ANSWER"))
    if a.json: Path(a.json).write_text(json.dumps(said, indent=1))


main()

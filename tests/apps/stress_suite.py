"""Stress driver for tests/apps: runs the whole suite (or a -k selection) N times under CPU burners and reports the failure rate.

  python3 tests/apps/stress_suite.py --runs 20 --burners 4                  # whole suite
  python3 tests/apps/stress_suite.py --runs 30 --burners 4 -k telegram      # a selection (unittest -k patterns, repeatable)
  APPS_TEST_FIXED_TOKEN=1 python3 tests/apps/stress_suite.py ...            # the behaviour before the fake-Telegram token fix
Every failing run's output is appended to --log (default /tmp/apps_stress.log).  Exit status 1 when any run failed.
Burners are `python3 -c "while True: pass"` children, killed at the end; the machine is shared, so treat rates as relative, not absolute."""
import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--burners", type=int, default=4)
    ap.add_argument("--log", default="/tmp/apps_stress.log")
    ap.add_argument("-k", action="append", default=[])
    ap.add_argument("-p", default="test*.py")
    args = ap.parse_args()
    burners = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(args.burners)]
    failed = 0
    cmd = [sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", "discover", "-s", str(ROOT / "tests" / "apps"), "-p", args.p]
    for k in args.k:
        cmd += ["-k", k]
    try:
        for i in range(1, args.runs + 1):
            t = time.time()
            r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
            tail = [l for l in r.stderr.splitlines() if l.startswith(("Ran ", "OK", "FAILED"))]
            names = [l for l in r.stderr.splitlines() if l.startswith(("FAIL:", "ERROR:"))]
            status = "ok" if r.returncode == 0 else "FAILED"
            if r.returncode != 0:
                failed += 1
                with open(args.log, "a") as f:
                    f.write("=== run %d ===\n%s\n" % (i, r.stderr))
            print("run %d/%d %s %.0fs %s %s" % (i, args.runs, status, time.time() - t, " ".join(tail[:1]), "; ".join(names)), flush=True)
    finally:
        for b in burners:
            b.send_signal(signal.SIGKILL)
            b.wait()
    print("failed runs: %d of %d (burners: %d)" % (failed, args.runs, args.burners))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

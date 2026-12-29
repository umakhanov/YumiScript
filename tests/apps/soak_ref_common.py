"""Shared parts of the soak scripts of the reference applications (tests/apps/soak_ref_chat.py, soak_ref_tgbot.py, soak_ref_miniapp.py).

A soak run starts the native program, drives a mixed load against it from Python worker threads for N minutes, samples the program's memory (VmRSS) and open file
descriptors every few seconds, and prints one JSON report.  The exit code is 0 only if there were no errors, the program stayed alive to the end, stopped cleanly on SIGTERM
and the open descriptors did not grow.  Python here is only the load generator and the meter: the applications themselves are YumiScript programs.
Only the standard library is needed.  The results are not committed anywhere (they depend on the machine); the script is.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time

URL_LINE = re.compile(r"^https?://127\.0\.0\.1:(\d+)\s*$")


class Program:
    """The program under test: started with args/env, ready on its first `http://127.0.0.1:PORT` line (ready="url") or on a given line (e.g. "READY")."""

    def __init__(self, binary, args, env, ready="url", timeout=60):
        self.binary = binary
        self.lines = []
        self.port = None
        self.ready = ready
        full = dict(os.environ)
        full.update(env)
        self.proc = subprocess.Popen([binary] + [str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=full)
        self.event = threading.Event()
        threading.Thread(target=self.pump, daemon=True).start()
        if not self.event.wait(timeout) or self.proc.poll() is not None:
            self.proc.kill()
            raise SystemExit("the program did not start: " + " | ".join(self.lines[-5:]))

    def pump(self):
        for line in self.proc.stdout:
            self.lines.append(line.rstrip("\n"))
            m = URL_LINE.match(line)
            if self.ready == "url" and m:
                self.port = int(m.group(1))
                self.event.set()
            elif self.ready != "url" and line.strip() == self.ready:
                self.event.set()
        self.event.set()

    def alive(self):
        return self.proc.poll() is None

    def rss_kb(self):
        try:
            with open("/proc/%d/status" % self.proc.pid) as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1])
        except OSError:
            pass
        return 0

    def fds(self):
        try:
            return len(os.listdir("/proc/%d/fd" % self.proc.pid))
        except OSError:
            return 0

    def stop(self):
        """SIGTERM, wait; returns the exit code (None if it had to be killed)."""
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
                return None
        return self.proc.returncode


class Stats:
    """Thread-safe counters and the first few error messages."""

    def __init__(self):
        self.lock = threading.Lock()
        self.ops = {}
        self.errors = {}
        self.samples = []

    def ok(self, name, n=1):
        with self.lock:
            self.ops[name] = self.ops.get(name, 0) + n

    def fail(self, name, text):
        with self.lock:
            e = self.errors.setdefault(name, {"count": 0, "first": []})
            e["count"] += 1
            if len(e["first"]) < 3:
                e["first"].append(str(text)[:300])

    def total_errors(self):
        with self.lock:
            return sum(e["count"] for e in self.errors.values())


def parse_args(description, extra=None):
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--binary", required=True, help="the built native program of the application")
    ap.add_argument("--minutes", type=float, default=10.0, help="length of the run (default 10; the long run is --minutes 60)")
    ap.add_argument("--sample", type=float, default=10.0, help="seconds between memory samples")
    ap.add_argument("--workdir", default=None, help="directory for the database (default: a new temporary one)")
    ap.add_argument("--json", default=None, help="also write the report to this file")
    if extra:
        extra(ap)
    return ap.parse_args()


def run_workers(stats, seconds, workers):
    """workers: list of (name, function(stop_event, stats)).  Runs them in threads until the time is over; a worker that raises is an error, not the end of the run."""
    stop = threading.Event()
    threads = []

    def wrap(name, fn):
        def body():
            while not stop.is_set():
                try:
                    fn(stop, stats)
                except Exception as e:                      # the worker restarts: the error is counted
                    stats.fail(name + ".crash", repr(e))
                    time.sleep(.2)
        return body

    for name, fn in workers:
        t = threading.Thread(target=wrap(name, fn), daemon=True)
        t.start()
        threads.append(t)
    return stop, threads


def soak(prog, stats, seconds, sample, workers, secrets=(), extra_check=None, allowed_log=None):
    """Runs the workers for `seconds` while sampling the program; returns the report dict and the exit code."""
    began = time.monotonic()
    idle_fds = prog.fds()                       # before any client: the program's own descriptors (listener, database, helper pipes)
    idle_rss = prog.rss_kb()
    stop, threads = run_workers(stats, seconds, workers)
    series = []
    died = None
    next_sample = began
    while time.monotonic() - began < seconds:
        now = time.monotonic()
        if now >= next_sample:
            series.append({"t": round(now - began), "rss_kb": prog.rss_kb(), "fds": prog.fds()})
            next_sample = now + sample
        if not prog.alive():
            died = "the program died during the run (rc=%s)" % prog.proc.returncode
            break
        time.sleep(.5)
    series.append({"t": round(time.monotonic() - began), "rss_kb": prog.rss_kb(), "fds": prog.fds()})
    stop.set()
    for t in threads:
        t.join(timeout=15)
    time.sleep(4)                                # all clients are gone: the server closes what is left
    after_fds = prog.fds()
    after_rss = prog.rss_kb()
    extra = extra_check() if extra_check else {}
    rc = prog.stop()
    problems = []
    if died:
        problems.append(died)
    if rc != 0:
        problems.append("exit code on SIGTERM: %r" % (rc,))
    log = "\n".join(prog.lines)
    for s in secrets:
        if s and s in log:
            problems.append("a secret appears in the output of the program")
    bad_lines = [l for l in prog.lines if re.search(r"error|panic|traceback|exception", l, re.I) and not (allowed_log and re.search(allowed_log, l))]
    if bad_lines:
        problems.append("%d suspicious output lines: %r" % (len(bad_lines), bad_lines[:3]))
    if stats.total_errors():
        problems.append("%d client-side errors" % stats.total_errors())
    first, last = series[0], series[-1]
    # "growth" is measured from the one-minute point (or the third sample), so that warming up (page cache, allocator, connection pools) is not counted
    base = next((s for s in series if s["t"] >= 60), series[min(2, len(series) - 1)])
    peak = max(s["rss_kb"] for s in series)
    if after_fds > idle_fds + 5:
        problems.append("descriptors left open after the load: %d before, %d after" % (idle_fds, after_fds))
    report = {
        "seconds": round(time.monotonic() - began), "ops": dict(sorted(stats.ops.items())), "errors": stats.errors,
        "rss_kb": {"first": first["rss_kb"], "at_baseline": base["rss_kb"], "peak": peak, "last": last["rss_kb"], "growth_since_baseline": last["rss_kb"] - base["rss_kb"]},
        "fds": {"idle_before": idle_fds, "at_baseline": base["fds"], "under_load_last": last["fds"], "after_load": after_fds},
        "rss_idle_before_kb": idle_rss, "rss_after_load_kb": after_rss,
        "baseline_at_s": base["t"], "series": ["t=%ds rss=%dkB fds=%d" % (p["t"], p["rss_kb"], p["fds"]) for p in (series[:: max(1, len(series) // 12)] + ([series[-1]] if len(series) > 12 else []))],
        "exit_code_on_sigterm": rc, "problems": problems,
    }
    report.update(extra)
    return report, (0 if not problems else 1)


def finish(report, rc, path=None):
    text = json.dumps(report, indent=1, sort_keys=True)
    print(text)
    if path:
        with open(path, "w") as f:
            f.write(text + "\n")
    print("SOAK %s: %s" % ("PASSED" if rc == 0 else "FAILED", "; ".join(report["problems"]) or "no errors, no descriptor growth"))
    sys.exit(rc)

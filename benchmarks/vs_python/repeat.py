"""Repeated, interleaved benchmark: YumiScript (1/2/4 workers) vs FastAPI+Uvicorn (1/2/4 workers), and YumiScript bot vs aiogram.

Each repeat runs every variant once, in a different rotating order, so a slow minute on the machine does not favour
one variant. Reported per variant over the repeats: median, min and max. Metrics: start-up, memory (PSS = shared pages
counted once, so forked workers are not double counted; RSS too), CPU (CPU seconds of the whole process tree per 1000
requests and as % of one core), throughput, p50/p95/p99. The load generator is a small Go program (loadgen/) so it
does not become the bottleneck; it still shares the same cores as the server, which is stated in the report.
Usage: python repeat.py --repeats 5 [--seconds 5] [--connections 32] [--out results_repeat.json] [--only http|bot]
"""
import argparse
import json
import os
from pathlib import Path
import platform
import random
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
_argv, sys.argv = sys.argv, [sys.argv[0]]
import run as base  # noqa: E402  (helpers for the bot benchmark and the fake Telegram server)
sys.argv = _argv

YUMISCRIPT = [sys.executable, str(ROOT / "yumiscript.py")]
VENV_PY = os.environ.get("BENCH_VENV_PYTHON", "/tmp/benchvenv/bin/python")
LOADGEN = os.environ.get("LOADGEN", "/tmp/loadgen")
TICKS = os.sysconf("SC_CLK_TCK")


def tree(pid):
    found, stack = [], [pid]
    while stack:
        current = stack.pop()
        found.append(current)
        try:
            stack.extend(int(c) for c in Path(f"/proc/{current}/task/{current}/children").read_text().split())
        except OSError:
            pass
    return found


def memory(pid):
    pss = rss = 0.0
    for p in tree(pid):
        try:
            for row in Path(f"/proc/{p}/smaps_rollup").read_text().splitlines():
                if row.startswith("Pss:"):
                    pss += int(row.split()[1])
                elif row.startswith("Rss:"):
                    rss += int(row.split()[1])
        except OSError:
            pass
    return round(pss / 1024, 1), round(rss / 1024, 1)


def cpu_seconds(pid):
    total = 0.0
    for p in tree(pid):
        try:
            fields = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
            total += (int(fields[11]) + int(fields[12])) / TICKS
        except (OSError, IndexError):
            pass
    return total


def settle(pid, limit=40):
    """Wait until the process tree stops using CPU (all workers imported and listening); return seconds waited."""
    began, last, stable = time.perf_counter(), cpu_seconds(pid), 0
    while time.perf_counter() - began < limit:
        time.sleep(0.1)
        now = cpu_seconds(pid)
        stable = stable + 1 if now - last < 0.005 else 0
        last = now
        if stable >= 3:
            break
    return time.perf_counter() - began


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def generate(port, method, path, body, connections, seconds):
    cmd = [LOADGEN, "-port", str(port), "-method", method, "-path", path, "-c", str(connections), "-t", str(seconds)]
    if body:
        cmd += ["-body", body]
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)


def http_variants(temp):
    api = HERE / "api_yumiscript"
    fast = HERE / "api_fastapi"
    def yumiscript(workers):
        cmd = YUMISCRIPT + ["run"] + (["--workers", str(workers)] if workers > 1 else [])
        return cmd, api, {"YUMI_WEB_MODE": "production"}, [api / "src/main.yus"]
    def fastapi(workers):
        return [VENV_PY, str(fast / "app.py")], fast, {"BENCH_WORKERS": str(workers)}, [fast / "app.py"]
    out = {"YumiScript dev server": (*(YUMISCRIPT + ["run"], api, {"YUMI_WEB_MODE": "dev"}, [api / "src/main.yus"]),)}
    for n in (1, 2, 4):
        out[f"YumiScript production, {n} worker{'s' if n > 1 else ''}"] = yumiscript(n)
        out[f"FastAPI + Uvicorn, {n} worker{'s' if n > 1 else ''}"] = fastapi(n)
    return out


def bench_http(label, spec, temp, seconds, connections):
    command, cwd, env, files = spec
    port = free_port()
    db = str(temp / f"{abs(hash((label, time.time())))}.sqlite")
    full = {**os.environ, **env, "YUMI_PORT": str(port), "YUMI_DB": db, "PYTHONUNBUFFERED": "1"}
    started = time.perf_counter()
    child = subprocess.Popen(command, cwd=cwd, env=full, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base.wait_port(port, 60)
        startup = (time.perf_counter() - started) * 1000
        import urllib.request as u
        # every worker must be up before measuring: wait until the whole tree is idle again
        settle(child.pid)
        ready = (time.perf_counter() - started) * 1000
        for index in range(20):
            req = u.Request(f"http://127.0.0.1:{port}/items", data=json.dumps({"title": f"item {index}"}).encode(),
                            headers={"Content-Type": "application/json"}, method="POST")
            assert u.urlopen(req, timeout=10).status == 201
        assert json.loads(u.urlopen(f"http://127.0.0.1:{port}/items/3", timeout=10).read())["title"] == "item 2"
        bad = u.Request(f"http://127.0.0.1:{port}/items", data=b'{"title": ""}', headers={"Content-Type": "application/json"}, method="POST")
        try:
            u.urlopen(bad, timeout=10)
            raise AssertionError("empty title accepted")
        except u.HTTPError as exc:
            assert exc.code in (400, 422), exc.code
        idle_pss, idle_rss = memory(child.pid)
        result = {"label": label, "lines": base.lines(*files), "startup_ms": round(startup), "ready_all_workers_ms": round(ready - 300), "idle_pss_mb": idle_pss, "idle_rss_mb": idle_rss,
                  "processes": len(tree(child.pid))}
        for name, (method, path, body) in {"GET /health": ("GET", "/health", ""), "GET /items/3": ("GET", "/items/3", ""),
                                            "GET /items (20 rows)": ("GET", "/items", ""), "POST /items": ("POST", "/items", '{"title":"bench"}')}.items():
            generate(port, method, path, body, connections, 1)  # warm-up, not reported
            before = cpu_seconds(child.pid)
            run = generate(port, method, path, body, connections, seconds)
            used = cpu_seconds(child.pid) - before
            run["cpu_pct_of_one_core"] = round(used / seconds * 100)
            run["cpu_ms_per_request"] = round(used * 1000 / max(run["requests"], 1), 3)
            result[name] = run
        result["loaded_pss_mb"], result["loaded_rss_mb"] = memory(child.pid)
        return result
    finally:
        base.stop(child)


def bot_variants():
    bot = HERE / "bot_yumiscript"
    aio = HERE / "bot_aiogram" / "bot.py"
    return {"YumiScript bot (4 threads)": (base.YUMISCRIPT + ["run"], bot, {}, [bot / "src/main.yus"], 0),
            "YumiScript bot (1 thread)": (base.YUMISCRIPT + ["run"], bot, {"BENCH_WORKERS": "1"}, [bot / "src/main.yus"], 0),
            "aiogram 3": ([VENV_PY, str(aio)], HERE / "bot_aiogram", {}, [aio], 1)}


def summarize(runs, path):
    """Median/min/max of a numeric field over the repeats."""
    values = [functools_get(r, path) for r in runs]
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def functools_get(data, path):
    for key in path:
        data = data[key]
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--seconds", type=float, default=5)
    ap.add_argument("--connections", type=int, default=32)
    ap.add_argument("--out", default=str(HERE / "results_repeat.json"))
    ap.add_argument("--only", choices=("http", "bot"))
    opts = ap.parse_args()
    if opts.repeats < 5:
        print("warning: fewer than 5 repeats", file=sys.stderr)
    temp = Path(tempfile.mkdtemp(prefix="yumiscript-bench-"))
    version = subprocess.run([*YUMISCRIPT, "version"], capture_output=True, text=True).stdout.strip()
    pkg_version = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from yumiscript_core.version import VERSION; print(VERSION)", str(ROOT)],
                                 capture_output=True, text=True).stdout.strip()
    assert pkg_version and pkg_version in version, f"benchmarks would report {version!r} but the code under test is {pkg_version!r}"
    libs = subprocess.run([VENV_PY, "-c", "import fastapi,uvicorn,aiogram,pydantic;print(fastapi.__version__,uvicorn.__version__,aiogram.__version__,pydantic.VERSION)"],
                          capture_output=True, text=True).stdout.split()
    go = subprocess.run(["go", "version"], capture_output=True, text=True).stdout.strip()
    meta = {"yumiscript_version_tested": version, "yumiscript_code_version": pkg_version, "cpu_count": os.cpu_count(), "python": platform.python_version(),
            "platform": platform.platform(), "fastapi/uvicorn/aiogram/pydantic": libs, "load_generator": go + " (benchmarks/vs_python/loadgen)",
            "seconds_per_measurement": opts.seconds, "connections": opts.connections, "repeats": opts.repeats,
            "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    data = {"meta": meta, "http_runs": [], "bot_runs": []}
    rng = random.Random(20261205)
    http = http_variants(temp)
    bots = bot_variants()
    try:
        for repeat in range(opts.repeats):
            if opts.only != "bot":
                order = list(http)
                rng.shuffle(order)
                one = {}
                for label in order:
                    one[label] = bench_http(label, http[label], temp, opts.seconds, opts.connections)
                    print(f"[{repeat + 1}/{opts.repeats}] {label}: " + ", ".join(
                        f"{k} {one[label][k]['rps']:.0f} rps p99 {one[label][k]['p99_ms']:.1f} ms" for k in ("GET /health", "POST /items")), flush=True)
                data["http_runs"].append(one)
            if opts.only != "http":
                order = list(bots)
                rng.shuffle(order)
                one = {}
                for label in order:
                    command, cwd, env, files, deps = bots[label]
                    one[label] = base.bench_bot(label, command, cwd, env, files, deps)
                    print(f"[{repeat + 1}/{opts.repeats}] {label}: {one[label]['updates_per_s']} updates/s, replied={one[label]['all_replied']}", flush=True)
                data["bot_runs"].append(one)
            Path(opts.out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    print("done:", opts.out)


if __name__ == "__main__":
    main()

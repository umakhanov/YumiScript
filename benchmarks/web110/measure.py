"""One process of std.web beside FastAPI (uvicorn, uvloop) and Flask (gunicorn): the same four addresses, the same answers.

    python3 measure.py --python VENV/bin/python [--seconds 4] [--turns 3] [--connections 32] [--before OLD_YUMIC] [--json OUT]

The server has one core (--core), the load generator (Go, ../vs_python/loadgen) two others; the servers take turns, the middle one of the turns counts.  Loopback, no real network."""
import argparse, json, os, signal, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
JOBS = [("GET /health", "GET", "/health", ""), ("GET /items/3", "GET", "/items/3", ""), ("GET /items (20 rows)", "GET", "/items", ""), ("POST /items", "POST", "/items", '{"title":"a new thing"}')]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ask(port, path, body=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body and body.encode(), headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(r, timeout=5) as a:
        return a.status, json.loads(a.read())


def memory(pid):
    """KiB (PSS) of a process and all below it"""
    out, work = 0, [pid]
    while work:
        p = work.pop()
        try:
            out += sum(int(l.split()[1]) for l in open(f"/proc/{p}/smaps_rollup") if l.startswith("Pss:"))
            for t in os.listdir(f"/proc/{p}/task"):
                work += [int(x) for x in open(f"/proc/{p}/task/{t}/children").read().split()]
        except OSError:
            pass
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--python", required=True); p.add_argument("--seconds", type=float, default=4); p.add_argument("--turns", type=int, default=3); p.add_argument("--connections", type=int, default=32)
    p.add_argument("--before"); p.add_argument("--json"); p.add_argument("--core", default="12"); p.add_argument("--load-cores", default="13,14"); p.add_argument("--compiler", default=str(ROOT / "bootstrap/yumic-seed"))
    a = p.parse_args()
    seen = {}
    with tempfile.TemporaryDirectory() as folder:
        load = folder + "/load"
        subprocess.run(["go", "build", "-o", load, "."], cwd=HERE.parent / "vs_python/loadgen", check=True, env=dict(os.environ, GOFLAGS="-mod=mod"))
        servers = {"FastAPI": [a.python, str(HERE / "app_fastapi.py")], "Flask": [a.python, "-m", "gunicorn", "-k", "gthread", "--threads", "8", "--keep-alive", "60", "--log-level", "error", "-b", "127.0.0.1:PORT", "app_flask:app"]}
        for who, tool in (("YumiScript", a.compiler), ("before", a.before)):
            if tool:
                subprocess.run([tool, "build", str(HERE / "app.yus"), "-o", f"{folder}/{who}", "--profile=v3"], check=True, stdout=subprocess.DEVNULL)
                servers[who] = [f"{folder}/{who}"]
        for turn in range(a.turns):
            for who, words in servers.items():
                port, base = free_port(), f"{folder}/{who}{turn}.db"
                env = dict(os.environ, PORT=str(port), DB=base); env.pop("PYTHONPATH", None)
                began = time.monotonic()
                server = subprocess.Popen(["taskset", "-c", a.core] + [w.replace("PORT", str(port)) for w in words], cwd=HERE, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL if who != "YumiScript" else None, start_new_session=True)
                try:
                    while True:
                        try:
                            ask(port, "/health"); break
                        except OSError:
                            if time.monotonic() - began > 20: raise
                            time.sleep(0.005)
                    ready = (time.monotonic() - began) * 1000
                    for i in range(1, 31): assert ask(port, "/items", json.dumps({"title": f"thing {i}"})) == (201, {"id": i, "title": f"thing {i}"}), who
                    assert ask(port, "/items/3")[1] == {"id": 3, "title": "thing 3"}, who
                    assert len(ask(port, "/items")[1]) == 20, who
                    idle = memory(server.pid)
                    for name, method, path, body in JOBS:
                        words_ = ["taskset", "-c", a.load_cores, load, "-port", str(port), "-method", method, "-path", path, "-c", str(a.connections), "-t"]
                        subprocess.run(words_ + ["0.5"] + (["-body", body] if body else []), check=True, capture_output=True)
                        got = json.loads(subprocess.run(words_ + [str(a.seconds)] + (["-body", body] if body else []), check=True, capture_output=True, text=True).stdout)
                        seen.setdefault((who, name), []).append(got)
                    seen.setdefault((who, "start and memory"), []).append({"ready_ms": ready, "idle_kib": idle, "after_kib": memory(server.pid)})
                finally:
                    os.killpg(server.pid, signal.SIGTERM); server.wait()
    def middle(rows, key): return sorted(r[key] for r in rows)[len(rows) // 2]
    print("| | server | requests/s | p50, ms | p95, ms | p99, ms | errors |\n|---|---|---|---|---|---|---|")
    for name, *_ in JOBS:
        for who in servers:
            r = seen[who, name]; print(f"| {name} | {who} | {middle(r, 'rps'):.0f} | " + " | ".join(f"{middle(r, k):.2f}" for k in ("p50_ms", "p95_ms", "p99_ms")) + f" | {sum(x['errors'] for x in r)} |")
    print("\n| server | answers after, ms | memory idle, MiB | after the load, MiB |\n|---|---|---|---|")
    for who in servers:
        r = seen[who, "start and memory"]; print(f"| {who} | {middle(r, 'ready_ms'):.0f} | {middle(r, 'idle_kib') / 1024:.1f} | {middle(r, 'after_kib') / 1024:.1f} |")
    if a.json: Path(a.json).write_text(json.dumps([{"server": w, "job": j, "turns": t} for (w, j), t in seen.items()], indent=1))


main()

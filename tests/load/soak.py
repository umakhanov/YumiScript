#!/usr/bin/env python3
"""Long load ("soak") test of a YumiScript HTTP server in an isolated loopback environment (standard library only).

    python3 tests/load/soak.py --exe PATH [--args "--port 0"] --minutes 60 [--clients 40] [--out DIR]

The server is started in a fresh temporary directory with an empty environment (plus YUMI_HELPER_DIR when given), on 127.0.0.1;
it must print "PORT n" (or listen on --port).  For the whole run:
  * `--clients` well-behaved clients do a random mix of the notes API (create, list, get, update, delete), static files and 404s;
  * hostile clients: slow-header connections (one byte every 2 s), malformed request lines and headers, a head over 16 KiB, conflicting
    Content-Length / Transfer-Encoding, bodies over the limit, connections that vanish mid-request;
  * every 30 s: the server's resident memory (VmRSS of the process and its children), open descriptors, threads, requests, errors and
    latency percentiles of the well-behaved requests.
Verdict (report.json, exit status): PASS when the server stayed alive, well-behaved requests succeeded >= 99.9 % (answers 2xx/4xx as the
API defines; 5xx, resets and timeouts count as failures), and memory and descriptors did not grow in the second half of the run beyond
a small bound (RSS +20 %, descriptors +32).
"""
import argparse, asyncio, json, os, random, re, signal, subprocess, sys, tempfile, time
from pathlib import Path

def proc_tree(pid):
    kids = {}
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                ppid = int(open("/proc/%s/stat" % p).read().rsplit(")", 1)[1].split()[1])
                kids.setdefault(ppid, []).append(int(p))
            except Exception:
                pass
    out, todo = [], [pid]
    while todo:
        x = todo.pop()
        out.append(x)
        todo.extend(kids.get(x, []))
    return out

def sample(pid):
    rss = fds = thr = 0
    for p in proc_tree(pid):
        try:
            st = open("/proc/%d/status" % p).read()
            rss += int(re.search(r"VmRSS:\s+(\d+)", st).group(1))
            thr += int(re.search(r"Threads:\s+(\d+)", st).group(1))
            fds += len(os.listdir("/proc/%d/fd" % p))
        except Exception:
            pass
    return rss, fds, thr

class Stats:
    def __init__(self):
        self.ok = self.fail = self.hostile = self.hostile_bad = 0
        self.lat = []
        self.fail_kinds = {}

async def request(port, method, path, body=None, timeout=15):
    data = b"" if body is None else json.dumps(body).encode()
    head = "%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (method, path, port, len(data))
    r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout)
    try:
        w.write(head.encode() + data)
        await w.drain()
        raw = await asyncio.wait_for(r.read(), timeout)
    finally:
        w.close()
    m = re.match(rb"HTTP/1\.[01] (\d{3})", raw)
    if not m:
        raise RuntimeError("no status line")
    status = int(m.group(1))
    body = raw.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in raw else b""
    return status, body

async def good_client(port, st, stop, rnd):
    mine = []
    while not stop.is_set():
        t = time.time()
        try:
            x = rnd.random()
            if len(mine) >= 30 and x < 0.25:
                x = 0.75          # a bounded data set: past 30 notes a create becomes a delete, so memory may not grow with the data
            if x < 0.25 or not mine:
                s, b = await request(port, "POST", "/api/notes", {"title": "t%d" % rnd.randint(0, 10**9), "body": "b" * rnd.randint(0, 3000)})
                ok = s == 201
                if ok:
                    try:
                        mine.append(json.loads(b)["id"])
                    except Exception:
                        ok = False
            elif x < 0.45:
                s, b = await request(port, "GET", "/api/notes?limit=20&offset=%d" % rnd.randint(0, 50))
                ok = s == 200
            elif x < 0.6:
                s, b = await request(port, "GET", "/api/notes/%d" % rnd.choice(mine))
                ok = s in (200, 404)
            elif x < 0.7:
                s, b = await request(port, "PATCH", "/api/notes/%d" % rnd.choice(mine), {"body": "u" * rnd.randint(0, 500)})
                ok = s in (200, 404)
            elif x < 0.8:
                nid = mine.pop(rnd.randrange(len(mine)))
                s, b = await request(port, "DELETE", "/api/notes/%d" % nid)
                ok = s in (204, 404)
            elif x < 0.9:
                s, b = await request(port, "GET", "/")
                ok = s == 200
            else:
                s, b = await request(port, "GET", "/no/such/page-%d" % rnd.randint(0, 999))
                ok = s == 404
            if ok:
                st.ok += 1
                st.lat.append(time.time() - t)
            else:
                st.fail += 1
                st.fail_kinds["status-%d" % s] = st.fail_kinds.get("status-%d" % s, 0) + 1
        except Exception as e:
            st.fail += 1
            k = type(e).__name__
            st.fail_kinds[k] = st.fail_kinds.get(k, 0) + 1
        if len(mine) > 200:
            mine = mine[-100:]

HOSTILE = [
    b"GARBAGE\r\n\r\n",
    b"GET / HTTP/1.1\r\nHost: x\r\n" + b"X-Big: " + b"a" * 20000 + b"\r\n\r\n",
    b"POST /api/notes HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    b"POST /api/notes HTTP/1.1\r\nHost: x\r\nContent-Length: -1\r\n\r\n",
    b"POST /api/notes HTTP/1.1\r\nHost: x\r\nContent-Length: 2000000\r\n\r\n" + b"x" * 2000000,
    b"GET /" + b"%" * 9000 + b" HTTP/1.1\r\nHost: x\r\n\r\n",
    b"GET /../../../etc/passwd HTTP/1.1\r\nHost: x\r\n\r\n",
    b"GET / HTTP/1.1\r\n" + b"".join(b"H%d: v\r\n" % i for i in range(500)) + b"\r\n",
    b"POST /api/notes HTTP/1.1\r\nHost: x\r\nContent-Length: 30\r\nContent-Type: application/json\r\n\r\n{\"title\": [[[[[[[[[[[[[[[[[",
    b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03" + bytes(range(64)),
]

async def hostile_client(port, st, stop, rnd):
    while not stop.is_set():
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 10)
            payload = rnd.choice(HOSTILE)
            if rnd.random() < 0.2:
                payload = payload[:rnd.randint(1, max(1, len(payload) - 1))]   # vanish mid-request
                w.write(payload)
                await w.drain()
                w.close()
            else:
                w.write(payload)
                await w.drain()
                raw = await asyncio.wait_for(r.read(4096), 15)
                w.close()
                if b"passwd" in payload and b"root:" in raw:
                    st.hostile_bad += 1
                if raw.startswith(b"HTTP/1.1 5"):
                    st.hostile_bad += 1
            st.hostile += 1
        except Exception:
            st.hostile += 1
        await asyncio.sleep(rnd.random() * 0.2)

async def slow_client(port, stop):
    while not stop.is_set():
        try:
            r, w = await asyncio.open_connection("127.0.0.1", port)
            for ch in b"GET / HTTP/1.1\r\nHost: x\r\n":
                if stop.is_set():
                    break
                w.write(bytes([ch]))
                await w.drain()
                await asyncio.sleep(2)
            w.close()
        except Exception:
            await asyncio.sleep(1)

async def run(a):
    work = Path(tempfile.mkdtemp(prefix="soak_"))
    env = {"PATH": "/usr/bin:/bin"}
    if a.helpers:
        env["YUMI_HELPER_DIR"] = a.helpers
    for k in ("YUMI_HEAP_CHECK",):
        if os.environ.get(k):
            env[k] = os.environ[k]
    if a.public:
        os.symlink(a.public, work / "public")
    import shlex
    proc = subprocess.Popen([a.exe] + shlex.split(a.args), cwd=str(work), env=env, stdout=subprocess.PIPE, stderr=open(work / "server.err", "wb"),
                            preexec_fn=lambda: (signal.signal(signal.SIGINT, signal.SIG_DFL), os.setsid()))
    port = a.port
    if port:
        for _ in range(100):
            try:
                _r, _w = await asyncio.open_connection("127.0.0.1", port)
                _w.close()
                break
            except OSError:
                await asyncio.sleep(0.1)
    else:
        line = proc.stdout.readline().decode()
        port = int(line.split()[1])
    st, stop = Stats(), asyncio.Event()
    rnd = random.Random(a.seed)
    tasks = [asyncio.create_task(good_client(port, st, stop, random.Random(rnd.random()))) for _ in range(a.clients)]
    tasks += [asyncio.create_task(hostile_client(port, st, stop, random.Random(rnd.random()))) for _ in range(a.hostile)]
    tasks += [asyncio.create_task(slow_client(port, stop)) for _ in range(a.slow)]
    samples = []
    t0 = time.time()
    end = t0 + a.minutes * 60
    alive = True
    while time.time() < end:
        await asyncio.sleep(30)
        if proc.poll() is not None:
            alive = False
            break
        rss, fds, thr = sample(proc.pid)
        lat = sorted(st.lat[-5000:])
        samples.append({"t": round(time.time() - t0), "rss_kb": rss, "fds": fds, "threads": thr, "ok": st.ok, "fail": st.fail, "hostile": st.hostile,
                        "p50_ms": round(1000 * lat[len(lat) // 2], 1) if lat else None, "p99_ms": round(1000 * lat[int(len(lat) * 0.99)], 1) if lat else None})
        print(json.dumps(samples[-1]), flush=True)
    stop.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
    exit_status = proc.returncode
    half = [s for s in samples if s["t"] >= a.minutes * 30]
    rss_growth = (half[-1]["rss_kb"] / max(1, half[0]["rss_kb"]) - 1) if len(half) > 1 else None
    fd_growth = (half[-1]["fds"] - half[0]["fds"]) if len(half) > 1 else None
    total = st.ok + st.fail
    rate = st.ok / total if total else 0
    verdict = alive and rate >= 0.999 and st.hostile_bad == 0 and rss_growth is not None and rss_growth <= 0.20 and fd_growth <= 32
    rep = {"exe": a.exe, "minutes": a.minutes, "alive": alive, "exit_status_after_sigterm": exit_status, "requests_ok": st.ok, "requests_failed": st.fail,
           "success_rate": round(rate, 6), "failure_kinds": st.fail_kinds, "hostile_connections": st.hostile, "hostile_bad_answers": st.hostile_bad,
           "rss_growth_second_half": rss_growth, "fd_growth_second_half": fd_growth, "first": samples[:1], "last": samples[-1:],
           "server_stderr_tail": (work / "server.err").read_bytes()[-1500:].decode("utf-8", "replace"), "verdict": "PASS" if verdict else "FAIL",
           "samples": samples}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, indent=1))
    print("VERDICT", rep["verdict"], json.dumps({k: rep[k] for k in ("alive", "requests_ok", "requests_failed", "success_rate", "hostile_connections",
                                                                        "hostile_bad_answers", "rss_growth_second_half", "fd_growth_second_half")}))
    return 0 if verdict else 1

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--exe", required=True); ap.add_argument("--args", default="", help="arguments of the server, one string (split like a shell)"); ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--minutes", type=float, default=60); ap.add_argument("--clients", type=int, default=40); ap.add_argument("--hostile", type=int, default=4)
    ap.add_argument("--slow", type=int, default=6); ap.add_argument("--helpers"); ap.add_argument("--public"); ap.add_argument("--out", default="soak-out")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    return asyncio.run(run(a))

if __name__ == "__main__":
    sys.exit(main())

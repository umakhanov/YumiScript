#!/usr/bin/env python3
"""H4: many simultaneous connections (standard library only; the server is a YumiScript program, see conns_server.yus).

    python3 tests/load/conns.py --exe PATH --idle 1000 [--active 20] [--seconds 20] [--max-conns N] [--out FILE]

Starts the server on 127.0.0.1 (empty environment), then:
  1. opens --idle connections ("quiet clients"), each does one GET /ping on keep-alive and then stays silent;
  2. while they are held, --active clients send GET /ping one after another for --seconds; latencies are recorded;
  3. the server's resident memory (VmRSS) is read before the connections, after they are open and at the end; descriptors too.
Verdict fields: opened / refused counts, p50 / p99 / max latency of the active clients (ms), requests per second, memory per idle
connection (KiB).  The script does not judge; the goals of stage H (linear memory, p99 < 200 ms on loopback) are in docs/stages/H_PLAN.md.
"""
import argparse, asyncio, json, os, re, resource, signal, subprocess, sys, time, tempfile

def vmrss(pid):
    return int(re.search(r"VmRSS:\s+(\d+)", open("/proc/%d/status" % pid).read()).group(1))

def nfds(pid):
    return len(os.listdir("/proc/%d/fd" % pid))

REQ = b""   # set in main: the Host header carries the port (std.web checks it)

async def one(reader, writer):
    t = time.perf_counter()
    writer.write(REQ)
    await writer.drain()
    head = await reader.readuntil(b"\r\n\r\n")
    m = re.search(rb"[Cc]ontent-[Ll]ength: (\d+)", head)
    if m:
        await reader.readexactly(int(m.group(1)))
    return head[:12], (time.perf_counter() - t) * 1000

async def open_idle(port, n, conc, stats, holders):
    sem = asyncio.Semaphore(conc)
    async def go(i):
        async with sem:
            try:
                r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 30)
                status, _ = await asyncio.wait_for(one(r, w), 30)
                if status.startswith(b"HTTP/1.1 200"):
                    stats["opened"] += 1
                    holders.append(w)
                else:
                    stats["refused"] += 1
                    w.close()
            except Exception:
                stats["failed"] += 1
    await asyncio.gather(*(go(i) for i in range(n)))

async def active(port, seconds, lat, errs):
    try:
        r, w = await asyncio.open_connection("127.0.0.1", port)
    except Exception:
        errs.append("connect")
        return
    end = time.time() + seconds
    while time.time() < end:
        try:
            st, ms = await asyncio.wait_for(one(r, w), 30)
            if st.startswith(b"HTTP/1.1 200"):
                lat.append(ms)
            else:
                errs.append(st.decode(errors="replace"))
        except Exception as e:
            errs.append(type(e).__name__)
            return
    w.close()

def pct(a, p):
    if not a:
        return None
    a = sorted(a)
    return a[min(len(a) - 1, int(len(a) * p / 100))]

async def main_async(a, port, pid):
    global REQ
    REQ = b"GET /ping HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % port
    res = {"idle_requested": a.idle, "active": a.active, "max_conns": a.max_conns}
    res["rss_start_kb"] = vmrss(pid)
    stats = {"opened": 0, "refused": 0, "failed": 0}
    holders = []
    t0 = time.time()
    await open_idle(port, a.idle, a.conc, stats, holders)
    res["open_seconds"] = round(time.time() - t0, 2)
    res.update(stats)
    await asyncio.sleep(1)
    res["rss_idle_kb"] = vmrss(pid)
    res["fds_idle"] = nfds(pid)
    lat, errs = [], []
    t1 = time.time()
    await asyncio.gather(*(active(port, a.seconds, lat, errs) for _ in range(a.active)))
    el = time.time() - t1
    res["requests"] = len(lat)
    res["errors"] = len(errs)
    res["error_kinds"] = sorted(set(errs))[:5]
    res["rps"] = round(len(lat) / el, 1)
    res["p50_ms"] = pct(lat, 50)
    res["p99_ms"] = pct(lat, 99)
    res["max_ms"] = max(lat) if lat else None
    res["rss_end_kb"] = vmrss(pid)
    res["kb_per_idle_conn"] = round((res["rss_idle_kb"] - res["rss_start_kb"]) / max(1, stats["opened"]), 2)
    for w in holders:
        w.close()
    return res

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", required=True)
    ap.add_argument("--idle", type=int, default=1000)
    ap.add_argument("--active", type=int, default=20)
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--max-conns", type=int, default=0, help="server limit; default idle + active + 50")
    ap.add_argument("--conc", type=int, default=100, help="connections opened at the same time")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if not a.max_conns:
        a.max_conns = a.idle + a.active + 50
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(hard, 200000), hard))
    port = a.port or (20000 + os.getpid() % 20000)
    with tempfile.TemporaryDirectory() as d:
        env = {"PATH": "/usr/bin:/bin"}
        srv = subprocess.Popen([a.exe, str(port), str(a.max_conns)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=d)
        try:
            line = srv.stdout.readline().decode()
            if "PORT" not in line and "http://" not in line:
                print("server did not start:", line, file=sys.stderr)
                return 2
            time.sleep(0.3)
            res = asyncio.run(main_async(a, port, srv.pid))
            res["server_alive"] = srv.poll() is None
        finally:
            if srv.poll() is None:
                srv.send_signal(signal.SIGTERM)
                try:
                    srv.wait(10)
                except Exception:
                    srv.kill()
    out = json.dumps(res, indent=1)
    print(out)
    if a.out:
        open(a.out, "w").write(out)
    return 0

if __name__ == "__main__":
    sys.exit(main())

"""Long-running behaviour of the native std.web.serve (one ELF, tests/apps/yus/std_web_app.yus) under a constant mix of well-behaved and hostile clients.

  python3 tests/apps/soak_std_web.py [SECONDS]        (default 60; the round-10 soak ran 660 s, see docs/stages/h.md)
  YUMI_NATIVE_VM=... python3 -m unittest discover -s tests/apps -p test_soak_std_web.py     (the 25-second form inside the suite)

Load, all at once and for the whole duration (threads, loopback): 4 workers send ordinary requests in a loop (GET/POST/404/500 routes, keep-alive and new connections),
2 workers open connections that stay silent, 2 send a head one byte at a time, 1 sends half a body, 1 sends a request and resets the connection (RST) before reading the answer,
1 opens and closes without a byte, 1 keeps 20 idle keep-alive connections that it refreshes now and then.  Every 5 s the server's descriptor count and RSS are sampled from /proc.
Verdict (printed as JSON, nonzero exit when it fails): every ordinary request got the right answer, the process is alive, after the load stops and the connections time out the
descriptor count is back within 3 of the start, and RSS did not keep growing: the mean RSS of the last third of the samples (after a warm-up of a third) is within 4 MiB of the
mean of the middle third.  Not a leak proof: a leak of a few bytes per request would need hours; the numbers are what was measured."""
import http.client
import json
import os
import random
import socket
import statistics
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import appsupport as A

APP = "tests/apps/yus/std_web_app.yus"


def sample(pid):
    fds = len(os.listdir("/proc/%d/fd" % pid))
    rss = 0
    for line in Path("/proc/%d/status" % pid).read_text().splitlines():
        if line.startswith("VmRSS:"):
            rss = int(line.split()[1])
    return fds, rss


def run_soak(seconds, interval=5.0):
    elf = A.build(APP)
    proc = subprocess.Popen([str(elf)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
    line = proc.stdout.readline()
    port = int(line.strip().rsplit(":", 1)[1])
    # The server logs one JSON line to stderr for every failed request (the /boom route); an undrained pipe fills at 64 KiB and the server then blocks in write(2).  Drain both pipes for the whole run.
    drained = {"stdout": 0, "stderr": 0}

    def drain(name, pipe):
        for chunk in iter(lambda: pipe.read(4096), ""):
            drained[name] += len(chunk)

    drainers = [threading.Thread(target=drain, args=(n, p), daemon=True) for n, p in (("stdout", proc.stdout), ("stderr", proc.stderr))]
    for t in drainers:
        t.start()
    stop = threading.Event()
    stats = {"ok": 0, "wrong": [], "errors": [], "hostile": 0}
    lock = threading.Lock()

    def note(key, n=1):
        with lock:
            stats[key] += n

    def wrong(what):
        with lock:
            if len(stats["wrong"]) < 20:
                stats["wrong"].append(what)

    def ordinary(seed):
        rnd = random.Random(seed)
        c = None
        while not stop.is_set():
            try:
                if c is None or rnd.random() < 0.2:
                    if c:
                        c.close()
                    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                kind = rnd.choice(["hello", "item", "post", "missing", "boom"])
                if kind == "hello":
                    c.request("GET", "/hello")
                    r = c.getresponse()
                    ok = r.status == 200 and r.read() == b"hello"
                elif kind == "item":
                    n = rnd.randrange(1000)
                    c.request("GET", "/items/%d?x=%d" % (n, n))
                    r = c.getresponse()
                    d = json.loads(r.read())
                    ok = r.status == 200 and d["id"] == str(n) and d["q"] == {"x": [str(n)]}
                elif kind == "post":
                    name = "n%d" % rnd.randrange(10**6)
                    c.request("POST", "/items", body=json.dumps({"name": name}).encode(), headers={"Content-Type": "application/json"})
                    r = c.getresponse()
                    ok = r.status == 201 and json.loads(r.read()) == {"created": name}
                elif kind == "missing":
                    c.request("GET", "/nosuch/%d" % rnd.randrange(100))
                    r = c.getresponse()
                    r.read()
                    ok = r.status == 404
                else:
                    c.request("GET", "/boom")
                    r = c.getresponse()
                    r.read()
                    ok = r.status == 500
                if ok:
                    note("ok")
                else:
                    wrong((kind, r.status))
                time.sleep(rnd.random() * 0.02)
            except Exception as e:
                if c is not None:
                    try:
                        c.close()
                    except Exception:
                        pass
                with lock:
                    if len(stats["errors"]) < 20:
                        stats["errors"].append(repr(e))
                c = None
                time.sleep(0.1)
        if c is not None:
            c.close()

    def hostile(kind, seed):
        rnd = random.Random(seed)
        keep = []
        while not stop.is_set():
            s = None
            try:
                s = socket.create_connection(("127.0.0.1", port), timeout=15)
                note("hostile")
                if kind == "silent":
                    s.settimeout(1.0)
                    t0 = time.time()
                    try:
                        while time.time() - t0 < 14 and not stop.is_set():
                            if s.recv(100) == b"":
                                break
                    except socket.timeout:
                        pass
                elif kind == "drip":
                    for b in b"GET /hello HTTP/1.1\r\nHost: x\r\nX-Slow: " + b"y" * 200:
                        if stop.is_set():
                            break
                        s.sendall(bytes([b]))
                        time.sleep(0.3)
                elif kind == "halfbody":
                    s.sendall(b"POST /items HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 500\r\n\r\n{\"name\":")
                    s.settimeout(1.0)
                    t0 = time.time()
                    try:
                        while time.time() - t0 < 14 and not stop.is_set():
                            if s.recv(100) == b"":
                                break
                    except socket.timeout:
                        pass
                elif kind == "reset":
                    s.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))      # close() sends RST
                    time.sleep(rnd.random() * 0.01)
                elif kind == "empty":
                    pass
                elif kind == "idle":
                    keep.append(s)
                    s = None
                    if len(keep) > 20:
                        old = keep.pop(0)
                        old.close()
                    for k in list(keep):
                        try:
                            k.sendall(b"GET /hello HTTP/1.1\r\nHost: x\r\n\r\n")
                            k.settimeout(5)
                            k.recv(65536)
                        except Exception:
                            keep.remove(k)
                    time.sleep(1.0)
                time.sleep(rnd.random() * 0.05)
            except Exception:
                time.sleep(0.2)
            finally:
                if s is not None:
                    try:
                        s.close()
                    except Exception:
                        pass
        for k in keep:
            k.close()

    threads = [threading.Thread(target=ordinary, args=(i,), daemon=True) for i in range(4)]
    for kind, n in (("silent", 2), ("drip", 2), ("halfbody", 1), ("reset", 1), ("empty", 1), ("idle", 1)):
        threads += [threading.Thread(target=hostile, args=(kind, 100 + i), daemon=True) for i in range(n)]
    base_fds, base_rss = sample(proc.pid)
    samples = []
    t0 = time.time()
    for t in threads:
        t.start()
    try:
        while time.time() - t0 < seconds and proc.poll() is None:
            time.sleep(interval)
            samples.append((round(time.time() - t0), *sample(proc.pid)))
    finally:
        stop.set()
    alive_during = proc.poll() is None
    for t in threads:
        t.join(30)
    time.sleep(16)                                  # the server's own timeouts (10 s request, 5 s idle) release what the clients abandoned
    fds_after, rss_after = sample(proc.pid) if proc.poll() is None else (-1, -1)
    final_ok = False
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/hello")
        final_ok = c.getresponse().read() == b"hello"
        c.close()
    except Exception:
        pass
    proc.kill()
    proc.wait()
    for t in drainers:
        t.join(5)
    proc.stdout.close()
    proc.stderr.close()
    n = len(samples)
    rss = [s[2] for s in samples]
    mid = rss[n // 3: 2 * n // 3] or rss
    last = rss[2 * n // 3:] or rss
    growth_kb = (statistics.mean(last) - statistics.mean(mid)) if rss else 0
    verdict = {
        "seconds": seconds, "ordinary_ok": stats["ok"], "ordinary_wrong": stats["wrong"], "ordinary_errors": stats["errors"], "hostile_connections": stats["hostile"],
        "alive_during": alive_during, "final_request_ok": final_ok, "fds_start": base_fds, "fds_peak": max([s[1] for s in samples] or [0]), "fds_after_quiesce": fds_after,
        "rss_kb_start": base_rss, "rss_kb_mid_third_mean": round(statistics.mean(mid)) if rss else 0, "rss_kb_last_third_mean": round(statistics.mean(last)) if rss else 0,
        "rss_growth_last_vs_mid_kb": round(growth_kb), "rss_kb_after": rss_after, "server_output_bytes": dict(drained), "samples": samples,
    }
    problems = []
    if stats["wrong"] or stats["errors"]:
        problems.append("ordinary requests failed")
    if stats["ok"] < seconds * 10:
        problems.append("fewer than 10 ordinary requests per second completed (%d)" % stats["ok"])
    if not alive_during or not final_ok:
        problems.append("server not alive or not answering at the end")
    if fds_after > base_fds + 3:
        problems.append("descriptors did not return: %d -> %d" % (base_fds, fds_after))
    if growth_kb > 4096:
        problems.append("RSS kept growing: +%d KiB (last third vs middle third)" % growth_kb)
    verdict["problems"] = problems
    return verdict


if __name__ == "__main__":
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    v = run_soak(secs)
    print(json.dumps(v, indent=1))
    sys.exit(1 if v["problems"] else 0)

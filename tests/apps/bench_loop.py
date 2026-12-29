"""Honest throughput / capacity probe of the single-loop HTTP server (NOT a unit test: the name does not match test*.py; run by hand).
   python3 tests/apps/bench_loop.py            prints a table; every client is a Python process on the SAME machine, so the numbers are a floor for the server and include the client's own CPU cost
Measures: keep-alive requests/s with 1, 2 and 4 client processes; one new connection per request; two server instances side by side (what N ELFs behind a balancer could add);
many idle connections (capacity and the limit behaviour at max_conns); latency percentiles at light load."""
import multiprocessing as mp
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import appsupport as A  # noqa: E402

REQ = b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\n"


def keepalive_worker(port, seconds, q):
    s = socket.create_connection(("127.0.0.1", port))
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    n = 0
    lat = []
    end = time.time() + seconds
    buf = b""
    while time.time() < end:
        t = time.perf_counter()
        s.sendall(REQ)
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += s.recv(4096)
        head, _, rest = buf.partition(b"\r\n\r\n")
        n_body = int([l for l in head.split(b"\r\n") if l.lower().startswith(b"content-length")][0].split(b":")[1])
        while len(rest) < n_body:
            rest += s.recv(4096)
        lat.append(time.perf_counter() - t)
        n += 1
    q.put((n, lat[:: max(1, len(lat) // 2000)]))


def newconn_worker(port, seconds, q):
    n = 0
    end = time.time() + seconds
    while time.time() < end:
        s = socket.create_connection(("127.0.0.1", port))
        s.sendall(b"GET /ok HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        while s.recv(4096):
            pass
        s.close()
        n += 1
    q.put((n, []))


def run(worker, ports, per_port, seconds=4):
    q = mp.Queue()
    ps = [mp.Process(target=worker, args=(p, seconds, q)) for p in ports for _ in range(per_port)]
    t0 = time.time()
    for p in ps:
        p.start()
    res = [q.get() for _ in ps]
    for p in ps:
        p.join()
    took = time.time() - t0
    total = sum(r[0] for r in res)
    lat = sorted(x for r in res for x in r[1])
    return total / took, lat


def pct(lat, p):
    return lat[int(len(lat) * p)] * 1000 if lat else float("nan")


def idle_connections(port, n, max_conns):
    socks = []
    refused = 0
    t0 = time.time()
    for _ in range(n):
        try:
            s = socket.create_connection(("127.0.0.1", port), timeout=5)
            socks.append(s)
        except OSError:
            refused += 1
    ok = 0
    over = 0
    for s in socks:
        s.sendall(REQ)
    for s in socks:
        try:
            data = s.recv(4096)
            if data.startswith(b"HTTP/1.1 200"):
                ok += 1
            elif data.startswith(b"HTTP/1.1 503"):
                over += 1
        except OSError:
            pass
    for s in socks:
        s.close()
    return ok, over, refused, time.time() - t0


def rss_kb(pid):
    with open("/proc/%d/status" % pid) as f:
        for l in f:
            if l.startswith("VmRSS"):
                return int(l.split()[1])


def main():
    elf = A.build("tests/apps/yus/http_loop_server.yus")
    with open("/proc/loadavg") as f:
        print("machine: %d vCPU, load average at start: %s" % (os.cpu_count(), f.read().split()[0]))
    with A.Server(elf, ["0", "max_conns=1000", "timeout_ms=20000", "idle_ms=20000", "max_requests=100000000"]) as s:
        for k in (1, 2, 4):
            rate, lat = run(keepalive_worker, [s.port], k)
            print("keep-alive, %d client process(es): %7.0f req/s   latency p50 %.2f ms p99 %.2f ms" % (k, rate, pct(lat, 0.5), pct(lat, 0.99)))
        rate, _ = run(newconn_worker, [s.port], 2)
        print("new connection per request, 2 clients: %7.0f req/s" % rate)
        print("RSS after the runs: %d MB" % (rss_kb(s.proc.pid) // 1024))
        for n in (100, 400, 900):
            ok, over, refused, took = idle_connections(s.port, n, 1000)
            print("%4d simultaneous connections, one request each: answered %d, 503 %d, refused %d, %.2f s, RSS %d MB" % (n, ok, over, refused, took, rss_kb(s.proc.pid) // 1024))
    with A.Server(elf, ["0"]) as s:
        ok, over, refused, took = idle_connections(s.port, 300, 200)
        print("default limits (max_conns 200), 300 connections: answered %d, 503 %d, refused %d" % (ok, over, refused))
    with A.Server(elf, ["0", "max_requests=100000000"]) as a, A.Server(elf, ["0", "max_requests=100000000"]) as b:
        rate1, _ = run(keepalive_worker, [a.port], 2)
        rate2, _ = run(keepalive_worker, [a.port, b.port], 1)
        print("one server, 2 clients: %7.0f req/s;  two servers, 1 client each: %7.0f req/s (clients share the 2 vCPUs with the servers)" % (rate1, rate2))


if __name__ == "__main__":
    main()

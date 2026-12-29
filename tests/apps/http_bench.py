"""Measure the native HTTP event loop (ecosystem/http) on large bodies and on many small requests: python3 tests/apps/http_bench.py [--json]

Builds tests/apps/yus/http_bench_server.yus natively, then times: POST of 1 / 4 / 16 MiB (bytes and as text), GET of 16 MiB, 2000 keep-alive requests on one connection,
2000 requests with a new connection each.  Prints seconds and MiB/s; the numbers depend on the machine (run before and after a change, on the same machine)."""
import http.client
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import appsupport as A

MIB = 1024 * 1024


def start(max_body=200 * MIB):
    elf = A.build("tests/apps/yus/http_bench_server.yus")
    p = subprocess.Popen([str(elf), "0", str(max_body)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/nonexistent"})
    port = int(p.stdout.readline().split()[1])
    return p, port


def timed(fn):
    t = time.time()
    r = fn()
    return time.time() - t, r


def measure():
    p, port = start()
    out = {}
    try:
        def post(path, size, content_type="application/octet-stream"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
            c.request("POST", path, body=b"a" * size, headers={"Content-Type": content_type})
            r = c.getresponse()
            body = r.read()
            c.close()
            return r.status, body
        for mb in (1, 4, 16):
            s, r = timed(lambda: post("/len", mb * MIB))
            assert r == (200, str(mb * MIB).encode()), r
            out["post_%dMiB_bytes" % mb] = round(s, 3)
            s, r = timed(lambda: post("/text", mb * MIB, "text/plain"))
            assert r[0] == 200, r
            out["post_%dMiB_text" % mb] = round(s, 3)

        def big():
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
            c.request("GET", "/big?n=%d" % (16 * MIB))
            r = c.getresponse()
            n = len(r.read())
            c.close()
            return n
        s, n = timed(big)
        assert n == 16 * MIB, n
        out["get_16MiB"] = round(s, 3)

        def keepalive(n):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            for _ in range(n):
                c.request("GET", "/ok")
                assert c.getresponse().read() == b"ok"
            c.close()
        out["keepalive_2000_requests"] = round(timed(lambda: keepalive(2000))[0], 3)

        def fresh(n):
            for _ in range(n):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
                c.request("GET", "/ok", headers={"Connection": "close"})
                assert c.getresponse().read() == b"ok"
                c.close()
        out["new_connection_2000_requests"] = round(timed(lambda: fresh(2000))[0], 3)
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
        p.stderr.close()
    return out


if __name__ == "__main__":
    result = measure()
    if "--json" in sys.argv:
        print(json.dumps(result))
    else:
        for k, v in result.items():
            print("%-32s %8.3f s" % (k, v))

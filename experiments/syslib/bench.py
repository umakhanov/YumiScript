#!/usr/bin/env python3
"""Latency measurements for docs/SYSLIB_MECHANISM.md (small, sequential; nothing here is a test).

    python3 experiments/syslib/bench.py YUMIC HELPER_DIR     # YUMIC: a v3 compiler with std.process / std.net (see docs)

For each scenario the same native program runs with N = 0 and N large; the per-call cost is (T(N) - T(0)) / N, T measured wall-clock with
perf_counter around the whole process (it includes start-up of the program and, where the program starts one, the helper)."""
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBES = ROOT / "experiments" / "syslib" / "probes"


def build(compiler, name, out):
    done = subprocess.run([compiler, "build", str(PROBES / (name + ".yus")), "-o", str(out), "--profile=v3"], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(done.stderr)
    return str(out)


def wall(argv, repeat=3, **kw):
    best = []
    for _ in range(repeat):
        t = time.perf_counter()
        done = subprocess.run(argv, capture_output=True, text=True, **kw)
        best.append(time.perf_counter() - t)
        if done.returncode:
            raise SystemExit("failed: %s\n%s%s" % (argv, done.stdout, done.stderr))
    return statistics.median(best)


def per_call(label, small, big, n, calls_per_n=1):
    t0, t1 = small(), big()
    us = (t1 - t0) / (n * calls_per_n) * 1e6
    print("%-46s T(0)=%7.1f ms  T(N)=%8.1f ms  N=%-6d  %9.1f us per call" % (label, t0 * 1e3, t1 * 1e3, n, us))


def tls_bench(compiler, helpers, tmp, env):
    """HTTPS GET with a fresh helper + handshake each time against a local TLS server (self-signed certificate made by the openssl CLI)."""
    import http.server
    import ssl
    import threading
    key, cert = tmp / "key.pem", tmp / "cert.pem"
    made = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "2",
                           "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], capture_output=True)
    if made.returncode:
        print("tls bench skipped: openssl certificate generation failed")
        return

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"secure hello"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    demo = build(compiler, "https_demo", tmp / "https_demo")
    port = str(server.server_address[1])
    argv = [demo, os.path.join(helpers, "yhp-tls"), "localhost", port, "/", str(cert)]
    t = wall(argv, repeat=15, env=env)
    out = subprocess.run(argv, capture_output=True, text=True, env=env).stdout.split("\n")
    print("%-46s %7.1f ms per request (helper start + TLS handshake + GET + exit)   [%s | %s]" % ("HTTPS GET through yhp-tls, localhost", t * 1e3, out[0], out[1]))
    server.shutdown()


def main():
    compiler, helpers = sys.argv[1], sys.argv[2]
    tmp = Path(tempfile.mkdtemp(prefix="syslib_bench_"))
    proc = build(compiler, "proc_probe", tmp / "proc_probe")
    net = build(compiler, "net_probe", tmp / "net_probe")
    sq = build(compiler, "sqlite_demo", tmp / "sqlite_demo")
    sqlite_helper = os.path.join(helpers, "yhp-sqlite")
    env = {"PATH": "/usr/bin:/bin"}
    n = 20000
    per_call("pipe round trip (cat, 5-byte line)", lambda: wall([proc, "pipe_rtt", "0"], env=env), lambda: wall([proc, "pipe_rtt", str(n)], env=env), n)
    n = 500
    per_call("spawn + wait of /bin/true", lambda: wall([proc, "spawn_loop", "0"], env=env), lambda: wall([proc, "spawn_loop", str(n)], env=env), n)
    n = 3000

    def sqlite_run(rows):
        db = tmp / "bench.db"
        if db.exists():
            db.unlink()
        return wall([sq, sqlite_helper, str(db), str(rows)], repeat=3, env=env)
    t0 = sqlite_run(0)
    t1 = sqlite_run(n)
    print("%-46s T(0)=%7.1f ms  T(N)=%8.1f ms  N=%-6d  %9.1f us per call" % ("sqlite helper: insert (txn) and select by id", t0 * 1e3, t1 * 1e3, n, (t1 - t0) / (2 * n) * 1e6))
    n = 300
    # an HTTP server in a native program, a native client, a fresh connection per request
    srv = subprocess.Popen([net, "http_server", str(n * 3)], stdout=subprocess.PIPE, text=True, env=env)
    port = srv.stdout.readline().split()[1]
    t0 = wall([net, "bench", "0", port], repeat=1, env=env)
    t1 = wall([net, "bench", str(n), port], repeat=3, env=env)
    srv.wait(timeout=30)
    print("%-46s T(0)=%7.1f ms  T(N)=%8.1f ms  N=%-6d  %9.1f us per call" % ("localhost HTTP GET (native client + server)", t0 * 1e3, t1 * 1e3, n, (t1 - t0) / n * 1e6))
    tls_bench(compiler, helpers, tmp, env)
    t = [wall([sqlite_helper], repeat=1, input="", env=env) for _ in range(1)]
    print("yhp-sqlite start + exit on empty stdin: %.1f ms; helper sizes: %s" % (t[0] * 1e3, ", ".join("%s %d KiB" % (p.name, p.stat().st_size // 1024) for p in sorted(Path(helpers).glob("yhp-*")))))


if __name__ == "__main__":
    main()

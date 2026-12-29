"""Honest YumiScript vs Python comparison: the SAME small HTTP API and the SAME Telegram bot, built twice.

HTTP:  YumiScript (dev threaded server, and production = Uvicorn) vs FastAPI + Uvicorn.  SQLite, no auth, one process each.
Bot:   YumiScript vs aiogram 3, both against the same local fake Telegram server (no real Telegram, no real token).
Measured: lines of code (non-blank, non-comment), files, third-party dependencies, start-up time, throughput,
latency percentiles, memory (RSS). The load generator is Python on the same 2-core machine, so absolute numbers
are lower bounds for fast servers; the relative comparison is what matters. Usage: python run.py [seconds]
"""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
YUMISCRIPT = [sys.executable, str(ROOT / "yumiscript.py")]
VENV_PY = os.environ.get("BENCH_VENV_PYTHON", "/tmp/benchvenv/bin/python")
SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 6.0
CONNECTIONS = 16
TOKEN = "123456:TEST_TOKEN_NOT_REAL"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def lines(*paths):
    total = 0
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if text and not text.startswith("#") and "bench-only" not in text:  # harness-only lines are not the app's code
                total += 1
    return total


def rss_mb(pid):
    """Resident memory of the process and all its children."""
    total, stack = 0, [pid]
    while stack:
        current = stack.pop()
        try:
            for row in Path(f"/proc/{current}/status").read_text().splitlines():
                if row.startswith("VmRSS:"):
                    total += int(row.split()[1])
            children = Path(f"/proc/{current}/task/{current}/children").read_text().split()
            stack.extend(int(c) for c in children)
        except OSError:
            pass
    return total / 1024


def cpu_seconds(pid):
    """CPU time (user+system) of the process and its children, from /proc."""
    total, stack, ticks = 0.0, [pid], os.sysconf("SC_CLK_TCK")
    while stack:
        current = stack.pop()
        try:
            fields = Path(f"/proc/{current}/stat").read_text().rsplit(")", 1)[1].split()
            total += (int(fields[11]) + int(fields[12])) / ticks
            stack.extend(int(c) for c in Path(f"/proc/{current}/task/{current}/children").read_text().split())
        except (OSError, IndexError):
            pass
    return total


def stop(child):
    child.send_signal(signal.SIGTERM)
    try:
        child.wait(10)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


# ------------------------------------------------------------------ HTTP load
async def one_connection(port, request, deadline, latencies, errors, reconnects):
    """Keep-alive when the server allows it; otherwise reconnect (the cost of a new connection is part of the latency)."""
    reader = writer = None
    try:
        while time.perf_counter() < deadline:
            started = time.perf_counter()
            if writer is None:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                reconnects.append(1)
            try:
                writer.write(request)
                head = await reader.readuntil(b"\r\n\r\n")
                length, close = 0, False
                for row in head.split(b"\r\n"):
                    low = row.lower()
                    if low.startswith(b"content-length:"):
                        length = int(row.split(b":")[1])
                    if low.startswith(b"connection:") and b"close" in low:
                        close = True
                if length:
                    await reader.readexactly(length)
                elif close or head.startswith(b"HTTP/1.0"):
                    await reader.read()
            except (asyncio.IncompleteReadError, ConnectionError):
                errors.append(b"connection")
                writer.close()
                writer = None
                continue
            if not (head.startswith(b"HTTP/1.1 200") or head.startswith(b"HTTP/1.1 201") or head.startswith(b"HTTP/1.0 200") or head.startswith(b"HTTP/1.0 201")):
                errors.append(head[:20])
            latencies.append(time.perf_counter() - started)
            if close or head.startswith(b"HTTP/1.0"):
                writer.close()
                writer = None
    finally:
        if writer is not None:
            writer.close()


async def load(port, request):
    latencies, errors, reconnects = [], [], []
    deadline = time.perf_counter() + SECONDS
    await asyncio.gather(*(one_connection(port, request, deadline, latencies, errors, reconnects) for _ in range(CONNECTIONS)))
    latencies.sort()
    pick = lambda q: latencies[min(len(latencies) - 1, int(len(latencies) * q))] * 1000
    return {"rps": round(len(latencies) / SECONDS), "p50_ms": round(pick(.5), 2), "p99_ms": round(pick(.99), 2), "errors": len(errors), "connections_opened": len(reconnects)}


def get(path, port):
    return f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: keep-alive\r\n\r\n".encode()


def post(path, body, port):
    raw = json.dumps(body).encode()
    return (f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\n"
            f"Connection: keep-alive\r\n\r\n").encode() + raw


def wait_port(port, timeout=30):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.01)
    raise RuntimeError("did not start")


def bench_http(label, command, cwd, env, files, deps):
    port = free_port()
    full = {**os.environ, **env, "YUMI_PORT": str(port), "PYTHONUNBUFFERED": "1"}
    started = time.perf_counter()
    child = subprocess.Popen(command, cwd=cwd, env=full, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_port(port)
        startup = (time.perf_counter() - started) * 1000
        # create seed data and verify correctness before measuring anything
        import urllib.request as u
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
        idle = rss_mb(child.pid)
        result = {"label": label, "lines": lines(*files), "files": len(files), "deps": deps, "startup_ms": round(startup), "idle_mb": round(idle, 1)}
        for name, request in (("GET /health", get("/health", port)), ("GET /items/3", get("/items/3", port)),
                              ("GET /items (20 rows)", get("/items", port)), ("POST /items", post("/items", {"title": "bench"}, port))):
            asyncio.run(load(port, request))  # warm-up is not reported
            result[name] = asyncio.run(load(port, request))
        result["loaded_mb"] = round(rss_mb(child.pid), 1)
        return result
    finally:
        stop(child)


# ------------------------------------------------------------------ Telegram fake
def parse_body(content_type, raw):
    """YumiScript sends JSON, aiogram sends multipart/form-data; both are accepted."""
    if "multipart/form-data" in content_type:
        boundary = content_type.split("boundary=")[1].strip('"').encode()
        fields = {}
        for part in raw.split(b"--" + boundary):
            if b'name="' not in part:
                continue
            head, _, value = part.partition(b"\r\n\r\n")
            name = head.split(b'name="')[1].split(b'"')[0].decode()
            text = value[:-2].decode("utf-8", "replace") if value.endswith(b"\r\n") else value.decode("utf-8", "replace")
            fields[name] = int(text) if text.lstrip("-").isdigit() else text
        return fields
    if "x-www-form-urlencoded" in content_type:
        from urllib.parse import parse_qsl
        return {k: int(v) if v.lstrip("-").isdigit() else v for k, v in parse_qsl(raw.decode())}
    return json.loads(raw or b"{}")


class FakeTelegram(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_POST(self):
        method = self.path.rsplit("/", 1)[-1]
        raw_body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = parse_body(self.headers.get("Content-Type", ""), raw_body)
        server = self.server
        if method == "getUpdates":
            with server.lock:
                result = [u for u in server.updates if u["update_id"] >= body.get("offset", 0)][:100]
            if not result:
                time.sleep(0.05)
        elif method == "getMe":
            result = {"id": 123456, "is_bot": True, "first_name": "Bench", "username": "bench_bot",
                      **{name: False for name in ("can_join_groups", "can_read_all_group_messages", "supports_guest_queries",
                                                  "supports_inline_queries", "can_connect_to_business", "has_main_web_app",
                                                  "has_topics_enabled", "allows_users_to_create_topics", "can_manage_bots",
                                                  "supports_join_request_queries", "needs_inline_query_location", "has_topic_sidebar")}}
        elif method == "sendMessage":
            with server.lock:
                server.sent.append((time.perf_counter(), body.get("text")))
                count = len(server.sent)
            result = {"message_id": count, "date": 0, "chat": {"id": body.get("chat_id"), "type": "private"}, "text": body.get("text")}
        else:
            result = True
        raw = json.dumps({"ok": True, "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def updates(n_chats):
    out, number = [], 0
    for chat in range(1, n_chats + 1):
        for text in ("/start", "/profile"):
            number += 1
            out.append({"update_id": number, "message": {"message_id": number, "date": 0, "chat": {"id": chat, "type": "private"},
                                                          "from": {"id": chat, "is_bot": False, "first_name": "U"}, "text": text,
                                                          "entities": [{"type": "bot_command", "offset": 0, "length": len(text)}]}})
    return out


def bench_bot(label, command, cwd, env, files, deps, n_chats=500):
    with ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram) as server:
        server.lock, server.sent = threading.Lock(), []
        server.updates = []
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        full = {**os.environ, **env, "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_API_URL": url, "YUMI_DB": tempfile.mktemp(suffix=".sqlite")}
        started = time.perf_counter()
        child = subprocess.Popen(command, cwd=cwd, env=full, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            # the bot is "up" when it has polled once; then the whole batch appears at once
            while time.perf_counter() - started < 30:
                time.sleep(0.01)
                if os.path.exists(full["YUMI_DB"]) and rss_mb(child.pid) > 10:
                    break
            time.sleep(0.5)
            startup = (time.perf_counter() - started) * 1000
            idle = rss_mb(child.pid)
            batch = updates(n_chats)
            cpu_before = cpu_seconds(child.pid)
            begin = time.perf_counter()
            with server.lock:
                server.updates = batch
            end = begin + 60
            while time.perf_counter() < end and len(server.sent) < len(batch):
                time.sleep(0.01)
            done = len(server.sent)
            cpu_used = cpu_seconds(child.pid) - cpu_before
            finish = server.sent[-1][0] if server.sent else begin
            texts = [t for _, t in server.sent]
            # YumiScript runs one chat's updates in order; aiogram runs them as concurrent tasks, so /profile may beat /start.
            ok = done == len(batch) and texts.count("Hello!") == n_chats
            out_of_order = texts.count("Empty. Send /start.")
            return {"label": label, "lines": lines(*files), "files": len(files), "deps": deps, "startup_ms": round(startup),
                    "idle_mb": round(idle, 1), "loaded_mb": round(rss_mb(child.pid), 1), "updates": len(batch), "replies": done,
                    "all_replied": ok, "cpu_s": round(cpu_used, 2), "profile_before_start": out_of_order, "seconds": round(finish - begin, 2), "updates_per_s": round(done / max(finish - begin, 1e-6))}
        finally:
            stop(child)
            server.shutdown()


def main():
    temp = Path(tempfile.mkdtemp(prefix="yumiscript-bench-"))
    python_version = platform.python_version()
    versions = subprocess.run([VENV_PY, "-c", "import fastapi,uvicorn,aiogram,pydantic,starlette;print(fastapi.__version__,uvicorn.__version__,aiogram.__version__,pydantic.VERSION)"],
                              capture_output=True, text=True).stdout.split()
    yumiscript_version = subprocess.run([*YUMISCRIPT, "version"], capture_output=True, text=True).stdout.strip()
    api_env = {"YUMI_DB": str(temp / "api.sqlite")}
    report = {"machine": {"cpu_count": os.cpu_count(), "python": python_version, "platform": platform.platform(), "yumiscript": yumiscript_version,
                          "fastapi/uvicorn/aiogram/pydantic": versions, "seconds_per_test": SECONDS, "connections": CONNECTIONS},
              "http": [], "bot": []}
    api = HERE / "api_yumiscript"
    fast = HERE / "api_fastapi" / "app.py"
    for label, command, cwd, env, files, deps in (
        ("YumiScript dev server", YUMISCRIPT + ["run"], api, {**api_env, "YUMI_WEB_MODE": "dev"}, [api / "src/main.yus"], 0),
        ("YumiScript production (Uvicorn)", YUMISCRIPT + ["run"], api, {**api_env, "YUMI_WEB_MODE": "production"}, [api / "src/main.yus"], 2),
        ("FastAPI + Uvicorn", [VENV_PY, str(fast)], HERE / "api_fastapi", api_env, [fast], 3),
    ):
        env = {**env, "YUMI_DB": str(temp / (label.split()[0] + str(time.time()) + ".sqlite"))}
        report["http"].append(bench_http(label, command, cwd, env, files, deps))
        print(json.dumps(report["http"][-1], ensure_ascii=False), flush=True)
    bot = HERE / "bot_yumiscript"
    aio = HERE / "bot_aiogram" / "bot.py"
    for label, command, cwd, env, files, deps in (
        ("YumiScript bot (4 workers, send limiter off)", YUMISCRIPT + ["run"], bot, {}, [bot / "src/main.yus"], 0),
        ("YumiScript bot (1 worker, send limiter off)", YUMISCRIPT + ["run"], bot, {"BENCH_WORKERS": "1"}, [bot / "src/main.yus"], 0),
        ("aiogram 3", [VENV_PY, str(aio)], HERE / "bot_aiogram", {}, [aio], 1),
    ):
        report["bot"].append(bench_bot(label, command, cwd, env, files, deps))
        print(json.dumps(report["bot"][-1], ensure_ascii=False), flush=True)
    (HERE / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    main()

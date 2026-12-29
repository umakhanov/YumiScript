"""Production transport: ASGI adapter run by Uvicorn.

The adapter only moves bytes.  Routing, security, validation, streaming and
WebSocket semantics live in apps_web.handle, shared with the dev server."""
import asyncio
import contextlib
from email.message import Message
import importlib.util
import os
import queue
import signal
import threading
import time
from socket import socket, AF_INET, SOCK_STREAM, IPPROTO_TCP, TCP_NODELAY, SOL_SOCKET, SO_REUSEADDR
try:
    from socket import SO_REUSEPORT
except ImportError:  # Windows
    SO_REUSEPORT = None

from . import concurrency, web_ext, workers
from .apps_web import (ClientGone, METHODS, RawRequest, RequestError, body_limit, handle,
                       run_connection, run_stream, stop_server)


def header_message(scope):
    headers = Message()
    for key, value in scope["headers"]:
        headers[key.decode("ascii")] = value.decode("latin-1")
    return headers


class ASGI:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            await self.http(scope, receive, send)
        elif scope["type"] == "websocket":
            await self.websocket(scope, receive, send)
        else:
            raise RuntimeError("unsupported ASGI scope")

    def raw_request(self, scope, headers, body, error=None):
        raw_path = scope.get("raw_path") or scope["path"].encode("utf-8")
        query = scope["query_string"]
        try:
            target = (raw_path + (b"?" + query if query else b"")).decode("ascii")
        except UnicodeDecodeError:
            target, error = "/", error or RequestError(400)
        if len(headers.get_all("Host", [])) != 1:
            error = error or RequestError(400)
        client = (scope.get("client") or ("127.0.0.1", 0))[0]
        return RawRequest(scope.get("method", "GET"), target, headers, bytes(body), client,
                          (scope.get("server") or ("", 0))[1], error)

    async def http(self, scope, receive, send):
        headers = header_message(scope)
        body, error = bytearray(), None
        if scope["method"] not in METHODS:
            error = RequestError(405)
        limit = body_limit(self.app, headers)

        async def collect():
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return "gone"
                body.extend(event.get("body", b""))
                if len(body) > limit:
                    return "large"
                if not event.get("more_body"):
                    return "ok"
        try:
            state = await asyncio.wait_for(collect(), 10)
        except asyncio.TimeoutError:
            state = "slow"
        if state == "gone":
            return
        if state == "large":
            error = error or RequestError(413)
        elif state == "slow":
            error = error or RequestError(408)
        raw = self.raw_request(scope, headers, body if state == "ok" else b"", error)
        result = await asyncio.to_thread(handle, self.app, raw)
        encoded = [(k.lower().encode("ascii"), v.encode("latin-1")) for k, v in result.headers]
        if result.stream is not None:
            await self.stream(result, encoded, receive, send)
            return
        await send({"type": "http.response.start", "status": result.status, "headers": encoded})
        await send({"type": "http.response.body", "body": b"" if raw.method == "HEAD" else result.body})

    async def stream(self, result, encoded, receive, send):
        loop = asyncio.get_running_loop()
        chunks = asyncio.Queue(32)
        gone = threading.Event()

        async def listen():
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    gone.set()
                    while chunks.full():
                        chunks.get_nowait()
                    chunks.put_nowait(None)
                    return

        def sink(data):
            if gone.is_set():
                raise ClientGone()
            try:
                asyncio.run_coroutine_threadsafe(chunks.put(data), loop).result(30)
            except Exception:
                gone.set()
                raise ClientGone() from None

        def produce():
            try:
                run_stream(result, sink, gone)
            finally:
                def finish():
                    while chunks.full():
                        chunks.get_nowait()
                    chunks.put_nowait(None)
                loop.call_soon_threadsafe(finish)

        await send({"type": "http.response.start", "status": result.status, "headers": encoded})
        listener = asyncio.create_task(listen())
        worker = asyncio.create_task(asyncio.to_thread(produce))
        try:
            while True:
                chunk = await chunks.get()
                if chunk is None:
                    break
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            if not gone.is_set():
                await send({"type": "http.response.body", "body": b""})
        finally:
            gone.set()
            listener.cancel()
            await asyncio.gather(worker, listener, return_exceptions=True)

    async def websocket(self, scope, receive, send):
        event = await receive()
        if event["type"] != "websocket.connect":
            return
        headers = header_message(scope)
        if "Upgrade" not in headers:
            headers["Upgrade"] = "websocket"
        scope = {**scope, "method": "GET"}
        result = await asyncio.to_thread(handle, self.app, self.raw_request(scope, headers, b""))
        if not result.ws:
            await send({"type": "websocket.close", "code": 1008})
            return
        extra = [(k.lower().encode("ascii"), v.encode("latin-1")) for k, v in result.headers
                 if k.lower() in ("set-cookie", "x-request-id")]
        await send({"type": "websocket.accept", "headers": extra})
        loop = asyncio.get_running_loop()
        backend = QueueWS(loop, send)

        async def refuse(code):
            backend.closed, backend.open = True, False
            try:
                await send({"type": "websocket.close", "code": code})
            except Exception:
                pass

        async def pump():
            try:
                while True:
                    event = await receive()
                    if event["type"] == "websocket.disconnect":
                        break
                    text = event.get("text")
                    if text is None:
                        await refuse(1003)
                        break
                    if len(text.encode("utf-8")) > web_ext.MAX_WS_MESSAGE:
                        await refuse(1009)
                        break
                    try:
                        backend.inbox.put_nowait(text)
                    except queue.Full:
                        await refuse(1008)
                        break
            finally:
                backend.open = False
                backend.inbox.put(None)
        reader = asyncio.create_task(pump())
        try:
            await asyncio.to_thread(run_connection, self.app, result.ws, backend)
        finally:
            backend.open = False
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)


class QueueWS:
    """WebSocket backend bridging a handler thread to ASGI send()."""
    def __init__(self, loop, send):
        self.loop, self.asgi_send = loop, send
        self.inbox = queue.Queue(256)
        self.open = True
        self.closed = False

    def push(self, message):
        try:
            asyncio.run_coroutine_threadsafe(self.asgi_send(message), self.loop).result(10)
        except Exception:
            self.open = False
            raise ClientGone() from None

    def recv(self, timeout):
        end = None if timeout is None else time.monotonic() + timeout
        while True:
            try:
                item = self.inbox.get(timeout=.25 if end is None else max(0, min(.25, end - time.monotonic())))
            except queue.Empty:
                if not self.open or concurrency.SHUTDOWN.is_set():
                    return None
                if end is not None and time.monotonic() >= end:
                    return None
                continue
            if item is None:
                self.inbox.put(None)
            return item

    def send(self, text):
        if not self.open:
            raise ClientGone()
        self.push({"type": "websocket.send", "text": text})

    def close(self, code=1000):
        if self.closed:
            return
        self.closed = True
        was_open, self.open = self.open, False
        if was_open:
            try:
                self.push({"type": "websocket.close", "code": code})
            except ClientGone:
                pass

    def is_open(self):
        return self.open


def serve_production(app, port):
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("expected port between 0 and 65535")
    try:
        import uvicorn
    except ImportError:
        raise ValueError("web.production needs Uvicorn: run  pip install \"yumiscript-language[web]\"") from None
    has_ws = any(r[0] == "WS" for r in app.routes)
    if has_ws and not (importlib.util.find_spec("websockets") or importlib.util.find_spec("wsproto")):
        raise ValueError("WebSocket routes in production need: pip install \"yumiscript-language[web]\"")
    concurrency.SHUTDOWN.clear()

    class Server(uvicorn.Server):
        def handle_exit(self, sig, frame):
            concurrency.SHUTDOWN.set()  # wake SSE/WebSocket handlers before the graceful wait
            super().handle_exit(sig, frame)

        @contextlib.contextmanager
        def capture_signals(self):
            # Uvicorn re-raises the captured signal at exit, which would kill the process
            # before shutdown hooks run. Handle SIGINT/SIGTERM here and exit normally.
            if threading.current_thread() is not threading.main_thread():
                yield
                return
            previous = {sig: signal.signal(sig, self.handle_exit) for sig in (signal.SIGINT, signal.SIGTERM)}
            try:
                yield
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)

    shared = workers.info()
    if shared and shared["port"]:
        port = shared["port"]  # every worker serves the port worker 0 selected
    with socket(AF_INET, SOCK_STREAM) as listener:
        if os.name == "posix":
            listener.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)  # a restart must not wait for the old connections in TIME_WAIT
        if shared:
            listener.setsockopt(SOL_SOCKET, SO_REUSEPORT, 1)  # the kernel spreads new connections across the workers
        # Uvicorn does not set TCP_NODELAY on a listener it was handed; without it every keep-alive request after
        # the first waited ~40 ms for a delayed ACK. Accepted sockets inherit the option.
        listener.setsockopt(IPPROTO_TCP, TCP_NODELAY, 1)
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            raise ValueError("cannot bind production loopback port") from None
        listener.listen(128)
        selected = listener.getsockname()[1]
        print(f"http://127.0.0.1:{selected}", flush=True)
        config = uvicorn.Config(ASGI(app), host="127.0.0.1", port=selected, lifespan="off",
                                ws="auto" if has_ws else "none", proxy_headers=False, access_log=False,
                                log_level="warning", limit_concurrency=128, timeout_keep_alive=4,
                                timeout_graceful_shutdown=10, server_header=False)
        server = Server(config)
        concurrency.enter()
        try:
            with concurrency.waiting():
                server.run(sockets=[listener])
        finally:
            stop_server(app, timeout=1)

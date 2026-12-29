"""YumiScript web layer: one transport-independent request pipeline, plus a
threaded loopback development server.  Production uses web_asgi.py (Uvicorn).

Every request, from either transport, goes through `handle(app, raw)`.
YumiScript code runs under the interpreter lock (see concurrency.py)."""
import json
import os
import queue
import re
import secrets
import select
import signal
import socket
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from email.message import Message
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, current_thread, main_thread
from urllib.parse import parse_qs, unquote, urlsplit

from . import concurrency, web_ext, workers

BODY_LIMIT = 256 * 1024
UPLOAD_LIMIT = 8 * 1024 * 1024
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
RELOAD_ID = secrets.token_hex(16)
PATH_PARAM = re.compile(r":([A-Za-z_]\w*)\Z")
MAX_CONNECTIONS = 128


class ClientGone(concurrency.Cancelled):
    """The peer disconnected; unwinds stream and WebSocket handlers."""


@dataclass(frozen=True)
class Response:
    body: bytes
    media: str
    status: int
    headers: tuple = ()
    stream: object = None


def response(payload, media, status):
    if type(status) is not int or not 200 <= status < 600:
        raise ValueError("invalid HTTP status")
    return Response(payload.encode("utf-8"), media, status)


def json_response(data, status=200):
    return response(json.dumps(data, ensure_ascii=False, allow_nan=False),
                    "application/json; charset=utf-8", status)


def html_response(data, status=200):
    return response(str(data), "text/html; charset=utf-8", status)


def text_response(data, status=200):
    return response(data, "text/plain; charset=utf-8", status)


def segments(path):
    if not path.startswith("/") or "?" in path or "#" in path:
        raise ValueError("expected an absolute URL path")
    return path[1:].split("/")


class RequestError(Exception):
    """Abort the request with an HTTP error page (not catchable by YumiScript catch)."""
    def __init__(self, status, message="", fields=None):
        super().__init__(message or str(status))
        self.status, self.message, self.fields = status, message, fields


class RateLimited(RequestError):
    def __init__(self, wait):
        super().__init__(429, "")
        self.wait = wait


@dataclass(eq=False)
class App:
    routes: list = field(default_factory=list)
    middleware: list = field(default_factory=list)
    after: list = field(default_factory=list)
    sessions: dict = field(default_factory=dict, repr=False)
    bearer: str = field(default="", repr=False)
    session_meta: dict = field(default_factory=dict, repr=False)
    session_idle: int = 1800  # seconds without a request before a session ends
    session_absolute: int = 43200  # a session never lives longer than this, however active
    session_max: int = 10000
    lock: object = field(default_factory=Lock, repr=False)
    hosts: set = field(default_factory=set)
    origins: set = field(default_factory=set)
    secure_cookie: bool = False
    mounts: list = field(default_factory=list)
    templates: object = None
    body_limit: int = BODY_LIMIT
    upload_limit: int = UPLOAD_LIMIT
    timeout: float = 30.0
    error_handler: object = None
    embed: list = field(default_factory=list)
    csp: str = ""
    trust_proxy: bool = False
    access_log: bool = False
    shutdown_hooks: list = field(default_factory=list)


@dataclass(eq=False)
class Group:
    app: App
    prefix: str
    chain: list = field(default_factory=list)
    after: list = field(default_factory=list)
    parent: object = None

    def lineage(self):
        return (*(self.parent.lineage() if self.parent else ()), self)


def owner(target):
    if isinstance(target, App):
        return target, "", ()
    if isinstance(target, Group):
        return target.app, target.prefix, target.lineage()
    raise ValueError("expected a web app or route group")


def group(target, prefix):
    app, base, _ = owner(target)
    if not isinstance(prefix, str) or not prefix.startswith("/") or prefix.endswith("/") or "?" in prefix:
        raise ValueError("group prefix must look like /api")
    return Group(app, base + prefix, parent=target if isinstance(target, Group) else None)


def check_doc(doc):
    if doc is None:
        return None
    if not isinstance(doc, dict):
        raise ValueError("route documentation must be a map")
    for key in ("body", "query", "params"):
        if key in doc:
            if not isinstance(doc[key], dict):
                raise ValueError(f"route {key} must be a map of field specifications")
            for spec in doc[key].values():
                web_ext.normalize(spec)
    return doc


def route(target, method, path, handler, doc=None):
    app, prefix, groups = owner(target)
    method = method.upper()
    if method not in METHODS or not callable(handler):
        raise ValueError("expected an HTTP method and handler")
    parts = segments(prefix if path == "/" and prefix else prefix + path)
    names = [p for p in parts if p.startswith(":")]
    if len(set(names)) != len(names) or not all(PATH_PARAM.fullmatch(p) for p in names):
        raise ValueError("invalid route parameter")
    shape = [":" if p.startswith(":") else p for p in parts]
    if any(m == method and shape == s for m, s, *_ in app.routes):
        raise ValueError("duplicate route")
    app.routes.append((method, shape, parts, handler, groups, check_doc(doc)))


def verb_route(method):
    """web.get(app, path, fn(req)) and post, put, patch, delete: only a handler that takes the request; the parameters that are read from
    the address and the body (std.web in YumiScript, `_asked`) exist in built programs only."""
    def add(target, path, handler):
        given = getattr(handler, "params", None)
        if given is not None and list(given) != ["req"]:
            raise ValueError("the reference knows only handlers with the one parameter req")
        route(target, method, path, handler)
    add.__name__ = method.lower()
    return add


def websocket(target, path, handler):
    app, prefix, groups = owner(target)
    if not callable(handler):
        raise ValueError("expected a WebSocket handler")
    parts = segments(prefix + path)
    shape = [":" if p.startswith(":") else p for p in parts]
    if any(m == "WS" and shape == s for m, s, *_ in app.routes):
        raise ValueError("duplicate route")
    app.routes.append(("WS", shape, parts, handler, groups, None))


def before(target, handler):
    if not callable(handler):
        raise ValueError("middleware must be callable")
    app, _, groups = owner(target)
    (groups[-1].chain if groups else app.middleware).append(handler)


def after(target, handler):
    if not callable(handler):
        raise ValueError("after hook must be callable")
    app, _, groups = owner(target)
    (groups[-1].after if groups else app.after).append(handler)


def require_bearer(app, token):
    if not isinstance(token, str) or not token.isascii() or not token.isprintable() or not token:
        raise ValueError("expected a nonempty ASCII bearer token")
    app.bearer = token


def rate_limit(target, limit, seconds, key="ip"):
    """Allow `limit` requests per `seconds` for each client (key "ip", "session" or a function)."""
    if key not in ("ip", "session") and not callable(key):
        raise ValueError('rate limit key must be "ip", "session" or a function')
    path = workers.shared_path("state.sqlite")
    limiter = workers.SharedLimiter(path, limit, seconds, key) if path is not None else web_ext.Limiter(limit, seconds, key)  # one limit for all workers

    def check(req):
        identity = req["client"] if key == "ip" else (req["sid"] or "anon:" + req["client"]) if key == "session" else str(key(req))
        wait = limiter.check(identity)
        if wait:
            raise RateLimited(wait)
    before(target, check)


def match_route(app, method, path):
    parts = segments(path)
    for entry in app.routes:
        m, _, pattern, handler = entry[:4]
        if m != method or len(parts) != len(pattern):
            continue
        params = {}
        for actual, expected in zip(parts, pattern):
            if expected.startswith(":") and actual:
                params[expected[1:]] = unquote(actual)
            elif actual != expected:
                break
        else:
            return handler, params, entry
    return None, {}, None


def abort(status, message="", fields=None):
    if type(status) is not int or not 400 <= status <= 599:
        raise ValueError("abort needs an HTTP error status 400..599")
    raise RequestError(status, str(message), fields)


@dataclass
class RawRequest:
    method: str
    target: str
    headers: Message
    body: bytes = b""
    client: str = "127.0.0.1"
    port: int = 0
    error: object = None


@dataclass
class Result:
    status: int
    headers: list
    body: bytes = b""
    stream: object = None
    ws: object = None
    request_id: str = ""


def body_limit(app, headers):
    return app.upload_limit if headers.get_content_type() == "multipart/form-data" else app.body_limit


def reject_constant(value):
    raise ValueError("invalid JSON number")


def parse_body(app, raw):
    headers = raw.headers
    if not raw.body:
        return None, {}
    if len(raw.body) > body_limit(app, headers):
        raise RequestError(413)
    kind = headers.get_content_type()
    if kind == "application/json":
        return json.loads(raw.body.decode("utf-8"), parse_constant=reject_constant), {}
    if kind == "application/x-www-form-urlencoded":
        return parse_qs(raw.body.decode("utf-8"), keep_blank_values=True, max_num_fields=100), {}
    if kind == "multipart/form-data":
        return web_ext.parse_multipart(raw.body, headers.get("Content-Type", ""), app.upload_limit)
    raise RequestError(415)


def check_origin(app, headers, authority):
    origin = headers.get("Origin")
    if origin is not None and origin not in (app.origins or {f"http://{authority}", f"https://{authority}"}):
        raise RequestError(403)
    if headers.get("Sec-Fetch-Site") == "cross-site" and origin not in app.origins:
        raise RequestError(403)
    came = re.match(r"https?://[^/?#]+", headers.get("Referer") or "") if origin is None and headers.get("Sec-Fetch-Site") is None else None
    if came and came[0].lower() not in (app.origins or {f"http://{authority}", f"https://{authority}"}):
        raise RequestError(403)


def client_address(app, raw):
    if app.trust_proxy:
        forwarded = raw.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()[:64]
    return raw.client


def find_mount(app, path):
    parts = [p for p in path.split("/") if p != ""]
    for mount in app.mounts:
        n = len(mount.parts)
        if tuple(parts[:n]) == mount.parts and (len(parts) > n or mount.index):
            return mount
    return None


def serve_static(mount, path, headers, head):
    prefix = "/" + "/".join(mount.parts)
    remainder = path[len(prefix):].lstrip("/") if mount.parts else path.lstrip("/")
    if remainder == "" and not mount.index:
        raise RequestError(404)
    file = web_ext.static_lookup(mount, remainder)
    if file is None:
        raise RequestError(404)
    status, items, body = web_ext.static_response(mount, file, headers, head)
    media = dict((k.lower(), v) for k, v in items).get("content-type", "application/octet-stream")
    return Response(body, media, status, tuple(i for i in items if i[0].lower() != "content-type"))


class SessionState:
    """What one request knows about its session; turned into a Set-Cookie decision after the handler ran."""
    __slots__ = ("sid", "data", "persisted", "rotate", "destroy", "had_cookie", "meta", "snapshot")

    def __init__(self, sid, data, persisted, had_cookie, meta=None, snapshot=None):
        self.sid, self.data, self.persisted, self.had_cookie = sid, data, persisted, had_cookie
        self.meta, self.snapshot = meta, snapshot  # only with --workers: the shared-table row this request started from
        self.rotate = self.destroy = False


ACTIVE = {}  # request id -> SessionState, only while that request is being handled


def cookie_name(app):
    return "__Host-yumiscript_sid" if app.secure_cookie else "yumiscript_sid"  # __Host- needs Secure, Path=/ and no Domain


SHARED = {}


def shared_sessions(app):
    """The SQLite session table shared by --workers processes, or None in a normal single process."""
    path = workers.shared_path("state.sqlite")
    if path is None:
        return None
    if path not in SHARED:
        SHARED[path] = workers.SharedSessions(path, app.session_max)
    return SHARED[path]


def shared_open(app, store, sid, now):
    found = store.load(sid) if sid else None
    if found is not None:
        data, meta, snapshot = found
        if now - meta["seen"] > app.session_idle or now - meta["created"] > app.session_absolute:
            store.delete(sid)
            found = None
    if found is None:
        return SessionState("", {}, False, bool(sid))
    meta["seen"] = now
    return SessionState(sid, data, True, True, meta, snapshot)


def shared_settle(app, store, state, now):
    if state.destroy:
        if state.persisted:
            store.delete(state.sid)
        return ("clear",) if state.had_cookie else None
    if state.rotate and (state.persisted or state.data):
        created = state.meta["created"] if state.meta else now
        if state.persisted:
            store.delete(state.sid)
        state.sid = secrets.token_urlsafe(24)
        state.meta = {"created": created, "seen": now, "issued": now}  # rotation does not extend the absolute lifetime
        store.insert(state.sid, state.data, state.meta, now, app.session_idle, app.session_absolute)
        state.persisted = True
        return ("set", state.sid, max(1, min(app.session_idle, int(app.session_absolute - (now - created)))))
    if state.persisted:
        cookie = None
        if now - state.meta["issued"] > app.session_idle / 2:
            state.meta["issued"] = now
            cookie = ("set", state.sid, max(1, min(app.session_idle, int(app.session_absolute - (now - state.meta["created"])))))
        if not store.update(state.sid, state.data, state.meta, state.snapshot):
            return ("clear",)  # ended by another worker while this request ran: never bring it back
        return cookie
    if state.data:
        state.sid = secrets.token_urlsafe(24)
        state.meta = {"created": now, "seen": now, "issued": now}
        store.insert(state.sid, state.data, state.meta, now, app.session_idle, app.session_absolute)
        state.persisted = True
        return ("set", state.sid, app.session_idle)
    return None


def session_open(app, jar, now):
    """Find the caller's session without creating anything: an unknown or expired id is never adopted."""
    name = cookie_name(app)
    sid = jar[name].value if name in jar else ""
    store = shared_sessions(app)
    if store is not None:
        return shared_open(app, store, sid, now)
    meta = app.session_meta.get(sid)
    if sid and meta is not None and (now - meta["seen"] > app.session_idle or now - meta["created"] > app.session_absolute):
        app.sessions.pop(sid, None)
        app.session_meta.pop(sid, None)
        meta = None
    if sid and meta is not None and sid in app.sessions:
        meta["seen"] = now
        return SessionState(sid, app.sessions[sid], True, True)
    return SessionState("", {}, False, bool(sid))


def session_store(app, sid, data, now):
    if len(app.sessions) >= app.session_max:
        for old, meta in list(app.session_meta.items()):
            if now - meta["seen"] > app.session_idle or now - meta["created"] > app.session_absolute:
                app.sessions.pop(old, None)
                app.session_meta.pop(old, None)
    if len(app.sessions) >= app.session_max:  # still full: drop the least recently used one
        oldest = min(app.session_meta, key=lambda k: app.session_meta[k]["seen"])
        app.sessions.pop(oldest, None)
        app.session_meta.pop(oldest, None)
    app.sessions[sid] = data
    app.session_meta[sid] = {"created": now, "seen": now, "issued": now}


def session_settle(app, state, now):
    """Decide the cookie after the handler ran: None (leave it), ("set", sid, max_age) or ("clear",)."""
    store = shared_sessions(app)
    if store is not None:
        return shared_settle(app, store, state, now)
    if state.destroy:
        app.sessions.pop(state.sid, None)
        app.session_meta.pop(state.sid, None)
        return ("clear",) if state.had_cookie else None
    if state.persisted and state.sid not in app.sessions:
        return ("clear",)  # ended while this request ran (revoked, or too many sessions)
    if state.rotate and (state.persisted or state.data):
        created = app.session_meta.get(state.sid, {}).get("created", now)
        app.sessions.pop(state.sid, None)
        app.session_meta.pop(state.sid, None)
        state.sid = secrets.token_urlsafe(24)
        session_store(app, state.sid, state.data, now)
        app.session_meta[state.sid]["created"] = created  # rotation does not extend the absolute lifetime
        state.persisted = True
        return ("set", state.sid, max(1, min(app.session_idle, int(app.session_absolute - (now - created)))))
    if state.persisted:
        meta = app.session_meta[state.sid]
        if now - meta["issued"] > app.session_idle / 2:  # sliding lifetime: refresh the browser cookie now and then
            meta["issued"] = now
            return ("set", state.sid, max(1, min(app.session_idle, int(app.session_absolute - (now - meta["created"])))))
        return None
    if state.data:  # a session exists only once something was stored in it
        state.sid = secrets.token_urlsafe(24)
        session_store(app, state.sid, state.data, now)
        state.persisted = True
        return ("set", state.sid, app.session_idle)
    return None


def dispatch(app, raw, request_id):
    try:
        return dispatch_request(app, raw, request_id)
    finally:
        ACTIVE.pop(request_id, None)


def dispatch_request(app, raw, request_id):
    """Return (Response | ("ws", handler, req), cookie decision or None)."""
    if raw.error is not None:
        raise raw.error
    headers = raw.headers
    authority = headers.get("Host", "")
    if authority not in (app.hosts or {f"127.0.0.1:{raw.port}", f"localhost:{raw.port}"}):
        raise RequestError(403)
    if os.environ.get("YUMI_DEV_RELOAD") == "1" and raw.method == "GET" and raw.target == "/__yumiscript_reload":
        return text_response(RELOAD_ID), None
    if app.bearer and not (raw.method == "OPTIONS" and headers.get("Origin") in app.origins):
        value = headers.get("Authorization", "").encode("latin-1")
        if not secrets.compare_digest(value, ("Bearer " + app.bearer).encode("ascii")):
            raise RequestError(401)
    upgrade = headers.get("Upgrade", "").lower() == "websocket"
    if raw.method not in ("GET", "HEAD", "OPTIONS") or upgrade:
        check_origin(app, headers, authority)
    try:
        url = urlsplit(raw.target)
        if url.scheme or url.netloc:
            raise RequestError(400)
        handler, params, entry = match_route(app, "WS" if upgrade else raw.method, url.path)
        mount = None
        if handler is None and not upgrade and raw.method == "HEAD":
            handler, params, entry = match_route(app, "GET", url.path)
        if handler is None and not upgrade and raw.method in ("GET", "HEAD"):
            mount = find_mount(app, url.path)
        if handler is None and mount is None:
            allowed = {m for m in METHODS if match_route(app, m, url.path)[0]}
            if raw.method == "OPTIONS" and allowed and not upgrade:
                if "GET" in allowed:
                    allowed.add("HEAD")
                allowed.add("OPTIONS")
                return with_headers(text_response("", 204), {"Allow": ", ".join(sorted(allowed))}), None
            raise RequestError(405 if allowed and not upgrade else 404)
        query = parse_qs(url.query, keep_blank_values=True, max_num_fields=100)
        body, files = (None, {}) if upgrade else parse_body(app, raw)
    except (ValueError, RecursionError, UnicodeError):
        raise RequestError(400) from None
    if upgrade and (headers.get("Sec-WebSocket-Version", "") != "13"
                    or not web_ext.ws_valid_key(headers.get("Sec-WebSocket-Key", ""))):
        raise RequestError(400)
    jar = SimpleCookie()
    jar.load(headers.get("Cookie", ""))
    state = session_open(app, jar, time.monotonic())
    ACTIVE[request_id] = state
    exact = raw.body.decode("utf-8") if raw.body and headers.get_content_type() != "multipart/form-data" else ""
    req = {"method": raw.method, "path": url.path, "params": params, "query": query, "body": body,
           "raw": exact,  # the body exactly as received: needed to verify webhook signatures
           "files": files, "session": state.data, "sid": state.sid, "id": request_id,
           "client": client_address(app, raw), "content_type": headers.get_content_type(),
           "headers": {key.lower(): value for key, value in headers.items()}}
    groups = entry[4] if entry else ()
    result = None
    for middleware in [*app.middleware, *(fn for g in groups for fn in g.chain)]:
        result = middleware(req)
        if result is not None:
            break
    if result is not None:
        if upgrade:
            return result, session_settle(app, state, time.monotonic())
    elif mount is not None:
        result = serve_static(mount, url.path, headers, raw.method == "HEAD")
    else:
        doc = entry[5] or {}
        valid = {}
        if doc.get("params"):  # the URL names a resource: a malformed id is "no such resource", not a client format error
            outcome = web_ext.validate(params, doc["params"])
            if not outcome["ok"] or any(value != value.strip() for value in params.values()):
                raise RequestError(404)
            valid["params"] = outcome["value"]
        for key, source in (("query", query), ("body", body)):
            if doc.get(key):
                # a JSON body keeps its types (the number 5 is not the text "5"); form and query values are text and are converted
                outcome = web_ext.validate(source, doc[key], "json" if key == "body" and req["content_type"] == "application/json" else True)
                if not outcome["ok"]:
                    raise RequestError(422, f"Invalid {key}", outcome["errors"])
                valid[key] = outcome["value"]
        req["valid"] = valid
        if upgrade:
            return ("ws", handler, req), session_settle(app, state, time.monotonic())
        result = handler(req)
    if not isinstance(result, Response):
        raise TypeError("expected web.text, web.json or web.html")
    for hook in [*(h for g in reversed(groups) for h in g.after), *app.after]:
        replaced = hook(req, result)
        if replaced is not None:
            if not isinstance(replaced, Response):
                raise TypeError("after hook must return a web response or null")
            result = replaced
    return result, session_settle(app, state, time.monotonic())


def error_result(app, status, accept, message, request_id, fields, info, retry=0):
    page = None
    if app.error_handler is not None:
        try:
            with concurrency.running():
                page = app.error_handler({**info, "status": status, "message": message,
                                          "fields": fields or {}, "accept": accept, "request_id": request_id})
        except concurrency.Cancelled:
            raise
        except Exception:
            page = None
        if not isinstance(page, Response):
            page = None
    if page is None:
        media, body = web_ext.error_body(status, accept, message, request_id, fields,
                                         os.environ.get("YUMI_DEV_RELOAD") == "1")
        page = Response(body, media, status, (("Retry-After", str(retry)),) if retry else ())
    return page


def handle(app, raw):
    """Run one request through the whole pipeline and return a Result."""
    started = time.monotonic()
    request_id = secrets.token_hex(6)
    accept = raw.headers.get("Accept", "")
    if not accept and raw.headers.get_content_type() == "application/json":
        accept = "application/json"  # JSON clients get JSON error bodies
    info = {"method": raw.method, "path": urlsplit(raw.target).path}
    deadline = started + app.timeout if app.timeout else None
    cookie = result = None
    try:
        with concurrency.context(deadline, "request"), concurrency.running():
            concurrency.checkpoint()
            result, cookie = dispatch(app, raw, request_id)
    except RateLimited as exc:
        result = error_result(app, 429, accept, "", request_id, None, info, exc.wait)
    except RequestError as exc:
        message = exc.message if exc.message != str(exc.status) else ""
        # every browser asks a site for /favicon.ico by itself: a site without one answers 204 and writes nothing into its log, nobody made a mistake
        if exc.status == 404 and info["path"] == "/favicon.ico" and info["method"] in ("GET", "HEAD") and not match_route(app, "GET", "/favicon.ico")[0]:
            return finalize(app, raw, text_response("", 204), cookie, request_id, started, quiet=True)
        result = error_result(app, exc.status, accept, message, request_id, exc.fields, info)
    except concurrency.Deadline:
        result = error_result(app, 504, accept, "", request_id, None, info)
    except concurrency.Cancelled:
        result = error_result(app, 503, accept, "", request_id, None, info)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"[:400]
        # what save_upload refuses is a mistake of the visitor and not of the program
        refused = next(((status, text) for status, text in ((415, "file type is not allowed"), (413, "uploaded file is too large")) if detail.endswith(": " + text)), None)
        if refused:
            result = error_result(app, *refused[:1], accept, refused[1], request_id, None, info)
        else:
            print(json.dumps({"level": "error", "request": request_id,
                              "message": f"{info['method']} {info['path']}: {detail}"}, ensure_ascii=False),
                  file=sys.stderr, flush=True)
            result = error_result(app, 500, accept, detail, request_id, None, info)
    return finalize(app, raw, result, cookie, request_id, started)


def finalize(app, raw, result, cookie, request_id, started, quiet=False):
    ws = None
    if isinstance(result, tuple):
        ws = (result[1], result[2])
        result = Response(b"", "text/plain", 101)
    stream = result.stream if raw.method != "HEAD" else None
    streaming = result.stream is not None
    body = b"" if result.status in (204, 304) or ws or streaming else result.body
    defaults = [("Content-Type", result.media), ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "same-origin"), ("Cache-Control", "no-store"),
                ("X-Request-ID", request_id)]
    policy = [app.csp] if app.csp else []
    if app.embed:
        policy.append("frame-ancestors " + " ".join(["'self'", *app.embed]))
    elif app.csp:
        policy.append("frame-ancestors 'none'")
    if policy:
        defaults.append(("Content-Security-Policy", "; ".join(policy)))
    if not app.embed:
        defaults.append(("X-Frame-Options", "DENY"))
    merged = {k.lower(): (k, v) for k, v in defaults}
    extra = []
    for key, value in result.headers:
        if key.lower() in merged:
            merged[key.lower()] = (key, value)
        else:
            extra.append((key, value))
    out = list(merged.values()) + extra
    if not streaming and not ws:
        out.insert(1, ("Content-Length", str(len(body))))
    if cookie:
        security = "; Secure" if app.secure_cookie else ""
        if cookie[0] == "clear":
            out.append(("Set-Cookie", f"{cookie_name(app)}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict{security}"))
        else:
            out.append(("Set-Cookie", f"{cookie_name(app)}={cookie[1]}; Path=/; Max-Age={cookie[2]}; HttpOnly; SameSite=Strict{security}"))
    origin = raw.headers.get("Origin")
    if origin and origin in app.origins:
        out.extend([("Access-Control-Allow-Origin", origin), ("Vary", "Origin")])
        if raw.method == "OPTIONS":
            for key, value in result.headers:
                if key.lower() == "allow":
                    out.extend([("Access-Control-Allow-Methods", value),
                                ("Access-Control-Allow-Headers", "Content-Type, Authorization")])
    if app.access_log and not quiet:
        print(json.dumps({"level": "info", "request": request_id, "method": raw.method,
                          "path": urlsplit(raw.target).path, "status": result.status,
                          "ms": round((time.monotonic() - started) * 1000, 1)}), file=sys.stderr, flush=True)
    return Result(result.status, out, body, stream, ws, request_id)


def with_headers(result, headers):
    blocked = {"content-length", "transfer-encoding", "connection", "content-type", "set-cookie",
               "vary", "cache-control", "x-frame-options", "x-content-type-options", "referrer-policy",
               "content-security-policy", "x-request-id"}
    if not isinstance(result, Response) or not isinstance(headers, dict):
        raise ValueError("expected web response and header map")
    for key, value in headers.items():
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9-]+", key)
                or key.lower() in blocked or key.lower().startswith("access-control-")
                or not isinstance(value, str) or not value.isascii() or not value.isprintable()):
            raise ValueError("invalid or reserved response header")
    return replace(result, headers=(*result.headers, *headers.items()))


def redirect(path, status=303):
    if (not isinstance(path, str) or not path.startswith("/") or path.startswith("//")
            or re.match(r"/%([01]|2f|5c)", path, re.I) or re.search(r"[\x00-\x1f\x7f\\]", path) or status not in (301, 302, 303, 307, 308)):
        raise ValueError("expected local redirect path")
    path = "".join(c if 32 < ord(c) < 127 and c not in '"<>' else "".join("%%%02X" % b for b in c.encode()) for c in path)
    return with_headers(text_response("", status), {"Location": path})


def allow_origin(app, origin):
    url = urlsplit(origin)
    if (url.scheme not in ("http", "https") or not url.netloc or url.username
            or url.path or url.query or url.fragment or not origin.isascii() or not origin.isprintable()
            or "*" in origin):
        raise ValueError("expected an exact HTTP(S) origin")
    app.origins.add(origin)


def public_host(app, host):
    if not isinstance(host, str) or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", host):
        raise ValueError("expected an explicit Host")
    app.hosts.add(host)
    app.secure_cookie = True


# ------------------------------------------------------------ streaming
class Out:
    """Writer passed to web.stream / web.sse callbacks."""
    def __init__(self, sink, gone, probe=None):
        self.sink, self.gone, self.probe = sink, gone, probe

    def alive(self):
        if self.gone.is_set() or concurrency.SHUTDOWN.is_set():
            return False
        if self.probe is not None and not self.probe():
            self.gone.set()
            return False
        return True

    def write(self, data):
        if not self.alive():
            raise ClientGone()
        with concurrency.waiting():
            self.sink(data)


def stream_response(fn, media="text/plain; charset=utf-8", status=200):
    if not callable(fn) or not isinstance(media, str) or type(status) is not int or not 200 <= status < 600:
        raise ValueError("expected a stream function, media type and status")
    if not re.fullmatch(r"[A-Za-z0-9.+/-]+(; charset=[A-Za-z0-9-]+)?", media):
        raise ValueError("invalid media type")
    return Response(b"", media, status, stream=fn)


def sse_response(fn):
    if not callable(fn):
        raise ValueError("expected an event-stream function")
    return Response(b"", "text/event-stream; charset=utf-8", 200,
                    (("Cache-Control", "no-cache"), ("X-Accel-Buffering", "no")), stream=fn)


def need_out(out):
    if not isinstance(out, Out):
        raise ValueError("expected the stream writer passed to the callback")


def out_write(out, data):
    need_out(out)
    out.write(data.encode("utf-8") if isinstance(data, str) else bytes(data))


def sse_field(label, value):
    value = str(value)
    if "\n" in value or "\r" in value:
        raise ValueError(f"SSE {label} cannot contain line breaks")
    return f"{label}: {value}\n"


def out_event(out, data, name=None, id=None, retry=None):
    need_out(out)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, allow_nan=False)
    message = ""
    if name is not None:
        message += sse_field("event", name)
    if id is not None:
        message += sse_field("id", id)
    if retry is not None:
        if type(retry) is not int or retry < 0:
            raise ValueError("SSE retry must be milliseconds")
        message += sse_field("retry", retry)
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        message += "data: " + line + "\n"
    out.write((message + "\n").encode("utf-8"))


def out_heartbeat(out):
    need_out(out)
    out.write(b": ping\n\n")


def out_alive(out):
    return isinstance(out, Out) and out.alive()


def out_pause(out, seconds):
    """Cancellable sleep; returns false when the client is gone or the server is stopping."""
    need_out(out)
    end = time.monotonic() + seconds
    with concurrency.waiting():
        while out.alive():
            left = end - time.monotonic()
            if left <= 0:
                return True
            out.gone.wait(min(left, .25))
    return False


def run_stream(result, sink, gone, probe=None):
    """Execute a stream producer under the interpreter lock."""
    out = Out(sink, gone, probe)
    with concurrency.context(None, "stream") as ctx, concurrency.running():
        ctx.cancel = gone
        try:
            result.stream(out)
        except concurrency.Cancelled:
            pass
        except Exception as exc:
            concurrency.log_error("stream", exc)


# ------------------------------------------------------------ WebSocket
class WSConn(dict):
    """Connection map (path, params, query, headers, session, client) plus a backend."""
    def __init__(self, info, backend):
        super().__init__(info)
        self.backend = backend


def need_conn(conn):
    if not isinstance(conn, WSConn):
        raise ValueError("expected a WebSocket connection")


def ws_receive(conn, timeout=None):
    need_conn(conn)
    if timeout is not None and (type(timeout) not in (int, float) or timeout < 0):
        raise ValueError("timeout must be seconds")
    with concurrency.waiting():
        return conn.backend.recv(timeout)


def ws_send(conn, data):
    need_conn(conn)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, allow_nan=False)
    if len(text.encode("utf-8")) > web_ext.MAX_WS_MESSAGE:
        raise ValueError("WebSocket message is too large")
    with concurrency.waiting():
        conn.backend.send(text)


def ws_close(conn, code=1000):
    need_conn(conn)
    if type(code) is not int or not (code in (1000, 1001, 1008, 1011) or 3000 <= code <= 4999):
        raise ValueError("invalid WebSocket close code")
    with concurrency.waiting():
        conn.backend.close(code)


def ws_open(conn):
    return isinstance(conn, WSConn) and conn.backend.is_open() and not concurrency.SHUTDOWN.is_set()


class Hub:
    def __init__(self):
        self.members, self.lock = [], Lock()


def hub():
    return Hub()


def need_hub(h):
    if not isinstance(h, Hub):
        raise ValueError("expected a hub")


def ws_join(h, conn):
    need_hub(h)
    need_conn(conn)
    with h.lock:
        if conn not in h.members:
            if len(h.members) >= 10_000:
                raise ValueError("hub is full")
            h.members.append(conn)


def ws_leave(h, conn):
    need_hub(h)
    with h.lock:
        if conn in h.members:
            h.members.remove(conn)


def ws_broadcast(h, data, skip=None):
    need_hub(h)
    with h.lock:
        members = list(h.members)
    sent = 0
    for conn in members:
        if conn is skip:
            continue
        try:
            if conn.backend.is_open():
                ws_send(conn, data)
                sent += 1
            else:
                ws_leave(h, conn)
        except (concurrency.Cancelled, OSError):
            ws_leave(h, conn)
    return sent


def ws_count(h):
    need_hub(h)
    with h.lock:
        return len([c for c in h.members if c.backend.is_open()])


def run_connection(app, ws, backend):
    handler, req = ws
    info = {k: v for k, v in req.items() if k in ("path", "params", "query", "headers", "session", "client", "id")}
    conn = WSConn(info, backend)
    with concurrency.context(None, "websocket"), concurrency.running():
        try:
            handler(conn)
        except concurrency.Cancelled:
            pass
        except Exception as exc:
            concurrency.log_error("websocket", exc)
            backend.close(1011)
        finally:
            backend.close(1000)


class SocketWS:
    """RFC 6455 backend on a plain socket (development server)."""
    def __init__(self, sock, rfile):
        self.sock, self.rfile = sock, rfile
        self.inbox = queue.Queue(256)
        self.open = True
        self.send_lock = Lock()
        self.close_sent = False
        sock.settimeout(None)
        threading.Thread(target=self.reader, daemon=True).start()

    def read(self, n):
        data = self.rfile.read(n)
        if len(data) != n:
            raise EOFError
        return data

    def reader(self):
        buffer, kind = bytearray(), None
        try:
            while self.open:
                fin, opcode, payload = web_ext.ws_read_frame(self.read)
                if opcode == 8:
                    self.close(1000)
                    break
                if opcode == 9:
                    self.raw(web_ext.ws_frame(10, payload))
                    continue
                if opcode == 10:
                    continue
                if opcode in (1, 2):
                    if kind is not None:
                        raise web_ext.ProtocolError(1002)
                    kind = opcode
                elif opcode != 0 or kind is None:
                    raise web_ext.ProtocolError(1002)
                buffer += payload
                if len(buffer) > web_ext.MAX_WS_MESSAGE:
                    raise web_ext.ProtocolError(1009)
                if fin:
                    if kind == 2:
                        raise web_ext.ProtocolError(1003)
                    try:
                        text = buffer.decode("utf-8")
                    except UnicodeDecodeError:
                        raise web_ext.ProtocolError(1007) from None
                    buffer, kind = bytearray(), None
                    try:
                        self.inbox.put_nowait(text)
                    except queue.Full:
                        raise web_ext.ProtocolError(1008) from None
        except web_ext.ProtocolError as exc:
            self.close(exc.code)
        except (EOFError, OSError, ValueError, ClientGone):
            pass
        finally:
            self.open = False
            self.inbox.put(None)

    def raw(self, data):
        with self.send_lock:
            try:
                self.sock.sendall(data)
            except OSError:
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
        self.raw(web_ext.ws_frame(1, text.encode("utf-8")))

    def close(self, code=1000):
        if self.close_sent:
            return
        self.close_sent = True
        was_open = self.open
        self.open = False
        try:
            if was_open:
                with self.send_lock:
                    self.sock.sendall(web_ext.ws_frame(8, code.to_bytes(2, "big")))
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def is_open(self):
        return self.open


# ------------------------------------------------------------ development server
class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, app, port):
        self.app = app
        self.active = 0
        self.guard = Lock()
        super().__init__(("127.0.0.1", port), Handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(4)
        return sock, addr

    def process_request(self, request, client_address):
        with self.guard:
            if self.active >= MAX_CONNECTIONS:
                self.shutdown_request(request)
                return
            self.active += 1
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.guard:
                self.active -= 1

    def handle_error(self, request, client_address):
        # Disconnected development clients do not need a traceback.
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # one request per connection: every reply says Connection: close
    server_version = "YumiScriptDev"
    sys_version = ""

    def log_message(self, fmt, *args):
        # URLs, cookies and request data may contain credentials.
        pass

    def read_raw(self):
        app = self.server.app
        raw = RawRequest(self.command, self.path, self.headers, b"", self.client_address[0], self.server.server_port)
        try:
            sizes = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") or len(sizes) > 1:
                raise RequestError(400)
            size = sizes[0] if sizes else "0"
            if not re.fullmatch(r"[0-9]{1,10}", size):
                raise RequestError(400)
            size = int(size)
            if size > body_limit(app, self.headers):
                raise RequestError(413)
            raw.body = self.rfile.read(size) if size else b""
            if len(raw.body) != size:
                raise RequestError(400)
        except RequestError as exc:
            raw.error = exc
        except (OSError, TimeoutError):
            raw.error = RequestError(408)
        return raw

    def peer_alive(self):
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            if readable:
                return self.connection.recv(1, socket.MSG_PEEK) != b""
            return True
        except (OSError, ValueError):
            return False

    def handle_request(self):
        result = handle(self.server.app, self.read_raw())
        if result.ws:
            return self.upgrade(result)
        self.send_response(result.status)
        for key, value in result.headers:
            self.send_header(key, value)
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if result.stream is not None:
            self.connection.settimeout(30)

            def sink(data):
                try:
                    self.wfile.write(data)
                    self.wfile.flush()
                except (OSError, ValueError):
                    raise ClientGone() from None
            run_stream(result, sink, threading.Event(), self.peer_alive)
        elif self.command != "HEAD":
            self.wfile.write(result.body)

    def upgrade(self, result):
        lines = ["HTTP/1.1 101 Switching Protocols", "Upgrade: websocket", "Connection: Upgrade",
                 "Sec-WebSocket-Accept: " + web_ext.ws_accept(self.headers["Sec-WebSocket-Key"])]
        lines += [f"{k}: {v}" for k, v in result.headers if k.lower() in ("set-cookie", "x-request-id")]
        self.wfile.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        self.wfile.flush()
        self.close_connection = True
        run_connection(self.server.app, result.ws, SocketWS(self.connection, self.rfile))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_request


def stop_server(app, active=lambda: 0, timeout=10):
    """Common graceful-shutdown steps: wake streams, drain requests, run hooks."""
    concurrency.SHUTDOWN.set()
    end = time.monotonic() + timeout
    with concurrency.waiting():
        while active() and time.monotonic() < end:
            time.sleep(.05)
    for hook in app.shutdown_hooks:
        try:
            hook()
        except Exception as exc:
            concurrency.log_error("shutdown hook", exc)


def production(app, port=8000):
    from .web_asgi import serve_production
    return serve_production(app, port)


def run(app, port=8000):
    """Start the app the way the environment asks: YUMI_PORT overrides the port, YUMI_WEB_MODE=production uses
    Uvicorn (with --workers it always does), anything else the development server."""
    chosen = os.environ.get("YUMI_PORT", "")
    if chosen:
        if not chosen.isascii() or not chosen.isdigit() or int(chosen) > 65535:
            raise ValueError("YUMI_PORT must be a number from 0 to 65535")
        port = int(chosen)
    if os.environ.get("YUMI_WEB_MODE", "dev") == "production":
        return production(app, port)
    return serve(app, port)


def serve(app, port=8000):
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("expected port between 0 and 65535")
    if workers.info() is not None:
        return production(app, port)  # --workers serves through Uvicorn, the only server that can share one port
    concurrency.enter()
    concurrency.SHUTDOWN.clear()
    with LocalServer(app, port) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        previous = None
        if current_thread() is main_thread():
            def stop(signum, frame):
                raise KeyboardInterrupt
            previous = signal.signal(signal.SIGTERM, stop)
        try:
            with concurrency.waiting():
                server.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:
            pass
        finally:
            if previous is not None:
                signal.signal(signal.SIGTERM, previous)
            stop_server(app, lambda: server.active)


# ------------------------------------------------------------ app configuration
def session_set(req, key, value):
    req["session"][key] = value


def session_get(req, key, default=None):
    return req["session"].get(key, default)


def session_state(req):
    state = ACTIVE.get(req.get("id")) if isinstance(req, dict) else None
    if state is None:
        raise ValueError("expected the request passed to a handler, while it is being handled")
    return state


def session_rotate(req):
    """Give the caller a new session id with the same data. Call it right after login (stops session fixation)."""
    session_state(req).rotate = True


def session_destroy(req):
    """End this session on the server and delete the cookie (logout)."""
    state = session_state(req)
    state.destroy = True
    state.data.clear()


def session_end_all(app, key, value):
    """End every session whose data has `key` equal to `value` (for example all sessions of one user). Returns how many."""
    store = shared_sessions(app)
    if store is not None:
        return store.end_all(key, value)
    ended = [sid for sid, data in app.sessions.items() if key in data and data[key] == value]
    for sid in ended:
        app.sessions.pop(sid, None)
        app.session_meta.pop(sid, None)
    return len(ended)


class LoginGuard:
    """Counts failed logins per key (for example "ip|username"); after `limit` failures within `seconds` the key is
    locked for `lockout` seconds. A success forgets the failures. Memory is bounded; locked keys are kept longest."""

    def __init__(self, limit, seconds, lockout, max_keys=10000):
        self.limit, self.seconds, self.lockout, self.max_keys = limit, seconds, lockout, max_keys
        self.failures, self.locked, self.lock = {}, {}, Lock()

    def blocked(self, key, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            until = self.locked.get(key, 0)
            if until > now:
                return max(1, int(until - now + .999))
            self.locked.pop(key, None)
            return 0

    def failed(self, key, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            if self.locked.get(key, 0) > now:
                return max(1, int(self.locked[key] - now + .999))
            recent = [t for t in self.failures.get(key, []) if now - t < self.seconds] + [now]
            if len(recent) >= self.limit:
                self.failures.pop(key, None)
                self.locked[key] = now + self.lockout
                self.trim(now)
                return self.lockout
            self.failures[key] = recent
            self.trim(now)
            return 0

    def trim(self, now):
        if len(self.failures) + len(self.locked) <= self.max_keys:
            return
        for key in [k for k, until in self.locked.items() if until <= now]:
            del self.locked[key]
        for key in [k for k, hits in self.failures.items() if now - hits[-1] >= self.seconds]:
            del self.failures[key]
        while len(self.failures) + len(self.locked) > self.max_keys and self.failures:
            del self.failures[next(iter(self.failures))]  # oldest failure counters go first, never an active lockout

    def succeeded(self, key):
        with self.lock:
            self.failures.pop(key, None)


def login_guard(limit=5, seconds=300, lockout=900):
    """Limit guessing of passwords, codes and tokens. Use: `if web.login_blocked(g, key) > 0 { 429 }` ... on a wrong
    answer `web.login_failed(g, key)`, on a right one `web.login_succeeded(g, key)`. Key by client AND account."""
    for value in (limit, seconds, lockout):
        if type(value) is not int or value < 1:
            raise ValueError("limit, seconds and lockout must be positive whole numbers")
    path = workers.shared_path("state.sqlite")
    if path is not None:
        return workers.SharedLoginGuard(path, limit, seconds, lockout)  # one limit for all workers
    return LoginGuard(limit, seconds, lockout)


def guard_key(key):
    if type(key) is not str or not key:
        raise ValueError("the key must be a non-empty string")
    return key[:256]


def login_blocked(guard, key):
    return guard.blocked(guard_key(key))


def login_failed(guard, key):
    return guard.failed(guard_key(key))


def login_succeeded(guard, key):
    guard.succeeded(guard_key(key))


def session_lifetime(app, idle=None, absolute=None):
    """idle: seconds without requests before a session ends (default 1800); absolute: maximum age (default 43200)."""
    for value in (idle, absolute):
        if value is not None and (type(value) is not int or not 1 <= value <= 90 * 86400):
            raise ValueError("lifetimes are whole seconds between 1 and 7776000")
    if idle is not None:
        app.session_idle = idle
    if absolute is not None:
        app.session_absolute = absolute
    if app.session_idle > app.session_absolute:
        raise ValueError("idle must not be longer than absolute")


def limits(app, body=None, upload=None):
    for value in (body, upload):
        if value is not None and (type(value) is not int or not 1024 <= value <= 512 * 1024 * 1024):
            raise ValueError("limits must be between 1 KiB and 512 MiB")
    if body is not None:
        app.body_limit = body
    if upload is not None:
        app.upload_limit = upload


def set_timeout(app, seconds):
    if type(seconds) not in (int, float) or not 0 <= seconds <= 3600:
        raise ValueError("timeout must be 0..3600 seconds (0 disables)")
    app.timeout = float(seconds)


def trust_proxy(app, enabled=True):
    app.trust_proxy = bool(enabled)


def allow_embed(app, origins):
    if not isinstance(origins, list) or not all(
            isinstance(o, str) and re.fullmatch(r"https://[A-Za-z0-9.*-]+(:\d+)?", o) for o in origins):
        raise ValueError("expected a list of https origins")
    app.embed = list(origins)


def set_csp(app, policy):
    """Content-Security-Policy for every response; frame-ancestors is added from web.embed."""
    if (not isinstance(policy, str) or not 1 <= len(policy) <= 2000 or not policy.isascii() or not policy.isprintable()
            or "frame-ancestors" in policy.lower() or "," in policy):
        raise ValueError("CSP must be printable ASCII text without frame-ancestors (use web.embed)")
    app.csp = policy


def set_access_log(app, enabled=True):
    app.access_log = bool(enabled)


def on_shutdown(app, fn):
    if not callable(fn):
        raise ValueError("expected a function")
    app.shutdown_hooks.append(fn)


def on_error(app, fn):
    if not callable(fn):
        raise ValueError("expected a function")
    app.error_handler = fn


def static(app, prefix, directory, cache=3600, download=False, index=""):
    app.mounts.append(web_ext.make_mount(prefix, directory, cache, download, index))


def templates(app, directory):
    app.templates = web_ext.TemplateStore(directory)


def view(app, name, context=None, status=200):
    if app.templates is None:
        raise ValueError("call web.templates(app, directory) first")
    return html_response(app.templates.render(name, context or {}), status)


def render_text(source, context=None):
    return web_ext.render(source, context or {})


def openapi(app, title="API", version="1.0.0", description=""):
    if not isinstance(title, str) or not isinstance(version, str):
        raise ValueError("expected title and version text")
    cache = {}

    def spec():
        if cache.get("routes") != len(app.routes):
            cache["spec"] = web_ext.openapi_spec(app, title, version, description)
            cache["routes"] = len(app.routes)
        return cache["spec"]

    route(app, "GET", "/openapi.json", lambda req: json_response(spec()), {"hidden": True})
    route(app, "GET", "/docs", lambda req: html_response(web_ext.docs_page(spec())), {"hidden": True})


def upload_text(file, limit=1024 * 1024):
    if not isinstance(file, dict) or not isinstance(file.get("data"), bytes) or len(file["data"]) > limit:
        raise ValueError("expected a small uploaded file")
    return file["data"].decode("utf-8")


def validate(data, schema, coerce=True):
    return web_ext.validate(data, schema, coerce)


BINDINGS = {"app": App, "route": route, "get": verb_route("GET"), "post": verb_route("POST"), "put": verb_route("PUT"), "patch": verb_route("PATCH"),
            "delete": verb_route("DELETE"), "before": before, "after": after, "serve": serve,
            "text": text_response, "html": html_response, "json": json_response,
            "require_bearer": require_bearer, "session_set": session_set,
            "session_get": session_get, "session_rotate": session_rotate, "session_destroy": session_destroy,
            "session_end_all": session_end_all, "session_lifetime": session_lifetime, "login_guard": login_guard, "login_blocked": login_blocked,
            "login_failed": login_failed, "login_succeeded": login_succeeded, "headers": with_headers, "redirect": redirect,
            "allow_origin": allow_origin, "public_host": public_host, "production": production,
            "group": group, "rate_limit": rate_limit, "abort": abort, "on_error": on_error,
            "limits": limits, "timeout": set_timeout, "trust_proxy": trust_proxy,
            "run": run, "embed": allow_embed, "csp": set_csp, "access_log": set_access_log, "on_shutdown": on_shutdown,
            "static": static, "templates": templates, "view": view, "render": render_text,
            "openapi": openapi, "validate": validate, "save_upload": web_ext.save_upload,
            "upload_text": upload_text, "stream": stream_response, "sse": sse_response,
            "write": out_write, "event": out_event, "heartbeat": out_heartbeat,
            "alive": out_alive, "pause": out_pause, "websocket": websocket,
            "ws_receive": ws_receive, "ws_send": ws_send, "ws_close": ws_close, "ws_open": ws_open,
            "hub": hub, "ws_join": ws_join, "ws_leave": ws_leave, "ws_broadcast": ws_broadcast,
            "ws_count": ws_count}

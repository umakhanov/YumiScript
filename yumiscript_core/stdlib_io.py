"""Trusted-host I/O adapters. Paths use the process working directory."""
import contextlib
import ipaddress
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import tempfile
from urllib import error, parse, request

from .stdlib_data import LIMIT
from . import fsprobe


TEXT_LIMIT = 256 * 1024 * 1024


def read_text(path, limit=None):
    """the author names the path, so an ordinary file may have 256 MiB; what has no size of its own (a device, a pipe, /proc) stays at 8 MiB; limit is the author's own number for both"""
    if limit is not None and (type(limit) is not int or not 0 <= limit <= 1 << 40):
        raise ValueError("limit must be a whole number of bytes, up to 1099511627776")
    with Path(path).open("rb") as stream:
        about = os.fstat(stream.fileno())
        size = about.st_size if stat.S_ISREG(about.st_mode) else 0
        if limit is None:
            limit = TEXT_LIMIT if size > 0 else LIMIT
        data = stream.read(limit + 1) if size <= limit else None
    if data is None or len(data) > limit:
        raise ValueError("file exceeds %s; more with limit = BYTES" % ("%d MiB" % (limit >> 20) if limit and not limit & 1048575 else "%d bytes" % limit))
    return data.decode("utf-8")


read_text.yumiscript_names = True


def _write_node(path, payload):
    """True when `path` is a device, a pipe or a socket (also behind a link): it is written to, never replaced by a file."""
    try:
        mode = os.stat(path).st_mode
    except (OSError, ValueError):
        return False  # the ordinary path reports the error
    if stat.S_ISREG(mode) or stat.S_ISDIR(mode):
        return False
    fd = os.open(path, os.O_WRONLY | os.O_NOCTTY)
    with os.fdopen(fd, "wb", buffering=0) as stream:
        view = memoryview(payload)
        while view:
            view = view[stream.write(view):]
    return True


def write_text(path, text):
    if not isinstance(text, str):
        raise ValueError("expected text")
    path = Path(path)
    if _write_node(path, text.encode("utf-8")):
        return
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            name = stream.name
            stream.write(text.encode("utf-8"))
        os.replace(name, path)
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)


def read_bytes(path):
    with Path(path).open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("file exceeds 8 MiB")
    return list(data)


def write_bytes(path, values):
    from .stdlib_data import octets
    payload = octets(values)
    path = Path(path)
    if _write_node(path, bytes(payload)):
        return
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            name = stream.name
            stream.write(payload)
        os.replace(name, path)
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)


def _append(path, payload):
    """Add to the end of the file; a missing one is created with the rights of write_text (0600).  A device or a pipe is written to, a link is followed."""
    path = str(Path(path))
    if "\0" in path:
        raise ValueError("embedded null byte")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOCTTY, 0o600)
    with os.fdopen(fd, "ab", buffering=0) as stream:
        view = memoryview(payload)
        while view:
            view = view[stream.write(view):]


def append_text(path, text):
    if not isinstance(text, str):
        raise ValueError("expected text")
    _append(path, text.encode("utf-8"))


def append_bytes(path, values):
    from .stdlib_data import octets
    _append(path, bytes(octets(values)))


def make_executable(path):
    """Mark a file owner-executable (mode 0755): the mode an emitted ELF needs; never grants write to others."""
    path = Path(path)
    if not fsprobe.is_file(path):
        raise ValueError("not a regular file")
    path.chmod(0o755)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def http_request(method, url, body=None, headers=None, timeout=10):
    if method not in {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}:
        raise ValueError("unsupported HTTP method")
    if type(timeout) not in (int, float) or not 0 < timeout <= 120:
        raise ValueError("HTTP timeout must be in (0, 120] seconds")
    parts = parse.urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("expected an HTTP(S) URL without embedded credentials")
    if body is not None and not isinstance(body, str):
        raise ValueError("HTTP body must be text")
    if headers is not None and (not isinstance(headers, dict) or
            not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items())):
        raise ValueError("expected text header names and values")
    req = request.Request(url, data=None if body is None else body.encode("utf-8"),
                          headers=headers or {}, method=method)
    try:
        stream = request.build_opener(NoRedirect).open(req, timeout=timeout)
    except error.HTTPError as exc:
        stream = exc
    except (OSError, ValueError):
        raise ValueError("HTTP connection failed") from None
    with stream:
        data = stream.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("HTTP response exceeds 8 MiB")
        return {"status": stream.status, "headers": dict(stream.headers.items()),
                "body": data.decode("utf-8")}


def request_json(method, url, data=None, query=None, headers=None, timeout=10):
    from .stdlib_data import json_encode, json_parse
    if query is not None:
        if not isinstance(query, dict):
            raise ValueError("HTTP query must be a map")
        parts = parse.urlsplit(url)
        extra = parse.urlencode(query, doseq=True)
        url = parts._replace(query="&".join(filter(None, (parts.query, extra)))).geturl()
    if headers is not None and not isinstance(headers, dict):
        raise ValueError("HTTP headers must be a map")
    outgoing = {"Accept":"application/json", **(headers or {})}
    if data is not None:
        outgoing["Content-Type"] = "application/json"
    response = http_request(method, url, None if data is None else json_encode(data), outgoing, timeout)
    media = next((v.split(";",1)[0].strip().lower() for k,v in response["headers"].items()
                  if k.lower() == "content-type"), "")
    if response["body"] and (media == "application/json" or media.endswith("+json")):
        response["json"] = json_parse(response["body"])
    else:
        response["json"] = None
    return response


def contains(network, address):
    return ipaddress.ip_address(address) in ipaddress.ip_network(network, strict=False)


def checked_sql(sql, params):
    if not isinstance(sql, str) or not isinstance(params, (list, dict)):
        raise ValueError("expected SQL text and a list or map of parameters")
    from .stdlib_decimal import Dec  # decimals go in as exact text
    if isinstance(params, list):
        params = [str(x) if isinstance(x, Dec) else x for x in params]
    else:
        params = {k: str(x) if isinstance(x, Dec) else x for k, x in params.items()}
    return sql, params


def transaction(path, statements):
    if not isinstance(statements, list):
        raise ValueError("expected [[SQL, parameters], ...]")
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN")
        # SQL supplied by a caller must not be able to commit a partial batch.
        blocked = {sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT,
                   sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH}
        def authorize(action, *_):
            return sqlite3.SQLITE_DENY if action in blocked else sqlite3.SQLITE_OK
        db.set_authorizer(authorize)
        try:
            return _execute_batch(db, statements)
        finally:
            # Python 3.10 turns set_authorizer(None) into "deny everything" (fixed in 3.11), so install a permissive one.
            db.set_authorizer(lambda *_: sqlite3.SQLITE_OK)


def _execute_batch(db, statements):
    counts = []
    for statement in statements:
        if not isinstance(statement, list) or len(statement) != 2:
            raise ValueError("expected [SQL, parameters]")
        sql, params = checked_sql(*statement)
        counts.append(db.execute(sql, params).rowcount)
    return counts


def execute_sql(path, sql, params=None):
    return transaction(path, [[sql, [] if params is None else params]])[0]


def query_sql(path, sql, params=None):
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA query_only=ON")
        sql, params = checked_sql(sql, [] if params is None else params)
        cursor = db.execute(sql, params)
        names = [entry[0] for entry in cursor.description or ()]
        if len(set(names)) != len(names):
            raise ValueError("duplicate SQL column names; use aliases")
        return [dict(zip(names, (list(v) if isinstance(v, bytes) else v for v in row))) for row in cursor]


def backup_sql(path, destination):
    import os
    from pathlib import Path
    source = Path(path).resolve().as_uri() + "?mode=ro"
    target = Path(destination)
    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    try:
        with contextlib.closing(sqlite3.connect(source, uri=True)) as db:
            with contextlib.closing(sqlite3.connect(target)) as backup:
                db.backup(backup)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def run_process(argv, timeout=10):
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
        raise ValueError("expected a nonempty argument list")
    if type(timeout) not in (int, float) or not 0 < timeout <= 120:
        raise ValueError("timeout must be in (0, 120] seconds")
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        result = subprocess.run(argv, shell=False, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err, timeout=timeout)
        out.seek(0)
        err.seek(0)
        stdout, stderr = out.read(LIMIT + 1), err.read(LIMIT + 1)
        if max(len(stdout), len(stderr)) > LIMIT:
            raise ValueError("process output exceeds 8 MiB")
        return {"code": result.returncode, "stdout": stdout.decode("utf-8"),
                "stderr": stderr.decode("utf-8")}


def threaded_map(fn, items, workers=4):
    """Legacy parallel map: workers run truly in parallel while the caller keeps the interpreter
    lock, so no other YumiScript thread runs meanwhile. Prefer tasks.map for serialized workers."""
    from concurrent.futures import ThreadPoolExecutor
    if type(workers) is not int or not 1 <= workers <= 32:
        raise ValueError("workers must be an integer in 1..32")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, items))


async def gather_calls(functions):
    import asyncio
    return list(await asyncio.gather(*(asyncio.to_thread(fn) for fn in functions)))


def async_gather(functions):
    import asyncio
    if not isinstance(functions, list) or not all(callable(fn) for fn in functions):
        raise ValueError("expected a list of zero-argument functions")
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(gather_calls(functions))
    raise ValueError("gather cannot start inside a running event loop")

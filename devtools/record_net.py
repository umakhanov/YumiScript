#!/usr/bin/env python3
"""Records NETWORK SESSIONS from the existing Python unittest modules into a manifest that selfhost/build/replay_net.yus replays without Python.

    python3 devtools/record_net.py -o tests/manifests/net/test_native_http.json test_native_http

The listed unittest modules run as they are (they keep their verdicts).  While they run, the socket calls of THIS process are observed (connect, accept, send, recv, shutdown,
close, SO_LINGER resets, sleeps of the threads that talk) and so are the programs the tests start (subprocess.Popen / run).  A SESSION is one YumiScript program (`python3 yumiscript.py run
FILE ...`, or a binary a test built from FILE) together with every connection that the Python side of the test made to it or accepted from it.  The Python side of a connection is
the PEER, written down as an ordered scenario of steps (each step is [kind, data]):

    send      the peer sent these bytes                  (the replay sends them)
    expect    the peer received these bytes              (the replay must receive exactly these, after the normalisations below)
    eof       the peer read the end of the stream        (the program shut its side down or closed)
    shutdown  the peer half-closed (SHUT_WR)
    close     the peer closed
    stall     the peer slept while the program had already closed the connection (a LOGICAL event: the replay waits for the program's close, not for time)
    pause     the peer slept and the program had NOT closed: a real pause of that many seconds (reported as a timing dependency)

Ports are not recorded as numbers: every port of the session (the peer's listeners, the program's listeners) is a token {PORT:i} in program text, arguments, environment, output
and (as the bytes \\x01P<i>\\x01) in the bytes.  A program's own listener port is learned by the replay from its banner line on standard output (as the test did) or is given by an
argument.  Spans that vary from run to run are rules: HTTP dates (masked in `expect` as [start, length, "date"]); the WebSocket accept key of a `send` is derived from the key the
program sent ("derive").  What the replay cannot reproduce faithfully is recorded as "unsupported": the reason (TLS, a read timeout of the peer, ...); a reset by SO_LINGER 0 is replayed as a reset (std.net.reset); such a
session is never counted as replayed.

--twice (for the tests that start a YumiScript program with the Python reference and talk to it; the native program built by the seed from the same source is what the
replay runs): the modules run TWICE.  HTTP is compared in a canonical form (the program's answers: status code, sorted lower-case headers without the transport ones, the
body without its framing; its requests to a peer that serves: the same, without user-agent / accept-encoding, JSON without white space between tokens).  What differs
between the two runs is a CAPTURED value ["g", id, class]: the replay takes it from the native program's answer (or its output, "outcaps") and sends it back where the
peer sent it (["u", id]); the peer's clock (["c", offset]) and Telegram Mini App initData (["T", ...]: signed again with the program's bot token, the same age) are made
by the replay.  The order between the threads of the test is kept ("deps": an event waits for what was complete before it started in the recording).  A connection that
cannot be replayed faithfully (randomness of the test, a race of a client library, a failed read) is left out with its test ("excluded"); the rest of the session stays.
The whole temporary directory of the test (also binary files) is the program's {DIR}; a tool of the native set runs from a directory with the siblings it had.
Then devtools/verify_net.py replays the sessions against the native programs and keeps only the methods that are green and whose mutation turns red.

Manifest (JSON, format 4): {"format": 4, "modules": [...], "python": "3.13.x", "sessions": [SESSION...], "methods": {"module.Class.test": {"status": ..., "sessions": [...], "why": ...}}}
"""
import argparse
import base64
import gc
import hashlib
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import weakref
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.gettempdir()).resolve()
MAX_FILES = 60
MAX_BYTES = 300000
GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
INTERNAL = {}         # id(session record) -> what only build_manifest needs (not written)
CHAIN_CAPS = {}       # (directory, main program) -> (captured values of its last run, whether a run wrote to the directory)
STATE_REASON = "state is carried between two runs of the program through the files of its directory (a second start over the first one's data)"
HTTP_DATE = re.compile(rb"[A-Z][a-z]{2}, \d\d [A-Z][a-z]{2} \d{4} \d\d:\d\d:\d\d GMT")

real_Popen = subprocess.Popen
real_sleep = time.sleep
lock = threading.RLock()
state = {"test": "?", "seq": 0, "builds": {}, "errors": []}
sessions = []
conns = {}
tlocal = threading.local()
outcome_of = {}
defined_in = {}
foreign = set()
pending_foreign = []
pending = []           # connections made outside any test (setUpClass): labelled with the class of the next test that starts
MODE = {"twice": False, "native": False}  # --twice: the modules run twice; HTTP is compared in its canonical form and what changes between the two runs is a captured value


def b64(data):
    return base64.b64encode(data).decode("ascii")


def next_seq():
    with lock:
        state["seq"] += 1
        return state["seq"]


def log(conn, kind, data=b"", session=None):
    """One event of the peer, in the order the threads did them: [thread, kind, conn, data].  Consecutive sends / receives of one thread on one connection are one event."""
    s = session if session is not None else (conn.session if conn is not None else None)
    if s is None:
        return
    tid = threading.get_ident()
    with lock:
        last = s.last.get(tid)
        if last is not None and kind in ("send", "expect") and last[1] == kind and last[2] is conn:
            last[3] += data
        else:
            last = [tid, kind, conn, data]
            s.events.append(last)
            s.last[tid] = last
        # when the event was complete, on the axis of the positions of the events (half a step after the event that started last)
        s.ends[id(last)] = len(s.events) - 0.5
        s.walls.setdefault(id(last), time.time())
        s.wall_ends[id(last)] = time.time()


class Conn:
    def __init__(self, role, sock, local_port, peer_port, listener_port=None):
        self.role = role              # "out": the peer connected to a program port; "in": the program connected to a port of the peer
        self.local_port = local_port
        self.peer_port = peer_port
        self.listener_port = listener_port
        self.sockref = weakref.ref(sock)
        self.open_seq = next_seq()
        self.close_seq = None
        self.session = None
        self.flags = set()
        self.dead = False
        self.test = state["test"]
        if self.test == "?":
            pending.append(self)

    def add(self, kind, data=b""):
        log(self, kind, data)


class Session:
    def __init__(self, argv, kwargs):
        self.argv = [str(a) for a in argv]
        kwargs = dict(kwargs)
        if kwargs.get("env") is not None:
            kwargs["env"] = dict(kwargs["env"])      # the test may change its dict after the start
        self.kwargs = kwargs
        self.test = state["test"]
        self.start_seq = next_seq()
        self.conns = []
        self.events = []
        self.ends = {}
        self.walls = {}
        self.wall_ends = {}
        self.last = {}
        self.pid = None
        self.finished = False
        self.how = "exit"
        self.signal_seq = None
        self.rc = None
        self.out = None
        self.err = None
        self.seen = []
        self.program = None
        self.args = []
        self.flags = set()
        self.partial = set()
        self.cwd = kwargs.get("cwd")


# ------------------------------------------------------------------ which session owns a connection (by /proc: who listens on the port, who owns the other end)
def inode_of(port, listen, remote_port=None):
    wanted = "%04X" % port
    for name in ("tcp", "tcp6"):
        try:
            lines = open("/proc/net/" + name).read().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if parts[1].rsplit(":", 1)[1] != wanted:
                continue
            if listen and parts[3] == "0A":
                return parts[9]
            if not listen and parts[3] == "01" and (remote_port is None or parts[2].rsplit(":", 1)[1] == "%04X" % remote_port):
                return parts[9]
    return None


def pids_of(session):
    if session.pid is None:
        return set()
    table = {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                ppid = int(open("/proc/%s/stat" % entry).read().rsplit(")", 1)[1].split()[1])
                table.setdefault(ppid, []).append(int(entry))
            except (OSError, ValueError, IndexError):
                pass
    found, todo = {session.pid}, [session.pid]
    while todo:
        for child in table.get(todo.pop(), []):
            if child not in found:
                found.add(child)
                todo.append(child)
    return found


def owns(session, inode):
    if inode is None:
        return False
    needle = "socket:[%s]" % inode
    for pid in pids_of(session):
        try:
            for fd in os.listdir("/proc/%d/fd" % pid):
                try:
                    if os.readlink("/proc/%d/fd/%s" % (pid, fd)) == needle:
                        return True
                except OSError:
                    pass
        except OSError:
            pass
    return False


starting = []          # programs whose start has not returned yet


def attribute(role, local_port, peer_port):
    # a native program connects before subprocess.Popen has returned to the test: without this wait its first connection belonged to nobody
    for _ in range(1000):
        if not starting:
            break
        real_sleep(0.01)
    with lock:
        live = [s for s in sessions if not s.finished]
    if not live:
        return None
    if len(live) == 1:
        return live[0]
    for _ in range(30):
        inode = inode_of(peer_port, True) if role == "out" else inode_of(peer_port, False, local_port)
        for s in live:
            if owns(s, inode):
                return s
        real_sleep(0.01)
    return None


# ------------------------------------------------------------------ socket observation
NAMES = ("connect", "connect_ex", "accept", "send", "sendall", "recv", "recv_into", "shutdown", "_real_close", "sendto")
orig = {name: getattr(socket.socket, name) for name in NAMES}


def port_of(address):
    return address[1] if isinstance(address, tuple) else 0


def register_conn(role, sock, local_port, peer_port, listener_port=None):
    c = Conn(role, sock, local_port, peer_port, listener_port)
    c.session = attribute(role, local_port, peer_port)
    conns[id(sock)] = c
    if c.session is not None:
        with lock:
            c.session.conns.append(c)
        free = getattr(tlocal, "free", None)
        if role == "out" and free is not None and free[0] == state["test"] and free[1] > 0:
            log(c, "pause", ("%.3f" % free[1]).encode())
        tlocal.free = None
        log(c, "connect" if role == "out" else "accept")
    return c


def stream(sock):
    return sock.family in (socket.AF_INET, socket.AF_INET6) and sock.type & socket.SOCK_STREAM


def s_connect(self, address):
    result = orig["connect"](self, address)
    try:
        if stream(self):
            register_conn("out", self, port_of(self.getsockname()), port_of(address))
    except OSError:
        pass
    return result


def s_connect_ex(self, address):
    result = orig["connect_ex"](self, address)
    if result == 0:
        try:
            register_conn("out", self, port_of(self.getsockname()), port_of(address))
        except OSError:
            pass
    return result


def s_accept(self):
    sock, address = orig["accept"](self)
    try:
        if stream(sock):
            register_conn("in", sock, port_of(sock.getsockname()), port_of(address), port_of(self.getsockname()))
    except OSError:
        pass
    return sock, address


def touch(sock):
    c = conns.get(id(sock))
    if c is not None:
        tlocal.conn = c
    return c


def s_send(self, data, *args):
    c = touch(self)
    n = orig["send"](self, data, *args)
    if c is not None:
        c.add("send", bytes(memoryview(data))[:n])
    return n


def s_sendall(self, data, *args):
    c = touch(self)
    try:
        result = orig["sendall"](self, data, *args)
    except (ConnectionError, BrokenPipeError):
        # the test meant to send all of it and the program closed while it was being written (a message over the limit): the replay sends it all as well and tolerates the closed connection
        if c is not None:
            c.add("send", bytes(memoryview(data)))
        raise
    if c is not None:
        c.add("send", bytes(memoryview(data)))
    return result


def s_recv(self, size, *args):
    c = touch(self)
    try:
        data = orig["recv"](self, size, *args)
    except Exception as error:
        if c is not None:
            c.flags.add("the peer's read timed out" if isinstance(error, socket.timeout) else "the peer's read failed with %s" % type(error).__name__)
        raise
    if c is not None and not (args and args[0] & socket.MSG_PEEK):
        c.add("expect" if data else "eof", data)
    return data


def s_recv_into(self, buffer, nbytes=0, flags=0):
    c = touch(self)
    try:
        n = orig["recv_into"](self, buffer, nbytes, flags)
    except Exception as error:
        if c is not None:
            c.flags.add("the peer's read timed out" if isinstance(error, socket.timeout) else "the peer's read failed with %s" % type(error).__name__)
        raise
    if c is not None and not (flags & socket.MSG_PEEK):
        c.add("expect" if n else "eof", bytes(memoryview(buffer)[:n]))
    return n


def s_shutdown(self, how):
    c = conns.get(id(self))
    result = orig["shutdown"](self, how)
    if c is not None and how in (socket.SHUT_WR, socket.SHUT_RDWR):
        c.add("shutdown")
    return result


def s_real_close(self, *args, **kwargs):
    c = conns.pop(id(self), None)
    if c is not None:
        try:
            linger = struct.unpack("ii", self.getsockopt(socket.SOL_SOCKET, socket.SO_LINGER, 8))
            reset = linger[0] != 0 and linger[1] == 0
        except OSError:
            reset = False
        if reset:
            c.add("reset")       # replayed as an RST (std.net.reset in selfhost/build/replay_net.yus)
        else:
            c.add("close")
        c.close_seq = next_seq()
        c.dead = True
    return orig["_real_close"](self, *args, **kwargs)


def s_sendto(self, *args):
    c = conns.get(id(self))
    if c is not None:
        c.flags.add("datagram")
    return orig["sendto"](self, *args)


def peer_closed(sock):
    """Has the program closed (or reset) its side?  select first: a socket with a timeout would otherwise wait for data before the MSG_PEEK."""
    if sock is None:
        return True
    import select
    try:
        if not select.select([sock], [], [], 0)[0]:
            return False
        return orig["recv"](sock, 1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b""
    except BlockingIOError:
        return False
    except (OSError, ValueError):
        return True


def sleep_hook(seconds):
    c = getattr(tlocal, "conn", None)
    state["sleeping"] = state.get("sleeping", 0) + (1 if c is not None else 0)
    try:
        real_sleep(seconds)
    finally:
        pass
    if c is not None and not c.dead and c.session is not None and seconds > 0:
        log(c, "stall" if peer_closed(c.sockref()) else "pause", ("%.3f" % seconds).encode())
    elif seconds >= 0.2:
        # a sleep of the test while this thread had no open connection (time.sleep(1.2) between two requests of a session test): kept and written as a pause before the
        # next connection this thread makes in the same test, so the replay waits as long as the test did (polling sleeps under 0.2 s are not kept)
        free = getattr(tlocal, "free", None)
        if free is None or free[0] != state["test"]:
            free = [state["test"], 0.0]
        free[1] += seconds
        tlocal.free = free
    if c is not None:
        state["sleeping"] -= 1


def install_ssl_hook():
    import ssl
    original = ssl.SSLContext.wrap_socket

    def wrap(self, sock, *args, **kwargs):
        c = conns.get(id(sock))
        if c is not None:
            c.flags.add("tls (the bytes are encrypted: no plain scenario)")
        return original(self, sock, *args, **kwargs)
    ssl.SSLContext.wrap_socket = wrap


real_kill, real_killpg = os.kill, os.killpg


def signal_session(pid, sig):
    """os.kill / os.killpg of a program the test started (a process group started with start_new_session): the same event as Popen.send_signal"""
    with lock:
        found = [s for s in sessions if s.pid == pid and not s.finished]
    for session in found:
        if session.signal_seq is None and sig in (signal.SIGTERM, signal.SIGKILL, signal.SIGINT):
            session.how = {signal.SIGTERM: "terminate", signal.SIGKILL: "kill", signal.SIGINT: "interrupt"}[sig]
            session.signal_seq = next_seq()
            log(None, "signal", session.how.encode(), session=session)


def kill_hook(pid, sig):
    signal_session(pid, sig)
    return real_kill(pid, sig)


def killpg_hook(pgid, sig):
    signal_session(pgid, sig)
    return real_killpg(pgid, sig)


def install_sqlite_hook():
    """The test's own writes into a program's SQLite database (UPDATE users SET role = ... between two requests) are events of that program's session: ["sql",
    relative path, statement, parameters]; the replay runs them on the file in the program's directory (selfhost/build/replay_net.yus, the sqlite3 program)."""
    import sqlite3
    original = sqlite3.connect

    class Logged:
        def __init__(self, con, path):
            self._con, self._path = con, path

        def __getattr__(self, name):
            return getattr(self._con, name)

        def __setattr__(self, name, value):
            if name.startswith("_"):
                object.__setattr__(self, name, value)
            else:
                setattr(self._con, name, value)        # row_factory, isolation_level: the real connection's

        def executemany(self, sql, seq):
            seq = list(seq)
            result = self._con.executemany(sql, seq)
            for params in seq:
                note_sql(self._path, sql, list(params))
            return result

        def executescript(self, script):
            result = self._con.executescript(script)
            note_sql(self._path, script, [])
            return result

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return self._con.__exit__(*a)

        def execute(self, sql, params=()):
            result = self._con.execute(sql, params)
            if not re.match(r"\s*(SELECT|PRAGMA|WITH)\b", sql, re.I):
                note_sql(self._path, sql, list(params) if isinstance(params, (list, tuple)) else params)
            return result

        def close(self):
            return self._con.close()

    def connect(database, *args, **kwargs):
        con = original(database, *args, **kwargs)
        # only the test's own connections (the reference's code keeps real sqlite3 objects: backup() and the like need them)
        caller = sys._getframe(1).f_code.co_filename
        if str(ROOT / "tests") not in str(Path(caller).resolve()):
            return con
        try:
            path = Path(str(database)).resolve()
        except (OSError, ValueError):
            return con
        if TMP in path.parents:
            return Logged(con, path)
        return con
    sqlite3.connect = connect


def note_sql(path, sql, params):
    with lock:
        found = [x for x in sessions if not x.finished and x.program and x.program.get("dir") and Path(x.program["dir"]) in path.parents]
    if not found:
        return
    session = max(found, key=lambda x: x.start_seq)
    rel = str(path.relative_to(Path(session.program["dir"])))
    log(None, "sql", json.dumps([rel, sql, params]).encode(), session=session)


def install_socket_hooks():
    install_ssl_hook()
    install_sqlite_hook()
    os.kill = kill_hook
    os.killpg = killpg_hook
    socket.socket.connect = s_connect
    socket.socket.connect_ex = s_connect_ex
    socket.socket.accept = s_accept
    socket.socket.send = s_send
    socket.socket.sendall = s_sendall
    socket.socket.recv = s_recv
    socket.socket.recv_into = s_recv_into
    socket.socket.shutdown = s_shutdown
    socket.socket._real_close = s_real_close
    socket.socket.sendto = s_sendto
    time.sleep = sleep_hook


# ------------------------------------------------------------------ the programs the tests start
class Tee:
    """What the test READ of a pipe (lines), kept next to the session."""

    def __init__(self, inner, sink):
        self._inner = inner
        self._sink = sink

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def readline(self, *a):
        line = self._inner.readline(*a)
        self._sink.append(line)
        return line

    def read(self, *a):
        data = self._inner.read(*a)
        self._sink.append(data)
        return data

    def __iter__(self):
        for line in self._inner:
            self._sink.append(line)
            yield line


def collect_files(program):
    parent = program.parent
    found = {}
    if parent != TMP and TMP in parent.parents:
        for p in sorted(parent.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and len(found) < MAX_FILES:
                data = p.read_bytes()
                if len(data) <= MAX_BYTES:
                    try:
                        found[str(p.relative_to(parent))] = data.decode("utf-8")
                    except UnicodeDecodeError:
                        pass
    if program.name not in found:
        found = {program.name: program.read_text()}
    return found


def describe_program(session):
    argv = session.argv
    if MODE["native"] and len(argv) >= 2 and Path(argv[0]).name == "yumiscript" and argv[1] == "run":
        # --native: the test runs its project with the native tool.  What runs is the program of the project, as with yumiscript.py: the replay builds that and talks to it
        argv = [sys.executable, "yumiscript.py", *argv[1:]]
    source, args = None, []
    if len(argv) >= 4 and argv[1].endswith("yumiscript.py") and argv[2] == "run" and not argv[3].startswith("-"):
        source, args = Path(argv[3]), argv[4:]
        session.oracle = True
    elif MODE["twice"] and len(argv) >= 3 and argv[1].endswith("yumiscript.py") and argv[2] == "run" and (len(argv) == 3 or argv[3].startswith("-")):
        # `yumiscript run` in a project directory: the entry of its yumiscript.toml (as yumiscript.py finds it); a run option of the reference (--workers, --release ...) has no native twin
        session.oracle = True
        if len(argv) > 3:
            session.flags.add("a run option of the reference (%s): the native program has no such option" % argv[3])
        try:
            from yumiscript_core.ypm import project_entry
            source = Path(project_entry(Path(session.cwd or ".")))
        except Exception as error:
            session.flags.add("the project entry is not found (%s)" % type(error).__name__)
            return
    else:
        try:
            built = state["builds"].get(str(Path(argv[0]).resolve()))
        except OSError:
            built = None
        if built:
            source, args = Path(built[0]), argv[1:]
            session.oracle = False
            # the module paths in its error positions: the driver run by the reference (native_main.yus, `-- SRC OUT FLAGS`) writes real paths unless
            # --reproducible, `yumic build` writes them relative to the main program unless --absolute-paths; the replay builds it the same way
            session.absolute_paths = ("--reproducible" not in built[1]) if "--" in built[1] else ("--absolute-paths" in built[1])
            session.helpers = [h for h in ("yhp-sqlite", "yhp-tls") if (Path(argv[0]).parent / h).exists()]
    if source is None:
        if len(argv) >= 2 and argv[1].endswith("yumiscript.py"):
            session.oracle = True        # a command of the Python reference (yumiscript.py playground ...): its native twin, if the test ran one, is what is replayed
        session.flags.add("not a program run (a tool command, a helper or a build): no program to replay")
        return
    if not source.is_absolute() and session.cwd is not None:
        # a relative program name is relative to the working directory the test gave the child (`cd app && yumiscript run app.yus`)
        source = Path(session.cwd) / source
    source = source.resolve()
    session.args = args
    if MODE["twice"] and getattr(session, "oracle", False) and "--workers" in args and source.is_file() and TMP in source.parents:
        # `yumiscript.py run APP --workers N` (the reference's supervisor and its workers): the native twin is the native tool's `yumiscript run --workers N APP`
        # (selfhost/cli/yumiscript.yus: the same supervisor contract, YUMI_WORKERS / YUMI_SHARED_DIR, SO_REUSEPORT); the replay builds the tool set and runs it
        at = args.index("--workers")
        if at + 1 < len(args):
            rest = args[:at] + args[at + 2:]
            base = source.parent
            found, binary, dropped = collect_tree(base)
            if dropped:
                session.flags.add("the test's directory holds files the recording does not keep (%s)" % dropped[0])
            dirs = sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_dir() and "__pycache__" not in p.parts)
            session.program = {"path": "selfhost/cli/yumiscript.yus", "tool": "yumiscript", "toolset": ["yumiscript", "yumiscript-vm", "yumic", "yhp-sqlite"],
                               "tree": {"files": found, "bfiles": binary, "dirs": dirs}, "dir": str(base)}
            session.args = ["run", "--workers", args[at + 1], source.name] + rest
            # the workers keep the shared sessions in SQLite: the native std.sqlite finds the yhp-sqlite helper through YUMI_HELPER_DIR (the replay's tool set)
            session.kwargs["env"] = dict(session.kwargs.get("env") or {}, YUMI_HELPER_DIR="{TOOLS}")
            session.oracle = False
            session.snap_dir = base
            session.snap = dir_snapshot(base)
            return
    if ROOT in source.parents:
        session.program = {"path": str(source.relative_to(ROOT))}
        if MODE["twice"] and session.program["path"] in TOOL_SOURCES and not getattr(session, "oracle", False):
            # a tool of the native tool set (`yumiscript`, `yumiscript-sim` ...): the replay builds the whole set (selfhost/cli/yumiscript.yus DIST_TOOLS) and runs this one
            session.program["tool"] = Path(argv[0]).name
            session.tools_dir = str(Path(argv[0]).resolve().parent)
            # the siblings that stood next to it (a tool looks for its siblings there and behaves differently without them)
            session.program["toolset"] = sorted(p.name for p in Path(session.tools_dir).iterdir() if p.name in TOOL_NAMES)
            # the files of the test's temporary directory that its arguments, environment or working directory name (a scenario, a project): written again as {DIR}
            places = [a for a in args] + [str(v) for v in (session.kwargs.get("env") or {}).values()] + [str(session.cwd or "")]
            tools = Path(session.tools_dir)
            named = []
            for place in places:
                try:
                    where = Path(place).resolve()
                except (OSError, ValueError):
                    continue
                if TMP in where.parents and tools not in where.parents and where != tools:
                    named.append(where if where.is_dir() else where.parent)
            if named:
                # the deepest directory that holds every place named (a project directory, the directory of a scenario), never the temporary root itself
                base = Path(os.path.commonpath([str(p) for p in named]))
                if base == TMP or TMP not in base.parents:
                    base = TMP / named[0].relative_to(TMP).parts[0]
                found, binary, dropped = collect_tree(base, skip=tools)
                if dropped:
                    session.flags.add("the test's directory holds files the recording does not keep (%s)" % dropped[0])
                dirs = sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_dir() and "__pycache__" not in p.parts and tools not in p.parents and p != tools)
                session.program["tree"] = {"files": found, "bfiles": binary, "dirs": dirs}
                session.program["dir"] = str(base)
                session.snap_dir = base
                session.snap = dir_snapshot(base)
        elif session.program["path"].startswith("selfhost/cli/"):
            session.flags.add("a command of the tool set (yumiscript and its sibling tools yumiscript-sim, yumiscript-vm, ...): the replay would have to build the whole set first")
    elif source.is_file() and MODE["twice"] and TMP in source.parents:
        # the whole temporary directory of the test (TMP/<its own directory>): the program, its project files and the paths the test gave it (a database next to the
        # project, an upload directory ...) are {DIR}/... in the replay
        base = TMP / source.relative_to(TMP).parts[0]
        found, binary, dropped = collect_tree(base)
        if dropped:
            session.flags.add("the test's directory holds files the recording does not keep (%s)" % dropped[0])
        dirs = sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_dir() and "__pycache__" not in p.parts)
        session.program = {"files": found, "bfiles": binary, "dirs": dirs, "main": str(source.relative_to(base)), "dir": str(base)}
        # the syslib helpers (selfhost/helpers: sqlite) stand next to the native binary, as `yumiscript dist` puts them
        if any(re.search(r"std\.database|sqlite", text) for text in found.values()):
            session.helpers = ["yhp-sqlite"]
        session.snap_dir = base
        session.snap = dir_snapshot(base)
    elif source.is_file():
        session.program = {"files": collect_files(source), "main": source.name, "dir": str(source.parent)}
        session.snap_dir = source.parent
        session.snap = dir_snapshot(source.parent)
    else:
        session.flags.add("the program source is gone")


def collect_tree(base, skip=None):
    """Every file under base: ({relative path: text}, {relative path: base64 of a binary file}, the names of those that are not kept (too big, too many))."""
    found, binary, dropped = {}, {}, []
    for p in sorted(base.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or (skip is not None and skip in p.parents):
            continue
        rel = str(p.relative_to(base))
        data = p.read_bytes()
        if data[:4] == b"\x7fELF":
            continue        # an executable the test built (a compiler, a tool): the replay builds its own from source
        if len(found) + len(binary) >= MAX_FILES or len(data) > MAX_BYTES:
            dropped.append(rel)
            continue
        try:
            found[rel] = data.decode("utf-8")
        except UnicodeDecodeError:
            binary[rel] = b64(data)
    return found, binary, dropped


KEY_MARKER = re.compile(rb"PRIVATE[ \t]+KEY")         # searched after U+2063 (the defang mark) is removed
KEY_PLACEHOLDER = "(a key file of the test: not recorded)\n"


def redact_private_keys(rec):
    """A file of the test's directory that holds a PEM private-key marker is never stored: it becomes a placeholder.  When the program could read it (its name occurs in
    the program's sources, arguments, environment or standard input), the session is not replayable without it: it is pruned with that reason."""
    names = []

    def walk(node):
        if isinstance(node, dict):
            for key in ("files", "bfiles"):
                table = node.get(key)
                if isinstance(table, dict):
                    for name in list(table):
                        data = table[name]
                        raw = data.encode("utf-8", "surrogatepass") if key == "files" else base64.b64decode(data)
                        if KEY_MARKER.search(raw.replace("\u2063".encode(), b"")):
                            names.append(name)
                            if key == "files":
                                table[name] = KEY_PLACEHOLDER
                            else:
                                del table[name]
                                node.setdefault("files", {})[name] = KEY_PLACEHOLDER
            for k, v in node.items():
                if k not in ("files", "bfiles"):
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(rec.get("program"))
    if not names:
        return
    rec["redacted"] = sorted(set(names))
    texts = []

    def gather(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("files",) and isinstance(v, dict):
                    texts.extend(t for n, t in v.items() if t != KEY_PLACEHOLDER)
                elif k != "bfiles":
                    gather(v)
        elif isinstance(node, list):
            for v in node:
                gather(v)
        elif isinstance(node, str):
            texts.append(node)

    gather(rec.get("program"))
    gather(rec.get("args"))
    gather(rec.get("env"))
    gather(rec.get("stdin"))
    joined = "\n".join(texts)
    if any(os.path.basename(n) in joined for n in names):
        rec["unsupported"] = rec["unsupported"] or "the program reads a private key file of the test (%s): a key is never recorded" % ", ".join(os.path.basename(n) for n in rec["redacted"])


def dir_snapshot(directory):
    found = {}
    try:
        for p in directory.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                st = p.stat()
                found[str(p)] = (st.st_size, st.st_mtime_ns)
    except OSError:
        pass
    return found


TOOL_SOURCES = {"selfhost/yumic.yus", "selfhost/vm/yumiscript_vm.yus", "selfhost/ypm/main.yus", "selfhost/cli/edit.yus", "selfhost/cli/sim.yus", "selfhost/cli/yumiscript.yus"}
TOOL_NAMES = {"yumic", "yumiscript-vm", "yumiscript-ypm", "yumiscript-edit", "yumiscript-sim", "yumiscript", "yhp-sqlite", "yhp-tls"}
FOREIGN = re.compile(r"playwright|chrom|firefox|webkit|(?:^|/)node$")


def register(popen, args, kwargs):
    argv = [str(a) for a in args] if isinstance(args, (list, tuple)) else [str(args)]
    if any(FOREIGN.search(a) for a in argv[:2]):
        # a browser (or its driver) talks to the program over sockets this recorder does not see: what the test checked is not in the scenario
        if state["test"] == "?":
            pending_foreign.append(True)
        else:
            foreign.add(state["test"])
    if len(argv) >= 4 and argv[1] == "build" and "-o" in argv:
        try:
            state["builds"][str(Path(argv[argv.index("-o") + 1]).resolve())] = (argv[2], argv)
        except (OSError, IndexError):
            pass
        return None
    if "--" in argv and any("yumic" in a or "selfhost" in a for a in argv[:argv.index("--")]) and len(argv) > argv.index("--") + 2:
        # the compiler driver run by the reference or the VM: DRIVER -- SOURCE OUTPUT [FLAGS]
        at = argv.index("--")
        try:
            state["builds"][str(Path(argv[at + 2]).resolve())] = (argv[at + 1], argv)
        except OSError:
            pass
        return None
    session = Session(argv, kwargs)
    session.pid = popen.pid
    describe_program(session)
    with lock:
        sessions.append(session)
    return session


def finish(popen, rc, out=None, err=None):
    session = getattr(popen, "_rn", None)
    if session is None:
        return
    if not session.finished:
        session.finished = True
        session.rc = rc
        session.end_seq = next_seq()
        if getattr(session, "snap", None) is not None:
            session.wrote = dir_snapshot(session.snap_dir) != session.snap
    if out is not None:
        session.out = out if isinstance(out, str) else out.decode("utf-8", "replace")
    if err is not None:
        session.err = err if isinstance(err, str) else err.decode("utf-8", "replace")


class RecPopen(real_Popen):
    def __init__(self, args, *a, **kw):
        starting.append(self)
        try:
            super().__init__(args, *a, **kw)
            try:
                self._rn = register(self, args, kw)
                if self._rn is not None:
                    if self.stdout is not None:
                        self._rn.seen_out = []
                        self.stdout = Tee(self.stdout, self._rn.seen_out)
                    if self.stderr is not None:
                        self._rn.seen_err = []
                        self.stderr = Tee(self.stderr, self._rn.seen_err)
            except Exception as error:
                self._rn = None
                state["errors"].append("register: %r" % error)
        finally:
            starting.remove(self)

    def send_signal(self, sig):
        session = getattr(self, "_rn", None)
        if session is not None and not session.finished and session.signal_seq is None:
            session.how = {signal.SIGTERM: "terminate", signal.SIGKILL: "kill", signal.SIGINT: "interrupt"}.get(sig, "signal %s" % sig)
            session.signal_seq = next_seq()
            log(None, "signal", session.how.encode(), session=session)
        return super().send_signal(sig)

    def wait(self, timeout=None):
        rc = super().wait(timeout)
        finish(self, rc)
        return rc

    def poll(self):
        rc = super().poll()
        if rc is not None:
            finish(self, rc)
        return rc

    def communicate(self, input=None, timeout=None):
        session = getattr(self, "_rn", None)
        if session is not None and input is not None:
            session.input = input
        out, err = super().communicate(input, timeout)
        finish(self, self.returncode, out, err)
        return out, err


# ------------------------------------------------------------------ the manifest
def tokenise_text(text, ports):
    for i, port in enumerate(ports):
        text = re.sub(r"(?<!\d)%d(?!\d)" % port, "{PORT:%d}" % i, text)
    return text


def tokenise_bytes(data, ports):
    for i, port in enumerate(ports):
        data = re.sub(rb"(?<!\d)%d(?!\d)" % port, b"\x01P%d\x01" % i, data)
    return data


def masked_frames(data):
    """The complete masked (client) WebSocket frames at the start of data: ([["f", first byte, b64 of the UNMASKED payload]], bytes used).  The mask key is random per frame."""
    items, pos = [], 0
    while len(data) - pos >= 2:
        b0, b1 = data[pos], data[pos + 1]
        n, p = b1 & 0x7F, pos + 2
        if not b1 & 0x80:
            break
        if n == 126:
            if len(data) - p < 2:
                break
            n, p = int.from_bytes(data[p:p + 2], "big"), p + 2
        elif n == 127:
            if len(data) - p < 8:
                break
            n, p = int.from_bytes(data[p:p + 8], "big"), p + 8
        if len(data) - p < 4 + n:
            break
        key = data[p:p + 4]
        payload = bytes(c ^ key[i % 4] for i, c in enumerate(data[p + 4:p + 4 + n]))
        items.append(["f", b0, b64(payload)])
        pos = p + 4 + n
    return items, pos


def itemise_event(kind, data, ports, cstate):
    if kind == "expect":
        found = re.findall(rb"Sec-WebSocket-Key: *([A-Za-z0-9+/=]{24})", data, re.I)
        if found:
            cstate.setdefault("keys", []).append(found[-1])
        if cstate.get("upgraded"):
            frames, used = masked_frames(data)
            if frames:
                return frames + (itemise(data[used:], ports, kind, cstate.get("keys", [])) if used < len(data) else [])
    elif data[:20].startswith(b"HTTP/1.1 101"):
        cstate["upgraded"] = True
    return itemise(data, ports, kind, cstate.get("keys", []))


def periodic(raw):
    """[unit, count, tail] when raw is a unit repeated (with a shorter tail), else None."""
    n = len(raw)
    pi = [0] * n
    k = 0
    for i in range(1, n):
        while k and raw[i] != raw[k]:
            k = pi[k - 1]
        if raw[i] == raw[k]:
            k += 1
        pi[i] = k
    period = n - pi[-1]
    if period <= n // 2:
        count = n // period
        return raw[:period], count, raw[count * period:]
    return None


def literal_items(raw):
    """Literal bytes; a long periodic block (a pattern repeated many times, also after a short header such as a masked WebSocket frame's) is ["x", b64(unit), count]
    followed by the tail, so that a 1 MB payload is a few bytes of manifest."""
    n = len(raw)
    if n >= 2048:
        for off in (0, 16):
            found = periodic(raw[off:])
            if found:
                unit, count, tail = found
                out = [["b", b64(raw[:off])]] if off else []
                out.append(["x", b64(unit), count])
                if tail:
                    out.append(["b", b64(tail)])
                return out
    return [["b", b64(raw)]]


def itemise(data, ports, kind, key_seen):
    """Bytes -> items: ["b", b64] literal, ["r", byte, n] a long run of one byte, ["p", i] a port, ["d"] an HTTP date (expect), ["w"] a WebSocket accept key derived from the
    key the program sent (send)."""
    parts = []
    if ports:
        parts.append(rb"(?<!\d)(?P<port>(?:%s))(?!\d)" % b"|".join(b"%d" % p for p in ports))
    if kind == "expect":
        parts.append(rb"(?P<date>%s)" % HTTP_DATE.pattern)
        parts.append(rb"(?:(?<=Sec-WebSocket-Key: )|(?<=sec-websocket-key: ))(?P<key>[A-Za-z0-9+/]{22}==)")
        # a request id (12 lower-case hex characters with a digit and a letter among them) is random in every run: the Python tests mask the same way (\\b[0-9a-f]{12}\\b)
        parts.append(rb"(?:(?<=X-Request-ID: )|(?<=x-request-id: )|(?<=<code>))(?P<rid0>[0-9a-f]{12})(?=\r|</code>)")
        # the number of pieces a body arrived in and the biggest piece depend on how the bytes were cut by the network: the Python tests split the answer there (";chunks") or bound the piece
        if b";chunks=" in data:
            # the figure's own digits change the Content-Length of the answer: a number of any length
            parts.append(rb"(?<=Content-Length: )(?P<clen>[0-9]+)")
        parts.append(rb"(?<=;chunks=)(?P<chunks>[0-9]+)")
        parts.append(rb"(?<=;biggest=)(?P<big>[0-9]+)")
        parts.append(rb"(?<![0-9A-Za-z_])(?P<rid>(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{12})(?![0-9A-Za-z_])")
    accept = None
    if kind == "send" and key_seen:
        accept = base64.b64encode(hashlib.sha1(key_seen[-1] + GUID).digest())
        parts.append(rb"(?P<accept>%s)" % re.escape(accept))
    parts.append(rb"(?P<run>(?P<rb>.)(?P=rb){63,})")
    items, pos = [], 0
    for m in re.finditer(b"|".join(parts), data, re.S):
        if m.start() > pos:
            items += literal_items(data[pos:m.start()])
        if m.groupdict().get("port") is not None:
            items.append(["p", ports.index(int(m.group("port")))])
        elif kind == "expect" and m.groupdict().get("date") is not None:
            items.append(["d"])
        elif kind == "expect" and m.groupdict().get("key") is not None:
            items.append(["k"])
        elif kind == "expect" and (m.groupdict().get("rid") is not None or m.groupdict().get("rid0") is not None):
            items.append(["i"])
        elif kind == "expect" and m.groupdict().get("clen") is not None:
            items.append(["v", 0, 0])
        elif kind == "expect" and m.groupdict().get("chunks") is not None:
            items.append(["v", 0, 0])
        elif kind == "expect" and m.groupdict().get("big") is not None:
            recorded = int(m.group("big"))
            items.append(["v", 4096 if recorded == 4096 else 327680, 0])
        elif accept is not None and m.groupdict().get("accept") is not None:
            items.append(["w"])
        else:
            items.append(["r", m.group("rb")[0], m.end() - m.start()])
        pos = m.end()
    if pos < len(data):
        items += literal_items(data[pos:])
    return items


# ------------------------------------------------------------------ --twice: HTTP in canonical form, values that change between two passing runs
# HTTP answers are compared in a CANONICAL form, the same in this recorder and in replay_net.yus: the status line, then the header lines with lower-case names sorted by
# name (a stable sort: repeated headers keep their order) without the headers that describe the transport or the server rather than the answer (DROP_HEADERS), then the
# body without its framing (a chunked body is decoded, Content-Length is implied by the body).  What the program sends is otherwise compared byte for byte.
WORKER_INDEX = re.compile(rb'(?<="worker": ")[0-9]+(?=")')
DROP_HEADERS = {b"server", b"date", b"connection", b"keep-alive", b"content-length", b"transfer-encoding"}
REQUEST_LINE = re.compile(rb"([A-Z]+) (?:/|http)")
# the byte classes of a captured value (the narrowest that holds both recorded values; the value ends at the first byte outside its class)
CLASSES = [b"0123456789", b"0123456789abcdef", b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
           b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_+/=."]
TOKEN = set(CLASSES[-1])
ETAG = re.compile(rb"(?<=\netag: )[^\r\n]+")
# a time of the program's clock written as ISO 8601 (2026-12-11T07:19:57.712458+00:00): a captured value of its own class
ISO_TIME = re.compile(rb"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:?[0-9]{2})?(?![0-9])")
ISO_CLASS = "0123456789-:T.+Z "


# what describes the client program rather than its request (the reference is a Python program, the native one is not): left out of a request the peer receives
DROP_REQUEST_HEADERS = DROP_HEADERS | {b"user-agent", b"accept-encoding"}


class Canon:
    """One direction of an HTTP connection in canonical form: the answers of the program (requests=False) or the requests of the program to a peer that serves
    (requests=True: the request line, the sorted headers without DROP_REQUEST_HEADERS, the body without its framing)."""
    def __init__(self, requests=False):
        self.mode, self.buf, self.rem, self.methods, self.requests = "head", b"", 0, [], requests
        self.json, self.in_string, self.escaped = False, False, False

    def body(self, data):
        """A JSON request body without the white space between its tokens (", " and ":" are the same JSON as "," and ":"); strings are kept byte for byte."""
        if not self.json:
            return data
        out = bytearray()
        for b in data:
            if self.in_string:
                out.append(b)
                if self.escaped:
                    self.escaped = False
                elif b == 0x5C:
                    self.escaped = True
                elif b == 0x22:
                    self.in_string = False
            elif b in (0x20, 0x09, 0x0A, 0x0D):
                continue
            else:
                out.append(b)
                if b == 0x22:
                    self.in_string = True
        return bytes(out)

    def note_send(self, data):
        m = REQUEST_LINE.match(data)
        if m:
            self.methods.append(m.group(1))

    def request_head(self, head):
        lines = head.split(b"\r\n")
        hs = []
        for line in lines[1:]:
            name, _, value = line.partition(b":")
            hs.append((name.strip().lower(), value.strip()))
        keep = sorted([h for h in hs if h[0] not in DROP_REQUEST_HEADERS], key=lambda h: h[0])
        out = lines[0] + b"\r\n" + b"".join(n + b": " + v + b"\r\n" for n, v in keep) + b"\r\n"
        chunked = any(n == b"transfer-encoding" and b"chunked" in v.lower() for n, v in hs)
        length = [v for n, v in hs if n == b"content-length"]
        self.json, self.in_string, self.escaped = any(n == b"content-type" and b"json" in v.lower() for n, v in hs), False, False
        if any(n == b"upgrade" for n, v in hs):
            self.mode = "raw"
        elif chunked:
            self.mode = "size"
        elif length and int(length[0]) > 0:
            self.mode, self.rem = "len", int(length[0])
        else:
            self.mode = "head"
        return out

    def head(self, head):
        if self.requests:
            return self.request_head(head)
        lines = head.split(b"\r\n")
        try:
            code = int(lines[0].split(b" ")[1])
        except (IndexError, ValueError):
            self.mode = "raw"
            return head + b"\r\n\r\n"
        hs = []
        for line in lines[1:]:
            name, _, value = line.partition(b":")
            hs.append((name.strip().lower(), value.strip()))
        keep = sorted([h for h in hs if h[0] not in DROP_HEADERS], key=lambda h: h[0])
        # the status line without its reason phrase (informative only: "422 Unprocessable Content" and "422 Unprocessable Entity" are the same answer)
        out = b" ".join(lines[0].split(b" ")[:2]) + b"\r\n" + b"".join(n + b": " + v + b"\r\n" for n, v in keep) + b"\r\n"
        chunked = any(n == b"transfer-encoding" and b"chunked" in v.lower() for n, v in hs)
        length = [v for n, v in hs if n == b"content-length"]
        if code == 101:
            self.mode = "raw"
        elif 100 <= code < 200:
            self.mode = "head"
            return out
        method = self.methods.pop(0) if self.methods else b"GET"
        if code == 101:
            pass
        elif method == b"HEAD" or code in (204, 304):
            self.mode = "head"
        elif chunked:
            self.mode = "size"
        elif length:
            self.mode, self.rem = "len", int(length[0])
            if self.rem == 0:
                self.mode = "head"
        else:
            self.mode = "eof"
        return out

    def feed(self, data):
        out = b""
        self.buf += data
        while self.buf:
            if self.mode in ("raw", "eof"):
                out, self.buf = out + self.buf, b""
            elif self.mode == "head":
                if self.requests:
                    if not re.match(rb"[A-Z]*$", self.buf[:8]) and not REQUEST_LINE.match(self.buf):
                        self.mode = "raw"
                        continue
                elif not b"HTTP/".startswith(self.buf[:5]):
                    self.mode = "raw"
                    continue
                at = self.buf.find(b"\r\n\r\n")
                if at < 0:
                    break
                head, self.buf = self.buf[:at], self.buf[at + 4:]
                out += self.head(head)
            elif self.mode in ("len", "data"):
                piece = self.buf[:self.rem]
                out, self.buf, self.rem = out + (self.body(piece) if self.requests else piece), self.buf[len(piece):], self.rem - len(piece)
                if self.rem == 0:
                    self.mode = "head" if self.mode == "len" else "crlf"
            elif self.mode == "size":
                at = self.buf.find(b"\r\n")
                if at < 0:
                    break
                size = int(self.buf[:at].split(b";")[0].strip() or b"0", 16)
                self.buf = self.buf[at + 2:]
                self.mode, self.rem = ("trailer", 0) if size == 0 else ("data", size)
            elif self.mode == "crlf":
                if len(self.buf) < 2:
                    break
                self.buf, self.mode = self.buf[2:], "size"
            elif self.mode == "trailer":
                at = self.buf.find(b"\r\n")
                if at < 0:
                    break
                line, self.buf = self.buf[:at], self.buf[at + 2:]
                if not line:
                    self.mode = "head"
        return out


def first_line_of(session, c):
    for _t, kind, conn, data in session.events:
        if conn is c and kind == "send":
            return re.sub(rb"[0-9]+", b"N", data.split(b"\r\n", 1)[0])
    return b""


def excluded_conns(session, twin):
    """Connections that cannot be replayed faithfully (a read of the peer failed or timed out, TLS ...) in either run: ({id(conn)} of both runs, {test: reason}).  They
    are left out of the scenario; the methods they belong to are not counted, the others of the session still are."""
    marks = {}
    for s in [session] + ([twin] if twin is not None else []):
        for c in s.conns:
            if c.flags:
                marks[(c.test, first_line_of(s, c))] = sorted(c.flags)[0]
    ids, why = set(), {}
    for s in [session] + ([twin] if twin is not None else []):
        for c in s.conns:
            key = (c.test, first_line_of(s, c))
            if key in marks:
                ids.add(id(c))
                why[c.test] = marks[key]
    return ids, why


def canonical_events(session, skip=frozenset()):
    """The events of a session with every HTTP answer in canonical form ([tid, kind, conn, data]; an expect that holds no canonical byte yet is left out) and the
    connections that are HTTP (the peer's first step on them is a request)."""
    canon, decided, out, origin = {}, set(), [], []
    for index, (tid, kind, c, data) in enumerate(session.events):
        if c is not None and id(c) in skip:
            continue
        if kind in ("pause", "stall") and out and out[-1][1] == kind and out[-1][0] == tid and out[-1][2] is c:
            # a wait that polls (subprocess.wait with a timeout sleeps in small steps): one pause of the whole time
            out[-1][3] = b"%.3f" % (float(out[-1][3]) + float(data))
            continue
        if c is not None and kind in ("send", "expect"):
            if id(c) not in decided:
                decided.add(id(c))
                if kind == "send" and c.role == "out" and REQUEST_LINE.match(data):
                    canon[id(c)] = Canon()
                elif kind == "expect" and c.role == "in" and REQUEST_LINE.match(data):
                    canon[id(c)] = Canon(requests=True)
            k = canon.get(id(c))
            if k is not None:
                if kind == "send":
                    k.note_send(data)
                else:
                    data = k.feed(data)
                    if not data:
                        continue
        out.append([tid, kind, c, data])
        origin.append(index)
    session.origin = origin
    return out, {k: ("requests" if v.requests else True) for k, v in canon.items()}


def threads_of(events):
    order, by = [], {}
    for pos, e in enumerate(events):
        if e[0] not in by:
            by[e[0]] = []
            order.append(e[0])
        by[e[0]].append(pos)
    return [by[t] for t in order]


def conn_key(events, positions, ports):
    """What identifies a connection between the two runs: its role and the first line of the peer's first send (ports as tokens, long tokens masked)."""
    for pos in positions:
        if events[pos][1] == "send":
            line = tokenise_bytes(events[pos][3], ports).split(b"\r\n", 1)[0]
            return (events[pos][2].role, re.sub(rb"[A-Za-z0-9_\-]{16,}", b"T", line))
    return (events[positions[0]][2].role if events[positions[0]][2] is not None else None, b"")


def align(ea, eb, ports_a, ports_b):
    """{position in ea: position in eb} when every connection of run A has a counterpart in run B (the same role and first request, in the same order among the
    connections with that request) with the same steps, else a text (why not).  Threads are not compared: a pool hands the requests to its threads in any order."""
    def steps(events):
        by, order = {}, []
        for pos, e in enumerate(events):
            key = id(e[2]) if e[2] is not None else None
            if key not in by:
                by[key] = []
                if key is not None:
                    order.append(key)
            by[key].append(pos)
        return by, order
    ba, oa = steps(ea)
    bb, ob = steps(eb)
    if len(oa) != len(ob):
        return "the two runs made a different number of connections"
    queue = {}
    for key in ob:
        queue.setdefault(conn_key(eb, bb[key], ports_b), []).append(key)
    pairs, unstable = {}, []
    for key in oa:
        q = queue.get(conn_key(ea, ba[key], ports_a))
        if not q:
            return "a connection of the first run has no counterpart in the second"
        xa, xb = ba[key], bb[q.pop(0)]
        ka, kb = [ea[p][1] for p in xa], [eb[p][1] for p in xb]

        def loose(events, positions):
            kept = []
            for p in positions:
                if events[p][1] == "eof" or (events[p][1] == "shutdown" and kept and events[kept[-1]][1] == "shutdown"):
                    continue
                kept.append(p)
            return kept
        if ka != kb and [ea[p][1] for p in loose(ea, xa)] == [eb[p][1] for p in loose(eb, xb)]:
            # whether the peer saw the end of the stream before it closed (and how often a client library shut its side down) is a race of the client library: that
            # end is not checked on this connection
            keep = loose(ea, xa)
            for p in xa:
                if p not in keep:
                    pairs[p] = None
            xa, xb = keep, loose(eb, xb)
        if [ea[p][1] for p in xa] != [eb[p][1] for p in xb]:
            unstable.append((ea[xa[0]][2], eb[xb[0]][2], "the connection had different steps in the two runs (%s: %s / %s)" % (
                conn_key(ea, xa, ports_a)[1][:60].decode("latin-1"), ",".join(ea[p][1] for p in xa)[:120], ",".join(eb[p][1] for p in xb)[:120])))
            continue
        pairs.update(zip(xa, xb))
    if unstable:
        return unstable
    xa, xb = ba.get(None, []), bb.get(None, [])
    if [ea[p][1] for p in xa] != [eb[p][1] for p in xb]:
        return "the two runs ended the program differently"
    pairs.update(zip(xa, xb))
    return pairs


def same_length_masks(data):
    """Dates and request ids replaced by fixed bytes of the same length: they are rules of their own, not captured values."""
    data = HTTP_DATE.sub(b"Thu, 01 Jan 1970 00:00:00 GMT", data)
    return re.sub(rb"(?<![0-9A-Za-z_])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{12}(?![0-9A-Za-z_])", b"r" * 12, data)


def with_ports(data, ports_from, ports_to):
    for p, q in zip(ports_from, ports_to):
        data = re.sub(rb"(?<!\d)%d(?!\d)" % p, b"%d" % q, data)
    return data


def value_class(a, b, after):
    """["set", chars] when both values fit a class and the byte after them does not, ["until", byte] when they end at a byte they do not hold, else None."""
    for cls in CLASSES:
        s = set(cls)
        if a and b and set(a) <= s and set(b) <= s and (after is None or after not in s):
            return ["set", cls.decode()]
    if after is not None and after not in a and after not in b and a and b:
        return ["until", after]
    return None


def varying_spans(da, db, ports_a, ports_b):
    """The spans of da (with their counterparts in db) that differ between the two runs, widened to whole tokens: [(i1, i2, j1, j2)]."""
    import difflib
    ca = same_length_masks(da)
    cb = same_length_masks(with_ports(db, ports_b, ports_a))
    if ca == cb:
        return []
    # the common start and end first (a big body that differs in one value stays cheap)
    head = 0
    while head < min(len(ca), len(cb)) and ca[head] == cb[head]:
        head += 1
    tail = 0
    while tail < min(len(ca), len(cb)) - head and ca[-1 - tail] == cb[-1 - tail]:
        tail += 1
    ma, mb = ca[head:len(ca) - tail], cb[head:len(cb) - tail]
    if len(ma) * len(mb) > 4e8:
        raise ValueError("the two runs differ over %d bytes" % max(len(ma), len(mb)))
    spans = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ma, mb, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        i1, i2, j1, j2 = i1 + head, i2 + head, j1 + head, j2 + head
        while i1 > 0 and j1 > 0 and ca[i1 - 1] in TOKEN and cb[j1 - 1] in TOKEN and ca[i1 - 1] == cb[j1 - 1]:
            i1, j1 = i1 - 1, j1 - 1
        while i2 < len(ca) and j2 < len(cb) and ca[i2] in TOKEN and cb[j2] in TOKEN and ca[i2] == cb[j2]:
            i2, j2 = i2 + 1, j2 + 1
        if spans and i1 <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(i2, spans[-1][1]), spans[-1][2], max(j2, spans[-1][3]))
        else:
            spans.append((i1, i2, j1, j2))
    return spans


def normal_send(data, ports):
    """A send as it is compared between the two runs: ports as tokens, a WebSocket key masked, client frames unmasked (their mask is random)."""
    data = tokenise_bytes(data, ports)
    data = HTTP_DATE.sub(b"DATE", data)      # the peer's own clock (a Date header of an answer the peer sends): the replay sends the recorded one
    data = re.sub(rb"(?i)(sec-websocket-key: *)[A-Za-z0-9+/=]+", rb"\1KEY", data)
    head = b""
    if REQUEST_LINE.match(data) and b"\r\n\r\n" in data:
        at = data.index(b"\r\n\r\n") + 4
        head, data = data[:at], data[at:]
    frames, used = masked_frames(data)
    if frames and used == len(data):
        data = b"".join(b"F%d:" % f[1] + base64.b64decode(f[2]) for f in frames)
    return head + data


def output_of(session):
    """What the test read line by line (the banner) and what communicate() returned afterwards: together they are the whole output."""
    seen = "".join(x if isinstance(x, str) else x.decode("utf-8", "replace") for x in getattr(session, "seen_out", []))
    if session.out is None:
        return seen
    if not seen or session.out in seen:
        return seen or session.out
    return seen + session.out


def ports_of(session):
    ports = []
    for c in session.conns:
        port = c.listener_port if c.role == "in" else c.peer_port
        if port not in ports:
            ports.append(port)
    return ports


def output_caps(session, twin, ports):
    """Values in the program's standard output that change between the two runs (a token in the banner the test then sends back): [(id, value, value of run B,
    prefix of its line, class)] or a text (why not)."""
    if twin is None:
        return []
    a = tokenise_text(output_of(session), ports).encode()
    b = tokenise_text(output_of(twin), ports_of(twin)).encode()
    if a == b:
        return []
    try:
        spans = varying_spans(a, b, [], [])
    except ValueError as error:
        return "the program's output changes between the two runs: " + str(error)
    caps = []
    for i1, i2, j1, j2 in spans:
        va, vb = a[i1:i2], b[j1:j2]
        cls = value_class(va, vb, a[i2] if i2 < len(a) else 10)
        if cls is None or cls[0] != "set" or b"\n" in va or b"{PORT:" in va:
            return "the program's output changes between the two runs in a way that is not one value (%r / %r)" % (va[:40], vb[:40])
        line_start = a.rfind(b"\n", 0, i1) + 1
        caps.append(("o%d" % len(caps), va, vb, a[line_start:i1].decode("utf-8", "replace"), cls[1]))
    return caps


def twin_plan(session, events, twin, ports, skip=frozenset(), outcaps=(), prior=()):
    """For the canonical events of run A and the session of run B: {position: [(start, end, item)]} (captured values in expects, ["u", id] in sends) or a text (why
    the session cannot be replayed from this recording)."""
    if twin is None:
        return "no second recording of this session (the two runs did not start the same programs)"
    eb, _ = canonical_events(twin, skip)
    ports_b = []
    for c in twin.conns:
        port = c.listener_port if c.role == "in" else c.peer_port
        if port not in ports_b:
            ports_b.append(port)
    if len(ports_b) != len(ports):
        return "the two runs used a different number of ports"
    pairs = align(events, eb, ports, ports_b)
    if isinstance(pairs, (str, list)):
        return pairs
    # connections with the same first request that overlapped in time: the k-th answers of each are compared with each other too
    siblings = {}
    by_conn = {}
    for pos, e in enumerate(events):
        if e[2] is not None:
            by_conn.setdefault(id(e[2]), []).append(pos)
    span_of = {}
    for key, positions in by_conn.items():
        o = [session.origin[p] for p in positions]
        span_of[key] = (min(o), max(session.ends.get(id(session.events[x]), x + 0.5) for x in o))
    groups = {}
    for key, positions in by_conn.items():
        groups.setdefault(conn_key(events, positions, ports), []).append(key)
    for members in groups.values():
        if len(members) < 2:
            continue
        # a sweep over the connections by their start: each is compared with those that overlap it in time (a pool keeps that number small)
        members = sorted(members, key=lambda k: span_of[k][0])
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                if span_of[b][0] >= span_of[a][1]:
                    break
                pa, pb = by_conn[a], by_conn[b]
                if [events[p][1] for p in pa] != [events[p][1] for p in pb]:
                    continue
                for x, y in zip(pa, pb):
                    if events[x][1] == "expect" and events[x][3] != events[y][3]:
                        siblings.setdefault(x, []).append(y)
                        siblings.setdefault(y, []).append(x)
    last_read = {}
    for key, positions in by_conn.items():
        kinds = [events[p][1] for p in positions]
        reads = [p for p in positions if events[p][1] == "expect"]
        # nothing but closing after it (a client that closes, or lets the garbage collector close, a reply it read only in part)
        if reads and all(events[p][1] in ("close", "shutdown", "reset", "pause", "stall") for p in positions[positions.index(reads[-1]) + 1:]):
            last_read[reads[-1]] = True
    tokens = sorted({str(v) for s0 in (session, twin) for v in (s0.kwargs.get("env") or {}).values() if BOT_TOKEN.match(str(v))})
    # secrets of the program (environment values) that a webhook signature of the peer may be made with
    keys = sorted({str(v) for s0 in (session, twin) for k, v in (s0.kwargs.get("env") or {}).items() if os.environ.get(k) != v and 8 <= len(str(v)) <= 200})
    twin.origin = twin.origin if hasattr(twin, "origin") else []
    # prior: the values captured by the run this one is chained to (a second start over the same directory reads a token the first run issued)
    plan, caps, bad = {}, list(prior) + [(cid, va, vb) for cid, va, vb, _p, _c in outcaps], []
    for pos, (tid, kind, c, da) in enumerate(events):
        if pairs.get(pos, 0) is None:
            plan[pos] = "drop"
            continue
        if kind not in ("send", "expect"):
            continue
        db = eb[pairs[pos]][3]
        if kind == "expect" and da != db and last_read.get(pos):
            # the last read on a connection that the peer then closed: how much of the answer it held depends on how the bytes were cut (a client that reads only the
            # status line): only the part that both runs read is expected
            ca, cb = same_length_masks(da), same_length_masks(with_ports(db, ports_b, ports))
            if ca.startswith(cb) or cb.startswith(ca):
                n = min(len(ca), len(cb))
                da = events[pos][3] = da[:n]
                db = db[:n] if len(db) == len(cb) else db
            else:
                # an HTTP answer whose head both runs read, and whose body only one run's client had buffered (urlopen used as a probe, the body never read):
                # only the heads are expected (their varying values are handled below as usual)
                ha, hb = da.find(b"\r\n\r\n"), db.find(b"\r\n\r\n")
                if ha >= 0 and hb >= 0 and da.startswith(b"HTTP/") and (len(da) == ha + 4) != (len(db) == hb + 4):
                    da = events[pos][3] = da[:ha + 4]
                    db = db[:hb + 4]
        if kind == "expect":
            spans = []
            for m in ETAG.finditer(da):
                spans.append((m.start(), m.end(), None))
            # the number of the worker that answered (`yumiscript run --workers N`, "worker": "K") depends on which worker accepted the connection: a value of the run
            for m in WORKER_INDEX.finditer(da):
                spans.append((m.start(), m.end(), "worker"))
            for m in ISO_TIME.finditer(da):
                if m.group(0) not in db and m.end() < len(da) and da[m.end()] not in ISO_CLASS.encode():
                    spans.append((m.start(), m.end(), "iso"))
            try:
                varying = [(i1, i2, db[j1:j2]) for i1, i2, j1, j2 in varying_spans(da, db, ports, ports_b)]
                # the same request on a connection that overlapped this one (a pool of threads): what differs between their answers depends on the order in which the
                # program served them
                for sib in siblings.get(pos, []):
                    varying += [(i1, i2, events[sib][3][j1:j2]) for i1, i2, j1, j2 in varying_spans(da, events[sib][3], ports, ports)]
            except ValueError as error:
                bad.append((c, eb[pairs[pos]][2], str(error)))
                continue
            for i1, i2, vb in sorted(varying):
                hit = [k for k, (s0, e0, _v) in enumerate(spans) if s0 < i2 and i1 < e0]
                if hit:
                    k = hit[0]
                    s0, e0, v0 = spans[k]
                    if s0 <= i1 and i2 <= e0:
                        continue
                    if (s0, e0) != (i1, i2):
                        spans[k] = (min(s0, i1), max(e0, i2), None)
                    continue
                spans.append((i1, i2, vb))
            spans.sort()
            items = []
            for i1, i2, vb in spans:
                va = da[i1:i2]
                if vb == "iso":
                    cid = sum(1 for x in caps if isinstance(x[0], int))
                    caps.append((cid, va, va))
                    items.append((i1, i2, ["g", cid, "set", ISO_CLASS]))
                    continue
                if vb == "worker":
                    cid = sum(1 for x in caps if isinstance(x[0], int))
                    caps.append((cid, va, va))
                    items.append((i1, i2, ["g", cid, "set", "0123456789"]))
                    continue
                vb = vb if vb is not None else va
                if i2 >= len(da):
                    bad.append((c, eb[pairs[pos]][2], "a value that changes between the two runs ends a read of the peer (%r)" % va[:40]))
                    break
                cls = value_class(va, vb, da[i2])
                if cls is None:
                    bad.append((c, eb[pairs[pos]][2], "a value that changes between the two runs has no clear end (%r / %r)" % (va[:40], vb[:40])))
                    break
                cid = sum(1 for x in caps if isinstance(x[0], int))
                caps.append((cid, va, vb))
                items.append((i1, i2, ["g", cid] + cls))
            if items:
                plan[pos] = items
        else:
            wa = session.walls.get(id(session.events[session.origin[pos]]), time.time())
            wb = twin.walls.get(id(twin.events[twin.origin[pairs[pos]]]), time.time())
            sa = send_spans(da, [(cid, va) for cid, va, _vb in caps], wa, tokens, keys)
            sb = send_spans(db, [(cid, vb) for cid, _va, vb in caps], wb, tokens, keys)
            xa, xb = normal_send(placed(da, sa), ports), normal_send(placed(db, sb), ports_b)
            if xa != xb:
                # a value of the test itself (a random event id, a code it read from another program): run A's bytes are sent.  When the program needed
                # its own value there (a code it issued in this replay), the native replay fails and devtools/verify_net.py leaves the method out
                session.literal_sends = getattr(session, "literal_sends", 0) + 1
            if any(item is not None for _x0, _x1, item, _ph in sa):
                plan[pos] = [(x0, x1, item) for x0, x1, item, _ph in sa if item is not None]
    if bad:
        return bad
    session.final_caps = [x for x in caps if isinstance(x[0], int)]
    return plan


CLOCK = re.compile(rb"(?<![0-9])1[0-9]{9}(?![0-9])")
INIT_DATA = re.compile(rb"auth_date=[0-9]{9,11}(?:&[A-Za-z0-9_]+=[^&\"\s\\]*)*")
BOT_TOKEN = re.compile(r"^[0-9]{3,}:[A-Za-z0-9_-]{4,}$")


def init_data_item(text, wall, tokens):
    """["T", ...] for Telegram Mini App initData signed (as a Telegram client signs it) with one of the program's bot tokens: the replay signs it again with its own
    clock (the same age), because the program refuses initData that is too old.  None when it is not signed with a token of the program (tampered, foreign)."""
    import hmac
    from urllib.parse import unquote_plus
    pairs = [part.split(b"=", 1) for part in text.split(b"&")]
    if any(len(p) != 2 for p in pairs) or pairs[-1][0] != b"hash" or not re.fullmatch(rb"[0-9a-f]{64}", pairs[-1][1]):
        return None
    fields = [(k.decode(), unquote_plus(v.decode("utf-8", "replace"))) for k, v in pairs[:-1]]
    auth = dict(fields).get("auth_date")
    check = "\n".join("%s=%s" % (k, v) for k, v in sorted(fields))
    for token in tokens:
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        if hmac.new(secret, check.encode(), hashlib.sha256).hexdigest().encode() == pairs[-1][1]:
            template = "\n".join("%s=%s" % (k, "\x01A\x01" if k == "auth_date" else v) for k, v in sorted(fields))
            out = b"&".join(k + b"=" + (b"\x01A\x01" if k == b"auth_date" else b"\x01H\x01" if k == b"hash" else v) for k, v in pairs)
            return ["T", b64(out), b64(template.encode()), int(auth) - int(wall), b64(token.encode())]
    return None


SIGNATURE = re.compile(rb"t=(1[0-9]{9}),v1=([0-9a-f]{64})")


def send_spans(data, caps, wall, tokens, keys=()):
    """The parts of a send that the replay makes itself: [(start, end, item, placeholder)]: initData signed again (["T"]), the peer's clock (["c", offset]: a unix time
    near the moment of the send, sent as the replay's own time with the same offset), a value the program had sent before (["u", id])."""
    spans = []
    # first what the program sent before (a token that holds a time is the program's, not the peer's clock)
    for cid, value in sorted(caps, key=lambda x: -len(x[1])):
        if len(value) < 6:
            continue
        start = 0
        while True:
            at = data.find(value, start)
            if at < 0:
                break
            if not any(a < at + len(value) and at < b for a, b, _i, _p in spans):
                spans.append((at, at + len(value), ["u", cid], b"\x00U%s\x00" % str(cid).encode()))
            start = at + len(value)
    for m in INIT_DATA.finditer(data):
        if any(a < m.end() and m.start() < b for a, b, _i, _p in spans):
            continue
        item = init_data_item(m.group(0), wall, tokens)
        if item is not None:
            spans.append((m.start(), m.end(), item, b"\x00T\x00"))
        else:
            # initData that does not verify with the program's token (tampered, foreign, broken on purpose): refused whatever its time, so the recorded bytes are
            # sent; only the parts that change from run to run are left out of the comparison of the two runs
            text = re.sub(rb"(auth_date=|query_id=|hash=)[^&\"\s\\]*", rb"\1*", m.group(0))
            spans.append((m.start(), m.end(), None, b"\x00t" + text + b"\x00"))
    # a webhook signature of the body (t=UNIX,v1=HMAC-SHA256(secret, "UNIX.BODY")) made with a secret of the program: the replay signs again, same age
    head_end = data.find(b"\r\n\r\n")
    for m in SIGNATURE.finditer(data):
        if head_end < 0 or m.start() > head_end or any(a < m.end() and m.start() < b for a, b, _i, _p in spans):
            continue
        import hmac
        body = data[head_end + 4:]
        for key in keys:
            if hmac.new(key.encode(), m.group(1) + b"." + body, hashlib.sha256).hexdigest().encode() == m.group(2):
                spans.append((m.start(), m.end(), ["S", b64(key.encode()), int(m.group(1)) - int(wall)], b"\x00S\x00"))
                break
    for m in CLOCK.finditer(data):
        if abs(int(m.group(0)) - wall) < 172800 and not any(a <= m.start() < b for a, b, _i, _p in spans):
            spans.append((m.start(), m.end(), ["c", int(m.group(0)) - int(wall)], b"\x00C\x00"))
    return sorted(spans)


def placed(data, spans):
    out, pos = b"", 0
    for a, b, _item, ph in spans:
        out += data[pos:a] + ph
        pos = b
    return out + data[pos:]


def itemise_spans(data, ports, kind, key_seen, spans):
    """itemise() with forced items over the given spans [(start, end, item)]."""
    items, pos = [], 0
    for s, e, item in spans:
        if s > pos:
            items += itemise(data[pos:s], ports, kind, key_seen)
        items.append(item)
        pos = e
    if pos < len(data):
        items += itemise(data[pos:], ports, kind, key_seen)
    return items


def unsupported_reason(session):
    if session.program is None:
        return sorted(session.flags)[0] if session.flags else "no program"
    reasons = set(session.flags)
    for c in session.conns:
        if not MODE["twice"]:      # --twice: such a connection is left out and only its test is not replayed (excluded_conns)
            reasons |= c.flags
    if any(isinstance(a, str) and "ssl" in a.lower() for a in session.argv):
        reasons.add("tls")
    return "; ".join(sorted(reasons)) if reasons else None


def session_json(session, twin=None):
    ports = []
    for c in session.conns:
        port = c.listener_port if c.role == "in" else c.peer_port
        if port not in ports:
            ports.append(port)
    kinds = {}
    text_of = "\n".join(session.argv + [json.dumps(session.program or {}), json.dumps({k: str(v) for k, v in (session.kwargs.get("env") or {}).items()})])
    banner = None
    seen = "".join(x if isinstance(x, str) else x.decode("utf-8", "replace") for x in getattr(session, "seen_out", []))
    for i, port in enumerate(ports):
        isprog = any(c.role == "out" and c.peer_port == port for c in session.conns)
        if not isprog:
            kinds[i] = "peer"
        elif re.search(r"(?<!\d)%d(?!\d)" % port, text_of):
            kinds[i] = "fixed"
        else:
            for line in (seen or session.out or "").splitlines():
                if re.search(r"(?<!\d)%d(?!\d)" % port, line):
                    banner = {"port": i, "line": tokenise_text(line, ports)}
                    break
            kinds[i] = "banner" if banner and banner["port"] == i else "unknown"
    reason = unsupported_reason(session)
    for i, kind in kinds.items():
        if kind == "unknown" and not reason:
            reason = "the program's port is neither an argument nor on its first output line"
    program = dict(session.program or {})
    directory = program.pop("dir", None)
    if getattr(session, "absolute_paths", False) and "tool" not in program:
        program["paths"] = "absolute"
    if "tree" in program:
        program["tree"] = dict(program["tree"], files={name: text.replace(str(directory), "{DIR}") for name, text in program["tree"]["files"].items()})
    if "files" in program:
        rel = os.path.relpath(str(ROOT), directory)
        program["files"] = {name: tokenise_text(text, ports).replace(str(directory), "{DIR}").replace(rel + "/", "{RELROOT}/").replace(rel + '"', '{RELROOT}"') for name, text in program["files"].items()}
    env = {}
    base = os.environ
    tools = getattr(session, "tools_dir", None)
    for k, v in (session.kwargs.get("env") or {}).items():
        if base.get(k) != v and k != "YUMI_GC_STRESS":
            text = tokenise_text(str(v), ports).replace(str(directory), "{DIR}")
            env[k] = b64((text.replace(tools, "{TOOLS}") if tools else text).encode())
    index = {id(c): n for n, c in enumerate(session.conns)}
    cs = [{"role": c.role, "port": ports.index(c.listener_port if c.role == "in" else c.peer_port), "test": c.test} for c in session.conns]
    events, plan, excluded, outcaps = session.events, {}, {}, []
    if MODE["twice"]:
        skip, excluded = excluded_conns(session, twin)
        outcaps = output_caps(session, twin, ports)
        if isinstance(outcaps, str):
            reason = reason or outcaps
            outcaps = []
        events, http = canonical_events(session, skip)
        for c, spec in zip(session.conns, cs):
            if id(c) in http:
                spec["http"] = http[id(c)]
        chain_key = (str(directory), str(program.get("main")))
        prior = CHAIN_CAPS.get(chain_key, ([], False))
        prior = prior[0] if prior[1] else []
        plan = twin_plan(session, events, twin, ports, skip, outcaps, prior)
        rounds = 0
        while isinstance(plan, list) and rounds < 10:
            # connections whose steps differ between the two runs (a race of a client library): left out, their tests are not counted
            for ca, cb, why in plan:
                skip = skip | {id(ca), id(cb)}
                excluded[ca.test] = why
            events, http = canonical_events(session, skip)
            plan = twin_plan(session, events, twin, ports, skip, outcaps, prior)
            rounds += 1
        # what a later start of this program over this directory may send back (chained runs, see the end of main)
        CHAIN_CAPS[chain_key] = (getattr(session, "final_caps", prior) if not isinstance(plan, (str, list)) else prior, CHAIN_CAPS.get(chain_key, ([], False))[1] or bool(getattr(session, "wrote", True)))
        if isinstance(plan, list):
            plan = "connections differ between the two runs"
        if not isinstance(plan, str) and not any(e[2] is not None for e in events):
            plan = "no connection of the session is left to replay"
        if isinstance(plan, str):
            reason = reason or plan
            plan = {}
    key_seen = {}
    threads, order = {}, []
    last_conn_pos = {}
    last_at = {}
    for pos, (tid, kind, c, data) in enumerate(events):
        last_at[tid] = pos
    times = {}
    wall_of = {}
    for pos, (tid, kind, c, data) in enumerate(events):
        if plan.get(pos) == "drop":
            continue
        if tid not in threads:
            threads[tid] = []
            order.append(tid)
        if MODE["twice"]:
            o = session.origin[pos]
            times.setdefault(tid, []).append((o, session.ends.get(id(session.events[o]), o + 0.5)))
            ev0 = session.events[o]
            wall_of.setdefault(tid, []).append((session.walls.get(id(ev0), 0.0), session.wall_ends.get(id(ev0), session.walls.get(id(ev0), 0.0))))
        n = index.get(id(c), -1)
        if kind == "expect" and not reason and len(data) > 16384 and pos - last_conn_pos.get(n, pos) >= 10:
            reason = "reads what the kernel had buffered of a connection that nobody read for a while (how much was buffered depends on the machine)"
        last_conn_pos[n] = pos
        if kind == "expect" and not reason and re.search(rb'ETag: (?:W/)?"[0-9a-f]{8,}-[0-9a-f]+"', data):
            reason = "an entity tag made of the modification time of a file of the test (a replay cannot give the files of its directory the same time)"
        if kind in ("connect", "accept", "eof", "shutdown", "close", "reset"):
            ev = [kind, n]
            if kind == "connect":
                # a thread that had ended by then was joined by the test: this connection starts after it (the second stream is answered while the first one runs, the next one after it ended)
                joined = [[order.index(t), len(threads[t])] for t in order if t != tid and last_at.get(t, -1) < pos]
                if joined:
                    ev.append(joined)
        elif kind in ("stall", "pause"):
            ev = [kind, n, data.decode()]
        elif kind == "sql":
            # the test's own write into the program's database: after what the other threads had done by then
            ev = ["sql", data.decode(), [[order.index(t), len(threads[t])] for t in order if t != tid and threads[t]]]
        elif kind == "signal":
            # the signal waits for what the other threads of the test had done by then (a test sends SIGTERM after its requests were answered)
            ev = ["signal", data.decode(), [[order.index(t), len(threads[t])] for t in order if t != tid and threads[t]]]
        elif pos in plan:
            cstate = key_seen.setdefault(n, {})
            itemise_event(kind, data, ports, cstate)
            ev = [kind, n, itemise_spans(data, ports, kind, cstate.get("keys", []), plan[pos])]
        else:
            ev = [kind, n, itemise_event(kind, data, ports, key_seen.setdefault(n, {}))]
        threads[tid].append(ev)
    scripts = [threads[t] for t in order]
    deps = None
    if MODE["twice"]:
        # the ORDER of the recording: an event starts only when every event of the other threads that was complete before it started is complete (a request that the
        # recording sent after an answer had arrived is sent after that answer here too; requests that overlapped still overlap).  Only what grows is written down.
        import bisect
        deps = []
        # the ends of every thread's events in order (they grow along a thread): how many ended before a moment is a bisection
        ends_of = {u: sorted(e for _s, e in times.get(u, [])) for u in order}
        for t in order:
            last = {}
            mine = []
            for start, _end in times.get(t, []):
                need = []
                for u_index, u in enumerate(order):
                    if u == t:
                        continue
                    count = bisect.bisect_left(ends_of[u], start)
                    if count > last.get(u_index, 0):
                        need.append([u_index, count])
                        last[u_index] = count
                mine.append(need)
            deps.append(mine)
    cwd = session.cwd
    if cwd is None or str(Path(cwd).resolve()) == str(ROOT):
        cwd_kind = "root"
    elif TMP in Path(cwd).resolve().parents or Path(cwd).resolve() == TMP:
        cwd_kind = "dir" if directory and str(Path(cwd).resolve()) == directory else "tmp"
        if MODE["twice"] and directory and Path(directory) in Path(cwd).resolve().parents:
            cwd_kind = "sub:" + str(Path(cwd).resolve().relative_to(directory))
    else:
        cwd_kind = "abs:" + str(cwd)
    # what the test read line by line (the banner) and what communicate() returned afterwards: together they are the whole output
    if session.out is None:
        out = seen
    elif not seen or session.out in seen:
        out = seen or session.out
    else:
        out = seen + session.out
    err = session.err or ""
    mask0 = (lambda t: tokenise_text(t, ports).replace(str(directory), "{DIR}")) if directory else (lambda t: tokenise_text(t, ports))
    mask1 = (lambda t: mask0(t).replace(tools, "{TOOLS}")) if tools else mask0

    def mask(t):
        t = mask1(t)
        for cid, va, _vb, _p, _c in outcaps:
            t = t.replace(va.decode("utf-8", "replace"), "{VAR:%s}" % cid)
        return t
    if banner:
        banner["line"] = mask(banner["line"])
    rec = {"tests": expand_tests({c.test for c in session.conns}), "program": program, "args": [mask(a) for a in session.args], "env": env, "cwd": cwd_kind, "ports": [kinds[i] for i in range(len(ports))],
           "banner": banner, "oracle": getattr(session, "oracle", False), "helpers": getattr(session, "helpers", []), "conns": cs, "threads": scripts, "deps": deps, "outcaps": [[cid, prefix, cls] for cid, _va, _vb, prefix, cls in outcaps], "excluded": expand_excluded(excluded),
           "end": {"how": session.how, "code": session.rc, "stdout": mask(out or ""), "stderr1": mask((err.splitlines() or [""])[0]), "complete": session.out is not None},
           "stdin": None if getattr(session, "input", None) is None else b64(session.input.encode() if isinstance(session.input, str) else session.input),
           "unsupported": reason, "partial": sorted(session.partial), "dir": str(directory) if directory else None, "wrote": bool(getattr(session, "wrote", True)),
           "pauses": sum(1 for _t, k, _c, _d in session.events if k == "pause"), "literal_sends": getattr(session, "literal_sends", 0)}
    # for groups of programs (build_manifest): the real port numbers behind the tokens, the values captured, the lifetime on the recorder's clock
    INTERNAL[id(rec)] = {"walls": [wall_of.get(t, []) for t in order], "ports": list(ports), "caps": [(cid, va) for cid, va, _vb in getattr(session, "final_caps", [])], "span": (session.start_seq, getattr(session, "end_seq", None) or 10 ** 12)}
    return rec


def expand_excluded(why):
    out = {}
    for name, reason in why.items():
        for t in expand_tests({name}):
            out[t] = "a connection of this test is left out of the replay: " + reason
    return out


def expand_tests(names):
    """A connection made in setUpClass belongs to every test method of that class that ran."""
    out = set()
    for name in names:
        if name.startswith("class:"):
            out |= {t for t in outcome_of if t.startswith(name[6:] + ".")}
        else:
            out.add(name)
    return sorted(out)


def same_key(rec):
    body = json.loads(json.dumps(rec))
    for k in ("tests", "oracle", "end", "partial"):
        body.pop(k, None)
    for c in body["conns"]:
        c.pop("test", None)
    return json.dumps(body, sort_keys=True)


class Result(unittest.TextTestResult):
    def startTest(self, test):
        for obj in pending:
            obj.test = "class:%s.%s" % (type(test).__module__, type(test).__qualname__)
        del pending[:]
        if pending_foreign:
            foreign.add("class:%s.%s" % (type(test).__module__, type(test).__qualname__))
            del pending_foreign[:]
        state["test"] = test.id()
        # the class that DEFINES the method (a mixin run by several concrete classes): the methods of the suite are counted by it
        name = getattr(test, "_testMethodName", None)
        for klass in type(test).__mro__:
            if name and name in vars(klass):
                where = "%s.%s.%s" % (klass.__module__, klass.__qualname__, name)
                if where != test.id():
                    defined_in[test.id()] = where
                break
        super().startTest(test)

    def stopTest(self, test):
        state["test"] = "?"
        super().stopTest(test)

    def addSuccess(self, test):
        outcome_of[test.id()] = "ok"
        super().addSuccess(test)

    def addSkip(self, test, reason):
        outcome_of[test.id()] = "skipped"
        super().addSkip(test, reason)

    def addFailure(self, test, err):
        outcome_of[test.id()] = "failed"
        super().addFailure(test, err)

    def addError(self, test, err):
        outcome_of[test.id()] = "error"
        super().addError(test, err)


def program_key(rec):
    """The same program (by its text, not by the name of the file it was written to) with the same arguments."""
    p = rec["program"]
    body = sorted(p["files"].values()) if "files" in p else p.get("path")
    return json.dumps([body, rec["args"]], sort_keys=True)


def session_label(s):
    p = s.program or {}
    return (s.test, p.get("path") or p.get("main"), len(s.args))


def pair_runs(first, second):
    """{id(session of the first run): the session of the second run that started the same program in the same test, in the same order}"""
    queue = {}
    for s in second:
        if s.conns:
            queue.setdefault(session_label(s), []).append(s)
    twins = {}
    for s in first:
        if s.conns:
            q = queue.get(session_label(s))
            if q:
                twins[id(s)] = q.pop(0)
    return twins


NUMBER = re.compile(r"(?<![0-9])([0-9]{4,5})(?![0-9])")


def form_groups(out, connless, prefix):
    """GROUPS of programs: the native runs of one test in one directory whose lifetimes overlap (a web program, the payment simulator it calls and that calls it back,
    a bot that writes into the web program's database) are replayed together ("with": the other programs run at the same time as the first, each with its own
    scenario).  Ports that one program serves and another one is told about (an environment value, an argument) become group ports {GPORT:k}: the replay picks one
    free port for each and gives the same number to every program; a value one program captured that another one's peer sends (a login code the bot sent to the
    test, typed into the web program's form) becomes ["U", session id, capture id]."""
    for n, rec in enumerate(connless, 1):
        rec["id"] = "%s.c%04d" % (prefix, n)
        INTERNAL[id(rec)] = dict(INTERNAL.get(id(rec), {}), dir=rec.get("dir"))
        rec["replay"] = True
        rec.pop("dir", None)
        rec.pop("wrote", None)
    cands = [r for r in out + connless if r["replay"] and INTERNAL.get(id(r), {}).get("dir") and len(r["tests"]) == 1]
    by_key = {}
    for r in cands:
        by_key.setdefault((INTERNAL[id(r)]["dir"], r["tests"][0]), []).append(r)
    for key, members in by_key.items():
        members = [r for r in members if r in out or any(r is c for c in connless)]
        if len(members) < 2 or not any(r in out for r in members):
            continue
        spans = [INTERNAL[id(r)]["span"] for r in members]
        # one group of every run that overlaps another one
        overlapping = [r for r, (a, b) in zip(members, spans) if any(o is not r and a < sp[1] and sp[0] < b for o, sp in zip(members, spans))]
        if len(overlapping) < 2:
            continue
        if any(r["unsupported"] for r in overlapping if r in out):
            continue
        root = max((r for r in overlapping if r in out), key=lambda r: len(r["conns"]))
        others = [r for r in overlapping if r is not root]
        # the group ports: what a program serves (fixed or announced) and numbers that two programs are told about
        texts = {}
        for r in overlapping:
            texts[id(r)] = " ".join([base64.b64decode(v).decode("utf-8", "replace") for v in r["env"].values()] + list(r["args"]))
        served = set()
        for r in overlapping:
            for i, kind in enumerate(r["ports"]):
                if kind in ("fixed", "banner") and i < len(INTERNAL[id(r)].get("ports", [])):
                    served.add(INTERNAL[id(r)]["ports"][i])
        counts = {}
        for r in overlapping:
            for m in set(NUMBER.findall(texts[id(r)])):
                counts[int(m)] = counts.get(int(m), 0) + 1
        # a port of the test's own servers (a Telegram simulator) is not a group port: every program that talks to it has its own peer token for it
        peers = set()
        for r in overlapping:
            for i, kind in enumerate(r["ports"]):
                if kind == "peer" and i < len(INTERNAL[id(r)].get("ports", [])):
                    peers.add(INTERNAL[id(r)]["ports"][i])
        gp = sorted((served | {p for p, c in counts.items() if c >= 2 and 1024 <= p <= 65535}) - peers)
        if not gp:
            continue

        def subst(text):
            return NUMBER.sub(lambda m: "{GPORT:%d}" % gp.index(int(m.group(1))) if int(m.group(1)) in gp else m.group(1), text)
        for r in overlapping:
            r["env"] = {k: b64(subst(base64.b64decode(v).decode("utf-8")).encode()) for k, v in r["env"].items()}
            r["args"] = [subst(a) for a in r["args"]]
            numbers = INTERNAL[id(r)].get("ports", [])
            r["gport_of"] = {str(i): gp.index(numbers[i]) for i in range(len(r["ports"])) if i < len(numbers) and numbers[i] in gp}
        # values one program's scenario captured that another one's peer sends back
        for r in overlapping:
            for x in overlapping:
                if x is r:
                    continue
                # the runs chained to x (a second start of the bot) share x's replay and its values (their captures continue x's numbering)
                xcaps = list(INTERNAL[id(x)].get("caps", []))
                for later in x.get("then", []):
                    xcaps += [c for c in INTERNAL.get(id(later), {}).get("caps", []) if c not in xcaps]
                for cid, va in xcaps:
                    if len(va) < 6:
                        continue
                    for script in r.get("threads", []):
                        for ev in script:
                            if ev[0] != "send" or len(ev) < 3:
                                continue
                            items = []
                            for it in ev[2]:
                                if it[0] == "b" and va in base64.b64decode(it[1]):
                                    raw = base64.b64decode(it[1])
                                    at = raw.index(va)
                                    items += ([["b", b64(raw[:at])]] if at else []) + [["U", x["id"], cid]] + ([["b", b64(raw[at + len(va):])]] if raw[at + len(va):] else [])
                                else:
                                    items.append(it)
                            ev[2] = items
        # the order between the programs: an event of one program's scenario starts when every event of the others that had ended before it started has ended
        # (the web program's login after the bot wrote the code; a page after the bot promoted the user)
        import bisect

        def units(x):
            """[(program id, thread number, walls of that thread)] of a program and of the runs chained to it (a second start of the bot): thread u of its run k is number 10 * k + u,
            so the replay (RUN_BASE) publishes how far each of them got."""
            found = []
            for k, run in enumerate([x] + list(x.get("then", []))):
                for u, xevs in enumerate(INTERNAL.get(id(run), {}).get("walls") or []):
                    found.append((x["id"], 10 * k + u, xevs))
            return found

        for owner in overlapping:
            for k, r in enumerate([owner] + list(owner.get("then", []))):
                walls = INTERNAL.get(id(r), {}).get("walls")
                if not walls or len(walls) != len(r.get("threads", [])):
                    continue
                xd = []
                for t, evs in enumerate(walls):
                    last, mine = {}, []
                    for ws, _we in evs:
                        need = []
                        for x in overlapping:
                            if x is owner:
                                continue
                            for xid, u, xevs in units(x):
                                ends = sorted(we for _ws, we in xevs)
                                count = bisect.bisect_left(ends, ws)
                                if count > last.get((xid, u), 0):
                                    need.append([xid, u, count])
                                    last[(xid, u)] = count
                        mine.append(need)
                    xd.append(mine)
                r["xdeps"] = xd
        # the directory starts as the first program of the group found it (the files written later, a database the test changed, are not there yet)
        first = min(overlapping, key=lambda r: INTERNAL[id(r)]["span"][0])
        if first is not root and "main" in root["program"] and "main" in first["program"]:
            root["program"] = dict(first["program"], main=root["program"]["main"])
        root["gports"] = len(gp)
        root["with"] = others
        for r in others:
            if r in out:
                out.remove(r)
        root["tests"] = sorted(set(root["tests"]).union(*[set(r["tests"]) for r in others]))
        root["partial"] = sorted(set(root["partial"]).union(*[set(r["partial"]) for r in others]))



def build_manifest(modules, prefix="n", twins=None, second_outcome=None):
    recs = []
    connless = []
    for s in sessions:
        if not s.conns:
            # a program the test started and never talked to (a payment simulator that the web program calls): kept as a possible member of a GROUP of programs
            if s.program and s.finished and getattr(s, "oracle", False):
                twice, MODE["twice"] = MODE["twice"], False
                try:
                    rec = session_json(s, None)
                    rec["tests"] = expand_tests({s.test})
                    connless.append(rec)
                except Exception:
                    pass
                finally:
                    MODE["twice"] = twice
            continue
        recs.append((s, session_json(s, (twins or {}).get(id(s)))))
    # a run that overlaps another program's run of the same test in the same directory may become a member of a GROUP (form_groups): it is never merged with an
    # identical run of another test (each test's group needs its own member, with its own lifetime)
    spans = [(rec, INTERNAL.get(id(rec), {}).get("span"), rec.get("dir"), set(rec["tests"])) for _s, rec in recs] + \
            [(rec, INTERNAL.get(id(rec), {}).get("span"), rec.get("dir"), set(rec["tests"])) for rec in connless]
    groupy = set()
    for a in spans:
        for b in spans:
            if a[0] is not b[0] and a[1] and b[1] and a[2] and a[2] == b[2] and a[3] & b[3] and a[1][0] < b[1][1] and b[1][0] < a[1][1]:
                groupy.add(id(a[0]))
    merged = {}
    order = []
    for s, rec in recs:
        key = same_key(rec) + ("|" + json.dumps(rec["tests"]) if id(rec) in groupy else "")
        if key in merged:
            merged[key]["tests"] = sorted(set(merged[key]["tests"]) | set(rec["tests"]))
            if rec["oracle"] and not merged[key]["oracle"]:
                rec["tests"] = merged[key]["tests"]
                merged[key] = rec
                order[order.index(key)] = key
        else:
            merged[key] = rec
            order.append(key)
    # a run over a directory that an earlier run (the reference's or the native one) has written to starts from that run's files (a database, a state file, an offset): it cannot be replayed from a clean directory
    # Such a run is CHAINED to the run before it (below): the replay runs both natively in one directory, the later one over what the earlier one left.
    written, last_run = {}, {}
    for key in order:
        rec = merged[key]
        if rec["dir"]:
            who = (rec["dir"], rec["program"].get("main"), json.dumps(rec["args"]))
            if written.get(who):
                rec["chain_after"] = last_run[who]
                rec["unsupported"] = rec["unsupported"] or "state is carried between two runs of the program through the files of its directory (a second start over the first one's data)"
            written[who] = written.get(who) or rec["wrote"]
            last_run[who] = key
    out = []
    id_of = {}
    for n, key in enumerate(order, 1):
        rec = merged[key]
        id_of[key] = "%s.n%04d" % (prefix, n)
        out.append(dict([("id", id_of[key])] + [(k, v) for k, v in rec.items() if k not in ("dir", "wrote", "chain_after")]))
        INTERNAL[id(out[-1])] = dict(INTERNAL.get(id(rec), {}), dir=rec["dir"])
        if rec.get("chain_after") is not None:
            out[-1]["chain_after"] = id_of[rec["chain_after"]]
    for rec in out:
        redact_private_keys(rec)
    def role(rec):
        # "server" when the peer connects to the program, "client" when the program connects out
        first = [ev[0] for t in rec["threads"] for ev in [e for e in t if e[0] != "pause"][:1]]
        return "server" if "connect" in first else "client"
    native = {}
    native_any = set()
    for rec in out:
        if not rec["oracle"]:
            native_any.update(rec["tests"])
            native.setdefault(program_key(rec), set()).update(rec["tests"])
            native.setdefault(("role", role(rec)), set()).update(rec["tests"])
    for rec in out:
        # a native server of the same test answers with its own bytes: the reference's bytes (another Server header, ...) are only a record of the oracle
        twin = native.get(program_key(rec), set()) | (native.get(("role", "server"), set()) if rec["oracle"] and role(rec) == "server" else set())
        # the reference's own bytes (another User-Agent, ...) are a record of the oracle; the native build is replayed against its own recorded scenario
        rec["replay"] = not (rec["oracle"] and twin & set(rec["tests"]))
        if MODE["twice"] and rec["oracle"] and not rec["program"] and native_any & set(rec["tests"]):
            # a command of the Python reference (yumiscript.py add ...) next to the native tool's run of the same test: the native run is what is replayed
            rec["replay"] = False
    # chains: a later start over the files of an earlier run of the same program and directory is replayed after that run, in the same directory ("then" of the
    # first run of the chain); both must be replayable runs of the native program (neither is unsupported for another reason)
    by_id = {rec["id"]: rec for rec in out}
    root_of = {}
    for rec in list(out):
        parent_id = rec.pop("chain_after", None)
        if parent_id is None:
            continue
        root = by_id.get(root_of.get(parent_id, parent_id))
        if root is not None and rec["replay"] and not root["replay"] and rec["unsupported"] == STATE_REASON:
            # the earlier run is the Python reference's (its native twin is replayed on its own): this native run started over the files the reference left, and
            # its recorded tree (taken when it started) holds them; it is replayed from that tree, as the test ran it
            rec["unsupported"] = None
            rec["state"] = "starts from the files of the reference's run before it (recorded when it started)"
            continue
        if root is None or root not in out or not rec["replay"] or not root["replay"] or root["unsupported"] or rec["unsupported"] != STATE_REASON:
            continue
        rec["unsupported"] = None
        out.remove(rec)
        root.setdefault("then", []).append(rec)
        root["tests"] = root["tests"] + [t for t in rec["tests"] if t not in root["tests"]]
        if rec.get("excluded"):
            root["excluded"] = dict(root.get("excluded") or {}, **rec["excluded"])
        root["partial"] = sorted(set(root["partial"]) | set(rec["partial"]))
        root_of[rec["id"]] = root["id"]
    form_groups(out, connless, prefix)
    methods = {}
    for rec in out:
        if not rec["replay"]:
            continue
        for t in rec["tests"]:
            m = methods.setdefault(t, {"sessions": [], "unsupported": [], "partial": []})
            m["sessions"].append(rec["id"])
            if rec["unsupported"]:
                m["unsupported"].append(rec["unsupported"])
            elif t in (rec.get("excluded") or {}):
                m["unsupported"].append(rec["excluded"][t])
            m["partial"] += rec["partial"]
    browser = expand_tests(foreign)
    for t, m in methods.items():
        if t in browser:
            m["unsupported"].append("a browser (or another program the recorder does not observe) talked to the program: what the test checked is not in the scenario")
        if outcome_of.get(t) != "ok":
            m["status"], m["why"] = "not-ok", "the Python test itself did not pass (%s)" % outcome_of.get(t)
        elif second_outcome is not None and second_outcome.get(t) != "ok":
            m["status"], m["why"] = "not-ok", "the Python test did not pass in the second run (%s)" % second_outcome.get(t)
        elif m["unsupported"]:
            m["status"], m["why"] = "unsupported", "; ".join(sorted(set(m["unsupported"])))[:300]
        elif m["partial"]:
            m["status"], m["why"] = "partial", "; ".join(sorted(set(m["partial"])))[:300]
        else:
            m["status"], m["why"] = "replayed", ""
        del m["unsupported"]
        del m["partial"]
    result = {"format": 4, "python": sys.version.split()[0], "modules": modules, "sessions": out, "methods": methods}
    if defined_in:
        result["defined_in"] = {t: d for t, d in sorted(defined_in.items()) if t in methods}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--native", action="store_true", help="the tests run their projects with the native tool (yumiscript run) instead of the reference")
    parser.add_argument("--twice", action="store_true", help="run the modules twice: HTTP in canonical form, values that change between the runs are captured")
    parser.add_argument("--chats", action="store_true", help="a bot that answers several chats at once: the replay keeps the order of what belongs to one chat, not that of different chats")
    parser.add_argument("modules", nargs="+")
    options = parser.parse_args()
    MODE["twice"], MODE["native"] = options.twice, options.native
    sys.path.insert(0, str(ROOT / "tests"))
    sys.path.insert(0, str(ROOT))
    install_socket_hooks()

    def run_once():
        subprocess.Popen = RecPopen
        suite = unittest.defaultTestLoader.loadTestsFromNames(options.modules)
        result = unittest.TextTestRunner(resultclass=Result, verbosity=1).run(suite)
        subprocess.Popen = real_Popen
        # threads of the peers that are still asleep (a stalled connection) log their last events when they wake up
        waited = 0
        while state.get("sleeping", 0) > 0 and waited < 60:
            real_sleep(0.25)
            waited += 0.25
        real_sleep(0.5)
        for s in sessions:
            if not s.finished:
                s.finished = True
        return result

    twins, second_outcome = None, None
    if options.twice:
        first = run_once()
        kept, kept_outcome = list(sessions), dict(outcome_of)
        del sessions[:]
        outcome_of.clear()
        conns.clear()
        del pending[:]
        outcome = run_once()
        second, second_outcome = list(sessions), dict(outcome_of)
        sessions[:] = kept
        outcome_of.clear()
        outcome_of.update(kept_outcome)
        twins = pair_runs(kept, second)
        outcome = first if not first.wasSuccessful() else outcome
    else:
        outcome = run_once()
    manifest = build_manifest(options.modules, Path(options.output).stem.replace("test_", "", 1), twins, second_outcome)
    if options.chats:
        for session in manifest["sessions"]:
            if any(base64.b64decode(it[1]).startswith(b"POST /bot") for thread in session["threads"] for event in thread if event[0] == "expect" for it in event[2][:1] if it[0] == "b"):
                session["chats"] = True
    Path(options.output).parent.mkdir(parents=True, exist_ok=True)
    Path(options.output).write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    counts = {}
    for m in manifest["methods"].values():
        counts[m["status"]] = counts.get(m["status"], 0) + 1
    print("recorded %d sessions; methods: %s; the modules ran %d tests, %d failures, %d errors, %d skipped; recording errors: %s" % (
        len(manifest["sessions"]), counts, outcome.testsRun, len(outcome.failures), len(outcome.errors), len(outcome.skipped), state["errors"][:5]))
    return 0 if outcome.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

"""Tests of std.process and std.net of native profile v3 (rt/proc.yus, rt/net.yus) and of the helper-process prototypes
(experiments/syslib: SQLite and TLS helpers, docs/SYSLIB_MECHANISM.md).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_process

What is compared with what:
  * std.process.run is the reference's call: the native result (stdout, exit status) must equal `python3 yumiscript.py run` (the Python reference)
    case by case, full texts including the position prefix `FILE:LINE:COL: ` of the error texts (both name the probe's real path).
  * spawn / pipes / wait / kill / poll, std.net and the helpers have no reference counterpart (the reference only has std.process.run), so
    their expected output is written out in this file.  The oracles are the operating system (processes, descriptors and zombies are read from /proc),
    Python's sqlite3 module (reads the database file the helper wrote), Python's ssl / http.server (peer of the TLS helper and of the sockets).
Tests that need a tool that is not installed (gcc + libsqlite3.a, go, openssl) are SKIPPED with the reason; a skip is not a pass.
No test uses the network beyond 127.0.0.1."""
import atexit
import http.server
import os
import re
import resource
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from test_native_backend import ROOT, check_elf, compile_program
from call_sites import strip_checked

PROBES = ROOT / "experiments" / "syslib" / "probes"
HELPERS = ROOT / "experiments" / "syslib" / "helpers"
POSITION = re.compile(r"(?<!\S)[^\s:]+\.yus:\d+:\d+: ")
BUILT = {}
_DIR = None


def build_dir():
    global _DIR
    if _DIR is None:
        _DIR = Path(tempfile.mkdtemp(prefix="native_process_"))
        atexit.register(shutil.rmtree, str(_DIR), True)
    return _DIR


def probe(name):
    if name not in BUILT:
        output = build_dir() / name
        done = compile_program(PROBES / (name + ".yus"), output, ("--profile=v3",))
        if done.returncode != 0:
            raise AssertionError("compile of %s failed: %s" % (name, done.stderr))
        BUILT[name] = output
    return BUILT[name]


def run(name, *args, env=None, cwd=None, stdin=None, timeout=120, limit_files=None, raw=False):
    """The probe's run; unless raw, the expected texts written out below have no positions: every `FILE:LINE:COL: ` of the output is checked against the
    probe's source (tests/call_sites.py: the probe file, a line and column inside it that call the failing function; a library failure without one fails)
    and removed."""
    def limits():
        if limit_files:
            resource.setrlimit(resource.RLIMIT_NOFILE, (limit_files, limit_files))
    done = subprocess.run([str(probe(name)), *args], capture_output=True, text=True, env={} if env is None else env, cwd=cwd,
                          input=stdin, timeout=timeout, preexec_fn=limits if limit_files else None)
    if not raw:
        sources = {name + ".yus": (PROBES / (name + ".yus")).read_text(encoding="utf-8")}
        done.stdout = strip_checked(done.stdout, sources, where=name + " stdout")
    return done


def reference(name, *args):
    return subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(PROBES / (name + ".yus")), "--", *args],
                          capture_output=True, text=True, env={}, timeout=600)


def children_of(pid):
    """(pid, state, command) of the direct children of pid, read from /proc."""
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            data = Path("/proc/%s/stat" % entry).read_text()
        except OSError:
            continue
        rest = data[data.rindex(")") + 2:].split()
        if int(rest[1]) == pid:
            found.append((int(entry), rest[0], data[data.index("(") + 1:data.rindex(")")]))
    return found


def reap(child):
    """Kill a still running Popen, wait for it and close its pipes (no ResourceWarning)."""
    if child.poll() is None:
        child.kill()
    child.wait()
    for pipe in (child.stdin, child.stdout, child.stderr):
        if pipe and not pipe.closed:
            try:
                pipe.close()
            except BrokenPipeError:
                pass


def have(tool):
    return shutil.which(tool) is not None


class ProcessTests(unittest.TestCase):
    def test_elf_is_still_static(self):
        check_elf(self, probe("proc_probe"))

    def test_cat_round_trip_and_end_of_stream(self):
        done = run("proc_probe", "cat")
        self.assertEqual(done.stdout, "hello\nworld é\nnull\n0\n")
        self.assertEqual(done.returncode, 0)

    def test_exit_codes(self):
        self.assertEqual(run("proc_probe", "exit_codes").stdout, "0 0\n1 1\n7 7\n255 255\n1\n")

    def test_signals_poll_and_wait_with_timeout(self):
        start = time.time()
        done = run("proc_probe", "signal")
        self.assertEqual(done.stdout, "poll null\nwait-timeout null\nwait -15\nwait9 -9\n")
        self.assertLess(time.time() - start, 10, "kill must not wait for the 30 s sleep")

    def test_poll_reports_status_once(self):
        self.assertEqual(run("proc_probe", "poll").stdout,
                         "polled 3\nagain ERR std.process.poll: invalid or closed handle\n")

    def test_failure_texts(self):
        expected = """missing ERR std.process.spawn: [Errno 2] No such file or directory
dir ERR std.process.spawn: [Errno 13] Permission denied
notexec ERR std.process.spawn: [Errno 13] Permission denied
path-miss ERR std.process.spawn: [Errno 2] No such file or directory
empty ERR std.process.spawn: argv must be a nonempty list of text
not-list ERR std.process.spawn: argv must be a nonempty list of text
not-text ERR std.process.spawn: argv must be a nonempty list of text
nul ERR std.process.spawn: embedded null byte in argv
bad-option ERR std.process.spawn: unknown option 'nope'
bad-mode ERR std.process.spawn: option 'stdout' must be "pipe", "null" or "inherit"
bad-mode2 ERR std.process.spawn: option 'stdin' must be "pipe", "null" or "inherit"
bad-cwd ERR std.process.spawn: [Errno 2] No such file or directory
bad-env ERR std.process.spawn: environment names cannot contain '='
bad-env2 ERR std.process.spawn: environment names and values must be text
options-type ERR std.process.spawn: options must be a map
bad-handle ERR std.process.wait: invalid or closed handle
bad-handle-type ERR std.process.wait: invalid or closed handle
wait-twice ERR std.process.wait: invalid or closed handle
read-after-wait ERR std.process.read_line: invalid or closed handle
read-null-stdout ERR std.process.read_line: that stream is not a pipe or is already closed
write-closed ERR std.process.write: stdin is not a pipe or is already closed
write-null-stdin ERR std.process.write: stdin is not a pipe or is already closed
bad-stream ERR std.process.read_line: stream must be 1 (stdout) or 2 (stderr)
bad-bytes ERR std.process.write: bytes must be integers in 0..255
bad-data ERR std.process.write: data must be text or a list of bytes
bad-timeout ERR std.process.wait: timeout must be a non-negative integer (milliseconds) or null
kill-signal ERR std.process.kill: signal must be an integer in 0..64
exact-eof ERR std.process.read_exact: unexpected end of stream after 3 of 10 bytes
"""
        self.assertEqual(run("proc_probe", "failures").stdout, expected)

    def test_exec_format_error_and_missing_directory_component(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "noshebang"
            script.write_bytes(b"this is not a program\n")
            script.chmod(0o755)
            self.assertEqual(run("proc_probe", "spawn_error", str(script)).stdout,
                             "ERR std.process.spawn: [Errno 8] Exec format error\n")
            plain = Path(tmp) / "plainfile"
            plain.write_text("x")
            self.assertEqual(run("proc_probe", "spawn_error", str(plain) + "/inside").stdout,
                             "ERR std.process.spawn: [Errno 20] Not a directory\n")
            self.assertEqual(run("proc_probe", "spawn_error", "/bin/true").stdout, "started 0\n")

    def test_write_to_a_dead_reader_is_an_error_text_not_a_kill(self):
        done = run("proc_probe", "broken_pipe")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "write-error std.process.write: [Errno 32] Broken pipe\nfailed true\n-9\n")

    def test_environment(self):
        done = run("proc_probe", "env", env={"FOO": "bar", "KEEP": "1"})
        self.assertEqual(done.stdout, "inherit [FOO=bar, KEEP=1]\nextra [FOO=override, KEEP=1, NEW=1]\nreplace [ONLY=yes, TXT=a bé]\n")

    def test_working_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = os.path.realpath(tmp)
            self.assertEqual(run("proc_probe", "cwd", real).stdout, real + "\n0\n")

    def test_program_lookup_uses_path_of_the_child_environment(self):
        self.assertEqual(run("proc_probe", "path").stdout, "found\n0\ndefault-path\n0\n")

    def test_stderr_modes(self):
        self.assertEqual(run("proc_probe", "stderr").stdout,
                         "out out\nerr err\neof null null\n0\nmerged out err\n0\ndropped out null\n0\n")

    def test_inherited_stdout_goes_to_our_stdout(self):
        self.assertEqual(run("proc_probe", "inherit_stdout").stdout, "from child\n0\n")

    def test_large_and_binary_data(self):
        expected = ("wc 1048576\n0\n[255, 254, 97, 98, 99, 0, 122]\n[]\n0\n[104, 105]\n[10, 0]\n[255]\n[]\n0\n"
                    "20000 45536 0 f\nnull\n0\ntrue\n")
        self.assertEqual(run("proc_probe", "big").stdout, expected)

    def test_twenty_children_at_once(self):
        done = run("proc_probe", "parallel")
        self.assertEqual(done.stdout, "".join("child %d\n" % i for i in range(19, -1, -1)) + "done\n")

    def test_handle_table_is_bounded_and_recovers(self):
        # the table has 8192 slots (raised from 1024 in 0.7.0-dev.1, H4) and every child needs two descriptors: the host default (1024) is far too small
        need = 16640
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        if hard != resource.RLIM_INFINITY and hard < need and os.geteuid() != 0:
            self.skipTest("hard RLIMIT_NOFILE %d is below %d" % (hard, need))
        done = run("proc_probe", "many_handles", limit_files=need, timeout=300)
        self.assertEqual(done.stdout, "stopped at 8192 std.process.spawn: too many open handles\n0\n")

    def test_no_descriptor_leak(self):
        done = run("proc_probe", "fd_leak")
        before, after = re.fullmatch(r"fds (\d+) (\d+)\n", done.stdout).groups()
        self.assertEqual(before, after)
        # the same program under a descriptor limit far below the number of calls it makes: a leak would end in EMFILE
        done = run("proc_probe", "fd_leak", limit_files=24)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_waited_child_is_gone_from_proc(self):
        self.assertEqual(run("proc_probe", "pid_gone").stdout, "proc-entry-exit 1\n")

    def test_no_zombies_after_failed_and_finished_spawns(self):
        binary = probe("proc_probe")
        child = subprocess.Popen([str(binary), "linger"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={})
        try:
            self.assertEqual(child.stdout.readline(), "READY\n")
            states = children_of(child.pid)
            self.assertEqual([s for s in states if s[1] == "Z"], [], states)
            self.assertEqual([name for _, _, name in states], ["cat"], states)
            child.stdin.write("go\n")
            child.stdin.close()
            self.assertEqual(child.stdout.read(), "go\n0\n")
            self.assertEqual(child.wait(timeout=20), 0)
        finally:
            reap(child)


# (kind, program) -> compared with the reference
RUN_CASES = [
    ("none", "/bin/echo", "hi"),
    ("none", "/bin/false"),
    ("none", "/bin/sh", "-c", "echo out; echo err >&2; exit 3"),
    ("none", "/bin/sh", "-c", "kill -9 $$"),
    ("none", "/bin/cat"),
    ("none", "/usr/bin/printf", "é中\\n"),
    ("none", "/usr/bin/printf", "\\377"),
    ("none", "/usr/bin/printf", "ok\\377"),
    ("none", "/nonexistent/program"),
    ("none", "/"),
    ("none", "/etc/passwd"),
    ("none",),
    ("none", "echo", "x"),
    ("int5", "/bin/echo", "five"),
    ("half", "/bin/echo", "half"),
    ("float3", "/bin/echo", "float"),
    ("int1", "/bin/sleep", "5"),
    ("zero", "/bin/true"),
    ("negative", "/bin/true"),
    ("huge", "/bin/true"),
    ("bighuge", "/bin/true"),
    ("bool", "/bin/true"),
    ("text", "/bin/true"),
    ("null", "/bin/true"),
    ("none", "/bin/sh", "-c", "head -c 200000 /dev/zero >&2; head -c 200000 /dev/zero"),
    ("none", "/usr/bin/head", "-c", "9000000", "/dev/zero"),
]


class RunDifferentialTests(unittest.TestCase):
    """std.process.run on the native runtime against the Python reference."""

    def test_cases(self):
        for case in RUN_CASES:
            with self.subTest(case=case):
                native = run("run_probe", *case, raw=True)
                expected = reference("run_probe", *case)
                # full texts, positions included: the probe is built by the development driver with its real path, the reference names the same path
                self.assertEqual(native.stdout, expected.stdout, " ".join(case))
                self.assertEqual(native.returncode, expected.returncode)

    def test_timeout_kills_and_reaps_the_child(self):
        binary = probe("run_probe")
        start = time.time()
        child = subprocess.Popen([str(binary), "int1", "/bin/sleep", "20"], stdout=subprocess.PIPE, text=True, env={})
        out = child.communicate(timeout=30)[0]
        reap(child)
        out = strip_checked(out, {"run_probe.yus": (PROBES / "run_probe.yus").read_text(encoding="utf-8")})
        self.assertEqual(out, "ERR std.process.run: TimeoutExpired\n")
        self.assertLess(time.time() - start, 8)
        self.assertEqual(children_of(child.pid), [])


class NetTests(unittest.TestCase):
    def test_loopback_round_trip(self):
        expected = """port-ok true
server got ping é
server got second line
client got bytes [112, 111, 110, 103]
client eof []
client eof line null
server after peer close null
closed-handle ERR std.net.close: invalid or closed handle
"""
        self.assertEqual(run("net_probe", "loopback", timeout=30).stdout, expected)

    def test_three_quarters_of_a_mebibyte_through_a_connection(self):
        self.assertEqual(run("net_probe", "big", timeout=60).stdout, "echoed 786432\n")

    def test_http_request_waits_in_the_backlog_until_accept(self):
        self.assertEqual(run("net_probe", "http_self", timeout=30).stdout, "HTTP/1.1 200 OK\n")

    def test_native_http_server_against_a_python_client(self):
        server = subprocess.Popen([str(probe("net_probe")), "http_server", "3"], stdout=subprocess.PIPE, text=True, env={})
        try:
            port = int(server.stdout.readline().split()[1])
            import urllib.request
            with urllib.request.urlopen("http://127.0.0.1:%d/hello" % port, timeout=10) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers["Content-Type"], "text/plain; charset=utf-8")
                self.assertEqual(r.read().decode(), "hello GET é")
            request = urllib.request.Request("http://127.0.0.1:%d/echo" % port, data="payload é中".encode(), method="POST")
            with urllib.request.urlopen(request, timeout=10) as r:
                self.assertEqual(r.read().decode(), "payload é中")
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen("http://127.0.0.1:%d/missing" % port, timeout=10)
            self.assertEqual(caught.exception.code, 404)
            self.assertEqual(server.stdout.read(), "served\n")
            self.assertEqual(server.wait(timeout=10), 0)
        finally:
            reap(server)

    def test_native_http_client_against_python_server(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def reply(self, status, body):
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.reply(200 if self.path == "/hello" else 404, "hello GET é" if self.path == "/hello" else "no such path")

            def do_POST(self):
                length = int(self.headers["Content-Length"])
                self.reply(200, self.rfile.read(length).decode())

            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            done = run("net_probe", "http_client", str(server.server_address[1]), timeout=30)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(done.stdout, "200 hello GET é text/plain; charset=utf-8\n200 payload é中\n404 no such path\n")

    def test_failure_texts(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            closed_port = s.getsockname()[1]
        expected = """refused ERR std.net.connect: [Errno 111] Connection refused
name ERR std.net.connect: host must be an IPv4 address (dotted) or localhost; names are not resolved
bad-ip ERR std.net.connect: host must be an IPv4 address (dotted) or localhost; names are not resolved
bad-ip2 ERR std.net.connect: host must be an IPv4 address (dotted) or localhost; names are not resolved
bad-ip3 ERR std.net.connect: host must be an IPv4 address (dotted) or localhost; names are not resolved
bad-ip4 ERR std.net.connect: host must be an IPv4 address (dotted) or localhost; names are not resolved
bad-port ERR std.net.connect: port must be an integer in 0..65535
bad-port2 ERR std.net.connect: port must be an integer in 0..65535
bad-host ERR std.net.connect: host must be text
bad-handle ERR std.net.send: invalid or closed handle
bad-handle2 ERR std.net.read_line: invalid or closed handle
in-use ERR std.net.listen: [Errno 98] Address already in use
accept-timeout ERR std.net.accept: timed out
read-timeout ERR std.net.read_line: timed out
bad-timeout ERR std.net.set_timeout: timeout must be an integer in 0..3600000 (milliseconds)
bytes-zero ERR std.net.read_bytes: byte count must be an integer in 1..67108864
short-exact ERR std.net.read_exact: unexpected end of stream after 3 of 10 bytes
use-after-close ERR std.net.send: invalid or closed handle
wrong-kind ERR std.net.accept: invalid or closed handle
listener-as-conn ERR std.net.send: invalid or closed handle
send-error-has-errno std.net.send: [Errno 32] Broken pipe
peer-gone failed true
"""
        done = run("net_probe", "failures", str(closed_port), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        # a connection reset may replace the broken pipe depending on the timing of the peer's close: both are errno texts
        self.assertEqual(done.stdout.replace("[Errno 104] Connection reset by peer", "[Errno 32] Broken pipe"), expected)

    def test_no_descriptor_leak(self):
        before, after = re.fullmatch(r"fds (\d+) (\d+)\n", run("net_probe", "fd_leak", timeout=60).stdout).groups()
        self.assertEqual(before, after)
        done = run("net_probe", "fd_leak", timeout=60, limit_files=24)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_sockets_are_not_inherited_by_children(self):
        # stdin /dev/null, stdout pipe, stderr, and ls's own directory descriptor: a leaked listener would make it 5
        self.assertEqual(run("net_probe", "not_inherited").stdout, "child fds 4\n")


def helpers_built():
    """Build the prototype helpers once; None when the tools are missing (the tests then skip with that reason)."""
    if "helpers" not in BUILT:
        out = build_dir() / "helpers"
        problem = None
        if not have("gcc") or not have("go"):
            problem = "gcc and go are needed to build the helpers (release-time tools)"
        elif not any((Path(d) / "libsqlite3.a").exists() for d in ["/usr/lib/x86_64-linux-gnu", *os.environ.get("LIBRARY_PATH", "").split(":")] if d):
            problem = "libsqlite3.a is not installed"
        else:
            done = subprocess.run([str(HELPERS / "build.sh"), str(out)], capture_output=True, text=True, env={**os.environ, "GOCACHE": str(build_dir() / "gocache")})
            if done.returncode:
                problem = "helper build failed: " + done.stderr[-400:]
        BUILT["helpers"] = (out, problem)
    return BUILT["helpers"]


class SqliteHelperTests(unittest.TestCase):
    def setUp(self):
        self.out, problem = helpers_built()
        if problem:
            self.skipTest(problem)

    def test_helpers_are_static_executables(self):
        for name in ("yhp-sqlite", "yhp-tls"):
            data = (self.out / name).read_bytes()
            self.assertEqual(data[:4], b"\x7fELF")
            done = subprocess.run(["readelf", "-lW", str(self.out / name)], capture_output=True, text=True) if have("readelf") else None
            if done:
                self.assertNotIn("INTERP", done.stdout, name + " needs a dynamic loader")

    def test_database_through_the_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "app.db"
            done = run("sqlite_demo", str(self.out / "yhp-sqlite"), str(db), timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            lines = done.stdout.splitlines()
            self.assertTrue(lines[0].startswith("helper sqlite 3."), lines[0])
            self.assertEqual("\n".join(lines[1:]) + "\n", expected_demo_output())
            # independent oracle: Python's sqlite3 reads the file the helper wrote
            con = sqlite3.connect(db)
            rows = con.execute("select id, name, qty, price, note from items order by id").fetchall()
            con.close()
            self.assertEqual(rows, [(1, "apple", 4, 1.5, None), (2, "tab\there é中", 8, 2.25, bytes([0, 255, 16])), (3, None, None, None, None)])

    def test_bulk_and_second_open_in_the_same_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "bulk.db"
            done = run("sqlite_demo", str(self.out / "yhp-sqlite"), str(db), "500", timeout=120)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("bulk 503\n", done.stdout)
            con = sqlite3.connect(db)
            self.assertEqual(con.execute("select count(*), sum(qty) from items where name like 'bulk%'").fetchone(), (500, sum(range(500))))
            con.close()

    def test_helper_survives_protocol_errors(self):
        helper = subprocess.Popen([str(self.out / "yhp-sqlite")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertTrue(helper.stdout.readline().startswith("HELLO\tyhp-sqlite\tYHP1\tsqlite 3."))

            def call(line):
                helper.stdin.write(line + "\n")
                helper.stdin.flush()
                return helper.stdout.readline().rstrip("\n")
            self.assertEqual(call("garbage"), "?\terr\t1\tmalformed request")
            self.assertEqual(call("1\tquery\tselect 1"), "1\terr\t21\tno database open")
            self.assertEqual(call("2\topen\t:memory:"), "2\tok")
            self.assertEqual(call("3\topen\t:memory:"), "3\terr\t21\tdatabase already open")
            self.assertEqual(call("4\tfrob"), "4\terr\t1\tunknown verb")
            self.assertEqual(call("5\texec\tcreate table t (v)"), "5\tok\t0\t0")
            self.assertEqual(call("6\texec\tinsert into t values (?)\ttline\\none\\ttab\\\\"), "6\tok\t1\t1")
            helper.stdin.write("7\tquery\tselect v, ?, ? from t\tx0a0b\tn\n")
            helper.stdin.flush()
            self.assertEqual(helper.stdout.readline(), "7\tcols\tv\t?\t?\n")
            self.assertEqual(helper.stdout.readline(), "7\trow\ttline\\none\\ttab\\\\\tx0a0b\tn\n")
            self.assertEqual(helper.stdout.readline(), "7\tok\t1\n")
            self.assertEqual(call("8\tclose"), "8\tok")
            self.assertEqual(helper.wait(timeout=10), 0)
        finally:
            reap(helper)


def expected_demo_output():
    return """insert {changes: 1, rowid: 1}
insert {changes: 1, rowid: 2}
[id, name, qty, price, note]
[1, apple, 3, 1.5, null]
[2, tab\there é中, 7, 2.25, [0, 255, 16]]
[3, null, null, null, null]
{columns: [n, total], rows: [[2, 10]]}
{changes: 2, rowid: 3}
error: sqlite error 1: no such table: nosuch
error: sqlite error 1: near "from": syntax error
error: sqlite error 2067: UNIQUE constraint failed: items.name
[[apple]]
exit 0
"""


class TlsHelperTests(unittest.TestCase):
    def setUp(self):
        self.out, problem = helpers_built()
        if problem:
            self.skipTest(problem)
        if not have("openssl"):
            self.skipTest("the openssl command is needed to make a test certificate")
        self.tmp = Path(tempfile.mkdtemp(prefix="tls_"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.key, self.cert = self.tmp / "key.pem", self.tmp / "cert.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(self.key), "-out", str(self.cert), "-days", "2",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], capture_output=True, check=True)

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                data = ("secure hello %s é" % self.path).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(self.cert), str(self.key))
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = str(self.server.server_address[1])

    def test_https_get_through_the_helper(self):
        done = run("https_demo", str(self.out / "yhp-tls"), "localhost", self.port, "/path", str(self.cert), timeout=60)
        lines = done.stdout.splitlines()
        self.assertRegex(lines[0], r"^OK TLS 1\.[23] TLS_")
        self.assertEqual(lines[1], "200 secure hello /path é")

    def test_unknown_certificate_is_rejected_and_there_is_no_way_to_skip_verification(self):
        done = run("https_demo", str(self.out / "yhp-tls"), "localhost", self.port, "/", timeout=60)
        self.assertRegex(done.stdout, r"^ERR tls helper: ERR handshake: tls: failed to verify certificate: x509: ")

    def test_wrong_host_name_is_rejected(self):
        done = run("https_demo", str(self.out / "yhp-tls"), "127.0.0.2", self.port, "/", str(self.cert), timeout=60)
        self.assertTrue(done.stdout.startswith("ERR tls helper: ERR "), done.stdout)

    def test_connection_refused_is_reported_by_the_helper(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            closed = str(s.getsockname()[1])
        done = run("https_demo", str(self.out / "yhp-tls"), "localhost", closed, "/", str(self.cert), timeout=60)
        self.assertTrue(done.stdout.startswith("ERR tls helper: ERR connect: "), done.stdout)


if __name__ == "__main__":
    unittest.main()

"""Shared support of the tests of the reference applications (examples/reference_apps/*): building the programs, starting and stopping them, small clients.

Everything runs on 127.0.0.1 with throw-away data in a temporary directory; no real service, token or network is involved.  The programs are native ELFs built with the
compiler of the tree (appsupport.build); Python is only the test client.  The SQLite helper of the tree (yhp-sqlite) is built once and given to the programs through
YUMI_HELPER_DIR."""
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import appsupport as A

ROOT = A.ROOT
REF = ROOT / "examples" / "reference_apps"
URL_LINE = re.compile(r"^https?://127\.0\.0\.1:(\d+)\s*$")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def helper_env(extra=None):
    env = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir())}
    env.update(extra or {})
    return env


class App:
    """A native program under test.  It is started with `args` and `env`; the first stdout line that looks like http://127.0.0.1:PORT (std.web prints it) gives the port,
    a program without an HTTP side (the long-polling bot) is ready after its line `READY`.  stdout and stderr are collected (no pipe can fill up); `log()` returns both."""

    def __init__(self, elf, args=(), env=None, cwd=None, ready="url", timeout=30):
        self.elf = elf
        self.args = [str(a) for a in args]
        self.env = helper_env(env)
        self.cwd = cwd
        self.ready = ready
        self.timeout = timeout
        self.lines = []
        self.errors = []
        self.port = None
        self.base = None
        self.proc = None
        self.start()

    def start(self):
        self.proc = subprocess.Popen(A.delayed([str(self.elf), *self.args]), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env, cwd=self.cwd)
        self._ready = threading.Event()
        threading.Thread(target=self._pump, args=(self.proc.stdout, self.lines, True), daemon=True).start()
        threading.Thread(target=self._pump, args=(self.proc.stderr, self.errors, False), daemon=True).start()
        if not self._ready.wait(self.timeout):
            self.kill()
            raise AssertionError("the program did not become ready: stdout=%r stderr=%r" % (self.lines[-5:], self.errors[-5:]))
        if self.proc.poll() is not None:
            raise AssertionError("the program ended at start (rc=%s): stdout=%r stderr=%r" % (self.proc.returncode, self.lines[-5:], self.errors[-5:]))

    def _pump(self, stream, sink, primary):
        for line in stream:
            sink.append(line.rstrip("\n"))
            if primary and not self._ready.is_set():
                m = URL_LINE.match(line)
                if self.ready == "url" and m:
                    self.port = int(m.group(1))
                    self.base = "http://127.0.0.1:%d" % self.port
                    self._ready.set()
                elif self.ready == line.strip():
                    self._ready.set()
        self._ready.set()          # the stream ended: wake the starter, which then sees the dead process

    def alive(self):
        return self.proc.poll() is None

    def log(self):
        return "\n".join(self.lines + self.errors)

    def stop(self, sig=signal.SIGTERM, wait=10):
        """Ends the program with a signal and waits; returns its exit code (None if it had to be killed)."""
        if self.proc.poll() is None:
            self.proc.send_signal(sig)
            try:
                self.proc.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                self.kill()
                return None
        return self.proc.returncode

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()

    def restart(self):
        """Starts the program again with the same arguments (a fixed --port keeps the address)."""
        self.stop()
        for f in (self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except Exception:
                pass
        self.lines.clear()
        self.errors.clear()
        self.port = None
        self.start()

    def rss_kb(self):
        with open("/proc/%d/status" % self.proc.pid) as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
        return 0

    def fds(self):
        return len(os.listdir("/proc/%d/fd" % self.proc.pid))

    def close(self):
        self.stop()
        for f in (self.proc.stdout, self.proc.stderr):
            try:
                f.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def http(method, url, body=None, headers=None, timeout=15):
    """(status, headers (lower-case names), body bytes) of one request; an HTTP error status is a normal answer."""
    data = body
    hs = dict(headers or {})
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode()
        hs.setdefault("Content-Type", "application/json")
    elif isinstance(body, str):
        data = body.encode()
    req = urllib.request.Request(url, data=data, headers=hs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        try:
            return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()
        finally:
            e.close()


def get_json(url, **kw):
    status, headers, body = http("GET", url, **kw)
    return status, json.loads(body or b"null")


def temp_dir(test):
    d = tempfile.mkdtemp(prefix="refapp_")
    test.addCleanup(shutil.rmtree, d, True)
    return Path(d)


def chrome_path():
    for name in (os.environ.get("YUMI_TEST_CHROME", ""), "google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name) if name else None
        if found:
            return found
    return None


def make_init_data(token, user, auth_date=None, extra=None, tamper=None):
    """Telegram's Mini App initData, built the way the documentation says (an independent implementation: the oracle for the server's check):
    data_check_string = the received key=value pairs except `hash`, sorted by key, joined by newlines; secret_key = HMAC_SHA256(key="WebAppData", msg=bot token);
    hash = hex(HMAC_SHA256(key=secret_key, msg=data_check_string)).  Returns the query string a Mini App gets in Telegram.WebApp.initData."""
    import hashlib
    import hmac
    import urllib.parse
    fields = {"auth_date": str(int(time.time()) if auth_date is None else auth_date), "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False)}
    fields.update(extra or {})
    check = "\n".join("%s=%s" % (k, fields[k]) for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        fields = tamper(fields)
    return urllib.parse.urlencode(fields)


def wait_for(predicate, timeout=15, step=0.05, what="condition"):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = predicate()
        if last:
            return last
        time.sleep(step)
    raise AssertionError("timed out waiting for " + what)


def skip_unless_browser(cls):
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return unittest.skip("Playwright is not installed: NOT MEASURED")(cls)
    if chrome_path() is None:
        return unittest.skip("no Chromium executable (set YUMI_TEST_CHROME): NOT MEASURED")(cls)
    return cls

"""Support of the reference-application tests (examples/reference_apps/*, stage H8a): start a native app, talk to it over HTTP with a cookie-keeping client,
and drive it with headless Chromium.

The apps are native ELFs built by the tree compiler (appsupport.build); Python is only the client and the oracle.  Every app is started in a fresh data directory with a
minimal environment (PATH=/usr/bin:/bin for the SQLite helper's `sqlite3`, YUMI_HELPER_DIR, APP_ROOT, DATA_DIR, YUMI_PORT=0, PASSWORD_ITERATIONS=1000 so that the
tests do not wait for the production cost of a password record).  Playwright and Chromium are optional: without them the browser tests are SKIPPED with a reason (a skip is NOT a pass)."""
import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import appsupport as A

try:
    from playwright.sync_api import sync_playwright
except ImportError:      # pragma: no cover
    sync_playwright = None

REF = A.ROOT / "examples" / "reference_apps"


def chrome_path():
    for name in (os.environ.get("YUMI_TEST_CHROME", ""), "google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name) if name else None
        if found:
            return found
    return None


class Resp:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body
        self.text = body.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.body)

    def header(self, name, default=None):
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return default

    def all_headers(self, name):
        return [v for k, v in self.raw_headers if k.lower() == name.lower()]


class Client:
    """A tiny browser-like client: keeps cookies, never follows redirects by itself, sends Host and (for unsafe methods) a same-origin Origin like a browser does."""

    def __init__(self, base, origin=True):
        self.base = base
        self.host = base.split("//", 1)[1]
        self.cookies = {}
        self.origin = origin

    def request(self, method, path, body=None, headers=None, form=None, json_body=None, cookies=True, origin=None):
        h = {"Host": self.host, "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"}
        h.update(headers or {})
        data = body
        if form is not None:
            data = urllib.parse.urlencode(form, doseq=True).encode()
            h.setdefault("Content-Type", "application/x-www-form-urlencoded")
        if json_body is not None:
            data = json.dumps(json_body).encode()
            h.setdefault("Content-Type", "application/json")
            h["Accept"] = "application/json"
        if isinstance(data, str):
            data = data.encode()
        if method not in ("GET", "HEAD", "OPTIONS") and self.origin and origin is not False:
            h.setdefault("Origin", origin or self.base)
        if cookies and self.cookies:
            h["Cookie"] = "; ".join("%s=%s" % kv for kv in self.cookies.items())
        c = http.client.HTTPConnection(self.host.split(":")[0], int(self.host.split(":")[1]), timeout=60)
        try:
            c.request(method, path, body=data, headers=h)
            r = c.getresponse()
            raw = r.read()
            resp = Resp(r.status, {k: v for k, v in r.getheaders()}, raw)
            resp.raw_headers = r.getheaders()
        finally:
            c.close()
        for v in resp.all_headers("Set-Cookie"):
            pair = v.split(";", 1)[0]
            name, _, value = pair.partition("=")
            if "Max-Age=0" in v or value == "":
                self.cookies.pop(name, None)
            else:
                self.cookies[name] = value
        return resp

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, form=None, **kw):
        return self.request("POST", path, form=form, **kw)


def csrf_of(html):
    """The CSRF token of the first form of a page."""
    m = re.search(r'name="csrf" value="([0-9a-f]+)"', html)
    assert m, "no csrf field in the page"
    return m.group(1)


class App:
    """A started app: .base, .data (its data directory), .client(), .close()."""

    def __init__(self, name, env=None, data=None, keep_data=False):
        self.name = name
        self.dir = REF / name
        self.elf = A.build("examples/reference_apps/%s/src/main.yus" % name)
        self.data = Path(data) if data else Path(tempfile.mkdtemp(prefix="ref_%s_" % name))
        self.keep_data = keep_data or bool(data)
        full = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir()), "APP_ROOT": str(self.dir), "DATA_DIR": str(self.data / "data"), "YUMI_PORT": "0",
                "PASSWORD_ITERATIONS": "1000", "HOME": str(self.data)}
        full.update(env or {})
        self.log = open(self.data / "stderr.log", "ab")
        self.proc = subprocess.Popen(A.delayed([str(self.elf)]), stdout=subprocess.PIPE, stderr=self.log, text=True, env=full, cwd=str(self.dir))
        line = self.proc.stdout.readline()
        if not line.startswith("http://127.0.0.1:"):
            self.proc.kill()
            self.log.close()
            raise AssertionError("no address line from %s: %r\n%s" % (name, line, (self.data / "stderr.log").read_text(errors="replace")[-2000:]))
        self.base = line.strip()
        self.port = int(self.base.rsplit(":", 1)[1])
        self.pid = self.proc.pid
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self):
        try:
            for _ in self.proc.stdout:
                pass
        except Exception:
            pass

    def client(self, **kw):
        return Client(self.base, **kw)

    def db_path(self):
        return self.data / "data" / ("%s.sqlite" % self.name)

    def sql(self, query, params=()):
        """Read (or change) the app's SQLite file with Python's sqlite3, as an oracle of what the app stored."""
        import sqlite3
        con = sqlite3.connect(str(self.db_path()), timeout=30)
        try:
            cur = con.execute(query, params)
            rows = cur.fetchall()
            con.commit()
            return rows
        finally:
            con.close()

    def alive(self):
        return self.proc.poll() is None

    def stderr(self):
        self.log.flush()
        return (self.data / "stderr.log").read_text(errors="replace")

    def children(self):
        """Pids of the app's child processes (hashing workers, the SQLite helper)."""
        out = []
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    stat = open("/proc/%s/stat" % p).read()
                    if int(stat.rsplit(")", 1)[1].split()[1]) == self.pid:
                        out.append(int(p))
                except Exception:
                    pass
        return out

    def rss_kb(self):
        total = 0
        for pid in [self.pid] + self.children():
            try:
                total += int(re.search(r"VmRSS:\s+(\d+)", open("/proc/%d/status" % pid).read()).group(1))
            except Exception:
                pass
        return total

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        try:
            self.proc.stdout.close()
        except Exception:
            pass
        self.log.close()
        if not self.keep_data:
            shutil.rmtree(self.data, ignore_errors=True)


def run_unit(name, relative, env=None):
    """Build and run a YumiScript test program (std.testing, exit status 0 = all checks passed); returns the CompletedProcess."""
    elf = A.build(relative)
    full = {"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir())}
    full.update(env or {})
    env = full
    return subprocess.run([str(elf)], capture_output=True, text=True, timeout=300, env=env, cwd=str(REF / name))


OVERFLOW_JS = """() => { const d = document.documentElement; return {sw: d.scrollWidth, cw: d.clientWidth, iw: window.innerWidth, bw: document.body.scrollWidth}; }"""


class Browser:
    """One headless Chromium per test class; pages are created per viewport.  Collects console errors, page errors, failed requests and CSP violations."""

    def __init__(self):
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(executable_path=chrome_path(), args=["--no-sandbox"])

    def close(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()

    def page(self, width, height, mobile=False, scheme=None):
        ctx = self.browser.new_context(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile, device_scale_factor=2 if mobile else 1,
                                       color_scheme=scheme or "light", locale="en-US")
        page = ctx.new_page()
        page.set_default_timeout(15000)
        page.problems = []
        page.on("console", lambda m: page.problems.append("console %s: %s" % (m.type, m.text)) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: page.problems.append("pageerror: %s" % e))
        page.on("requestfailed", lambda r: None if left_behind(r) else page.problems.append("requestfailed: %s %s" % (r.url, r.failure)))
        page.on("response", lambda r: page.problems.append("http %d: %s" % (r.status, r.url)) if r.status >= 400 and not getattr(page, "expect_errors", False) else None)
        page.ctx = ctx
        return page

    def overflow(self, page):
        return page.evaluate(OVERFLOW_JS)


def left_behind(request):
    """The browser asks for the icon after the page is there, and drops that request itself when the page is left before the answer.  The server is asked again: it must give the icon."""
    if request.failure != "net::ERR_ABORTED" or not request.url.endswith("/static/favicon.svg"):
        return False
    try:
        with urllib.request.urlopen(request.url, timeout=15) as answer:
            return answer.status == 200 and answer.headers["Content-Type"].startswith("image/svg+xml") and b"<svg" in answer.read()
    except OSError:
        return False


def assert_no_horizontal_scroll(test, page, label=""):
    o = page.evaluate(OVERFLOW_JS)
    test.assertLessEqual(o["sw"], o["iw"], "horizontal scroll on %s: %r" % (label or page.url, o))
    test.assertLessEqual(o["bw"], o["iw"], "body wider than the viewport on %s: %r" % (label or page.url, o))


def wait_until(fn, seconds=10, step=0.1):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()

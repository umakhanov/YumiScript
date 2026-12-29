#!/usr/bin/env python3
"""Soak test of the four reference applications (examples/reference_apps/*), standard library only.

    python3 tests/load/ref_soak.py --app shop --minutes 10 --clients 50 [--iterations 600000] [--json report.json]
    python3 tests/load/ref_soak.py --app all  --minutes 10                  (the four apps one after another)

Run from the repository root with the same environment as tests/apps (YUMIC or the bootstrap seed, YUMI_HELPER_DIR through refsupport, Playwright is NOT needed).
Every app is built, started in a fresh data directory with a minimal environment on 127.0.0.1 (rate limits raised so that 50 clients on one address are not throttled; everything else
is the production configuration, with PASSWORD_ITERATIONS=--iterations, default 600000), and driven by --clients threads for --minutes.  Each client has its own session or token and
does a random weighted mix of the routes of the app, including writes (create / edit / delete, cart and checkout with the payment simulator, bookmarks) and the expected error answers
(404, 422, 401), so that every answer is checked against what that action must return:
  site    pages, posts, static files, sitemap, the contact form (valid and invalid)
  webapp  register once, then task lists with filters / search / pages, create, edit, toggle, delete, account, and sign-out / sign-in now and then
  shop    catalogue, products, cart, a whole purchase (approved and declined cards), and two admin clients that page through orders and ship paid ones
  api     account and token once, then bookmark create / list / search / get / patch / delete, tags, me, OpenAPI, token create and revoke, 401 and 422 answers
An ERROR is: a connection failure or timeout, a 5xx, or a status that the action does not allow.  Every 30 s the script samples the resident memory of the app and its children,
open descriptors, threads and the size of the data directory.
Verdict (exit status 0 = PASS): the app stayed alive, ZERO errors, and the resident memory grew by at most --max-growth percent between the middle of the run (the median of the samples
taken between 25 % and 50 % of the time) and its end (the median of the last three samples).  Nothing of the results is committed; the report goes to stdout and to --json."""
import argparse
import http.client
import json
import os
import random
import re
import statistics
import sys
import threading
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tests" / "apps"))
sys.path.insert(0, str(ROOT / "tests"))
import refsupport as R  # noqa: E402

QUIET = {"RATE_LIMIT": "1000000", "AUTH_LIMIT": "1000000", "CONTACT_LIMIT": "1000000", "ADMIN_LIMIT": "1000000", "WEBHOOK_LIMIT": "1000000", "LOGIN_FAILURES": "1000"}
ADMIN_PW = "soak admin pass 1"
PW = "soak password 123"
CSRF = re.compile(r'name="csrf" value="([0-9a-f]+)"')


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.count = {}
        self.latency = []
        self.errors = []
        self.error_count = 0
        self.requests = 0

    def add(self, name, seconds, error=None):
        with self.lock:
            self.requests += 1
            self.count[name] = self.count.get(name, 0) + 1
            self.latency.append(seconds)
            if error:
                self.error_count += 1
                if len(self.errors) < 40:
                    self.errors.append("%s: %s" % (name, error))


class Cli:
    """One persistent connection and a cookie jar."""

    def __init__(self, base, stats):
        self.host, self.port = base.split("//", 1)[1].split(":")
        self.port = int(self.port)
        self.base = base
        self.cookies = {}
        self.conn = None
        self.stats = stats

    def _connect(self):
        self.conn = http.client.HTTPConnection(self.host, self.port, timeout=60)

    def req(self, name, method, path, expect=(200,), form=None, body=None, headers=None):
        h = {"Host": "%s:%d" % (self.host, self.port), "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"}
        h.update(headers or {})
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form, doseq=True).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        if method not in ("GET", "HEAD"):
            h["Origin"] = self.base
        if self.cookies:
            h["Cookie"] = "; ".join("%s=%s" % kv for kv in self.cookies.items())
        started = time.perf_counter()
        error = None
        status, raw = 0, b""
        for attempt in (1, 2):
            try:
                if self.conn is None:
                    self._connect()
                self.conn.request(method, path, body=data, headers=h)
                r = self.conn.getresponse()
                raw = r.read()
                status = r.status
                for v in r.msg.get_all("Set-Cookie") or []:
                    pair = v.split(";", 1)[0]
                    k, _, val = pair.partition("=")
                    if "Max-Age=0" in v or val == "":
                        self.cookies.pop(k, None)
                    else:
                        self.cookies[k] = val
                if r.getheader("Connection", "").lower() == "close":
                    self.conn.close()
                    self.conn = None
                break
            except (http.client.HTTPException, OSError) as exc:
                try:
                    self.conn.close()
                except Exception:
                    pass
                self.conn = None
                # a kept-alive connection that the server closed in the meantime is retried once on a fresh one (not an error); a second failure is
                if attempt == 2:
                    error = "%s %s: %s" % (method, path, exc)
        elapsed = time.perf_counter() - started
        if error is None and status not in expect:
            error = "%s %s -> %d (expected %s)" % (method, path, status, "/".join(str(e) for e in expect))
        self.stats.add(name, elapsed, error)
        self.last = raw.decode("utf-8", "replace")
        return status

    def csrf(self, path):
        self.req("csrf:" + path.split("?")[0], "GET", path)
        m = CSRF.search(self.last)
        return m.group(1) if m else ""


def pick(rng, table):
    total = sum(w for w, _ in table)
    x = rng.uniform(0, total)
    for w, fn in table:
        x -= w
        if x <= 0:
            return fn
    return table[-1][1]


# ---------------------------------------------------------------- site
class SiteClient:
    def __init__(self, cli, rng, ident):
        self.c, self.rng, self.ident = cli, rng, ident
        self.cli = cli
        self.cli.req("setup:work", "GET", "/work")
        self.works = sorted(set(re.findall(r'href="/work/([a-z0-9-]+)"', self.cli.last))) or ["harbor-cafe"]
        self.cli.req("setup:blog", "GET", "/blog")
        self.posts = sorted(set(re.findall(r'href="/blog/([a-z0-9-]+)"', self.cli.last))) or ["why-small-pages"]

    def page(self, path):
        return lambda: self.cli.req("page", "GET", path)

    def contact(self, valid):
        t = self.cli.csrf("/contact")
        data = {"csrf": t, "name": "Soak Client %d" % self.ident, "email": "soak%d@example.org" % self.ident, "topic": "project", "message": "Hello from the soak test, message number %d." % self.rng.randint(1, 10 ** 9), "website": ""}
        if not valid:
            data["email"] = "not-an-email"
        self.cli.req("contact" if valid else "contact-invalid", "POST", "/contact", expect=(303,) if valid else (422,), form=data)

    def step(self):
        table = [(10, self.page("/")), (4, self.page("/services")), (4, self.page("/work")), (6, lambda: self.cli.req("work-item", "GET", "/work/" + self.rng.choice(self.works))),
                 (4, self.page("/blog")), (6, lambda: self.cli.req("post", "GET", "/blog/" + self.rng.choice(self.posts))), (3, self.page("/about")), (2, self.page("/privacy")),
                 (3, self.page("/health")), (6, lambda: self.cli.req("static", "GET", "/static/site.css")), (3, lambda: self.cli.req("static", "GET", "/static/site.js")),
                 (2, lambda: self.cli.req("sitemap", "GET", "/sitemap.xml")), (1, lambda: self.cli.req("robots", "GET", "/robots.txt")),
                 (3, lambda: self.cli.req("not-found", "GET", "/nope-%d" % self.rng.randint(1, 1000), expect=(404,))), (3, lambda: self.cli.req("not-found", "GET", "/work/nope", expect=(404,))),
                 (3, lambda: self.contact(True)), (2, lambda: self.contact(False))]
        pick(self.rng, table)()


# ---------------------------------------------------------------- webapp
class WebappClient:
    def __init__(self, cli, rng, ident):
        self.cli, self.rng, self.ident = cli, rng, ident
        self.name = "soak_%d_%d" % (ident, int(time.time()) % 100000)
        t = cli.csrf("/register")
        cli.req("register", "POST", "/register", expect=(303,), form={"csrf": t, "username": self.name, "password": PW, "password2": PW})
        self.ids = []
        self.actions = 0

    def refresh(self, query=""):
        self.cli.req("tasks", "GET", "/tasks" + query)
        self.ids = [int(x) for x in re.findall(r'<li class="task[^"]*" id="task-(\d+)"', self.cli.last)]

    def token(self):
        m = CSRF.search(self.cli.last)
        return m.group(1) if m else self.cli.csrf("/tasks")

    def create(self):
        self.refresh()
        t = self.token()
        self.cli.req("task-create", "POST", "/tasks", expect=(303,), form={"csrf": t, "title": "Soak task %d" % self.rng.randint(1, 10 ** 9), "notes": "n" * self.rng.randint(0, 200), "priority": self.rng.choice(["low", "normal", "high"]), "due": self.rng.choice(["", "2026-12-31", "2027-03-01"])})

    def invalid(self):
        t = self.token() if CSRF.search(self.cli.last) else self.cli.csrf("/tasks")
        self.cli.req("task-invalid", "POST", "/tasks", expect=(422,), form={"csrf": t, "title": "", "notes": "", "priority": "normal", "due": ""})

    def on_one(self, what):
        self.refresh()
        if not self.ids:
            return self.create()
        t = self.token()
        i = self.rng.choice(self.ids)
        if what == "toggle":
            self.cli.req("task-toggle", "POST", "/tasks/%d/toggle" % i, expect=(303,), form={"csrf": t})
        elif what == "delete":
            self.cli.req("task-delete", "POST", "/tasks/%d/delete" % i, expect=(303,), form={"csrf": t})
        else:
            self.cli.req("task-edit-form", "GET", "/tasks/%d/edit" % i)
            t2 = CSRF.search(self.cli.last).group(1)
            self.cli.req("task-edit", "POST", "/tasks/%d/edit" % i, expect=(303,), form={"csrf": t2, "title": "Edited %d" % self.rng.randint(1, 10 ** 9), "notes": "", "priority": "high", "due": ""})

    def relogin(self):
        t = self.token()
        self.cli.req("logout", "POST", "/logout", expect=(303,), form={"csrf": t})
        t = self.cli.csrf("/login")
        self.cli.req("login", "POST", "/login", expect=(303,), form={"csrf": t, "username": self.name, "password": PW, "next": "/tasks"})

    def step(self):
        self.actions += 1
        if self.actions % 150 == 0:
            return self.relogin()
        table = [(14, lambda: self.refresh()), (6, lambda: self.refresh("?filter=open")), (4, lambda: self.refresh("?filter=done&page=1")), (4, lambda: self.refresh("?q=soak+task&page=2")),
                 (3, lambda: self.refresh("?q=100%25")), (12, self.create), (8, lambda: self.on_one("toggle")), (6, lambda: self.on_one("edit")), (9, lambda: self.on_one("delete")),
                 (3, lambda: self.cli.req("account", "GET", "/account")), (2, lambda: self.cli.req("health", "GET", "/health")), (2, self.invalid),
                 (2, lambda: self.cli.req("not-found", "GET", "/tasks/999999999/edit", expect=(404,)))]
        pick(self.rng, table)()


# ---------------------------------------------------------------- shop
class ShopClient:
    CARDS = [("4242 4242 4242 4242", "paid")] * 4 + [("4000 0000 0000 0002", "failed")]

    def __init__(self, cli, rng, ident):
        self.cli, self.rng, self.ident = cli, rng, ident
        self.cli.req("setup:catalog", "GET", "/catalog")
        self.slugs = sorted(set(re.findall(r'href="/product/([a-z0-9-]+)"', self.cli.last))) or ["oak-desk-lamp"]
        self.cli.req("setup:catalog2", "GET", "/catalog?page=2")
        self.slugs = sorted(set(self.slugs) | set(re.findall(r'href="/product/([a-z0-9-]+)"', self.cli.last)))
        self.ids = {}

    def product_id(self, slug):
        if slug not in self.ids:
            self.cli.req("product", "GET", "/product/" + slug)
            m = re.search(r'name="product" value="(\d+)"', self.cli.last)
            self.ids[slug] = int(m.group(1)) if m else 0
        return self.ids[slug]

    def add(self, slug=None, qty=None):
        slug = slug or self.rng.choice(self.slugs)
        pid = self.product_id(slug)
        t = CSRF.search(self.cli.last).group(1) if pid and CSRF.search(self.cli.last) else self.cli.csrf("/product/" + slug)
        self.cli.req("cart-add", "POST", "/cart/add", expect=(303,), form={"csrf": t, "product": pid, "qty": qty or self.rng.randint(1, 3)})

    def cart(self):
        self.cli.req("cart", "GET", "/cart")

    def edit_cart(self):
        self.cart()
        ids = re.findall(r'name="product" value="(\d+)"', self.cli.last)
        if not ids:
            return self.add()
        t = CSRF.search(self.cli.last).group(1)
        pid = self.rng.choice(ids)
        if self.rng.random() < 0.5:
            self.cli.req("cart-update", "POST", "/cart/update", expect=(303,), form={"csrf": t, "product": pid, "qty": self.rng.randint(0, 4)})
        else:
            self.cli.req("cart-remove", "POST", "/cart/remove", expect=(303,), form={"csrf": t, "product": pid})

    def purchase_flow(self):
        for _ in range(self.rng.randint(1, 3)):
            self.add()
        self.cli.req("checkout", "GET", "/checkout")
        m = CSRF.search(self.cli.last)
        t = m.group(1) if m else ""
        data = {"csrf": t, "name": "Soak Buyer %d" % self.ident, "email": "buyer%d@example.org" % self.ident, "address": "1 Soak Street", "city": "Oslo", "postcode": "0150"}
        loc = self.post_location("checkout-post", "/checkout", data)
        m = re.search(r"/pay/(ord_[0-9a-f]{16})", loc or "")
        if not m:
            return                       # an empty cart or an item that went out of stock: the action answered correctly with a redirect to the cart
        ref = m.group(1)
        self.cli.req("pay-form", "GET", "/pay/" + ref)
        t = CSRF.search(self.cli.last).group(1)
        card, outcome = self.rng.choice(self.CARDS)
        self.cli.req("pay", "POST", "/pay/" + ref, expect=(303,), form={"csrf": t, "card": card, "expiry": "12/30", "cvc": "123"})
        self.cli.req("order", "GET", "/order/" + ref)
        if 'id="status">%s<' % outcome not in self.cli.last:
            self.cli.stats.add("order-status-check", 0.0, "order %s: expected %s, page says %s" % (ref, outcome, re.search(r'id="status">([a-z]+)<', self.cli.last)))

    def post_location(self, name, path, form):
        """POST that returns the Location header (the plain req() does not keep headers)."""
        h = {"Host": "%s:%d" % (self.cli.host, self.cli.port), "Origin": self.cli.base, "Content-Type": "application/x-www-form-urlencoded", "Accept": "text/html"}
        if self.cli.cookies:
            h["Cookie"] = "; ".join("%s=%s" % kv for kv in self.cli.cookies.items())
        started = time.perf_counter()
        error, loc = None, None
        try:
            if self.cli.conn is None:
                self.cli._connect()
            self.cli.conn.request("POST", path, body=urllib.parse.urlencode(form).encode(), headers=h)
            r = self.cli.conn.getresponse()
            r.read()
            loc = r.getheader("Location")
            if r.status != 303:
                error = "POST %s -> %d (expected 303)" % (path, r.status)
        except (http.client.HTTPException, OSError) as exc:
            self.cli.conn = None
            error = "POST %s: %s" % (path, exc)
        self.cli.stats.add(name, time.perf_counter() - started, error)
        return loc

    def step(self):
        table = [(10, lambda: self.cli.req("home", "GET", "/")), (14, lambda: self.cli.req("catalog", "GET", "/catalog?page=%d" % self.rng.randint(1, 2))),
                 (6, lambda: self.cli.req("catalog-filter", "GET", "/catalog?category=%s&sort=%s" % (self.rng.choice(["Desk", "Audio", "Travel", "Kitchen"]), self.rng.choice(["name", "price_asc", "price_desc", "new"])))),
                 (4, lambda: self.cli.req("catalog-search", "GET", "/catalog?q=" + self.rng.choice(["lamp", "coffee", "bag", "100%25", "zzz"]))),
                 (14, lambda: self.cli.req("product", "GET", "/product/" + self.rng.choice(self.slugs))), (10, self.add), (6, self.cart), (5, self.edit_cart), (12, self.purchase_flow),
                 (2, lambda: self.cli.req("not-found", "GET", "/product/nope", expect=(404,))), (2, lambda: self.cli.req("health", "GET", "/health"))]
        pick(self.rng, table)()


class ShopAdmin:
    def __init__(self, cli, rng, ident):
        self.cli, self.rng = cli, rng
        t = cli.csrf("/admin/login")
        cli.req("admin-login", "POST", "/admin/login", expect=(303,), form={"csrf": t, "username": "admin", "password": ADMIN_PW})

    def step(self):
        def orders():
            self.cli.req("admin-orders", "GET", "/admin/orders?status=%s&page=%d" % (self.rng.choice(["paid", "failed", "pending", "shipped", ""]), self.rng.randint(1, 3)))

        def order():
            self.cli.req("admin-orders", "GET", "/admin/orders?status=paid")
            ids = re.findall(r'href="/admin/orders/(\d+)"', self.cli.last)
            if not ids:
                return
            i = self.rng.choice(ids)
            self.cli.req("admin-order", "GET", "/admin/orders/" + i)
            m = CSRF.search(self.cli.last)
            if m and 'id="to-shipped"' in self.cli.last and self.rng.random() < 0.5:
                self.cli.req("admin-ship", "POST", "/admin/orders/%s/status" % i, expect=(303,), form={"csrf": m.group(1), "status": "shipped"})
        table = [(8, lambda: self.cli.req("admin-home", "GET", "/admin")), (10, orders), (10, order), (3, lambda: self.cli.req("admin-products", "GET", "/admin/products"))]
        pick(self.rng, table)()
        time.sleep(self.rng.uniform(0.05, 0.3))


# ---------------------------------------------------------------- api
class ApiClient:
    def __init__(self, cli, rng, ident):
        self.cli, self.rng, self.ident = cli, rng, ident
        self.name = "soak_%d_%d" % (ident, int(time.time()) % 100000)
        cli.req("register", "POST", "/v1/users", expect=(201,), body={"username": self.name, "password": PW})
        cli.req("token", "POST", "/v1/tokens", expect=(201,), body={"username": self.name, "password": PW, "name": "soak"})
        self.token = json.loads(cli.last)["token"]
        self.auth = {"Authorization": "Bearer " + self.token}
        self.ids = []
        self.n = 0

    def call(self, name, method, path, expect, body=None):
        return self.cli.req(name, method, path, expect=expect, body=body, headers=self.auth)

    def create(self):
        self.n += 1
        body = {"url": "https://example.com/soak/%d/%d/%d" % (self.ident, self.n, self.rng.randint(1, 10 ** 9)), "title": "Soak bookmark %d" % self.n, "notes": "n" * self.rng.randint(0, 100),
                "tags": self.rng.sample(["alpha", "beta", "gamma", "delta", "rust", "web"], self.rng.randint(0, 3))}
        if self.call("bookmark-create", "POST", "/v1/bookmarks", (201,), body) == 201:
            self.ids.append(json.loads(self.cli.last)["id"])

    def on_one(self, what):
        if not self.ids:
            return self.create()
        i = self.rng.choice(self.ids)
        if what == "get":
            self.call("bookmark-get", "GET", "/v1/bookmarks/%d" % i, (200,))
        elif what == "patch":
            self.call("bookmark-patch", "PATCH", "/v1/bookmarks/%d" % i, (200,), {"title": "Patched %d" % self.rng.randint(1, 10 ** 9), "tags": ["patched"]})
        else:
            self.call("bookmark-delete", "DELETE", "/v1/bookmarks/%d" % i, (204,))
            self.ids.remove(i)

    def token_cycle(self):
        self.cli.req("token", "POST", "/v1/tokens", expect=(201,), body={"username": self.name, "password": PW, "name": "cycle"})
        made = json.loads(self.cli.last)
        self.call("token-revoke", "DELETE", "/v1/tokens/%d" % made["id"], (204,))

    def step(self):
        q = self.rng.choice(["", "q=soak", "q=patched", "tag=alpha", "tag=patched&limit=5", "limit=100&offset=0", "q=100%25", "offset=20&limit=10"])
        table = [(14, self.create), (14, lambda: self.call("bookmark-list", "GET", "/v1/bookmarks?" + q, (200,))), (10, lambda: self.on_one("get")), (8, lambda: self.on_one("patch")),
                 (8, lambda: self.on_one("delete")), (3, lambda: self.call("tags", "GET", "/v1/tags", (200,))), (3, lambda: self.call("me", "GET", "/v1/me", (200,))),
                 (2, lambda: self.cli.req("health", "GET", "/health")), (2, lambda: self.cli.req("openapi", "GET", "/openapi.json")),
                 (2, lambda: self.cli.req("no-token", "GET", "/v1/bookmarks", expect=(401,))), (2, lambda: self.call("invalid", "POST", "/v1/bookmarks", (422,), {"url": "ftp://x", "title": ""})),
                 (1, lambda: self.call("not-found", "GET", "/v1/bookmarks/999999999", (404,))), (0.5, self.token_cycle)]
        pick(self.rng, table)()


APPS = {"site": SiteClient, "webapp": WebappClient, "shop": ShopClient, "api": ApiClient}


# ---------------------------------------------------------------- sampling and reporting
def fds(pid):
    try:
        return len(os.listdir("/proc/%d/fd" % pid))
    except OSError:
        return -1


def threads(pid):
    try:
        return int(re.search(r"Threads:\s+(\d+)", open("/proc/%d/status" % pid).read()).group(1))
    except Exception:
        return -1


def rss_main(pid):
    try:
        return int(re.search(r"VmRSS:\s+(\d+)", open("/proc/%d/status" % pid).read()).group(1))
    except Exception:
        return -1


def dir_kb(path):
    total = 0
    for p in Path(path).rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total // 1024


def percentile(values, p):
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p / 100.0))]


def run_app(name, minutes, clients, iterations, max_growth, verbose=True):
    env = dict(QUIET, PASSWORD_ITERATIONS=str(iterations))
    if name == "shop":
        env["ADMIN_PASSWORD"] = ADMIN_PW
        env["PENDING_SECONDS"] = "86400"
    app = R.App(name, env=env)
    stats = Stats()
    stop = threading.Event()
    samples = []
    started = time.time()
    try:
        if name == "shop":
            app.sql("UPDATE products SET stock = 100000000")      # the soak must not run out of goods; overselling is covered by the unit and HTTP tests
        pid = app.pid
        base = app.base
        rss0, total0 = rss_main(pid), app.rss_kb()
        ready = threading.Barrier(clients + 1)
        failures = []

        def worker(i):
            rng = random.Random(1000 + i)
            cli = Cli(base, stats)
            try:
                cls = ShopAdmin if (name == "shop" and i < 2) else APPS[name]
                me = cls(cli, rng, i)
            except Exception as exc:                  # a client that cannot even start is an error of the run
                stats.add("setup-failed", 0.0, "client %d: %r" % (i, exc))
                failures.append(i)
                ready.wait()
                return
            ready.wait()
            while not stop.is_set():
                try:
                    me.step()
                except Exception as exc:
                    stats.add("client-crash", 0.0, "client %d: %r" % (i, exc))
                    time.sleep(0.2)
                if name != "shop" or i >= 2:
                    time.sleep(rng.uniform(0.0, 0.03))

        pool = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(clients)]
        for t in pool:
            t.start()
        ready.wait()
        setup_seconds = time.time() - started
        begin = time.time()
        end = begin + minutes * 60.0
        alive = True
        while time.time() < end:
            time.sleep(min(30.0, max(0.5, end - time.time())))
            if not app.alive():
                alive = False
                break
            samples.append({"t": round(time.time() - begin), "rss_main_kb": rss_main(pid), "rss_total_kb": app.rss_kb(), "fds": fds(pid), "threads": threads(pid), "data_kb": dir_kb(app.data),
                            "children": len(app.children()), "requests": stats.requests, "errors": stats.error_count})
            if verbose:
                s = samples[-1]
                print("  [%s] t=%4ds requests=%d errors=%d rss=%d KB fds=%d threads=%d data=%d KB" % (name, s["t"], s["requests"], s["errors"], s["rss_total_kb"], s["fds"], s["threads"], s["data_kb"]), flush=True)
        stop.set()
        for t in pool:
            t.join(timeout=90)
        duration = time.time() - begin
        alive = alive and app.alive()
        mid = [s["rss_total_kb"] for s in samples if duration * 0.25 <= s["t"] <= duration * 0.5]
        last = [s["rss_total_kb"] for s in samples[-3:]]
        growth = None
        if mid and last and statistics.median(mid) > 0:
            growth = round((statistics.median(last) - statistics.median(mid)) * 100.0 / statistics.median(mid), 1)
        lat = stats.latency
        server_errors = [e for e in stats.errors if " -> 5" in e]
        report = {
            "app": name, "minutes": minutes, "clients": clients, "password_iterations": iterations, "setup_seconds": round(setup_seconds, 1), "duration_seconds": round(duration, 1),
            "requests": stats.requests, "requests_per_second": round(stats.requests / duration, 1) if duration else 0, "errors": stats.error_count, "first_errors": stats.errors, "server_5xx": len(server_errors),
            "latency_ms": {"p50": round(percentile(lat, 50) * 1000, 1), "p95": round(percentile(lat, 95) * 1000, 1), "p99": round(percentile(lat, 99) * 1000, 1), "max": round(max(lat) * 1000, 1) if lat else 0},
            "alive_at_end": alive, "rss_total_kb": {"start": total0, "start_main": rss0, "mid_median": statistics.median(mid) if mid else None, "end_median_last3": statistics.median(last) if last else None,
                                                     "max": max([s["rss_total_kb"] for s in samples] or [0]), "growth_percent_mid_to_end": growth},
            "fds": {"first": samples[0]["fds"] if samples else None, "last": samples[-1]["fds"] if samples else None, "max": max([s["fds"] for s in samples] or [0])},
            "threads_last": samples[-1]["threads"] if samples else None, "children_last": samples[-1]["children"] if samples else None, "data_kb_last": samples[-1]["data_kb"] if samples else None,
            "actions": dict(sorted(stats.count.items())), "samples": samples,
        }
        problems = []
        if not alive:
            problems.append("the app died")
        if stats.error_count:
            problems.append("%d errors" % stats.error_count)
        if growth is not None and growth > max_growth:
            problems.append("memory grew %.1f %% (limit %.0f %%)" % (growth, max_growth))
        if growth is None:
            problems.append("memory growth NOT MEASURED (run too short for samples between 25 %% and 50 %% of the time)")
        report["verdict"] = "PASS" if not problems else "FAIL: " + "; ".join(problems)
        report["stderr_tail"] = app.stderr()[-600:]
        return report
    finally:
        stop.set()
        app.close()


def show(r):
    print("=== %s: %s" % (r["app"], r["verdict"]))
    print("  %d clients x %.0f s (setup %.1f s), %d requests, %.1f req/s, errors %d (5xx %d)" % (r["clients"], r["duration_seconds"], r["setup_seconds"], r["requests"], r["requests_per_second"], r["errors"], r["server_5xx"]))
    print("  latency ms: p50 %(p50)s p95 %(p95)s p99 %(p99)s max %(max)s" % r["latency_ms"])
    m = r["rss_total_kb"]
    print("  memory KB (app + children): start %s, mid-run median %s, end median %s, max %s, growth mid->end %s %%" % (m["start"], m["mid_median"], m["end_median_last3"], m["max"], m["growth_percent_mid_to_end"]))
    print("  descriptors first/last/max %s/%s/%s; threads %s; children %s; data %s KB" % (r["fds"]["first"], r["fds"]["last"], r["fds"]["max"], r["threads_last"], r["children_last"], r["data_kb_last"]))
    print("  actions: " + ", ".join("%s=%d" % kv for kv in r["actions"].items()))
    for e in r["first_errors"][:10]:
        print("  error: " + e)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--app", default="all", choices=["all"] + sorted(APPS))
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--clients", type=int, default=50)
    ap.add_argument("--iterations", type=int, default=600000, help="PASSWORD_ITERATIONS of the app (default: the production cost)")
    ap.add_argument("--max-growth", type=float, default=25.0, help="allowed growth of resident memory between the middle and the end of the run, percent")
    ap.add_argument("--json", help="write the full report (with samples) here")
    a = ap.parse_args()
    names = sorted(APPS) if a.app == "all" else [a.app]
    reports = []
    for n in names:
        print("starting %s: %d clients for %.1f minutes" % (n, a.clients, a.minutes), flush=True)
        r = run_app(n, a.minutes, a.clients, a.iterations, a.max_growth)
        show(r)
        reports.append(r)
    if a.json:
        Path(a.json).write_text(json.dumps(reports, indent=1))
    sys.exit(0 if all(r["verdict"] == "PASS" for r in reports) else 1)


if __name__ == "__main__":
    main()

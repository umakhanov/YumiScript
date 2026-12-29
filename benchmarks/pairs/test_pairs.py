"""Equal behaviour of the pairs: one test per pair, the same steps and the same expectations for the YumiScript and the Python program.

    PYTHON -m unittest -v benchmarks/pairs/test_pairs.py          (from the repository root)

PYTHON has the libraries of requirements.txt.  YUMI_TEST_CHROME names a Chromium for 18_window and 19_game.  A missing library or program is a skip, and a skip is not a pass.
Everything runs on this machine: a local Bot API, a local imitator of a language model, no accounts, no keys."""
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(HERE)]
SEED = os.environ.get("YUMIC") or str(ROOT / "bootstrap" / "yumic-seed")
CHROME = os.environ.get("YUMI_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
TOKEN = "123456:SIMULATOR_TOKEN_NOT_REAL"
WORK = None
_built = {}


def setUpModule():
    global WORK
    WORK = Path(tempfile.mkdtemp(prefix="pairs_"))
    unittest.addModuleCleanup(shutil.rmtree, WORK, True)


def build(source):
    source = Path(source)
    if source not in _built:
        out = WORK / ("bin_%d_%s" % (len(_built), source.stem))
        done = subprocess.run([SEED, "build", str(source), "-o", str(out), "--profile=v3"], capture_output=True, text=True, cwd=ROOT, timeout=600)
        if done.returncode:
            raise AssertionError("%s: %s%s" % (source, done.stdout[-1500:], done.stderr[-1500:]))
        _built[source] = out
    return _built[source]


def helpers():
    import syshelpers
    folder, reason = syshelpers.build_dir()
    if folder is None:
        raise unittest.SkipTest(reason)
    return str(folder)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Site(http.server.ThreadingHTTPServer):
    """a web server for the clients: handler(path, headers) -> (status, text)"""
    daemon_threads = True

    def __init__(self, handler):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                status, text = handler(self.path, self.headers)
                data = text.encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json" if text[:1] in "{[" else "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass
        super().__init__(("127.0.0.1", 0), Handler)
        self.address = "http://127.0.0.1:%d" % self.server_port
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Pairs(unittest.TestCase):
    maxDiff = None

    # ---------------------------------------------------------------- the two languages
    def both(self, pair, steps):
        """steps() is run once for each language; what it returns must be the same"""
        self.pair = pair
        seen = {}
        for language in ("yumiscript", "python"):
            with self.subTest(language=language):
                self.language = language
                self.dir = Path(tempfile.mkdtemp(prefix=pair + "_" + language + "_", dir=WORK))
                self.running = []
                try:
                    seen[language] = steps()
                finally:
                    for process in self.running:
                        process.kill()
                        process.wait()
                        for pipe in (process.stdin, process.stdout):
                            if pipe:
                                pipe.close()
        self.assertEqual(len(seen), 2, "one of the two programs failed")
        self.assertEqual(seen["yumiscript"], seen["python"])

    def command(self, program="app"):
        if self.language == "yumiscript":
            return [str(build(HERE / self.pair / (program + ".yus")))]
        return [sys.executable, str(HERE / "harness" / "local.py"), str(HERE / self.pair / (program + ".py"))]

    def env(self, **more):
        base = {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1", "MPLCONFIGDIR": str(self.dir)}
        return {**base, **{k: str(v) for k, v in more.items()}}

    def run_it(self, *args, stdin="", env=None, code=0):
        done = subprocess.run(self.command() + [str(a) for a in args], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=self.dir, env=env or self.env(), timeout=120)
        self.assertEqual(done.returncode, code, done.stdout[-3000:])
        return done.stdout

    def start(self, env, **pipes):
        with open(self.dir / "log", "ab") as log:
            process = subprocess.Popen(self.command(), cwd=self.dir, env=env, stderr=log, **{"stdout": log, **pipes})
        self.running.append(process)
        return process

    def serve(self, **env):
        port = free_port()
        process = self.start(self.env(YUMI_PORT=port, PAIRS_PORT=port, **env))
        end = time.time() + 60
        while time.time() < end:
            self.assertIsNone(process.poll(), (self.dir / "log").read_text(errors="replace")[-3000:])
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                return port
            except OSError:
                time.sleep(0.05)
        self.fail("the server does not answer: " + (self.dir / "log").read_text(errors="replace")[-3000:])

    def lines_until(self, condition, get, seconds=60):
        end = time.time() + seconds
        while time.time() < end:
            now = get()
            if condition(now):
                return now
            time.sleep(0.05)
        self.fail("still %r; log: %s" % (get(), (self.dir / "log").read_text(errors="replace")[-2000:]))

    def client(self, port):
        import httpx
        client = httpx.Client(base_url="http://127.0.0.1:%d" % port, timeout=60)
        self.addCleanup(client.close)
        return client

    # ---------------------------------------------------------------- the beginner tasks
    def test_01_calculator(self):
        def steps():
            out = self.run_it(stdin="2 + 3\n10 / 4\n2 * 1.5\n1 - 5\n1 / 0\n7\ntwo + 2\n1 ^ 2\n1 + 2 + 3\nquit\n")
            self.assertEqual(out, "> 5.0\n> 2.5\n> 3.0\n> -4.0\n> error: division by zero\n" + "> error: write it like 2 + 3\n" * 4 + "> ")
            return out
        self.both("01_calculator", steps)

    def test_02_todo(self):
        def steps():
            self.assertEqual(self.run_it("list"), "")
            self.run_it("add", "Buy milk")
            self.run_it("add", "Позвонить маме")
            out = self.run_it("done", "2")
            self.assertEqual(out, "1. [ ] Buy milk\n2. [x] Позвонить маме\n")
            self.assertEqual(self.run_it("list"), out)
            return json.loads((self.dir / "todo.json").read_text(encoding="utf-8"))
        self.both("02_todo", steps)

    def test_03_bot(self):
        from yumiscript_core import telegram_sim as sim

        def steps():
            texts = ["/start", "/help", "good morning", "Привет <b>"]
            person = {"id": 5, "is_bot": False, "first_name": "Ann"}
            updates = [{"update_id": n, "message": {"message_id": n, "date": 1797984000, "chat": {"id": 5, "type": "private"}, "from": person, "text": text}} for n, text in enumerate(texts, 1)]
            with sim.simulator(updates) as (url, server):
                self.start(self.env(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_API_URL=url))
                got = self.lines_until(lambda x: len(x) >= 4, lambda: [m["text"] for m in sim.sent(server)])
                self.running[-1].kill()
            # aiogram handles updates of one batch at the same time, so the order of the answers is not fixed
            self.assertEqual(sorted(got), sorted(["Hi! Send me a text.", "I repeat what you write.", "You said: good morning", "You said: Привет <b>"]))
            return sorted(got)
        self.both("03_bot", steps)

    def test_04_site(self):
        def steps():
            client = self.client(self.serve())
            self.assertNotIn("<li>", client.get("/").text)
            for text in ("Hello", "<script>&"):
                answer = client.post("/add", data={"text": text})
                self.assertIn(answer.status_code, (302, 303))
                self.assertEqual(answer.headers["location"], "/")
            page = client.get("/").text
            # the page of YumiScript is made of the parts of std.ui, that of Python is a template: what a visitor reads is compared, not the tags
            self.assertNotIn("<script>&", page)
            notes = [re.sub(r"<[^>]*>", "", item) for item in re.findall(r"<li[^>]*>(.*?)</li>", page, re.S)]
            self.assertEqual(notes, ["Hello", "&lt;script&gt;&amp;"])
            self.assertRegex(page, r"<h1[^>]*>Guest book</h1>")
            return notes
        self.both("04_site", steps)

    def test_05_guess(self):
        def steps():
            out = self.run_it("37", stdin="50\n25\n37\n")
            self.assertEqual(out, "Your guess: Too high\nYour guess: Too low\nYour guess: Right! Tries: 3\n")
            # without a secret: the search in halves always ends within seven guesses
            process = self.start(self.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            low, high, text = 1, 100, b""
            for _ in range(8):
                guess = (low + high) // 2
                process.stdin.write(b"%d\n" % guess)
                process.stdin.flush()
                text = process.stdout.readline()
                if b"Right" in text:
                    break
                low, high = (guess + 1, high) if b"low" in text else (low, guess - 1)
            self.assertIn(b"Right", text)
            return out
        self.both("05_guess", steps)

    # ---------------------------------------------------------------- files and texts
    def test_06_folder(self):
        def steps():
            data = self.dir / "data"
            (data / "deep" / "er").mkdir(parents=True)
            for name, size in {"a.txt": 10, "deep/b.txt": 20, "deep/er/c.png": 500, "README": 3, "deep/x.csv": 30}.items():
                (data / name).write_bytes(b"x" * size)
            out = self.run_it(data)
            self.assertEqual(out, ".png 1 500\n.csv 1 30\n.txt 2 30\n(none) 1 3\n")
            return out
        self.both("06_folder", steps)

    def test_07_json(self):
        def steps():
            orders = [{"customer": "ann", "items": [{"price": 5, "count": 2}, {"price": 1, "count": 1}]}, {"customer": "Борис", "items": [{"price": 100, "count": 1}]},
                      {"customer": "ann", "items": []}, {"customer": "cy", "items": [{"price": 11, "count": 1}]}]
            (self.dir / "orders.json").write_text(json.dumps(orders), encoding="utf-8")
            self.assertEqual(self.run_it(), "3 customers\n")
            report = json.loads((self.dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report, [{"customer": "Борис", "total": 100}, {"customer": "ann", "total": 11}, {"customer": "cy", "total": 11}])
            return report
        self.both("07_json", steps)

    def test_08_csv(self):
        def steps():
            (self.dir / "sales.csv").write_text('date,category,amount\n2026-01-01,toys,0.10\n2026-01-02,"books, old",5\n2026-01-03,toys,0.20\n2026-01-04,toys,1000.005\n', encoding="utf-8")
            out = self.run_it()
            self.assertEqual(out, "books, old: 5.00\ntoys: 1000.30\n")
            table = (self.dir / "totals.csv").read_bytes()
            self.assertEqual(table, b'category,total\r\n"books, old",5.00\r\ntoys,1000.30\r\n')
            return out, table
        self.both("08_csv", steps)

    def test_09_dates(self):
        def steps():
            out = self.run_it("2026-12-23", "2027-01-01")
            self.assertEqual(out, "Days between: 9\n2026-12-23 is a Wednesday\n2027-01-01 is a Friday\n30 days later: 2027-01-22\n")
            old = self.run_it("2024-02-01", "1960-02-29")
            self.assertEqual(old, "Days between: -23348\n2024-02-01 is a Thursday\n1960-02-29 is a Monday\n30 days later: 2024-03-02\n")
            return out, old
        self.both("09_dates", steps)

    def test_10_search(self):
        def steps():
            data = self.dir / "data"
            (data / "sub").mkdir(parents=True)
            (data / "a.txt").write_text("one\ntwo cats\nCats\n\nthe end: cat9\n", encoding="utf-8")
            (data / "sub" / "b.txt").write_text("кот\ncat7", encoding="utf-8")
            (data / "c.md").write_text("cat1\n", encoding="utf-8")
            out = self.run_it("cat[s0-9]", data).replace(str(data), "DATA")
            self.assertEqual(out, "DATA/a.txt:2: two cats\nDATA/a.txt:5: the end: cat9\nDATA/sub/b.txt:2: cat7\n")
            self.assertEqual(self.run_it("^dog$", data, code=1), "")
            return out
        self.both("10_search", steps)

    def test_11_cli(self):
        def steps():
            (self.dir / "t.txt").write_text("The cat and the dog. The DOG, a cat; ёж и ёж и ёж и ёж", encoding="utf-8")
            out = [self.run_it("t.txt"), self.run_it("t.txt", "--top=1", "--min=3"), self.run_it("t.txt", "--min=4")]
            self.assertEqual(out, ["ёж 4\nthe 3\nи 3\n", "the 3\n", ""])
            for wrong in (["none.txt"], ["t.txt", "--top=x"], ["t.txt", "--bad=1"], []):
                self.assertIn("usage", self.run_it(*wrong, code=2).lower())
            return out
        self.both("11_cli", steps)

    # ---------------------------------------------------------------- servers and data
    def test_12_rest_api(self):
        def steps():
            client = self.client(self.serve())
            seen = []

            def ask(method, path, status, **more):
                answer = client.request(method, path, **more)
                self.assertEqual(answer.status_code, status, answer.text)
                if status < 400:
                    seen.append(answer.json() if answer.content else None)
            ask("GET", "/books", 200)
            ask("POST", "/books", 201, json={"title": "Dune", "author": "Herbert"})
            ask("POST", "/books", 201, json={"title": "Emma", "author": "Austen"})
            ask("GET", "/books/2", 200)
            ask("GET", "/books", 200, params={"author": "Herbert"})
            ask("DELETE", "/books/1", 204)
            ask("GET", "/books", 200)
            ask("GET", "/books/1", 404)
            ask("DELETE", "/books/1", 404)
            for wrong in ({"title": "", "author": "x"}, {"title": "x"}, {"title": 5, "author": "x"}):
                self.assertIn(client.post("/books", json=wrong).status_code, (400, 422))
            dune, emma = {"id": 1, "title": "Dune", "author": "Herbert"}, {"id": 2, "title": "Emma", "author": "Austen"}
            self.assertEqual(seen, [[], dune, emma, emma, [dune], None, [emma]])
            return seen
        self.both("12_rest_api", steps)

    def test_13_login(self):
        def steps():
            port = self.serve()
            ann, eve = self.client(port), self.client(port)

            def send(client, path, name=None, password=None):
                answer = client.post(path, data={"name": name, "password": password} if name else None, follow_redirects=True)
                return answer.status_code, sorted(set(re.findall(r"Hello, \w+!|This name is taken|Wrong name or password|Sign in", answer.text)))
            self.assertIn("Sign in", ann.get("/").text)
            seen = [send(ann, "/register", "ann", "secret-1"), send(eve, "/register", "ann", "other"), send(eve, "/login", "ann", "wrong"), send(eve, "/login", "nobody", "secret-1"),
                    send(ann, "/logout"), send(ann, "/login", "ann", "secret-1"), send(eve, "/login", "ann", "secret-1")]
            self.assertEqual(seen, [(200, ["Hello, ann!"]), (409, ["Sign in", "This name is taken"]), (401, ["Sign in", "Wrong name or password"]), (401, ["Sign in", "Wrong name or password"]),
                                    (200, ["Sign in"]), (200, ["Hello, ann!"]), (200, ["Hello, ann!"])])
            forged = self.client(port)
            forged.cookies.update({name: value[:-3] + "abc" for name, value in ann.cookies.items()})
            self.assertIn("Sign in", forged.get("/").text)
            return seen
        self.both("13_login", steps)

    def test_14_sqlite(self):
        def steps():
            env = self.env(YUMI_HELPER_DIR=helpers())
            for name, phone in (("Ann", "1"), ("Bob", "2"), ("Joanna", "3"), ("Bob", "22"), ("O'Hara", "4")):
                self.assertEqual(self.run_it("add", name, phone, env=env), "")
            out = self.run_it("list", env=env), self.run_it("find", "ann", env=env)
            self.assertEqual(out, ("Ann: 1\nBob: 22\nJoanna: 3\nO'Hara: 4\n", "Ann: 1\nJoanna: 3\n"))
            return out
        self.both("14_sqlite", steps)

    def test_15_ai_chat(self):
        imitator = subprocess.Popen([str(build(ROOT / "examples/ai_imitators/openai.yus"))], stdout=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin", "IMITATOR_PORT": "0"})
        self.addCleanup(lambda: (imitator.kill(), imitator.wait(), imitator.stdout.close()))
        address = imitator.stdout.readline().strip()

        def steps():
            env = self.env(OPENAI_BASE_URL=address + "/v1", OPENAI_API_KEY="fake-key-0123456789")
            out = self.run_it(stdin="Hello there\nAnd now?\nquit\n", env=env)
            self.assertEqual(out, "You: You said: Hello there [system: Be brief]\nYou: You said: And now? [system: Be brief]\nYou: ")
            import urllib.request
            with urllib.request.urlopen(address + "/seen") as answer:
                messages = json.loads(answer.read())[-1]["body"]["messages"]
            roles = [(m["role"], m["content"]) for m in messages]
            self.assertEqual([r for r, _ in roles], ["system", "user", "assistant", "user"])
            return out, roles
        self.both("15_ai_chat", steps)

    def test_16_html(self):
        def steps():
            (self.dir / "page.html").write_text('<html><head><TITLE>\n News &amp; more </TITLE></head><body><p>No link</p><a href="/about">About <b>us</b></a>\n'
                                                '<A class="x" href="https://example.org/?a=1&amp;b=2">Other\n site</A><a name="here">anchor</a><a href="docs/a.html" title="t">1 &lt; 2</a></body></html>', encoding="utf-8")
            out = self.run_it("http://site.test")
            out = re.sub(r"\s+site ->", " site ->", out)
            self.assertEqual(out, "News & more\nAbout us -> http://site.test/about\nOther site -> https://example.org/?a=1&b=2\n1 < 2 -> http://site.test/docs/a.html\n")
            return out
        self.both("16_html", steps)

    def test_17_chart(self):
        def steps():
            (self.dir / "sales.csv").write_text("month,amount\nJan,100\nFeb,250\nMar,50\n", encoding="utf-8")
            self.run_it()
            tree = ET.fromstring((self.dir / "chart.svg").read_text(encoding="utf-8"))
            texts = {"".join(t.itertext()).strip() for t in tree.iter("{http://www.w3.org/2000/svg}text")}
            self.assertLessEqual({"Sales", "Jan", "Feb", "Mar", "100", "250", "50"}, texts)
            bars = [float(r.get("height")) for r in tree.iter("{http://www.w3.org/2000/svg}rect") if r.get("fill") == "#1f77b4"]
            for path in tree.iter("{http://www.w3.org/2000/svg}path"):
                if path.get("class") == "mc-1":      # std.chart
                    ys = [float(y) for y in re.findall(r"-?[\d.]+", path.get("d"))[1::2]]
                    bars.append(max(ys) - min(ys))
                if "#1f77b4" in (path.get("style") or ""):
                    ys = [float(y) for y in re.findall(r"[ML] \S+ (\S+)", path.get("d"))]
                    bars.append(max(ys) - min(ys))
            shares = [round(b / max(bars), 2) for b in bars]
            self.assertEqual(shares, [0.4, 1.0, 0.2])
            return shares
        self.both("17_chart", steps)

    # ---------------------------------------------------------------- windows and games
    def page(self, address):
        if not CHROME:
            self.skipTest("no Chromium: set YUMI_TEST_CHROME")
        from playwright.sync_api import sync_playwright
        play = sync_playwright().start()
        self.addCleanup(play.stop)
        chrome = play.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
        page = chrome.new_page()
        page.goto(address)
        return play, chrome, page

    def interface(self):
        """the address of the program's interface"""
        if self.language == "python":
            return "http://127.0.0.1:%d/" % self.serve()
        process = self.start(self.env(YUMI_UI_NO_WINDOW=1), stdout=subprocess.PIPE)
        return process.stdout.readline().decode().strip()

    def test_18_window(self):
        def steps():
            play, chrome, page = self.page(self.interface())
            try:
                seen = []

                def shown(*texts):
                    for text in texts:
                        page.get_by_text(text, exact=True).first.wait_for(timeout=20000)
                    seen.append(texts)
                field = page.get_by_label("New item")
                shown("Shopping", "0 items")
                field.fill("Milk")
                page.get_by_role("button", name="Add").click()
                shown("Milk", "1 items")
                self.assertEqual(field.input_value(), "")
                field.fill("Bread <b>")
                field.press("Enter")
                shown("Milk", "Bread <b>", "2 items")
                page.get_by_role("button", name="Add").click()      # an empty field adds nothing
                time.sleep(0.5)
                shown("2 items")
                return seen
            finally:
                chrome.close()
                play.stop()
        self.both("18_window", steps)

    def test_19_game(self):
        def steps():
            texts = []
            if self.language == "python":
                process = self.start(self.env(SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy"), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
                threading.Thread(target=lambda: texts.extend(line.decode()[5:].strip() for line in iter(process.stdout.readline, b"") if line.startswith(b"TEXT ")), daemon=True).start()

                def key(name, state):
                    process.stdin.write(("%s %s\n" % (name, state)).encode())
                    process.stdin.flush()
                look, close = (lambda: None), (lambda: None)
            else:
                play, chrome, page = self.page(self.interface())

                def key(name, state):
                    getattr(page.keyboard, state)("Arrow" + name)

                def look():
                    found = re.search(r"Coins: \d+|You won!", page.inner_text("body"))
                    if found and (not texts or texts[-1] != found.group(0)):
                        texts.append(found.group(0))

                def close():
                    chrome.close()
                    play.stop()

            def wait(text):
                self.lines_until(lambda x: text in x, lambda: (look(), list(texts))[1], 30)
            try:
                wait("Coins: 0")
                key("Left", "down")
                time.sleep(0.3)
                key("Left", "up")
                self.assertEqual(texts[-1], "Coins: 0")
                key("Right", "down")
                wait("You won!")
                key("Right", "up")
                self.assertEqual(texts, ["Coins: 0", "Coins: 1", "Coins: 2", "You won!"])
                return texts
            finally:
                close()
        self.both("19_game", steps)

    # ---------------------------------------------------------------- time and network
    def test_20_scheduler(self):
        def steps():
            process = self.start(self.env(), stdout=subprocess.PIPE)
            lines = []
            threading.Thread(target=lambda: lines.extend(iter(process.stdout.readline, b"")), daemon=True).start()
            got = self.lines_until(lambda x: x.count(b"report\n") == 3, lambda: list(lines), 30)
            # three reports take 3.6 s: seven checks have run before the third one
            self.assertIn(got.count(b"check\n"), (6, 7, 8))
            self.assertEqual(got[:3], [b"check\n", b"check\n", b"report\n"])
            return [line.decode() for line in got[:6]]
        self.both("20_scheduler", steps)

    def test_21_parallel(self):
        now, most, lock = [0], [0], threading.Lock()

        def handler(path, headers):
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.4)
            with lock:
                now[0] -= 1
            return (404, "no") if path == "/3" else (200, "x" * int(path[1:]))
        site = Site(handler)
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)

        def steps():
            most[0] = 0
            urls = ["%s/%d" % (site.address, n) for n in range(1, 13)] + ["http://127.0.0.1:1/"]
            (self.dir / "urls.txt").write_text("\n".join(urls) + "\n")
            begin = time.time()
            out = self.run_it()
            wanted = ["%d %d %s" % (404 if n == 3 else 200, 2 if n == 3 else n, url) for n, url in enumerate(urls[:12], 1)]
            self.assertEqual(out.splitlines(), wanted + ["failed http://127.0.0.1:1/"])
            self.assertEqual(most[0], 5)
            self.assertLess(time.time() - begin, 12 * 0.4)
            return out
        self.both("21_parallel", steps)

    def test_22_retries(self):
        asked = {}

        def handler(path, headers):
            asked.setdefault(path, []).append(time.time())
            if path == "/missing":
                return 404, "no"
            if path == "/down" or len(asked[path]) < 3:
                return 503, "later"
            return 200, "here it is"
        site = Site(handler)
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)

        def steps():
            asked.clear()
            out = [self.run_it(site.address, "/third"), self.run_it(site.address, "/missing", code=1), self.run_it(site.address, "/down", code=1), self.run_it("http://127.0.0.1:1", "/", code=1)]
            self.assertEqual(out, ["here it is\n", "gave up: HTTP 404\n", "gave up: HTTP 503\n", "gave up: no connection\n"])
            tries = {path: len(times) for path, times in asked.items()}
            self.assertEqual(tries, {"/third": 3, "/missing": 1, "/down": 5})
            pauses = [b - a for a, b in zip(asked["/down"], asked["/down"][1:])]
            self.assertGreater(pauses[-1], pauses[0] * 2)
            return out, tries
        self.both("22_retries", steps)

    def test_23_ws_chat(self):
        from websockets.sync.client import connect

        def steps():
            port = self.serve()
            address = "ws://127.0.0.1:%d/chat/" % port
            with connect(address + "ann") as ann:
                seen = [ann.recv(20)]
                with connect(address + "bob") as bob:
                    seen += [ann.recv(20), bob.recv(20)]
                    bob.send("hi")
                    seen += [ann.recv(20), bob.recv(20)]
                    ann.send("привет")
                    seen += [ann.recv(20), bob.recv(20)]
                seen.append(ann.recv(20))
            self.assertEqual(seen, ["ann is here", "bob is here", "bob is here", "bob: hi", "bob: hi", "ann: привет", "ann: привет", "bob has left"])
            return seen
        self.both("23_ws_chat", steps)

    def test_24_config(self):
        def steps():
            def with_file(text, code=0, **env):
                (self.dir / "app.ini").write_text(text)
                return self.run_it(env=self.env(**env), code=code)
            out = [with_file("[app]\n"), with_file("# mine\n[app]\nhost = example.org\nport = 9000\ndebug = yes\n"), with_file("[app]\nport = 9000\n", APP_PORT="81", APP_DEBUG="true"),
                   with_file("[app]\nport = 70000\n", 1), with_file("[app]\nport = web\n", 1), with_file("[app]\ndebug = maybe\n", 1), with_file("[app]\nport = 1\n", 1, APP_PORT="0")]
            self.assertEqual(out, ["127.0.0.1:8000 debug off\n", "example.org:9000 debug on\n", "127.0.0.1:81 debug on\n", "wrong setting: port\n", "wrong setting: port\n", "wrong setting: debug\n",
                                   "wrong setting: port\n"])
            return out
        self.both("24_config", steps)

    # ---------------------------------------------------------------- models and tools
    def test_25_shop(self):
        def steps():
            out = self.run_it()
            self.assertEqual(out, "55.49\n107.32 5\nerror: only 2 of cup left\n")
            return out
        self.both("25_shop", steps)

    def test_26_units(self):
        def steps():
            out = [self.run_it(*words.split()) for words in ("10 km mi", "100 c f", "32 f c", "2.5 kg lb", "1 gal l")]
            self.assertEqual(out, ["6.214 mi\n", "212.0 f\n", "0.0 c\n", "5.512 lb\n", "3.785 l\n"])
            wrong = [self.run_it(*words.split(), code=1) for words in ("1 km kg", "1 km x", "1 c km")]
            self.assertEqual(wrong, ["error: km and kg do not fit together\n", "error: unknown unit x\n", "error: unknown unit c\n"])
            return out, wrong
        self.both("26_units", steps)

    def test_27_logs(self):
        def steps():
            rows = [("10.0.0.1", "/", 200, "0.010"), ("10.0.0.1", "/slow", 200, "1.500"), ("10.0.0.2", "/slow", 500, "0.500"), ("10.0.0.3", "/", 404, "0.020"), ("10.0.0.3", "/", 200, "0.030"),
                    ("10.0.0.4", "/x", 503, "0.900"), ("10.0.0.1", "/", 200, "0.040")]
            text = "".join('%s - - [23/Dec/2026:10:00:0%d +0000] "GET %s HTTP/1.1" %d 512 %s\n' % (a, i, p, s, t) for i, (a, p, s, t) in enumerate(rows))
            (self.dir / "access.log").write_text(text + "not a request\n")
            out = self.run_it()
            self.assertEqual(out, "requests: 7\nserver errors: 28.6%\n200: 4\n404: 1\n500: 1\n503: 1\n10.0.0.1 3\n10.0.0.3 2\n10.0.0.2 1\nslowest: /slow 1.0 s\n")
            return out
        self.both("27_logs", steps)

    def test_28_backup(self):
        def steps():
            data = self.dir / "my data"
            (data / "deep").mkdir(parents=True)
            contents = {"a.txt": b"hello " * 1000, "deep/б.bin": bytes(range(256)) * 20, "empty": b""}
            for name, value in contents.items():
                (data / name).write_bytes(value)
            for n in range(5):
                out = self.run_it(data)
                self.assertEqual(len(out.splitlines()), 1 if n < 3 else 2)
                self.assertRegex(out, r"^made my data-\d{8}-\d{6}\.zip\n(removed my data-\d{8}-\d{6}\.zip\n)?$")
                time.sleep(1.1)
            left = sorted((self.dir / "backups").iterdir())
            self.assertEqual(len(left), 3)
            with zipfile.ZipFile(left[-1]) as archive:
                self.assertIsNone(archive.testzip())
                packed = {i.filename: archive.read(i) for i in archive.infolist() if not i.is_dir()}
            self.assertEqual(packed, contents)
            self.assertLess(left[-1].stat().st_size, 5000)
            return packed
        self.both("28_backup", steps)

    def test_29_passwords(self):
        def steps():
            right, wrong = self.env(VAULT_PASSWORD="open sesame"), self.env(VAULT_PASSWORD="guess")
            self.run_it("set", "mail", "s3cret-ä", env=right)
            self.run_it("set", "bank", "1234", env=right)
            out = [self.run_it("get", "mail", env=right), self.run_it("list", env=right), self.run_it("get", "none", env=right, code=1), self.run_it("get", "mail", env=wrong, code=1)]
            self.assertEqual(out, ["s3cret-ä\n", "bank\nmail\n", "error: no entry none\n", "error: wrong password\n"])
            data = (self.dir / "vault.bin").read_bytes()
            for word in (b"mail", b"s3cret", b"1234", b"sesame"):
                self.assertNotIn(word, data)
            return out
        self.both("29_passwords", steps)

    def test_30_pages(self):
        def handler(path, headers):
            if headers["Authorization"] != "Bearer good":
                return 401, "{}"
            page = int(urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)["page"][0])
            return 200, json.dumps({"items": [{"name": "item %d" % n} for n in range(page * 3 - 2, page * 3 + 1) if n <= 7]})
        site = Site(handler)
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)

        def steps():
            out = self.run_it(site.address, "good")
            self.assertEqual(out, "".join("item %d\n" % n for n in range(1, 8)) + "7 items\n")
            self.assertIn("401", self.run_it(site.address, "bad", code=1))
            return out
        self.both("30_pages", steps)

    def test_31_tests(self):
        def steps():
            suffix = ".yus" if self.language == "yumiscript" else ".py"
            for name in ("slug", "test_slug"):
                shutil.copy(HERE / self.pair / (name + suffix), self.dir)
            codes = []
            for broken in (False, True):
                if broken:
                    module = self.dir / ("slug" + suffix)
                    text = module.read_text()
                    self.assertIn("longest", text)
                    module.write_text(text.replace('"-", ', '"_", '))
                if self.language == "yumiscript":
                    env = self.env(YUMI_YUMIC=SEED, YUMI_VM=build(ROOT / "selfhost/vm/yumiscript_vm.yus"))
                    command = [str(build(ROOT / "selfhost/cli/yumiscript.yus")), "test", "test_slug.yus"]
                else:
                    env, command = self.env(), [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
                done = subprocess.run(command, cwd=self.dir, env=env, capture_output=True, text=True, timeout=120)
                codes.append(done.returncode)
                self.assertRegex(done.stdout + done.stderr, "failed|FAIL|expected" if broken else r"1/1 passed|5 passed")
            self.assertEqual([bool(c) for c in codes], [False, True])
            return [bool(c) for c in codes]
        self.both("31_tests", steps)


if __name__ == "__main__":
    unittest.main()

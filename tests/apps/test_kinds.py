"""examples/kinds: one short program of every kind (a site, an API, a bot, a window, a command, a database, a game, a language model, data, background work, a phone, a browser),
each one built and used the way its user would use it.

Run:  cd tests/apps && python3 -m unittest -v test_kinds      (Linux x86-64; YUMIC=path chooses another compiler than bootstrap/yumic-seed)
The bot talks to a simulator of Telegram and the model is an imitator with a key that is not real: neither is the real service.  The phone package is unpacked and read, and its
page is used in Chromium with the size of a phone; no telephone is in this test.  Without Chromium (YUMI_TEST_CHROME) four tests are skips, and a skip is not a pass."""
import json, os, re, shutil, signal, socket, subprocess, sys, tempfile, time, unittest, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "tests/apps")]
import refsupport as R
KINDS = ROOT / "examples/kinds"
SEED = os.environ.get("YUMIC") or str(ROOT / "bootstrap/yumic-seed")
W = None
_built = {}


def setUpModule():
    global W
    W = Path(tempfile.mkdtemp(prefix="kinds_"))
    unittest.addModuleCleanup(shutil.rmtree, W, True)


def build(source):
    if source not in _built:
        out = W / ("bin_" + source.stem + str(len(_built)))
        done = subprocess.run([SEED, "build", source, "-o", out, "--profile=v3"], capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        _built[source] = out
    return _built[source]


# the column of the middle of all points of one colour on the canvas of the game
WHERE = """([r, g, b]) => { const c = document.querySelector("canvas"), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; let n = 0, x = 0;
for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - r) + Math.abs(d[i + 1] - g) + Math.abs(d[i + 2] - b) < 12) { n++; x += (i / 4) % c.width }
return n ? x / n / c.width * 420 : null }"""


class Kinds(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=W))

    def env(self, **more):
        return {"PATH": "/usr/bin:/bin", "HOME": str(self.dir), "YUMI_HELPER_DIR": os.environ.get("YUMI_HELPER_DIR", ""), **{k: str(v) for k, v in more.items()}}

    def go(self, name, *args, code=0, **env):
        done = subprocess.run([build(KINDS / (name + ".yus")), *args], capture_output=True, text=True, cwd=self.dir, env=self.env(**env), timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def start(self, source, **env):
        with open(self.dir / "log", "ab") as log:
            p = subprocess.Popen([build(source)], cwd=self.dir, env=self.env(**env), stdout=subprocess.PIPE, stderr=log, text=True,
                                 preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))          # a test in the background of a shell has it ignored
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        return p

    def serve(self, name):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.start(KINDS / (name + ".yus"), YUMI_PORT=port)

        def up():
            with socket.socket() as s:
                return s.connect_ex(("127.0.0.1", port)) == 0
        self.assertTrue(R.wait_until(up), (self.dir / "log").read_text())
        return R.Client("http://127.0.0.1:%d" % port)

    def page(self, address, width=900, height=700, mobile=False):
        if not (R.chrome_path() and R.sync_playwright):
            self.skipTest("no Chromium: set YUMI_TEST_CHROME")
        if not hasattr(self, "browser"):
            self.browser = R.Browser()
            self.addCleanup(self.browser.close)
        page = self.browser.page(width, height, mobile)
        page.goto(address)
        return page

    def window(self, name, **size):
        """the interface of a program with a window, without the window itself"""
        return self.page(self.start(KINDS / (name + ".yus"), YUMI_UI_NO_WINDOW=1).stdout.readline().strip(), **size)

    def sees(self, page, *texts):
        for text in texts:
            page.get_by_text(text, exact=True).first.wait_for()

    def test_every_kind_is_here_and_in_the_table(self):
        names = sorted(p.stem for p in KINDS.glob("*.yus"))
        self.assertEqual(names, sorted(m[5:] for m in dir(self) if m.startswith("test_") and " " not in m and (KINDS / (m[5:] + ".yus")).exists()))
        self.assertEqual(len(names), 12)
        table = re.findall(r"^\| \[`(\w+)\.yus`\]\(\1\.yus\)", (KINDS / "README.md").read_text(), re.M)
        self.assertEqual(sorted(table), sorted(names * 2), "the English and the Russian table")

    def test_no_old_way(self):
        """`yumiscript fix` has nothing to change in any example (examples/native and examples/independent_runtime are inputs of the compiler's tests, not examples to learn from)"""
        tool, editor = build(ROOT / "selfhost/cli/yumiscript.yus"), build(ROOT / "selfhost/cli/edit.yus")
        paths = [p for p in (ROOT / "examples").rglob("*.yus") if p.relative_to(ROOT / "examples").parts[0] not in ("native", "independent_runtime")]
        self.assertGreater(len(paths), 100)
        copies = self.dir / "examples"
        shutil.copytree(ROOT / "examples", copies)
        for path in paths:
            copy = copies / path.relative_to(ROOT / "examples")
            done = subprocess.run([tool, "fix", "--write", copy], capture_output=True, text=True, env=self.env(YUMI_YUMIC=SEED, YUMI_EDIT=editor), cwd=self.dir)
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertEqual((done.returncode, copy.read_text()), (0, path.read_text()), done.stdout + done.stderr)

    def test_site(self):
        c = self.serve("site")
        menu = c.get("/")
        self.assertEqual(re.findall(r'href="(/dishes/\w+)"', menu.text), ["/dishes/soup", "/dishes/pasta", "/dishes/cake"])
        self.assertIn("Tomato soup, 6 euro", menu.text)
        self.assertIn("<form", c.get("/dishes/soup").text)
        thanks = c.post("/dishes/soup", form={"guest": "Ann <b>"})
        self.assertIn("Tomato soup for Ann &lt;b&gt;. Orders before yours: 0", thanks.text)
        self.assertIn("Orders before yours: 1", c.post("/dishes/cake", form={"guest": "Bob"}).text)
        self.assertEqual((c.get("/dishes/tea").status, c.post("/dishes/tea", form={"guest": "Bob"}).status), (404, 404))

    def test_api(self):
        c = self.serve("api")
        self.assertEqual(c.get("/tasks").json(), [])
        milk, call = {"id": 1, "title": "Milk", "important": False, "done": False}, {"id": 2, "title": "Call", "important": True, "done": False}
        first = c.post("/tasks", json_body={"title": "Milk"})
        self.assertEqual((first.status, first.json()), (201, milk))
        self.assertEqual(c.post("/tasks", json_body={"title": "Call", "important": True}).json(), call)
        self.assertEqual(c.get("/tasks?important=true").json(), [call])
        self.assertEqual(c.post("/tasks/1/done").json(), {**milk, "done": True})
        self.assertEqual(c.post("/tasks", json_body={"important": True}).status, 422)
        self.assertEqual(c.request("DELETE", "/tasks/2").status, 204)
        self.assertEqual((c.get("/tasks").json(), c.post("/tasks/2/done").status), ([{**milk, "done": True}], 404))
        self.assertIn("/tasks/{id}/done", c.get("/openapi.json").json()["paths"])

    def test_bot(self):
        """a simulator of Telegram on this machine, not Telegram"""
        from yumiscript_core import telegram_sim as sim
        texts = [(5, "/start"), (5, "milk"), (6, "/list"), (5, "bread"), (5, "/list"), (5, "/clear"), (5, "/list")]
        updates = [{"update_id": n, "message": {"message_id": n, "date": 1797984000, "chat": {"id": who, "type": "private"}, "from": {"id": who, "is_bot": False, "first_name": "Ann"}, "text": text}}
                   for n, (who, text) in enumerate(texts, 1)]
        with sim.simulator(updates) as (url, server):
            self.start(KINDS / "bot.yus", TELEGRAM_BOT_TOKEN="123456:SIMULATOR_TOKEN_NOT_REAL", TELEGRAM_API_URL=url)
            R.wait_until(lambda: len(sim.sent(server)) >= 7, 20)
            sent = [(m["chat_id"], m["text"]) for m in sim.sent(server)]
        self.assertEqual([t for who, t in sent if int(who) == 5], ["Write what to buy. /list shows the list, /clear empties it.", "Added. Things to buy: 1", "Added. Things to buy: 2",
                                                                     "- milk\n- bread", "Done.", "The list is empty."], (self.dir / "log").read_text())
        self.assertEqual([t for who, t in sent if int(who) == 6], ["The list is empty."])

    def test_window(self):
        page = self.window("window")
        self.sees(page, "Spendings", "Together: 0")
        page.get_by_label("What").fill("Bread")
        page.get_by_label("Price").fill("three")
        page.get_by_role("button", name="Add").click()
        self.sees(page, "The price is a whole number", "Together: 0")
        page.get_by_label("Price").fill("3")
        page.get_by_label("Price").press("Enter")
        self.sees(page, "Bread: 3", "Together: 3")
        self.assertEqual(page.get_by_label("What").input_value(), "")
        self.sees(self.window("window"), "Bread: 3", "Together: 3")      # the next start

    def test_command(self):
        (self.dir / "f/deep").mkdir(parents=True)
        for name, size in {"a.txt": 10, "deep/b.txt": 300, "c.md": 20}.items():
            (self.dir / "f" / name).write_bytes(b"x" * size)
        self.assertEqual(self.go("command", "f", "--top=2"), "300  f/deep/b.txt\n20  f/c.md\n3 files, 330 bytes\n")
        self.assertEqual(self.go("command", "f", "--ending=.txt"), "300  f/deep/b.txt\n10  f/a.txt\n2 files, 310 bytes\n")
        self.go("command", "none", code=2)
        self.go("command", code=2)

    def test_base(self):
        taken = "There is no such book, or it is taken\n"
        self.assertEqual([self.go("base", *words) for words in (["add", "Dune"], ["add", "Emma"], ["add", "Emma"], ["lend", "Dune", "Ann"], ["lend", "Dune", "Bob"], ["list"], ["back", "Dune"], ["back", "Ulysses"], [])],
                         ["", "", taken, "", taken, "Dune: Ann\nEmma: on the shelf\n", "", taken, "Dune: on the shelf\nEmma: on the shelf\n"])

    def test_game(self):
        page = self.window("game")
        self.sees(page, "Stars: 0", "Lives: 3")
        page.locator("canvas").click()
        held, end = None, time.time() + 60
        while page.get_by_text("Stars: 0", exact=True).count() and time.time() < end:      # a player: the basket goes where the star falls
            star, basket = page.evaluate(WHERE, [0xfb, 0xbf, 0x24]), page.evaluate(WHERE, [0x38, 0xbd, 0xf8])
            if star is None or basket is None:
                continue
            want = None if abs(star - basket) < 15 else "ArrowRight" if star > basket else "ArrowLeft"
            if want != held:
                if held:
                    page.keyboard.up(held)
                if want:
                    page.keyboard.down(want)
                held = want
        self.assertEqual(page.get_by_text("Stars: 0", exact=True).count(), 0, "no star was caught in a minute")
        if held:
            page.keyboard.up(held)
        page.get_by_role("button", name="Play again").wait_for(timeout=60000)               # nobody plays: three stars fall down
        page.get_by_role("button", name="Play again").click()
        self.sees(page, "Stars: 0")

    def test_ai(self):
        """an imitator of the service on this machine with a key that is not real: it shows that the program asks and reads rightly, not what a model answers"""
        other = self.start(ROOT / "examples/ai_imitators/openai.yus", IMITATOR_PORT=0)
        address = other.stdout.readline().strip()
        (self.dir / "letters.txt").write_text("My parcel is lost, help today!\nThank you for the tea\n")
        out = self.go("ai", OPENAI_BASE_URL=address + "/v1", OPENAI_API_KEY="fake-key-0123456789")
        self.assertEqual(len(out.splitlines()), 2, out)

    def test_data(self):
        (self.dir / "weather.csv").write_text("city,day,degrees\nRome,1,20\nOslo,1,3.5\nRome,2,23\nOslo,2,-1\n")
        self.assertEqual(self.go("data"), "Oslo: from -1.0 to 3.5, on average 1.2\nRome: from 20.0 to 23.0, on average 21.5\n")
        texts = {"".join(t.itertext()).strip() for t in ET.parse(self.dir / "weather.svg").iter("{http://www.w3.org/2000/svg}text")}
        self.assertLessEqual({"Average temperature", "Oslo", "Rome", "21.5"}, texts)

    def test_background(self):
        (self.dir / "in").mkdir()
        for n in range(5):
            (self.dir / "in" / ("%d.txt" % n)).write_text("word " * n)
        p = self.start(KINDS / "background.yus")
        done = self.dir / "done"
        self.assertTrue(R.wait_until(lambda: done.is_dir() and len(list(done.iterdir())) == 5), (self.dir / "log").read_text())
        (self.dir / "in/late.txt").write_text("one two")
        self.assertTrue(R.wait_until(lambda: (done / "late.txt").exists()))
        self.assertEqual(sorted(p.stdout.readline() for _ in range(6)), ["%d.txt: %d words\n" % (n, n) for n in range(5)] + ["late.txt: 2 words\n"])
        p.send_signal(signal.SIGINT)
        p.wait(15)

    def package(self, name, target, out):
        """built from a copy: the tool writes the key that signs a phone package beside the program"""
        tool = build(ROOT / "selfhost/cli/yumiscript.yus")
        shutil.copy(KINDS / (name + ".yus"), self.dir)
        done = subprocess.run([tool, "build", name + ".yus", "--" + target, "-o", self.dir / out], capture_output=True, text=True, env=self.env(YUMI_YUMIC=SEED), cwd=self.dir, timeout=200)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return self.dir / out

    def test_phone(self):
        """the package is made and its interface is used in Chromium with the size of a phone; not on a telephone"""
        with zipfile.ZipFile(self.package("phone", "android", "water.apk")) as apk:
            self.assertLessEqual({"AndroidManifest.xml", "classes.dex"}, set(apk.namelist()))
            self.assertIsNone(apk.testzip())
        page = self.window("phone", width=390, height=844, mobile=True)
        self.sees(page, "0 of 8 glasses")
        self.assertTrue(page.get_by_role("button", name="One less").is_disabled())
        for n in range(1, 9):
            page.get_by_role("button", name="I drank a glass").tap()
            self.sees(page, "%d of 8 glasses" % n)
        self.sees(page, "That was the last glass for today!")
        page.get_by_role("button", name="One less").tap()
        self.sees(page, "7 of 8 glasses")
        R.assert_no_horizontal_scroll(self, page)
        self.sees(self.window("phone", width=390, height=844, mobile=True), "7 of 8 glasses")

    def test_browser(self):
        page = self.page(self.package("browser", "web", "tip.html").as_uri())
        self.sees(page, "The bill", "With 10 % for the waiter", "Everybody pays 27.5")
        page.get_by_role("button", name="15 %").click()
        self.sees(page, "Everybody pays 28.75")
        page.get_by_label("People").fill("0")
        self.sees(page, "Write two numbers")
        page.get_by_label("People").fill("3")
        page.get_by_label("Sum").fill("100")
        self.sees(page, "Everybody pays 38.33")
        self.assertEqual(page.problems, [])


if __name__ == "__main__":
    unittest.main()

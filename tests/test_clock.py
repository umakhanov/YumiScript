"""Time zones by name (std.datetime: moment, now, today, local) and jobs by the clock (tasks.at, selfhost/std/_when.yus), 1.1: the native program and the reference say the same as Python's zoneinfo.

Run:  cd tests && python3 -m unittest -v test_clock"""
import datetime as dt
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")
sys.path.insert(0, str(ROOT))
from yumiscript_core import concurrency  # noqa: E402

ZONES = ["Europe/Moscow", "Asia/Almaty", "Europe/London", "America/New_York", "Australia/Lord_Howe", "America/Nuuk", "Africa/Casablanca", "Asia/Kathmandu", "UTC", "Pacific/Apia", "America/Santiago"]
MOMENTS = ["2026-03-29 02:30", "2026-03-29 01:59", "2026-10-25 01:30:07", "2026-03-08T02:30", "2026-11-01 01:30", "2026-10-04 02:10", "2026-04-05 01:45", "2024-02-29", "2027-07-01 00:00", "1995-06-01 12:00", "2026-09-06 00:15", "2011-12-30 10:00"]
WRONG = ["2026-13-01 10:00", "2026-01-01 25:00", "tomorrow", "2026-01-01 9:00", "2026-01-01 10.00"]
NAMES = ["Moscow", "europe/moscow", "New York", "../../etc/passwd", "/etc/passwd", "", "Europe", "Mars/Base"]
PLANS = [["09:00", None], [["18:30", "09:00"], ["Monday", "Friday"]], ["00:00", [1, -1]], ["02:30", None], ["*/15 9-18 * * 1-5", None], ["0 0 1 * mon", None], ["5,35 */6 * jan,jul *", None], ["0 12 29 2 *", None], ["30 2 * * 7", None], ["* * * * *", None],
         ["10-50/20 3 */10 * *", None]]
FAULTS = [["9", None], ["25:00", None], ["60 * * * *", None], ["* * * * *", [1]], ["09:00", ["monday"]], ["09:00", []], ["5-1 * * * *", None], ["*/0 * * * *", None], [[], None], [[5], None], ["0 0 30 2 *", None], ["1-2-3 * * * *", None]]


def run(source, folder, env=None, **more):
    name = folder / "p.yus"
    name.write_text(source)
    made = subprocess.run([str(SEED), "build", str(name), "-o", str(folder / "p"), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    assert made.returncode == 0, made.stdout + made.stderr
    return subprocess.run([str(folder / "p")], capture_output=True, text=True, cwd=folder, env={**os.environ, **(env or {})}, timeout=120, **more)


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="yumiscript-clock-")
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def test_zones_are_those_of_python(self):
        seconds = [0, 1780000000, 1743296400, 1743296399, -1000000000, 1761440400, 4102444800]
        source = "fn t(f) { try { print(f()) } catch e { print(\"!\", e.message) } }\n"
        source += "for z in %s {\n    for m in %s { t(fn() => datetime.moment(m, z)) }\n    for s in %s { t(fn() => datetime.local(s, z)) }\n}\n" % (json.dumps(ZONES), json.dumps(MOMENTS), json.dumps(seconds))
        source += "for m in %s { t(fn() => datetime.moment(m, \"UTC\")) }\nfor z in %s { t(fn() => datetime.now(z)) }\nprint(datetime.today(\"Asia/Tokyo\") == datetime.now(\"Asia/Tokyo\")[0:10])\n" % (json.dumps(WRONG), json.dumps(NAMES))
        native = run(source, self.dir)
        self.assertEqual(native.returncode, 0, native.stderr)
        reference = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(self.dir / "p.yus")], capture_output=True, text=True, cwd=self.dir, timeout=120)
        self.assertEqual(native.stdout, reference.stdout, reference.stderr)
        want = []
        for z in ZONES:
            for m in MOMENTS:
                at = dt.datetime.fromisoformat(m).replace(tzinfo=ZoneInfo(z))
                want.append(dt.datetime.fromtimestamp(at.timestamp(), ZoneInfo(z)).isoformat())
            want += [dt.datetime.fromtimestamp(s, ZoneInfo(z)).isoformat() for s in seconds]
        self.assertEqual(native.stdout.splitlines()[:len(want)], want)
        self.assertIn("there is no time zone 'Moscow'; did you mean \"Europe/Moscow\"?", native.stdout)
        self.assertNotIn("not a time zone file", native.stdout)

    def test_the_own_table_says_what_the_system_says_today(self):
        """a system without files of zones takes the rules of _zones.yus"""
        rows = re.findall(r'\["([^"]+)", "([^"]+)"\]', (ROOT / "selfhost" / "std" / "_zones.yus").read_text())
        self.assertGreater(sum(len(names.split()) for _, names in rows), 400)
        moments = [int(time.time()) + n * 86400 * 13 for n in range(28)]
        source = "for s in %s { print(datetime.local(s)) }\n" % json.dumps(moments)
        run(source, self.dir)
        wrong = []
        for rule, names in rows:
            out = subprocess.run([str(self.dir / "p")], capture_output=True, text=True, env={**os.environ, "TZ": rule}).stdout.splitlines()
            for name in names.split()[:3]:
                try:
                    zone = ZoneInfo(name)
                except Exception:
                    continue
                if out != [dt.datetime.fromtimestamp(s, zone).isoformat() for s in moments]:
                    wrong.append((rule, name))
        if time.time() < 1826000000:
            wrong = [one for one in wrong if one[1] != "America/Havana"]        # no winter time there in 2026/27: said in the head of the table
        self.assertEqual(wrong, [], "a country has changed its time: make the table again (see its head)")

    def test_when_a_job_comes(self):
        random.seed(11)
        cases = [[plan, zone, random.randrange(1700000000, 1900000000)] for plan in PLANS for zone in ("Europe/Moscow", "Europe/Berlin", "America/New_York", "Australia/Lord_Howe") for _ in range(3)]
        cases += [[["30 2 * * *", None], "Europe/Berlin", s] for s in (1774659600, 1774746000, 1792890000, 1792893600)]
        source = 'import "%s" as when\n' % os.path.relpath(ROOT / "selfhost" / "std" / "_when.yus", self.dir.resolve())
        source += "for c in json.parse(files.read_text(\"cases.json\")) {\n    var at = c[2]\n    var out = []\n    for i in range(4) {\n        at = when.next(when.plan(c[0][0], c[0][1], c[1]), at)\n        out.add(at)\n    }\n    print(json.encode(out))\n}\n"
        source += "for f in json.parse(files.read_text(\"faults.json\")) { try { print(when.next(when.plan(f[0], f[1], \"UTC\"), 1780000000)) } catch e { print(\"!\", e.message) } }\n"
        (self.dir / "cases.json").write_text(json.dumps(cases))
        (self.dir / "faults.json").write_text(json.dumps(FAULTS))
        got = run(source, self.dir)
        self.assertEqual(got.returncode, 0, got.stderr)
        want = []
        for plan, zone, at in cases:
            out = []
            for _ in range(4):
                at = concurrency._next(concurrency._plan(plan[0], plan[1], zone), at)
                out.append(at)
            want.append(out)
        lines = got.stdout.splitlines()
        self.assertEqual([json.loads(x) for x in lines[:len(cases)]], want)
        faults = []
        for times, days in FAULTS:
            with self.assertRaises(ValueError) as told:
                concurrency._next(concurrency._plan(times, days, "UTC"), 1780000000)
            faults.append("! " + str(told.exception))
        self.assertEqual(lines[len(cases):], faults)
        # not only equal to each other: a hand-made truth
        berlin = ZoneInfo("Europe/Berlin")
        first = concurrency._next(concurrency._plan(["18:30", "09:00"], ["Monday"], "Europe/Berlin"), dt.datetime(2026, 12, 30, 12, tzinfo=berlin).timestamp())
        self.assertEqual(dt.datetime.fromtimestamp(first, berlin).isoformat(), "2027-01-04T09:00:00+01:00")

    def test_a_missed_run_comes_once(self):
        source = """
let job = tasks.at(cli.args()[0], fn() => print("ran"), "UTC", memory = "jobs.json", name = "news")
try { tasks.at("09:00", fn() => 1, memory = "jobs.json", name = "news") } catch e { print(e.message) }
time.sleep(0.5)
print("end", tasks.stop(job))
"""
        far = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5)).strftime("%H:%M")
        run(source, self.dir)
        start = lambda **env: subprocess.run([str(self.dir / "p"), far], capture_output=True, text=True, cwd=self.dir, env={**os.environ, **env}, timeout=30)      # noqa: E731
        (self.dir / "jobs.json").unlink(missing_ok=True)
        first = start()
        self.assertEqual(first.stdout.splitlines()[1:], ["end true"], first.stdout + first.stderr)       # the first start of all missed nothing
        self.assertIn("two jobs with the name", first.stdout)
        kept = json.loads((self.dir / "jobs.json").read_text())
        (self.dir / "jobs.json").write_text(json.dumps({**kept, "news": kept["news"] - 3 * 86400}))      # three days off
        self.assertNotIn("ran", start(YUMI_WORKER_INDEX="1").stdout)                                      # the second of several processes leaves it to the first
        self.assertEqual(start().stdout.count("ran"), 1)
        self.assertEqual(start().stdout.count("ran"), 0)
        (self.dir / "jobs.json").write_text("[1]")
        self.assertIn("is not a file of this function", start().stderr)

    def test_a_job_runs_at_its_minute(self):
        """waits for the next full minute: up to 65 seconds"""
        got = run('let job = tasks.at("* * * * *", fn() { print(datetime.now("UTC")[17:19]) }, "UTC")\nlet until = time.monotonic() + 65\nwhile time.monotonic() < until { time.sleep(0.2) }\n', self.dir)
        self.assertIn(got.stdout.splitlines()[0], ("00", "01"), got.stdout + got.stderr)


if __name__ == "__main__":
    unittest.main()

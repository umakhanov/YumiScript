"""Stage G.4: std.datetime (selfhost/std/datetime.yus, compiled with the program) in profile v3, differential against the reference (Python datetime).

utc(seconds) and timestamp(text), on fixed cases (boundaries of the year range, rounding of microseconds, every ISO form of Python 3.13, every error text) and on
random texts built from ISO fragments.  Compared: stdout, exit status, first stderr line.  Not compared: nan / inf arguments (no literal in the language).

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_datetime
"""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest

from test_native_closures import ClosureCase
from test_native_config import mn

PRELUDE = '''import std.datetime as datetime
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
'''

SECONDS = ["0", "1700000000", "1700000000.5", "1700000000.1234565", "-1.5", "true", "false", '"x"', "null", "[1]", "{}", "253402300800", "253402300799", "-62135596800",
           "-62135596801", "10 ** 12", "10 ** 14", "6 * 10 ** 16", "7 * 10 ** 16", "10 ** 19", "2 ** 63", "2 ** 63 - 1", "-(2 ** 63)", "-(2 ** 63) - 1", "1000000000000000000.0",
           "0.0000005", "0.0000015", "0.0000025", "0.9999995", "-0.0000005", "-0.0000015", "-0.9999995", "1.5", "86399.999999", "951782400", "1709251200", "4102444800.25",
           "-1", "-86400", "-2208988800", "9223372036854775807.0", "-9223372036854775808.0", "0.1", "1234567890.987654321"]

PIECES_DATE = ["2024-01-01", "2024-02-29", "2023-02-29", "2024-13-01", "2024-00-10", "2024-01-32", "20240101", "2024-W01-1", "2024-W01", "2024W011", "2024W01", "2020-W53-7",
               "2021-W53-1", "2024-W00-1", "2024-W54-1", "2024-W01-8", "0000-01-01", "0001-01-01", "9999-12-31", "2024-1-1", "24-01-01", "2024/01/01", "2024-01", "2024-0101",
               "202401-01", "2024-W011", "2024W01-1", "1900-02-29", "2000-02-29", "٢024-01-01", "2024-01-0١"]
PIECES_TIME = ["", "T", "T00", "T00:00", "T00:00:00", "T12:34:56", "T12:34:56.789", "T12:34:56.789123", "T12:34:56.7891234567", "T12:34:56,5", "T123456", "T1234", "T12:3456",
               "T1234:56", "T24:00:00", "T23:60:00", "T23:59:60", "T1", "T12:34:", "T12:34:56.", "T12:34:56.x", " 12:34:56", "t12:34:56", "T12:34:56Z", "T12:34:56+00:00",
               "T12:34:56-05:00", "T12:34:56+0530", "T12:34:56+05", "T12:34:56+5", "T12:34:56+05:30:15", "T12:34:56+05:30:15.5", "T12:34:56+24:00", "T12:34:56-24:00",
               "T12:34:56+23:59:59.999999", "T12:34:56+25:30", "T12:34:56+05:3", "T12:34:56+0", "T12:34:56+", "T12:34:56-00:00", "T12:34:56+00:00:00.000000", "T12:34:56ZZ", "T12:34:56+05:30Z",
               "T12:34:56é", "T١٢", "T12.5", "T12:34.5", "T12:34:56+05:30.5", "T12:34:56+05:60"]


class DatetimeTests(ClosureCase):
    def test_utc(self):
        body = PRELUDE + "".join("t(fn() => datetime.utc(%s))\n" % v for v in SECONDS)
        self.same(body, "dt_utc", stress=(None,))

    def test_timestamp_fixed(self):
        body = PRELUDE
        for d in PIECES_DATE[:12]:
            for tm in PIECES_TIME:
                body += "t(fn() => datetime.timestamp(%s))\n" % mn(d + tm)
        for v in ("5", "null", "[]", "true", "1.5"):
            body += "t(fn() => datetime.timestamp(%s))\n" % v
        body += "".join("t(fn() => datetime.timestamp(%s))\n" % mn(d + "T00:00:00Z") for d in PIECES_DATE)
        self.same(body, "dt_ts_fixed", stress=(None,))

    def test_timestamp_random(self):
        rng = random.Random(20261207)
        body = PRELUDE
        for _ in range(400):
            text = rng.choice(PIECES_DATE) + rng.choice(PIECES_TIME)
            if rng.random() < 0.15:
                text = text.replace("T", rng.choice([" ", "x", "-", "5", "_"]), 1)
            if rng.random() < 0.1:
                text = text[:rng.randint(0, len(text))]
            body += "t(fn() => datetime.timestamp(%s))\n" % mn(text)
        for _ in range(200):
            y = rng.choice([1, 100, 1969, 1970, 2000, 2038, 9999, rng.randint(1, 9999)])
            text = "%04d-%02d-%02dT%02d:%02d:%02d" % (y, rng.randint(1, 12), rng.randint(1, 31), rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59))
            if rng.random() < 0.4:
                text += ".%d" % rng.randint(0, 10 ** rng.randint(1, 9))
            text += rng.choice(["Z", "+00:00", "-03:30", "+05:45", "+14:00", "-12:00", "+0100", "-01"])
            body += "t(fn() => datetime.timestamp(%s))\n" % mn(text)
        self.same(body, "dt_ts_random", stress=(None,))


DAYS = ["2026-12-23", "2024-02-29", "2023-02-28", "0001-01-01", "9999-12-31", "1970-01-01", "1969-12-31", "2000-03-01", "2026-12-23T14:05:09+08:00", "2026-12-23T14:05:09Z", "2026-12-23T14:05:09.75-03:30",
        "2023-02-29", "2026-13-01", "2026-1-1", "20261223", "", "2026-12-23 ", "2026-12-23T14:05:09", "٢026-12-23", "0000-01-01", "2026-12-23T25:00:00Z"]
ZONES = ["UTC0", "", "Europe/Berlin", "America/New_York", "Asia/Makassar", "Australia/Lord_Howe", "America/Sao_Paulo", "Asia/Kathmandu", "Africa/Casablanca", "Europe/Dublin", "Pacific/Apia", ":Asia/Tokyo",
         "CET-1CEST,M3.5.0,M10.5.0/3", "EST5EDT,M3.2.0,M11.1.0", "<+08>-8", "<-0330>3:30<-0230>,M3.2.0,M11.1.0", "NZST-12NZDT,M9.5.0,M4.1.0/3", "AAA-3BBB-5:30:15,J60/0,J300/26", "AAA0BBB,59/1,299/-1"]


class DayTests(ClosureCase):
    """days, moments and local time (1.0): against the reference, whose local time is the C library's"""

    def test_days(self):
        body = PRELUDE
        for d in map(mn, DAYS):
            body += "".join("t(fn() => %s)\n" % call for call in (
                "datetime.date(%s)" % d, "datetime.weekday(%s)" % d, "datetime.parts(%s)" % d, "datetime.days(\"2024-02-29\", %s)" % d, "datetime.add(%s, 1)" % d,
                "datetime.format(%s, \"YYYY-MM-DD HH:mm:ss dddd D MMMM YY, ddd MMM M H [Day] é\")" % d, "datetime.local(%s) != \"\"" % d))
        for start in ("2024-01-31", "2024-02-29", "2023-12-31", "0001-01-15", "9999-12-01"):
            for more in ("30", "-1", "0, 1", "0, -2", "0, 0, 1", "0, 0, -4", "0, 13, -1", "365 * 100", "10 ** 7", "-(10 ** 7)", "0, 200000", "1.5", "null", "true"):
                body += "t(fn() => datetime.add(\"%s\", %s))\n" % (start, more)
        for wrong in ("5", "null", "[]", "1.5"):
            body += "t(fn() => datetime.weekday(%s))\nt(fn() => datetime.days(%s, \"2024-01-01\"))\n" % (wrong, wrong)
        body += 't(fn() => datetime.format("2024-01-01", "a [b"))\nt(fn() => datetime.format("2024-01-01", 5))\nt(fn() => datetime.local(null))\nt(fn() => datetime.local(true))\n'
        body += 'print(datetime.today() == datetime.date(datetime.now()), datetime.days(datetime.today(), datetime.date(datetime.timestamp(datetime.now()))))\n'
        self.same(body, "dt_days", stress=(None,))

    def test_named_arguments(self):
        # functions of the reference's library take no names; native programs do
        body = 'import std.datetime as datetime\nprint(datetime.add("2024-01-31", months = 1), datetime.add("2024-02-29", years = 1), datetime.add("2024-01-31", days = 1, months = 1))\n'
        self.assertEqual(self.run_with_stress(self.build_v3(self.snippet(body, "dt_named"), "dt_named"), 3).stdout, "2024-02-29 2025-02-28 2024-03-01\n")

    def test_every_day_of_forty_years(self):
        import datetime as dt
        body = 'import std.datetime as datetime\nvar day = "1995-01-01"\nvar out = ""\nfor i in range(14610) {\n    if datetime.days("1995-01-01", day) != i { print("WRONG", day) }\n    print(day, datetime.weekday(day))\n    day = datetime.add(day, 1)\n}\n'
        done = self.run_with_stress(self.build_v3(self.snippet(body, "dt_all"), "dt_all"), None)
        start = dt.date(1995, 1, 1)
        self.assertEqual(done.stdout.splitlines(), ["%s %s" % (d, d.strftime("%A")) for d in (start + dt.timedelta(i) for i in range(14610))])

    def test_local_time_of_many_zones(self):
        rng = random.Random(9636)
        moments = [0, -1, 1e9 + 0.5, 1774746000 - 1, 1774746000, 2 ** 31, 4102444800, -2 ** 31, -3000000000, 9999999999] + [rng.randrange(-4 * 10 ** 9, 10 ** 10) for _ in range(150)]
        # and around the changes of summer time of a year that the tables hold and of one that only the rule holds
        for year in (1767225600, 3786912000):
            moments += [year + day * 86400 + hour * 3600 for day in range(0, 366, 1) for hour in (0, 9)]
        source = self.snippet('import std.datetime as datetime\nfor s in %s { print(datetime.local(s)) }\n' % moments, "dt_zones")
        binary = self.build_v3(source, "dt_zones")
        for zone in ZONES:
            with self.subTest(zone=zone):
                name = zone.lstrip(":")
                if "/" in name and "," not in name and not os.path.exists("/usr/share/zoneinfo/" + name):
                    self.skipTest("no time zone data: NOT MEASURED")
                native = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, env={"TZ": zone})
                program = "import datetime, math, json, sys\nfor s in json.loads(sys.argv[1]): print(datetime.datetime.fromtimestamp(math.floor(s), datetime.timezone.utc).astimezone().isoformat())"
                # the C library does not apply a rule from TZ before 1971; the program applies it to all years
                chosen = [m for m in moments if m > 31536000 or "," not in zone]
                native.stdout = "\n".join(line for m, line in zip(moments, native.stdout.splitlines()) if m in chosen)
                reference = subprocess.run([sys.executable, "-c", program, json.dumps(chosen)], capture_output=True, text=True, timeout=60, env={"TZ": zone})
                self.assertEqual(native.stdout.splitlines(), reference.stdout.splitlines(), native.stderr[:300])

    def test_wrong_zones(self):
        binary = self.build_v3(self.snippet('import std.datetime as datetime\ntry { print(datetime.now()) } catch e { print("ERR", e) }\n', "dt_wrong"), "dt_wrong")
        with tempfile.NamedTemporaryFile(suffix=".tz") as broken:
            broken.write(b"TZif2" + bytes(60))
            broken.flush()
            for zone, words in (("Nowhere/City", "unknown time zone in TZ: Nowhere/City"), ("../../etc/passwd", "unknown time zone"), ("/no/such", "is not a time zone file"), (broken.name, "is not a time zone file"),
                                ("AAA", "unknown time zone"), ("AAA1BBB,M13.1.0,M1.1.0", "unknown time zone")):
                done = subprocess.run([str(binary)], capture_output=True, text=True, timeout=60, env={"TZ": zone})
                self.assertIn(words, done.stdout, zone)


if __name__ == "__main__":
    unittest.main()

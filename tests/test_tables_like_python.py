"""std.csv, files.lines, std.decimal and the searches of texts beside Python on random data: quotes, line ends inside of fields, "\\r\\n", "\\r", the mark of Excel, empty fields and rows, letters
of several alphabets, lines longer than a piece of the file.  The parts of the runtime that read many bytes at once are asked near every boundary of eight.

YUMI_TABLES says how many tables (default 20 000).  Run:  cd tests && python3 -m unittest -v test_tables_like_python"""
import csv
import decimal
import io
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = os.environ.get("YUMIC") or str(ROOT / "bootstrap/yumic-seed")
COUNT = int(os.environ.get("YUMI_TABLES", "20000"))
DRIVER = '''fn told(f) { try { return f() } catch e { return "error: " + e.message } }
fn lines(name) {
    var found = []
    for line in files.lines(name) { found.add(line) }
    return found
}
fn as_map(xs) {
    var out = {}
    for x in xs { out[x[1]] = x[0] }
    return out
}
let asked = json.load("asked.json")
json.save("said.json", {
    "csv": asked["csv"].map(fn(t) => told(fn() => csv.parse(t))), "records": asked["csv"].map(fn(t) => told(fn() => csv.records(t))), "encode": asked["rows"].map(fn(t) => csv.encode(t)),
    "decimal": asked["decimal"].map(fn(t) => told(fn() => [str(decimal.parse(t)), decimal.to_minor(decimal.parse(t), 3)])),
    "find": asked["find"].map(fn(one) => [one[0].find(one[1]), one[1] in one[0], one[0].split(one[1]), one[0].replace(one[1], "<>"), one[0].lower(), one[0].upper(), one[0] < one[1]]),
    "sort": asked["sort"].map(fn(xs) => [xs.sort(key = fn(x) => x[0]), xs.sort(key = fn(x) => x[0], reverse = true), xs.map(fn(x) => x[0]).sort(reverse = true), as_map(xs).sort().keys(), as_map(xs).top(3).keys()]),
    "lines": asked["lines"].map(lines)
})
'''


def parsed(text):
    try:
        return list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as problem:
        return "error: std.csv.parse: " + str(problem)


class Tables(unittest.TestCase):
    maxDiff = 3000

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="tables_"))
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        r = random.Random(20261225)
        signs = ['a', 'b', '1', ' ', ',', '"', '\n', '\r\n', '\r', 'é', 'Ж', '€', '𝄞', '\t', "'", ';', '""', '\ufeff']

        def field():
            return "".join(r.choice(signs) for _ in range(r.choice([0, 0, 1, 1, 2, 3, 7, 8, 9, 17])))

        def table():
            wide = r.randint(1, 4)
            rows = [[field() for _ in range(wide)] for _ in range(r.randint(0, 5))]
            out = io.StringIO()
            csv.writer(out, lineterminator=r.choice(["\n", "\r\n", "\r"]), quoting=r.choice([csv.QUOTE_MINIMAL, csv.QUOTE_ALL])).writerows(rows)
            return out.getvalue()

        def digits(most):
            return "".join(r.choice("0012345679") for _ in range(r.randint(0, most)))
        texts = [table() for _ in range(COUNT)]
        texts += ["".join(r.choice(signs) for _ in range(r.randint(0, 12))) for _ in range(COUNT)]          # mostly no right tables: the errors
        texts += ["\ufeff" + t for t in texts[:200]]
        cls.texts = texts
        cls.rows = [[[field() for _ in range(r.randint(0, 3))] for _ in range(r.randint(0, 4))] for _ in range(COUNT // 4)]
        cls.numbers = [r.choice(["", "-", "-", "+", " "]) + digits(r.choice([3, 20])) + r.choice(["", ".", "."]) + digits(r.choice([2, 4, 20])) for _ in range(COUNT // 2)]
        cls.pairs = []
        for _ in range(COUNT):
            letters = r.choice(["ab", "ab ", "abéЖ", "aB1ÀßİΣσ"])
            text = "".join(r.choice(letters) for _ in range(r.randint(0, 45)))
            wanted = "".join(r.choice(letters) for _ in range(r.randint(1, r.choice([1, 2, 4, 9, 34]))))
            if r.random() < 0.3 and text:
                a = r.randrange(len(text))
                wanted = text[a:a + r.randint(1, 40)]
            cls.pairs.append([text, wanted])
        kinds = [lambda: r.randint(-5, 5), lambda: r.randint(-2**70, 2**70), lambda: r.randint(-10**9, 10**9), lambda: r.choice([0.0, -0.0, 1.5, -2.25, 1e300, r.random()]), lambda: r.choice([1, 1.0, 2, 1.5]),
                 lambda: "".join(r.choice("abéЖ𝄞") for _ in range(r.randint(0, 12)))]
        cls.lists = []
        for _ in range(COUNT // 8):
            kind = r.choice(kinds)
            cls.lists.append([[kind(), k] for k in range(r.choice([0, 1, 2, 3, 7, 8, 40]))])
        cls.files = []
        for k, size in enumerate([0, 1, 262143, 262144, 262145, 600000, 1500000]):
            for end in ("", "\n"):
                body, left = [], size
                while left > 0:
                    line = r.choice(["", "x", "é", "Ж" * 50, "ab\r", "q" * r.choice([30, 300, 300000])])[:left]
                    body.append(line)
                    left -= len(line.encode()) + 1
                name = f"lines{k}{len(end)}"
                (cls.dir / name).write_bytes(("\n".join(body) + end).encode())
                cls.files.append(name)
        (cls.dir / "asked.json").write_text(json.dumps({"csv": texts, "rows": cls.rows, "decimal": cls.numbers, "find": cls.pairs, "sort": cls.lists, "lines": cls.files}, ensure_ascii=False), encoding="utf-8")
        (cls.dir / "driver.yus").write_text(DRIVER, encoding="utf-8")
        cls.said = cls.ask()

    @classmethod
    def ask(cls, *options, **env):
        done = subprocess.run([SEED, "build", "driver.yus", "-o", "driver", "--profile=v3", *options], cwd=cls.dir, capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        done = subprocess.run([str(cls.dir / "driver")], cwd=cls.dir, capture_output=True, text=True, timeout=600, env={**os.environ, **env})
        assert done.returncode == 0, done.stdout[-1000:] + done.stderr[-1000:]
        return json.loads((cls.dir / "said.json").read_text(encoding="utf-8"))

    def same(self, name, asked, want):
        wrong = [(a, s, w) for a, s, w in zip(asked, self.said[name], want, strict=True) if s != w]
        self.assertEqual(str(wrong[:5])[:2000], "[]", f"{len(wrong)} of {len(asked)}")

    def test_csv(self):
        self.same("csv", self.texts, [parsed(t) for t in self.texts])

    def test_records(self):
        """the rows as maps: a first row with a name twice and rows of another width are errors"""
        for text, said in zip(self.texts, self.said["records"], strict=True):
            rows = parsed(text.removeprefix("\ufeff"))
            if isinstance(rows, str):
                self.assertEqual(said, rows, text)
                continue
            rows = [row for row in rows if row]
            if rows and (len(set(rows[0])) < len(rows[0]) or any(len(row) != len(rows[0]) for row in rows)):
                self.assertIn("error: std.csv.records: ", said, text)
            else:
                self.assertEqual(said, [dict(zip(rows[0], row)) for row in rows[1:]] if rows else [], text)

    def test_encode(self):
        def encoded(rows):
            out = io.StringIO()
            csv.writer(out).writerows(rows)
            return out.getvalue()
        self.same("encode", self.rows, [encoded(rows) for rows in self.rows])

    def test_decimal(self):
        def read(text):
            whole, dot, part = text.removeprefix("-").partition(".")
            if not (whole.isascii() and whole.isdigit()) or (dot and not (part.isascii() and part.isdigit())):
                return 'error: std.decimal.parse: expected plain decimal text such as "12.50" or "-3"'
            value = Decimal(text)
            shown = f"{abs(value) if value == 0 else value:f}"
            if value * 1000 != int(value * 1000):
                return f"error: std.decimal.to_minor: {shown} does not fit exactly into 3 places; pass a rounding mode"
            return [shown, int(value * 1000)]
        with decimal.localcontext() as context:
            context.prec = 100
            self.same("decimal", self.numbers, [read(t) for t in self.numbers])

    def test_find_split_replace(self):
        self.same("find", self.pairs, [[None if t.find(w) < 0 else t.find(w), w in t, t.split(w), t.replace(w, "<>"), t.lower(), t.upper(), t < w] for t, w in self.pairs])

    def test_sort(self):
        """by a key, turned round, a map by its values: equal ones keep their order"""
        def ordered(xs):
            by = lambda x: x[0]
            return [sorted(xs, key=by), sorted(xs, key=by, reverse=True), sorted(map(by, xs), reverse=True), [k for _, k in sorted(xs, key=by)], [k for _, k in sorted(xs, key=by, reverse=True)][:3]]
        self.same("sort", self.lists, [ordered(xs) for xs in self.lists])

    def test_lines(self):
        def lines(name):
            text = (self.dir / name).read_bytes().decode()
            parts = text.split("\n")
            last = parts.pop()
            return [p.removesuffix("\r") for p in parts] + ([last] if last else [])
        self.same("lines", self.files, [lines(n) for n in self.files])

    def test_under_the_checks_of_the_memory(self):
        """a collection at every 5001st allocation with the poison of freed memory, and the build that checks every place it had left unchecked"""
        self.assertTrue(self.ask(YUMI_GC_STRESS="5001", YUMI_HEAP_CHECK="1") == self.said)
        self.assertTrue(self.ask("--check-elided") == self.said)


if __name__ == "__main__":
    unittest.main()

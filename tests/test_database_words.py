"""What std.database got in 1.1: search without regard to capital letters, one of several conditions, pages, sums, adding in place, rows in the place of numbers; SQLite that is busy is asked
again; PostgreSQL closes what nobody uses and its listener comes back.  Native and reference, over SQLite and a REAL throw-away PostgreSQL (tests/pg_server.py; without one: SKIPPED).

Run:  cd tests && python3 -m unittest -v test_database_words"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import pg_server

ROOT = Path(__file__).resolve().parents[1]
SEED = Path(os.environ.get("YUMIC") or ROOT / "bootstrap" / "yumic-seed")

WORDS = r'''
let db = database.open(cli.args()[0])
fn t(f) { try { print(json.encode(f())) } catch e { print("!", e.message) } }
fn names(rows) { return rows.map(fn(row) => row["name"]) }
database.execute(db, "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
database.execute(db, "CREATE TABLE goods (id INTEGER PRIMARY KEY, name TEXT, about TEXT, price INTEGER, state TEXT, who INTEGER, pay REAL)")
database.insert(db, "users", [{"id": 1, "name": "Анна"}, {"id": 2, "name": "Bob"}])
let all = [["Зелёный Чай", "лёгкий"], ["чай ЧЁРНЫЙ", "Крепкий"], ["Мёд", "к чаю"], ["100%", "a_b"], ["*?[x]", "back\\slash"], ["Straße", "(a.b)"], ["İstanbul", "A+B"], ["зеленый", null]]
for i, one in all { database.insert(db, "goods", {"id": i + 1, "name": one[0], "about": one[1], "price": i * 10, "state": if i % 3 == 0 { "sold" } else { "new" }, "who": if i == 7 { null } else { i % 3 }, "pay": i / 4}) }
for word in ["чай", "ЧАЙ", "зелен", "ЗЕЛЁН", "%", "_", "*", "?", "[", "]", "[x]", "\\", "(A.B)", ".", "a+b", "straße", "", "мед", "x' OR '1'='1", "ы"] { t(fn() => [word, names(database.find(db, "goods", {"name": database.has(word)}, "id")), database.count(db, "goods", {"about": database.has(word)})]) }
for word in ["мёд", "МЕД", "ме", "*?[X]", "*", "чай чёрный"] { t(fn() => [word, names(database.find(db, "goods", {"name": database.same(word)}, "id"))]) }
t(fn() => names(database.find(db, "goods", database.search("чай креп", ["name", "about"]), "id")))
t(fn() => names(database.find(db, "goods", database.search("  ", ["name"], always = {"state": "sold"}), "id")))
t(fn() => names(database.find(db, "goods", database.search("ч", ["name", "about"], always = {"state": "new"}), "id")))
t(fn() => names(database.find(db, "goods", database.either([{"price": database.more(60)}, {"name": database.has("мёд"), "state": "new"}], always = {"who": database.is_not(0)}), "id")))
t(fn() => database.count(db, "goods", database.either([{"who": null}, database.search("чай", ["name"])])))
t(fn() => names(database.find(db, "goods", {"price": 5}, "id")) + [database.update(db, "goods", {"state": "seen"}, database.search("мёд", ["name"])), database.get(db, "goods", {"id": 3})["state"]])
for f in [fn() => database.delete(db, "goods", database.search("", ["name"])), fn() => database.update(db, "goods", {"price": 1}, database.search(" ", ["name"], always = {})), fn() => database.add(db, "goods", {"price": 1}, {}), fn() => database.delete(db, "goods", database.search(null, ["name"])),
        fn() => database.has(5), fn() => database.has(null), fn() => database.has(["=", 1]), fn() => database.search("a", []), fn() => database.search("a", ["name\" OR 1=1 --"]), fn() => database.either([]), fn() => database.either([{}]), fn() => database.either([5]),
        fn() => database.search("a", ["name"], always = 5), fn() => database.find(db, "goods", {"name": database.search("a", ["name"])}), fn() => database.insert(db, "goods", {"name": {"a": 1}}), fn() => database.update(db, "goods", {"name": {"a": 1}}, {"id": 1}),
        fn() => database.search("a " * 21, ["name"]), fn() => database.has("a" * 1001), fn() => database.page(db, "goods", size = 0), fn() => database.page(db), fn() => database.add(db, "goods", {"price": "1; DROP TABLE goods"}, {"id": 1}), fn() => database.linked(db, [{"a": 1}], {"b": "users"})] { t(f) }
fn short(p) { return [names(p["rows"]), p["page"], p["pages"], p["total"]] }
t(fn() => short(database.page(db, "goods", 1, 3)))
t(fn() => short(database.page(db, "goods", 3, 3)))
t(fn() => short(database.page(db, "goods", 99, 3, order = "-id")))
t(fn() => short(database.page(db, "goods", -1, 3, {"state": "none"})))
t(fn() => short(database.page(db, "goods", 1, 2, database.search("чай", ["name", "about"]), "-price")))
t(fn() => [database.add(db, "goods", {"price": -5, "pay": 0.5}, {"id": database.any_of([1, 2])}), database.find(db, "goods", {"price": database.less(6)}, "id", columns = ["price", "pay"])])
t(fn() => database.totals(db, "goods"))
t(fn() => database.totals(db, "goods", of = "price"))
t(fn() => database.totals(db, "goods", of = "pay", where = {"state": "none"}))
t(fn() => database.totals(db, "goods", by = "state", of = "price"))
t(fn() => database.totals(db, "goods", by = "who", where = {"price": database.more(20)}))
t(fn() => database.linked(db, database.find(db, "goods", null, "id", columns = ["id", "who"]), {"who": "users"}))
let people = database.model(db, "people", {"name": "text", "good": "bool", "more": "json?"})
for i in range(5) { database.save(people, {"name": f"P$i", "good": i % 2 == 0, "more": {"n": i}}) }
t(fn() => database.page(people, page = 2, size = 2))
t(fn() => database.page(people, "people"))
t(fn() => len(database.find(db, "goods")))
'''

MODELS = r'''
let db = database.open(cli.args()[0])
let users = database.model(db, "users", {"name": "text"})
let orders = database.model(db, "orders", {"user": "int -> users delete", "gift": "int? -> users", "sum": "int"})
let ann = database.save(users, {"name": "Ann"})
database.save(orders, {"user": ann, "sum": 5})
print(json.encode(database.linked(orders, database.all(orders))))
print(json.encode(database.page(orders, where = {"user": ann})["total"]))
'''


def build(source, folder, name):
    (folder / (name + ".yus")).write_text(source)
    made = subprocess.run([str(SEED), "build", str(folder / (name + ".yus")), "-o", str(folder / name), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    assert made.returncode == 0, made.stdout + made.stderr
    return folder / name


class Case(unittest.TestCase):
    maxDiff = 4000

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="yumiscript-words-")
        cls.dir = Path(cls.temp.name)
        cls.words = build(WORDS, cls.dir, "words")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def native(self, program, *args, **more):
        r = subprocess.run([str(program), *args], capture_output=True, text=True, cwd=self.dir, timeout=90, **more)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr)
        return r.stdout

    def reference(self, *args):
        r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(self.dir / "words.yus"), *args], capture_output=True, text=True, cwd=self.dir, timeout=90)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr)
        return r.stdout

    def test_sqlite(self):
        native = self.native(self.words, "n.db")
        lines = native.splitlines()
        for line in ('["чай", ["Зелёный Чай", "чай ЧЁРНЫЙ"], 0]', '["зелен", ["Зелёный Чай", "зеленый"], 0]', '["%", ["100%"], 0]', '["_", [], 1]', '["*", ["*?[x]"], 0]', '["мед", ["Мёд"], 0]', '["x\' OR \'1\'=\'1", [], 0]', '["МЕД", ["Мёд"]]', '["ме", []]',
                     '["чай ЧЁРНЫЙ"]', '["Зелёный Чай", "100%", "İstanbul"]', '8'):
            self.assertIn(json.dumps(json.loads(line), ensure_ascii=False, separators=(",", ":")), lines)
        self.assertEqual(lines[-1], "8")                # nothing was removed by a condition without a rule
        self.assertEqual(native, self.reference("r.db"))

    def test_models(self):
        out = self.native(build(MODELS, self.dir, "models"), "m.db").splitlines()
        self.assertEqual([json.loads(x) for x in out], [[{"id": 1, "user": {"id": 1, "name": "Ann"}, "gift": None, "sum": 5}], 1])

    def test_a_busy_file_is_asked_again(self):
        """another program holds the file for 13 seconds: longer than SQLite waits (10), shorter than the half minute of std.database"""
        program = build('let db = database.open("busy.db")\nprint("ready")\ninput()\nlet at = time.monotonic()\ndatabase.insert(db, "t", {"n": 2})\ndatabase.atomic(db, fn(tx) => database.insert(tx, "t", {"n": 3}))\nprint(database.count(db, "t"), time.monotonic() - at > 10.0)\n', self.dir, "busy")
        other = sqlite3.connect(self.dir / "busy.db", isolation_level=None, check_same_thread=False)
        other.execute("PRAGMA journal_mode=WAL")
        other.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INT)")
        p = subprocess.Popen([str(program)], cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(p.stdout.readline(), "ready\n")
        other.execute("BEGIN IMMEDIATE")
        other.execute("INSERT INTO t (n) VALUES (1)")
        threading.Timer(13, lambda: other.execute("COMMIT")).start()
        out, err = p.communicate("\n", timeout=60)
        self.assertEqual([out, p.returncode], ["3 true\n", 0], err)
        other.close()


POOL = r'''
let db = database.open(cli.args()[0], pool = 6, idle = 1)
fn how_many() { return database.query(db, "SELECT COUNT(*) AS n FROM pg_stat_activity WHERE datname = current_database() AND backend_type = 'client backend' AND query NOT LIKE '%LISTEN%'")[0]["n"] }
tasks.map(range(6).map(fn(n) => n), fn(n) => database.query(db, "SELECT pg_sleep(0.3)"), limit = 6)
print(how_many())           // without the one that asks
time.sleep(1.3)
database.query(db, "SELECT 1 AS a")
time.sleep(0.2)
print(how_many())           // without the one that asks
let heard = []
var again = 0
let ear = database.listen(db, ["news", "Другое"], again = fn() { again += 1 })
database.notify(db, "news", "one")
print(database.next_notification(ear, 5)["payload"], again)
let me = database.query(db, "SELECT pg_terminate_backend(pid) AS ok FROM pg_stat_activity WHERE query LIKE 'LISTEN%'")
print(database.next_notification(ear, 1), again)
database.notify(db, "Другое", "two")
print(database.next_notification(ear, 5)["payload"], again)
let plain = database.listen(db, "news")
database.query(db, "SELECT pg_terminate_backend(pid) AS ok FROM pg_stat_activity WHERE query LIKE 'LISTEN%'")
try { database.next_notification(plain, 5) } catch e { print("lost" in e.message) }
database.close_listener(ear)
try { database.next_notification(ear, 5) } catch e { print(e.message) }
'''


@unittest.skipIf(pg_server.available(), pg_server.available() or "")
class Postgres(Case):
    def test_postgres(self):
        with pg_server.TempPostgres() as server:
            url = server.create_database("words")
            native = self.native(self.words, url)
            lite = self.native(self.words, "again.db")
            # the same answers as SQLite, but for the words of the driver and how a sum of decimals is written
            self.assertEqual([a for a in native.splitlines() if not a.startswith("!")], [b for b in lite.splitlines() if not b.startswith("!")])
            pool = self.native(build(POOL, self.dir, "pool"), url).splitlines()
            self.assertEqual(pool, ["5", "0", "one 0", "null 1", "two 1", "true", "std.database.next_notification: the listener is closed"])

    test_sqlite = test_models = test_a_busy_file_is_asked_again = None


if __name__ == "__main__":
    unittest.main()

"""Tables from the program (std.database model, rename, drop, change, step): native only, the same program over SQLite and over a real PostgreSQL (tests/pg_server.py; without it that half is
skipped, which is not a pass).  A line of the program that starts again finds everything done; what could lose something is said with the line that does it, and nothing changes.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_database_models"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import pg_server

ROOT = Path(__file__).resolve().parent.parent
COMPILER = os.environ.get("YUMIC") or str(ROOT / "bootstrap/yumic-seed")

START = '''let db = database.open(cli.args()[0])
fn told(work) {
    try { return work() } catch e { return "ERROR " + e.message.replace("std.database.", "") }
}
fn refused(work) {
    try {
        work()
        return "taken"
    } catch e { return if e.message.has("must be") or e.message.lower().has("unique") or e.message.has("yumiscript_") { "refused" } else { e.message } }
}
'''

GROWS = START + '''
fn first() { return database.model(db, "people", {"name": "text"}) }
fn second() { return database.model(db, "people", {"name": "text unique", "age": "int?", "state": "text in new|to do|done = new", "points": "int >= 0 = 0", "good": "bool = true", "more": "json = {\\"a\\": [1]}", "rate": "float 0..1 = 0.5"}, index = ["age", ["state", "id"]]) }
var people = first()
print(database.save(people, {"name": "Ann"}))
people = second()
people = second()
print(database.all(people))
print(database.save(people, {"name": "Bob", "age": 5000000000, "state": "to do", "points": 7, "good": false, "more": [], "rate": 1}), database.load(people, 2))
for bad in [{"name": "Cid", "state": "odd"}, {"id": 1, "points": -1}, {"name": "Bob"}, {"name": "Dan", "rate": 1.5}, {"id": 1, "state": "odd"}] { print(refused(fn() => database.save(people, bad))) }
print("one more word", told(fn() => database.save(database.model(db, "people", {"name": "text", "state": "text in new|odd|to do = new"}), {"name": "Cid", "state": "odd"})) > 2)
print("unique stays", refused(fn() => database.save(first(), {"name": "Bob"})))
print(told(fn() => database.model(db, "people", {"name": "text", "state": "text in new"})))
print(told(fn() => database.model(db, "people", {"name": "text", "boss": "int"})))
print(told(fn() => database.model(db, "people", {"name": "int"})))
print(told(fn() => database.model(db, "people", {"age": "int unique", "points": "int unique"})))
print(told(fn() => database.model(db, "people", {"points": "int?"})))
print(database.count(db, "people"), database.find(db, "people", {"state": "odd"}, columns = ["name"]))
let empty = database.model(db, "empty", {"a": "int"})
print(told(fn() => database.save(database.model(db, "empty", {"a": "int", "b": "text"}), {"a": 1})) != 1)
print(database.save(database.model(db, "empty", {"a": "int", "b": "text", "of": "int? -> people"}), {"a": 1, "b": "", "of": 1}) > 0)
print(refused(fn() => database.save(database.model(db, "empty", {"of": "int? -> people"}), {"of": 99})) != "taken")
'''
GROWN = '''1
[{id: 1, name: Ann, age: null, state: new, points: 0, good: true, more: {a: [1]}, rate: 0.5}]
2 {id: 2, name: Bob, age: 5000000000, state: to do, points: 7, good: false, more: [], rate: 1.0}
refused
refused
refused
refused
refused
one more word true
unique stays refused
ERROR model: people.state must be one of new, but 2 rows are different. Change or delete them first
ERROR model: people.boss is new, and 3 rows are there without it. Say what they get, "int = ...", or that it may be empty, "int?"
ERROR model: people.name is text in the database and int in the program. To change what is there: database.change(db, "people.name", "int", fn(old) => ...)
ERROR model: people: points shall be unique, but some rows have the same. Change or delete them first
ERROR model: people.points may be empty in the program and not in the database. To allow it: database.change(db, "people.points", "int?")
3 [{name: odd}]
true
true
true
'''.replace("[{name: odd}]", "[{name: Cid}]")

CHANGES = START + '''
fn all() { return database.query(db, "SELECT * FROM people ORDER BY id") }
print(database.rename(db, "people.fullname", "name"), database.drop(db, "people.old"), database.change(db, "people.age", "int", fn(old) => 0), database.drop(db, "people"), database.rename(db, "people", "persons"))
let shape = {"fullname": "text unique", "age": "text?", "old": "text in a|b = a", "size": "int >= 1 = 1"}
let people = database.model(db, "people", shape, index = [["age", "size"]], unique = [["old", "fullname"]])
for i in range(1203) { database.insert(db, "people", {"fullname": f"P$i", "age": if i % 3 == 0 { null } else { f"$i years" }}) }
print(database.rename(db, "people.fullname", "name"), database.rename(db, "people.fullname", "name"), told(fn() => database.rename(db, "people.name", "age")))
print(told(fn() => database.change(db, "people.age", "int")))
print(told(fn() => database.change(db, "people.age", "int", fn(old) => int(old.split(" ")[0]))))
print(told(fn() => database.change(db, "people.age", "int?", fn(old) => int(old))) != true, all()[1]["age"])
fn years() { return database.change(db, "people.age", "int?", fn(old) => int(old.split(" ")[0])) }
print(years(), years(), len(all()), all()[:3].map(fn(row) => row["age"]), all()[1202]["age"], all()[1200]["age"])
print(database.change(db, "people.age", "int = 9"), all()[0]["age"], all()[1]["age"])
print(told(fn() => database.change(db, "people.size", "text", fn(old) => null)))
print(database.change(db, "people.size", "text"), all()[0]["size"] == "1")
print(database.change(db, "people.name", "text"), database.insert(db, "people", {"name": "P1", "old": "b", "size": "2"}) > 0)
print(database.drop(db, "people.old"), database.drop(db, "people.old"), all()[0].keys())
let again = database.model(db, "people", {"name": "text", "age": "int = 9", "size": "text"}, index = [["age", "size"]])
print(database.count(db, "people"), told(fn() => database.save(again, {"name": "without a size"})).has("size"))
let cards = database.model(db, "cards", {"person": "int -> people delete", "text": "text"})
database.save(cards, {"person": 1, "text": "x"})
print(told(fn() => database.drop(db, "people")).starts("ERROR"), database.count(db, "cards"), database.count(db, "people"))
database.delete(db, "people", {"id": 1})
print(database.count(db, "cards"), database.rename(db, "cards", "papers"), database.count(db, "papers"), database.drop(db, "papers"), database.drop(db, "people"), database.drop(db, "people"))
'''
CHANGED = '''false false false false false
true false ERROR rename: the table people has a column age already
ERROR change: people.age is text: say how it becomes int, with a function as the last argument: fn(old) => ...
ERROR change: people.age is empty in 401 rows: say what they get, "int = ..."
true 1 years
true false 1203 [null, 1, 2] 1202 null
true 9 1
ERROR change: people.size: the function gave null for 1, and the column must have a value
true true
true true
true false [id, age, size, name]
1204 true
true 1 1204
0 true 0 true true false
'''

STEPS = START + '''
print(database.step(db, 1, "the first", fn(tx) { database.execute(tx, "CREATE TABLE a (n INTEGER)") }), database.step(db, 1, "the first", fn(tx) { throw "again" }))
print(told(fn() => database.step(db, 2, "half", fn(tx) {
    database.insert(tx, "a", {"n": 1}, null)
    throw "stop"
})), database.count(db, "a"), database.schema_version(db))
print(database.step(db, 2, "whole", fn(tx) { database.insert(tx, "a", {"n": 1}, null) }), database.count(db, "a"))
print(told(fn() => database.step(db, 5, "", fn(tx) { })), told(fn() => database.step(db, 0, "x", fn(tx) { })), told(fn() => database.step(db, 3, "x", 1)))
// the files of an older program: their numbers count
print(database.migrate(db, [{"version": 7, "name": "old", "sql": "INSERT INTO a VALUES (7)"}]), database.step(db, 7, "old", fn(tx) { throw "again" }))
print(told(fn() => database.step(db, 4, "late", fn(tx) { })), database.schema_version(db))
print(database.atomic(db, fn(tx) => database.step(tx, 8, "inside", fn(inner) { database.insert(inner, "a", {"n": 8}, null) })), database.count(db, "a"))
'''
STEPPED = '''true false
ERROR stop 0 1
true 1
ERROR step: a step needs a name, a few words about what it does ERROR step: the number of a step is 1, 2, 3, ... ERROR step: expected a function
[7] false
ERROR step: step 4 (late) is older than step 7, which has run already; give it the number 8 7
true 3
'''

KEYED = START + '''
let carts = database.model(db, "carts", {"chat": "int", "thing": "text", "amount": "int = 1"}, key = ["chat", "thing"])
print(database.save(carts, {"chat": 1, "thing": "tea"}), database.save(carts, {"chat": 1, "thing": "tea", "amount": 5}), database.save(carts, {"chat": 1, "thing": "cup"}))
print(database.all(carts), database.load(carts, {"chat": 1, "thing": "tea"})["amount"], database.load(carts, {"chat": 2, "thing": "tea"}))
print(told(fn() => database.load(carts, 1)), told(fn() => database.save(carts, {"chat": 1})))
let settings = database.model(db, "settings", {"name": "text", "value": "json?"}, key = "name")
database.save(settings, {"name": "a b", "value": {"x": 1}})
print(database.save(settings, {"name": "a b", "value": [1]}), database.load(settings, "a b"), database.remove(settings, "a b"), database.load(settings, "a b"))
let names = database.model(db, "names", {"name": "text unique nocase", "note": "text = it's = a \\"note\\" "})
database.save(names, {"name": "Ann"})
print(refused(fn() => database.save(names, {"name": "aNN"})), database.get(db, "names", {"name": "ANN"}))
for bad in ["text uniqe", "text > 3", "int in a|b", "int = x", "int 1..x", "text -> ", "bool = yes", "int > 1 < 5", "txt", "int -> a b"] { print(told(fn() => database.model(db, "bad", {"a": bad}))) }
print(told(fn() => database.model(db, "bad", {"a": "int"}, index = ["b"])), told(fn() => database.model(db, "bad", {"a": "int"}, key = "b")))
'''


class Tables(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.held = tempfile.TemporaryDirectory(prefix="yumiscript-models-")
        cls.dir = Path(cls.held.name)
        cls.addClassCleanup(cls.held.cleanup)
        cls.server = None
        if pg_server.available() is None:
            cls.server = pg_server.TempPostgres().__enter__()
            cls.addClassCleanup(cls.server.__exit__, None, None, None)
        cls.count = 0

    def places(self):
        type(self).count += 1
        yield "sqlite", str(self.dir / f"t{self.count}.db")
        with self.subTest("postgres"):
            if self.server is None: self.skipTest(pg_server.available())
            name = f"models{self.count}"
            self.server.create_database(name)
            yield "postgres", self.server.url(name)

    def program(self, text):
        source = self.dir / f"p{self.count}.yus"
        source.write_text(text, encoding="utf-8")
        built = subprocess.run([COMPILER, "build", str(source), "-o", str(source.with_suffix("")), "--profile=v3"], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        return source.with_suffix("")

    def same(self, text, wanted):
        for kind, url in self.places():
            done = subprocess.run([self.program(text), url], capture_output=True, text=True, timeout=300)
            self.assertEqual((done.stdout, done.stderr, done.returncode), (wanted, "", 0), kind)

    def test_a_table_grows_with_the_program(self): self.same(GROWS, GROWN)

    def test_named_changes(self): self.same(CHANGES, CHANGED)

    def test_numbered_steps(self): self.same(STEPS, STEPPED)

    def test_keys_and_words(self):
        for kind, url in self.places():
            done = subprocess.run([self.program(KEYED), url], capture_output=True, text=True, timeout=300)
            self.assertEqual((done.stderr, done.returncode), ("", 0))
            lines = done.stdout.splitlines()
            self.assertEqual(lines[:6], ["{chat: 1, thing: tea} {chat: 1, thing: tea} {chat: 1, thing: cup}",
                                         "[{chat: 1, thing: cup, amount: 1}, {chat: 1, thing: tea, amount: 5}] 5 null",
                                         "ERROR load: the key of carts is a map of chat, thing ERROR save: carts.thing is the key and must have a value",
                                         "a b {name: a b, value: [1]} 1 null", "refused {id: 1, name: Ann, note: it's = a \"note\" }".replace("\" }", "\"}"), lines[5]])
            self.assertEqual(len(lines), 16)
            for line in lines[5:15]: self.assertRegex(line, r"^ERROR model: column 'a': ")
            self.assertEqual(lines[15], "ERROR model: index: there is no column 'b' ERROR model: key: there is no column 'b'")

    def test_many_start_at_once(self):
        text = START + '''let m = database.model(db, "t", {"a": "int unique", "b": "text in x|y = x", "c": "int > 0 = 1"}, index = ["b"])
print(database.step(db, 1, "one row", fn(tx) { database.insert(tx, "t", {"a": 1}) }), database.count(db, "t"))
'''
        for kind, url in self.places():
            program = self.program(text)
            running = [subprocess.Popen([program, url], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(12)]
            answers = sorted(p.communicate(timeout=120) for p in running)
            self.assertEqual(answers, [("false 1\n", "")] * 11 + [("true 1\n", "")], kind)


if __name__ == "__main__":
    unittest.main()

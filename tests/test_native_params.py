"""std._fn.params(f): the number of the class that a parameter takes is the one of the contract of its own module (selfhost/native/ir3.yus class_mark; std.web makes the body of a request from it).

Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_native_params      (YUMIC: another compiler than bootstrap/yumic-seed)"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
OTHER = """class Client(title: str) {}
class Book(title: str) {}
struct Size(w: int)
enum Color { red }
fn take(c: Client, b: Book?) { return c }
let taker = fn(c: Client) => c
"""
PROGRAM = """import std._fn as fns
import std._cls as cls
import std.api as api          // it has a class Client too
import "other.yus" as m
class Client(name: str) {
    fn take(other: Client, more: m.Client = null) { return other }
}
struct Point(x: int)
enum Role { admin, guest }
fn top(a: Client, b: m.Client, d: m.Book, e: Point, f: m.Size, g: Role, h: m.Color) { }
fn show(f, wanted) {
    let rows = fns.params(f)
    for i, row in rows {
        let want = wanted[i]
        let number = if want == null { null } else { cls.of(want) }
        print(row[0], row[1], row[2], row[3] == number, row[3] == null, if row[3] == null { "" } else { if cls.row(row[3]) == null { "library" } else { cls.row(row[3])[0]["name"] } })
    }
}
show(top, [Client, m.Client, m.Book, Point, m.Size, null, null])
show(fn(a: Client?, b: m.Client | null, c: list[Client], d: Client | int, e: int, f, g: map[str, m.Book] = {}) => 1, [Client, m.Client, null, null, null, null, null])
show(m.take, [m.Client, m.Book])
show(m.taker, [m.Client])
show(Client("a").take, [Client, m.Client])
print(api.client("http://127.0.0.1"))
print(cls.row(fns.params(fn(r: Role) => r)[0][3])[2]["guest"] == Role.guest)
"""
LOOP = PROGRAM + """
var right = 0
for i in range(3000) {
    let made = fn(a: Client, b: m.Client, c: int = i) => [a, b, c]
    let rows = fns.params(made)
    if rows[0][3] == cls.of(Client) and rows[1][3] == cls.of(m.Client) and rows[2][3] == null and rows[0][0] + rows[0][1] == "aClient" { right += 1 }
}
print(right)
"""
WANT = """a Client true true false Client
b m.Client true true false Client
d m.Book true true false Book
e Point true true false Point
f m.Size true true false Size
g Role true false false Role
h m.Color true false false Color
a Client? true true false Client
b m.Client? true true false Client
c list[Client] true true true 
d Client | int true true true 
e int true true true 
f null true true true 
g map[str, m.Book] false true true 
c Client true true false Client
b Book? true true false Book
c Client true true false Client
other Client true true false Client
more m.Client false true false Client
<Client>
true
"""


# only a method takes an object: the classes have to tell what they are made of all the same
METHOD = """import std._fn as fns
import std._cls as cls
class User(name: str) { var admin = false }
class Api() {
    fn create(u: User) { return u }
}
let row = fns.params(Api().create)[0]
print(row[3] == cls.of(User), cls.row(row[3])[0]["fields"].map(fn(f) => f[0]))
"""


class Params(unittest.TestCase):
    maxDiff = None

    def run_it(self, text, env=None):
        folder = Path(tempfile.mkdtemp(prefix="params-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "other.yus").write_text(OTHER, encoding="utf-8")
        (folder / "p.yus").write_text(text, encoding="utf-8")
        done = subprocess.run([YUMIC, "build", "p.yus", "-o", "p", "--profile=v3"], cwd=folder, capture_output=True, text=True, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        done = subprocess.run([str(folder / "p")], capture_output=True, text=True, timeout=600, env=dict(os.environ, **(env or {})))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_the_class_of_the_own_contract(self):
        self.assertEqual(self.run_it(PROGRAM), WANT)

    def test_a_method_is_the_only_one(self):
        self.assertEqual(self.run_it(METHOD), "true [name, admin]\n")

    def test_in_a_loop_under_the_collector(self):
        self.assertEqual(self.run_it(LOOP, {"YUMI_GC_STRESS": "1", "YUMI_HEAP_CHECK": "1"}), WANT + "3000\n")


if __name__ == "__main__":
    unittest.main()

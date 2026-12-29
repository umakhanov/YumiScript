"""Fields that hold the bits of a float and lists that hold a bit for each truth (0.9.0): the two layouts must never be seen by a program.  Every route by which another value can reach such a
field or list, with the collector running at every 1st, 3rd and 7th allocation and the heap check on; the same output in the reference, native, without the optimizer and on ARM64.

Run:  cd tests && python3 -m unittest test_native_layouts      (YUMI_QEMU_AARCH64: also for ARM64)
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
QEMU = os.environ.get("YUMI_QEMU_AARCH64") or shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")

# what happens to an object whose field `x` looks like a field of floats: used in every way, before and after ROUTE gives it VALUE
FRAME = """import std.json as json
import std.tasks as tasks
import std.collections as collections
%(imports)s
class Base(x, y = 0.5) {
    fn move(by) {
        self.x = self.x + by
        return self
    }
    fn far() { return self.x * 2.0 + self.y }
}
class Child(z = 1.5) extends Base { fn all() { return [self.x, self.y, self.z] } }
%(extra)s
let first = Base(1.25)
let second = Child(2.5, 3.5, 4.5)
let copy = first
let reader = fn() => [first.x, copy.x, second.all()]
fn wait_and_read(o) {
    let before = o.x
    tasks.sleep(0)
    let after = o.x
    tasks.sleep(0)
    return [before, after, o.x]
}
fn use(o) {
    var out = [str(o.x), o.x, {"at": o.x}, o.x == 1.25, o.x == null, [o.x] == [1.25], json.encode([o.x, {"k": o.x}])]
    try { out.add(o.far()) } catch e { out.add(e.message) }
    try { out.add(o.move(0.25).x) } catch e { out.add(e.message) }
    try { out.add({o.x: "key"}) } catch e { out.add(e.message) }
    try { out.add(collections.sorted([o.x, 1.0])) } catch e { out.add(e.message) }
    return out
}
fn show_all() {
    print(use(first))
    print(use(second), second.all())
    print(reader(), copy.x)
    let jobs = [tasks.spawn(wait_and_read, [first]), tasks.spawn(wait_and_read, [second])]
    first.y = first.y + 0.5
    for j in jobs { print(tasks.wait(j)) }
}
show_all()
%(route)s
show_all()
first.x = 6.5
second.x = 7.5
show_all()
"""
VALUES = ['"text"', "null", "12345678901234567890123", "7", "[1.5]", "true"]
ROUTES = {
    "assignment": ("first.x = %s", ""),
    "through_another_name": ("copy.x = %s", ""),
    "of_a_child": ("second.x = %s", ""),
    "in_a_method": ("Other(1.5).put(%s)\ncopy.x = 2.5", "class Other(x) { fn put(v) { self.x = v } }"),
    "in_a_function": ("put_into(first, %s)", "fn put_into(o, v) { o.x = v }"),
    "in_a_closure": ("let set = fn(v) { first.x = v }\nset(%s)", ""),
    "constructor": ("copy.x = Base(%s).x", ""),
    "constructor_by_name": ("copy.x = Base(y = 1.0, x = %s).x", ""),
    "constructor_of_a_child": ("copy.x = Child(%s).x", ""),
    "default_value": ("copy.x = Late().x", "class Late(x = %s) {}"),
    "class_as_a_value": ("let make = Base\ncopy.x = make(%s).x", ""),
    "class_in_a_list": ("copy.x = [Base, Child][1](%s).x", ""),
    "from_a_list": ("copy.x = [%s, 1.5][0]", ""),
    "from_a_condition": ("copy.x = if first.x > 0.0 { %s } else { 1.5 }", ""),
    "from_a_parameter": ("fn give(v = %s) { return v }\ncopy.x = give()", ""),
    "from_a_green_thread": ("fn work() {\n    tasks.sleep(0)\n    first.x = %s\n}\ntasks.wait(tasks.spawn(work, []))", ""),
    "in_a_loop": ("for v in [1.5, %s] { copy.x = v }", ""),
    "in_a_catch": ("try { throw \"x\" } catch e { copy.x = %s }", ""),
    "two_at_once": ("first.x, second.x = 2.5, %s", ""),
    "in_a_field_of_a_field": ("let box = Box(first)\nbox.inner.x = %s", "class Box(inner) {}"),
    "from_another_file": ("spoiler.spoil(first, %s)", ""),
    "class_of_another_file": ("copy.x = shapes.Mark(%s).x", ""),
    # fields from the body of a class (YEP-0026): worked out where the object is made, changed later, inherited
    "own_field": ("let own = Own(1.5)\nown.x = %s\ncopy.x = own.x", "class Own(a) { var x = 0.5 }"),
    "own_field_from_the_start": ("copy.x = Own(1.5).x", "class Own(a) { let x = %s }"),
    "own_field_from_an_argument": ("copy.x = Own(%s).x", "class Own(a) { let x = a }"),
    "own_field_of_a_parent": ("let own = Heir(1.5)\nown.x = %s\ncopy.x = own.x", "class Own() { var x = 0.5 }\nclass Heir(q) extends Own { var w = x + q }"),
    "own_field_through_a_let": ("copy.x = Heir().x2", "class Own() { var x = %s }\nclass Heir() extends Own { let x2 = x }"),
    # objects made from JSON (YEP-0026): by a second constructor, with values that no place of the program shows
    "from_json": ('copy.x = json.parse("{\\"x\\": " + json.encode(%s) + "}", Read).x', "class Read(x) {}"),
    "from_json_into_a_base": ('copy.x = json.parse("[{\\"y\\": 1.5, \\"x\\": " + json.encode(%s) + "}]", [Child])[0].x', ""),
    "from_json_into_an_own_field": ('copy.x = json.parse("{\\"x\\": " + json.encode(%s) + "}", Read).x', "class Read() { var x = 0.5 }"),
    "from_json_deep_inside": ('copy.x = json.parse("{\\"inner\\": [{\\"x\\": " + json.encode(%s) + "}]}", Outer).inner[0].x', "class Inner(x = 0.5) {}\nclass Outer(inner: list[Inner]) {}"),
    "from_json_with_a_contract": ('try { copy.x = json.parse("{\\"x\\": " + json.encode(%s) + "}", Read).x } catch e { print(e.message) }', "class Read(x: float) {}"),
    "nothing_but_floats": ("copy.x = first.y * 3.0  // %s", ""),
}
# (what is imported counts for the whole program: only the route that is about it gets it)
# WHOLE NUMBERS FOR FLOAT (docs/yep/YEP-0027-whole-numbers-for-float.md): every place that can say `float`.  `use` computes with the raw bits, so a place that keeps the whole number shows.
# (what the place gets, the declarations around it)
PLACES = {
    "parameter": ("print(use(%s))", ""),
    "parameter_by_name": ("print(use(v = %s))", ""),
    "parameter_shown": ("print(shown(%s))", "fn shown(v: float) { return [v, v is float, v * 0.5] }"),
    "parameter_kept_by_a_function": ("print(kept(%s)())", "fn kept(v: float) { return fn() => v * 0.5 }"),
    "parameter_changed_behind_it": ("print(after(%s))", "fn after(v: float) -> float { var w = v\n    w = w * 2.0\n    return w + v }"),
    "second_of_three": ("print(three(1, %s, 2))", "fn three(a, v: float, c: int) { return a + v * 0.5 + c }"),
    "default_value": ("print(late(), late(1.5))", "fn late(v: float = %s) { return v * 0.5 }"),
    "default_value_from_a_parameter": ("print(late(%s))", "fn late(a, v: float = a) { return v * 0.5 }"),
    "maybe": ("print(maybe(%s), maybe(null))", "fn maybe(v: float?) { if v == null { return null }\n    return v * 0.5 }"),
    "float_or_text": ("print(either(%s), either(\"s\"))", "fn either(v: float | str) { if v is str { return v }\n    return v * 0.5 }"),
    "int_or_float": ("print(either(%s), either(2.5))", "fn either(v: int | float) { return [v, v is int, v * 2] }"),
    "result": ("print(gives(%s) * 0.5)", "fn gives(x) -> float { return x }"),
    "result_of_a_loop": ("var s = 0.0\nfor i in range(3) { s += gives(%s) * 0.5 }\nprint(s)", "fn gives(x) -> float { return x }"),
    "result_out_of_a_try": ("print(gives(%s) * 0.5)", "fn gives(x) -> float { for i in range(2) { try { return x } finally { print(i) } }\n    return 0.5 }"),
    "result_maybe": ("print(gives(%s), gives(null))", "fn gives(x) -> float? { return x }"),
    "result_of_a_form": ("print(scaled(0.5, %s) + scaled(1.5, 2.0))", "fn scaled(a: float, b) -> float { if a > 1.0 { return a * 2.0 }\n    return b }"),
    "let": ("let v: float = %s\nprint(v, v * 0.5)", ""),
    "let_inside": ("print(inside(%s))", "fn inside(x) { let v: float = x\n    return v * 0.5 + v }"),
    "var_inside": ("print(inside(%s))", "fn inside(x) { var v: float = 0.5\n    v = x\n    var s = 0.0\n    for i in range(3) { s = s + v * 0.5 }\n    return s }"),
    "var_of_the_file": ("var v: float = 0.5\nfn put(x) { v = x }\nput(%s)\nprint(v, v * 0.5)", ""),
    "var_that_a_function_changes": ("print(cell(%s))", "fn cell(x) { var v: float = 0.5\n    let put = fn(y) { v = y }\n    put(x)\n    return v * 0.5 }"),
    "var_that_grows": ("var v: float = 1\nv += %s\nprint(v, v * 0.5)", ""),
    "field": ("let o = Spot(%s, 0.5)\nprint(o.x, o.x * 0.5, o.far())", "class Spot(x: float, y: float) { fn far() { return self.x * self.x + self.y } }"),
    "field_by_name": ("let o = Spot(y = 0.5, x = %s)\nprint(o.x, o.x * 0.5, o.far())", "class Spot(x: float, y: float) { fn far() { return self.x * self.x + self.y } }"),
    "field_by_default": ("let o = Spot()\nprint(o.x, o.x * 0.5)", "class Spot(x: float = %s) {}"),
    "field_set": ("let o = Spot(0.5)\no.x = %s\nprint(o.x, o.x * 0.5)", "class Spot(x: float) {}"),
    "field_set_inside": ("let o = Spot(0.5)\no.put(%s)\nprint(o.x, o.x * 0.5)", "class Spot(x: float) { fn put(v) { self.x = v } }"),
    "field_set_without_a_known_class": ("fn put(o, v) { o.x = v }\nlet a = Spot(0.5)\nlet b = Other(0.5, 1.5)\nput(a, %s)\nput(b, %s)\nprint(a.x * 0.5, b.x * 0.5)", "class Spot(x: float) {}\nclass Other(y, x: float) {}"),
    "field_set_twice_at_one_place": ("fn put(o, v) { o.x = v }\nlet a = Spot(0.5)\nfor i in range(3) { put(a, %s) }\nprint(a.x * 0.5)", "class Spot(x: float, y = 1) {}\nclass Other(y, x) {}"),
    "field_that_grows": ("let o = Spot(1)\no.x += %s\nprint(o.x, o.x * 0.5)", "class Spot(x: float) {}"),
    "field_maybe": ("let o = Spot(null)\no.x = %s\nprint(o.x)", "class Spot(x: float?) {}"),
    "own_field": ("let o = Spot(1)\nprint(o.x, o.x * 0.5)", "class Spot(a) { var x: float = %s }"),
    "own_field_from_an_argument": ("let o = Spot(%s)\nprint(o.x, o.x * 0.5)", "class Spot(a) { let x: float = a }"),
    "field_of_a_parent": ("let o = Heir(%s, 1)\no.y = o.x\nprint(o.x * 0.5, o.y * 0.5)", "class Spot(x: float) {}\nclass Heir(y: float) extends Spot {}"),
    "field_of_a_struct": ("let o = Pair(%s, 0.5)\nprint(o, o.x * 0.5, o == Pair(3.0, 0.5))", "struct Pair(x: float, y: float)"),
    "function_as_a_value": ("let f = use\nprint(f(%s), [%s].map(use), [use][0](%s))", ""),
    "nested_function": ("print(outer(%s))", "fn outer(x) { fn inner(v: float) -> float { return v * 0.5 }\n    return inner(x) }"),
    "lambda": ("let f = fn(v: float) -> float => v * 0.5\nprint(f(%s))", ""),
    "class_as_a_value": ("let make = Spot\nprint(make(%s).x * 0.5, [%s].map(Spot)[0].x * 0.5)", "class Spot(x: float) {}"),
    "method": ("print(Spot().half(%s))", "class Spot() { fn half(v: float) -> float { return v * 0.5 } }"),
    "method_of_one_of_two_classes": ("fn ask(o) { return o.half(%s) }\nprint(ask(Spot()), ask(Other()))", "class Spot() { fn half(v: float) -> float { return v * 0.5 } }\nclass Other() { fn half(v) { return v } }"),
    "method_as_a_value": ("let f = Spot().half\nprint(f(%s))", "class Spot() { fn half(v: float) -> float { return v * 0.5 } }"),
    "method_of_the_parent": ("print(Heir().half(%s))", "class Spot() { fn half(v: float) { return v * 0.5 } }\nclass Heir() extends Spot { fn half(v: float) { return super.half(v) + super.half(%s) } }"),
    "function_that_is_mapped": ("import std.LIBRARY as pool\nprint(pool.map(use, [1.5, %s]))", ""),
    "from_json": ('print(json.parse("{\\"x\\": " + json.encode(%s) + "}", Read).x * 0.5)', "class Read(x: float) {}"),
    "from_json_default": ('print(json.parse("{}", Read).x * 0.5)', "class Read(x: float = %s) {}"),
    "from_json_and_back": ('let first = Read(%s)\nprint(json.encode(json.parse(json.encode(first), Read)), json.parse(json.encode(first), Read).x * 0.5)', "class Read(x: float) {}"),
    "written_list": ("print(whole([%s, 1]), whole(v = [%s]))", "fn whole(v: list[float]) { return [v, v[0] * 0.5, sum(v)] }"),
    "written_list_in_a_variable": ("let v: list[float] = [%s, 1]\nprint(v, v[0] * 0.5)\nvar w: list[float] = []\nw = [%s]\nprint(w, w[0] * 0.5)", ""),
    "written_list_as_a_result": ("print(gives(%s)[0] * 0.5)", "fn gives(x) -> list[float] { return [x, 1] }"),
    "written_list_in_a_field": ("let o = Row([%s])\nprint(o.v[0] * 0.5, o.w[0] * 0.5)\no.v = [1, %s]\nprint(o.v[1] * 0.5)", "class Row(v: list[float]) { var w: list[float] = [%s] }"),
    "written_list_by_default": ("print(whole())", "fn whole(v: list[float] = [%s, 1]) { return [v, v[0] * 0.5] }"),
    "written_list_for_a_value": ("let f = whole\nprint(f([%s]), Spot().whole([%s]), [whole][0]([%s, null]))", "fn whole(v: list[float?]) { return [v, v[0] * 0.5] }\nclass Spot() { fn whole(v: list[float]) { return [v, v[0] * 0.5] } }\nclass Other() { fn whole(v) { return v } }"),
    "written_map": ("print(whole({\"a\": %s, \"b\": 1}), whole(v = {\"a\": %s}))", "fn whole(v: map[str, float]) { return [v, v[\"a\"] * 0.5] }"),
    "written_map_in_a_variable": ("let v: map[str, float] = {\"a\": %s}\nprint(v, v[\"a\"] * 0.5)\nvar w: map[str, float?] = {}\nw = {\"a\": %s, \"b\": null}\nprint(w, w[\"a\"] * 0.5)", ""),
    "written_map_as_a_result": ("print(gives(%s)[\"a\"] * 0.5)", "fn gives(x) -> map[str, float] { return {\"a\": x} }"),
    "written_map_in_a_field": ("let o = Row({\"a\": %s})\nprint(o.v[\"a\"] * 0.5, o.w[\"a\"] * 0.5)\no.v = {\"a\": 1, \"b\": %s}\nprint(o.v[\"b\"] * 0.5)", "class Row(v: map[str, float]) { var w: map[str, float] = {\"a\": %s} }"),
    "written_map_by_default": ("print(whole())", "fn whole(v: map[str, float] = {\"a\": %s}) { return [v, v[\"a\"] * 0.5] }"),
    "written_map_for_a_value": ("let f = whole\nprint(f({\"a\": %s}), Spot().whole({\"a\": %s}))", "fn whole(v: map[str, float]) { return [v, v[\"a\"] * 0.5] }\nclass Spot() { fn whole(v: map[str, float]) { return [v, v[\"a\"] * 0.5] } }\nclass Other() { fn whole(v) { return v } }"),
    "written_maps_in_a_list": ("print(whole([{\"a\": %s}, {\"a\": 1, \"b\": 0.5}]))", "fn whole(v: list[map[str, float]]) { return [v, v[0][\"a\"] * 0.5] }"),
    "written_lists_in_a_map": ("let have = [0.5]\nprint(whole({\"a\": [%s, 1], \"b\": have}))", "fn whole(v: map[str, list[float]]) { return [v, v[\"a\"][0] * 0.5] }"),
    "written_lists_in_a_list": ("let v: list[list[float]] = [[1, %s], [%s]]\nprint(v, v[0][1] * 0.5, v[1][0] * 0.5)", ""),
    "map_that_exists": ("let there = {\"a\": %s}\nprint(whole(there))", "fn whole(v: map[str, float]) { return [v, v[\"a\"] * 0.5] }"),
    "list_that_exists_in_a_written_map": ("let there = [%s]\nprint(whole({\"a\": [1], \"b\": there}))", "fn whole(v: map[str, list[float]]) { return [v, v[\"b\"][0] * 0.5] }"),
    "list_that_exists": ("let there = [%s]\nprint(whole(there))", "fn whole(v: list[float]) { return [v, v[0] * 0.5] }"),
}
WHOLE = ["3", "2.5", "2 ** 60", "2 ** 53 + 1", "-(2 ** 70)", "true"]
PLACE_FRAME = """%(imports)s
fn use(v: float) -> float { return v * 0.5 + v }
%(extra)s
fn told(f) { try { f() } catch e { print(e.kind, e.message) } }
fn run() {
%(route)s
}
told(run)
"""

FILES = {"shapes": "class Mark(x) {}\nfn half() { return Mark(0.5) }\n", "spoiler": "fn spoil(o, v) { o.x = v }\n"}

# everything at once, with fields that stay floats: objects in lists, maps, closures, other processes and green threads, parents and children, and lists of truths beside them
TOGETHER = """import std.json as json
import std.tasks as tasks
import std.LIBRARY as parallel
import std.collections as collections
class Shape(cx, cy, name = "s") {
    fn area() { return 0.0 }
    fn shift(dx, dy) {
        self.cx = self.cx + dx
        self.cy = self.cy - dy
        return self
    }
}
class Disk(r) extends Shape { fn area() { return 3.25 * self.r * self.r } }
class Frame(w, h, kids) extends Shape {
    fn area() {
        var s = self.w * self.h
        for k in self.kids { s = s - k.area() }
        return s
    }
}
fn seen(n) {
    var marks = [false] * n
    var kept = []
    for i in range(n) {
        marks[i * 7 % n] = i % 3 == 0
        if i % 5 == 0 {
            kept.add("t" + str(i) + str(marks[i]))
            tasks.sleep(0)
        }
    }
    var count = 0
    for i in range(n) { if marks[i] { count = count + 1 } }
    return [count, len(marks), kept[-1]]
}
fn scene(k) {
    var disks = []
    for i in range(6) { disks.add(Disk(i * 0.5, k * 1.0, "d" + str(i), i * 0.25 + 0.5)) }
    let frame = Frame(1.0, 2.0, "f", 100.0, 50.5, disks)
    let moved = fn(d) => d.shift(0.125, 0.5).cx + frame.cx
    var sums = []
    for d in disks {
        let old = d.cx
        tasks.sleep(0)
        sums.add(moved(d) - old)
        d.r = d.r * 1.5
    }
    let near = disks[2]
    near.cx = near.cx + frame.area()
    return [frame.area(), sums, near.cx, disks[2].cx, str(near.cy), {near.cx: near.name}, near == disks[2], near == disks[3], seen(40 + k)]
}
var jobs = []
for k in range(5) { jobs.add(tasks.spawn(scene, [k])) }
for j in jobs { print(tasks.wait(j)) }
let far = parallel.map(fn(i) => Disk(i * 1.5, 2.0, "p", i * 0.5), [1, 2, 3], 2)
print(far[2].cx, far[1].area(), parallel.map(fn(d) => [d.cx + d.r, d], far, 2)[1][1].cx, far[0].cx)
print(json.encode({"a": far[0].cx, "b": [far[1].r, null]}))
print(collections.unique([far[0].cx, 1.5, far[1].cx]), far.sort(fn(d) => -d.r)[0].r, max(far[0].cx, far[1].cx))
"""


def yumiscript(source, folder):
    for name, text in FILES.items():
        (folder / (name + ".yus")).write_text(text, encoding="utf-8")
    path = folder / "main.yus"
    path.write_text(source, encoding="utf-8")
    return path


def output(command, **more):
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True, timeout=900, env=dict({"PATH": "/usr/bin:/bin"}, **more))
    return done.returncode, done.stdout, done.stderr


class Layouts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)

    def build(self, path, name, *options):
        exe = path.parent / name
        done = subprocess.run([YUMIC, "build", str(path), "-o", str(exe), "--profile=v3", *options], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return exe

    def same_everywhere(self, source, name, stress, floats=False):
        folder = self.temp / name
        folder.mkdir()
        # (std.parallel is native only: the reference runs the same in threads)
        path = yumiscript(source.replace("std.LIBRARY", "std.threading"), folder)
        want = output([sys.executable, ROOT / "yumiscript.py", "run", path], PYTHONPATH=str(ROOT))
        self.assertEqual(want[0], 0, want[2] + source)
        path = yumiscript(source.replace("std.LIBRARY", "std.parallel"), folder)
        exe, plain = self.build(path, "x"), self.build(path, "n", "--no-opt")
        self.assertEqual(output([exe]), (0, want[1], ""), name)
        if floats:
            # a build whose readers of raw bits look at the tag of what they read
            self.assertEqual(output([self.build(path, "f", "--check-floats")]), (0, want[1], ""), (name, "--check-floats"))
        for every in stress:
            more = {"YUMI_GC_STRESS": every, "YUMI_HEAP_CHECK": "1"}
            self.assertEqual(output([exe], **more), (0, want[1], ""), (name, every))
            self.assertEqual(output([plain], **more), (0, want[1], ""), (name, every, "--no-opt"))
        if QEMU:
            arm = self.build(path, "a", "--target=aarch64-linux")
            for every in ("0", stress[-1]):
                self.assertEqual(output([QEMU, arm], YUMI_GC_STRESS=every, YUMI_HEAP_CHECK="1"), (0, want[1], ""), (name, every, "ARM64"))

    def test_another_value_by_every_route(self):
        jobs = []
        for route, (text, extra) in ROUTES.items():
            for i, value in enumerate(VALUES):
                imports = "\n".join('import "%s.yus" as %s' % (n, n) for n in FILES if n + "." in text)
                source = FRAME % {"imports": imports, "extra": extra.replace("%s", value), "route": text.replace("%s", value)}
                jobs.append((route + str(i), source))
        with ThreadPoolExecutor(3) as pool:
            for name, future in [(name, pool.submit(self.same_everywhere, source, name, ("1", "7"))) for name, source in jobs]:
                with self.subTest(route=name):
                    future.result()

    def test_a_whole_number_for_a_float_in_every_place(self):
        jobs = []
        for place, (text, extra) in PLACES.items():
            for i, value in enumerate(WHOLE):
                lines = text.replace("%s", "(" + value + ")").split("\n")
                imports = [line for line in lines if line.startswith("import ")]
                inside = [line for line in lines if not line.startswith("import ")]
                source = PLACE_FRAME % {"imports": "\n".join(imports), "extra": extra.replace("%s", "(" + value + ")"), "route": "\n".join("    " + line for line in inside)}
                jobs.append((place + str(i), source))
        with ThreadPoolExecutor(3) as pool:
            for name, future in [(name, pool.submit(self.same_everywhere, source, name, ("7",), True)) for name, source in jobs]:
                with self.subTest(place=name):
                    future.result()

    def test_everything_together_under_the_collector(self):
        self.same_everywhere(TOGETHER, "together", ("1", "3", "7"))


if __name__ == "__main__":
    unittest.main()

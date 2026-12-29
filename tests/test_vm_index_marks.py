"""KL-29: reads of m[k] in the VM written in YumiScript must not make the next write into m copy the whole container (selfhost/vm/yumiscript_vm.yus,
index_bases / index_marked / mk_flush).  Value semantics stay: every program below runs on the Python reference (the oracle) and on `yumiscript-vm`
(bytecode from `yumic compile`) with equal standard output, status and error text, and a timing test checks the speed.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_vm_index_marks
"""
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
TOOLS = {}
_tmp = None

PROGRAMS = {
    "read_write_loop": 'var m = {}\nvar i = 0\nwhile i < 300 { m["k" + str(i)] = i\n i = i + 1 }\ni = 0\nvar t = 0\nwhile i < 300 {\n    t = t + m["k" + str(i)]\n    m["k" + str(i % 7)] = t\n    i = i + 1\n}\nprint(t, len(m), m["k3"])\n',
    "list_read_write": 'var xs = [0, 1, 2, 3]\nvar i = 0\nwhile i < 100 {\n    let x = xs[i % 4]\n    xs[0] = x + 1\n    xs[-1] = xs[1] + xs[-2]\n    i = i + 1\n}\nprint(xs)\n',
    "alias_taken_before": 'var m = {"a": 1}\nm["b"] = 2\nlet y = m\nm["a"] = 10\nprint(y["a"], m["a"], y, m)\nlet z = m["a"]\nm["a"] = 11\nprint(z, m["a"])\n',
    "alias_after_read": 'var m = {"a": 1}\nm["b"] = 2\nlet r = m["a"]\nlet y = m\nm["a"] = 5\nprint(r, y["a"], m["a"])\nvar xs = [1, 2]\nxs[0] = 3\nlet q = xs[1]\nlet ys = xs\nxs[1] = 9\nprint(q, ys, xs)\n',
    "key_calls_a_function_that_changes_m": 'var m = {"a": 1}\nm["b"] = 2\nfn bump() {\n    m["a"] = 99\n    return "a"\n}\nprint(m[bump()])\nprint(m["a"])\nfn rebind() {\n    m = {"a": -1}\n    return "a"\n}\nm["c"] = 3\nprint(m[rebind()])\nprint(m)\n',
    "key_with_nested_index": 'var m = {"a": "b", "b": "c", "c": 5}\nm["z"] = 0\nprint(m[m[m["a"]]])\nvar xs = [2, 0, 1]\nxs[0] = 2\nprint(xs[xs[xs[0]]])\nprint(xs[len(xs) - 1], xs[-1])\n',
    "missing_key_caught_in_a_loop": 'var m = {"a": 1}\nm["b"] = 2\nvar i = 0\nvar misses = 0\nwhile i < 20 {\n    try {\n        let x = m["k" + str(i % 3)]\n        m["a"] = x\n    } catch e {\n        misses = misses + 1\n        m["k" + str(i % 3)] = i\n    }\n    i = i + 1\n}\nprint(misses, m)\n',
    "list_index_errors": 'var xs = [1, 2, 3]\nxs[0] = 1\ntry { print(xs[5]) } catch e { print("E", e) }\ntry { print(xs["a"]) } catch e { print("E", e) }\ntry { print(xs[1 + 1.5]) } catch e { print("E", e) }\nprint(xs)\nxs[2] = 7\nprint(xs[2], xs)\n',
    "uncaught_key_error": 'var m = {"a": 1}\nm["b"] = 2\nprint(m["a"])\nprint(m["nope"])\n',
    "other_variables_after_m": 'var m = {"a": 1}\nm["b"] = 2\nvar after = 5\nvar more = [1]\nlet v = m["a" + ""]\nm["a"] = v + after\nafter = after + 1\nprint(m["a"], after, more)\n',
    "inside_function_and_closure": 'import std.collections as collections\nfn count(words) {\n    var seen = {}\n    for w in words {\n        if collections.contains(seen, w) { seen[w] = seen[w] + 1 } else { seen[w] = 1 }\n        let n = seen[w]\n        seen[w] = n\n    }\n    return seen\n}\nprint(count(["a", "b", "a", "c", "a", "b"]))\nvar total = {"n": 0}\ntotal["x"] = 1\nfn add(k) {\n    total["n"] = total["n"] + total[k]\n    return total["n"]\n}\nprint(add("x"), add("x"), total)\n',
    "records_and_nested": 'var db = {"users": {"a": 1}}\ndb["z"] = 0\nlet u = db["users"]\ndb["users"]["a"] = 2\nprint(u, db["users"]["a"], db)\nvar grid = [[1, 2], [3, 4]]\ngrid[0][1] = 9\nlet row = grid[0]\ngrid[0][0] = 7\nprint(row, grid[0][0], grid)\n',
    "range_text_and_tuple_bases": 'var s = "hello"\nvar t = (1, 2, 3)\nvar r = range(5)\nprint(s[1], t[2], r[3])\nvar m = {"a": 1}\nm["b"] = 2\nprint(m["a"], s[len(s) - 1])\n',
}

BENCH = 'var m = {}\nvar i = 0\nwhile i < 20000 { m["k" + str(i)] = i\n i = i + 1 }\ni = 0\nvar total = 0\nwhile i < 20000 {\n    total = total + m["k" + str(i)]\n    m["k" + str(i % 100)] = total\n    i = i + 1\n}\nprint(len(m), total)\n'

PROGRAMS.update({
    "nested_write_basic": 'var db = {"users": {"a": 1}, "list": [1, 2, 3], "n": 0}\ndb["x"] = 0\ndb["users"]["b"] = 2\ndb["users"]["a"] = 10\ndb["list"][1] = 20\nprint(db)\n',
    "nested_write_alias_before_and_after": 'var db = {"users": {"a": 1}}\ndb["z"] = 0\nlet u = db["users"]\ndb["users"]["a"] = 2\nlet v = db["users"]\ndb["users"]["a"] = 3\nlet w = db\ndb["users"]["b"] = 4\nprint(u, v, w, db)\n',
    "nested_write_three_and_four_levels": 'var g = {"a": {"b": {"c": 1, "d": [1, 2, {"e": 5}]}}}\ng["q"] = 0\ng["a"]["b"]["c"] = 2\ng["a"]["b"]["d"][1] = 7\ng["a"]["b"]["d"][2]["e"] = 6\nlet snap = g["a"]\ng["a"]["b"]["c"] = 3\nprint(g, snap)\nvar rows = [[1, 2], [3, 4]]\nrows[0] = rows[0]\nrows[1][0] = 9\nrows[0][1] = rows[1][0] + 1\nprint(rows)\n',
    "nested_write_errors_without_tuples": 'var db = {"users": {"a": 1}, "list": [1, 2], "s": "text", "n": 5, "z": null}\ndb["q"] = 0\ntry { db["nope"]["x"] = 1 } catch e { print("E", e) }\ntry { db["list"][5] = 1 } catch e { print("E", e) }\ntry { db["list"]["a"] = 1 } catch e { print("E", e) }\ntry { db["list"][1.0] = 1 } catch e { print("E", e) }\ntry { db["list"][true] = 1 } catch e { print("E", e) }\ntry { db["s"][0] = "x" } catch e { print("E", e) }\ntry { db["n"][0] = 1 } catch e { print("E", e) }\ntry { db["z"][0] = 1 } catch e { print("E", e) }\ntry { db["users"][[1]] = 1 } catch e { print("E", e) }\ntry { db["list"][-9] = 1 } catch e { print("E", e) }\nprint(db)\n',
    "nested_write_after_a_tuple_exists": 'var db = {"users": {"a": 1}, "t": (1, 2)}\ndb["q"] = 0\ndb["users"]["a"] = 2\ntry { db["t"][0] = 1 } catch e { print("E", e) }\nlet w = db["t"]\ntry { db["t"][1] = 1 } catch e { print("E", e) }\nprint(db, w)\n',
    "nested_write_errors_leave_the_container_alone": 'var db = {"users": {"a": 1}, "list": [1, 2], "s": "text", "t": (1, 2), "n": 5, "z": null}\ndb["q"] = 0\ntry { db["nope"]["x"] = 1 } catch e { print("E", e) }\ntry { db["list"][5] = 1 } catch e { print("E", e) }\ntry { db["list"]["a"] = 1 } catch e { print("E", e) }\ntry { db["list"][1.0] = 1 } catch e { print("E", e) }\ntry { db["list"][true] = 1 } catch e { print("E", e) }\ntry { db["s"][0] = "x" } catch e { print("E", e) }\ntry { db["t"][0] = 1 } catch e { print("E", e) }\ntry { db["n"][0] = 1 } catch e { print("E", e) }\ntry { db["z"][0] = 1 } catch e { print("E", e) }\ntry { db["users"][[1]] = 1 } catch e { print("E", e) }\nprint(db)\n',
    "nested_write_negative_and_bool_keys": 'var db = {"list": [1, 2, 3], "m": {"a": 1}}\ndb["x"] = 0\ndb["list"][-1] = 30\ndb["m"][true] = 5\ndb["m"][1] = 6\ndb["m"][-2] = 7\nprint(db)\nvar xs = [[1, 2, 3], [4, 5]]\nxs[0] = xs[0]\nxs[-1][-1] = 50\nxs[0][-3] = 10\nprint(xs)\n',
    "nested_write_function_value_level": 'fn f() { return 1 }\nvar db = {"f": f, "m": {"a": 1}}\ndb["x"] = 0\ntry { db["f"]["a"] = 1 } catch e { print("E", e) }\ndb["m"]["a"] = db["f"]()\nprint(db["m"], db["f"]())\n',
    "nested_write_read_modify_write": 'var db = {"users": {}, "log": []}\ndb["n"] = 0\nvar i = 0\nwhile i < 200 {\n    db["users"]["k" + str(i % 17)] = i\n    db["n"] = db["n"] + 1\n    let seen = db["users"]["k" + str(i % 5)]\n    db["users"]["k" + str(i % 3)] = seen\n    i = i + 1\n}\nprint(db["n"], len(db["users"]), db["users"]["k0"], db["users"]["k16"])\n',
    "nested_write_in_function_and_closure": 'var state = {"counts": {"a": 0}}\nstate["z"] = 1\nfn bump(k) {\n    state["counts"][k] = state["counts"][k] + 1\n}\nbump("a")\nbump("a")\nlet before = state["counts"]\nbump("a")\nfn make() {\n    var local = {"inner": {"x": 1}}\n    local["y"] = 0\n    fn inc() { local["inner"]["x"] = local["inner"]["x"] + 1 }\n    inc()\n    inc()\n    return local\n}\nprint(state, before, make())\n',
})

NESTED_BENCH = 'var db = {"users": {}, "n": 0}\nvar i = 0\nwhile i < 20000 {\n    db["users"]["k" + str(i)] = i\n    db["n"] = db["n"] + 1\n    i = i + 1\n}\nprint(len(db["users"]), db["n"])\n'

PROGRAMS.update({
    "chain_read_with_names_and_constants": 'var db = {"users": {"a": 1, "b": 2}, "rows": [[1, 2], [3, 4]]}\ndb["z"] = 0\nlet k = "b"\nlet i = 1\nprint(db["users"][k], db["users"]["a"], db["rows"][i][0], db["rows"][0][i], db["rows"][-1][-1])\ndb["users"][k] = db["users"]["a"] + db["users"][k]\nprint(db)\n',
    "chain_read_alias_and_errors": 'var db = {"users": {"a": 1}, "list": [1, 2], "s": "text", "t": (1, 2), "n": 5}\ndb["q"] = 0\nlet u = db["users"]\nlet a = db["users"]["a"]\ndb["users"]["a"] = 5\nprint(u, a, db["users"]["a"], db["s"][1], db["t"][0])\nlet nokey = "nokey"\nlet far = 9\ntry { print(db["users"][nokey]) } catch e { print("E", e) }\ntry { print(db["list"][far]) } catch e { print("E", e) }\ntry { print(db["n"][0]) } catch e { print("E", e) }\ntry { print(db["nope"]["x"]) } catch e { print("E", e) }\ntry { print(db["users"][undefined_name]) } catch e { print("E", e) }\nprint(db)\n',
    "chain_read_key_changed_by_a_call": 'var db = {"users": {"a": 1}}\ndb["z"] = 0\nvar k = "a"\nfn change() {\n    db["users"]["a"] = 2\n    k = "b"\n    db["users"]["b"] = 3\n    return "a"\n}\nprint(db["users"][change()], db["users"][k], db)\n',
})

NESTED_RW_BENCH = 'var db = {"users": {}, "n": 0}\nvar i = 0\nwhile i < 20000 {\n    let k = "k" + str(i)\n    db["users"][k] = i\n    let j = "k" + str(i % 5)\n    let seen = db["users"][j]\n    db["n"] = db["n"] + seen + db["users"]["k0"]\n    i = i + 1\n}\nprint(len(db["users"]), db["n"])\n'


PROGRAMS.update({
    "call_arg_len_and_contains_then_write": 'import std.collections as collections\nvar m = {}\nm["a"] = 1\nvar xs = [1, 2]\nxs[0] = 5\nvar i = 0\nwhile i < 50 {\n    let n = len(m)\n    let c = collections.contains(m, "k" + str(i % 7))\n    m["k" + str(i % 11)] = n + i\n    xs[0] = len(xs) + n\n    if not c { m["new" + str(i)] = i }\n    i = i + 1\n}\nprint(len(m), len(xs), m["k3"], xs, collections.contains(m, "k5"), collections.contains(m, "zz"))\n',
    "call_arg_alias_and_value_semantics": 'import std.collections as collections\nvar m = {"a": 1}\nm["b"] = 2\nlet n = len(m)\nlet y = m\nm["a"] = 10\nlet z = collections.contains(m, "a")\nlet w = m\nm["c"] = 3\nprint(n, y, w, m, z)\nfn keep(x) { return x }\nm["d"] = 4\nlet k = keep(m)\nlet n2 = len(m)\nm["e"] = 5\nprint(k, n2, m)\n',
    "call_arg_user_function_named_len": 'var m = {"a": 1}\nm["b"] = 2\nfn run() {\n    fn len(x) { return x }\n    let kept = len(m)\n    m["c"] = 3\n    let again = len(m)\n    m["d"] = 4\n    return [kept, again, m]\n}\nprint(run())\nfn show(len) { return len(m) }\nm["e"] = 5\nprint(show(fn(x) => 7), show(fn(x) => x), m)\nfn param_shadow(len) {\n    let r = len(m)\n    m["f"] = 6\n    return [r, m]\n}\nprint(param_shadow(fn(x) => x))\nprint(len(m))\n',
    "call_arg_user_function_named_contains": 'import std.collections as collections\nvar m = {"a": 1}\nm["b"] = 2\nfn run() {\n    fn contains(x, k) { return x }\n    let kept = contains(m, "a")\n    m["c"] = 3\n    return [kept, m]\n}\nprint(run())\nvar lst = [1, 2]\nlst[0] = 9\nfn run2(contains) { return contains(lst, 2) }\nprint(run2(fn(x, k) => len(x) + k), lst)\nprint(collections.contains(m, "c"), m)\n',
    "call_arg_rebound_and_aliased_callee": 'import std.collections as collections\nvar m = {"a": 1}\nm["b"] = 2\nlet f = len\nlet g = collections.contains\nprint(f(m), g(m, "a"))\nm["c"] = 3\nvar h = len\nh = fn(x) => "other"\nprint(h(m))\nm["d"] = 4\nvar h2 = fn(x) => "first"\nh2 = len\nprint(h2(m), m)\n',
    "call_arg_closure_and_import_aliases": 'import std.collections as c\nimport std.collections as collections\nfn make() {\n    var local = {"x": 1}\n    local["y"] = 2\n    fn count() { return len(local) }\n    fn has(k) { return c.contains(local, k) }\n    local["z"] = 3\n    let a = count()\n    local["w"] = 4\n    return [a, count(), has("w"), has("q"), local]\n}\nprint(make())\nvar glob = {"a": 1}\nglob["b"] = 2\nfn inner() {\n    let len = fn(x) => 0 - 1\n    return len(glob)\n}\nprint(inner(), len(glob))\nglob["c"] = 3\nprint(collections.contains(glob, "c"), glob)\n',
    "call_arg_errors_and_odd_arguments": 'import std.collections as collections\nvar m = {"a": 1}\nm["b"] = 2\nvar xs = [1, 2]\nxs[0] = 1\ntry { print(len(m, 1)) } catch e { print("E", e) }\ntry { print(collections.contains(m, undefined_name)) } catch e { print("E", e) }\ntry { print(len(m, undefined_name)) } catch e { print("E", e) }\nprint(collections.contains(xs, 2), collections.contains(xs, 3), collections.contains(m, 1.0), collections.contains(m, (1, 2)))\nm["c"] = 3\nxs[1] = 4\nprint(len(m), len(xs), m, xs)\nprint(len(m[len(m) - 3 + 0]))\n',
    "call_arg_second_argument_changes_the_container": 'import std.collections as collections\nvar m = {"a": 1}\nm["b"] = 2\nfn change() {\n    m["zz"] = 9\n    return "zz"\n}\nprint(collections.contains(m, change()), len(m))\nfn rebind() {\n    m = {"q": 1}\n    return "q"\n}\nm["c"] = 3\nprint(collections.contains(m, rebind()), m)\nvar xs = [1]\nxs[0] = 2\nfn grow() {\n    xs[0] = 7\n    return 7\n}\nprint(collections.contains(xs, grow()), xs)\n',
    "call_arg_other_builtins_and_sets_and_strings": 'import std.collections as collections\nvar m = {"a": 1}\nm["b"] = 2\nprint(str(m), len(str(m)))\nm["c"] = 3\nlet s = collections.set([1, 2, 3])\nprint(len(s), collections.contains(s, 2), collections.contains(s, 9))\nvar t = "text"\nprint(len(t), collections.contains(t, "ex"))\nlet r = range(5)\nprint(len(r), len(range(7)))\nvar nested = {"a": [1, 2], "b": {}}\nnested["z"] = 0\nprint(len(nested["a"]), len(nested), collections.contains(nested["b"], "q"))\nnested["a"][0] = 5\nprint(nested, len(m), m)\n',
    "call_arg_in_expression_positions": 'var m = {"a": 1}\nm["b"] = 2\nvar xs = [3, 4]\nxs[0] = 3\nlet a = len(m) + len(xs)\nm["c"] = a\nlet b = max(len(m), len(xs), 1)\nxs[1] = b\nlet c = [len(m), len(xs)]\nm["d"] = c\nprint(a, b, c, m, xs)\nprint(abs(len(m) - 10))\nm["e"] = 0\nprint(len(m))\n',
})

CALL_ARG_BENCH = 'import std.collections as collections\nvar m = {}\nvar seen = {}\nvar i = 0\nvar hits = 0\nwhile i < 20000 {\n    let n = len(m)\n    let k = "k" + str(i % 15000)\n    if collections.contains(seen, k) { hits = hits + 1 }\n    seen[k] = i\n    m["k" + str(i)] = n\n    i = i + 1\n}\nprint(len(m), len(seen), hits)\n'


def setUpModule():
    global _tmp
    _tmp = tempfile.TemporaryDirectory(prefix="yumiscript-marks-")
    work = Path(_tmp.name)
    r = subprocess.run([str(SEED), "build", "selfhost/yumic.yus", "-o", str(work / "yumic"), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    for name, source in (("yumic", "selfhost/yumic.yus"), ("yumiscript-vm", "selfhost/vm/yumiscript_vm.yus")):
        r = subprocess.run([str(work / "yumic"), "build", source, "-o", str(work / name), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError(name + ": " + r.stdout + r.stderr)
        TOOLS[name] = str(work / name)
    TOOLS["dir"] = work


def tearDownModule():
    _tmp.cleanup()


def strip_position(text):
    return re.sub(r"(?m)^(YumiScript error: )(?:\S+\.yus:\d+:\d+: )?", r"\1", text)


def run_both(source):
    work = TOOLS["dir"]
    path = work / "p.yus"
    path.write_text(source, encoding="utf-8")
    ref = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(path)], capture_output=True, text=True, timeout=300)
    c = subprocess.run([TOOLS["yumic"], "compile", str(path), "-o", str(work / "p.ybc")], capture_output=True, text=True)
    assert c.returncode == 0, c.stderr
    vm = subprocess.run([TOOLS["yumiscript-vm"], str(work / "p.ybc")], capture_output=True, text=True, timeout=300)
    return ref, vm


class IndexMarkTests(unittest.TestCase):
    def test_programs_agree_with_the_reference(self):
        for name, source in PROGRAMS.items():
            with self.subTest(name):
                ref, vm = run_both(source)
                self.assertEqual(vm.stdout, ref.stdout)
                self.assertEqual(vm.returncode, ref.returncode)
                if ref.returncode:
                    # an uncaught error: the text after "YumiScript error: " (the reference adds the position and the source line)
                    self.assertIn(strip_position(vm.stderr).splitlines()[0].split("YumiScript error: ")[1], ref.stderr)

    def test_a_read_and_write_loop_is_linear(self):
        work = TOOLS["dir"]
        (work / "bench.yus").write_text(BENCH, encoding="utf-8")
        subprocess.run([TOOLS["yumic"], "compile", str(work / "bench.yus"), "-o", str(work / "bench.ybc")], check=True, capture_output=True)
        start = time.monotonic()
        r = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", "1000000000", str(work / "bench.ybc")], capture_output=True, text=True, timeout=300)
        elapsed = time.monotonic() - start
        self.assertEqual(r.stdout.split()[0], "20000")
        # 20,000 iterations took 20.8 s CPU before the fix (KL-29); the budget is generous for a loaded machine
        self.assertLess(elapsed, 8.0, elapsed)

    def test_nested_writes_are_linear(self):
        work = TOOLS["dir"]
        (work / "nested.yus").write_text(NESTED_BENCH, encoding="utf-8")
        subprocess.run([TOOLS["yumic"], "compile", str(work / "nested.yus"), "-o", str(work / "nested.ybc")], check=True, capture_output=True)
        start = time.monotonic()
        r = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", "1000000000", str(work / "nested.ybc")], capture_output=True, text=True, timeout=300)
        elapsed = time.monotonic() - start
        self.assertEqual(r.stdout.split(), ["20000", "20000"])
        # 20,000 nested writes took 8.2 s before the in-place nested write (round 10); the whole run is now well under a second
        self.assertLess(elapsed, 3.0, elapsed)

    def test_nested_reads_and_writes_in_one_loop_are_linear(self):
        work = TOOLS["dir"]
        (work / "nrw.yus").write_text(NESTED_RW_BENCH, encoding="utf-8")
        subprocess.run([TOOLS["yumic"], "compile", str(work / "nrw.yus"), "-o", str(work / "nrw.ybc")], check=True, capture_output=True)
        start = time.monotonic()
        r = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", "1000000000", str(work / "nrw.ybc")], capture_output=True, text=True, timeout=300)
        elapsed = time.monotonic() - start
        self.assertEqual(r.stdout.split(), ["20000", "40000"])
        # 8.8 s before reads of db[a][b] were taken without sharing db[a] (round 10)
        self.assertLess(elapsed, 3.0, elapsed)

    def test_len_and_contains_before_a_write_are_linear(self):
        work = TOOLS["dir"]
        (work / "callarg.yus").write_text(CALL_ARG_BENCH, encoding="utf-8")
        subprocess.run([TOOLS["yumic"], "compile", str(work / "callarg.yus"), "-o", str(work / "callarg.ybc")], check=True, capture_output=True)
        start = time.monotonic()
        r = subprocess.run([TOOLS["yumiscript-vm"], "--max-steps", "1000000000", str(work / "callarg.ybc")], capture_output=True, text=True, timeout=300)
        elapsed = time.monotonic() - start
        self.assertEqual(r.stdout.split(), ["20000", "15000", "5000"])
        # len(m) / collections.contains(m, k) read just before a write into m: about 11 s each for 20,000 iterations before round 11 (the read shared m)
        self.assertLess(elapsed, 3.0, elapsed)


if __name__ == "__main__":
    unittest.main()

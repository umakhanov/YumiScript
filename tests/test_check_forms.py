"""The compiler looks at the form in which every variable, parameter and result is kept (selfhost/native/check_forms.yus): a value, the bits of a float, a list of truths with a bit for each.
Here ir3.yus gets one mistake at a time, always a place that forgets the form or takes another one, and the broken compiler has to refuse the program instead of building one with a wrong
answer.  The first mistake is one that YumiScript had."""
import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))
TRUTHS = "fn g(n) {\n    var p = [true] * 3\n    if n > 3 { p = [false] * n }\n    p[1] = n == 2\n    return [p[0], p[1], len(p)]\n}\nprint(g(2), g(5))\n"
FLOATS = """fn half(x: float) { return x * 0.5 }
fn whole(xs, n: float) {
    var s = 0.5
    for i in range(3) {
        if i == 1 { s = s * 2.0 + half(s) } else { s = if n > 1.0 { n * 0.25 } else { s - 1.0 } }
        s = s + xs[i] * xs[0]
    }
    print(s)
    return s * 1.5
}
class Spot(x: float) { fn far() { return self.x * self.x + 0.5 } }
fn all(k) {
    let n = 1.5 * k
    return [whole([0.5, 1.5, k], n + 1.0), Spot(0.25).far() * 2.0]
}
print(all(2), all(0.5), Spot(0.5).far())
"""
# name -> (the program, what stands in ir3.yus, what is put there)
FAULTS = {
    "an assignment writes an ordinary list where a list of truths is kept": (TRUTHS, "        put(binding[1], bool_fill(node[\"args\"][1]), node)\n", "        put(binding[1], lower_escaping(node[\"args\"][1]), node)\n"),
    "a declaration does": (TRUTHS, "        put(slot, bool_fill(value_node), node)\n", "        put(slot, lower_escaping(value_node), node)\n"),
    "an item is read as if the list were an ordinary one": (TRUTHS, 'return call_rt("rt_index_bool", [bool_list_of(e["args"][0]["args"][0], e), key], e)', 'return call_rt("rt_index", [bool_list_of(e["args"][0]["args"][0], e), key], e)'),
    "an item is written as if it were": (TRUTHS, 'call_rt_void("rt_index_set_bool", [bool_list_of(name, node), rs[0], rs[1]], node)', 'call_rt_void("rt_index_set", [bool_list_of(name, node), rs[0], rs[1]], node)'),
    "the name is read by someone who does not ask for the form": (TRUTHS, 'if name == "len" and not raw and args[0]["node"] == "name" {', 'if name == "nobody" {'),
    "a variable of bits gets an object": (FLOATS, 'emit(ins("store", null, ["l", binding[1]], place_bits(node["args"][1], name, node), null, node))', 'emit(ins("store", null, ["l", binding[1]], lower_item(node["args"][1], false), null, node))'),
    "one way of a choice gives bits, the other an object": (FLOATS, '        put(slot, float_bits(e["args"][2]), e)\n', '        put(slot, lower_item(e["args"][2], false), e)\n'),
    "a variable of bits is given away as a value": (FLOATS, '    if binding[0] == "d" { return boxed_float(float_bits(e), e) }\n', '    if binding[0] == "d" { return float_bits(e) }\n'),
    "an argument is passed as an object where the function takes bits": (FLOATS, 'if mask[i] == "f" { v = float_bits(floated(arg, notes[i])) }', 'if mask[i] == "f" { v = lower_item(floated(arg, notes[i]), false) }'),
    "the bits of a result are taken for a value": (FLOATS, "            if form[2] and want_value { return boxed_float(got, e) }\n", ""),
    "a function that gives bits gives an object": (FLOATS, '        operand = float_bits(node["args"][0])\n        bits = false\n', '        operand = lower_item(node["args"][0], false)\n        bits = false\n'),
    "the bits of an operand with two places come from the value": (FLOATS, '    let word = new_v()\n    emit(ins("ldw", word, get(v, e), imm(8), null, e))\n    words[word] = check_forms.BITS\n    put(bits, ["v", word], e)\n', '    put(bits, get(v, e), e)\n'),
}


def run(*words):
    return subprocess.run([str(w) for w in words], capture_output=True, text=True, timeout=1200)


@unittest.skipUnless(SEED.is_file(), "NOT MEASURED: no compiler")
class CheckForms(unittest.TestCase):
    def test_every_mistake_is_found(self):
        def one(name):
            program, old, new = FAULTS[name]
            with tempfile.TemporaryDirectory(prefix="forms_") as folder:
                folder = Path(folder)
                shutil.copytree(ROOT / "selfhost", folder / "selfhost")
                source = folder / "selfhost/native/ir3.yus"
                text = source.read_text()
                if text.count(old) != 1:
                    return "the mistake does not fit the source any more", None
                source.write_text(text.replace(old, new))
                made = run(SEED, "build", folder / "selfhost/yumic.yus", "-o", folder / "yumic", "--profile=v3")
                if made.returncode:
                    return made.stdout + made.stderr, None
                (folder / "p.yus").write_text(program)
                return "", run(folder / "yumic", "build", folder / "p.yus", "-o", folder / "p", "--profile=v3")
        with ThreadPoolExecutor(3) as pool:
            for name, (problem, done) in zip(FAULTS, pool.map(one, FAULTS)):
                with self.subTest(name):
                    self.assertEqual(problem, "")
                    self.assertEqual(done.returncode, 1, "built without a word")
                    self.assertRegex(done.stdout, r"p\.yus:\d+:\d+: internal error of the compiler \(a fault of YumiScript, not of your program\): .*(is read as|is written into|is taken for a value)")

    def test_the_programs_themselves(self):
        with tempfile.TemporaryDirectory(prefix="forms_") as folder:
            folder = Path(folder)
            for text, wanted in ((TRUTHS, "[true, true, 3] [false, false, 5]\n"), (FLOATS, None)):
                (folder / "p.yus").write_text(text)
                if wanted is None:
                    wanted = subprocess.run(["python3", ROOT / "yumiscript.py", "run", folder / "p.yus"], capture_output=True, text=True).stdout
                self.assertNotEqual(wanted, "")
                for flags in ([], ["--no-opt"], ["--check-elided"]):
                    self.assertEqual(run(SEED, "build", folder / "p.yus", "-o", folder / "p", "--profile=v3", *flags).returncode, 0)
                    self.assertEqual(run(folder / "p").stdout, wanted)


if __name__ == "__main__":
    unittest.main()

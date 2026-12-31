"""The compiler looks a second time at where every value stands (selfhost/native/check_places.yus).  Here places.yus and the code generators are broken on purpose, one fault at a time,
and the broken compiler has to refuse to build instead of building a program with a wrong answer.  The first fault is the one that YumiScript 0.8.0 had."""
import os
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED = Path(os.environ.get("YUMIC", ROOT / "bootstrap" / "yumic-seed"))
# (in one line until 1.1; since then a whole chain of texts is made in one go and the parameter is read first, so the program would not come to the fault any more)
FIRST = 'fn html(text) { let begin = "<" + "b"; return begin + ">" + text }\nprint(html("k"))\n'
PLACES = "selfhost/native/places.yus"
# name -> (file, what stands there, what is put there); every one is a mistake that somebody could make
FAULTS = {
    "a parameter is there only behind the first instruction": (PLACES, "live.push([if x[0] == 0 { -1 } else { x[0] }, x[1], reg])", "live.push([x[0], x[1], reg])"),
    "a value read from a local stays in its register although the local is written before": (PLACES, "if change < 0 or ends.get(v) <= change {", "if true {"),
    "a local that lives around a loop is not kept to the end of the loop": (PLACES, "if start < l[0] and end >= l[0] and end < l[1] {", "if false {"),
    "two uses of a register may overlap by one": (PLACES, "if x[0] <= last and first <= x[1] { return true }", "if x[0] < last - 1 and first < x[1] - 1 { return true }"),
    "one call in the life of a value does not count": (PLACES, "calls_upto.get(end - 1) - calls_upto.get(start) > 0", "calls_upto.get(end - 1) - calls_upto.get(start) > 1"),
    "a place in the frame is used again too early": (PLACES, "var place = first_free(start)", "var place = if spills > 0 { 0 } else { -1 }"),
    "a call behind the function forgets one register": (PLACES, "    caller_now = kept\n    return regs", "    caller_now = kept\n    if len(regs) > 1 { return regs[1:] }\n    return regs"),
    "a function does not save a register that belongs to its caller": (PLACES, "    return spills\n}\n\n// the places of the locals", "    callee_used = callee_used[1:]\n    return spills\n}\n\n// the places of the locals"),
    "a runtime function is taken for one that is expanded without a call": (PLACES, "collections.contains(inline_calls, ins[2]) or is_cold(ins)", 'collections.contains(inline_calls, ins[2]) or ins[2] == "rt_len" or is_cold(ins)'),
}


def run(*words, cwd=ROOT):
    return subprocess.run([str(w) for w in words], cwd=cwd, capture_output=True, text=True, timeout=1200)


@unittest.skipUnless(SEED.is_file(), "NOT MEASURED: no compiler")
class CheckPlaces(unittest.TestCase):
    def broken(self, folder, file, old, new):
        shutil.copytree(ROOT / "selfhost", folder / "selfhost")
        text = (folder / file).read_text()
        self.assertEqual(text.count(old), 1, "the fault does not fit the source any more: " + old)
        (folder / file).write_text(text.replace(old, new))
        made = run(SEED, "build", folder / "selfhost/yumic.yus", "-o", folder / "yumic", "--profile=v3")
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        return folder / "yumic"

    def test_every_fault_is_found(self):
        """a compiler with the fault refuses the compiler itself, for both kinds of processor"""
        def one(fault):
            with tempfile.TemporaryDirectory(prefix="places_") as name:
                folder = Path(name)
                compiler = self.broken(folder, *FAULTS[fault])
                out = []
                for target in ("x86_64-linux", "aarch64-linux"):
                    done = run(compiler, "build", ROOT / "selfhost/yumic.yus", "-o", folder / "out", "--profile=v3", "--target=" + target)
                    out.append((target, done.returncode, done.stdout + done.stderr))
                return out
        with ThreadPoolExecutor(3) as pool:
            for fault, answers in zip(FAULTS, pool.map(one, FAULTS)):
                for target, code, text in answers:
                    with self.subTest(fault=fault, target=target):
                        self.assertNotEqual(code, 0, "built without a word")
                        self.assertIn("internal error of the compiler (a fault of YumiScript, not of your program): f_", text)

    def test_the_program_of_0_8_0(self):
        fault = FAULTS["a parameter is there only behind the first instruction"]
        with tempfile.TemporaryDirectory(prefix="places_") as name:
            folder = Path(name)
            source = folder / "p.yus"
            source.write_text(FIRST)
            done = run(self.broken(folder, *fault), "build", source, "-o", folder / "p", "--profile=v3")
            self.assertNotEqual(done.returncode, 0)
            self.assertRegex(done.stdout + done.stderr, r"p\.yus:1:\d+: internal error of the compiler \(a fault of YumiScript, not of your program\): f_u0_html, block 0, position \d+ \(load\): local 0 is not in register \d+ any more")
            self.assertEqual(run(SEED, "build", source, "-o", folder / "p", "--profile=v3").returncode, 0)
            self.assertEqual(run(folder / "p").stdout, "<b>k\n")


if __name__ == "__main__":
    unittest.main()

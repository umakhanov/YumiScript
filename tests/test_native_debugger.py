"""`yumiscript debug` of a program that has to be built (docs/PLAN_NATIVE_DEBUGGER.md): stops, variables, the calls, breakpoints, a site; and nothing of it in an ordinary build.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest -v test_native_debugger     (YUMI_TEST_EXE names a finished `yumiscript`)"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

YUMIC = os.environ.get("YUMIC", str(ROOT / "bootstrap" / "yumic-seed"))
QEMU = os.environ.get("YUMI_QEMU_AARCH64") or shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
PROGRAM = '''import std.secrets as secrets
class Ball(x: float, _inside = 7) {
    fn move(by) {
        self.x = self.x + by
        return self.x
    }
}
enum Level { low, high }
fn total(items) {
    var sum = 0
    for i, n in items {
        let twice = n * 2
        if twice > 2 { sum += twice } else {
            sum -= 1
        }
    }
    return sum
}
let ball = Ball(1)
let names = {"a": [1, 2], "b": null}
let key = secrets.secret("hidden words")
var t = total([1, 2, 3])
ball.move(2.5)
let level = Level.high
let add = fn(k) => k + t
fn outer(a) {
    var n = a
    let inner = fn(b) {
        n = n + b
        return n
    }
    inner(1)
    return inner(2)
}
print(t, ball.x, add(1), outer(5))
while t > 7 { t = t - 1 }
print("end")
'''
BRANCHES = '''class User(name, friend = null) {}
enum Color { Red, Blue }
fn look(day, user) {
    match day {
        case 1, 2 if user != null {
            let who = user.friend?.name ?? "nobody"
            return who
        }
        case int {
            let short = user?.name
            return short
        }
    }
    return "?"
}
let ann = User("Ann")
print(look(2, User("Bob", ann)))
print(look(2, null))
for color in Color {
    let text = color.name
    print(text)
}
let all = {"a": 1} + {"b": 2}
print(all)
'''
OUTPUT = "9 3.5 10 8\nend\n"


class NativeDebugger(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="debug_")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def build(self, text, *options, name="p"):
        source = self.folder / (name + ".yus")
        source.write_text(text, encoding="utf-8")
        done = subprocess.run([YUMIC, "build", str(source), "-o", str(self.folder / name), "--profile=v3", "--absolute-paths", *options], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return self.folder / name

    def talk(self, exe, *commands, machine=False, before=()):
        env = {"PATH": "/usr/bin:/bin", **({"YUMI_DEBUG_MACHINE": "word:"} if machine else {})}
        done = subprocess.run([*map(str, before), str(exe)], input="\n".join(commands) + "\n", capture_output=True, text=True, timeout=60, env=env)
        return done

    def asked(self, exe, *commands, **more):
        """the answers of the machine protocol, and what the program printed"""
        done = self.talk(exe, *commands, machine=True, **more)
        lines = done.stdout.split("\n")
        return [json.loads(line[6:]) for line in lines if line.startswith("\x1eword:")], "\n".join(line for line in lines if not line.startswith("\x1eword:")), done

    def lines(self, answers):
        return [a["line"] for a in answers if "stop" in a]

    def test_steps(self):
        exe = self.build(PROGRAM, "--debug")
        answers, printed, done = self.asked(exe, *["next"] * 7, "step", "continue")
        self.assertEqual(self.lines(answers), [1, 19, 20, 21, 22, 23, 24, 25, 35])
        self.assertEqual((printed, done.returncode), (OUTPUT, 0))
        # into a function, over the loop, out again
        answers, printed, done = self.asked(exe, "b 22", "c", "d 22", *["s"] * 12, "out", "c")
        self.assertEqual(self.lines(answers), [1, 22, 10, 11, 12, 13, 14, 11, 12, 13, 11, 12, 13, 11, 23])
        self.assertEqual(printed, OUTPUT)

    def test_variables_of_every_function_on_the_way(self):
        exe = self.build(PROGRAM, "--debug")
        targets = [((), exe)]
        if QEMU:
            targets.append(((QEMU,), self.build(PROGRAM, "--debug", "--target=aarch64-linux", name="arm")))
        for before, program in targets:
            with self.subTest(ARM64=bool(before)):
                answers, _, _ = self.asked(program, "b 13", "c", "c", "vars", "vars 1", 'look [0, "ball"]', 'look [0, "names", 0]', 'look [0, "key"]', "stack", "q", before=before)
                here, outside, ball, names, key, stack = answers[3:]
                values = {v["name"]: v["value"] for v in here["vars"]}
                self.assertEqual({k: values[k] for k in ("twice", "n", "i", "sum", "items")}, {"twice": "4", "n": "2", "i": "1", "sum": "-1", "items": "[1, 2, 3]"})
                self.assertEqual({v["name"]: v["kind"] for v in outside["vars"]}, {"ball": "Ball", "names": "map", "key": "Secret"}, "what stands below is not there yet")
                self.assertEqual([(v["name"], v["value"]) for v in ball["vars"]], [("x", "1.0"), ("_inside", "7")])
                self.assertEqual([v["value"] for v in names["vars"]], ["1", "2"])
                self.assertEqual(key["vars"], [], "a Secret stays one")
                self.assertEqual([(f["name"], f["line"]) for f in stack["stack"]], [("total", 13), ("<main>", 22)])

    def test_branches_with_several_values_and_null(self):
        """it stops inside of `case 1, 2 if ...`, at a line with `?.` and `??`, and in a loop over an enum; the names it made for itself are not shown"""
        exe = self.build(BRANCHES, "--debug")
        answers, printed, _ = self.asked(exe, "b 6", "b 11", "b 21", "c", "vars", "n", "vars", "c", "vars", "c", "vars", "d 21", "c")
        self.assertEqual(self.lines(answers), [16, 6, 7, 11, 21])
        shown = [{v["name"]: v["value"] for v in a["vars"] if v["kind"] != "User"} for a in answers if "vars" in a]
        self.assertEqual(shown, [{"day": "2"}, {"who": '"Ann"', "day": "2"}, {"short": "null", "user": "null", "day": "2"}, {"text": '"Red"', "color": "Color.Red"}])
        self.assertEqual(printed, "Ann\nnull\nRed\nBlue\n{a: 1, b: 2}\n")

    def test_every_line_once(self):
        """`match` stands in one line and is one stop, however it is told apart inside"""
        text = 'fn kind(x) {\n    match x {\n        case 1 { return "one" }\n        case 2, 3 { return "few" }\n    }\n    return "many"\n}\nprint(kind(1))\nlet a, b = 1, 2\nprint(a + b)\n'
        exe = self.build(text, "--debug")
        answers, printed, _ = self.asked(exe, *["s"] * 8)
        self.assertEqual(self.lines(answers), [8, 2, 3, 9, 10])
        self.assertEqual(printed, "one\n3\n")

    def test_for_a_person(self):
        exe = self.build(PROGRAM, "--debug")
        done = self.talk(exe, "break 29", "breaks", "continue", "locals", "bt", "print n", "print names[\"a\"][1]", "p ball.x", "p key", "p ball.y", "p 1 + 2", "p nope", "p level", "b 999", "what", "q")
        self.assertEqual(done.returncode, 130)
        self.assertIn(str(self.folder / "p.yus") + ":29", done.stdout)
        for text in ("b = 1\n", "n = 5\n", "#0 <lambda> ", ":29\n#1 outer ", "(yumiscript) 5\n", "(yumiscript) 2\n", "(yumiscript) 3.5\n", "(yumiscript) <Secret>\n", "(yumiscript) Level.high\n"):
            self.assertIn(text, done.stdout)
        self.assertNotIn("hidden words", done.stdout + done.stderr)
        for text in (":29  n = n + b\n", "Ball has no field y", "print takes a variable", "unknown name: nope", "no statement on line 999", "step | next | out"):
            self.assertIn(text, done.stderr)

    def test_the_program_does_the_same(self):
        """stopped at every statement, with the collector at work, and left alone"""
        for name in ("whole_for_float", "classes_json", "classes_super", "float_locals", "structs_are_values", "between", "match_several", "null_index", "null_ways", "join_maps", "ways_together"):
            with self.subTest(program=name):
                shutil.copytree(ROOT / "tests/fixtures/other_file_types", self.folder / "other_file_types", dirs_exist_ok=True)
                exe = self.build((ROOT / "tests/fixtures" / (name + ".yus")).read_text(encoding="utf-8"), "--debug", name=name)
                expected = (ROOT / "tests/fixtures" / (name + ".txt")).read_text(encoding="utf-8")
                for commands in (["c"], ["s"] * 4000 + ["c"]):
                    self.assertEqual(self.asked(exe, *commands, before=("env", "YUMI_GC_STRESS=7", "YUMI_HEAP_CHECK=1"))[1], expected)

    def test_an_ordinary_build_has_nothing_of_it(self):
        plain = self.build(PROGRAM).read_bytes()
        self.build(PROGRAM, "--debug")
        self.assertEqual(self.build(PROGRAM).read_bytes(), plain)
        for word in (b"YUMI_DEBUG", b"unknown name: ", b"(yumiscript) "):
            self.assertNotIn(word, plain)
        self.assertIn(b"YUMI_DEBUG", self.build(PROGRAM, "--debug").read_bytes())

    def test_values_are_no_commands_for_the_terminal(self):
        exe = self.build('let sent = "a\\x1b[2Jb\\u009bc\\n\\td"\nprint("end")\n', "--debug")
        done = self.talk(exe, "s", "locals", "p sent", "c")
        self.assertNotIn("\x1b", done.stdout + done.stderr)
        self.assertNotIn("\x9b", done.stdout + done.stderr)
        self.assertEqual(done.stdout.count("a?[2Jb?c\n\td"), 2)

    def test_a_site(self):
        """`yumiscript debug` builds the program by itself; the site is there for this computer only and waits while it is stopped"""
        source = self.folder / "site.yus"
        source.write_text('import std.web as web\nlet app = web.app()\nfn page() {\n    let name = "Ann"\n    return web.text("hi " + name)\n}\nweb.get(app, "/", page)\nweb.serve(app, 0)\n')
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "TMPDIR", "YUMI_YUMIC", "YUMI_VM")}
        process = subprocess.Popen([*native_cli.native(), "debug", str(source)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        self.addCleanup(process.stdout.close)
        said = []
        threading.Thread(target=lambda: said.extend(iter(lambda: process.stdout.read(1), "")), daemon=True).start()

        def wait(pattern):
            for _ in range(600):
                if found := re.search(pattern, "".join(said)):
                    return found
                time.sleep(0.05)
            self.fail("no %s in %s" % (pattern, "".join(said)))

        def send(text):
            process.stdin.write(text)
            process.stdin.flush()
        try:
            send("b 5\nc\n")
            port = wait(r"http://127\.0\.0\.1:(\d+)")[1]
            wait("can be reached from this computer only. While the program stands, every visitor waits")
            answer = []
            visitor = threading.Thread(target=lambda: answer.append(urllib.request.urlopen("http://127.0.0.1:%s/" % port, timeout=30).read()))
            visitor.start()
            wait(r'site\.yus:5  return web\.text')
            self.assertEqual(answer, [])
            send("print name\nbt\nc\n")
            visitor.join(20)
            self.assertEqual(answer, [b"hi Ann"])
            wait(r"\(yumiscript\) Ann\n")
            wait("#0 page ")
        finally:
            process.kill()
            process.stdin.close()
            process.wait(10)


if __name__ == "__main__":
    unittest.main()

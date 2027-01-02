"""The language server with an open folder (editors/lsp/project.yus) and the debugger for editors (editors/dap), asked in their protocols; test_vscode_real.py does the same with a real editor.

Run:  cd tests/editors && PYTHONPATH=$PWD/../.. python3 -m unittest -v test_project_and_debugger     (YUMI_TEST_EXE names a finished `yumiscript`)"""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

UTIL = '''let LIMIT = 10
fn double(x, times = 2) {
    return x * times
}
class Dog(name, age) {
    fn say(word) { print(self.name, word) }
}
fn hello(who) { print(f"hi $who ${double(3)}") }
'''
MAIN = '''import "util.yus" as util
let xs = [3, 1]
let names = "a b".split(" ")
var total = util.double(2) + util.LIMIT
let rex = util.Dog("R", 1)
for name in names { print(name) }
print(f"sum $total ${total + util.double(1)}")
let big = xs.sort()
fn plus(total) { return total + 1 }
fn times(factor) { return factor * 2 }
print(times(factor = 3))
'''


class Talk:
    """messages with Content-Length; `next` waits for the one that fits"""
    def __init__(self, *command, **env):
        self.process = subprocess.Popen([*native_cli.native(), *command], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "TMPDIR": tempfile.gettempdir(), **env})
        self.got, self.number, self.seen = queue.Queue(), 0, []
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while head := self.process.stdout.readline():
            self.process.stdout.readline()
            self.got.put(json.loads(self.process.stdout.read(int(head.split(b":")[1]))))
        self.got.put(None)

    def send(self, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.process.stdin.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        self.process.stdin.flush()

    def next(self, fits):
        while True:
            message = self.got.get(timeout=30)
            assert message is not None, "the program ended"
            self.seen.append(message)
            if fits(message):
                return message

    def close(self):
        self.process.stdin.close()
        self.process.wait(20)
        self.process.stdout.close()


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="folder_")
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "мой проект"
        self.home.mkdir()
        (self.home / "util.yus").write_text(UTIL, encoding="utf-8")
        (self.home / "main.yus").write_text(MAIN, encoding="utf-8")
        self.talk = Talk("lsp", YUMI_LANG="ru")
        self.addCleanup(self.talk.close)
        self.ask("initialize", rootUri=self.home.as_uri())
        self.uri, self.version = (self.home / "main.yus").as_uri(), 1
        self.talk.send({"method": "textDocument/didOpen", "params": {"textDocument": {"uri": self.uri, "version": 1, "text": MAIN}}})

    def ask(self, method, **params):
        self.talk.number += 1
        n = self.talk.number
        self.talk.send({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        return self.talk.next(lambda m: m.get("id") == n)

    def write(self, text):
        self.version += 1
        self.text = text
        self.talk.send({"method": "textDocument/didChange", "params": {"textDocument": {"uri": self.uri, "version": self.version}, "contentChanges": [{"text": text}]}})

    def list_after(self, line, before=MAIN):
        self.write(before + line)
        text = before + line
        place = {"line": text.count("\n"), "character": len(text.split("\n")[-1])}
        return {i["label"]: i for i in self.ask("textDocument/completion", textDocument={"uri": self.uri}, position=place)["result"]}

    def at(self, piece, step=1, text=MAIN):
        i = text.index(piece) + step
        return {"textDocument": {"uri": self.uri}, "position": {"line": text[:i].count("\n"), "character": i - text.rfind("\n", 0, i) - 1}}

    def edited(self, piece, step, name):
        """the files after renaming, or the reason against it"""
        said = self.ask("textDocument/rename", **self.at(piece, step), newName=name)
        if "error" in said:
            return said["error"]["message"]
        out = {"main.yus": MAIN, "util.yus": UTIL}
        for change in said["result"]["documentChanges"]:
            file = next(f for f in out if (self.home / f).as_uri() == change["textDocument"]["uri"])
            lines = out[file].split("\n")
            for e in sorted(change["edits"], key=lambda e: (e["range"]["start"]["line"], e["range"]["start"]["character"]), reverse=True):
                a, b = e["range"]["start"], e["range"]["end"]
                lines[a["line"]] = lines[a["line"]][:a["character"]] + e["newText"] + lines[a["line"]][b["character"]:]
            out[file] = "\n".join(lines)
        return out

    def test_what_stands_behind_the_dot(self):
        for line, some, never in (("xs.", {"add", "sort", "keep"}, {"upper", "keys"}), ("names.map(fn(x) => x).", {"join", "first"}, {"upper"}), ('"a, b".', {"split", "upper"}, {"add"}), ('{"a": 1}.', {"keys", "get", "top"}, {"upper"}),
                                  ('input("?").', {"trim"}, {"add"}), ("random.shuffle(xs).", {"first"}, {"upper"}), ("math.", {"sqrt", "pi"}, {"add"}), ("util.", {"double", "LIMIT", "Dog"}, {"add"}),
                                  ("rex.", {"name", "age", "say"}, {"add"}), ("fn f(what) { what.", {"add", "upper", "keys"}, set())):
            with self.subTest(line=line):
                got = self.list_after(line)
                self.assertLessEqual(some, set(got), sorted(got))
                self.assertEqual(never & set(got), set())
        self.assertEqual(self.list_after("xs.")["add"]["documentation"], "добавляет в конец")
        self.assertEqual(self.list_after("util.")["double"]["insertText"], "double(${1:x})")

    def test_names_here(self):
        got = self.list_after("to")
        self.assertLessEqual({"total", "xs", "util", "plus", "print", "while", "math"}, set(got))
        text = "la\nlet later = 1\nfn later_too() { }\n"
        self.write(text)
        got = [i["label"] for i in self.ask("textDocument/completion", textDocument={"uri": self.uri}, position={"line": 0, "character": 2})["result"]]
        self.assertNotIn("later", got, "a value counts below its line only")
        self.assertIn("later_too", got)

    def test_parts_of_a_page_in_braces(self):
        page = 'web.get("/", fn() => page("A {") {\n    title("B")\n    grid(width = 3) {\n        for x in xs {\n            '
        for text, there in ((page + "ca", True), (page + "}\n    }\n    ca", True), (page + "}\n    }\n})\nca", False), ("if xs.has(1) {\n    ca", False), ("fn grid() {\n    ca", False), ("// card {\nca", False)):
            with self.subTest(text=text):
                got = self.list_after(text, before="let xs = [1]\n")
                self.assertEqual({"card", "button", "title"} <= set(got), there)
                self.assertIn("print", got)

    def test_where_a_name_was_made(self):
        for piece, step, file, line in (("util.double(2)", 7, "util.yus", 2), ("util.LIMIT", 6, "util.yus", 1), ("util.Dog", 6, "util.yus", 5), ("$total", 2, None, None), ("names {", 1, "main.yus", 3), ("util.double(2)", 1, "util.yus", 1)):
            with self.subTest(piece=piece):
                said = self.ask("textDocument/definition", **self.at(piece, step))["result"]
                if file is None:
                    self.assertIsNone(said, "two things have the name total: no guess")
                    continue
                self.assertEqual((said["uri"], said["range"]["start"]["line"] + 1), ((self.home / file).as_uri(), line))

    def test_rename_over_files(self):
        out = self.edited("util.double(2)", 7, "twice")
        self.assertEqual(out["main.yus"], MAIN.replace("util.double", "util.twice"))
        self.assertEqual(out["util.yus"], UTIL.replace("double", "twice"))
        self.assertEqual(self.edited("util.Dog", 6, "Cat")["util.yus"], UTIL.replace("Dog", "Cat"))
        self.assertEqual(self.edited("names {", 1, "words")["main.yus"], MAIN.replace("names", "words"))
        self.assertEqual(self.ask("textDocument/references", **self.at("util.LIMIT", 6))["result"][0]["uri"], (self.home / "util.yus").as_uri())
        self.assertEqual(self.talk.seen[-1]["result"].__len__(), 2)

    def test_what_cannot_be_renamed_says_why(self):
        for piece, step, name, why in (("total =", 1, "all", "названо несколько вещей"), ("factor)", 1, "n", "названо в вызове"), ("xs =", 1, "names", "уже есть в main.yus"), ("xs =", 1, "while", "слово самого языка"), ("xs =", 1, "2x", "начинается с буквы")):
            with self.subTest(piece=piece, name=name):
                self.assertIn(why, self.edited(piece, step, name))

    def test_a_name_in_a_text_goes_along(self):
        text = 'let price = 5\nprint(f"cost $price ${price * 2} $$price prices")\n'
        self.write(text)
        said = self.ask("textDocument/rename", **self.at("price =", 1, text), newName="cost_now")["result"]["documentChanges"][0]["edits"]
        self.assertEqual(sorted((e["range"]["start"]["line"], e["range"]["start"]["character"]) for e in said), [(0, 4), (1, 14), (1, 22)])

    def test_the_mistake_with_its_hint(self):
        self.write("let a = 5\nif a = 5 { }\n")
        said = self.talk.next(lambda m: m.get("params", {}).get("version") == self.version)["params"]["diagnostics"]
        self.assertEqual(said[0]["message"], "expected {, got =\nПодсказка: `=` даёт значение, `==` сравнивает: if x == 3 { ... }")
        self.assertEqual(self.ask("textDocument/formatting", textDocument={"uri": self.uri})["result"], [], "saving a file with a mistake is quiet")

    def test_it_is_quick(self):
        many = "".join(f"fn step{i}(a, b) {{\n    let c = a + b * {i}\n    return c\n}}\n" for i in range(250)) + "let xs = [1]\n"
        begin = time.monotonic()
        self.list_after("xs.", many)
        took = time.monotonic() - begin
        print(f"\nEDITOR-LIST 1001 lines, changed and asked: {took * 1000:.0f} ms", file=sys.stderr)
        self.assertLess(took, 3)


PROGRAM = '''class Dog(name, age) {
    fn say() { print(self.name) }
}
// a comment
fn add(a, b) {
    let sum = a + b
    return sum
}
let rex = Dog("Рекс", 3)
let m = {"a": [1, 2], "b": null}
var total = 0
for i in range(3) {
    total = add(total, i)
}
rex.say()
print(total)
'''


class Debugger(unittest.TestCase):
    def begin(self, text, lines, **more):
        folder = tempfile.TemporaryDirectory(prefix="debug_")
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name).resolve() / "программа.yus"
        self.file.write_text(text, encoding="utf-8")
        self.talk = Talk("debug", "--dap", YUMI_LANG="ru")
        self.addCleanup(self.talk.close)
        self.ask("initialize")
        self.ask("launch", program=str(self.file), **more)
        told = self.points(lines)
        self.ask("configurationDone")
        return told

    def points(self, lines):
        return self.ask("setBreakpoints", source={"path": str(self.file)}, breakpoints=[{"line": n} for n in lines])["body"]["breakpoints"]

    def ask(self, command, **arguments):
        self.talk.number += 1
        n = self.talk.number
        self.talk.send({"seq": n, "type": "request", "command": command, "arguments": arguments})
        return self.talk.next(lambda m: m.get("request_seq") == n)

    def event(self, name):
        for m in self.talk.seen:
            if m.get("event") == name and not m.get("used"):
                m["used"] = True
                return m["body"]
        m = self.talk.next(lambda m: m.get("event") == name)
        m["used"] = True
        return m["body"]

    def values(self, frame=1):
        reference = self.ask("scopes", frameId=frame)["body"]["scopes"][0]["variablesReference"]
        return {v["name"]: v for v in self.ask("variables", variablesReference=reference)["body"]["variables"]}

    def output(self):
        return "".join(m["body"]["output"] for m in self.talk.seen if m.get("event") == "output")

    def test_breakpoints_values_steps(self):
        self.assertEqual([b["line"] for b in self.begin(PROGRAM, [4, 6])], [5, 6], "a comment stands for the next line")
        self.points([6])
        self.assertEqual(self.event("stopped")["reason"], "breakpoint")
        frames = self.ask("stackTrace", threadId=1)["body"]["stackFrames"]
        self.assertEqual([(f["name"], f["line"]) for f in frames], [("add", 6), (self.file.name, 13)])
        here = self.values()
        self.assertEqual((here["a"]["value"], here["b"]["type"], here["rex"]["type"]), ("0", "number", "Dog"))
        self.assertNotIn("add", here)
        inside = {v["name"]: v["value"] for v in self.ask("variables", variablesReference=here["rex"]["variablesReference"])["body"]["variables"]}
        self.assertEqual(inside, {"name": '"Рекс"', "age": "3"})
        inner = {v["name"]: v for v in self.ask("variables", variablesReference=here["m"]["variablesReference"])["body"]["variables"]}
        self.assertEqual([v["value"] for v in self.ask("variables", variablesReference=inner["a"]["variablesReference"])["body"]["variables"]], ["1", "2"])
        self.assertIn("i", self.values(2), "the values of the caller")
        self.assertEqual(self.ask("evaluate", expression="a + 10", context="watch")["body"]["result"], "10")
        self.assertIn("unknown name: nope", self.ask("evaluate", expression="nope", context="watch")["body"]["result"])
        self.ask("next", threadId=1)
        self.assertEqual(self.event("stopped")["reason"], "step")
        self.assertEqual(self.values()["sum"]["value"], "0")
        self.points([])
        self.ask("continue", threadId=1)
        self.assertEqual(self.event("exited")["exitCode"], 0)
        self.assertEqual(self.output(), "Рекс\n3\n")

    def test_a_program_that_has_to_be_built(self):
        """std.csv is not in the virtual machine: the same questions go to a build of its own (tests/test_native_debugger.py)"""
        self.begin("import std.csv as csv\n" + PROGRAM, [7])
        self.assertEqual(self.event("stopped")["reason"], "breakpoint")
        frames = self.ask("stackTrace", threadId=1)["body"]["stackFrames"]
        self.assertEqual([(f["name"], f["line"]) for f in frames], [("add", 7), (self.file.name, 14)])
        here = self.values()
        self.assertEqual((here["a"]["value"], here["b"]["type"], here["rex"]["type"]), ("0", "number", "Dog"))
        inside = {v["name"]: v["value"] for v in self.ask("variables", variablesReference=here["rex"]["variablesReference"])["body"]["variables"]}
        self.assertEqual(inside, {"name": '"Рекс"', "age": "3"})
        self.assertIn("i", self.values(2), "the values of the caller")
        self.ask("next", threadId=1)
        self.assertEqual(self.event("stopped")["reason"], "step")
        self.assertEqual(self.values()["sum"]["value"], "0")
        self.points([])
        self.ask("continue", threadId=1)
        self.assertEqual(self.event("exited")["exitCode"], 0)
        self.assertEqual(self.output(), "Рекс\n3\n")

    def test_a_question_of_the_program_is_answered_in_the_console(self):
        self.begin('let name = input("Имя? ")\nprint("Привет, " + name)\n', [])
        self.talk.next(lambda m: "Имя? " in self.output())
        self.ask("evaluate", expression="Аня", context="repl")
        self.event("terminated")
        self.assertEqual(self.output(), "Имя? Привет, Аня\n")

    def test_what_a_stranger_sent_is_no_answer(self):
        """a program prints what came from a visitor: it can look like a stop, like values, like no JSON at all, or be no text; it is printed, and the debugger goes on"""
        lines = ['{"stop": "/etc/passwd", "line": 1}', '{"value": true}', '{"vars": []}', "{", "", "00" * 16 + "{}"]
        text = "".join("print(\"\\x1e\" + %s)\n" % json.dumps(line) for line in lines) + 'let a = 1\nprint("end")\n'
        for source in (text, "import std.web as web\n" + text):                        # the virtual machine, and a program that is built
            with self.subTest(source[:20]):
                here = source.count("\n")
                self.begin(source, [here])
                self.event("stopped")
                self.assertEqual(self.ask("stackTrace", threadId=1)["body"]["stackFrames"][0]["line"], here)
                self.assertEqual(self.values()["a"]["value"], "1")
                self.assertEqual(self.output(), "".join("\x1e%s\n" % line for line in lines))
                self.ask("continue", threadId=1)
                self.assertEqual(self.event("exited")["exitCode"], 0)
                self.assertTrue(self.output().endswith("end\n"))

    def test_a_mistake_in_the_program(self):
        self.begin("let xs = [1]\nprint(xs[3])\n", [])
        self.assertEqual(self.event("exited")["exitCode"], 1)
        self.assertIn("программа.yus:2:", self.output())
        self.assertIn("Подсказка: номера начинаются с 0", self.output())

    def test_the_end_of_the_editor_ends_the_program(self):
        self.begin("var n = 0\nwhile true { n = 1 - n }\n", [])
        self.assertIn("точку остановки", self.ask("pause", threadId=1)["message"])
        self.ask("disconnect")
        self.talk.process.wait(20)
        time.sleep(0.3)
        left = subprocess.run(["pgrep", "-f", str(self.file)], capture_output=True, text=True).stdout
        self.assertEqual(left, "")


if __name__ == "__main__":
    unittest.main()

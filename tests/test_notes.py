"""Notes about lines that run and do something else than they seem to (selfhost/hints.yus notes_in, selfhost/notes.yus): the programs of a beginner get them, ordinary programs and
the programs of this repository do not, and `yumiscript run`, `yumiscript lint` and the language server show the same ones.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_notes
"""
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import native_cli

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap" / "yumic-seed"
DRIVER = '''import "%s/selfhost/hints.yus" as hints
for source in json.parse(files.read_text(cli.args()[0])) { print(json.encode(hints.notes_in(source.split("\\n")))) }
'''

# program -> [line, column, a piece of the note]
NOTED = {
    "let n = 7 // 2\nprint(n)": [[1, 11, "a div b"]],
    "let b = 2\nlet half = 7 // b": [[2, 14, "a div b"]],
    "fn half(a, b) { return a // b\n}": [[1, 26, "a div b"]],
    "let xs = [1]\nlet b = 2\nlet half = len(xs) // b": [[3, 20, "a div b"]],
    "let rows = [[\"a\", 1], [\"b\", 2]]\nfor name, count in rows { print(name, count) }": [[2, 1, "for name, count in m"]],
    "for name, size in [[\"a\", 1]] { print(name, size) }": [[1, 1, "let a, b = size"]],
    "let m = {\"a\": 1}\nfor name, size in m.items() { print(name, size) }": [[2, 1, "for name, size in m"]],
    "let m = {\"a\": 1}\nfor name, size in m.items().sort(key = fn(p) => p[1])[:3] { print(name, size) }": [[2, 1, "for name, size in m"]],
    "var rows = []\nfor i in range(3) { rows.add([i, i * i]) }\nfor low, high in rows { print(low, high) }": [[3, 1, "for low, high in m"]],
    "var words = [\"b\", \"a\"]\nwords.sort()\nprint(words)": [[2, 1, "words = words.sort("]],
    "let xs = [1, 2]\nprint(xs.keep(fn(x) { x > 1 }))": [[2, 15, "fn(x) => ..."]],
    "let xs = [1, 2]\nprint(xs.map(fn(x) { print(x) }))": [[2, 14, "return"]],
    "let xs = [1, 2]\nprint(xs.sort(key = fn(x) { let y = -x }))": [[2, 21, "fn(x) => ..."]],
    "let add = fn(a, b) { a + b }\nprint(add(1, 2))": [[1, 11, "fn(a, b) => ..."]],
    "fn add(a, b) { a + b }\nprint(add(1, 2))": [[1, 16, "Keep it with let, or print it"]],
    "let a = 1\na + 1": [[2, 1, "Keep it with let, or print it"]],
    "var x = 1\nx == 2": [[2, 1, "write one ="]],
    "var x = 1\nx > 2": [[2, 1, "Use it in an if, or print it"]],
    "let x = 1\n-x": [[2, 1, "Keep it"]],
    "class Box(n) { fn show() { self.n + 1 } }": [[1, 28, "Keep it"]],
    "print(f\"{1 + 1}\")": [[1, 7, "${1 + 1}"]],
    "let xs = [1]\nprint(f\"{len(xs)} items, {xs[0]}\")": [[2, 7, "${len(xs)}"], [2, 7, "${xs[0]}"]],
    "print(f\"root { math.sqrt(4) }\")": [[1, 7, "${math.sqrt(4)}"]],
}

SILENT = [
    # a remark at the side is no division: two spaces before it, more than one word, or a word that is no number known here
    "let workers = 3\nlet most = 256        // workers\nprint(most, workers)",
    "let enemies = [1]\nlet speed = 5 // enemies\nprint(speed, enemies)",
    "let speed = 5 // enemies\nlet enemies = 3\nprint(speed, enemies)",
    "let enemies = 3\nlet speed = 5 // enemies and friends\nprint(speed, enemies)",
    "fn len_of(size) {\n    let most = 9 // size\n    return most + size\n}\nprint(len_of(1))",
    "let n = 7  // the number of days", "let DAY = 86400  // 60 * 60 * 24", "let V = 65536 // 1.0.0", "let xs = [1]\nprint(len(xs))  // it is one", "let n = 7 // TODO", "let count = 3  // count of files",
    "for i, pair in [[1, 2]] { print(i, pair) }", "for first, pair in [[1, 2]] { print(pair[0]) }", "for x, pair in [[1, 2]] { let a, b = pair }", "for x, y in [1, 2] { print(x, y) }", "let m = {\"a\": [1, 2]}\nfor name, pair in m { print(name, pair) }", "for name, xs in [[1, 2]] { for x in xs { print(name, x) } }",
    "var rows = [[1, 2]]\nrows.add([1, 2, 3])\nfor a, b in rows { print(a, b) }", "var rows = [[1, 2]]\nrows = [1]\nfor a, b in rows { print(a, b) }", "let m = {\"a\": 1}\nfor name, n in m.top(3) { print(name, n) }",
    "var xs = [1]\nxs.add(2)\nxs.remove(0)", "var xs = [1]\nxs = xs.sort()", "class A() { fn sort() { print(1) } }\nlet a = A()\na.sort()", "try { \"a\" + 1 } catch e { print(e) }", "let ok = true\nok and print(1)", "fn f() { return 1 }\nf()",
    "ui.run(\"x\", fn() { ui.text(\"a\") })", "let xs = [2, 1]\nprint(xs.sort(key = fn(x) { return -x }))", "let xs = [1]\nprint(xs.keep(fn(x) { if x > 1 { return true } }))", "import \"other.yus\" as other\nprint(other.make().keep(fn(x) { print(x) }))",
    "print(f\"a { color: red }\")", "print(f\"{{ name }}\")", "print(f\"x{2,3}\")", "print(f\"x{3}\")", "print(f\"{}\")", "print(f\"{name}\")", "let name = 1\nprint(f\"${name + 1}\")", "print(f\"{a, b}\")", "print(f\"body{margin:0}\")", "print(f\"{other + 1}\")", "let n = 1\nlet s = \"for f in *; do n=$n; done\"",
]

# files of the repository that do on purpose what a note is about, or show it to a reader
JUSTIFIED = {"examples/native/v2/range_for.yus", "examples/native/v3/scalars.yus", "tests/platform/programs/a64_strings.yus", "selfhost/vm/corpus/s7_classes.yus", "tests/fixtures/for_pairs.yus", "tests/fixtures/text_expressions.yus",
             "selfhost/hints.yus", "selfhost/hints_foreign.yus", "selfhost/std/_values.yus",
             "tests/fixtures/deep_calls.yus",                       # a `finally` that has to do something and change nothing
             "tests/fixtures/structs_are_values.yus",               # "${a}" beside f"${a}": the plain text stays as it is
             "tests/fixtures/text_lines.yus",                       # `$name` in a text over several lines without an f
             "tests/g2_programs/test_net7_release_repro.yus"}       # a piece of a shell command


class Notes(unittest.TestCase):
    maxDiff = 3000

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="yumiscript-notes-")
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(os.path.realpath(tmp.name))
        (cls.dir / "driver.yus").write_text(DRIVER % os.path.relpath(ROOT, cls.dir), encoding="utf-8")
        done = subprocess.run([str(SEED), "build", str(cls.dir / "driver.yus"), "-o", str(cls.dir / "driver"), "--profile=v3"], capture_output=True, text=True, timeout=900)
        assert done.returncode == 0, done.stdout + done.stderr

    def notes(self, sources):
        (self.dir / "given.json").write_text(json.dumps(sources), encoding="utf-8")
        done = subprocess.run([str(self.dir / "driver"), str(self.dir / "given.json")], capture_output=True, text=True, timeout=900)
        self.assertEqual(done.returncode, 0, done.stderr[-1000:])
        out = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual(len(out), len(sources))
        return out

    def test_what_is_noted(self):
        for (source, want), got in zip(NOTED.items(), self.notes(list(NOTED))):
            self.assertEqual([n[:2] for n in got], [w[:2] for w in want], (source, got))
            for note, piece in zip(got, want):
                self.assertIn(piece[2], note[2], source)

    def test_ordinary_programs_are_left_alone(self):
        for source, got in zip(SILENT, self.notes(SILENT)):
            self.assertEqual(got, [], source)

    def test_what_stands_in_a_text_over_lines_is_no_program(self):
        source = 'let n = 7\nlet page = f"""\n    <a href="https://example.com/$n">agent 007</a>\n    let x = 7 // 2\n    it\'s 010\n    """\nprint(page)\nlet bad = 7 // n\nprint("""a""" + "b", 08)\n'
        self.assertEqual([one[:2] for one in self.notes([source])[0]], [[8, 13], [9, 22]])

    def test_the_programs_of_the_repository(self):
        listed = subprocess.run(["git", "ls-files", "*.yus"], cwd=ROOT, capture_output=True, text=True).stdout.split() or [str(p.relative_to(ROOT)) for p in ROOT.rglob("*.yus")]
        files = {}
        for name in listed:
            if name not in JUSTIFIED and (ROOT / name).stat().st_size < 200000:
                try:
                    files[name] = (ROOT / name).read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    pass
        self.assertGreater(len(files), 300)
        # in parts: all programs together are more than the 8 MiB that files.read_text takes
        found = {}
        names = list(files)
        for part in range(0, len(names), 300):
            some = names[part:part + 300]
            found.update({name: got for name, got in zip(some, self.notes([files[n] for n in some])) if got})
        self.assertEqual(found, {})

    def test_run_lint_and_the_language_server_say_the_same(self):
        source = "let xs = [3, 1]\nprint(xs.keep(fn(x) { x > 1 }))\nprint(f\"{1 + 1}\")\nlet n = 7 // 2\n"
        (self.dir / "main.yus").write_text(source, encoding="utf-8")
        want = [tuple(n) for n in self.notes([source])[0]]
        self.assertEqual(len(want), 3)
        yumiscript = native_cli.native()
        for command in ("run", "lint", "check"):
            told = {hints: subprocess.run([*yumiscript, command, "main.yus"], cwd=self.dir, capture_output=True, text=True, timeout=200, env={"PATH": "/usr/bin:/bin", "YUMI_HINTS": hints, "TMPDIR": str(self.dir)}) for hints in "01"}
            said = [(int(a), int(b), c) for a, b, c in re.findall(r"main\.yus:(\d+):(\d+): note: (.*)", told["1"].stderr)]
            # `lint` and `check` say the braces as W302, in the same words and at the same place, and not a second time as a note
            warned = [(int(a), int(b), c) for a, b, c in re.findall(r"main\.yus:(\d+):(\d+): W302 (.*)", told["1"].stdout)]
            self.assertEqual((sorted(said + warned), len(warned)), (want, 0 if command == "run" else 1), command)
            self.assertEqual((told["1"].returncode, told["1"].stdout, told["0"].stderr), (1 if command == "lint" else 0, told["0"].stdout, ""), command)
        frames = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, {"jsonrpc": "2.0", "method": "initialized", "params": {}},
                  {"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {"uri": "file:///main.yus", "languageId": "yumiscript", "version": 1, "text": source}}},
                  {"jsonrpc": "2.0", "id": 2, "method": "shutdown"}, {"jsonrpc": "2.0", "method": "exit"}]
        sent = b"".join(b"Content-Length: %d\r\n\r\n%s" % (len(b), b) for b in (json.dumps(f).encode() for f in frames))
        answer = subprocess.run([*yumiscript, "lsp"], input=sent, capture_output=True, cwd=self.dir, timeout=200, env={"PATH": "/usr/bin:/bin", "TMPDIR": str(self.dir)}).stdout.decode()
        shown = [d for part in re.split(r"Content-Length: \d+\r\n\r\n", answer) if "publishDiagnostics" in part for d in json.loads(part)["params"]["diagnostics"]]
        self.assertEqual(sorted((d["range"]["start"]["line"] + 1, d["range"]["start"]["character"] + 1, d["message"]) for d in shown), want)
        self.assertEqual(sorted((d["severity"], d["code"]) for d in shown), [(2, "W302"), (2, "note"), (2, "note")])


if __name__ == "__main__":
    unittest.main()

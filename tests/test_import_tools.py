"""The tools and the short forms (docs/yep/YEP-0010 ... 0014): editor (LSP), formatter, documents, lint, the web build and a session with modules that are imported without `as` or not at all.
Both implementations are asked: the Python reference (yumiscript.py) and the tools written in YumiScript, built from this tree.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_import_tools
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = os.environ.get("YUMIC", str(ROOT / "bootstrap/yumic-seed"))
SOURCE = '''import std.json, std.files as f
import std.path
/// how many
let count = 3
let low, high = [1, 2]
var xs = [1]
xs.add(count)
fn show(x) { return math.sqrt(x * 1.0) }
print(json.encode(xs), f.exists("/"), path.name("/a/b"), show(4), if low < high { "ok" } else { "no" }, xs[0:1], f"${count:03}")
'''


class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        built = subprocess.run([SEED, "build", ROOT / "selfhost/cli/edit.yus", "-o", cls.dir / "edit", "--profile=v3"], capture_output=True, text=True)
        if built.returncode: raise RuntimeError(built.stdout + built.stderr)
        cls.tools = {"reference": [sys.executable, str(ROOT / "yumiscript.py")], "YumiScript": [str(cls.dir / "edit")]}

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def each(self, *argv, text=SOURCE, code=0):
        """what every tool prints for the file, once they agree"""
        path = self.dir / "forms.yus"
        answers = []
        for name, tool in self.tools.items():
            path.write_text(text)
            done = subprocess.run([*tool, *argv, str(path)], capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(done.returncode, code, name + done.stdout + done.stderr)
            answers.append((done.stdout, path.read_text()))
        self.assertEqual(answers[0], answers[1])
        return answers[0]

    def test_document(self):
        text, _ = self.each("doc")
        self.assertEqual([line for line in text.splitlines() if line.startswith("## ")],
                         ["## `json`", "## `f`", "## `path`", "## `count: int`", "## `low`", "## `high`", "## `xs`", "## `fn show(x)`"])      # `math` is not written as an import, hidden names are not shown

    def test_formatter(self):
        self.assertEqual(self.each("fmt")[1], SOURCE)
        messy = "if true {\nlet a,b=1,2\nprint(if a<b {\na\n} else {\nb\n})\n}\n"
        neat = self.each("fmt", text=messy)[1]
        self.assertEqual(self.each("fmt", text=neat)[1], neat)
        self.assertIn("    let a,b=1,2", neat)

    def test_lint(self):
        text, _ = self.each("lint", text='let name = 1\nprint(f"{name} {other} {{name}} $name ${name}", "{name}")\n', code=1)
        self.assertEqual(text.count("W302"), 1, text)
        self.assertIn(":2:7: W302 `{name}` stays as it is in this text. The value is written with a dollar: $name or ${name}", text)

    def test_editor(self):
        uri = (self.dir / "forms.yus").as_uri()
        def message(**fields):
            body = json.dumps({"jsonrpc": "2.0", **fields})
            return f"Content-Length: {len(body.encode())}\r\n\r\n{body}"
        def at(line, column): return {"textDocument": {"uri": uri}, "position": {"line": line, "character": column}}
        asked = [message(id=1, method="initialize", params={}),
                 message(method="textDocument/didOpen", params={"textDocument": {"uri": uri, "languageId": "yumiscript", "version": 1, "text": SOURCE}}),
                 message(id=3, method="textDocument/definition", params=at(8, SOURCE.splitlines()[8].index("json"))),
                 message(id=4, method="textDocument/definition", params=at(8, SOURCE.splitlines()[8].index("low"))),
                 message(id=5, method="textDocument/hover", params=at(7, SOURCE.splitlines()[7].index("math"))),
                 message(id=6, method="shutdown"), message(method="exit")]
        answers = []
        for name, tool in self.tools.items():
            done = subprocess.run([*tool, "lsp"], input="".join(asked).encode(), capture_output=True, timeout=60, cwd=ROOT)
            found = {}
            rest = done.stdout
            while rest:
                head, _, rest = rest.partition(b"\r\n\r\n")
                size = int(head.split(b":")[1].split(b"\r")[0])
                got = json.loads(rest[:size])
                rest = rest[size:]
                found[got.get("id") or got["method"]] = got.get("result", got.get("params"))
            self.assertEqual(found["textDocument/publishDiagnostics"]["diagnostics"], [], name)
            answers.append(found)
            for number, line, column in ((3, 0, 11), (4, 4, 4)):
                place = found[number][0] if isinstance(found[number], list) else found[number]
                self.assertEqual(place["range"]["start"], {"line": line, "character": column}, name)
        self.assertEqual(answers[0][5], answers[1][5])

    def test_session(self):
        """names of earlier lines are the session's own, also when a standard module has the same name"""
        lines = "let math = 5\nmath + 1\nprint(math + 1)\nprint(json.encode([1]))\nprint(json.encode([2]))\nvar xs = [1]\nxs.add(2)\nprint(xs)\n"
        vm = self.dir / "vm"
        built = subprocess.run([SEED, "build", ROOT / "selfhost/vm/yumiscript_vm.yus", "-o", vm, "--profile=v3"], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        for tool in ([sys.executable, str(ROOT / "yumiscript.py"), "repl"], [str(vm), "--repl"]):
            done = subprocess.run(tool, input=lines, capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual((done.stdout, done.stderr), ("6\n[1]\n[2]\n[1, 2]\n", ""), tool)


if __name__ == "__main__":
    unittest.main()

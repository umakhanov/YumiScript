"""Two hooks for the library: `selfhost/std/_more_NAME.yus` (functions of a runtime module std.NAME that are written in YumiScript) and the hidden module std._fn.

Run:  cd tests && PYTHONPATH=$PWD/.. python3 -m unittest test_std_hooks
The first is tested with a compiler built from a copy of this tree that has two such files added (about 20 s)."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_native_closures import ClosureCase

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "bootstrap/yumic-seed"
MORE_FILES = '''// more functions of std.files (a test file)
import std.files as files
import std.json as json

let MARK = "/"

/// every file below a folder whose name ends with `ending`
fn walk(folder, ending = "") {
    var out = []
    for name in files.list(folder) {
        let path = folder + MARK + name
        var inside = false
        try {
            files.list(path)
            inside = true
        } catch e { inside = false }
        if inside { out = out + walk(path, ending) } else if name[len(name) - len(ending)] == ending[0] { out = out + [path] }
    }
    return out
}
fn read_text(path, start, count) { return files.read_text(path)[start] + str(count) }
fn both(path) { return json.encode(walk(path, "t"), 2) }
fn _hidden() { return 1 }
'''
MORE_JSON = '''fn encode(value, indent) { return "indented by " + str(indent) }
'''
USES = '''import std.files as files
import std.json as json
fn inner() {
    import std.files as again
    return again.walk("d", ending = "t")
}
files.mkdir("d/e")
files.write_text("d/a.txt", "abc")
files.write_text("d/e/b.txt", "x")
files.write_text("d/e/c.md", "x")
print(files.walk("d", "t"))
print(inner(), files.walk(ending = "d", folder = "d"))
let w = files.walk
print(w("d", "d"))
print(files.read_text("d/a.txt"), files.read_text("d/a.txt", 0, 7))
print(json.encode([1]), json.encode([1], 2), files.both("d"))
'''
EXPECTED = '''[d/a.txt, d/e/b.txt]
[d/a.txt, d/e/b.txt] [d/e/c.md]
[d/e/c.md]
abc a7
[1] indented by 2 indented by 2
'''


class MoreFiles(ClosureCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tree = Path(tempfile.mkdtemp(prefix="yumiscript-more-"))
        cls.addClassCleanup(shutil.rmtree, cls.tree, True)
        for name in ("selfhost", "ecosystem", "tests/manifests/std_reference.json"):
            source, target = ROOT / name, cls.tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, target) if source.is_dir() else shutil.copy(source, target)
        (cls.tree / "selfhost/std/_more_files.yus").write_text(MORE_FILES)
        (cls.tree / "selfhost/std/_more_json.yus").write_text(MORE_JSON)
        for source, name in (("build/gen_rt_bundle.yus", "bundle"), ("build/gen_std_names.yus", "names")):
            subprocess.run([SEED, "build", ROOT / "selfhost" / source, "-o", cls.tree / name, "--profile=v3"], check=True, capture_output=True)
            subprocess.run([cls.tree / name], check=True, cwd=cls.tree, capture_output=True)
        cls.compiler = cls.tree / "yumic"
        subprocess.run([SEED, "build", cls.tree / "selfhost/yumic.yus", "-o", cls.compiler, "--profile=v3"], check=True, capture_output=True)

    def compiled(self, text, name, compiler=None):
        source, out = self.tmp / (name + ".yus"), self.tmp / name
        source.write_text(text)
        done = subprocess.run([str(compiler or self.compiler), "build", str(source), "-o", str(out), "--profile=v3"], capture_output=True, text=True)
        return out, done.stdout + done.stderr

    def test_functions_of_the_added_files(self):
        out, said = self.compiled(USES, "uses")
        self.assertEqual(said, "")
        for env in ({}, {"YUMI_GC_STRESS": "3", "YUMI_HEAP_CHECK": "1"}):
            folder = tempfile.mkdtemp(dir=self.tmp)
            done = subprocess.run([str(out)], capture_output=True, text=True, cwd=folder, env=env, timeout=60)
            self.assertEqual((done.stdout, done.stderr), (EXPECTED, ""))
        self.assertIn("read_text expects at most 2 arguments", self.compiled(USES, "old", SEED)[1], "the seed has no such files")

    def test_a_program_without_them_has_the_same_bytes(self):
        for name, text in (("table", 'import std.files as files\nimport std.json as json\nprint(files.exists("x"), json.encode([1, {"a": 2}]))\n'), ("compiler", (ROOT / "selfhost/lex_main.yus").read_text())):
            text = text.replace('import "lexer.yus"', 'import "%s"' % (os.path.relpath(ROOT / "selfhost/lexer.yus", self.tmp)))
            a, b = self.compiled(text, name)[0].read_bytes(), self.compiled(text, name, SEED)[0].read_bytes()
            self.assertEqual(a, b, name)

    def test_yumiscript_run_builds_the_program_natively(self):
        tools = {}
        for source, name in (("selfhost/cli/yumiscript.yus", "yumiscript"), ("selfhost/vm/yumiscript_vm.yus", "yumiscript-vm")):
            tools[name] = self.tmp / name
            subprocess.run([self.compiler, "build", self.tree / source, "-o", tools[name], "--profile=v3"], check=True, capture_output=True)
        env = {"YUMI_VM": str(tools["yumiscript-vm"]), "YUMI_YUMIC": str(self.compiler), "PATH": "/usr/bin:/bin", "TMPDIR": str(self.tmp)}
        folder = Path(tempfile.mkdtemp(dir=self.tmp))
        (folder / "uses.yus").write_text(USES)
        (folder / "main.yus").write_text('import "uses.yus" as uses\nprint("main")\n')
        (folder / "fn.yus").write_text("import std._fn as fns\nprint(fns.params(fn(a: int) => a).map(fn(row) => row[:3]))\n")
        for name, expected in (("uses", EXPECTED), ("main", EXPECTED + "main\n"), ("fn", "[[a, int, true]]\n")):
            done = subprocess.run([str(tools["yumiscript"]), "run", name + ".yus"], capture_output=True, text=True, cwd=folder, env=env, timeout=120)
            self.assertEqual((done.stdout, done.stderr), (expected, ""), name)

    def test_names_and_errors(self):
        path = self.tmp / "names.yus"
        path.write_text('import std.files as files\nprint(files.walk("d"), files.nothing("d"))\nprint(files._hidden())\n')
        said = subprocess.run([str(self.compiler), "check", str(path)], capture_output=True, text=True).stdout
        self.assertIn("E104 unknown member of std.files: nothing", said)
        self.assertNotIn("walk", said)
        for text in ('files.nothing("d")', "files.write_text(1)"):
            program = "import std.files as files\nlet a = files.walk(\"d\", \"t\")\n%s\n" % text
            self.assertEqual(self.compiled(program, "wrong")[1], self.compiled(program.replace('files.walk("d", "t")', "1"), "wrong", SEED)[1], text)


# (the fourth word of a row, the number of the class of a parameter, is for a native program only: std._cls)
FUNCTIONS = '''import std._fn as fns
class Point(x, y) { fn move(dx: int, dy = 0) { return dx } }
fn plain(a, b: int, c: str? = null, d: list[map[str, int]] = [], e: int | str | null = 1, f: Point? = null, g: int | null = 2) { return a }
fn none() {}
fn outer(n: float) {
    fn inner(k: tuple[int], m = n) { return k }
    return inner
}
for f in [plain, none, outer, outer(1.5), fn(x) => x, fn(x: bool, y: set[str] = @{"a"}) { return y }] { print(fns.params(f).map(fn(row) => row[:3])) }
print(plain(1, 2), outer(2.0)((1,)))
for bad in [5, "text", null, [plain], Point(1, 2)] {
    try { print(fns.params(bad)) } catch e { print("ERR", e) }
}
fn local() {
    import std._fn as again
    return again.params(local)
}
print(local())
'''


class FunctionParameters(ClosureCase):
    def test_reference_and_native(self):
        done = self.same(FUNCTIONS, "fn_params")
        self.assertEqual(done.stdout.splitlines()[0], "[[a, null, true], [b, int, true], [c, str?, false], [d, list[map[str, int]], false], [e, int | str | null, false], [f, Point?, false], [g, int?, false]]")
        self.assertEqual(done.stdout.count("value is not callable"), 5)

    def test_bytecode_of_the_reference(self):
        source, code = self.snippet(FUNCTIONS, "fn_params"), self.tmp / "fn.ybc"
        subprocess.run([SEED, "compile", source, "-o", code], check=True, capture_output=True)
        run = [subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(p)], capture_output=True, text=True).stdout for p in (source, code)]
        self.assertEqual(run[0], run[1])

    def test_the_types_cost_nothing_without_the_import(self):
        text = "fn f(a: map[str, int], b: list[bool]) { return a }\nlet g = f\nprint(g({}, []))\nlet h = fn(x: map[int, bool]) => x\nprint(h({}))\n"
        binary = self.build_v3(self.snippet(text, "types"), "types").read_bytes()
        self.assertNotIn(b"\x02map[str", binary)
        self.assertIn(b"\x02map[str", self.build_v3(self.snippet("import std._fn as fns\n" + text, "typed"), "typed").read_bytes())


if __name__ == "__main__":
    unittest.main()

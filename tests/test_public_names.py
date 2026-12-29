"""docs/PUBLIC_NAMES.txt: the names that 1.x promises to keep, against this tree (scripts/public_names.py), and what the comparison calls a broken promise.

Red after a change?  A name of the list is gone or takes its arguments in another way: programs of others break.  Make it work in the old way too; the list is not the place to change.
Before the freeze the first line says DRAFT, then `python3 scripts/public_names.py --write` takes the list again.
Run:  cd tests && PYTHONPATH=.. python3 -m unittest test_public_names"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import public_names as names  # noqa: E402

PROMISED = "function std.x.send(server, to, text = \"\", files = [1, 2])"


def said(now, promised=PROMISED):
    return names.broken([promised], {names.parsed(now)[1]: now} if now else {})


class PublicNames(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.there = names.now()
        cls.text = names.LIST.read_text(encoding="utf-8")

    def test_the_promise_is_kept(self):
        self.assertEqual(names.broken(names.lines_of(self.text), self.there), [])

    def test_the_draft_is_the_tree(self):
        if not self.text.startswith(names.HEAD):
            self.skipTest("the list is frozen: new names are added with --write --new")
        self.assertIn(names.asked_of(self.there), (ROOT / "selfhost/checker_library.yus").read_text(encoding="utf-8"), "python3 scripts/public_names.py --write")
        self.assertEqual(names.signatures_of(self.there), (ROOT / "selfhost/signatures.yus").read_text(encoding="utf-8"), "python3 scripts/public_names.py --write")
        self.assertEqual(names.lines_of(self.text), sorted(self.there.values(), key=lambda line: names.parsed(line)[1]), "python3 scripts/public_names.py --write")

    def test_what_is_a_break(self):
        self.assertEqual(said(PROMISED), [])
        self.assertEqual(said('function std.x.send(server, to, text = "", files = [1, 2], html = "")'), [])
        self.assertEqual(said(None), ["std.x.send is gone"])
        self.assertEqual(said('function std.x.send(to, server, text = "", files = [1, 2])'), ["std.x.send: argument 1 was server, now it is to", "std.x.send: argument 2 was to, now it is server"])
        self.assertEqual(said("function std.x.send(server, to)"), ["std.x.send no longer takes text", "std.x.send no longer takes files"])
        self.assertEqual(said('function std.x.send(server, to, text, files = [1, 2])'), ["std.x.send: text could be left out"])
        self.assertEqual(said('function std.x.send(server, to, text = "-", files = [1, 2])'), ['std.x.send: text was "" when it was left out, now it is "-"'])
        self.assertEqual(said('function std.x.send(server, to, text = "", files = [1, 2], who)'), ["std.x.send needs who now"])
        self.assertEqual(said("class std.x.send"), ["std.x.send was a function, now it is a class"])
        self.assertEqual(said("runtime std.x.len(b)", "runtime std.x.len(a)"), [])          # taken by place only
        self.assertEqual(said("runtime std.x.len(a, b)", "runtime std.x.len(a)"), ["std.x.len needs b now"])

    def test_the_source_is_read_right(self):
        found = names.of_module("m", 'import "a.yus" as a\nlet open = 1\nfn _inner(x) { }\nfn f(a: int, b = "x, (y", c = [1, {"k": 2}]) { return a }   // fn no(z)\n'
                                'class Box(n, _p) {\n    fn show(wide = false) { return 1 }\n    fn _own() { }\n}\nclass _Own(n) { }\nenum Color { red }\n')
        self.assertEqual(found, {"std.m.f": 'function std.m.f(a: int, b = "x, (y", c = [1, {"k": 2}])', "std.m.Box": "class std.m.Box",
                                 "std.m.Box.show": "method std.m.Box.show(wide = false)", "std.m.Color": "enum std.m.Color"})

    def test_every_open_name_of_the_library_is_in_the_list(self):
        known = names.tables()[0]
        missing = []
        for module, members in known.items():
            if module.startswith("_") or module in names.NOT_PROMISED:
                continue
            text = "\n".join((names.STD / f).read_text(encoding="utf-8") for f in (module + ".yus", "_more_" + module + ".yus") if (names.STD / f).exists())
            inner = set(re.findall(r"(?m)^import .* as (\w+)\s*$", text)) | set(re.findall(r"(?m)^(?:let|var)\s+(\w+)", text))
            missing += [f"{module}.{name}" for name in members if f"std.{module}.{name}" not in self.there and name not in inner]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()

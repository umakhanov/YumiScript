"""A program or a project of the time when the language was called Mantos: `yumiscript` says in one sentence what to rename and runs nothing under the old name;
`yumiscript migrate-name FOLDER` shows the new names and writes them only with --write."""
import tempfile
import unittest
from pathlib import Path

import test_hints_yumiscript as built
from test_cli_help import setUpModule, tearDownModule  # noqa: F401  the tools of this tree


class OldName(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "p/src").mkdir(parents=True)
        (self.dir / "a.mnts").write_text('print("a")\n')
        (self.dir / "b.yus").write_text('import "a.mnts" as a\n')
        (self.dir / "go.sh").write_text("MANTOS_PORT=1 mantos run a.mnts\n# a mantos is no mantos-ray\n")
        (self.dir / "p/mantos.toml").write_text('[package]\nname = "p"\nversion = "0.1.0"\nentry = "src/main.mnts"\n')
        (self.dir / "p/src/main.mnts").write_text('print("p")\n')

    def ask(self, *args, folder="."):
        return built.run(args, self.dir / folder)

    def names(self):
        return sorted(p.relative_to(self.dir).as_posix() for p in self.dir.rglob("*") if p.is_file())

    def test_one_sentence(self):
        for args in (("run", "a.mnts"), ("a.mnts",), ("check", "a.mnts"), ("build", "a.mnts")):
            code, out, err = self.ask(*args)
            self.assertEqual((code, out), (1, ""), args)
            self.assertIn("rename it to a.yus", err)
        for command in ("run", "check", "test", "build", "deploy", "add"):
            code, out, err = self.ask(command, folder="p")
            self.assertEqual((code, out), (1, ""), command)
            self.assertIn("yumiscript migrate-name .", err)

    def test_migrate(self):
        before = self.names()
        code, out, err = self.ask("migrate-name", ".")
        self.assertEqual((code, err, self.names()), (0, "", before))
        self.assertIn("5 would change", out)
        code, out, err = self.ask("migrate-name", "--write", ".")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.names(), ["a.yus", "b.yus", "go.sh", "p/src/main.yus", "p/yumiscript.toml"])
        self.assertEqual((self.dir / "go.sh").read_text(), "YUMI_PORT=1 yumiscript run a.yus\n# a mantos is no mantos-ray\n")
        self.assertEqual(self.ask("run", "b.yus")[:2], (0, "a\n"))
        self.assertEqual(self.ask("run", folder="p")[:2], (0, "p\n"))
        self.assertIn("nothing has an old name", self.ask("migrate-name", ".")[1])

    def test_nothing_is_overwritten(self):
        (self.dir / "a.yus").write_text("print(2)\n")
        code, out, err = self.ask("migrate-name", "--write", ".")
        self.assertEqual(code, 1)
        self.assertIn("is there already", err)
        self.assertTrue((self.dir / "a.mnts").exists() and (self.dir / "p/mantos.toml").exists())


if __name__ == "__main__":
    unittest.main()

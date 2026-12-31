"""Documentation that cannot lie: every YumiScript block of the Markdown pages is checked (rules: doc_blocks.py).

Run:  python3 -m unittest discover -s tests/docs -t tests/docs -v      (from the repository root)

* every ```yumiscript block runs (or is explicitly marked check / fragment / error) with the Python reference, and the
  complete programs also build with the native compiler (bootstrap/yumic-seed, or YUMIC=path) and print the same text;
* NATIVE_GAPS lists the blocks that the reference runs but the native compiler does not handle yet: real compiler gaps,
  documented here with the observed reason.  The test fails if a block listed there starts to work ("fixed: delete
  the entry") or fails differently;
* the table of STANDARD_LIBRARY.md may not name an export that the reference does not have.
"""
import os
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import doc_blocks  # noqa: E402

# block id -> substring of the first line of what the native compiler says (exit code 1 or 3)
NATIVE_GAPS = {}

POSITION = re.compile(r"[^\s:]+\.yus:\d+:\d+: ")


def run(cmd, cwd, timeout=60):
    p = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=str(cwd),
                       env={"PATH": os.environ.get("PATH", ""), "HOME": str(cwd), "PYTHONDONTWRITEBYTECODE": "1"})
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def reference(*args, cwd):
    return run([sys.executable, str(ROOT / "yumiscript.py")] + list(args), cwd)


def compiler():
    c = os.environ.get("YUMIC")
    return c if c else str(ROOT / "bootstrap" / "yumic-seed")


def parses(text):
    from yumiscript_core.frontend import Parser
    try:
        Parser(text, "block.yus").program()
        return True
    except Exception:
        return False


class BlockRules(unittest.TestCase):
    def test_there_are_blocks(self):
        yumiscript = [b for b in doc_blocks.all_blocks() if b.is_yumiscript]
        self.assertGreaterEqual(len(yumiscript), 7, "the extraction found too few YumiScript blocks: %s" % [b.id for b in yumiscript])

    def test_info_strings_are_valid(self):
        bad = [(b.id, p) for b in doc_blocks.all_blocks() for p in b.problems]
        self.assertEqual(bad, [])

    def test_untagged_blocks_that_are_yumiscript_programs_are_tagged(self):
        """a block without a tag that parses as a program with statements must say ```yumiscript (or ```text)"""
        bad = [b.id for b in doc_blocks.all_blocks()
               if b.tag == "" and doc_blocks.CODE_WORD.search(b.text) and parses(b.text)]
        self.assertEqual(bad, [], "untagged block(s) that look like YumiScript: tag them ```yumiscript [check|fragment|error], or ```text")

    def test_every_fragment_parses(self):
        for b in doc_blocks.all_blocks():
            if b.is_yumiscript and b.mode == "fragment":
                with self.subTest(block=b.id):
                    self.assertTrue(parses(b.text), "fragment does not parse: " + b.id)


class BlocksRun(unittest.TestCase):
    def test_pages_run_and_build(self):
        pages = {}
        for b in doc_blocks.all_blocks():
            if b.is_yumiscript:
                pages.setdefault(b.doc, []).append(b)
        self.assertTrue(pages)
        for doc, items in sorted(pages.items()):
            with tempfile.TemporaryDirectory(prefix="docblocks_") as d:
                work = Path(d)
                for n, b in enumerate(items):
                    with self.subTest(block=b.id, mode=b.mode):
                        self.one(b, work, n)

    def one(self, b, work, n):
        name = b.file or "block%d.yus" % n
        src = work / name
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(b.text, encoding="utf-8")
        if b.mode == "fragment":
            return
        if b.mode == "error":
            rc, out, err = reference("check", name, cwd=work)
            self.assertNotEqual(rc, 0, "the block is documented as an error but `yumiscript check` accepts it: " + b.id)
            return
        if b.mode == "check":
            rc, out, err = reference("check", name, cwd=work)
            self.assertEqual(rc, 0, "yumiscript check refuses %s: %s%s" % (b.id, out, err))
            return
        if b.mode == "native":
            for command in ([compiler(), "check", name], [compiler(), "build", name, "-o", str(work / (name + ".elf")), "--profile=v3"]):
                rc, out, err = run(command, work, timeout=120)
                self.assertEqual(rc, 0, "%s refuses %s: %s%s" % (command[1], b.id, out, err))
            if b.expect is not None:
                rc, out, err = run([str(work / (name + ".elf"))], work, timeout=120)
                self.assertEqual((rc, out), (0, b.expect + "\n"), b.id + err)
            return
        rc, ref_out, err = reference("run", name, cwd=work)
        self.assertEqual(rc, 0, "yumiscript run fails on %s: %s" % (b.id, err[:400]))
        if b.expect is not None:
            self.assertEqual(ref_out[:-1] if ref_out.endswith("\n") else ref_out, b.expect, "the page promises other output: " + b.id)
        exe = work / (name + ".elf")
        crc, cout, cerr = run([compiler(), "build", name, "-o", str(exe), "--profile=v3"], work, timeout=120)
        gap = NATIVE_GAPS.get(b.id)
        if crc != 0:
            first = (cerr + cout).strip().split("\n")[0] if (cerr + cout).strip() else ""
            self.assertIsNotNone(gap, "native compiler refuses %s (exit %s): %s  -> fix the page or add a NATIVE_GAPS entry" % (b.id, crc, first))
            self.assertIn(gap, first, "native compiler now fails differently on " + b.id)
            return
        self.assertIsNone(gap, "fixed: the native compiler now builds %s; delete it from NATIVE_GAPS" % b.id)
        nrc, nout, nerr = run([str(exe)], work)
        self.assertEqual((nrc, nout), (0, ref_out), "native output differs from the reference on " + b.id)


# (page, phrase that must stand on the page, command line, standard input, last non-empty output line that the phrase promises)
CLAIMS = [
    ("examples/recipes/README.md", "программа из двух файлов, печатает `80.0`", ["run", "examples/modules/main.yus"], "", "80.0"),
    ("examples/recipes/README.md", "`yumiscript run csv_total.yus` печатает 7", ["run", "examples/recipes/csv_total.yus"], "", "7"),
    ("examples/recipes/README.md", "`yumiscript run sqlite.yus` печатает YumiScript", ["run", "examples/recipes/sqlite.yus"], "", "YumiScript"),
    ("examples/recipes/README.md", "введите 8, знак / и 2, получится 4.0", ["run", "examples/calculator.yus"], "8\n/\n2\n", "4.0"),
]


class PromisedOutput(unittest.TestCase):
    def test_sentences_that_promise_an_output_are_true(self):
        for page, phrase, argv, stdin, expected in CLAIMS:
            with self.subTest(page=page, phrase=phrase):
                self.assertIn(phrase, (ROOT / page).read_text(encoding="utf-8"), "the sentence changed: update CLAIMS")
                with tempfile.TemporaryDirectory(prefix="docclaim_") as d:
                    p = subprocess.run([sys.executable, str(ROOT / "yumiscript.py")] + [str(ROOT / a) if a.startswith("examples/") else a for a in argv],
                                       input=stdin.encode(), capture_output=True, timeout=60, cwd=d,
                                       env={"PATH": os.environ.get("PATH", ""), "HOME": d, "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
                shown = [l for l in p.stdout.decode("utf-8").split("\n") if l.strip()]
                self.assertTrue(shown and shown[-1].endswith(expected), (shown[-3:], expected))


HISTORY = {"CHANGELOG.md", "HANDOFF.md", "DEVELOPMENT_STATUS.md"}
# files that the page tells the reader to create
CREATED_BY_THE_READER = {("TUTORIAL_RU.md", "tests/scenario.json"), ("TASKS.md", "tests/scenario.json"),
                       *(("docs/TUTORIAL_BOT_RU.md", "tests/" + name) for name in ("hello.json", "morning.json", "talk.json", "test_main.yus")),  # files of the project that the page makes
                       ("docs/history/TASKS_until_0.6.0-dev.2.md", "tests/scenario.json"),  # file of a generated project
                       ("docs/TUTORIAL_WEBAPP_RU.md", "tests/test_main.yus"), ("docs/TUTORIAL_WEBAPP_EN.md", "tests/test_main.yus")}  # made by `yumiscript init`, removed by the reader
REPO_PATH = re.compile(r"(?<![\w./-])((?:examples|scripts|tests|docs|ecosystem|bootstrap|editors|benchmarks|selfhost|yumiscript_core|native_runtime|platform|deploy)/[\w./+-]*[\w])")
COMMAND = re.compile(r"(?:^|\s)(?:python3 |py -3 )?yumiscript(?:\.py)? ([A-Za-z][\w-]*)(?![\w/.-])")


def prose_and_commands(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    return re.findall(r"`([^`\n]+)`", text) + [b.text for b in doc_blocks.blocks(rel) if b.tag in ("sh", "")]


class CommandsAndPaths(unittest.TestCase):
    def pages(self):
        for rel in doc_blocks.documents():
            s = str(rel)
            if s not in HISTORY and not s.startswith(("docs/FINDINGS", "docs/stages")):
                yield rel

    def test_commands_named_in_the_docs_exist(self):
        rc, out, err = reference("--help", cwd=ROOT)
        known = set(re.search(r"Commands: ([^\n]+)", out).group(1).split())
        self.assertIn("run", known)
        # commands that only the native `yumiscript` has and that every page may name; each must be a command of its source
        front = (ROOT / "selfhost" / "cli" / "yumiscript.yus").read_text(encoding="utf-8")
        for name in NATIVE_ONLY_COMMANDS:
            self.assertIn('"%s"' % name, front)
        known |= NATIVE_ONLY_COMMANDS
        bad = []
        for rel in self.pages():
            if str(rel) in NATIVE_COMMAND_PAGES:
                continue  # the page is generated and names commands that only the native `yumiscript` has (dist, help, ypm)
            for span in prose_and_commands(rel):
                for m in COMMAND.finditer(span):
                    if m.group(1) not in known:
                        bad.append((str(rel), span[:70]))
        self.assertEqual(bad, [], "`yumiscript <word>` where the word is not a command of `yumiscript --help`")

    def test_repository_paths_named_in_the_docs_exist(self):
        """a path (or the start of a file name, e.g. `tests/test_native_`) in a code span or shell block must exist"""
        bad = set()
        for rel in self.pages():
            for span in prose_and_commands(rel):
                for m in REPO_PATH.finditer(span):
                    path = m.group(1)
                    if (str(rel), path) in CREATED_BY_THE_READER or path.startswith(BUILD_OUTPUT_PREFIXES):
                        continue
                    if IN_SOURCE_ARCHIVE and release_excluded(path):
                        continue  # an internal file that the source archive leaves out (scripts/release.py EXCLUDED); in a git checkout it is checked
                    if IN_PUBLIC_COPY and path in NOT_PUBLISHED:
                        continue
                    p = ROOT / (path_today(path) if str(rel).startswith("docs/history/") else path)
                    if not (p.exists() or (p.parent.is_dir() and any(c.name.startswith(p.name) for c in p.parent.iterdir()))):
                        bad.add((str(rel), path))
        self.assertEqual(sorted(bad), [], "the page names a path that is not in the repository")


def path_today(path):
    """docs/history keeps the words of its time, when the language was called Mantos: the file must be there under its name of today"""
    for old, new in (("MANTOS", "YUMISCRIPT"), ("mantosc", "yumic"), ("mantos", "yumiscript"), (".mnts", ".yus"), ("mpm", "ypm"), ("mhp", "yhp")):
        path = path.replace(old, new)
    return path


# an unpacked source archive (scripts/release.py, `release zip`) has no .git and none of the internal files of scripts/release.py EXCLUDED
IN_SOURCE_ARCHIVE = not (ROOT / ".git").exists()
# the public repository has no governance/internal, and not these files (scripts/export_public.py takes them out), which the pages about security name; in the project's tree they must be there
IN_PUBLIC_COPY = not (ROOT / "governance/internal").exists()
NOT_PUBLISHED = {"scripts/export_public.py", "tests/security/test_long_input.py"}


def release_excluded(path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("release_for_docs", ROOT / "scripts" / "release.py")
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    return release.excluded(path) or release.excluded(path + "/")


# directories that exist only after a build (docs may name them as commands' outputs)
# generated page that deliberately names commands missing from the Python CLI (checked by scripts/cli_parity.py instead)
NATIVE_ONLY_COMMANDS = {"help", "api", "fix"}
NATIVE_COMMAND_PAGES = ("docs/CLI_PARITY.md",)
BUILD_OUTPUT_PREFIXES = ("native_runtime/target", "build/")


class StandardLibraryTable(unittest.TestCase):
    def test_every_exported_name_of_the_table_exists(self):
        from yumiscript_core import stdlib
        text = (ROOT / "STANDARD_LIBRARY.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| std\.(\w+) \| ([^|]+) \|", text, re.M)
        self.assertGreaterEqual(len(rows), 30)
        missing = {}
        for module, exports in rows:
            have = set(stdlib.get_module(module))
            gone = sorted({e.strip() for e in exports.split(",")} - have)
            if gone:
                missing[module] = gone
        self.assertEqual(missing, {}, "STANDARD_LIBRARY.md names exports that do not exist")

    def test_every_native_only_name_exists(self):
        """the lines `- native **std.NAME**: a, b` against the table that the native analyzer uses"""
        text = (ROOT / "STANDARD_LIBRARY.md").read_text(encoding="utf-8")
        members = json.loads(re.search(r"^let STD_MEMBERS = (.*)$", (ROOT / "selfhost/analyzer_std.yus").read_text(encoding="utf-8"), re.M).group(1))
        rows = re.findall(r"^- native \*\*std\.(\w+)\*\*: (.+)$", text, re.M)
        self.assertEqual([m for m, _ in rows], ["ui", "draw", "api", "grpc", "accounts", "site", "html", "chart", "qr", "video", "image", "email", "archive", "crypto", "clib", "secrets", "parallel", "web"])
        for module, names in rows:
            self.assertEqual(sorted({n.strip() for n in names.split(",")} - set(members[module])), [], module)

    def test_the_example_sentence_is_true(self):
        text = (ROOT / "STANDARD_LIBRARY.md").read_text(encoding="utf-8")
        self.assertIn("`print(math.sqrt(81))` печатает 9.0", text)
        with tempfile.TemporaryDirectory(prefix="docclaim_") as d:
            src = Path(d) / "p.yus"
            src.write_text("import std.math as math\nprint(math.sqrt(81))\n", encoding="utf-8")
            rc, out, err = reference("run", "p.yus", cwd=d)
        self.assertEqual((rc, out), (0, "9.0\n"), err)

    def test_documented_modules_exist(self):
        from yumiscript_core import stdlib
        text = (ROOT / "STANDARD_LIBRARY.md").read_text(encoding="utf-8")
        names = set(re.findall(r"std\.(\w+)", text))
        known = set(stdlib.MODULES) | {"web", "ui", "game", "ai", "telegram", "decimal", "tasks", "draw", "api", "grpc", "html", "chart", "qr", "video", "image", "email", "archive", "clib", "secrets", "parallel", "accounts", "site"}
        # names that appear as `std.module.member` in the prose are checked by the table test; here only the module part
        self.assertEqual(sorted(n for n in names if n not in known), [])


if __name__ == "__main__":
    unittest.main()

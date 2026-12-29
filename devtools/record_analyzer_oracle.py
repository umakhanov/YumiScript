"""Record fixed single-file analyzer cases from the independent Python oracle.

usage: python3 devtools/record_analyzer_oracle.py [--out FILE]   tests/manifests/analyzer_oracle.json (tests/g2_programs/test_analyzer_oracle.yus)
       python3 devtools/record_analyzer_oracle.py --more         tests/manifests/analyzer_oracle_more.json: the methods of test_selfhost_analyzer that analyzer_oracle.json
                                                                 does not hold (packages, templates, every issue code, yumic check); a second file because
                                                                 analyzer_oracle.json (5.9 MB) is near the 8 MiB read limit of std.files (tests/g2_programs/test_analyzer_oracle_more.yus)
       python3 devtools/record_analyzer_oracle.py --methods      tests/manifests/oracle_methods/analyzer.json: reference answers of test_analyzer_names, the `check` method of
                                                                 test_workflow and the editor method of test_delivery (devtools/oracle_analyzer_methods.py;
                                                                 replayed by tests/g2_programs/test_oracle_analyzer.yus)
"""
import argparse
import base64
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_selfhost_analyzer import BAD_SOURCES, CASES, Generator, SelfHostedAnalyzerModules, reference, reference_file, source_file


def record(pairs):
    return [{"case": name, "source": source, "issues": reference(source)} for name, source in pairs]


MODULE_METHODS = (
    "test_bom_module_and_no_break_space_match_the_reference",
    "test_invalid_utf8_messages_match_python_decoder",
    "test_backslash_and_drive_imports_match_the_reference",
    "test_module_fixtures_report_the_same_issues",
    "test_imports_are_not_read_without_a_module_path",
    "test_the_module_limit_of_128_files",
    "test_failed_imports_are_not_cached_and_do_not_use_up_the_limit",
    "test_generated_modules_and_callers",
    "test_bad_inputs_with_imports_and_lint",
    "test_lint_warnings",
    "test_lint_is_added_after_the_analysis_issues",
)


class ModuleRecording(SelfHostedAnalyzerModules):
    """Reuse the fixtures and Python-side assertions without launching a product."""

    def compare(self, path, label, imports=True, lint=False):
        root = path.parent
        entries = {}
        for file in sorted(root.rglob("*")):
            name = file.relative_to(root).as_posix()
            if file.is_symlink():
                raise ValueError(f"unhandled symlink in fixture {label}")
            entries[name] = None if file.is_dir() else base64.b64encode(file.read_bytes()).decode("ascii")
        issues = reference_file(path, imports, lint)
        portable = [[code, message.replace(str(root), "{CASE_DIR}"), line, col]
                    for code, message, line, col in issues]
        self.records.append({"case": label, "input": path.name, "entries": entries,
                             "imports": imports, "lint": lint, "issues": portable})
        return issues


def module_cases():
    result = {}
    with tempfile.TemporaryDirectory(prefix="yumiscript-analyzer-oracle-") as directory:
        ModuleRecording.base = Path(directory).resolve()
        ModuleRecording.counter = 0
        for name in MODULE_METHODS:
            recorder = ModuleRecording(name)
            recorder.records = []
            getattr(recorder, name)()
            if not recorder.records:
                raise ValueError(f"no recorded assertions for {name}")
            result[name] = recorder.records
    return result


MORE_METHODS = (
    "test_package_imports",
    "test_package_import_failures_in_order",
    "test_installed_package_importing_another_package",
    "test_every_template_project",
)


class TreeRecording(SelfHostedAnalyzerModules):
    """The whole case folder (the project, its lock, the package store) at every compare(): what the analyzer reads; issues with the folder as {CASE_DIR}"""

    def folder(self):
        path = super().folder()
        self.case_root = path
        return path

    def compare(self, path, label, imports=True, lint=False):
        root = self.case_root
        entries = {}
        for file in sorted(root.rglob("*")):
            name = file.relative_to(root).as_posix()
            if file.is_symlink():
                raise ValueError(f"unhandled symlink in fixture {label}: {name}")
            data = None if file.is_dir() else file.read_bytes()
            if data is not None and str(root).encode() in data:
                raise ValueError(f"the fixture {label} holds its own absolute path in {name}")
            entries[name] = None if data is None else base64.b64encode(data).decode("ascii")
        issues = reference_file(path, imports, lint)
        portable = [[code, message.replace(str(root), "{CASE_DIR}"), line, col] for code, message, line, col in issues]
        self.records.append({"case": str(label).replace(str(root), "{CASE_DIR}"), "input": path.relative_to(root).as_posix(), "entries": entries, "imports": imports, "lint": lint, "issues": portable})
        return issues


def check_cases():
    """the yumic check methods: the fixture and what the reference prints (SelfHostedAnalyzerModules.printed) with the folder as {CASE_DIR}"""
    from test_selfhost_analyzer import write_tree
    out = {}
    with tempfile.TemporaryDirectory(prefix="yumiscript-analyzer-check-") as directory:
        root = Path(directory).resolve()
        fixture = {"lib.yus": "fn add(a: int) { }\nlet x = 1 \n", "clean.yus": "let a = 1\n", "bad.yus": "import \"lib.yus\" as lib\nlib.add('x')\nlib.nope\nimport \"gone.yus\" as g\nlet s = 1 \n",
                   "syntax.yus": "let = 1\n"}
        write_tree(root / "a", fixture)
        printed = lambda path, imports=True, lint=False: SelfHostedAnalyzerModules.printed(path, imports, lint).replace(str(root / "a"), "{CASE_DIR}")
        rows = [{"name": name, "lint": lint, "out": printed(root / "a" / name, True, lint)} for name, lint in (("bad.yus", False), ("bad.yus", True), ("lib.yus", True), ("lib.yus", False), ("syntax.yus", False))]
        out["test_yumic_check_prints_what_the_reference_prints_and_exits_with_the_documented_codes"] = {
            "files": fixture, "clean": printed(root / "a" / "clean.yus"), "rows": rows, "several": printed(root / "a" / "bad.yus") + printed(root / "a" / "syntax.yus")}
        fixture = {"sub/lib.yus": "fn f(a: int) { }\n", "sub/main.yus": "import \"lib.yus\" as lib\nlib.f('x')\n", "elsewhere/keep": ""}
        write_tree(root / "b", fixture)
        out["test_yumic_check_resolves_imports_next_to_the_checked_file_not_the_working_directory"] = {
            "files": fixture, "out": SelfHostedAnalyzerModules.printed(root / "b" / "sub/main.yus").replace(str(root / "b"), "{CASE_DIR}")}
    return out


def issue_code_fixtures():
    """test_every_issue_code_of_the_reference_is_covered: every MODULE_FIXTURES tree with imports and lint (the CASES are the `cases` of analyzer_oracle.json, the LINT_SOURCES its
    modules/test_lint_warnings rows)"""
    from test_selfhost_analyzer import MODULE_FIXTURES
    rows = []
    with tempfile.TemporaryDirectory(prefix="yumiscript-analyzer-codes-") as directory:
        for i, (name, files) in enumerate(MODULE_FIXTURES.items()):
            root = Path(directory).resolve() / ("c%d" % i)
            for rel, content in files.items():
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
            entries = {}
            for file in sorted(root.rglob("*")):
                entries[file.relative_to(root).as_posix()] = None if file.is_dir() else base64.b64encode(file.read_bytes()).decode("ascii")
            issues = [[c, m.replace(str(root), "{CASE_DIR}"), l, k] for c, m, l, k in reference_file(root / "main.yus", True, True)]
            rows.append({"case": name, "input": "main.yus", "entries": entries, "imports": True, "lint": True, "issues": issues})
    return rows


def deduplicated(records):
    """entries name -> sha256 prefix of the content (null for a directory); the contents once, in `blobs`"""
    import hashlib
    blobs = {}
    for row in records:
        for name, b64 in list(row["entries"].items()):
            if b64 is not None:
                key = hashlib.sha256(b64.encode("ascii")).hexdigest()[:16]
                blobs[key] = b64
                row["entries"][name] = key
    return blobs


def write_more():
    result = {}
    with tempfile.TemporaryDirectory(prefix="yumiscript-analyzer-more-") as directory:
        TreeRecording.base = Path(directory).resolve()
        TreeRecording.counter = 0
        for name in MORE_METHODS:
            recorder = TreeRecording(name)
            recorder.records = []
            getattr(recorder, name)()
            if not recorder.records:
                raise ValueError(f"no recorded assertions for {name}")
            result[name] = recorder.records
    blobs = deduplicated([row for rows in result.values() for row in rows])
    data = {"schema": 1, "recorder": "devtools/record_analyzer_oracle.py --more", "methods": result, "blobs": blobs, "checks": check_cases()}
    out = ROOT / "tests/manifests/analyzer_oracle_more.json"
    out.write_text(json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("recorded", len(result) + 2, "methods into", out.relative_to(ROOT), out.stat().st_size, "bytes")
    # the trees of every module fixture (four of them hold modules of about 1 MiB): a file of their own, below the 8 MiB read limit
    rows = issue_code_fixtures()
    blobs = deduplicated(rows)
    data = {"schema": 1, "recorder": "devtools/record_analyzer_oracle.py --more", "method": "test_every_issue_code_of_the_reference_is_covered", "rows": rows, "blobs": blobs}
    out = ROOT / "tests/manifests/analyzer_oracle_codes.json"
    out.write_text(json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("recorded 1 method into", out.relative_to(ROOT), out.stat().st_size, "bytes")


def write_methods():
    sys.path.insert(0, str(ROOT / "devtools"))
    import oracle_analyzer_methods
    methods = oracle_analyzer_methods.record()
    out = ROOT / "tests/manifests/oracle_methods/analyzer.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"schema": 1, "recorder": "devtools/record_analyzer_oracle.py --methods", "methods": methods}, ensure_ascii=True, indent=1, sort_keys=True) + "\n",
                   encoding="utf-8")
    print("recorded", len(methods), "methods into", out.relative_to(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "tests/manifests/analyzer_oracle.json")
    parser.add_argument("--methods", action="store_true")
    parser.add_argument("--more", action="store_true")
    args = parser.parse_args()
    if args.more:
        return write_more()
    if args.methods:
        return write_methods()
    groups = {
        "cases": record(CASES.items()),
        "malformed": record(list(BAD_SOURCES.items())[:80]),
        "generated": record((str(seed), Generator(seed).program()) for seed in range(60)),
        "self_sources": record((stem, source_file(stem).read_text(encoding="utf-8"))
                               for stem in ("analyzer", "values", "lexer")),
    }
    for case in groups["self_sources"]:
        case.pop("source")  # replay the tracked source; updating the oracle is explicit
    args.out.write_text(json.dumps({"schema": 1, "modules": module_cases(), **groups}, ensure_ascii=True, indent=2) + "\n",
                        encoding="utf-8")


if __name__ == "__main__":
    main()

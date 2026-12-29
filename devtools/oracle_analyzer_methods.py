"""Reference answers for the analyzer methods (test_analyzer_names, test_workflow check, test_delivery editor), used by devtools/record_analyzer_oracle.py --methods.

  codes rows    {"source", "code", "issues": [[line, col, message], ...]}: every call `codes(source, code)` that the Python methods of test_analyzer_names make,
                observed while they run unchanged; the self-hosted analyzer (selfhost/analyze_main.yus built natively) must report the same issues of that code
  repository    the files meant to fail and the issues the reference reports for them (E103 / E104 / E107); every other *.yus file of the tree must get none from the
                native analyzer (the replay walks the tree itself, so a new or changed file is checked too)
  members       the members of every standard module (stdlib.MODULES) and of the application layers that the reference has: the native analyzer must know each one
                (no E104 / E107 for `import std.M as m` + `print(m.member)`)
  issues rows   {"source", "issues": [[code, message, line, col], ...]}: the whole answer of the reference analysis
  project       a directory of files, the entry, the reference's issues with imports followed (native analyzer --imports) and the status and standard output of the
                reference command line's `check` (python3 yumiscript.py check): `yumiscript-edit check` (selfhost/cli/edit.yus, the native port of that command) must give the same
"""
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from yumiscript_core.tooling import analyze, format_source  # noqa: E402
import test_analyzer_names as tan  # noqa: E402

calls = {}
state = {"method": None}


def issues_of(source, filename="", module_path=None):
    kwargs = {} if module_path is None else {"module_path": module_path}
    return [[i.code, i.message, i.line, i.col] for i in analyze(source, filename, **kwargs).issues]


def observe_codes():
    real = tan.codes

    def hooked(source, code):
        result = real(source, code)
        row = {"source": source, "code": code, "issues": [list(t) for t in result]}
        rows = calls.setdefault(state["method"], [])
        if row not in rows:
            rows.append(row)
        return result
    tan.codes = hooked
    try:
        for name in ("test_messages_and_positions", "test_scopes_follow_the_runtime", "test_the_documented_gaps_stay_quiet", "test_method_and_match_bodies_are_entered"):
            state["method"] = "test_analyzer_names.AnalyzerNames." + name
            outcome = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(unittest.TestSuite([tan.AnalyzerNames(name)]))
            if not outcome.wasSuccessful() or not calls.get(state["method"]):
                raise SystemExit("the Python method failed or made no call while recording: " + state["method"])
    finally:
        tan.codes = real
    return {k: {"codes": v} for k, v in calls.items()}


def repository():
    seen = {}
    for rel in sorted(tan.MEANT_TO_FAIL):
        path = ROOT / rel
        source = path.read_bytes().decode("utf-8", "replace")
        seen[rel] = [[i.code, i.message, i.line, i.col] for i in analyze(source, str(path), module_path=path.resolve()).issues if i.code in ("E103", "E104", "E107")]
    assert {m for _, m, _, _ in seen["selfhost/vm/corpus/s4_exceptions.yus"]} == {"unknown name: undefined_name", "unknown name: undefined_fn"}
    return {"test_analyzer_names.AnalyzerNames.test_no_file_of_the_repository_gets_a_false_positive": {
        "repository": {"codes": ["E103", "E104", "E107"], "meant_to_fail": seen, "skip_parts": ["native_runtime/target"], "min_files": 401}}}


def members():
    from yumiscript_core import stdlib
    from yumiscript_core.apps import get_module
    table = {module: sorted(set(m)) for module, m in stdlib.MODULES.items()}
    for application in ("web", "ui", "game", "ai", "telegram"):
        table[application] = sorted(set(table.get(application, [])) | set(get_module(application)))
    table.pop("python", None)   # its members are not checked (the test: "python" is not in the table)
    return {"test_analyzer_names.AnalyzerNames.test_the_table_has_every_member_of_the_reference_and_of_the_runtime_library": {
        "members": table, "unchecked": {"source": "import std.python as p\nprint(p.anything)\n", "issues": issues_of("import std.python as p\nprint(p.anything)\n")}}}


def editor():
    rows = [{"source": s, "issues": issues_of(s)} for s in ('let x: int = "wrong"', 'let x: str = "ok"')]
    assert rows[0]["issues"] and not rows[1]["issues"]
    text = "let x=2\n"
    once = format_source(text)
    assert format_source(once) == once
    return {"test_delivery.DeliveryTests.test_editor": {"issues": rows, "format": {"source": text, "formatted": once}}}


def workflow():
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp).resolve()
        lib = 'throw "must not run"; fn convert(n: int) -> str { return str(n) }'
        steps = []
        for main, code in (('import "lib.yus" as lib; let n: int = lib.convert("bad")', 1), ('import "lib.yus" as lib; let n: str = lib.convert(4)', 0)):
            (project / "lib.yus").write_text(lib)
            (project / "main.yus").write_text(main)
            issues = issues_of(main, str(project / "main.yus"), module_path=project / "main.yus")
            issues = [[c, m.replace(str(project), "{DIR}"), line, col] for c, m, line, col in issues]
            done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "check", "main.yus"], cwd=project, capture_output=True, text=True, timeout=120)
            assert done.returncode == code, (done.returncode, done.stdout, done.stderr)
            steps.append({"main": main, "issues": issues, "check_code": code, "check_stdout": done.stdout.replace(str(project), "{DIR}")})
        assert any("expected int, found str" in m for _, m, _, _ in steps[0]["issues"]) and not steps[1]["issues"]
    return {"test_workflow.WorkflowTests.test_check_validates_imported_function_signatures_without_executing": {"project": {
        "files": {"lib.yus": lib}, "steps": steps, "stdout_has": ["expected int, found str"], "stdout_lacks": ["must not run"]}}}


def record():
    result = {}
    for part in (observe_codes, repository, members, editor, workflow):
        result.update(part())
    return result

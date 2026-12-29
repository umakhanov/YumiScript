#!/usr/bin/env python3
"""Records "reference runs" from the existing Python unittest modules into a manifest that the YumiScript harness replays without Python.

    python3 devtools/record_reference.py -o tests/manifests/reference_runs.json test_native_v3 test_native_backend ...

The listed unittest modules are run as they are (they stay and keep their verdicts).  While they run, every call of the oracle, `python3 yumiscript.py run FILE [ARGS]`,
made through subprocess.run is observed: the program (its path when it is a file of this repository, else its text and the files that sit next to it), the arguments,
the standard input, and what the oracle did (exit status, standard output, the first line of standard error).  A run is recorded once (identical programs, arguments and
input are merged and keep the list of the tests that used them) and only when the oracle gave the same result twice (a program whose output changes from run to run is
counted as nondeterministic and left out).  Python is needed only here, to take the recording; `selfhost/build/replay.yus` replays the manifest with YumiScript tools only
(`tests/test_native_manifest.py` checks that the replay agrees, that every recorded run passes natively, and that a changed expectation is a red test).

    python3 devtools/record_reference.py --again MANIFEST ID [ID ...]

takes the named cases of a merged manifest (devtools/merge_reference.py) again: the same program, arguments and input, the present oracle, run twice; only the status, the
output and the first line of the errors are replaced.  A `native_refusal` (the native compiler's own words for what the oracle refuses) goes: the replay then asks for the
oracle's words, and is red where the native compiler has others.  The case is left as it was, and the exit status is 1, when the oracle's two answers differ.

Manifest (JSON, format 1): {"format": 1, "oracle": "python3 yumiscript.py run", "python": "3.13.x", "modules": [...], "cases": [CASE, ...], "nondeterministic": N, "calls": N}
CASE: {"id": "r0001", "tests": ["module.Class.test"], "path": "examples/hello.yus"  |  "files": {"main.yus": "text", ...}, "main": "main.yus",
       "args": [...], "stdin": null | "text", "code": 0, "stdout": "...", "stderr1": "first line of stderr"}
In "stdout" and "stderr1" the directory of a temporary program is written "{DIR}" (the replay puts its own directory there).
"""
import argparse
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.gettempdir()).resolve()
MAX_FILES = 60
MAX_BYTES = 300000

real_run = subprocess.run
state = {"test": "?", "calls": 0, "nondet": 0, "errors": []}
cases = {}


def text_of(value):
    if value is None:
        return ""
    return value if isinstance(value, str) else value.decode("utf-8", "replace")


def collect_files(program):
    """The program's own directory (files up to a limit) when it is a temporary one, else just the program."""
    parent = program.parent
    found = {}
    if parent != TMP and TMP in parent.parents:
        for p in sorted(parent.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and len(found) < MAX_FILES:
                data = p.read_bytes()
                if len(data) <= MAX_BYTES:
                    try:
                        found[str(p.relative_to(parent))] = data.decode("utf-8")
                    except UnicodeDecodeError:
                        pass
    if program.name not in found:
        found = {program.name: program.read_text()}
    return found


def hooked(*args, **kwargs):
    argv = args[0] if args else kwargs.get("args")
    before = None
    program = None
    if isinstance(argv, (list, tuple)) and len(argv) >= 4 and str(argv[1]).endswith("yumiscript.py") and str(argv[2]) == "run":
        try:
            program = Path(str(argv[3])).resolve()
            # the compiler driver and other tools of the tree are not reference runs of a user program
            if ROOT / "selfhost" in program.parents or ROOT / "scripts" in program.parents:
                program = None
            elif program.is_file():
                before = collect_files(program) if ROOT not in program.parents else None
            else:
                program = None
        except OSError:
            program = None
    result = real_run(*args, **kwargs)
    if program is not None:
        state["calls"] += 1
        try:
            record(argv, kwargs, result, program, before)
        except Exception as error:  # a recording problem must never change the test
            state["errors"].append("%s: %r" % (state["test"], error))
    return result


def record(argv, kwargs, result, program, files_before):
    if not isinstance(result.stdout, str) and result.stdout is not None:
        return
    again = real_run(list(argv), **{k: v for k, v in kwargs.items() if k in ("cwd", "input", "env", "text", "capture_output", "timeout", "encoding")})
    if (again.returncode, again.stdout) != (result.returncode, result.stdout):
        state["nondet"] += 1
        return
    inside = ROOT in program.parents
    directory = str(program.parent)
    case = {"args": [str(a) for a in argv[4:]], "stdin": kwargs.get("input"), "code": result.returncode}
    if inside:
        case["path"] = str(program.relative_to(ROOT))
    else:
        case["files"] = files_before
        case["main"] = program.name

    def mask(text):
        return text_of(text) if inside else text_of(text).replace(directory, "{DIR}")
    case["stdout"] = mask(result.stdout)
    stderr = text_of(result.stderr)
    case["stderr1"] = mask(stderr.splitlines()[0] if stderr else "")
    key = json.dumps([case.get("path"), case.get("files"), case.get("main"), case["args"], case["stdin"]], sort_keys=True)
    if key in cases:
        if state["test"] not in cases[key]["tests"]:
            cases[key]["tests"].append(state["test"])
        return
    case["tests"] = [state["test"]]
    cases[key] = case


class Result(unittest.TextTestResult):
    def startTest(self, test):
        state["test"] = test.id()
        super().startTest(test)


def again(manifest, ids):
    from merge_reference import unroot
    path = Path(manifest)
    data = json.loads(path.read_text(encoding="utf-8"))
    known = {case["id"]: case for case in data["cases"]}
    bad = [i for i in ids if i not in known]
    for i in ids:
        if i in bad:
            print("%s: no such case" % i)
            continue
        case = known[i]
        with tempfile.TemporaryDirectory() as directory:
            directory = str(Path(directory).resolve())
            up = "../" * (len(Path(directory).parts) - 1) + str(ROOT).lstrip("/")
            for name, text in case.get("files", {}).items():
                target = Path(directory, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text.replace("{RELROOT}", up).replace("{ROOT}", str(ROOT)), encoding="utf-8")
            program = ROOT / case["path"] if "path" in case else Path(directory, case["main"])
            answers = []
            for _ in range(2):
                r = real_run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(program), *case["args"]], input=case["stdin"], capture_output=True, text=True, cwd=ROOT, timeout=600)
                answers.append([r.returncode] + [unroot(t.replace(directory, "{DIR}")) for t in (r.stdout, r.stderr.splitlines()[0] if r.stderr else "")])
        if answers[0] != answers[1]:
            bad.append(i)
            print("%s: the oracle gave two different answers" % i)
            continue
        changed = [case["code"], case["stdout"], case["stderr1"]] != answers[0] or "native_refusal" in case
        case["code"], case["stdout"], case["stderr1"] = answers[0]
        case.pop("native_refusal", None)
        print("%s: %s" % (i, "changed" if changed else "the same"))
    path.write_text((json.dumps(data, indent=1, ensure_ascii=False) + "\n").replace("\u2063", "\\u2063"), encoding="utf-8")
    return 1 if bad else 0


def main():
    if sys.argv[1:2] == ["--again"] and len(sys.argv) > 3:
        return again(sys.argv[2], sys.argv[3:])
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--corpus", action="append", default=[], help="a directory of .yus programs: each is run once by the oracle (cwd = the repository, no input, 30 s) and recorded as a case of the test 'corpus:DIR'")
    parser.add_argument("modules", nargs="*")
    options = parser.parse_args()
    sys.path.insert(0, str(ROOT / "tests"))
    sys.path.insert(0, str(ROOT))
    subprocess.run = hooked
    for corpus in options.corpus:
        state["test"] = "corpus:" + corpus
        for program in sorted((ROOT / corpus).rglob("*.yus")):
            if "__pycache__" in program.parts or program.name.startswith("test_") or program.name.startswith("bench_"):
                continue
            try:
                subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(program)], capture_output=True, text=True, cwd=ROOT, timeout=30)
            except subprocess.TimeoutExpired:
                state["timeouts"] = state.get("timeouts", 0) + 1
    if options.modules:
        suite = unittest.defaultTestLoader.loadTestsFromNames(options.modules)
        outcome = unittest.TextTestRunner(resultclass=Result, verbosity=1).run(suite)
    else:
        outcome = unittest.TestResult()
    subprocess.run = real_run
    ordered = []
    for i, case in enumerate(cases.values(), 1):
        ordered.append(dict([("id", "r%04d" % i), ("tests", case["tests"])] + [(k, v) for k, v in case.items() if k != "tests"]))
    manifest = {"format": 1, "oracle": "python3 yumiscript.py run", "python": sys.version.split()[0], "modules": options.modules, "corpus": options.corpus, "calls": state["calls"],
                "nondeterministic": state["nondet"], "cases": ordered}
    Path(options.output).parent.mkdir(parents=True, exist_ok=True)
    Path(options.output).write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("recorded %d cases from %d oracle calls (%d nondeterministic left out, %d recording errors); the modules ran %d tests, %d failures, %d errors, %d skipped" % (
        len(ordered), state["calls"], state["nondet"], len(state["errors"]), outcome.testsRun, len(outcome.failures), len(outcome.errors), len(outcome.skipped)))
    for line in state["errors"][:10]:
        print("recording error:", line)
    return 0 if outcome.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Record the runs of YumiScript PROGRAMS on the Rust runtime (`yumiscript run FILE ...`) made by the existing unittest modules (devtools: needed only to TAKE a recording, never shipped).  G.3.

usage: record_vmruns.py -o tests/manifests/vmruns/NAME [--tests-out tests/g2_programs/test_vmruns_NAME.yus] test_module_or_class_or_method [...]

The unittest modules run as they are (the Python reference is their oracle and their assertions stay Python).  While they run, subprocess.run is hooked: a call of the Rust
`yumiscript` binary with `run FILE [args]` is a RUN; the program (a file of the repository by its path, or the text of the file and of the files in its directory), the arguments
(without --max-steps), the standard input, the exit status and the sha256 of the standard output are recorded.  Imports of a temporary program that point into the repository are
written as {REPO}/path and are made relative to the scratch directory again by the replay.  The whole selection runs TWICE; a run whose answer differs between the passes (a
time, a temporary path, a random value in the output) is not recorded.  A method is `replayable` when it passed twice and EVERY call it made of the binary is a recorded run (a
call of another sub-command, a Popen, a run with a changed environment is a note and keeps the method Python-only).

tests/g2_programs/test_vmruns_NAME.yus (generated, one YumiScript test per Python method, same names) builds each recorded program natively with the seed compiler (or runs it with the
YumiScript CLI when the native backend refuses it) and compares exit status and the sha256 of the answer with the recording (tests/g2_programs/vmruns_lib.yus).

Manifest directory OUT/: one file per method, OUT/<method id>.json = {"schema": 1, "method": id, "runs": [{"path": rel | null, "files": {name: text} | null, "main": name, "args": [...], "stdin": text | null, "env": {...}, "code": n, "out_sha": hex}, ...]};  OUT/_notes.json = {"not_replayable": {method: [why]}}
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
MAX_FILES = 40
MAX_BYTES = 400_000
real_run = subprocess.run
state = {"test": "?", "pass": 0, "bins": set()}
runs = {}      # pass -> {test: [row,...]}
notes = {}     # pass -> {test: [why]}
IMPORT = re.compile(r'^(\s*import\s+")([^"]+)(")', re.M)


def binaries():
    found = set()
    try:
        import nativebuild
        found.add(str(Path(nativebuild.binaries()[1]).resolve()))
    except Exception:
        pass
    for name in ("YUMI_BIN", "YUMI_NATIVE_VM"):
        if os.environ.get(name):
            found.add(str(Path(os.environ[name]).resolve()))
    release = ROOT / "native_runtime" / "target" / "release" / "yumiscript"
    if release.exists():
        found.add(str(release.resolve()))
    return found


def library_copy(folder):
    """the folder where test_std_yumiscript (stdvm-*) or coverage.py (stdcov-*/std) put the library for the Rust VM"""
    return folder.name.startswith("stdvm-") or folder.name == "std" and folder.parent.name.startswith("stdcov-")


def rewrite_imports(text, directory):
    """Imports that resolve into the repository become {REPO}/rel; None when an import goes elsewhere outside the program's own directory."""
    bad = []

    def sub(match):
        target = match.group(2)
        if target.startswith("std.") or "/" not in target and not target.endswith(".yus"):
            return match.group(0)
        resolved = (directory / target).resolve()
        if library_copy(resolved.parent):      # the library as test_std_yumiscript copies it for the Rust VM: the replay reads the files that were copied
            resolved = ROOT / ("tests/fixtures/regex_model.yus" if resolved.name == "regex.yus" else "selfhost/std/" + resolved.name)
        try:
            rel = resolved.relative_to(ROOT)
            return match.group(1) + "{REPO}/" + str(rel) + match.group(3)
        except ValueError:
            try:
                resolved.relative_to(directory.resolve())
                return match.group(0)
            except ValueError:
                bad.append(target)
                return match.group(0)
    out = IMPORT.sub(sub, text)
    return out, bad


def note(why):
    notes.setdefault(state["pass"], {}).setdefault(state["test"], []).append(why)


def hooked(argv, *args, **kwargs):
    if isinstance(argv, (list, tuple)) and argv:
        try:
            resolved = str(Path(str(argv[0])).resolve())
        except Exception:
            resolved = None
        if resolved in state["bins"]:
            return record(list(map(str, argv)), args, kwargs)
    return real_run(argv, *args, **kwargs)


def record(argv, args, kwargs):
    done = real_run(argv, *args, **kwargs)
    if len(argv) < 3 or argv[1] != "run":
        note("a call of the runtime that is not `run FILE`: " + " ".join(argv[1:2]))
        return done
    index = 2
    while index + 1 < len(argv) and argv[index] == "--max-steps":
        index += 2
    if index >= len(argv):
        note("no program in the call")
        return done
    program_arg = argv[index]
    cwd = kwargs.get("cwd")
    where = None
    if cwd is not None:
        try:
            here = Path(str(cwd)).resolve()
        except Exception:
            here = None
        if here == ROOT:
            where = "repo"
        elif here is not None and here == Path(program_arg).resolve().parent and ROOT not in Path(program_arg).resolve().parents:
            where = "dir"
        else:
            note("the program ran in a working directory chosen by the test")
            return done
    env = kwargs.get("env")
    if env is None:
        env = {}      # the program inherited the environment of the test: it is replayed with a clean one, a difference would show as a failure
    elif any(k not in ("PATH", "LANG", "HOME", "TMPDIR") for k in env):
        note("the program ran with an environment of its own")
        return done
    if kwargs.get("input") is None and kwargs.get("stdin") not in (None, subprocess.DEVNULL):
        note("standard input is not recorded")
        return done
    file = Path(program_arg).resolve()
    rest = argv[index + 1:]
    cleaned = []
    skip = 0
    for item in rest:
        if skip:
            skip -= 1
        elif item == "--max-steps":
            skip = 1
        else:
            cleaned.append(item)
    tmp_root = tempfile.gettempdir()
    if any(tmp_root in item for item in cleaned):
        note("an argument is a temporary path of the test")
        return done
    stdout = done.stdout
    if isinstance(stdout, str):
        stdout = stdout.encode("utf-8")
    if stdout is None:
        note("the standard output was not captured")
        return done
    row = {"cwd": where, "args": cleaned, "env": {k: v for k, v in env.items() if k in ("LANG",)}, "code": done.returncode, "out_sha": hashlib.sha256(stdout).hexdigest()}
    stdin = kwargs.get("input")
    if isinstance(stdin, bytes):
        try:
            stdin = stdin.decode("utf-8")
        except UnicodeDecodeError:
            note("standard input is not text")
            return done
    row["stdin"] = stdin
    try:
        rel = file.relative_to(ROOT)
        row.update({"path": str(rel), "files": None, "main": None})
    except ValueError:
        directory = file.parent
        files = {}
        total = 0
        for child in sorted(directory.iterdir()):
            if child.is_file():
                try:
                    text = child.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    note("a file of the program directory is not text")
                    return done
                total += len(text)
                files[child.name] = text
            elif child.is_dir() and not library_copy(child):
                note("the program directory has a sub-directory")
                return done
        if len(files) > MAX_FILES or total > MAX_BYTES:
            note("the program directory is too big")
            return done
        bad_all = []
        for name, text in list(files.items()):
            if name.endswith(".yus"):
                files[name], bad = rewrite_imports(text, directory)
                bad_all += bad
        if bad_all:
            note("an import outside the repository and the program directory: " + bad_all[0])
            return done
        row.update({"path": None, "files": files, "main": file.name})
    runs.setdefault(state["pass"], {}).setdefault(state["test"], []).append(row)
    return done


class Result(unittest.TextTestResult):
    def startTest(self, test):
        state["test"] = test.id()
        super().startTest(test)


def one_pass(names):
    suite = unittest.TestLoader().loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=0, resultclass=Result, stream=open(os.devnull, "w")).run(suite)
    ok = {}
    bad = set()
    for test, _ in result.failures + result.errors:
        bad.add(test.id())
    skipped = {test.id() for test, _ in result.skipped}
    return result, bad, skipped


def manifest_name(method):
    """the file name of a method's recording: the id itself, or for a long id its first 70 characters and 12 hex digits of its sha-256 (a name in a tar archive
    (ustar) is at most 100 bytes; tests/g2_programs/*runs_lib.yus compute the same name)"""
    if len(method) <= 90:
        return method
    return method[:70] + "." + hashlib.sha256(method.encode("utf-8")).hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--tests-out", default=None)
    ap.add_argument("names", nargs="+")
    args = ap.parse_args()
    state["bins"] = binaries()
    if not state["bins"]:
        raise SystemExit("no Rust `yumiscript` binary: build native_runtime first")
    subprocess.run = hooked
    outcomes = []
    for number in (1, 2):
        state["pass"] = number
        result, bad, skipped = one_pass(args.names)
        outcomes.append((bad, skipped, result.testsRun))
        print("pass", number, "tests", result.testsRun, "failed", len(bad), "skipped", len(skipped), file=sys.stderr)
    subprocess.run = real_run
    bad = outcomes[0][0] | outcomes[1][0]
    skipped = outcomes[0][1] | outcomes[1][1]
    methods = {}
    why = {}
    for test in sorted(set(runs.get(1, {})) | set(runs.get(2, {})) | set(notes.get(1, {})) | set(notes.get(2, {}))):
        if test in bad or test in skipped:
            why[test] = ["the test failed or was skipped in the recording"]
            continue
        a = runs.get(1, {}).get(test, [])
        b = runs.get(2, {}).get(test, [])
        reasons = list(notes.get(1, {}).get(test, [])) + list(notes.get(2, {}).get(test, []))
        if len(a) != len(b):
            reasons.append("the number of runs differs between two passes")
        keep = []
        for x, y in zip(a, b):
            if x["out_sha"] != y["out_sha"] or x["code"] != y["code"]:
                reasons.append("the answer of a run differs between two passes (time, path or random value)")
                break
            keep.append(x)
        if reasons or not keep:
            why[test] = sorted(set(reasons)) or ["no run recorded"]
            continue
        methods[test] = keep
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):
        old.unlink()
    for test, keep in methods.items():
        (out / (manifest_name(test) + ".json")).write_text(json.dumps({"schema": 1, "method": test, "runs": keep}, ensure_ascii=True, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (out / "_notes.json").write_text(json.dumps({"schema": 1, "not_replayable": why}, ensure_ascii=True, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("recorded", sum(len(v) for v in methods.values()), "runs for", len(methods), "methods;", len(why), "methods not replayable", file=sys.stderr)
    if args.tests_out:
        generate(Path(args.tests_out), Path(args.out), sorted(methods))


def generate(path, manifest, methods):
    rel = str(manifest.resolve().relative_to(ROOT))
    lines = ["// GENERATED by devtools/record_vmruns.py (do not edit): one YumiScript test per Python method; each builds the recorded programs natively and compares status and sha256 of the answer.",
             "// Recording directory: %s" % rel,
             'import "../../selfhost/build/mtest.yus" as mt',
             'import "vmruns_lib.yus" as lib',
             "import std.system as system", ""]
    names = []
    for method in methods:
        name = method.split(".")[-1]
        if name in names:
            name = method.split(".")[-2] + "_" + name
        names.append(name)
        lines.append('fn %s() { lib.replay("%s", "%s") }' % (name, rel, method))
    lines.append("")
    for name in names:
        lines.append('mt.test("%s", %s)' % (name, name))
    lines.append("system.exit(mt.run())")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

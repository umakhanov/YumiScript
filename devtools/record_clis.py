#!/usr/bin/env python3
"""Record the runs of the PYTHON CLI (`python3 yumiscript.py ARGS`) made by the existing unittest modules, to be replayed on the native `yumiscript` CLI (devtools: needed only to TAKE a recording, never shipped).  G.3.

usage: record_clis.py -o tests/manifests/cliruns/NAME [--tests-out tests/g2_programs/test_cliruns_NAME.yus] test_module_or_class_or_method [...]

The unittest modules run as they are; the Python CLI is the oracle.  While they run, subprocess.run is hooked: a call of `python3 yumiscript.py ARGS` in a directory below the temporary
directory is a RUN.  Before the call the files of the working directory are saved (names, modes, bytes); after it the exit status, the sha-256 of the standard output and of the standard
error, and the sha-256 of every file of the working directory are recorded.  The saved tree is the first directory below the temporary directory that holds the working directory (the project and its sibling directories); its path is masked ({TOP}), the working directory too ({CWD}), everywhere (arguments, output, text files).  The whole
selection runs TWICE; a run whose answer differs between the passes is not recorded.  A method is `replayable` when it passed twice and EVERY use it made of the Python CLI is a recorded run
(a Popen, a run outside a temporary directory, a run with an unrecorded input is a note and keeps the method Python-only).  The assertions on the answers stay in the Python test; the
replay asks for the identical answer of the native tool, which is stronger than any assertion a test makes about the output, and the same files.

Manifest directory OUT/: OUT/<method id>.json = {"schema": 1, "method": id, "runs": [{"files": [{"p": rel, "d": true} | {"p", "b64", "m"}], "cwd": rel-to-the-first-directory-below-the-temporary-directory, "args": [...], "env": {...}, "stdin": text | null,
"code": n, "out_sha": hex, "err_sha": hex, "after": {rel: "dir" | "link" | hex}}]};  OUT/_notes.json = {"not_replayable": {method: [why]}}
"""
import argparse
import base64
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
MAX_FILES = 400
MAX_BYTES = 3_000_000
MAX_METHOD_BYTES = 12_000_000
real_run = subprocess.run
real_popen = subprocess.Popen
real_system = os.system
state = {"test": "(outside a test)", "pass": 0, "depth": 0}
runs = {}
notes = {}
SKIP_ENV = ("PATH", "TMPDIR", "YUMI_HELPER_DIR", "YUMI_TEMPLATES", "PYTHONHASHSEED", "PYTHONDONTWRITEBYTECODE", "PYTHONUNBUFFERED", "PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")


IGNORED_ENV = ("SHELL", "USER", "LOGNAME", "TERM", "PWD", "OLDPWD", "SHLVL", "_", "LANGUAGE", "HOSTNAME", "LS_COLORS", "DISPLAY", "TZ", "COLORTERM", "MAIL", "EDITOR", "PAGER", "LESSOPEN", "LESSCLOSE")
IGNORED_PREFIX = ("GO", "NODE", "YUMI_NODE", "NPM", "npm_", "PLAYWRIGHT", "PYTHON", "LC_", "XDG_", "SSH_", "SSL_", "DBUS_", "CARGO", "RUSTUP", "PYENV", "VIRTUAL_ENV", "CONDA", "GIT_", "YUMI_BIN", "YUMI_NATIVE")
READONLY = ("run", "check", "disasm", "-c", "lint", "version", "--version")   # commands that do not write into the repository when run there


OUTSIDE = "(outside a test)"
outside = {}
class_notes = {}


def note(why):
    if state["test"] == OUTSIDE:
        outside.setdefault(state["pass"], []).append(why)
        return
    notes.setdefault(state["pass"], {}).setdefault(state["test"], []).append(why)


def is_cli(argv):
    if not isinstance(argv, (list, tuple)) or len(argv) < 2:
        return False
    try:
        return Path(str(argv[1])).resolve() == ROOT / "yumiscript.py" and Path(str(argv[0])).name.startswith("python")
    except Exception:
        return False


RANDOM_NAME = re.compile(r"tmp[a-z0-9_]{8}(?![a-z0-9_])")


def mask_entries(entries, paths):
    """names and text contents of the saved files with the directories and the random names masked; a file whose bytes changed has "x": true (the replay puts the paths back)"""
    for e in entries:
        e["p"] = mask_text(e["p"], paths)
        if "b64" in e:
            data = base64.b64decode(e["b64"])
            masked = mask_bytes(data, paths)
            if masked != data:
                e["b64"] = base64.b64encode(masked).decode("ascii")
                e["x"] = True


def random_names(texts):
    """the names that tempfile made at random, in the order of their first appearance: they are renamed tmpR1, tmpR2, ... (the recording must not depend on them)"""
    names = []
    for text in texts:
        for name in RANDOM_NAME.findall(text):
            if name not in names:
                names.append(name)
    return [(name, "tmpR%d" % (i + 1)) for i, name in enumerate(names)]


def mask_text(text, paths):
    for path, token in paths:
        text = text.replace(path, token)
    return text


def mask_bytes(data, paths):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return mask_text(text, paths).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(directory):
    entries = []
    total = 0
    for current, dirs, names in os.walk(directory):
        dirs.sort()
        rel_dir = os.path.relpath(current, directory)
        for name in sorted(dirs):
            full = os.path.join(current, name)
            rel = os.path.normpath(os.path.join(rel_dir, name))
            if os.path.islink(full):
                return None, "the working directory has a link"
            entries.append({"p": rel, "d": True})
        for name in sorted(names):
            full = os.path.join(current, name)
            rel = os.path.normpath(os.path.join(rel_dir, name))
            if os.path.islink(full) or not os.path.isfile(full):
                return None, "the working directory has a link or a special file"
            data = Path(full).read_bytes()
            total += len(data)
            if len(entries) > MAX_FILES or total > MAX_BYTES:
                return None, "the working directory is too big"
            entries.append({"p": rel, "b64": base64.b64encode(data).decode("ascii"), "m": os.stat(full).st_mode & 0o777})
    return entries, None


def after_state(directory, paths):
    out = {}
    for current, dirs, names in os.walk(directory):
        rel_dir = os.path.relpath(current, directory)
        for name in dirs:
            full = os.path.join(current, name)
            rel = mask_text(os.path.normpath(os.path.join(rel_dir, name)), paths)
            out[rel] = "link" if os.path.islink(full) else "dir"
        for name in names:
            full = os.path.join(current, name)
            rel = mask_text(os.path.normpath(os.path.join(rel_dir, name)), paths)
            if os.path.islink(full):
                out[rel] = "link"
            elif name.endswith((".sqlite", ".sqlite3", ".db")):
                out[rel] = "database"      # the bytes of a database file depend on the library that wrote it (header counters); the answers of the commands show its content
            else:
                out[rel] = sha(mask_bytes(Path(full).read_bytes(), paths))
    return out


def hooked_run(argv, *args, **kwargs):
    if state["depth"] == 0 and is_cli(argv) and state["test"] == OUTSIDE:
        note("a run of the Python CLI in the set-up of the class or module (its answer is checked by the methods)")
    if state["depth"] == 0 and is_cli(argv):
        state["depth"] += 1
        try:
            return record(list(map(str, argv)), args, kwargs)
        finally:
            state["depth"] -= 1
    if state["depth"] == 0:
        other_program(argv)
        state["depth"] += 1
        try:
            return real_run(argv, *args, **kwargs)
        finally:
            state["depth"] -= 1
    return real_run(argv, *args, **kwargs)


class HookedPopen(real_popen):
    def __init__(self, argv, *args, **kwargs):
        if state["depth"] == 0 and is_cli(argv):
            note("a Popen of the Python CLI")
        elif state["depth"] == 0:
            other_program(argv)
        super().__init__(argv, *args, **kwargs)


def other_program(argv):
    """the method runs another program besides the Python CLI (a native build, an executable, the Rust VM, a compiler...): what it checks with that program is not in the
    recording, so replaying only the CLI runs would not be the whole test - the method stays Python"""
    first = argv if isinstance(argv, str) else (argv[0] if argv else "?")
    note("another program runs besides the Python CLI (not recorded): " + Path(str(first).split()[0]).name)


def hooked_system(command):
    other_program(command)
    return real_system(command)


def record_in_repo(argv, args, kwargs, real_dir):
    """a read-only command run inside the repository: no directory is saved, the files are not compared"""
    import re
    tmp = Path(tempfile.gettempdir()).resolve()
    named = sorted({m for item in argv[2:] for m in re.findall(re.escape(str(tmp)) + r"/[^\s:=,]+", item)})
    before, after_dir = [], None
    if named:
        dirs = [Path(m) if Path(m).is_dir() else Path(m).parent for m in named]
        after_dir = Path(os.path.commonpath([str(d) for d in dirs]))
        if not after_dir.is_dir() or after_dir == tmp or tmp not in after_dir.parents:
            note("the temporary paths of the arguments have no directory of their own")
            return real_run(argv, *args, **kwargs)
        before, why = snapshot(after_dir)
        if why:
            note(why)
            return real_run(argv, *args, **kwargs)
    paths = [(str(ROOT), "{REPO}")] + ([(str(after_dir), "{TMP}")] if after_dir else [])
    paths += random_names([e["p"] for e in before] + [mask_text(a, paths) for a in argv[2:]])
    mask_entries(before, paths)
    cli_args = []
    for item in argv[2:]:
        item = mask_text(item, paths)
        if str(tmp) in item:
            note("an argument is a temporary path")
            return real_run(argv, *args, **kwargs)
        cli_args.append(item)
    env = kwargs.get("env")
    if env is not None:
        pass      # the variables of the test are not replayed (a behaviour that depended on one would make the replay differ and the method would stay Python)
    if kwargs.get("stdin") not in (None, subprocess.DEVNULL) and kwargs.get("input") is None:
        note("standard input is not recorded")
        return real_run(argv, *args, **kwargs)
    stdin = kwargs.get("input")
    if isinstance(stdin, bytes):
        try:
            stdin = stdin.decode("utf-8")
        except UnicodeDecodeError:
            note("standard input is not text")
            return real_run(argv, *args, **kwargs)
    done = real_run(argv, *args, **kwargs)
    out, err = done.stdout, done.stderr
    if out is None or (err is None and kwargs.get("stderr") != subprocess.STDOUT):
        note("the output was not captured")
        return done
    out = out.encode("utf-8") if isinstance(out, str) else out
    err = b"" if err is None else (err.encode("utf-8") if isinstance(err, str) else err)
    row = {"files": before, "cwd": os.path.relpath(real_dir, ROOT), "repo": True, "tmp": after_dir is not None, "args": cli_args, "env": {}, "stdin": stdin, "code": done.returncode,
           "merge": kwargs.get("stderr") == subprocess.STDOUT, "out_sha": sha(mask_bytes(out, paths)), "err_sha": sha(mask_bytes(err, paths)),
           "after": after_state(after_dir, paths) if after_dir else {}}
    runs.setdefault(state["pass"], {}).setdefault(state["test"], []).append(row)
    return done


def record(argv, args, kwargs):
    cwd = kwargs.get("cwd")
    directory = Path(str(cwd)) if cwd is not None else Path(os.getcwd())
    try:
        real_dir = directory.resolve()
        tmp = Path(tempfile.gettempdir()).resolve()
    except Exception:
        real_dir = None
    in_repo = real_dir is not None and (real_dir == ROOT or ROOT in real_dir.parents)
    ok = real_dir is not None and tmp in real_dir.parents
    writes_elsewhere = len(argv) > 2 and argv[2] == "compile" and any(a in ("-o", "--output") or a.startswith("--output=") for a in argv[3:])
    if in_repo and len(argv) > 2 and (argv[2] in READONLY or writes_elsewhere):
        return record_in_repo(argv, args, kwargs, real_dir)
    if not ok or not real_dir.is_dir():
        note("the Python CLI ran outside a temporary working directory (%s, command %s)" % ("in the repository" if in_repo else "elsewhere", argv[2] if len(argv) > 2 else ""))
        return real_run(argv, *args, **kwargs)
    if kwargs.get("stdin") not in (None, subprocess.DEVNULL) and kwargs.get("input") is None:
        note("standard input is not recorded")
        return real_run(argv, *args, **kwargs)
    top = real_dir          # the working directory; its parent when an argument goes up (`../lib`)
    if any(".." in a.split("/") for a in argv[2:]) and real_dir.parent != tmp and tmp in real_dir.parent.parents:
        top = real_dir.parent
    before, why = snapshot(top)
    cwd_rel = os.path.relpath(real_dir, top)
    paths = [(p, "{CWD}") for p in sorted({str(directory), str(real_dir)}, key=len, reverse=True)] + [(str(top), "{TOP}")]
    paths += random_names([e["p"] for e in before] + [cwd_rel] + [mask_text(a, paths) for a in argv[2:]])
    mask_entries(before, paths)
    cwd_rel = mask_text(cwd_rel, paths)
    if why:
        note(why)
        return real_run(argv, *args, **kwargs)
    cli_args = []
    for item in argv[2:]:
        item = mask_text(item, paths)
        if str(tmp) in item:
            note("an argument is a temporary path outside the working directory")
            return real_run(argv, *args, **kwargs)
        cli_args.append(item)
    env = kwargs.get("env")
    extra = {}
    if env is not None:
        for key, value in env.items():
            if key in SKIP_ENV:
                continue
            if key in ("HOME", "LANG", "YUMI_TEMPLATES") or key.startswith("YUMI_") or key.startswith("BROWSER"):
                value = mask_text(value, paths)
                if str(tmp) in value or str(ROOT) in value:
                    note("an environment value is a path outside the working directory: " + key)
                    return real_run(argv, *args, **kwargs)
                extra[key] = value
            elif key in IGNORED_ENV or key.startswith(IGNORED_PREFIX):
                continue
            else:
                continue      # any other variable (paths of toolchains, locale, shell): not replayed; a behaviour that depended on it would make the replay differ and the method stay Python
    stdin = kwargs.get("input")
    if isinstance(stdin, bytes):
        try:
            stdin = stdin.decode("utf-8")
        except UnicodeDecodeError:
            note("standard input is not text")
            return real_run(argv, *args, **kwargs)
    done = real_run(argv, *args, **kwargs)
    out, err = done.stdout, done.stderr
    if out is None or err is None:
        if kwargs.get("stderr") == subprocess.STDOUT and out is not None:
            err = b""
        else:
            note("the output was not captured")
            return done
    if isinstance(out, str):
        out = out.encode("utf-8")
    if isinstance(err, str):
        err = err.encode("utf-8")
    row = {"files": before, "cwd": cwd_rel, "args": cli_args, "env": extra, "stdin": stdin, "code": done.returncode,
           "merge": kwargs.get("stderr") == subprocess.STDOUT,
           "out_sha": sha(mask_bytes(out, paths)), "err_sha": sha(mask_bytes(err, paths)), "after": after_state(top, paths)}
    runs.setdefault(state["pass"], {}).setdefault(state["test"], []).append(row)
    return done


class Result(unittest.TextTestResult):
    # between two tests (setUpClass, setUpModule, tearDown of a class) state["test"] is OUTSIDE: what happens there belongs to the whole class of the next test
    # (or of the test before it): every method of both classes gets the notes, and a CLI run there makes them all Python-only (its answer is checked per method)
    def startTest(self, test):
        cls = test.id().rsplit(".", 1)[0]
        for why in outside.pop(state["pass"], []):
            class_notes.setdefault(cls, set()).add(why)
            if state.get("last_class"):
                class_notes.setdefault(state["last_class"], set()).add(why)
        state["test"] = test.id()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        state["last_class"] = test.id().rsplit(".", 1)[0]
        state["test"] = OUTSIDE


def one_pass(names):
    suite = unittest.TestLoader().loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=0, resultclass=Result, stream=open(os.devnull, "w")).run(suite)
    bad = {test.id() for test, _ in result.failures + result.errors}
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
    subprocess.run = hooked_run
    subprocess.Popen = HookedPopen
    os.system = hooked_system
    outcomes = []
    for number in (1, 2):
        state["pass"] = number
        result, bad, skipped = one_pass(args.names)
        outcomes.append((bad, skipped, result.testsRun))
        print("pass", number, "tests", result.testsRun, "failed", len(bad), "skipped", len(skipped), file=sys.stderr)
    subprocess.run = real_run
    subprocess.Popen = real_popen
    os.system = real_system
    bad = outcomes[0][0] | outcomes[1][0]
    skipped = outcomes[0][1] | outcomes[1][1]
    methods = {}
    why = {}
    for test in sorted((set(runs.get(1, {})) | set(runs.get(2, {})) | set(notes.get(1, {})) | set(notes.get(2, {}))) - {OUTSIDE, "?"}):
        if test in bad or test in skipped:
            why[test] = ["the test failed or was skipped in the recording"]
            continue
        a = runs.get(1, {}).get(test, [])
        b = runs.get(2, {}).get(test, [])
        reasons = list(notes.get(1, {}).get(test, [])) + list(notes.get(2, {}).get(test, [])) + sorted(class_notes.get(test.rsplit(".", 1)[0], ()))
        if len(a) != len(b):
            reasons.append("the number of runs differs between two passes")
        keep = []
        for x, y in zip(a, b):
            same = all(x[k] == y[k] for k in ("args", "env", "stdin", "cwd", "code", "out_sha", "err_sha", "after", "files"))
            if not same:
                keys = [k for k in ("args", "env", "stdin", "cwd", "code", "out_sha", "err_sha", "after", "files") if x[k] != y[k]]
                reasons.append("a run differs between two passes (time, path, random value or a file that changes): " + ",".join(keys) + (" | " + json.dumps(x["args"])[:200] + " vs " + json.dumps(y["args"])[:200] if "args" in keys else ""))
                break
            keep.append(x)
        if len(json.dumps(keep)) > MAX_METHOD_BYTES:
            reasons.append("the recording of the method is too big")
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
    lines = ["// GENERATED by devtools/record_clis.py (do not edit): one YumiScript test per Python method; each replays the recorded runs of the Python CLI on the native `yumiscript` CLI",
             "// and compares the exit status, the sha-256 of both outputs and of every file of the working directory.  Recording directory: %s" % rel,
             'import "../../selfhost/build/mtest.yus" as mt',
             'import "cliruns_lib.yus" as lib',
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

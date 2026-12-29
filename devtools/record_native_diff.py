#!/usr/bin/env python3
"""Record the runs of NATIVE programs made by the existing unittest modules (devtools: needed only to TAKE a recording, never shipped).  G.3: native-differential.

usage: record_native_diff.py -o OUT.json test_module_or_class_or_method [...]

The native tests compile a program (inline text written by the test, or a program of the repository) with the native driver (`yumiscript run selfhost/native/native_main.yus -- SRC OUT [flags]`,
run by Python), run the produced ELF (arguments, standard input, environment, working directory) and compare with the Python oracle (`python3 yumiscript.py run`, CPython libraries, os.stat)
or with an expectation computed in the test.  Here subprocess.run is hooked and the runs of one test form a SESSION (as in record_tools.py), in order, in the same directories:
  build step   the compile of a program: the program (a repository path, or the text of the file and of the files it imports, in "programs"), its flags, the exit status and the
               messages of the compiler, the files of the scratch directories afterwards
  run step     the run of a binary that a build made (recognised by the hash of the file): argv, cwd, env, stdin, what the test wrote since the previous step ("setup"), exit status,
               standard output and error, the files of the scratch directories afterwards (kind, permission bits, hash)
The oracle runs themselves (`python3 yumiscript.py run`) are not steps: the test passed, so the native answer that is recorded equals the oracle's (modulo the normalisation the test applies);
the replay (selfhost/build/replay_native.yus, YumiScript tools only) builds the programs with the YumiScript compiler of the repository and runs them for real.
A test is `replayed` only when everything it ran with a native binary is in the recording and nothing else of the test depends on Python: the "notes" of a test name what is not
(external tools such as strace, a resource limit set in the child, the ELF checker of the test, a Popen of a binary); such a test is `partial` and stays Python.

Manifest (format 3): {"format": 3, "kind": "native", "modules", "programs": {key: {"path" | "files", "main", "flags"}}, "blobs", "sessions": [...], "methods": {test id: {"status", "notes", "steps"}}}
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
TMP = Path(tempfile.gettempdir()).resolve()
MAX_FILES = 1500
MAX_BYTES = 12_000_000
MAX_ONE = 2_000_000   # one file that is not a copy of a repository file
real_run = subprocess.run
real_popen = subprocess.Popen

state = {"prefix": "p", "test": "?", "seen": 0, "recorded": 0, "dropped": {}, "popen": 0, "errors": [], "examples": []}
tools = {}        # sha of a built binary -> repository path of its source
sha_cache = {}
sessions = {}     # (test, ) -> session
accounts = {}     # test -> {'steps', 'notes'}
blobs = {}


def drop(reason, example=None):
    state["dropped"][reason] = state["dropped"].get(reason, 0) + 1
    if example and len(state["examples"]) < 10:
        state["examples"].append("%s: %s" % (reason, example))


def file_sha(path):
    path = Path(path)
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key not in sha_cache:
        sha_cache[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return sha_cache[key]


def is_elf(path):
    try:
        with open(path, "rb") as handle:
            return handle.read(4) == b"\x7fELF"
    except OSError:
        return False


def tool_of(path):
    """the key of the program (a repository tool: its path; a native build: "@pNNNN") that this file is a build of, else None"""
    path = Path(path)
    try:
        if not path.is_file() or path.is_symlink() or not is_elf(path):
            return None
    except OSError:
        return None
    return tools.get(file_sha(path))


PATH_PATTERN = re.compile("(?:" + re.escape(str(TMP)) + "|" + re.escape(str(ROOT)) + ")/[^\\s:'\",=\\]\\)]+")


def snapshot(root):
    """{rel: entry} for every file, directory and symlink under root; entry: {'k': 'f'|'d'|'l', 'm', 'data'|'tool'|'to'}; None when over the limits"""
    out, total = {}, 0
    root = Path(root)
    if not root.is_dir():
        return None
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            out[rel] = {"k": "l", "to": os.readlink(p)}
        elif p.is_dir():
            out[rel] = {"k": "d"}
        elif p.is_file():
            mode = p.stat().st_mode & 0o777
            src = tool_of(p)
            if src:
                out[rel] = {"k": "f", "m": mode, "tool": src, "name": p.name}
                continue
            data = p.read_bytes()
            if len(data) > MAX_ONE and not repo_file_of(data):
                state["why"] = "%s is %d bytes" % (rel, len(data))
                return None
            total += len(data)
            if len(out) >= MAX_FILES or total > MAX_BYTES:
                state["why"] = "%d files, %d bytes, at %s (%d bytes)" % (len(out), total, rel, len(data))
                return None
            out[rel] = {"k": "f", "m": mode, "data": data}
        else:
            return None
    return out


class Norm:
    def __init__(self, roots, binaries):
        self.pairs = [(path, "{TOOL:%s}" % src) for path, src in binaries]
        self.pairs += [(r, "{T%d}" % i) for i, r in enumerate(roots)]
        self.pairs.append((str(ROOT), "{ROOT}"))
        self.pairs.append((str(TMP), "{TMP}"))
        self.pairs.sort(key=lambda p: -len(p[0]))

    def __call__(self, text):
        for old, new in self.pairs:
            text = text.replace(old, new)
        return text


def sig(entry, norm):
    """the compact signature that replay compares: kind:mode:hash"""
    if entry["k"] == "d":
        return "d"
    if entry["k"] == "l":
        return "l"
    if "tool" in entry:
        return "x:%o:%s" % (entry["m"], entry["tool"])
    try:
        text = norm(entry["data"].decode("utf-8"))
        return "t:%o:%s" % (entry["m"], hashlib.sha256(text.encode()).hexdigest()[:20])
    except UnicodeDecodeError:
        return "b:%o:%s" % (entry["m"], hashlib.sha256(entry["data"]).hexdigest()[:20])


repo_index = {}


def repo_file_of(data):
    """the repository file with exactly this content (the tests copy repository files into their scratch directories): replay reads it from the repository"""
    if not repo_index:
        listing = real_run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True).stdout.split(b"\0")
        for name in listing:
            p = ROOT / name.decode()
            if name and p.is_file() and p.stat().st_size <= 32_000_000 and not p.is_symlink():
                repo_index.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), name.decode())
        repo_index[""] = ""
    return repo_index.get(hashlib.sha256(data).hexdigest())


def blob_of(entry, norm):
    if "tool" in entry:
        return {"tool": entry["tool"]}
    ref = repo_file_of(entry["data"]) if len(entry["data"]) > 200 else None
    try:
        text = entry["data"].decode("utf-8")
        body = {"t": norm(text)}
        if ref and norm(text) != text:
            ref = None
    except UnicodeDecodeError:
        body = {"b64": base64.b64encode(entry["data"]).decode()}
    if ref:
        body = {"ref": ref}
    bid = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    blobs[bid] = body
    return bid


def text_of(value):
    if value is None:
        return ""
    return value if isinstance(value, str) else value.decode("utf-8", "replace")


IMPORT = re.compile(r'^\s*(?:import|from)\s+"([^"]+)"', re.M)
EXTERNAL = {"strace", "readelf", "objdump", "ltrace", "valgrind", "gdb", "ldd", "file", "nm", "perf", "qemu-x86_64", "gcc", "cc", "clang"}
programs = {}       # key -> {"path" | "files", "main", "flags"}
program_keys = {}   # canonical json -> key
builds = []         # (test, key) of every build seen


tracked_files = set()
tracked_tops = set()


def load_tracked():
    if not tracked_files:
        listing = real_run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True).stdout.split(b"\0")
        for name in listing:
            if name:
                tracked_files.add(name.decode())
                tracked_tops.add(name.decode().split("/")[0])


def tracked(path):
    """a file of the repository (not a probe that a test wrote into the checkout)"""
    load_tracked()
    try:
        return str(Path(path).resolve().relative_to(ROOT)) in tracked_files
    except ValueError:
        return False


def scratch_in_repo(path):
    """the directory under the repository root that a test made for itself (tempfile.TemporaryDirectory(dir=ROOT)): its first component is not a tracked name"""
    load_tracked()
    try:
        first = Path(path).resolve().relative_to(ROOT).parts[0]
    except (ValueError, IndexError):
        return None
    return ROOT / first if first not in tracked_tops else None


def note(test, text):
    acct(test)["notes"].add(text)


def acct(test):
    return accounts.setdefault(test, {"steps": 0, "notes": set()})


def import_closure(main):
    """the main file and the files it imports by a relative path (all inside its own directory tree); None when a file cannot be read as text"""
    base = main.parent
    found, todo = {}, [main]
    while todo:
        f = todo.pop()
        rel = os.path.relpath(f, base)
        if rel in found:
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if len(text) > MAX_ONE or len(found) >= 60:
            return None
        found[rel] = text
        for name in IMPORT.findall(text):
            if name.startswith(("std.",)) or "/" not in name and not name.endswith(".yus"):
                continue
            target = (f.parent / name).resolve()
            if target.is_file() and not tracked(target):
                todo.append(target)
    return found


def register_program(source, flags):
    """the key of this program (path or text) with these flags; None when it cannot be recorded"""
    source = Path(source).resolve()
    if ROOT in source.parents and tracked(source):
        entry = {"path": str(source.relative_to(ROOT)), "flags": list(flags)}
    else:
        files = import_closure(source)
        if files is None:
            return None
        entry = {"files": files, "main": os.path.relpath(source, source.parent), "flags": list(flags)}
    canonical = json.dumps(entry, sort_keys=True)
    if canonical not in program_keys:
        program_keys[canonical] = "@%s%04d" % (state["prefix"], len(program_keys) + 1)
        programs[program_keys[canonical]] = entry
    return program_keys[canonical]


def parse_build(argv, kwargs):
    """(source, output, flags) when this call compiles a program with the native driver or with a compiler built from the tree (a program outside the repository, or with flags other than --profile=v3)"""
    for i, a in enumerate(argv):
        if a.endswith("native_main.yus") and i + 3 < len(argv) and argv[i + 1] == "--":
            return argv[i + 2], argv[i + 3], list(argv[i + 4:])
    if len(argv) >= 5 and argv[1] == "build" and "-o" in argv:
        j = argv.index("-o")
        if j + 1 < len(argv):
            flags = argv[3:j] + argv[j + 2:]
            cwd = Path(kwargs.get("cwd") or os.getcwd())
            source = (cwd / argv[2]).resolve()
            if not tracked(source) or any(f != "--profile=v3" for f in flags):
                return argv[2], argv[j + 1], flags
    return None


def note_build(argv, kwargs, result):
    if result.returncode != 0 or len(argv) < 5 or argv[1] != "build" or "-o" not in argv:
        return
    cwd = Path(kwargs.get("cwd") or os.getcwd())
    src = (cwd / argv[2]).resolve()
    out = (cwd / argv[argv.index("-o") + 1]).resolve()
    if ROOT in src.parents and tracked(src) and out.is_file():
        tools[file_sha(out)] = str(src.relative_to(ROOT))


def hooked(*args, **kwargs):
    argv = args[0] if args else kwargs.get("args")
    if not isinstance(argv, (list, tuple)) or not argv or not all(isinstance(a, (str, os.PathLike)) for a in argv):
        return real_run(*args, **kwargs)
    argv = [str(a) for a in argv]
    test = state["test"]
    if os.path.basename(argv[0]) in EXTERNAL:
        note(test, "external tool " + os.path.basename(argv[0]))
        return real_run(*args, **kwargs)
    build = parse_build(argv, kwargs)
    if build is not None and test == "?":
        # a build made by setUpModule / setUpClass: no session (the program is registered, later runs of the binary find it by its hash)
        result = real_run(*args, **kwargs)
        cwd = Path(kwargs.get("cwd") or os.getcwd())
        key = register_program((cwd / build[0]).resolve(), build[2]) if (cwd / build[0]).exists() else None
        out = (cwd / build[1]).resolve()
        if key and result.returncode == 0 and out.is_file() and is_elf(out):
            tools[file_sha(out)] = key
        return result
    if build is not None:
        state["seen"] += 1
        plan = None
        try:
            plan = prepare(argv, kwargs, None, build)
        except Exception as error:
            state["errors"].append("%s: %r" % (test, error))
        state["in_run"] = True
        try:
            result = real_run(*args, **kwargs)
        finally:
            state["in_run"] = False
        if plan:
            try:
                finish(plan, argv, kwargs, result)
            except Exception as error:  # a recording problem must never change the test
                state["errors"].append("%s: %r" % (test, error))
        else:
            note(test, "a build that is not recorded")
        return result
    src = tool_of(argv[0]) if os.path.sep in argv[0] else None
    if src is None or (len(argv) > 2 and argv[1] == "build" and "-o" in argv):  # repository tools are built again by the replay, not recorded
        result = real_run(*args, **kwargs)
        note_build(argv, kwargs, result)
        return result
    state["seen"] += 1
    if kwargs.get("preexec_fn") is not None:
        note(test, "a limit set in the child (preexec_fn)")
    plan = None
    try:
        plan = prepare(argv, kwargs, src)
    except Exception as error:
        state["errors"].append("%s: %r" % (test, error))
    state["in_run"] = True
    try:
        result = real_run(*args, **kwargs)
    finally:
        state["in_run"] = False
    if plan:
        try:
            finish(plan, argv, kwargs, result)
        except Exception as error:  # a recording problem must never change the test
            state["errors"].append("%s: %r" % (test, error))
    else:
        note(test, "a run that is not recorded")
    return result


def session():
    s = sessions.get(state["test"])
    if s is None:
        s = sessions[state["test"]] = {"test": state["test"], "roots": [], "last": {}, "steps": [], "broken": None, "binaries": [], "tools": {}}
    return s


def prepare(argv, kwargs, src, build=None):
    s = session()
    if s["broken"]:
        drop("session already broken: " + s["broken"].split(" ")[0])
        return None
    strings = list(argv) + [str(kwargs.get("cwd") or "")] + [str(v) for v in (kwargs.get("env") or {}).values()]
    stdin = kwargs.get("input")
    if isinstance(stdin, bytes):
        try:
            stdin = stdin.decode("utf-8")
        except UnicodeDecodeError:
            stdin = False
    if any("http://" in x or "https://" in x or "127.0.0.1" in x or "localhost" in x for x in strings + ([stdin] if isinstance(stdin, str) else [])):
        s["broken"] = "network"
        drop("network")
        return None
    if stdin is False or (stdin is not None and not isinstance(stdin, str)) or kwargs.get("stdin") not in (None, subprocess.DEVNULL, subprocess.PIPE):
        s["broken"] = "stdin"
        drop("stdin that is not text")
        return None
    if isinstance(kwargs.get("stdout"), (int,)) and kwargs.get("stdout") not in (subprocess.PIPE, subprocess.DEVNULL) or hasattr(kwargs.get("stdout"), "write"):
        s["broken"] = "stdout"
        drop("stdout redirected to a file")
        return None
    key = None
    if build is not None:
        cwd = Path(kwargs.get("cwd") or os.getcwd())
        key = register_program((cwd / build[0]).resolve(), build[2])
        if key is None:
            s["broken"] = "program not recordable"
            drop("a program that cannot be recorded as text")
            return None
    binaries = list(s["binaries"])
    tokens = []
    if kwargs.get("cwd"):
        tokens.append(str(kwargs["cwd"]))
    for x in strings + ([stdin] if isinstance(stdin, str) else []):
        tokens += [m.group(0).rstrip(".,;") for m in PATH_PATTERN.finditer(x)]
    for token in tokens:
        path = Path(token)
        if path.is_file() and tool_of(path):
            # a binary inside a scratch directory is a file of that directory (the replay writes it there); one outside any is a placed tool
            inside = (path.parent != TMP and TMP in path.parent.parents) or (ROOT in path.parent.parents and scratch_in_repo(path.parent) is not None)
            if not inside and (token, tool_of(path)) not in binaries:
                binaries.append((token, tool_of(path)))
            if not inside:
                continue
        while not path.exists() and path != TMP:
            path = path.parent
        if path.is_file():
            path = path.parent
        if path.is_dir() and ROOT in path.parents and scratch_in_repo(path) is not None:
            path = scratch_in_repo(path)
            s.setdefault("repo_roots", set()).add(str(path))
        elif path == TMP or not path.is_dir() or TMP not in path.parents:
            continue
        if any(path == Path(r) or Path(r) in path.parents for r in s["roots"]):
            continue
        s["roots"] = [r for r in s["roots"] if path not in Path(r).parents] + [str(path)] if any(path in Path(r).parents for r in s["roots"]) else s["roots"] + [str(path)]
    s["binaries"] = binaries
    for token, t in binaries:
        s["tools"].setdefault(t, Path(token).name)
    if src is not None:
        s["tools"].setdefault(src, Path(argv[0]).name)
        for sibling in Path(argv[0]).parent.iterdir():
            st = tool_of(sibling) if sibling.is_file() else None
            if st and not (sibling.parent != TMP and TMP in sibling.parent.parents):
                s["tools"].setdefault(st, sibling.name)
    now = {}
    for i, r in enumerate(s["roots"]):
        snap = snapshot(r)
        if snap is None:
            s["broken"] = "limits or not a directory"
            drop("fixture over the limits or not a directory", r + " " + state.get("why", ""))
            return None
        now[i] = snap
    return {"s": s, "src": src, "now": now, "stdin": stdin, "build": build, "key": key}


def finish(plan, argv, kwargs, result):
    s, now = plan["s"], plan["now"]
    norm = Norm(s["roots"], s["binaries"])
    if isinstance(result.stdout, bytes) and result.stdout.decode("utf-8", "replace").encode() != result.stdout:
        s["broken"] = "binary output"
        drop("binary output")
        return
    # what changed between the end of the previous step and now = what the test wrote
    setup = []
    for i, snap in now.items():
        last = s["last"].get(i, {})
        for rel, e in snap.items():
            if last.get(rel) is not None and sig(last[rel], norm) == sig(e, norm):
                continue
            if e["k"] == "l":
                if rel in last and last[rel]["k"] == "l" and last[rel]["to"] == e["to"]:
                    continue
                setup.append({"root": i, "op": "symlink", "path": rel, "to": norm(e["to"])})
                continue
            if e["k"] == "d":
                setup.append({"root": i, "op": "mkdir", "path": rel})
            else:
                if "tool" in e:
                    s["tools"].setdefault(e["tool"], e["name"])
                op = {"root": i, "op": "write", "path": rel, "m": e["m"]}
                b = blob_of(e, norm)
                op["tool" if isinstance(b, dict) else "blob"] = b["tool"] if isinstance(b, dict) else b
                setup.append(op)
        for rel in last:
            if rel not in snap:
                setup.append({"root": i, "op": "remove", "path": rel})
    cwd = str(kwargs.get("cwd") or ROOT)
    env = kwargs.get("env")
    inherit = env is None or all(k in env for k in os.environ if k != "PATH")
    env_out = {}
    for k, v in (env or {}).items():
        if inherit and os.environ.get(k) == v:
            continue
        env_out[k] = norm(str(v))
    build = plan["build"]
    if build is not None and "files" in programs[plan["key"]]:
        # a program that names its scratch directory (a database file next to it) is a template: the replay writes it with its own directories
        entry = programs[plan["key"]]
        texts = {k: norm(v) for k, v in entry["files"].items()}
        if texts != entry["files"]:
            entry["files"], entry["templated"] = texts, True
    if build is not None:
        # the output of a successful build is a native binary of this program: later runs recognise it by its hash
        out = (Path(cwd) / build[1]).resolve() if not Path(build[1]).is_absolute() else Path(build[1])
        if result.returncode == 0 and out.is_file() and is_elf(out):
            tools[file_sha(out)] = plan["key"]
            s["tools"].setdefault(plan["key"], out.name)
    after_now = {}
    for i, r in enumerate(s["roots"]):
        snap = snapshot(r)
        if snap is None:
            s["broken"] = "limits after the run"
            drop("fixture over the limits or not a directory", r + " " + state.get("why", ""))
            return
        after_now[i] = snap
    if build is not None:
        srcpath = (Path(cwd) / build[0]).resolve()
        step = {"build": plan["key"], "out": norm(str(out)), "src": norm(str(srcpath)), "cwd": norm(cwd), "env": {}, "inherit": True, "stdin": None, "merge": False, "setup": setup, "argv": []}
    else:
        step = {"tool": plan["src"], "argv": [norm(a) for a in argv], "cwd": norm(cwd), "env": env_out, "inherit": bool(inherit),
                "stdin": None if plan["stdin"] is None else norm(plan["stdin"]), "merge": kwargs.get("stderr") == subprocess.STDOUT, "setup": setup}
    step.update({"code": result.returncode, "stdout": norm(text_of(result.stdout)), "stderr": norm(text_of(result.stderr)),
                 "after": {str(i): {rel: sig(e, norm) for rel, e in snap.items()} for i, snap in after_now.items()}})
    if build is None and result.returncode == 0:
        # the size of an executable named on the command line (a program built for this session: its size is the compiler's of the day and holds the build paths)
        # printed by the program is recorded as {SIZE:i}, the size of argument i; the replay puts in the size of the file it built (the test compares with
        # `that_file.stat().st_size`, test_native_system.test_reads_transforms_and_writes_an_executable)
        for i, a in enumerate(argv):
            f = Path(cwd) / a if i > 0 else None
            if f is not None and f.is_file() and is_elf(f):
                step["stdout"] = re.sub(r"(?<![0-9])%d(?![0-9])" % f.stat().st_size, "{SIZE:%d}" % i, step["stdout"])
    if build is None and plan["src"] == "tests/g2_programs/fs_probe.yus" and len(argv) >= 3 and argv[1] in ("stat", "lstat") and str(argv[2]).startswith("/dev"):
        # `probe stat|lstat /dev/...` prints the kind, size, mode and time of a file of the HOST (/dev/null, /dev): only the kind is the product's answer
        # (test_native_fsx.test_special_file_kind asserts `.split()[0]`); the step keeps that first word (field stdout_word0, selfhost/build/replay_native.yus)
        words = step["stdout"].split()
        step["stdout"] = words[0] if words else ""
        step["stdout_word0"] = True
    s["steps"].append(step)
    s["last"] = after_now
    state["recorded"] += 1
    acct(state["test"])["steps"] += 1


class CountingPopen(real_popen):
    """a native binary that a test starts with Popen (a live process, a signal, a pipe) is not a step: the test is `partial`"""
    def __init__(self, args, *a, **k):
        try:
            first = str(args[0]) if isinstance(args, (list, tuple)) and args else None
            if first and os.path.sep in first and tool_of(first) and not state.get("in_run"):
                state["popen"] += 1
                note(state["test"], "a native binary started with Popen")
        except Exception:
            pass
        super().__init__(args, *a, **k)


class Result(unittest.TextTestResult):
    """a test that did not pass (failure, error, skip, expected failure) is not a reference: its steps are dropped"""
    def startTest(self, test):
        state["test"] = test.id()
        super().startTest(test)

    def stopTest(self, test):
        state["test"] = "?"
        super().stopTest(test)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self._not_a_reference(test, "a subtest failed")
        super().addSubTest(test, subtest, err)

    def _not_a_reference(self, test, why):
        s = sessions.get(test.id())
        if s and s["steps"]:
            state["unreliable"] = state.get("unreliable", 0) + len(s["steps"])
            s["steps"] = []
            s["broken"] = why

    def addFailure(self, test, err):
        self._not_a_reference(test, "the test failed")
        super().addFailure(test, err)

    def addError(self, test, err):
        self._not_a_reference(test, "the test errored")
        super().addError(test, err)

    def addSkip(self, test, reason):
        self._not_a_reference(test, "the test was skipped")
        super().addSkip(test, reason)

    def addExpectedFailure(self, test, err):
        self._not_a_reference(test, "expected failure")
        super().addExpectedFailure(test, err)


def count_elf_checks():
    """the tests of the native backend check the produced ELF with check_elf (Python): count the calls per test, the replay checks every built binary itself"""
    import test_native_backend
    original = test_native_backend.check_elf

    def counting(test, path):
        acct(state["test"])["elf"] = True
        return original(test, path)
    test_native_backend.check_elf = counting


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--prefix", default="p", help="a letter or two that make the program keys of this manifest unique among the manifests replayed together")
    parser.add_argument("modules", nargs="+")
    options = parser.parse_args()
    state["prefix"] = options.prefix
    sys.path.insert(0, str(ROOT / "tests"))
    sys.path.insert(0, str(ROOT))
    subprocess.run = hooked
    subprocess.Popen = CountingPopen
    count_elf_checks()
    suite = unittest.defaultTestLoader.loadTestsFromNames(options.modules)
    outcome = unittest.TextTestRunner(resultclass=Result, verbosity=1).run(suite)
    subprocess.run = real_run
    subprocess.Popen = real_popen
    out, methods = [], {}
    for s in sessions.values():
        if not s["steps"]:
            continue
        out.append({"id": "s%04d" % (len(out) + 1), "tests": [s["test"]], "roots": len(s["roots"]), "root_names": [Path(r).name for r in s["roots"]], "tools": s["tools"], "steps": s["steps"], "prefix_only": bool(s["broken"]),
                    "repo_roots": [i for i, r in enumerate(s["roots"]) if r in s.get("repo_roots", set())]})
    by_test = {s["tests"][0]: s for s in out}
    for test, a in sorted(accounts.items()):
        s = by_test.get(test)
        if s is None:
            continue
        notes = sorted(a["notes"])
        if s["prefix_only"]:
            notes.append("recording stopped: " + str(sessions[test]["broken"]))
        methods[test] = {"status": "replayed" if not notes else "partial", "notes": notes, "steps": len(s["steps"]), "elf": bool(a.get("elf")), "session": s["id"]}
    used = {k for s in out for k in s["tools"] if k.startswith("@")}
    used |= {st["build"] for s in out for st in s["steps"] if "build" in st}
    manifest = {"format": 3, "kind": "native", "modules": options.modules, "seen": state["seen"], "dropped": state["dropped"], "examples": state["examples"], "unreliable_steps": state.get("unreliable", 0),
                "programs": {k: v for k, v in programs.items() if k in used}, "blobs": blobs, "sessions": out, "methods": methods}
    Path(options.output).parent.mkdir(parents=True, exist_ok=True)
    Path(options.output).write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print("native runs seen %d, steps recorded %d in %d sessions (%d methods, %d replayed), dropped %s, %d steps of tests that did not pass dropped; the tests ran %d, %d failures, %d errors, %d skipped" % (
        state["seen"], state["recorded"] - state.get("unreliable", 0), len(out), len(methods), sum(1 for m in methods.values() if m["status"] == "replayed"), state["dropped"], state.get("unreliable", 0),
        outcome.testsRun, len(outcome.failures), len(outcome.errors), len(outcome.skipped)))
    for line in state["errors"][:10]:
        print("recording error:", line)
    return 0 if outcome.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

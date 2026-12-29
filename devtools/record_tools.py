#!/usr/bin/env python3
"""Record the runs of YumiScript TOOLS made by the existing unittest modules (devtools: needed only to TAKE a recording, never shipped).

usage: record_tools.py -o OUT.json test_module_or_class_or_method [...]

While the tests run, subprocess.run is hooked.  A run is recorded when argv[0] is a YumiScript tool: a binary that the same test run built from a source of this repository
with `<compiler> build SRC -o OUT` (recognised by the hash of the file, so copies count too).  The runs of one test form a SESSION, replayed in order in the same
directories.  A step holds:
  argv, cwd, env, stdin          (paths normalised: the repository -> {ROOT}, the i-th temporary directory -> {T<i>}, a tool binary -> {TOOL:src})
  setup                          what the test (Python) changed in the temporary directories since the previous step: files written (content, permission bits), removed
  code, stdout, stderr           the result
  after                          every file of those directories after the run: kind, permission bits and a hash of the (normalised) content; symlinks by target
No time is recorded.  Whether a session is reproducible is decided by REPLAYING it (devtools/merge_tools.py): what does not reproduce is moved to `excluded`.
Not recorded (counted): network (127.0.0.1, http://), a symlink or special file made by the test itself, stdin that is not text, binary output, a fixture over the limits,
Popen launches.

The manifest is replayed by selfhost/build/replay.yus with YumiScript tools only.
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
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import merge_tools  # noqa: E402  (mask_times, order_progress: the masking of the outputs)
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.gettempdir()).resolve()
MAX_FILES = 20000
MAX_BYTES = 80_000_000
MAX_ONE = 5_000_000   # one file that is not a copy of a repository file (a manifest must stay under the 8 MiB that read_text reads; merge_tools splits and excludes what does not fit)
real_run = subprocess.run
real_popen = subprocess.Popen

state = {"test": "?", "seen": 0, "recorded": 0, "dropped": {}, "popen": 0, "errors": [], "examples": []}
tools = {}        # sha of a built binary -> repository path of its source
sha_cache = {}
sessions = {}     # (test, ) -> session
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


def tool_of(path):
    path = Path(path)
    try:
        if not path.is_file() or path.stat().st_size < 10000:
            return None
    except OSError:
        return None
    return tools.get(file_sha(path))


PATH_PATTERN = re.compile(re.escape(str(TMP)) + r"/[^\s:'\",=\]\)]+")


def snapshot(root):
    """{rel: entry} for every file, directory and symlink under root; entry: {'k': 'f'|'d'|'l', 'm', 'data'|'tool'|'to'}; None when over the limits"""
    out, total = {}, 0
    root = Path(root)
    if not root.is_dir():
        return None
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if "__pycache__" in p.relative_to(root).parts:
            continue  # the bytecode cache of a python3 the tool started: interpreter- and time-dependent, never a result (replay_tools is_bytecode_cache)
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
            size = p.stat().st_size
            if size > MAX_ONE and not repo_file_of_hash(file_sha(p)):
                # too big for a manifest: only its hash is kept.  It is fine while a TOOL makes it (the replay makes it again and compares the hash); a step in which the TEST
                # writes or changes it ends the session there (see finish)
                out[rel] = {"k": "f", "m": mode, "big": file_sha(p), "size": size}
                continue
            data = p.read_bytes()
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
    if "big" in entry:
        return "b:%o:%s" % (entry["m"], entry["big"][:20])
    if "tool" in entry:
        return "x:%o:%s" % (entry["m"], entry["tool"])
    try:
        if len(entry["data"]) > TEXT_LIMIT:
            raise UnicodeDecodeError("utf-8", b"", 0, 1, "read_text of the replay does not read more than 8 MiB: such a file is a binary one there")
        text = norm(entry["data"].decode("utf-8"))
        masked = merge_tools.order_progress(merge_tools.mask_times(text))
        if masked != text:
            # a text file with elapsed times (testrun's out/SUMMARY: "PASS x (0.0 s, ...)"): the times depend on the load of the machine, so the file is hashed with
            # them masked and the progress lines ordered, exactly as the outputs are (replay_tools.yus file_sig does the same for an "m:" entry)
            return "m:%o:%s" % (entry["m"], hashlib.sha256(masked.encode()).hexdigest()[:20])
        return "t:%o:%s" % (entry["m"], hashlib.sha256(text.encode()).hexdigest()[:20])
    except UnicodeDecodeError:
        return "b:%o:%s" % (entry["m"], hashlib.sha256(entry["data"]).hexdigest()[:20])


TEXT_LIMIT = 8 * 1024 * 1024
repo_index = {}


def repo_file_of_hash(digest):
    repo_file_of(b"")   # builds the index
    return repo_index.get(digest)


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


def note_build(argv, kwargs, result):
    if result.returncode != 0 or len(argv) < 5 or argv[1] != "build" or "-o" not in argv:
        return
    cwd = Path(kwargs.get("cwd") or os.getcwd())
    src = (cwd / argv[2]).resolve()
    out = (cwd / argv[argv.index("-o") + 1]).resolve()
    if ROOT in src.parents and out.is_file():
        tools[file_sha(out)] = str(src.relative_to(ROOT))


def hooked(*args, **kwargs):
    argv = args[0] if args else kwargs.get("args")
    if not isinstance(argv, (list, tuple)) or not argv or not all(isinstance(a, (str, os.PathLike)) for a in argv):
        return real_run(*args, **kwargs)
    argv = [str(a) for a in argv]
    src = tool_of(argv[0]) if os.path.sep in argv[0] else None
    if src is None or (len(argv) > 2 and argv[1] == "build" and "-o" in argv):  # builds are made again by the replay, not recorded
        result = real_run(*args, **kwargs)
        note_build(argv, kwargs, result)
        return result
    state["seen"] += 1
    plan = None
    try:
        plan = prepare(argv, kwargs, src)
    except Exception as error:
        state["errors"].append("%s: %r" % (state["test"], error))
    result = real_run(*args, **kwargs)
    if plan:
        try:
            finish(plan, argv, kwargs, result)
        except Exception as error:  # a recording problem must never change the test
            state["errors"].append("%s: %r" % (state["test"], error))
    return result


def session():
    s = sessions.get(state["test"])
    if s is None:
        s = sessions[state["test"]] = {"test": state["test"], "roots": [], "last": {}, "steps": [], "broken": None, "binaries": [], "tools": {}}
    return s


def prepare(argv, kwargs, src):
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
    binaries = list(s["binaries"])
    tokens = []
    if kwargs.get("cwd"):
        tokens.append(str(kwargs["cwd"]))
    for x in strings + ([stdin] if isinstance(stdin, str) else []):
        tokens += [m.group(0).rstrip(".,;") for m in PATH_PATTERN.finditer(x)]
    for token in tokens:
        path = Path(token)
        if path.is_file() and tool_of(path):
            if (token, tool_of(path)) not in binaries:
                binaries.append((token, tool_of(path)))
            continue
        while not path.exists() and path != TMP:
            path = path.parent
        if path.is_file():
            path = path.parent
        if path == TMP or not path.is_dir() or TMP not in path.parents:
            continue
        if any(path == Path(r) or Path(r) in path.parents for r in s["roots"]):
            continue
        s["roots"] = [r for r in s["roots"] if path not in Path(r).parents] + [str(path)] if any(path in Path(r).parents for r in s["roots"]) else s["roots"] + [str(path)]
    s["binaries"] = binaries
    for token, t in binaries:
        s["tools"].setdefault(t, Path(token).name)
        for sibling in Path(token).parent.iterdir():  # the tools find each other next to themselves
            st = tool_of(sibling) if sibling.is_file() else None
            if st:
                s["tools"].setdefault(st, sibling.name)
    s["tools"].setdefault(src, Path(argv[0]).name)
    for sibling in Path(argv[0]).parent.iterdir():
        st = tool_of(sibling) if sibling.is_file() else None
        if st:
            s["tools"].setdefault(st, sibling.name)
    now = {}
    for i, r in enumerate(s["roots"]):
        snap = snapshot(r)
        if snap is None:
            s["broken"] = "limits or not a directory"
            drop("fixture over the limits or not a directory", r + " " + state.get("why", ""))
            return None
        now[i] = snap
    return {"s": s, "src": src, "now": now, "stdin": stdin}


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
                if "big" in e:
                    s["broken"] = "the test writes a fixture of %d bytes (over the limit of a manifest)" % e["size"]
                    drop("fixture written by the test over the limit of a manifest", rel)
                    return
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
    after_now = {}
    for i, r in enumerate(s["roots"]):
        snap = snapshot(r)
        if snap is None:
            s["broken"] = "limits after the run"
            drop("fixture over the limits or not a directory", r + " " + state.get("why", ""))
            return
        after_now[i] = snap
    step = {"tool": plan["src"], "argv": [norm(a) for a in argv], "cwd": norm(cwd), "env": env_out, "inherit": bool(inherit),
            "stdin": None if plan["stdin"] is None else norm(plan["stdin"]), "merge": kwargs.get("stderr") == subprocess.STDOUT, "setup": setup,
            "code": result.returncode, "stdout": norm(text_of(result.stdout)), "stderr": norm(text_of(result.stderr)),
            "after": {str(i): {rel: sig(e, norm) for rel, e in snap.items()} for i, snap in after_now.items()}}
    s["steps"].append(step)
    s["last"] = after_now
    state["recorded"] += 1


class CountingPopen(real_popen):
    def __init__(self, args, *a, **k):
        try:
            first = str(args[0]) if isinstance(args, (list, tuple)) else None
            if first and os.path.sep in first and tool_of(first) and not state.get("in_run"):
                state["popen"] += 1
        except Exception:
            pass
        super().__init__(args, *a, **k)


class Result(unittest.TextTestResult):
    """a test that did not pass (failure, error, skip, expected failure) is not a reference: its steps are dropped"""
    def startTest(self, test):
        state["test"] = test.id()
        super().startTest(test)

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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("modules", nargs="+")
    options = parser.parse_args()
    sys.path.insert(0, str(ROOT / "tests"))
    sys.path.insert(0, str(ROOT))
    subprocess.run = hooked
    suite = unittest.defaultTestLoader.loadTestsFromNames(options.modules)
    outcome = unittest.TextTestRunner(resultclass=Result, verbosity=1).run(suite)
    subprocess.run = real_run
    out, broken = [], {}
    for s in sessions.values():
        if s["broken"]:
            broken[s["test"]] = s["broken"]
        if not s["steps"] or s["broken"]:
            # a broken session keeps the steps recorded before the break: they are a valid prefix
            if not s["steps"]:
                continue
        out.append({"id": "s%04d" % (len(out) + 1), "tests": [s["test"]], "roots": len(s["roots"]), "root_names": [Path(r).name for r in s["roots"]], "tools": s["tools"], "steps": s["steps"], "prefix_only": bool(s["broken"])})
    manifest = {"format": 2, "kind": "tools", "modules": options.modules, "seen": state["seen"], "dropped": state["dropped"], "examples": state["examples"], "unreliable_steps": state.get("unreliable", 0),
                "blobs": blobs, "sessions": out}
    Path(options.output).parent.mkdir(parents=True, exist_ok=True)
    Path(options.output).write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print("tool runs seen %d, steps recorded %d in %d sessions, dropped %s, %d steps of tests that did not pass dropped; the tests ran %d, %d failures, %d errors, %d skipped" % (
        state["seen"], state["recorded"] - state.get("unreliable", 0), len(out), state["dropped"], state.get("unreliable", 0), outcome.testsRun, len(outcome.failures), len(outcome.errors), len(outcome.skipped)))
    for line in state["errors"][:10]:
        print("recording error:", line)
    return 0 if outcome.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Record the runs of YUMISCRIPT PROGRAMS (the seed compiler, tools built from this tree, native builds and the executables they make) that the existing unittest modules make, to be
replayed by tests/g2_programs/progruns_lib.yus without Python (devtools: needed only to TAKE a recording, never shipped).  G.3, the family `tool-from-temp` / `native-differential`.

usage: record_programs.py -o tests/manifests/progruns/NAME [--tests-out FILE.yus] test_module_or_class_or_method [...]

The unittest modules run as they are, TWICE.  subprocess.run is hooked.  A run is one of
  seed     bootstrap/yumic-seed ARGS                                   replayed with the seed compiler (the same binary)
  build    python3 yumiscript.py run selfhost/native/native_main.yus -- SRC OUT FLAGS (or the Rust VM running that driver): the native backend
           compiling SRC                                                 replayed by the same driver built natively by the seed; the bytes of OUT are compared
  tool     an executable built by the seed from a source of this tree (in the method or in the set-up of its class/module)
                                                                         replayed by building that source with the seed again and running it
  exe      an executable that an earlier run of the SAME method built      replayed by running what the replay of that run built (never a recorded binary)
  cli      python3 yumiscript.py ARGS other than `run`                        replayed on the native `yumiscript` (as record_clis.py)
`python3 yumiscript.py run FILE` is the ORACLE of these tests (the reference execution that the native program is compared with): it runs, is not replayed; its answer is in
the recording as the answer of the program the test compared with it.  Any other program (the Rust VM, a C compiler, git, a shell...) makes the method Python-only, as does an
executable in a saved directory that no run of the method built.  For each run: the directory of the temporary paths it names (or its temporary working directory) is saved
before (an executable built by an earlier run is saved as a reference to it), and the exit status, sha-256 of both outputs and of every file afterwards are recorded.  A method
is replayable when it passed twice, every run is recordable, the two passes agree, and it has at least one program run (methods with only CLI runs belong to record_clis.py).

--rust-native (G.3, the methods whose Python test ALSO runs the optional Rust reference, docs/TOOLCHAIN_BOUNDARY.md zone `reference-rust`, as a second implementation next to
the Python reference).  The Rust binaries are built once before the passes (tests/nativebuild.py; no `cargo` run happens inside a test then) and a call of one of them is
MAPPED to the native YumiScript tool that implements the same contract, with the same program, the same arguments, the same input and the same directory:
  vm     `yumiscript-rt [--max-steps N] FILE.ybc [-- ARGS]`  ->  the native `yumiscript-vm` (selfhost/vm/yumiscript_vm.yus) with the same arguments.  Compared: exit status, sha-256 of the
         standard output, sha-256 of the FIRST line of standard error (field err_first; the contract of both VMs and of the differential tests is "stdout, exit status and
         the first error line are the reference's"), every file of the directory afterwards.
  rcli   the Rust `yumiscript ARGS` (any command but `run DRIVER --`, which stays `build`)  ->  the native `yumiscript` (selfhost/cli/yumiscript.yus) with the same arguments.  Compared:
         exit status, sha-256 of both outputs (in full) and of every file afterwards; an executable that the run made (`yumiscript build`) is compared as "an ELF file is there"
         (value "elf:<sha of the Rust one>"): its bytes are those of a different toolchain, its BEHAVIOUR is compared by the later runs of it (kind exe).
  tool   `yumiscript build SRC -o OUT` of the Rust CLI where SRC is a source of this tree and no other flag is given (a tool the test builds, e.g. selfhost/yumic.yus): OUT
         is the native build of the same source (`--profile=v3`, the product build of the toolchain), and later runs of OUT are `tool` runs as above.
With --rust-native an environment given as {**os.environ, KEY: VALUE} is recorded as its explicit KEYs only (the values inherited from the recording host - its PATH, HOME,
tool locations - are not part of the test; field env_base "default": the replay starts from its default environment and adds them).
The recorded answer of a mapped run is the answer of the Rust binary in a test that PASSED twice; the test compared it with the Python reference (or with literal expected
values), so for what the test asserts it is the reference's answer, and the replay compares at least that much (it is stricter where the recording holds more than the test
asserted: a difference there fails the replay and the method stays Python - never the other way round).  Not mapped (the method stays Python, with a note): a cargo run inside a
test, a Popen or a run with a string command of a Rust binary, a Rust binary copied into a saved directory, `yumiscript-rt` with a source file.  A method whose ESSENTIAL
assertion is about the Rust binary itself (its build, its size, its speed, a Rust-only option) is never registered even when its replay passes: docs/G3_RUST_REFERENCE_ONLY.md.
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
SEED = (ROOT / "bootstrap" / "yumic-seed").resolve()
DRIVER = (ROOT / "selfhost" / "native" / "native_main.yus").resolve()
SEED_SHA = hashlib.sha256(SEED.read_bytes()).hexdigest()
MAX_FILES = 400
MAX_BYTES = 6_000_000
MAX_METHOD_BYTES = 24_000_000
real_run = subprocess.run
real_popen = subprocess.Popen
real_system = os.system
OUTSIDE = "(outside a test)"
state = {"test": OUTSIDE, "pass": 0, "depth": 0}
runs = {}
notes = {}
outside = {}
class_notes = {}
tool_shas = {}      # sha-256 of such an executable -> the same
tools = {}          # resolved path of an executable the seed built from a source of this tree -> {"src": rel, "flags": [...]}
made = {}           # pass -> {sha of an executable a recorded run made: [the runs needed to make it again, that run last]} (any method: a class may share its directory)
produced = {}       # (pass, test) -> {sha of a file a run made: True}
SEQ = {}            # id(row) -> the order rows were recorded in
RUST = {"on": False, "bins": {}, "shas": set()}   # --rust-native: resolved path of a Rust binary -> "vm" (yumiscript-rt) | "rcli" (yumiscript)
RANDOM_NAME = re.compile(r"tmp[a-z0-9_]{8}(?![a-z0-9_])")
KEEP_ENV_PREFIX = ("YUMI_",)
SKIP_ENV = ("YUMI_HELPER_DIR", "YUMI_TEMPLATES", "YUMI_BIN", "YUMI_NATIVE_VM", "YUMI_SEED", "YUMI_ROOT")


def note(why):
    if os.environ.get("RECORD_DEBUG"):
        print("NOTE", state["pass"], state["test"], why, state.get("argv"), file=sys.stderr)
    if state["test"] == OUTSIDE:
        outside.setdefault(state["pass"], []).append(why)
        return
    notes.setdefault(state["pass"], {}).setdefault(state["test"], []).append(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def resolved(p):
    try:
        return Path(str(p)).resolve()
    except Exception:
        return None


def tmp_root():
    return Path(tempfile.gettempdir()).resolve()


def under(path, parent):
    return path is not None and (path == parent or parent in path.parents)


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


def is_text(data):
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def random_names(texts):
    names = []
    for text in texts:
        for name in RANDOM_NAME.findall(text):
            if name not in names:
                names.append(name)
    return [(name, "tmpR%d" % (i + 1)) for i, name in enumerate(names)]


def classify(argv):
    """(kind, details) of a call, or (None, why) when it is not recordable, or ("oracle", None)"""
    if not isinstance(argv, (list, tuple)) or not argv:
        return None, "a command given as a string"
    argv = [str(a) for a in argv]
    first = resolved(argv[0])
    if RUST["on"] and first is not None and str(first) in RUST["bins"]:
        if RUST["bins"][str(first)] == "vm":
            if not any(a.endswith(".ybc") for a in argv[1:]):
                return None, "yumiscript-rt runs something other than a .ybc file (not mapped)"
            return "vm", argv[1:]
        rest = argv[1:]
        if rest and rest[0] == "run":
            r = rest[1:]
            if len(r) >= 2 and r[0] == "--max-steps":
                r = r[2:]
            if len(r) >= 2 and resolved(r[0]) == DRIVER and r[1] == "--":
                return "build", r[2:]
        return "rcli", argv[1:]
    if Path(argv[0]).name.startswith("python") and len(argv) > 1 and resolved(argv[1]) == (ROOT / "yumiscript.py"):
        rest = argv[2:]
        if len(rest) >= 3 and rest[0] == "run" and resolved(rest[1]) == DRIVER and rest[2] == "--":
            return "build", rest[3:]
        if rest and rest[0] == "run":
            return "oracle", None
        if rest and rest[-1] in ("-h", "--help"):
            return "oracle", None      # the pages of help are those of selfhost/cli/help.yus: the reference's are no answer that `yumiscript` has to give (its own run is recorded)
        return "cli", rest
    if Path(argv[0]).name.startswith("python"):
        return "oracle", None      # a Python script of the repository (scripts/*.py) or python -c: the reference the test compares the YumiScript program with
    if Path(argv[0]).name == "yumiscript" and len(argv) > 3 and argv[1] == "run" and not (first is not None and str(first) in tools):  # (the native CLI built here is a tool)
        # the Rust VM running the native driver: `yumiscript run [--max-steps N] DRIVER -- SRC OUT FLAGS`
        rest = argv[2:]
        if len(rest) >= 2 and rest[0] == "--max-steps":
            rest = rest[2:]
        if len(rest) >= 2 and resolved(rest[0]) == DRIVER and rest[1] == "--":
            return "build", rest[2:]
        return None, "the Rust VM runs a program (not shipped)"
    if Path(argv[0]).name in ("openssl", "sqlite3"):
        return "system", argv[1:]      # the system programs the toolchain documents as allowed (G.7); replayed by name from PATH
    if first == SEED:
        return "seed", argv[1:]
    if first is not None and str(first) in tools:
        return "tool", argv[1:]
    if first is not None and under(first, tmp_root()) and first.is_file():
        return "exe", argv[1:]
    return None, "another program runs (not recorded): " + Path(argv[0]).name


def hooked_run(argv, *args, **kwargs):
    if state["depth"] > 0:
        return real_run(argv, *args, **kwargs)
    state["depth"] += 1
    state["argv"] = argv
    try:
        kind, details = classify(argv)
        if kind == "oracle":
            return real_run(argv, *args, **kwargs)
        if kind is None:
            note(details)
            return real_run(argv, *args, **kwargs)
        # the OUTPUT of this build is written again: an executable an earlier build left at that path is no tool of this run (seen: a test that builds every
        # example into the same {TMP}/p_plain had that path written {TOOL1} as soon as the first example was remembered as a tool, and the replay then
        # built the previous example with yumic --dump-ir)
        out_arg = details[1] if kind == "build" and len(details) >= 2 else (build_target(details)[1] if kind in ("seed", "tool", "rcli") and build_target(details) else None)
        if out_arg is not None:
            gone = resolved(Path(kwargs.get("cwd") or os.getcwd()) / out_arg)
            if gone is not None:
                tools.pop(str(gone), None)
        if state["test"] == OUTSIDE:
            done = outside_run(kind, [str(a) for a in argv], args, kwargs)
        else:
            done = record(kind, [str(a) for a in argv], args, kwargs)
        if kind == "build":
            remember_build(details, kwargs.get("cwd"), done)
        return done
    finally:
        state["depth"] -= 1


def build_target(args):
    """(source, output, flags) of `build SRC -o OUT FLAGS` or None"""
    if not args or args[0] != "build":
        return None
    src, out, flags, i = None, None, [], 1
    while i < len(args):
        if args[i] == "-o" and i + 1 < len(args):
            out = args[i + 1]
            i += 2
            continue
        if args[i].startswith("-"):
            flags.append(args[i])
        elif src is None:
            src = args[i]
        i += 1
    return (src, out, flags) if src and out else None


def remember_tool(kind, argv, cwd):
    """a build of a source of this tree by the seed, or by a tool the seed (or such a tool) built: its output is a `tool` from now on"""
    if kind not in ("seed", "tool", "rcli"):
        return False
    target = build_target(argv[1:])
    if not target:
        return False
    if kind == "rcli" and target[2]:
        return False
    base = Path(cwd) if cwd else Path(os.getcwd())
    src = resolved(base / target[0])
    out = resolved(base / target[1])
    if src is not None and under(src, ROOT) and not under(src, tmp_root()) and out is not None and out.is_file():
        info = {"src": str(src.relative_to(ROOT)), "flags": target[2]}
        if kind == "rcli":
            info = {"src": str(src.relative_to(ROOT)), "flags": ["--profile=v3"], "from": "rust-build"}
        if kind == "tool":
            info["by"] = tools[str(resolved(argv[0]))]
        tools[str(out)] = info
        tool_shas[sha(out.read_bytes())] = info
        return True
    return False


def remember_build(rest, cwd, done):
    """a native build (the driver on the reference host) of a source of this tree: its output is a `tool` from now on, like a build by the seed - a later run of
    it, in this method or another one, is replayed by building the same source again, also when the build's own run could not be recorded (a module-level
    cache builds a probe once, in whichever method needs it first)"""
    if getattr(done, "returncode", 1) != 0 or len(rest) < 2:
        return
    base = Path(cwd) if cwd else Path(os.getcwd())
    src, out = resolved(base / rest[0]), resolved(base / rest[1])
    flags = [a for a in rest[2:] if a.startswith("-")]
    if src is None or out is None or not out.is_file() or not under(src, ROOT) or under(src, tmp_root()) or flags != list(rest[2:]):
        return
    if "--reproducible" not in flags and not any(x.startswith("--remap-path-prefix") for x in flags):
        flags = flags + ["--absolute-paths"]
    info = {"src": str(src.relative_to(ROOT)), "flags": flags}
    tools[str(out)] = info
    tool_shas[sha(out.read_bytes())] = info


def outside_run(kind, argv, args, kwargs):
    """a run in the set-up of a class or module: a build of a source of the tree is remembered (the replay builds it again); any other run is recorded as a PRELUDE that
    the replay of every method of the next class (of the module when the module changes) runs first, with the same checks"""
    target = build_target(argv[1:]) if kind in ("seed", "tool", "rcli") else None
    if target and tree_source(target[0], kwargs.get("cwd")):
        done = real_run(argv, *args, **kwargs)
        if done.returncode == 0 and remember_tool(kind, argv, kwargs.get("cwd")):
            return done
        note("a build in the set-up of the class or module that failed or is not of a source of this tree")
        return done
    # a build of a program the set-up wrote into a temporary directory is a run of the prelude like any other (the replay builds it again from the saved text)
    return record(kind, argv, args, kwargs)


def tree_source(src, cwd):
    path = resolved((Path(cwd) if cwd else Path(os.getcwd())) / src)
    return path is not None and under(path, ROOT) and not under(path, tmp_root())


class HookedPopen(real_popen):
    def __init__(self, argv, *args, **kwargs):
        if state["depth"] == 0:
            kind, details = classify(argv)
            if kind != "oracle":
                note("a Popen (not recorded): " + str(kind or details))
        super().__init__(argv, *args, **kwargs)


def hooked_system(command):
    note("os.system (not recorded)")
    return real_system(command)


def snapshot(directory, own):
    entries, total = [], 0
    for current, dirs, names in os.walk(directory):
        dirs.sort()
        rel_dir = os.path.relpath(current, directory)
        for name in sorted(dirs):
            full = os.path.join(current, name)
            if os.path.islink(full):
                entries.append({"p": os.path.normpath(os.path.join(rel_dir, name)), "link": os.readlink(full)})     # (os.walk does not enter it)
                continue
            entries.append({"p": os.path.normpath(os.path.join(rel_dir, name)), "d": True})
        for name in sorted(names):
            full = os.path.join(current, name)
            rel = os.path.normpath(os.path.join(rel_dir, name))
            if os.path.islink(full):
                # a symbolic link (also a dangling one or a loop) is saved as its target text; the replay makes the same link (/bin/ln -s)
                entries.append({"p": rel, "link": os.readlink(full)})
                continue
            if not os.path.isfile(full):
                return None, "the saved directory has a special file"
            data = Path(full).read_bytes()
            mode = os.stat(full).st_mode & 0o777
            digest = sha(data)
            if digest in own:
                entries.append({"p": rel, "ref": digest, "m": mode})
                continue
            if digest == SEED_SHA:
                entries.append({"p": rel, "seed": True, "m": mode})
                continue
            if digest in RUST["shas"]:
                return None, "the saved directory has a Rust binary (not mapped): " + rel
            if digest in tool_shas:
                entries.append({"p": rel, "tool": tool_shas[digest], "m": mode, "_sha": digest})
                continue
            if data[:4] == b"\x7fELF":
                return None, "the saved directory has an executable that no run of the method built: " + rel
            total += len(data)
            if len(entries) > MAX_FILES or total > MAX_BYTES:
                return None, "the saved directory is too big"
            entries.append({"p": rel, "b64": base64.b64encode(data).decode("ascii"), "m": mode})
    return entries, None


def after_state(directory, paths):
    out = {}
    for current, dirs, names in os.walk(directory):
        rel_dir = os.path.relpath(current, directory)
        for name in dirs:
            full = os.path.join(current, name)
            out[mask_text(os.path.normpath(os.path.join(rel_dir, name)), paths)] = "link" if os.path.islink(full) else "dir"
        for name in names:
            full = os.path.join(current, name)
            rel = mask_text(os.path.normpath(os.path.join(rel_dir, name)), paths)
            if os.path.islink(full):
                out[rel] = "link"
            elif name.endswith((".sqlite", ".sqlite3", ".db")):
                out[rel] = "database"
            else:
                data = Path(full).read_bytes()
                out[rel] = sha(mask_bytes(data, paths))
    return out


# Paths in a binary position table cannot be masked as UTF-8. Preserve the
# original test and its executable. Independently build a path-mapped image
# with the same reference driver and record its full SHA for portable replay.
portable = {1: {}, 2: {}}


def portable_rows(rows, n):
    import copy
    saved = copy.deepcopy(rows)
    for row in saved:
        for name, digest in row["after"].items():
            row["after"][name] = portable[n].get(digest, digest)
        for entry in row["files"]:
            if "ref" in entry:
                entry["ref"] = portable[n].get(entry["ref"], entry["ref"])
    return saved


def record(kind, argv, args, kwargs):
    tmp = tmp_root()
    cwd_given = kwargs.get("cwd")
    cwd = resolved(cwd_given) if cwd_given is not None else resolved(os.getcwd())
    # the path of a tool built in the set-up (in a directory of its own) is written {TOOLn}; the replay puts the path of the tool it built there
    # (a whole path only: {TMP}/trap_overflow is not a part of {TMP}/trap_overflow_mul_noopt)
    whole = lambda path_: re.compile(re.escape(path_) + r"(?![A-Za-z0-9_.\-])")
    tool_tokens = []
    for path_, info in sorted(tools.items(), key=lambda kv: -len(kv[0])):
        if any(whole(path_).search(a) for a in argv[1:]) or any(whole(path_).search(str(v)) for v in (kwargs.get("env") or {}).values()):
            tool_tokens.append(("{TOOL%d}" % (len(tool_tokens) + 1), path_, info))
    def untool(text):
        for token, path_, _ in tool_tokens:
            text = whole(path_).sub(lambda m: token, text)
        return text
    orig = argv
    argv = [argv[0]] + [untool(a) for a in argv[1:]]
    words = ([argv[0]] if kind == "exe" else []) + argv[1:]
    named = sorted({m for item in words for m in re.findall(re.escape(str(tmp)) + r"/[^\s:=,]+", item)})
    top = None
    if under(cwd, tmp) and cwd != tmp:
        top = cwd
        if any(".." in a.split("/") for a in argv[1:]) and cwd.parent != tmp and under(cwd.parent, tmp):
            top = cwd.parent
    subdirs = None
    if named:
        dirs = [Path(m) if Path(m).is_dir() else Path(m).parent for m in named] + ([top] if top else [])
        top = resolved(os.path.commonpath([str(d) for d in dirs]))
        if top == tmp:
            # paths in several directories of their own (the module's and the test's): each first directory below the temporary directory is saved, as {TMP}/dN
            subdirs = sorted({resolved(d).relative_to(tmp).parts[0] for d in dirs if resolved(d) != tmp})
            if not subdirs or any(not (tmp / x).is_dir() for x in subdirs):
                note("the temporary paths of a run have no directory of their own")
                return real_run(orig, *args, **kwargs)
    if top is not None and subdirs is None and top != tmp and under(top, tmp) and top.is_dir():
        # a YumiScript program looks for its project upwards (yumiscript.toml, the lock, .yumiscript/packages): when a directory above the named one, below the temporary
        # directory, is a project, the saved directory is that project (seen: tests/g2_programs/ypm_probe.yus given PROJECT/src answered "yumiscript.toml not found"
        # in the replay of test_ypm_yumiscript.Resolution.test_not_installed_and_no_project, which had saved src alone)
        up = top
        while up.parent != tmp and under(up.parent, tmp):
            up = up.parent
            if (up / "yumiscript.toml").is_file():
                top = up
    # A copied executable may name its source in the parent directory in
    # diagnostics. Save that fixture as a whole so {TMP} masks both paths.
    if kind == "exe" and top and not subdirs and top.parent != tmp and under(top.parent, tmp) and any(top.parent.glob("*.yus")):
        top = top.parent
    if top is not None and (subdirs is None and (top == tmp or not under(top, tmp) or not top.is_dir())):
        note("the temporary paths of a run have no directory of their own")
        return real_run(orig, *args, **kwargs)
    if kwargs.get("stdin") not in (None, subprocess.DEVNULL) and kwargs.get("input") is None:
        note("standard input is not recorded")
        return real_run(orig, *args, **kwargs)
    own = dict(produced.get((state["pass"], state["test"]), {}))
    own.update(produced.get((state["pass"], OUTSIDE), {}))
    for key in prelude_keys():
        own.update(produced.get((state["pass"], key), {}))
    elsewhere = made.get(state["pass"], {})
    known = dict(own)
    known.update({k: True for k in elsewhere})
    own_only = own
    own = known
    before = []
    if top is not None and subdirs is None:
        before, why = snapshot(top, own)
        if why:
            note(why)
            return real_run(orig, *args, **kwargs)
    elif subdirs is not None:
        for x in subdirs:
            part, why = snapshot(tmp / x, own)
            if why:
                note(why)
                return real_run(orig, *args, **kwargs)
            before.append({"p": x, "d": True})
            before += [dict(e, p=x + "/" + e["p"]) for e in part]
    paths = [(str(tmp / x), "{TMP}/d%d" % (i + 1)) for i, x in enumerate(subdirs or [])]
    paths += [(str(top), "{TMP}")] if top is not None else []
    paths += [(str(ROOT), "{REPO}")]
    if top is not None and subdirs is None:
        # a program the test wrote may import the repository by a RELATIVE path (os.path.relpath(ROOT, its directory)): written {RELREPO}, the replay puts
        # the relative path from its own directory there
        rel_repo = os.path.relpath(ROOT, top)
        if rel_repo.startswith("../"):
            paths.insert(len(paths) - 1, (rel_repo, "{RELREPO}"))
    paths += random_names([e["p"] for e in before] + [mask_text(a, paths) for a in argv])
    rename = {x: "d%d" % (i + 1) for i, x in enumerate(subdirs or [])}
    for e in before:
        head_, _, rest_ = e["p"].partition("/")
        if head_ in rename:
            e["p"] = rename[head_] + ("/" + rest_ if rest_ else "")
        e["p"] = mask_text(e["p"], paths)
        if "link" in e:
            e["link"] = mask_text(e["link"], paths)
            if str(tmp) in e["link"]:
                note("a link of the saved directory points to a temporary path outside it")
                return real_run(orig, *args, **kwargs)
        if "b64" in e:
            raw = base64.b64decode(e["b64"])
            m = mask_bytes(raw, paths)
            if m != raw:
                e["b64"] = base64.b64encode(m).decode("ascii")
                e["x"] = True
    if top is not None and under(cwd, top):
        cwd_rec = mask_text(str(cwd), paths)
    elif under(cwd, ROOT):
        cwd_rec = mask_text(str(cwd), paths)
    elif str(cwd) == "/":
        cwd_rec = "/"
    else:
        note("the working directory is neither temporary nor the repository nor /")
        return real_run(orig, *args, **kwargs)
    if kind == "cli":
        own_args = argv[2:]
    elif kind in ("vm", "rcli"):
        own_args = argv[1:]
    elif kind == "build":
        if Path(argv[0]).name.startswith("python"):
            own_args = argv[5:]
        else:
            rest = argv[2:]
            if rest[0] == "--max-steps":
                rest = rest[2:]
            own_args = rest[2:]
    else:
        own_args = argv[1:]
    rec_args = [mask_text(a, paths) for a in own_args]
    if any(str(tmp) in a for a in rec_args):
        note("an argument is a temporary path outside the saved directory")
        return real_run(orig, *args, **kwargs)
    prog = {"kind": kind}
    if kind == "system":
        prog["name"] = Path(orig[0]).name
    if kind == "tool":
        prog.update(tools[str(resolved(orig[0]))])
    if tool_tokens:
        prog["tools"] = [dict(i, token=t) for t, _, i in tool_tokens]
    if kind == "exe":
        exe = mask_text(str(resolved(orig[0])), paths)
        if not exe.startswith("{TMP}/"):
            note("an executable outside the saved directory")
            return real_run(orig, *args, **kwargs)
        prog["path"] = exe
    env = kwargs.get("env")
    rec_env = None
    env_base = None
    if env is not None:
        rec_env = {}
        if RUST["on"]:
            env_base = "default"
        for key, value in env.items():
            if key in SKIP_ENV:
                continue
            if RUST["on"] and os.environ.get(key) == value:
                continue      # inherited from the recording host (env={**os.environ, ...}): the replay starts from its own default environment instead
            if key == "PATH" and os.environ.get(key) == value:
                continue      # the search path of the recording host, handed on by the test ({"PATH": os.environ["PATH"]}): not part of the test, and a host path
            if key in ("PATH", "HOME", "LANG", "LC_ALL", "TZ") or key.startswith(KEEP_ENV_PREFIX) or (os.environ.get(key) != value and key not in ("TMPDIR", "PWD", "OLDPWD")):
                # (a variable the TEST set - not one inherited from the recording host - is part of the run: std.system.getenv of the program reads it)
                value = mask_text(untool(str(value)), paths)
                if str(tmp) in value:
                    note("an environment value is a temporary path outside the saved directory: " + key)
                    return real_run(orig, *args, **kwargs)
                rec_env[key] = value
    stdin = kwargs.get("input")
    if isinstance(stdin, bytes):
        try:
            stdin = stdin.decode("utf-8")
        except UnicodeDecodeError:
            note("standard input is not text")
            return real_run(orig, *args, **kwargs)
    done = real_run(orig, *args, **kwargs)
    if top and not subdirs and done.returncode == 0 and kind in ("build", "seed"):
        target = build_target(own_args) if kind == "seed" else own_args
        if target and len(target) >= 2 and not any(a.startswith("--remap-path-prefix") for a in own_args):
            image = (cwd / target[1]).resolve()
            if under(image, top) and image.is_file():
                data = image.read_bytes()
                # the image names absolute module paths (the driver run by the reference keeps real paths): a build is made again with every such
                # prefix remapped to its token, so the recorded bytes do not depend on the directories of the recording (the replay passes the same
                # options).  A `build` names the test's directory, the tree (a source of the tree, e.g. examples/native/...) or both.
                if kind == "build":
                    maps = [(m, p, t) for m, p, t in (("tmp", str(top), "{TMP}"), ("repo", str(ROOT), "{REPO}")) if p.encode() in data]
                elif str(ROOT).encode() in data or os.path.relpath(ROOT, top).encode() in data:
                    maps = [("repo", str(ROOT), "{REPO}")]
                else:
                    maps = []
                mode = "+".join(m for m, _, _ in maps)
                if data.startswith(b"\x7fELF") and maps:
                    with tempfile.TemporaryDirectory() as work:
                        dest = Path(work) / "image"
                        cmd = list(orig)
                        cmd[cmd.index(target[1])] = str(dest)
                        for _, prefix, token in maps:
                            cmd.append("--remap-path-prefix=" + prefix + "=" + token)
                        again = real_run(cmd, *args, **kwargs)
                        if again.returncode or not dest.is_file():
                            note("portable reference build failed: " + str(again.stderr)[:200])
                        else:
                            portable[state["pass"]][sha(data)] = sha(dest.read_bytes())
                            prog["path_map"] = mode
    out, err = done.stdout, done.stderr
    if out is None or (err is None and kwargs.get("stderr") != subprocess.STDOUT):
        note("the output was not captured")
        return done
    out = out.encode("utf-8") if isinstance(out, str) else out
    err = b"" if err is None else (err.encode("utf-8") if isinstance(err, str) else err)
    if subdirs is not None:
        after = {}
        for x in subdirs:
            after[rename[x]] = "dir"
            for k, v in after_state(tmp / x, paths).items():
                after[rename[x] + "/" + k] = v
    else:
        after = after_state(top, paths) if top is not None else {}
    new_elfs = set()
    had = {e.get("ref") for e in before} | {e.get("_sha") for e in before} | ({SEED_SHA} if any(e.get("seed") for e in before) else set())
    if top is not None:
        mine = produced.setdefault((state["pass"], state["test"]), {})
        for current, dirs, names in [w for x in (subdirs or [None]) for w in os.walk(tmp / x if x else top)]:
            for name in names:
                full = os.path.join(current, name)
                if os.path.isfile(full) and not os.path.islink(full):
                    data = Path(full).read_bytes()
                    if data[:4] == b"\x7fELF" and sha(data) not in had:
                        mine[sha(data)] = True
                        new_elfs.add(sha(data))
    # a copied tool / seed / earlier executable that the run left as it was is "kept" (its bytes depend on the compiler of the day, not on this run)
    for e in before:
        digest = e.get("ref") or (SEED_SHA if e.get("seed") else None)
        if digest is None and "tool" in e:
            digest = e.get("_sha")
        if digest and after.get(e["p"]) == digest:
            after[e["p"]] = "kept"
    for e in before:
        e.pop("_sha", None)
    remember_tool(kind, orig, cwd_given)
    made_keys = dict(after)
    if kind == "rcli":
        for k, v in list(after.items()):
            if v in new_elfs:
                after[k] = "elf:" + v
    # a random temporary name that the PROGRAM made (the runtime's tmpXXXXXXXX of an atomic write, shown in an error text) is masked in both outputs; the
    # replay masks the same way (field mask_tmp, tests/g2_programs/progruns_lib.yus: mask_random)
    out_m, err_m = mask_bytes(out, paths), mask_bytes(err, paths)
    mask_tmp = False
    for name in ("out_m", "err_m"):
        value = out_m if name == "out_m" else err_m
        try:
            text_ = value.decode("utf-8")
        except UnicodeDecodeError:
            continue
        masked_ = RANDOM_NAME.sub("tmpXXXXXXXX", text_)
        if masked_ != text_:
            mask_tmp = True
            if name == "out_m":
                out_m = masked_.encode("utf-8")
            else:
                err_m = masked_.encode("utf-8")
    # how deep a runaway recursion comes depends on the length of the environment and of the paths: a count of a thousand and more is masked (the replay: progruns_lib.yus, mask_depth)
    out_m, err_m = (re.sub(rb"\(\d{4,} times\)", b"(MANY times)", x) for x in (out_m, err_m))
    if mask_tmp:
        out_m = RANDOM_NAME.sub("tmpXXXXXXXX", out_m.decode("utf-8")).encode("utf-8") if is_text(out_m) else out_m
        err_m = RANDOM_NAME.sub("tmpXXXXXXXX", err_m.decode("utf-8")).encode("utf-8") if is_text(err_m) else err_m
    row = {"prog": prog, "files": before, "cwd": cwd_rec, "tmp": top is not None, "args": rec_args, "env": rec_env, "stdin": stdin, "code": done.returncode,
           "merge": kwargs.get("stderr") == subprocess.STDOUT, "out_sha": sha(out_m), "err_sha": sha(err_m), "after": after}
    if mask_tmp:
        row["mask_tmp"] = True
    if host_device_stat(prog, rec_args):
        # `fs_probe stat|lstat /dev/...` prints the kind, size, mode and time of a file of the HOST (the device node /dev/null, the directory /dev): only the kind is a
        # property of the product (test_native_fsx.test_special_file_kind asserts `.split()[0]`); the recording keeps the hash of that first word (field out_word0)
        row["out_sha"] = sha(out_m.split()[0] if out_m.split() else b"")
        row["out_word0"] = True
    if any(token == "{RELREPO}" for _, token in paths):
        row["relrepo"] = True
    if env_base:
        row["env_base"] = env_base
    if kind == "vm":
        row["err_first"] = sha(err_m.split(b"\n")[0])
    exc = HOST_UNCAUGHT.match(err_m.split(b"\n")[0].decode("utf-8", "replace")) if kind == "build" and done.returncode != 0 else None
    if exc:
        # the native backend driver run by the PYTHON host stopped with an uncaught exception: the host frames it with the place of the `throw` inside the
        # driver's source and an excerpt of that line ("YumiScript error: .../ir3.yus:116:5: uncaught exception: MSG" + 2 lines), the natively built driver
        # with "YumiScript error: uncaught exception: MSG".  That frame is the reference interpreter's diagnostic format, not an answer of the compiler: the
        # exception text MSG is compared (field err_exc; progruns_lib.yus), with the exit status, standard output and files as always
        row["err_exc"] = sha(exc.group(1).encode("utf-8"))
    SEQ[id(row)] = len(SEQ)
    mine_rows = runs.setdefault(state["pass"], {}).setdefault(state["test"], [])
    # an executable an earlier run of ANOTHER method (or of the set-up) made: the runs that make it are replayed first in this method (prerequisites)
    present = {id(r) for r in mine_rows}
    needed = []
    for e in before:
        digest = e.get("ref")
        if digest and digest not in own_only and digest in elsewhere:
            for r in elsewhere[digest]:
                if id(r) not in present:
                    present.add(id(r))
                    needed.append(r)
    needed.sort(key=lambda r: SEQ.get(id(r), 0))      # in the order they were recorded: a prerequisite may need an earlier one
    mine_rows.extend(needed)
    if needed:
        mine = produced.setdefault((state["pass"], state["test"]), {})
        for r in needed:
            for k, v in r["after"].items():
                if v not in ("dir", "link", "database", "kept"):
                    mine[v] = True
    mine_rows.append(row)
    chain = needed + [row]
    before_digests = {e.get("ref") for e in before}
    for k, v in made_keys.items():
        if v not in ("dir", "link", "database", "kept") and v in new_elfs and v not in before_digests:
            made.setdefault(state["pass"], {})[v] = list(chain)
    return done


def prelude_keys():
    if state["test"] == OUTSIDE:
        return []
    cls = state["test"].rsplit(".", 1)[0]
    return ["pre:" + cls.split(".")[0], "pre:" + cls]


class Result(unittest.TextTestResult):
    # between two tests (setUpModule, setUpClass) state["test"] is OUTSIDE: notes made there belong to the classes around; runs recorded there are the prelude of the
    # next class (of its module when the module changes: setUpModule)
    def startTest(self, test):
        cls = test.id().rsplit(".", 1)[0]
        module = cls.split(".")[0]
        for why in outside.pop(state["pass"], []):
            class_notes.setdefault(cls, set()).add(why)
            if state.get("last_class"):
                class_notes.setdefault(state["last_class"], set()).add(why)
        pending = runs.get(state["pass"], {}).pop(OUTSIDE, [])
        made = produced.pop((state["pass"], OUTSIDE), {})
        if pending or made:
            key = "pre:" + (module if state.get("last_module") != module else cls)
            if state.get("last_class") == cls:
                key = "pre:" + cls
            runs[state["pass"]].setdefault(key, []).extend(pending) if pending else None
            produced.setdefault((state["pass"], key), {}).update(made)
        state["test"] = test.id()
        state.setdefault("ran", set()).add(test.id())
        state["last_module"] = module
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        state["last_class"] = test.id().rsplit(".", 1)[0]
        state["test"] = OUTSIDE


def fresh_test_modules():
    """the second pass imports the test modules (and their helper modules in tests/) again: a module-level cache (a probe built once, a build directory) would
    otherwise make the second pass skip the builds of the first one, and its runs could never agree with the first pass"""
    tests_dir = str(ROOT / "tests") + os.sep
    for name, module in list(sys.modules.items()):
        if (getattr(module, "__file__", None) or "").startswith(tests_dir):
            del sys.modules[name]


def class_prelude(cls):
    """the runs of a class's own setUpClass are the prelude of THAT class (without this they would be taken for the module's set-up when the class is the first of
    its module, and the two passes, which start with a different last module, would disagree)"""
    original = cls.setUpClass
    key = "pre:%s.%s" % (cls.__module__, cls.__name__)

    def patched(klass):
        original()
        pending = runs.get(state["pass"], {}).pop(OUTSIDE, [])
        made_now = produced.pop((state["pass"], OUTSIDE), {})
        if pending:
            runs.setdefault(state["pass"], {}).setdefault(key, []).extend(pending)
        if made_now:
            produced.setdefault((state["pass"], key), {}).update(made_now)
    cls.setUpClass = classmethod(patched)


def all_tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from all_tests(item)
        else:
            yield item


def one_pass(names):
    state.pop("last_module", None)
    state.pop("last_class", None)
    suite = unittest.TestLoader().loadTestsFromNames(names)
    seen = set()
    for test in all_tests(suite):
        cls = type(test)
        if cls not in seen and isinstance(test, unittest.TestCase):
            seen.add(cls)
            class_prelude(cls)
    result = unittest.TextTestRunner(verbosity=0, resultclass=Result, stream=open(os.devnull, "w")).run(suite)
    return result, {t.id() for t, _ in result.failures + result.errors}, {t.id() for t, _ in result.skipped}


HOST_UNCAUGHT = re.compile(r"^YumiScript error: (?:\S+:\d+:\d+: )?uncaught exception: (.*)$")
KEYS = ("prog", "args", "env", "stdin", "cwd", "code", "out_sha", "err_sha", "after", "files", "tmp", "merge")


def elf_tokens(rows):
    """the executables that mapped Rust runs made ("elf:SHA"), in order: their bytes may differ between two passes (a temporary path inside), so two passes are
    compared with each one written E1, E2...; the replay compares them as "an ELF file is there" anyway"""
    order = []
    for r in rows:
        for v in r["after"].values():
            if v.startswith("elf:") and v[4:] not in order:
                order.append(v[4:])
    return {digest: "E%d" % (i + 1) for i, digest in enumerate(order)}


def normal(value, tokens):
    if not tokens:
        return value
    text = json.dumps(value, sort_keys=True)
    for digest, token in tokens.items():
        text = text.replace(digest, token)
    return text


def rust_binaries():
    """--rust-native: build the Rust reference once (tests/nativebuild.py; a copy from $RECORD_RUST_CACHE when it holds this source state) and return {path: kind}"""
    import nativebuild
    import shutil
    target = Path(tempfile.gettempdir()) / ("yumiscript-native-" + nativebuild._fingerprint()) / "release"
    cache = os.environ.get("RECORD_RUST_CACHE")
    if cache and not (target / "yumiscript").exists():
        src = Path(cache) / ("yumiscript-native-" + nativebuild._fingerprint()) / "release"
        if (src / "yumiscript").exists() and (src / "yumiscript-rt").exists():
            target.mkdir(parents=True, exist_ok=True)
            for name in ("yumiscript", "yumiscript-rt"):
                shutil.copy2(src / name, target / name)
    rt, cli = nativebuild.binaries()
    found = {str(Path(rt).resolve()): "vm", str(Path(cli).resolve()): "rcli"}
    for p in [os.environ.get("YUMI_BIN"), os.environ.get("YUMI_NATIVE_VM"), os.environ.get("YUMI_RUST"), str(ROOT / "native_runtime" / "target" / "release" / "yumiscript")]:
        if p and Path(p).is_file():
            found[str(Path(p).resolve())] = "rcli"
    rtp = ROOT / "native_runtime" / "target" / "release" / "yumiscript-rt"
    if rtp.is_file():
        found[str(rtp.resolve())] = "vm"
    RUST["shas"] = {sha(Path(p).read_bytes()) for p in found}
    return found


def manifest_name(method):
    """the file name of a method's recording: the id itself, or for a long id its first 70 characters and 12 hex digits of its sha-256 (a name in a tar archive
    (ustar) is at most 100 bytes; tests/g2_programs/*runs_lib.yus compute the same name)"""
    if len(method) <= 90:
        return method
    return method[:70] + "." + hashlib.sha256(method.encode("utf-8")).hexdigest()[:12]


def host_device_stat(prog, args):
    """a stat of a host device path by tests/g2_programs/fs_probe.yus (see the field out_word0)"""
    return isinstance(prog, dict) and prog.get("src") == "tests/g2_programs/fs_probe.yus" and len(args) >= 2 and args[0] in ("stat", "lstat") and str(args[1]).startswith("/dev")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--tests-out", default=None)
    ap.add_argument("--rust-native", action="store_true")
    ap.add_argument("names", nargs="+")
    args = ap.parse_args()
    if args.rust_native:
        RUST["bins"] = rust_binaries()
        RUST["on"] = True
    subprocess.run = hooked_run
    subprocess.Popen = HookedPopen
    os.system = hooked_system
    outcomes = []
    for number in (1, 2):
        state["pass"] = number
        tools.clear()
        fresh_test_modules()
        result, bad, skipped = one_pass(args.names)
        outcomes.append((bad, skipped))
        print("pass", number, "tests", result.testsRun, "failed", len(bad), "skipped", len(skipped), file=sys.stderr)
    subprocess.run, subprocess.Popen, os.system = real_run, real_popen, real_system
    bad = outcomes[0][0] | outcomes[1][0]
    skipped = outcomes[0][1] | outcomes[1][1]
    methods, why = {}, {}
    # a method without runs of its own counts too when its class or module has a prelude (the set-up built and ran the programs the method checks)
    with_prelude = {t for t in state.get("ran", ()) if any(runs.get(n, {}).get(k) for n in (1, 2) for k in ("pre:" + t.split(".")[0], "pre:" + t.rsplit(".", 1)[0]))}
    for test in sorted(t for t in (set(runs.get(1, {})) | set(runs.get(2, {})) | set(notes.get(1, {})) | set(notes.get(2, {})) | with_prelude) if t != OUTSIDE and not t.startswith("pre:")):
        if test in bad or test in skipped:
            why[test] = ["the test failed or was skipped in the recording"]
            continue
        cls = test.rsplit(".", 1)[0]
        pre = lambda n: runs.get(n, {}).get("pre:" + cls.split(".")[0], []) + runs.get(n, {}).get("pre:" + cls, [])
        a, b = pre(1) + runs.get(1, {}).get(test, []), pre(2) + runs.get(2, {}).get(test, [])
        reasons = list(notes.get(1, {}).get(test, [])) + list(notes.get(2, {}).get(test, [])) + sorted(class_notes.get(test.rsplit(".", 1)[0], ()))
        if len(a) != len(b):
            reasons.append("the number of runs differs between two passes")
        keep = []
        a, b = portable_rows(a, 1), portable_rows(b, 2)
        na, nb = elf_tokens(a), elf_tokens(b)
        for x, y in zip(a, b):
            diff = [k for k in KEYS if normal(x[k], na) != normal(y[k], nb)]
            if diff:
                reasons.append("a run differs between two passes: " + ",".join(diff))
                break
            keep.append(x)
        made_here = set()
        for r in keep:
            missing = [e["p"] for e in r["files"] if e.get("ref") and e["ref"] not in made_here]
            if missing:
                reasons.append("an executable in a saved directory was made by no earlier recorded run of the method: " + missing[0])
                break
            made_here |= {v[4:] if v.startswith("elf:") else v for v in r["after"].values() if v not in ("dir", "link", "database", "kept")}
        if keep and not any(r["prog"]["kind"] in ("seed", "build", "tool", "exe", "vm", "rcli") or r["prog"].get("tools") for r in keep):  # a system program alone is not a YumiScript program run (CLI runs that hand the CLI a tool the set-up built are)
            reasons.append("only CLI runs (the family of record_clis.py)")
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
        generate(Path(args.tests_out), out, sorted(methods))


def generate(path, manifest, methods):
    rel = str(manifest.resolve().relative_to(ROOT))
    lines = ["// GENERATED by devtools/record_programs.py (do not edit): one YumiScript test per Python method; each replays the recorded runs of YumiScript programs (seed compiler,",
             "// tools built from this tree, native builds, the executables they made) and compares exit status, sha-256 of both outputs and of every file.  Recording: %s" % rel,
             'import "../../selfhost/build/mtest.yus" as mt',
             'import "progruns_lib.yus" as lib',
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

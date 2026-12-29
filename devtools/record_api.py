#!/usr/bin/env python3
"""Record the calls that the existing unittest modules make into the PYTHON reference implementation of the standard library (in process), to be replayed by
generated YumiScript programs on the native toolchain (devtools: needed only to TAKE a recording, never shipped).  G.3, the in-process families
python-implementation / python-internals that test std modules through the reference.

usage: record_api.py -o tests/manifests/apiruns/NAME [--tests-out-prefix tests/g2_programs/test_apiruns_NAME] test_module_or_class_or_method [...]

The unittest modules run as they are, TWICE.  Before they are imported, the reference standard library is wrapped:
  * every function of every std module (yumiscript_core.stdlib.MODULES and what get_module returns, and the module-level Python functions those bindings are,
    e.g. yumiscript_core.stdlib_decimal.parse) -> a CALL step   std.MODULE.NAME(args)
  * a value of a std module read from get_module(...) that is not a function (math.pi) -> a READ step
  * the operators of the decimal value class (+ - * / unary -, abs, comparisons, str, int, float) -> an OP step in YumiScript syntax
Each step records its arguments (as YumiScript values: numbers, text, lists, maps, tuples, sets, null/true/false, and decimal values returned by earlier steps as
variables) and its outcome: the value (its YumiScript display and, where it can be written, the value itself) or the error message.
A test that touches the reference in any other way (a direct call into yumiscript_core from the test, an argument that cannot be written in YumiScript, a callback, a
subprocess, a socket, a thread, a value read from the module that is iterated) gets a note and stays Python-only.  A method is replayable when it passed twice,
both passes gave the same steps, it has at least one step and at most MAX_STEPS.

The generated YumiScript test performs every step with the NATIVE standard library and requires the recorded outcome: equal value, equal display, or an error whose
message (without its source position) is the recorded one or ends with ": " + the recorded one (the reference's module functions called directly raise without the
"std.MODULE.NAME: " prefix that a YumiScript program sees).  The assertions of the Python test stay in the Python test; the replay requires the identical answer
of every call those assertions are about, which is at least as strong.
"""
import argparse
import hashlib
import inspect
import json
import os
import re
import socket
import subprocess
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
TESTS = str(ROOT / "tests")
CORE = str(ROOT / "yumiscript_core")
ME = os.path.abspath(__file__)
MAX_STEPS = 6000
OUTSIDE = "(outside a test)"
state = {"test": OUTSIDE, "pass": 0, "depth": 0}
steps = {}
notes = {}
outside_notes = []
class_notes = {}


def note(why):
    if state["test"] == OUTSIDE:
        outside_notes.append(why)
        return
    notes.setdefault(state["pass"], {}).setdefault(state["test"], []).append(why)


class NotEncodable(Exception):
    pass


# ---- values ------------------------------------------------------------------------------------------------------------------------------------------
live = {}       # id(value) -> (value, variable)   (values returned by steps: decimal values; kept alive for the test)
counter = {"n": 0}


def yumiscript_string(text):
    out = []
    for c in text:
        if c == "\\":
            out.append("\\\\")
        elif c == '"':
            out.append('\\"')
        elif c == "\n":
            out.append("\\n")
        elif c == "\t":
            out.append("\\t")
        elif c == "\r":
            out.append("\\r")
        elif ord(c) < 32 or ord(c) == 127:
            raise NotEncodable("a control character in a text")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def encode(value, dec_class, as_literal=False):
    """a YumiScript expression for VALUE; decimal values returned by earlier steps are their variables (as_literal: written with parse instead)"""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if type(value) is int:
        return str(value) if value >= 0 else "(" + str(value) + ")"
    if type(value) is float:
        text = repr(value)
        if not re.fullmatch(r"-?\d+\.\d+", text):
            raise NotEncodable("a float that has no plain literal: " + text)
        return text if value >= 0 else "(" + text + ")"
    if isinstance(value, os.PathLike) and type(value).__module__.startswith("pathlib"):
        value = os.fspath(value)       # a pathlib path is passed to the library as its text
    if type(value) is str:
        if sys.executable in value or os.path.realpath(sys.executable) in value or sys.prefix in value:
            raise NotEncodable("the path of the Python interpreter (a replay would start Python)")
        rel = temp_relative(value)
        if rel is None:
            # a temporary path inside a text (a URL such as sqlite:////tmp/x/db.sqlite): the text before it, then the replay's path
            for root in sorted({base_tmp(), __import__("tempfile").gettempdir()}, key=len, reverse=True):
                at = value.find(root + "/")
                if at > 0:
                    return "(" + yumiscript_string(value[:at]) + " + " + encode(value[at:], dec_class, as_literal) + ")"
        if rel is not None and rel != "":
            # a file or directory that the TEST made (not a recorded step): its files are written by the replay before the step (names, bytes, modes)
            if os.path.exists(value):
                put_test_files(value)
            seen_paths.add(value)
            seen_paths.add(os.path.realpath(value))
        if rel is not None:
            # a path in a temporary directory of the test: the same place below the replay's own scratch directory (random names made stable)
            return "lib.scratch_path(" + yumiscript_string(rel) + ")"
        return yumiscript_string(value)
    if id(value) in live and not as_literal and (type(value) not in (list, dict, tuple, str, int, float, bool, frozenset) or (type(value) is str and len(value) >= 8)):
        return live[id(value)][1]
    if dec_class is not None and isinstance(value, dec_class):
        if not as_literal and id(value) in live:
            return live[id(value)][1]
        return "m_decimal.parse(" + yumiscript_string(str(value)) + ")"
    if type(value) is list:
        return "[" + ", ".join(encode(v, dec_class, as_literal) for v in value) + "]"
    if type(value) is tuple:
        if len(value) == 1:
            return "(" + encode(value[0], dec_class, as_literal) + ",)"
        return "(" + ", ".join(encode(v, dec_class, as_literal) for v in value) + ")"
    if type(value) is frozenset:
        return "@{" + ", ".join(sorted(encode(v, dec_class, as_literal) for v in value)) + "}"
    if type(value) is dict:
        return "{" + ", ".join(encode(k, dec_class, as_literal) + ": " + encode(v, dec_class, as_literal) for k, v in value.items()) + "}"
    if type(value).__name__ == "Condition" and type(value).__module__ == "yumiscript_core.db":
        # database.more(5) and the like: written as the call that makes it
        names = {"<>": "is_not", ">": "more", "<": "less", ">=": "at_least", "<=": "at_most", "LIKE": "like", "ILIKE": "ilike", "IN": "any_of", "NOT IN": "none_of"}
        return "m_database.%s(%s)" % (names[value.sign], encode(list(value.value) if isinstance(value.value, tuple) else value.value, dec_class, as_literal))
    raise NotEncodable("a value of type " + type(value).__name__)


RANDOM_NAME = re.compile(r"tmp[a-z0-9_]{8}(?![a-z0-9_])")
random_map = {}
seen_paths = set()


def stable(text):
    def sub(m):
        if m.group(0) not in random_map:
            random_map[m.group(0)] = "tmpR%d" % (len(random_map) + 1)
        return random_map[m.group(0)]
    return RANDOM_NAME.sub(sub, text)


def base_tmp():
    import tempfile
    return os.path.realpath(tempfile.gettempdir())


def unstable(rel):
    """the real relative path of a stable one (tmpR1 -> the random name)"""
    for real, mapped in random_map.items():
        rel = rel.replace(mapped, real)
    return rel


def temp_relative(text):
    import tempfile
    base = os.path.realpath(tempfile.gettempdir())
    for root in {base, tempfile.gettempdir()}:
        if text == root:
            return ""
        if text.startswith(root + "/"):
            return stable(text[len(root) + 1:])
    return None


pending_files = []
known_put = {}
lib_files = set()
MAX_PUT = 300000


def put_test_files(path):
    import base64
    items = []
    total = 0
    walk = [(path, [], [os.path.basename(path)])] if os.path.isfile(path) else None
    if walk:
        names = [path]
    else:
        names = [os.path.join(c, n) for c, _, ns in os.walk(path) for n in sorted(ns)]
    for full in names:
        rel = temp_relative(full)
        if rel in lib_files:
            continue        # made by a recorded step: the replay's own step makes it
        if os.path.islink(full) or not os.path.isfile(full):
            raise NotEncodable("a link or special file the test made: " + rel)
        data = open(full, "rb").read()
        total += len(data)
        if total > MAX_PUT:
            raise NotEncodable("files the test wrote itself are too big: " + temp_relative(path))
        entry = [rel, base64.b64encode(data).decode("ascii"), os.stat(full).st_mode & 0o777]
        if known_put.get(rel) == entry:
            continue        # already written by the replay with these bytes
        known_put[rel] = entry
        items.append(entry)
        seen_paths.add(full)
        seen_paths.add(os.path.realpath(full))
    prefix = temp_relative(path)
    for rel in list(known_put):
        if (rel == prefix or rel.startswith(prefix + "/")) and not os.path.exists(os.path.join(base_tmp(), unstable(rel))):
            raise NotEncodable("the test removed a file it had written: " + rel)
    pending_files.extend(items)


def masked(text):
    """a display or message with the temporary directory written {TMP} (the replay masks its scratch directory the same way)"""
    import tempfile
    for root in sorted({os.path.realpath(tempfile.gettempdir()), tempfile.gettempdir()}, key=len, reverse=True):
        text = text.replace(root, "{TMP}")
    return stable(text)


def display(value):
    from yumiscript_core.runtime import display as d
    return masked(d(value))


# ---- the step recorder -------------------------------------------------------------------------------------------------------------------------------
DEC = {"cls": None}


def record_step(expr_of, call, imports):
    """expr_of(encoded args) is the YumiScript expression; call() gives the reference outcome"""
    if state["depth"] > 0 or state["test"] == OUTSIDE:
        return call()
    state["depth"] += 1
    try:
        try:
            expr = expr_of()
        except NotEncodable as problem:
            note("an argument cannot be written in YumiScript: " + str(problem))
            expr = None
        before = set(file_listing())
        try:
            result = call()
        except Exception as error:
            lib_files.update(set(file_listing()) - before)
            if expr is not None:
                add({"expr": expr, "error": masked(str(error) or type(error).__name__), "imports": imports})
            raise
        lib_files.update(set(file_listing()) - before)     # files the library made during the call (not the test's own)
        if expr is not None:
            if result is NotImplemented:
                add({"expr": expr, "notimpl": True, "imports": imports})
                return result
            row = {"expr": expr, "display": display(result), "imports": imports}
            try:
                row["literal"] = encode(result, DEC["cls"], as_literal=True)
                if "lib.scratch_path(" in row["literal"]:
                    row["literal"] = None       # compared by its masked display
            except NotEncodable:
                # an object of the library (a database handle, a store...): a variable for the later steps; its display (a Python repr) is not compared
                row["literal"] = None
                row["opaque"] = True
                row["display"] = "<object>"
                counter["n"] += 1
                live[id(result)] = (result, "v%d" % counter["n"])
                row["var"] = "v%d" % counter["n"]
                add(row)
                return result
            if type(result) is str and len(result) >= 8:
                counter["n"] += 1
                live[id(result)] = (result, "v%d" % counter["n"])
                row["var"] = "v%d" % counter["n"]
            if DEC["cls"] is not None and isinstance(result, DEC["cls"]):
                # a decimal value: its display is its exact value and scale; parse() of a result may be over the size limit of parse, so no literal
                row["literal"] = None
                row["decimal"] = True
                counter["n"] += 1
                live[id(result)] = (result, "v%d" % counter["n"])
                row["var"] = "v%d" % counter["n"]
            add(row)
        return result
    finally:
        state["depth"] -= 1


def add(row):
    if pending_files:
        steps.setdefault(state["pass"], {}).setdefault(state["test"], []).append({"expr": "put", "put": list(pending_files), "imports": []})
        pending_files.clear()
        known_put.clear()
        lib_files.clear()
    steps.setdefault(state["pass"], {}).setdefault(state["test"], []).append(row)
    if "files" not in row:
        listing = {rel: mode for rel, mode in file_listing().items() if rel in lib_files or rel in known_put}
        if listing != last_listing.get("v"):
            last_listing["v"] = listing
            if listing:
                steps[state["pass"]][state["test"]].append({"expr": "files", "files": listing, "imports": []})


last_listing = {}


def file_listing():
    """the files in the temporary directories the steps named (names and permission bits; not the bytes, which depend on the library that wrote them): a
    Python assertion about them (a file exists, its mode is 0600) is then part of the replay"""
    base = base_tmp()
    tops = set()
    for p in seen_paths:
        real = os.path.realpath(p)
        if real.startswith(base + "/"):
            tops.add(os.path.join(base, os.path.relpath(real, base).split("/")[0]))
    listing = {}
    for folder in sorted(tops):
        if not os.path.isdir(folder):
            continue
        for current, dirs, names in os.walk(folder):
            for name in names:
                if name.endswith(("-wal", "-shm", "-journal")):
                    continue
                full = os.path.join(current, name)
                try:
                    listing[stable(os.path.relpath(full, base))] = os.stat(full).st_mode & 0o777
                except OSError:
                    pass
    return listing


def positional(fn, args, kwargs):
    """the arguments as a positional list (YumiScript names may differ from the reference's): defaults filled in up to the last given argument"""
    if not kwargs:
        return list(args)
    try:
        sig = inspect.signature(fn)
        bound = sig.bind(*args, **kwargs)
    except (TypeError, ValueError):
        raise NotEncodable("keyword arguments that do not bind")
    params = list(sig.parameters.values())
    out = []
    last = max(i for i, p in enumerate(params) if p.name in bound.arguments)
    for i, p in enumerate(params[:last + 1]):
        if p.name in bound.arguments:
            out.append(bound.arguments[p.name])
        elif p.default is not inspect.Parameter.empty:
            out.append(p.default)
        else:
            raise NotEncodable("a missing argument")
    return out


def wrap_function(module, name, fn):
    def wrapper(*args, **kwargs):
        def expr():
            values = positional(fn, args, kwargs)
            return "m_%s.%s(%s)" % (module, name, ", ".join(encode(v, DEC["cls"]) for v in values))
        return record_step(expr, lambda: fn(*args, **kwargs), [module])
    wrapper.__wrapped_ref__ = fn
    wrapper.__name__ = getattr(fn, "__name__", name)
    try:
        wrapper.__signature__ = inspect.signature(fn)
    except (TypeError, ValueError):
        pass
    return wrapper


class RecordedModule(dict):
    """what get_module returns: the functions wrapped; a value that is not a function is a READ step when the test takes it"""
    def __init__(self, module, data):
        super().__init__(data)
        self._module = module

    def __getitem__(self, key):
        value = dict.__getitem__(self, key)
        if callable(value):
            return value
        return record_step(lambda: "m_%s.%s" % (self._module, key), lambda: value, [self._module])

    def __iter__(self):
        note("the test iterates a std module")
        return dict.__iter__(self)

    def keys(self):
        note("the test lists the names of a std module")
        return dict.keys(self)

    def items(self):
        note("the test lists the names of a std module")
        return dict.items(self)


BINOPS = {"__add__": "+", "__sub__": "-", "__mul__": "*", "__truediv__": "/", "__mod__": "%", "__floordiv__": "//"}
REFLECTED = {"__radd__": "+", "__rsub__": "-", "__rmul__": "*", "__rtruediv__": "/"}
COMPARE = {"__eq__": "==", "__ne__": "!=", "__lt__": "<", "__le__": "<=", "__gt__": ">", "__ge__": ">="}
UNARY = {"__neg__": "(-{0})", "__pos__": None, "__abs__": "abs({0})", "__str__": "str({0})", "__float__": "float({0})", "__int__": "int({0})",
         "__round__": "round({0})", "__bool__": "(not (not {0}))", "__hash__": None, "__setattr__": None, "__len__": None, "__index__": None}


def wrap_class(cls):
    DEC["cls"] = cls
    for name, op in list(BINOPS.items()) + list(REFLECTED.items()) + list(COMPARE.items()):
        original = cls.__dict__.get(name)
        if original is None:
            continue

        def make(original=original, name=name, op=op):
            def method(self, other):
                def expr():
                    a = encode(self, cls)
                    b = encode(other, cls)
                    if name in REFLECTED:
                        a, b = b, a
                    return "(%s %s %s)" % (a, op, b)

                def call():
                    return original(self, other)
                before = len(steps.get(state["pass"], {}).get(state["test"], []))
                result = record_step(expr, call, ["decimal"])
                rows = steps.get(state["pass"], {}).get(state["test"], [])
                if result is NotImplemented and name in ("__eq__", "__ne__") and len(rows) > before and rows[-1].get("notimpl"):
                    # Python then compares by identity: different objects are not equal
                    same = "true" if name == "__ne__" else "false"
                    rows[-1] = {"expr": rows[-1]["expr"], "display": same, "literal": same, "imports": rows[-1]["imports"]}
                return result
            return method
        setattr(cls, name, make())
    for name, form in UNARY.items():
        original = cls.__dict__.get(name)
        if original is None:
            continue

        def make_unary(original=original, name=name, form=form):
            def method(self, *rest):
                if form is None or rest:
                    if name not in ("__setattr__",) and state["depth"] == 0 and state["test"] != OUTSIDE and name != "__hash__":
                        note("an operation of the decimal value with no YumiScript form: " + name)
                    if name == "__hash__" and state["depth"] == 0 and state["test"] != OUTSIDE:
                        note("the decimal value is hashed by the test (a set or a map key in Python)")
                    if name == "__setattr__" and state["depth"] == 0 and state["test"] != OUTSIDE:
                        note("the test assigns a field of a decimal value")
                    return original(self, *rest)
                return record_step(lambda: form.format(encode(self, cls)), lambda: original(self), ["decimal"])
            return method
        setattr(cls, name, make_unary())


def wrap_constructor(module, name, cls):
    """a class of a std module (std.telegram.auth_store is the class AuthStore): a call of it from the test is a CALL step whose result is the new object"""
    original = cls.__init__

    def init(self, *args, **kwargs):
        if state["depth"] > 0 or state["test"] == OUTSIDE:
            return original(self, *args, **kwargs)

        def expr():
            values = positional(original, (self,) + args, kwargs)[1:]
            return "m_%s.%s(%s)" % (module, name, ", ".join(encode(v, DEC["cls"]) for v in values))

        def call():
            original(self, *args, **kwargs)
            return self
        record_step(expr, call, [module])
    cls.__init__ = init


def install():
    from yumiscript_core import stdlib
    from yumiscript_core import stdlib_decimal
    wrap_class(stdlib_decimal.Dec)
    originals = {}
    for module, binding in stdlib.MODULES.items():
        if not isinstance(binding, dict):
            continue
        for name, value in list(binding.items()):
            if callable(value) and not isinstance(value, type):
                originals.setdefault(id(value), []).append((module, name, value))
    # module-level Python functions that ARE a binding (stdlib_decimal.parse is std.decimal.parse): patched where they are defined
    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("yumiscript_core") or mod is None:
            continue
        for attr, value in list(vars(mod).items()):
            if callable(value) and id(value) in originals and not attr.startswith("_"):
                module, name, fn = originals[id(value)][0]
                setattr(mod, attr, wrap_function(module, name, fn))
    from yumiscript_core import apps
    for module in ("web", "telegram", "ai", "game", "ui"):
        try:
            binding = apps.get_module(module)
        except Exception:
            continue
        for name, value in list(binding.items()):
            if isinstance(value, type):
                wrap_constructor(module, name, value)
            elif callable(value):
                originals.setdefault(id(value), []).append((module, name, value))
        for mod_name, mod in list(sys.modules.items()):
            if not mod_name.startswith("yumiscript_core") or mod is None:
                continue
            for attr, value in list(vars(mod).items()):
                if callable(value) and not isinstance(value, type) and id(value) in originals and not attr.startswith("_") and not hasattr(value, "__wrapped_ref__"):
                    m, n, fn = originals[id(value)][0]
                    setattr(mod, attr, wrap_function(m, n, fn))
    real_get = stdlib.get_module

    def get_module(name):
        exported = real_get(name)
        if not isinstance(exported, dict):
            note("get_module of an application module (%s)" % name)
            return exported
        return RecordedModule(name, {k: (wrap_function(name, k, v) if callable(v) and not isinstance(v, type) else v) for k, v in exported.items()})
    stdlib.get_module = get_module
    # any other way into the reference: a call from the test's own code into yumiscript_core
    sys.setprofile(profile)
    threading.setprofile(None)


def profile(frame, event, arg):
    if event != "call" or state["test"] == OUTSIDE or state["depth"] > 0:
        return
    code = os.path.normpath(frame.f_code.co_filename)
    if not code.startswith(CORE + "/"):
        return
    caller = os.path.normpath(frame.f_back.f_code.co_filename) if frame.f_back else ""
    if os.path.basename(code) == "db.py" and frame.f_code.co_name == "made":
        return              # a condition (database.more(5)): it stands in the arguments of the step that takes it
    if caller.startswith(TESTS + "/") and frame.f_code.co_name not in ("__repr__",):     # __repr__: the text of an assertion message, not a result
        note("the test calls the Python reference directly: " + frame.f_code.co_name + " (" + os.path.basename(code) + ")")


real_run, real_popen = subprocess.run, subprocess.Popen
real_socket = socket.socket
real_thread_start = threading.Thread.start


def no_run(*a, **k):
    if state["depth"] == 0:
        note("a subprocess (not recorded)")
    return real_run(*a, **k)


class NoPopen(real_popen):
    def __init__(self, *a, **k):
        if state["depth"] == 0:
            note("a subprocess (not recorded)")
        super().__init__(*a, **k)


class NoSocket(real_socket):
    def __init__(self, *a, **k):
        if state["depth"] == 0:
            note("a socket (not recorded)")
        super().__init__(*a, **k)


def no_thread(self, *a, **k):
    if state["depth"] == 0:
        note("a thread (not recorded)")
    return real_thread_start(self, *a, **k)


class Result(unittest.TextTestResult):
    def startTest(self, test):
        cls = test.id().rsplit(".", 1)[0]
        # what ran between two tests belongs to this class only when it (or its module) has a set-up of its own that just ran; otherwise it was the import
        # of a module or the tear-down of another class
        own = "setUpClass" in type(test).__dict__ or hasattr(sys.modules.get(type(test).__module__), "setUpModule")
        if own:
            for why in outside_notes:
                class_notes.setdefault(cls, set()).add(why)
        outside_notes.clear()
        live.clear()
        random_map.clear()
        seen_paths.clear()
        pending_files.clear()
        last_listing.clear()
        counter["n"] = 0
        state["test"] = test.id()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        state["test"] = OUTSIDE


def one_pass(names):
    suite = unittest.TestLoader().loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=0, resultclass=Result, stream=open(os.devnull, "w")).run(suite)
    return result, {t.id() for t, _ in result.failures + result.errors}, {t.id() for t, _ in result.skipped}


def merge_passes(a, b):
    """the same steps (expressions) in both passes, with values that differ (a token, a time): those values are VOLATILE - not compared, only that the
    step gives a value; anything else that differs keeps the method Python-only"""
    if len(a) != len(b):
        return None
    out = []
    for x, y in zip(a, b):
        if x["expr"] != y["expr"] or ("error" in x) != ("error" in y) or x.get("notimpl") != y.get("notimpl"):
            return None
        if x == y:
            out.append(x)
            continue
        if "error" in x:
            return None
        z = dict(x)
        z["volatile"] = True
        z["literal"] = None
        out.append(z)
    return out


def manifest_name(method):
    if len(method) <= 90:
        return method
    return method[:70] + "." + hashlib.sha256(method.encode("utf-8")).hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--tests-out-prefix", default=None)
    ap.add_argument("names", nargs="+")
    args = ap.parse_args()
    install()
    subprocess.run, subprocess.Popen, socket.socket, threading.Thread.start = no_run, NoPopen, NoSocket, no_thread
    outcomes = []
    import time
    for number in (1, 2):
        if number == 2:
            time.sleep(1.5)     # values made from the clock (seconds) differ between the passes and are seen as volatile
        state["pass"] = number
        result, bad, skipped = one_pass(args.names)
        outcomes.append((bad, skipped))
        print("pass", number, "tests", result.testsRun, "failed", len(bad), "skipped", len(skipped), file=sys.stderr)
    sys.setprofile(None)
    subprocess.run, subprocess.Popen, socket.socket, threading.Thread.start = real_run, real_popen, real_socket, real_thread_start
    bad = outcomes[0][0] | outcomes[1][0]
    skipped = outcomes[0][1] | outcomes[1][1]
    methods, why = {}, {}
    names = set(steps.get(1, {})) | set(steps.get(2, {})) | set(notes.get(1, {})) | set(notes.get(2, {}))
    for test in sorted(n for n in names if n != OUTSIDE):
        if test in bad or test in skipped:
            why[test] = ["the test failed or was skipped in the recording"]
            continue
        a, b = steps.get(1, {}).get(test, []), steps.get(2, {}).get(test, [])
        reasons = sorted(set(notes.get(1, {}).get(test, []) + notes.get(2, {}).get(test, []) + list(class_notes.get(test.rsplit(".", 1)[0], ()))))
        if a != b:
            merged = merge_passes(a, b)
            if merged is None:
                first = next((i for i, (x, y) in enumerate(zip(a, b)) if x["expr"] != y["expr"] or ("error" in x) != ("error" in y) or ("error" in x and x != y)), min(len(a), len(b)))
                show = lambda rows: json.dumps(rows[first], ensure_ascii=False)[:160] if first < len(rows) else "(none)"
                reasons.append("the steps differ between two passes: step %d %s | %s" % (first + 1, show(a), show(b)))
            else:
                a = merged
        if len(a) > MAX_STEPS:
            reasons.append("more than %d steps" % MAX_STEPS)
        if reasons or not a:
            why[test] = reasons or ["no step recorded (the test does not use the reference standard library in process)"]
            continue
        methods[test] = a
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):
        old.unlink()
    for test, rows in methods.items():
        (out / (manifest_name(test) + ".json")).write_text(json.dumps({"schema": 1, "method": test, "steps": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "_notes.json").write_text(json.dumps({"schema": 1, "not_replayable": why}, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("recorded", sum(len(v) for v in methods.values()), "steps for", len(methods), "methods;", len(why), "methods not replayable", file=sys.stderr)
    if args.tests_out_prefix:
        generate_all(args.tests_out_prefix, out)


def generate_all(prefix, out):
    groups = {}
    for f in sorted(Path(out).glob("test_*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        groups.setdefault(data["method"].split(".")[0], []).append(data)
    for module, items in groups.items():
        generate(Path(prefix + "_" + module[5:] + ".yus"), Path(out), items)


def generate(path, manifest, items):
    rel = str(manifest.resolve().relative_to(ROOT))
    modules = sorted({m for data in items for row in data["steps"] for m in row["imports"]})
    lines = ["// GENERATED by devtools/record_api.py (do not edit): one YumiScript test per Python method.  Each performs, with the NATIVE standard library, every call",
             "// the Python method made into the reference standard library and requires the recorded outcome (value, display, or error).  Recording: %s" % rel,
             'import "../../selfhost/build/mtest.yus" as mt',
             'import "apiruns_lib.yus" as lib',
             "import std.system as system"] + ["import std.%s as m_%s" % (m, m) for m in sorted(set(modules) | ({"decimal"} if any(r.get("decimal") for d in items for r in d["steps"]) else set()))] + [""]
    names = []
    for data in items:
        method = data["method"]
        name = method.split(".")[-1]
        if name in names:
            name = method.split(".")[-2] + "_" + name
        names.append(name)
        body = []
        for i, row in enumerate(data["steps"], 1):
            label = yumiscript_string("%s step %d: %s" % (method.split(".", 1)[1], i, row["expr"][:120]))
            if "put" in row:
                pairs = ", ".join("[%s, %s, %d]" % (yumiscript_string(r), yumiscript_string(b), m) for r, b, m in row["put"])
                body.append("    lib.put_files([%s])" % pairs)
                continue
            if "files" in row:
                pairs = ", ".join("[%s, %d]" % (yumiscript_string(k), v) for k, v in sorted(row["files"].items()))
                body.append("    lib.files_state([%s], %s)" % (pairs, label))
                continue
            if "error" in row:
                body.append("    lib.fails(fn() => %s, %s, %s)" % (row["expr"], yumiscript_string(row["error"]), label))
            elif row.get("notimpl"):
                body.append("    lib.fails_any(fn() => %s, %s)" % (row["expr"], label))
            else:
                target = row.get("var") or "r%d" % i
                body.append("    let %s = %s" % (target, row["expr"]))
                literal = row["literal"] if row["literal"] is not None else "null"
                has = "true" if row["literal"] is not None else "false"
                if row.get("opaque") or row.get("volatile"):
                    pass
                elif row.get("decimal"):
                    body.append("    lib.check_decimal(%s, %s, %s)" % (target, yumiscript_string(row["display"]), label))
                else:
                    body.append("    lib.check(%s, %s, %s, %s, %s)" % (target, literal, has, yumiscript_string(row["display"]), label))
        lines.append("fn %s() {" % name)
        lines.append("    lib.fresh()")
        lines += body
        lines.append("}")
        lines.append("")
    if set(modules) & {"database", "sqlite", "telegram"}:
        lines.append("let child = lib.helpers()")
        lines.append("if child >= 0 { system.exit(child) }")
    for name in names:
        lines.append('mt.test("%s", %s)' % (name, name))
    lines.append("system.exit(mt.run())")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

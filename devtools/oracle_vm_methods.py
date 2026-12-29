"""Reference answers for the bytecode / VM test methods (test_bytecode, test_vm_objects, test_vm_projects), used by devtools/record_frontend_oracle.py --methods.

The Python methods run unchanged (their own inputs, their own assertions against the Python reference).  While they run, the calls they make into the reference are
observed: every `compare(source, variable)`, every `compile_source` + `run_program` pair (with its step budget and its result or error) and every `loads` of a hand-made
blob.  For each observed program the reference's answer is written: the sha-256 of the bytecode the Python compiler makes for it, the standard output of the run and
the first line of the error (`YumiScript error: NAME:LINE:COL: DETAIL`).  A compared variable is shown by appending `print(VAR)` and `print(json.encode(VAR))` to the
program (the reference runs the appended program too).  tests/g2_programs/test_oracle_vm.yus compiles every program with the native compiler (bootstrap/yumic-seed
compile: the bytes must equal the reference's) and runs the bytecode on the YumiScript VM (selfhost/vm/yumiscript_vm.yus built natively by the seed).
"""
import base64
import contextlib
import hashlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from yumiscript_core import bytecode as B  # noqa: E402
from yumiscript_core.frontend import YumiScriptError  # noqa: E402
from yumiscript_core.runtime import execute  # noqa: E402

PYTHON_TEXT = re.compile(r"codec|Expecting|char \d+|line \d+ column|JSON")
state = {"method": None, "paused": 0, "last": None, "runs": {}}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def add(row):
    rows = state["runs"].setdefault(state["method"], [])
    if row not in rows:
        rows.append(row)


def reference_run(source, name, max_steps=None, files=None):
    """compile + run on the Python VM (in a scratch directory holding `files` when the program imports them); (stdout, first error line or None)"""
    kwargs = {} if max_steps is None else {"max_steps": max_steps}
    out = io.StringIO()
    error = None
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
        here = os.getcwd()
        for file, text in (files or {}).items():
            Path(tmp, file).write_text(text, encoding="utf-8")
        os.chdir(tmp)
        try:
            real["run_program"](real["compile_source"](source, name), **kwargs)
        except YumiScriptError as exc:
            error = "YumiScript error: " + str(exc).split("\n")[0]
        finally:
            os.chdir(here)
    return out.getvalue(), error


def program_row(source, name, max_steps=None, variable=None, files=None):
    shown = source
    if variable:
        trial = source + "\nprint(%s)\nimport std.json as oracle_json\nprint(oracle_json.encode(%s))\n" % (variable, variable)
        out, error = reference_run(trial, name, max_steps, files)
        shown = trial if error is None else source + "\nprint(%s)\n" % variable
    out, error = reference_run(shown, name, max_steps, files)
    if variable:
        assert error is None, (source, error)
    row = {"kind": "run", "name": name, "source": shown, "sha256": sha(B.dumps(real["compile_source"](shown, name))), "max_steps": max_steps,
           "stdout": out, "error": error}
    if files:
        row["files"] = files
    return row


def compile_row(source, name):
    return {"kind": "compile", "name": name, "source": source, "sha256": sha(B.dumps(real["compile_source"](source, name)))}


def blob_row(blob):
    try:
        real["loads"](blob)
        raise AssertionError("a malformed blob was accepted by the reference")
    except YumiScriptError as exc:
        text = "YumiScript error: " + str(exc)
    return {"kind": "blob", "blob": base64.b64encode(blob).decode("ascii"), "error": text, "exact": not PYTHON_TEXT.search(text)}


# ---- hooks -------------------------------------------------------------------------------------------------------------------------
real = {"compile_source": B.compile_source, "run_program": B.run_program, "loads": B.loads, "execute_file": None}


def h_compile_source(source, filename=""):
    if not state["paused"]:
        state["last"] = (source, filename)
    return real["compile_source"](source, filename)


def h_run_program(program, env=None, **kwargs):
    if state["paused"] or state["last"] is None:
        return real["run_program"](program, env, **kwargs)
    source, name = state["last"]
    variable = VARIABLES.get(state["method"])
    files = None
    if name.startswith("/"):
        here = Path(name)
        files = {p.name: p.read_text(encoding="utf-8") for p in sorted(here.parent.iterdir()) if p.is_file() and p.suffix == ".yus"}
        name = here.name
    state["paused"] += 1
    try:
        add(program_row(source, name, kwargs.get("max_steps"), variable, files))
    finally:
        state["paused"] -= 1
    return real["run_program"](program, env, **kwargs)


def h_loads(data):
    if not state["paused"] and state["last"] is None:
        add(blob_row(data))
    return real["loads"](data)


# methods that compare an environment value without compare(): the variable they read
VARIABLES = {"test_vm_projects.VMProjects.test_lambda_default_and_changed_scope": "result",
             "test_vm_objects.VMObjects.test_errors_from_import_and_cleanup": "result"}

METHODS = {
    "test_bytecode.BytecodeTests": ["test_closure_and_itervar", "test_collections_and_short_circuit", "test_contracts_and_locations", "test_early_return_inside_loop",
                                    "test_errors_and_order", "test_for_break_continue_nested", "test_fuzz_portable_expressions", "test_index_assign_and_union_contract",
                                    "test_lambda_and_interpolation", "test_malformed_bytecode", "test_optimizer", "test_record_constructor", "test_while_control_and_scope"],
    "test_vm_objects.VMObjects": ["test_errors_from_import_and_cleanup", "test_instruction_budget_not_catchable"],
    "test_vm_projects.VMProjects": ["test_call_failures_match", "test_lambda_default_and_changed_scope"],
}


def record():
    import importlib
    result = {}
    for owner, names in METHODS.items():
        module_name, class_name = owner.split(".")
        module = importlib.import_module(module_name)
        base = getattr(module, class_name)
        saved = {k: getattr(module, k) for k in ("compile_source", "run_program", "loads") if hasattr(module, k)}

        class Recording(base):
            def compare(self, source, variable=None):
                add(compile_row(source, "test.yus"))
                add(program_row(source, "test.yus", None, variable))
                state["paused"] += 1
                try:
                    return super().compare(source, variable)
                finally:
                    state["paused"] -= 1

        Recording.__name__ = class_name
        Recording.__qualname__ = class_name
        for k, v in (("compile_source", h_compile_source), ("run_program", h_run_program), ("loads", h_loads)):
            if k in saved:
                setattr(module, k, v)
        try:
            for name in names:
                state["method"] = owner + "." + name
                state["last"] = None
                suite = unittest.TestSuite([Recording(name)])
                outcome = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
                if not outcome.wasSuccessful() or outcome.skipped:
                    raise SystemExit("the Python method failed or was skipped while recording: " + state["method"] + " " + str(outcome.failures + outcome.errors))
                if not state["runs"].get(state["method"]):
                    raise SystemExit("nothing observed for " + state["method"])
                result[state["method"]] = {"runs": state["runs"][state["method"]]}
        finally:
            for k, v in saved.items():
                setattr(module, k, v)
    # test_optimizer also reads the disassembly: the reference's text facts are kept so that the native disassembler is checked for them
    source = 'fn f() { return 7*8; print("never") }; let r=f()'
    text = B.disassemble(real["compile_source"](source))
    assert "56" in text and "never" not in text and "BINARY" not in text
    result["test_bytecode.BytecodeTests.test_optimizer"]["disassembly"] = {"source": source, "sha256": sha(B.dumps(real["compile_source"](source))), "text": text,
                                                                         "contains": ["56"], "absent": ["never", "BINARY"]}
    return result

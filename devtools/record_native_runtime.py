#!/usr/bin/env python3
"""record_native_runtime.py: the oracle table of tests/test_native_runtime.py (Differential: objects, independent runtime examples, performance) and of tests/test_vm_objects.py / test_bytecode.py
when given as modules; written to tests/manifests/snippets/native_runtime.json and read by tests/g2_programs/test_net4_runtime_ports.yus (no Python at test time).
The reference is the Python CLI: `python3 yumiscript.py compile P.yus -o P.ybc` and `python3 yumiscript.py run P.ybc [--max-steps N]`; recorded per program: source, max steps, the reference's exit
status, standard output and the first line of standard error.  The performance entry records the seconds the reference needs for fib(18) (best of 3) on the recording host.
Run: python3 devtools/record_native_runtime.py"""
import ast, json, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_native_runtime as T

OUT = ROOT / "tests" / "manifests" / "snippets" / "native_runtime.json"


def reference(source, max_steps=None):
    d = tempfile.mkdtemp(prefix="nr-rec-")
    ybc = T.compile_program(d, source)
    extra = ["--max-steps", str(max_steps)] if max_steps else []
    ref = subprocess.run([*T.CLI, "run", str(ybc), *extra], capture_output=True, text=True, encoding="utf-8", timeout=120, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    return {"source": source, "max_steps": max_steps, "status": ref.returncode, "stdout": ref.stdout.replace(d, "DIR"), "stderr_first": ref.stderr.splitlines()[0].replace(d, "DIR") if ref.stderr else ""}


if __name__ == "__main__":
    table = {"objects": {}, "examples": {}}
    for name, source in T.Differential.OBJECT_CASES.items():
        table["objects"][name] = reference(source, 200000)
    folder = ROOT / "examples" / "independent_runtime"
    for path in sorted(folder.glob("*.yus")):
        table["examples"][path.stem] = reference(path.read_text(encoding="utf-8"))
    source = "fn fib(n) {\n    if n < 2 { return n }\n    return fib(n - 1) + fib(n - 2)\n}\nprint(fib(18))"
    d = tempfile.mkdtemp(prefix="nr-rec-")
    ybc = T.compile_program(d, source)
    best = None
    for _ in range(3):
        t = time.perf_counter()
        done = subprocess.run([*T.CLI, "run", str(ybc), "--max-steps", "50000000"], capture_output=True, text=True)
        best = min(best or 1e9, time.perf_counter() - t)
    table["performance"] = {"source": source, "max_steps": 50000000, "stdout": done.stdout, "python_seconds": round(best, 3)}
    # the damaged files of test_bad_input_files (a dict literal of bytes in the method), as base64
    import ast, base64
    tree = ast.parse((ROOT / "tests" / "test_native_runtime.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "test_bad_input_files":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Dict):
                    table["bad_files"] = {k.value: base64.b64encode(ast.literal_eval(v)).decode() for k, v in zip(sub.keys, sub.values)}
    # tests/test_vm_objects.py and tests/test_bytecode.py: `compare(source, variable)` runs the source by the tree interpreter and by the bytecode VM (both Python) and demands the same
    # output; the compared output (and, for a variable, its printed value, appended as `print(VARIABLE)`) is recorded once
    import contextlib, io, os
    sys.path.insert(0, str(ROOT))
    from yumiscript_core.bytecode import compile_source, dumps, loads, run_program
    from yumiscript_core.runtime import execute

    def strip_loc(text):
        """the position prefix of a message (`FILE.yus:L:C: ` or `L:C: ` at the start of a line) is removed; the YumiScript test removes the same"""
        out = []
        for line in text.split("\n"):
            head, sep, rest = line.partition(": ")
            parts = head.split(":")
            if sep and len(parts) >= 2 and parts[-1].isdigit() and parts[-2].isdigit() and (len(parts) == 2 or (len(parts) == 3 and parts[0].endswith(".yus"))):
                line = rest
            out.append(line)
        return "\n".join(out)

    def both(source, variable=None, name=""):
        text = source if variable is None else source.rstrip("\n") + "\nprint(%s)\n" % variable
        outs = []
        for run in (lambda: execute(text), lambda: run_program(loads(dumps(compile_source(text, name))))):
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                run()
            outs.append(buffer.getvalue())
        assert outs[0] == outs[1], (source, outs)
        return {"source": text, "stdout": strip_loc(outs[0])}

    def compares(path, method):
        tree = ast.parse(Path(path).read_text())
        found = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == method:
                for call in ast.walk(node):
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "compare":
                        found.append((ast.literal_eval(call.args[0]), ast.literal_eval(call.args[1]) if len(call.args) > 1 else None))
        return found

    vmo = {}
    for method in ("test_finally_unwinds_loops_and_returns", "test_classes_methods_and_nominal_checks", "test_privacy_and_caught_runtime_errors", "test_host_callable_and_parallel_map", "test_tuples_sets_and_contracts"):
        vmo[method] = [both(src, var) for src, var in compares(ROOT / "tests" / "test_vm_objects.py", method)]
    # the second half of test_host_callable_and_parallel_map: a host (Python) calls a YumiScript function with its default argument and gets 10
    vmo["test_host_callable_and_parallel_map"].append(both("fn f(x: int = 9) { return x+1 }\nprint(f())"))
    table["vm_objects"] = vmo
    table["bytecode"] = {"examples": {name: both((ROOT / "examples" / (name + ".yus")).read_text(), None, "test.yus") for name in ("hello", "grade")},
                         "round_trip": {"source": "let x=2", "encoded": dumps(compile_source("let x=2")).decode()},
                         "std_import": both("import std.math as math; let x = math.sqrt(25)", "x", "test.yus")}
    OUT.write_text(json.dumps(table, indent=1, ensure_ascii=True) + "\n")
    print({k: len(v) for k, v in table.items()}, "fib reference seconds", table["performance"]["python_seconds"])
    for k, v in table["objects"].items():
        print(k, v["status"], v["stderr_first"][:70])

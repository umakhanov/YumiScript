"""Reference answers for the YumiScript-written standard library methods that the Rust-VM recording (devtools/record_vmruns.py) could not keep
(test_std_yumiscript CollectionsPort.test_collections_differential, ConfigPort.test_config_load; test_std_regex RegexOnYumiScriptVM.test_hand_written_patterns), used by
devtools/record_frontend_oracle.py --methods std.

  programs   {"text", "expected": [line, ...]}: the very program the Python method builds (the import of the port written {STD}/MODULE.yus, made relative again by the
             replay), and one expected line per case computed by the Python reference exactly as the method compares them (test_std_yumiscript.reference, flattened);
             tests/g2_programs/test_oracle_std.yus builds the program natively with the seed and compares line by line
  regex      {"text", "expected": {index: [kind, value]}}: the RegexOnYumiScriptVM programs (chunks of 10 patterns, the first 5 inputs) with the reference answer of every call
             (test_std_regex.expected); the replay compiles them with the seed's compiler, runs them on the YumiScript VM and parses the output as test_std_regex.parse_output
  config     the files of test_config_load (by relative names), the program and the expected first two lines / the prefix of the third
"""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import test_std_yumiscript as tsm  # noqa: E402
import test_std_regex as tsr  # noqa: E402

# the machine of std.regex stands in the native runtime; a VM runs the model in YumiScript that the machine is held to, as tests/test_std_regex.py does
MODEL = "{STD}/../../tests/fixtures/regex_model.yus"


def std_programs(cases, chunk=400):
    """the programs of test_std_yumiscript.run_cases with the import of each port as {STD}/MODULE.yus"""
    modules = sorted({c.module for c in cases})
    out = []
    for start in range(0, len(cases), chunk):
        part = cases[start:start + chunk]
        lines = ['import "{STD}/%s.yus" as m_%s\n' % (m, m) for m in modules]
        lines.append(tsm.HARNESS)
        expected = []
        for c in part:
            shower = "native_json.encode" if c.json_result() else "show"
            lines.append(f'try {{ print("OK " + {shower}({c.call_source("m_" + c.module)})) }} catch err {{ print("ERR " + h_flat(err)) }}\n')
            expected.append(tsm.reference(c).replace("\n", "\\n"))
        out.append({"text": "".join(lines), "expected": expected})
    return out


def collections_method():
    captured = []
    real = tsm.differential

    def hooked(testcase, cases, **kwargs):
        captured.append(list(cases))
        return real(testcase, cases, **kwargs)
    tsm.differential = hooked
    try:
        name = "test_collections_differential"
        outcome = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(unittest.TestSuite([tsm.CollectionsPort(name)]))
        if not outcome.wasSuccessful() or outcome.skipped or len(captured) != 1:
            raise SystemExit("test_collections_differential failed or was skipped while recording")
    finally:
        tsm.differential = real
    return {"test_std_yumiscript.CollectionsPort.test_collections_differential": {"programs": std_programs(captured[0]), "min_cases": 1001, "err_prefix": True}}


def config_method():
    ref = tsm.get_module("config")["load"]
    files = {"good.ini": "[server]\nhost = example.org\nport: 8080\n[DEFAULT]\nmode = x\n", "bad.ini": "[a]\n[a]\n"}
    with tempfile.TemporaryDirectory(prefix="stdm-") as tmp:
        for name, text in files.items():
            Path(tmp, name).write_text(text, encoding="utf-8")
        here = os.getcwd()
        os.chdir(tmp)
        try:
            first = "OK " + tsm.show(ref("good.ini"))
            try:
                ref("bad.ini")
                raise AssertionError("bad.ini was accepted")
            except ValueError as error:
                second = "ERR " + str(error).replace("\n", "\\n")
            try:
                ref("missing.ini")
                raise AssertionError("missing.ini was accepted")
            except ValueError as error:
                assert str(error).startswith("std.config.load: ")
        finally:
            os.chdir(here)
    text = 'import "{STD}/config.yus" as c\n' + tsm.HARNESS + '''
try { print("OK " + show(c.load("good.ini"))) } catch err { print("ERR " + h_flat(err)) }
try { print("OK " + show(c.load("bad.ini"))) } catch err { print("ERR " + h_flat(err)) }
try { print("OK " + show(c.load("missing.ini"))) } catch err { print("ERR " + h_flat(err)) }
'''
    return {"test_std_yumiscript.ConfigPort.test_config_load": {"config": {"files": files, "text": text, "lines": [first, second], "third_prefix": "ERR std.config.load: "}}}


def regex_method(chunk=10):
    patterns, inputs = tsr.HAND, tsr.INPUTS[:5]
    programs = []
    for lo in range(0, len(patterns), chunk):
        part = tsr.cases_for(patterns[lo:lo + chunk], inputs)
        expected = {}
        for k, case in enumerate(part):
            if tsr.host_diverges(case):
                continue
            kind, value = tsr.expected(case)
            expected[str(k)] = [kind, value]
        programs.append({"text": tsr.program(MODEL, part), "count": len(part), "expected": expected})
    out = {"test_std_regex.RegexOnYumiScriptVM.test_hand_written_patterns": {"regex": programs}}
    # the generated slice of the corpus (chunks of 10 patterns, the first 4 inputs) and the error patterns with the argument checks (one program), as RegexOnYumiScriptVM does
    good, bad = tsr.corpus()
    generated = good[len(patterns):len(patterns) + 150]
    programs = []
    for lo in range(0, len(generated), chunk):
        part = tsr.cases_for(generated[lo:lo + chunk], tsr.INPUTS[:4])
        expected = {str(k): list(tsr.expected(case)) for k, case in enumerate(part) if not tsr.host_diverges(case)}
        programs.append({"text": tsr.program(MODEL, part), "count": len(part), "expected": expected})
    out["test_std_regex.RegexOnYumiScriptVM.test_generated_patterns"] = {"regex": programs}
    cases = []
    for pattern in bad:
        cases += [("matches", (pattern, "a")), ("replace", (pattern, "x", "a"))]
    cases += tsr.ARGUMENTS
    expected = {str(k): list(tsr.expected(case)) for k, case in enumerate(cases) if not tsr.host_diverges(case)}
    out["test_std_regex.RegexOnYumiScriptVM.test_error_patterns_and_arguments"] = {"regex": [{"text": tsr.program(MODEL, cases), "count": len(cases), "expected": expected}]}
    out["test_std_regex.RegexCorpus.test_corpus_has_enough_patterns"] = {"corpus": {"good": len(good), "bad": len(bad)}}
    return out


def record():
    if sys.version_info[:2] != (3, 13):
        raise SystemExit("record the std methods with the reference host CPython 3.13 (the module answers follow it)")
    result = {}
    for part in (collections_method, config_method, regex_method):
        result.update(part())
    return result

#!/usr/bin/env python3
"""record_large_sources.py: records ONCE what the Python reference answers in tests/test_large_sources.py (test_the_sizes_are_what_the_tests_claim, test_instruction_limit_in_both_loaders,
test_file_size_limit_in_both_loaders, test_older_versions_are_still_read_under_the_same_envelope) into tests/manifests/large_sources_loads.json; tests/g2_programs/test_net5_large_sources.yus replays it
against the native tools.  Run with the reference environment (devtools env); it never runs in the YumiScript test."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import test_large_sources as t
from yumiscript_core.bytecode import MAGIC, MAGIC_V1, MAGIC_V2, MAX_BYTES, MAX_INSNS, loads
from yumiscript_core.frontend import YumiScriptError

def result(data):
    try:
        program = loads(data)
        return {"ok": True, "chunks": len(program.chunks)}
    except YumiScriptError as exc:
        return {"ok": False, "error": str(exc)}

source, expected, functions = t.generate(100_000)
out = {"sizes": {"expected": expected, "functions": functions, "length": len(source)}}
out["insns_at"] = result(t.blob(t.instruction_program(MAX_INSNS)))
out["insns_over"] = result(t.blob(t.instruction_program(MAX_INSNS + 1)))
out["size_at"] = result(MAGIC + b" " * (MAX_BYTES - len(MAGIC)))
out["size_over"] = result(MAGIC + b" " * (MAX_BYTES - len(MAGIC) + 1))
out["older"] = {name: result(t.blob(t.chunk_program(3000), magic)) for name, magic in (("v1", MAGIC_V1), ("v2", MAGIC_V2), ("v3", MAGIC))}
(ROOT / "tests/manifests/large_sources_loads.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
print(json.dumps(out, indent=1)[:900])

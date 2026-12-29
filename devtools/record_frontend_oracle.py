"""Record independent frontend bytecode and diagnostics for the YumiScript compiler replay.

usage: python3 devtools/record_frontend_oracle.py                 tests/manifests/frontend_oracle.json (replayed by tests/g2_programs/test_frontend_oracle.yus)
       python3 devtools/record_frontend_oracle.py --methods vm    tests/manifests/oracle_methods/vm.json: reference answers of the bytecode / VM methods
                                                                   (devtools/oracle_vm_methods.py; replayed by tests/g2_programs/test_oracle_vm.yus)
       python3 devtools/record_frontend_oracle.py --methods frontend   tests/manifests/oracle_methods/frontend.json: reference answers of the compiler methods
                                                                   (devtools/oracle_frontend_methods.py; replayed by tests/g2_programs/test_oracle_frontend.yus)
       python3 devtools/record_frontend_oracle.py --methods std   tests/manifests/oracle_methods/std.json: reference answers of the YumiScript-written std ports that the
                                                                   Rust-VM recording could not keep (devtools/oracle_std_methods.py; tests/g2_programs/test_oracle_std.yus)
The method recordings hold repository sources by path and sha-256: record them again after the sources changed (the replay reports a changed source as STALE).
"""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_independent_frontend import BAD_SOURCES, Generator, reference
from test_native_runtime import Differential


def case(name, source):
    bytecode, error = reference(source, "case.yus")
    row = {"case": str(name), "source": source}
    if error is None:
        row["sha256"] = hashlib.sha256(bytecode).hexdigest()
    else:
        row["error"] = error
    return row


def generated():
    for seed in range(500):
        generator = Generator(20261208 + seed)
        source = generator.program()
        yield case(seed, generator.mutate(source) if seed % 2 else source)


def runtime_fixtures():
    programs = {}
    for attr in dir(Differential):
        value = getattr(Differential, attr)
        if attr.isupper() and isinstance(value, dict):
            programs.update({f"{attr}.{key}": source for key, source in value.items() if isinstance(source, str)})
    return [case(name, source) for name, source in programs.items()]


def write_methods(group):
    sys.path.insert(0, str(ROOT / "devtools"))
    if group == "vm":
        import oracle_vm_methods as source
    elif group == "std":
        import oracle_std_methods as source
    else:
        import oracle_frontend_methods as source
    methods = source.record()
    out = ROOT / "tests/manifests/oracle_methods" / (group + ".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"schema": 1, "recorder": "devtools/record_frontend_oracle.py --methods " + group, "methods": methods}, ensure_ascii=True, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("recorded", len(methods), "methods into", out.relative_to(ROOT))


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--methods":
    write_methods(sys.argv[2])
elif __name__ == "__main__":
    data = {"schema": 1, "syntax": [case(name, source) for name, source in BAD_SOURCES.items()],
            "generated": list(generated()), "runtime_fixtures": runtime_fixtures()}
    path = ROOT / "tests/manifests/frontend_oracle.json"
    path.write_text(json.dumps(data, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")

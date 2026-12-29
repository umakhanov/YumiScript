#!/usr/bin/env python3
"""Record the Python reference's transcripts of tests/test_native_web_ws.py for tests/g2_programs/test_web_ws_dynamic.yus (devtools: needed only to TAKE the
recording, never shipped).  G.3.

usage: record_ws_transcripts.py [-o tests/manifests/oracle_methods/web_ws.json]

The Python test runs one app (its APP) on the reference (`yumiscript run`) and natively, drives both with the same raw-socket scenarios and compares the transcripts.
Here the scenarios of the test module run against the REFERENCE only (the test's own code: start, Client, the s_* functions), twice; a scenario whose two
transcripts differ is recorded with "stable": false (the method's own exceptions for the reference's documented races are then applied by the YumiScript test).
A transcript is written as JSON: a frame (opcode, payload) as [opcode, hex of the payload], ("close", code) as ["close", code], ("eof", b"") as ["eof", ""],
bytes as {"hex": ...}; numbers, booleans, texts and dicts as they are.  The YumiScript test runs its port of each scenario against the native server.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def encode(value):
    if isinstance(value, tuple) and len(value) == 2:
        tag, payload = value
        if tag == "close":
            return ["close", payload]
        if tag == "eof":
            return ["eof", ""]
        return [tag, payload.hex()]
    if isinstance(value, (bytes, bytearray)):
        return {"hex": bytes(value).hex()}
    if isinstance(value, list):
        return [encode(v) for v in value]
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    return value


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out", default=str(ROOT / "tests" / "manifests" / "oracle_methods" / "web_ws.json"))
    args = ap.parse_args()
    import tempfile
    import test_native_web_ws as w
    tmp = Path(tempfile.mkdtemp(prefix="ws_record_"))
    source = tmp / "wsapp.yus"
    source.write_text(w.APP)
    out = {}
    for attempt in (1, 2):
        process, port = w.start([sys.executable, str(ROOT / "yumiscript.py"), "run", str(source)], dict(os.environ))
        try:
            for scenario in w.SCENARIOS:
                out.setdefault(scenario.__name__, []).append(encode(scenario(port)))
        finally:
            w.stop(process)
    record = {"schema": 1, "recorder": "devtools/record_ws_transcripts.py", "app_sha256": __import__("hashlib").sha256(w.APP.encode()).hexdigest(),
              "app": w.APP, "scenarios": {name: {"transcript": runs[0], "stable": runs[0] == runs[1]} for name, runs in out.items()}}
    Path(args.out).write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print({name: v["stable"] for name, v in record["scenarios"].items()}, file=sys.stderr)


if __name__ == "__main__":
    main()

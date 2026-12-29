#!/usr/bin/env python3
"""record_api_client.py: records ONCE what the Python reference does in tests/test_api_client.py (the PROGRAM against the loopback server of the test) into tests/manifests/api_client.json:
the program text (module path and port are placeholders), the reference's output, the expected text of the test and the hit counts of the server.  tests/g2_programs/test_net5_api_client.yus
replays the program NATIVELY against a YumiScript loopback server (tests/g2_programs/api_client_server.yus).  Run: cd tests && PYTHONPATH=..:. python3 ../devtools/record_api_client.py"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import test_api_client as t
t.ApiTests.setUpClass()
ref = t.ApiTests.out["ref"]
assert ref.returncode == 0, ref.stderr[-500:]
hits = {"%s|%s|%s" % k: v for k, v in t.Handler.hits.items() if k[0] == "ref"}
rec = {"program": t.PROGRAM, "expected": t.EXPECTED, "reference_stdout": t.ApiTests.plain(ref.stdout), "hits_reference": hits}
assert rec["reference_stdout"] == t.EXPECTED
(ROOT / "tests/manifests/api_client.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
print(sorted(hits.items()))

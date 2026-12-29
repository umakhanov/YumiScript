#!/usr/bin/env python3
"""Records, once, tests/manifests/sim_drop.json: the outcome of the PYTHON simulator (`yumiscript.py telegram-sim SCENARIO`) for
tests/test_telegram_sim_native.py::test_dropped_and_hanging_calls_and_the_scenario_file: the scenario, the six calls, the status / masked body each one got
(-1 = the connection was dropped or timed out) and the lines the simulator printed (the port written <P>)."""
import json, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT))
import test_telegram_sim_native as t  # noqa: E402
SCENARIO = {"updates": [{"text": "a", "chat": 1}, {"text": "/b", "chat": 2}], "failures": {"sendMessage": ["drop", 429, "hang"], "getMe": [503]}}
CALLS = [["/bot1:T/sendMessage", {"chat_id": 1, "text": "x"}, 20], ["/bot1:T/sendMessage", {"chat_id": 1, "text": "y"}, 20], ["/bot1:T/sendMessage", {"chat_id": 1, "text": "z"}, 1],
         ["/bot1:T/sendMessage", {"chat_id": 1, "text": "w"}, 20], ["/bot1:T/getMe", {}, 20], ["/bot1:T/getUpdates", {"offset": 2}, 20]]
with tempfile.TemporaryDirectory() as d:
    path = Path(d) / "s.json"; path.write_text(json.dumps(SCENARIO))
    sim = t.Running("python", str(path)); got = []
    try:
        for i, (url, body, timeout) in enumerate(CALLS):
            r = sim.call("POST", url, body, timeout=timeout)
            got.append(r[0] if i in (0, 2) else t.seen(*r))
    finally:
        printed = sim.stop()
doc = {"schema": 1, "scenario": SCENARIO, "calls": CALLS, "got": got, "printed": printed.splitlines()}
(ROOT / "tests/manifests/sim_drop.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
print(got, doc["printed"])

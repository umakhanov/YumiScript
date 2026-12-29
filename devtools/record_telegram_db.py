#!/usr/bin/env python3
"""Records, once, tests/manifests/telegram_db.json: the REFERENCE (`yumiscript.py run`) twice over the SAME state database against the Python Bot API simulator (yumiscript_core/telegram_sim.py), as in
tests/test_native_telegram.py::test_conversation_in_a_database_and_a_second_start: the program PROGRAM, the 36 updates, and for each start the exit status, the standard output (source positions
removed, the simulator's URL written URL) and every Bot API call the simulator received as [method, data] in order."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT))
import test_native_telegram as t  # noqa: E402
from yumiscript_core.telegram_sim import simulator  # noqa: E402
updates = t.TelegramCase("updates").updates()
rounds = []
with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "tg_db.yus"; src.write_text(t.PROGRAM)
    for _ in range(2):
        with simulator(updates, None, False) as (url, fake):
            env = dict(os.environ); env["TEST_DB"] = str(Path(d) / "persist_reference"); env["TELEGRAM_API_URL"] = url
            done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, env=env, timeout=240, cwd="/")
            calls = [[m, dd] for m, dd, _ in fake.calls]
        rounds.append({"code": done.returncode, "stdout": t.clean(done.stdout.replace(url, "URL")), "calls": calls})
        assert done.returncode == 0, done.stderr[-600:]
doc = {"schema": 1, "program": t.PROGRAM, "updates": updates, "rounds": rounds}
(ROOT / "tests/manifests/telegram_db.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
print([len(r["calls"]) for r in rounds], [len(r["stdout"].splitlines()) for r in rounds])

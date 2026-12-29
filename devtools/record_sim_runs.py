#!/usr/bin/env python3
"""Record the conversations of `yumiscript.py telegram-sim S.json --run BOT` of the Python reference for the scenarios of tests/test_telegram_sim_native.py RunTests
(tests/g2_programs/test_net3_sim_run_ports.yus compares the NATIVE tool with them).  Output: tests/manifests/snippets/sim_runs.json
    python3 devtools/record_sim_runs.py"""
import json, pathlib, re, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOT = ROOT / "tests" / "g2_programs" / "sim_echo_python.yus"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
SCENARIOS = {
    "passing": {"updates": [{"text": "hello", "chat": 5}, {"text": "bye", "chat": 6}],
                "expect": [{"reply_contains": "echo: hello", "chat": 5}, {"reply_count": 1, "chat": 6}, {"no_reply_to": 7}, {"reply_contains": "bye"}]},
    "failing": {"updates": [{"text": "hello", "chat": 5}],
                "expect": [{"reply_contains": "nope"}, {"reply_count": 2}, {"no_reply_to": 5}, {"colour": "red"}]},
    "no_expectations": {"updates": [{"text": "x", "chat": 1}]},
    "injected_failure": {"updates": [{"text": "a", "chat": 1}], "failures": {"sendMessage": [500]}, "expect": [{"reply_count": 1}]},
    "std_telegram_bot": {"updates": [{"text": "hello", "chat": 5}, {"text": "bye", "chat": 6}],
                         "expect": [{"reply_contains": "echo: hello", "chat": 5}, {"reply_count": 1, "chat": 6}, {"no_reply_to": 7}]},
}
out = {}
for name, scenario in SCENARIOS.items():
    with tempfile.TemporaryDirectory() as d:
        pathlib.Path(d, "s.json").write_text(json.dumps(scenario))
        r = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "telegram-sim", "s.json", "--run", str(BOT)], capture_output=True, text=True, timeout=240, env=ENV, cwd=d,
                           stdin=subprocess.DEVNULL)
    text = re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:P", r.stdout).replace(str(BOT), "<BOT>")
    out[name] = {"scenario": scenario, "code": r.returncode, "stdout": text, "stderr": r.stderr}
    print(name, r.returncode, len(text), file=sys.stderr)
(ROOT / "tests/manifests/snippets/sim_runs.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")

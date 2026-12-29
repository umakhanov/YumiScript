#!/usr/bin/env python3
"""Records, once, tests/manifests/analyzer_names.json: the E104 / E107 issues the reference analysis (yumiscript_core.tooling.analyze) reports for the sources of
tests/test_analyzer_names.py::test_unknown_std_module_and_application_members, as [code, message, line, col]."""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from yumiscript_core.tooling import analyze
sources = ["import std.nonexistent as n\nprint(n.x)\n"]
sources += ["import std.%s as m\n" % m for m in ("web", "coro", "python", "regex", "net", "threading", "ui", "telegram")]
sources += ["import std.web as w\nprint(w.anything)\n"]
sources += ["import std.web as w\nprint(w.%s)\n" % m for m in ("route", "stream_route", "sse_publish", "body_read", "ws_send", "text")]
rows = [{"source": s, "issues": [[i.code, i.message, i.line, i.col] for i in analyze(s).issues if i.code in ("E104", "E107")]} for s in sources]
(ROOT / "tests/manifests/analyzer_names.json").write_text(json.dumps({"schema": 1, "rows": rows}, indent=1) + "\n")
print(len(rows), [len(r["issues"]) for r in rows])

#!/usr/bin/env python3
"""Records, once, tests/manifests/db_api.json: what the REFERENCE (`yumiscript.py run`) prints for PREFIX + BODY of tests/test_native_database.py
(DatabaseCase.test_api_matches_the_reference) on a fresh SQLite file: the program text (@PATH@ = the database file), the standard output without source positions
(the path written PATH), the exit status."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT))
import test_native_database as t  # noqa: E402
from test_native_v3 import strip_positions  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    path = str(Path(d) / "api.db")
    program = (t.PREFIX % {"path": "@PATH@"}) + t.BODY
    src = Path(d) / "database_api.yus"; src.write_text(program.replace("@PATH@", path))
    done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, env=dict(os.environ), cwd=str(ROOT), timeout=600)
    assert done.returncode == 0, done.stderr[-600:]
    out = strip_positions(done.stdout).replace(path, "PATH")
doc = {"schema": 1, "program": program, "code": done.returncode, "stdout": out}
(ROOT / "tests/manifests/db_api.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
print(len(out.splitlines()), "lines;", "PATH" in out)

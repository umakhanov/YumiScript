#!/usr/bin/env python3
"""Records, once, tests/manifests/pg_api.json: what the REFERENCE (`yumiscript.py run`) prints for the programs API and TYPES of tests/test_native_database_pg.py
(test_api_matches_the_reference, test_value_types_match_the_reference) against a fresh database of a throw-away PostgreSQL (pg_server.TempPostgres): per program the text
(@URL@ = the database `NAME`), the standard output without source positions (the port written PORT), the exit status."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT))
import pg_server  # noqa: E402
import test_native_database_pg as t  # noqa: E402
from test_native_v3 import strip_positions  # noqa: E402
reason = pg_server.available()
assert not reason, reason
doc = {"schema": 1, "programs": {}}
with pg_server.TempPostgres() as server, tempfile.TemporaryDirectory() as d:
    import psycopg
    for name, program in (("pg_api", t.API), ("pg_types", t.TYPES)):
        with psycopg.connect(server.url("postgres"), autocommit=True) as conn:
            conn.execute('DROP DATABASE IF EXISTS "%s"' % name)
            conn.execute('CREATE DATABASE "%s"' % name)
        text = program.replace("@URL@", "postgresql://postgres@127.0.0.1:%d/%s" % (server.port, name))
        src = Path(d) / (name + ".yus"); src.write_text(text)
        env = dict(os.environ); env["PATH"] = pg_server.bindir() + os.pathsep + env.get("PATH", "")
        done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=600)
        assert done.returncode == 0, done.stderr[-600:]
        out = strip_positions(done.stdout).replace(str(server.port), "PORT")
        doc["programs"][name] = {"program": program, "code": done.returncode, "stdout": out}
        print(name, len(out.splitlines()), "lines")
(ROOT / "tests/manifests/pg_api.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")

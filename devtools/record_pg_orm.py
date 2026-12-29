#!/usr/bin/env python3
"""Records, once, tests/manifests/pg_orm.json: what the REFERENCE (`yumiscript.py run`) prints for the program ORM_MIGRATIONS of
tests/test_native_database_pg.py::test_orm_and_migrations_match_the_reference against a fresh database of a throw-away PostgreSQL (pg_server.TempPostgres): the program text
(@URL@ database `pg_orm`, @DIR@ the migrations directory), the standard output without source positions, the port written PORT and the directory DIR, the exit status."""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT))
import pg_server  # noqa: E402
import test_native_database_pg as t  # noqa: E402
from test_native_v3 import strip_positions  # noqa: E402
reason = pg_server.available()
assert not reason, reason
with pg_server.TempPostgres() as server, tempfile.TemporaryDirectory() as d:
    import psycopg
    with psycopg.connect(server.url("postgres"), autocommit=True) as conn:
        conn.execute('CREATE DATABASE "pg_orm"')
    migrations = Path(d) / "dir"; migrations.mkdir()
    text = t.ORM_MIGRATIONS.replace("@URL@", "postgresql://postgres@127.0.0.1:%d/pg_orm" % server.port).replace("@DIR@", str(migrations))
    src = Path(d) / "pg_orm.yus"; src.write_text(text)
    env = dict(os.environ); env["PATH"] = pg_server.bindir() + os.pathsep + env.get("PATH", "")
    done = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(src)], capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=600)
    out = strip_positions(done.stdout).replace(str(server.port), "PORT").replace(str(migrations), "DIR")
doc = {"schema": 1, "program": t.ORM_MIGRATIONS, "code": done.returncode, "stdout": out}
assert done.returncode == 0, done.stderr[-600:]
(ROOT / "tests/manifests/pg_orm.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
print(len(out.splitlines()), "lines")

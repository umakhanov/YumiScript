"""A database that the first version of a reference app made with .sql files goes on with the tables that stand in the program now: the rows stay, the start can be repeated, new rows are taken.
tests/apps/old_sql holds those files; database.migrate runs them here as it did then.

Run:  cd tests/apps && python3 -m unittest test_ref_old_databases"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import appsupport as A

ROOT = Path(__file__).resolve().parents[2]
APPS = ROOT / "examples/reference_apps"
OLD = Path(__file__).resolve().parent / "old_sql"
# app -> [the module with the tables, rows of then, what is asked, the answer]
CASES = {
    "api": ("src/tables.yus", "INSERT INTO users (username, pass_record, created_at) VALUES ('Ann', 'x', 1)", "SELECT id, username FROM users", "[{id: 1, username: Ann}]"),
    "webapp": ("src/tables.yus", "INSERT INTO users (username, pass_record, created_at) VALUES ('Ann', 'x', 1); INSERT INTO tasks (user_id, title, created_at, updated_at) VALUES (1, 't', 1, 1)", "SELECT title, priority FROM tasks", "[{title: t, priority: normal}]"),
    "site": ("src/tables.yus", "INSERT INTO messages (name, email, topic, message, created_at) VALUES ('a', 'b', 'c', 'd', 1)", "SELECT name FROM messages", "[{name: a}]"),
    "shop": ("src/tables.yus", "UPDATE products SET stock = 77 WHERE id = 1", "SELECT count(*) AS n, max(stock) AS s FROM products", "[{n: 12, s: 80}]"),
    "landing": ("src/tables.yus", "INSERT INTO orders (name, email, model, created_at) VALUES ('a', 'b', 'one', 1)", "SELECT name FROM orders", "[{name: a}]"),
    "template_miniapp": ("../../../yumiscript_core/templates/miniapp/src/tables.yus", "INSERT INTO users (id, created_at) VALUES (7000000000, 'now'); INSERT INTO tasks (user_id, title, created_at) VALUES (7000000000, 't', 'now')", "SELECT user_id, title, done FROM tasks", "[{user_id: 7000000000, title: t, done: 0}]"),
    "template_platform": ("../../../yumiscript_core/templates/platform/src/tables.yus", "UPDATE plans SET price_minor = 5 WHERE code = 'pro'", "SELECT code, price_minor FROM plans ORDER BY id", "[{code: basic, price_minor: 49900}, {code: pro, price_minor: 5}]"),
    "large": ("../../large/src/data/tables.yus", "INSERT INTO users (name, full_name, role, record, created) VALUES ('Ann', 'A', 'owner', 'x', 'now')", "SELECT name FROM users", "[{name: Ann}]"),
    "booking": ("src/store.yus", "INSERT INTO closed VALUES ('2026-01-01')", "SELECT day FROM closed", "[{day: 2026-01-01}]"),
    "bot_shop": ("src/store.yus", "UPDATE products SET stock = 1", "SELECT count(*) AS n, sum(stock) AS s FROM products", "[{n: 3, s: 3}]"),
    "chat": ("src/store.yus", "INSERT INTO messages (room, nick, text, ts, cid) VALUES ('r', 'n', 'a', 1, ''), ('r', 'n', 'b', 2, ''), ('r', 'n', 'c', 3, 'k')", "SELECT text, cid FROM messages ORDER BY id", "[{text: a, cid: null}, {text: b, cid: null}, {text: c, cid: k}]"),
    "miniapp": ("src/store.yus", "INSERT INTO users (id, created, last_seen) VALUES (7000000000, 1, 1)", "SELECT id, points FROM users", "[{id: 7000000000, points: 0}]"),
    "tgbot": ("src/store.yus", "INSERT INTO users (id, created) VALUES (7000000000, 1); INSERT INTO seen_updates VALUES (5, 1)", "SELECT id, lang FROM users", "[{id: 7000000000, lang: en}]"),
}
PROGRAM = '''import "MODULE" as m
let file = cli.args()[0]
let old = database.open(file)
print(len(database.migrate(old, "SQL")) > 0)
for one in "THEN".split("; ") { database.execute(old, one) }
database.close(old)
fn start() {
    START
}
start()
let now = database.open(file)
let shape = "SELECT name, sql FROM sqlite_master ORDER BY name"
let first = database.query(now, shape)
start()
print(database.query(now, shape) == first)
print(database.query(now, "ASK"))
print(database.query(now, "PRAGMA foreign_key_check"), database.query(now, "PRAGMA integrity_check"))
'''


class OldDatabases(unittest.TestCase):
    def test_every_app_takes_its_old_database(self):
        self.assertEqual(sorted(CASES), sorted(p.name for p in OLD.iterdir()))
        with tempfile.TemporaryDirectory(prefix="yumiscript-old-") as held:
            for app, (module, then, ask, answer) in CASES.items():
                with self.subTest(app):
                    place = APPS / (app if app != "large" else "api") / module
                    start = "m.open(file)\n    m.close()" if module.endswith("store.yus") else "let db = database.open(file)\n    m.make(db)\n    database.close(db)"
                    text = PROGRAM
                    for a, b in (("MODULE", os.path.relpath(place.resolve(), held)), ("SQL", str(OLD / app)), ("THEN", then), ("START", start), ("ASK", ask)): text = text.replace('"' + a + '"' if a != "START" else a, json.dumps(b) if a != "START" else b)
                    source = Path(held) / (app + ".yus")
                    source.write_text(text, encoding="utf-8")
                    built = subprocess.run(A.compiler_command(source, source.with_suffix("")), capture_output=True, text=True)
                    self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
                    done = subprocess.run([str(source.with_suffix("")), str(Path(held) / (app + ".db"))], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "YUMI_HELPER_DIR": str(A.helper_dir())}, timeout=60)
                    self.assertEqual((done.stderr, done.stdout.splitlines()), ("", ["true", "true", answer, "[] [{integrity_check: ok}]"]))


if __name__ == "__main__":
    unittest.main()

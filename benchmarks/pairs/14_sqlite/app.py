# A phone book in contacts.db: add NAME PHONE (a known name gets the new number), find PART, list.
import sqlite3
import sys
from contextlib import closing

SAVE = "INSERT INTO contacts VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET phone = excluded.phone"
FIND = "SELECT name, phone FROM contacts WHERE name LIKE ? ORDER BY name"

with closing(sqlite3.connect("contacts.db")) as db, db:
    db.execute(
        "CREATE TABLE IF NOT EXISTS contacts (name TEXT PRIMARY KEY, phone TEXT NOT NULL)"
    )
    match sys.argv[1:]:
        case ["add", name, phone]:
            db.execute(SAVE, (name, phone))
        case ["find" | "list", *part]:
            for name, phone in db.execute(FIND, (f"%{''.join(part)}%",)):
                print(f"{name}: {phone}")

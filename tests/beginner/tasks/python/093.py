import sqlite3

db = sqlite3.connect("t93.db")
db.execute("CREATE TABLE counters (name TEXT PRIMARY KEY, value INTEGER)")
db.execute("INSERT INTO counters VALUES ('visits', 0)")
for _ in range(3):
    db.execute("UPDATE counters SET value = value + 1 WHERE name = 'visits'")
db.commit()
print(db.execute("SELECT value FROM counters WHERE name = 'visits'").fetchone()[0])

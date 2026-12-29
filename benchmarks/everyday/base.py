import sqlite3, sys
db = sqlite3.connect(sys.argv[2])
db.row_factory = sqlite3.Row
db.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT, age INTEGER)")
with db:
    for i in range(100000):
        db.execute("INSERT INTO people (name, age) VALUES (?, ?)", (f"name {i}", i % 90))
total = 0
for row in db.execute("SELECT * FROM people ORDER BY id").fetchall():
    total += row["age"]
for i in range(1, 20001):
    total += len(db.execute("SELECT name, age FROM people WHERE id = ?", (i,)).fetchall()[0]["name"])
print(total)

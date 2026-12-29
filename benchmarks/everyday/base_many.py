import sqlite3, sys
db = sqlite3.connect(sys.argv[2])
db.row_factory = sqlite3.Row
db.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT, age INTEGER)")
with db:
    print(db.executemany("INSERT INTO people (name, age) VALUES (:name, :age)", [{"name": f"name {i}", "age": i % 90} for i in range(100000)]).rowcount)
total = 0
for row in db.execute("SELECT * FROM people ORDER BY id").fetchall():
    total += row["age"] + len(row["name"])
print(total)

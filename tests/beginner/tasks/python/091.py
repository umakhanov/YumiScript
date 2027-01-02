import sqlite3

db = sqlite3.connect("t91.db")
db.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, words TEXT)")
db.executemany("INSERT INTO notes (words) VALUES (?)", [("tea",), ("milk",)])
db.commit()
for (words,) in db.execute("SELECT words FROM notes ORDER BY id"):
    print(words)

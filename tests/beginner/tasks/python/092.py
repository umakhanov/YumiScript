import sqlite3

goods = [("tea", 3), ("cake", 12), ("ring", 90)]
db = sqlite3.connect("t92.db")
db.execute("CREATE TABLE goods (name TEXT, price INTEGER)")
db.executemany("INSERT INTO goods VALUES (?, ?)", goods)
db.commit()
query = "SELECT name FROM goods WHERE price > 10 ORDER BY price DESC"
for (name,) in db.execute(query):
    print(name)

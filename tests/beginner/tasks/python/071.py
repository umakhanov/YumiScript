import csv

text = "name,price\ntea,3\nmilk,2"
rows = csv.DictReader(text.splitlines())
print(sum(int(row["price"]) for row in rows))

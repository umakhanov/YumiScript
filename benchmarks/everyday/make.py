"""The data of the everyday tasks: python3 make.py FOLDER.  Always the same bytes."""
import json, random, sys
from pathlib import Path

D = Path(sys.argv[1]); D.mkdir(parents=True, exist_ok=True)
r = random.Random(7)
shops = ["North", "South", "Harbour", "Station", 'Old "Market", 2']
goods = ["tea", "coffee", "bread", "milk", "honey", "cheese, soft", "apples"]
cell = lambda s: '"' + s.replace('"', '""') + '"' if '"' in s or "," in s else s
with open(D / "sales.csv", "w") as f:
    f.write("date,shop,product,quantity,price\n")
    for i in range(200000):
        f.write("2026-%02d-%02d,%s,%s,%d,%d.%d\n" % (i % 12 + 1, i % 28 + 1, cell(shops[i % 5]), cell(goods[i * 7 % 11 % 7]), 1 + i % 9, 1 + i % 20, 10 + i % 90))
words = "alpha beta gamma delta omega river stone cloud tea table window garden Привет мир \u20ac".split(" ")
with open(D / "people.json", "w") as f:
    json.dump([{"id": i, "name": r.choice(words) + str(i), "score": round(r.random() * 1000, 3), "active": i % 3 == 0, "tags": r.sample(words, 3), "address": {"city": r.choice(words), "zip": "%05d" % (i % 99999), "geo": [round(r.random() * 90, 6), round(r.random() * 180, 6)]}} for i in range(115000)], f, ensure_ascii=False)
with open(D / "server.log", "w") as f:
    for i in range(1000000):
        f.write('10.0.%d.%d - - [25/Dec/2026:%02d:%02d:%02d +0000] "%s /page/%d HTTP/1.1" %d %d\n' % (r.randrange(256), r.randrange(256), i // 41667, i // 700 % 60, i % 60, r.choice(["GET", "GET", "GET", "POST"]), r.randrange(500), r.choice([200, 200, 200, 200, 304, 404, 500]), r.randrange(50000)))
with open(D / "book.txt", "w") as f:
    size = 0
    while size < 50_000_000:
        line = " ".join(r.choice(words) for _ in range(12)) + ".\n"
        line *= 20
        f.write(line); size += len(line.encode())

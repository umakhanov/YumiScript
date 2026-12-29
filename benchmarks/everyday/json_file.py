import json, sys
with open(sys.argv[1] + "/people.json", encoding="utf-8") as f:
    people = json.load(f)
total = 0.0
for one in people:
    total += one["score"]
with open(sys.argv[2], "w", encoding="utf-8") as f:
    json.dump(people, f, ensure_ascii=False)
print(len(people), round(total, 3))

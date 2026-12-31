import json

data = json.loads('{"items": [{"n": 1}, {"n": 5}]}')
print(sum(item["n"] for item in data["items"]))

import json
from pathlib import Path

file = Path("t69.json")
file.write_text(json.dumps({"name": "Ann", "age": 30}))
person = json.loads(file.read_text())
print(person["age"])

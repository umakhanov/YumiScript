import json
from pathlib import Path
from time import perf_counter
start = perf_counter()
total = 0
for n in json.loads(Path("values.json").read_text()): total += n
print(total, perf_counter() - start)

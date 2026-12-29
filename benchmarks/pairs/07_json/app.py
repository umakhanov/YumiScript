# orders.json -> report.json: how much every customer has ordered, the best customer first.
import json
from collections import Counter
from pathlib import Path

totals = Counter()
for order in json.loads(Path("orders.json").read_text(encoding="utf-8")):
    for item in order["items"]:
        totals[order["customer"]] += item["price"] * item["count"]
report = [
    {"customer": customer, "total": total}
    for customer, total in sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
]
Path("report.json").write_text(json.dumps(report), encoding="utf-8")
print(f"{len(report)} customers")

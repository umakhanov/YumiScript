# sales.csv (date,category,amount) -> the total of every category with two decimals, on the screen and in totals.csv.
import csv
from collections import defaultdict
from decimal import Decimal

totals = defaultdict(Decimal)
with open("sales.csv", encoding="utf-8", newline="") as file:
    for row in csv.DictReader(file):
        totals[row["category"]] += Decimal(row["amount"])
with open("totals.csv", "w", encoding="utf-8", newline="") as file:
    writer = csv.writer(file)
    writer.writerow(["category", "total"])
    for category, total in sorted(totals.items()):
        print(f"{category}: {total:.2f}")
        writer.writerow([category, f"{total:.2f}"])

# sales.csv (month,amount) -> chart.svg: a bar for every month, with its name and its number.
import csv

import matplotlib.pyplot as plt

plt.rcParams["svg.fonttype"] = "none"  # texts stay texts
with open("sales.csv", encoding="utf-8", newline="") as file:
    rows = list(csv.DictReader(file))
figure, axes = plt.subplots()
bars = axes.bar([row["month"] for row in rows], [int(row["amount"]) for row in rows])
axes.bar_label(bars)
axes.set_title("Sales")
figure.savefig("chart.svg")

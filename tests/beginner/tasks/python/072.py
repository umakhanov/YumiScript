import csv

rows = [["tea", 3], ["milk", 2]]
with open("t72.csv", "w", newline="") as file:
    csv.writer(file).writerows(rows)
with open("t72.csv") as file:
    print(file.read(), end="")

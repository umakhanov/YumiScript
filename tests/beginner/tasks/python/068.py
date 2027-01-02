from pathlib import Path

try:
    print(Path("none.txt").read_text())
except FileNotFoundError:
    print("no such file")

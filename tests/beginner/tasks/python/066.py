from pathlib import Path

file = Path("t66.txt")
file.write_text("one\ntwo\n")
print(len(file.read_text().splitlines()))

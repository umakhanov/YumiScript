# Lines of the .txt files of a folder that match a regular expression: PATH:LINE: TEXT.  Exit code 1 when there is none.  Arguments: pattern, folder.
import re
import sys
from pathlib import Path

pattern = re.compile(sys.argv[1])
found = False
for file in sorted(Path(sys.argv[2]).rglob("*.txt")):
    for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
        if pattern.search(line):
            print(f"{file}:{number}: {line}")
            found = True
sys.exit(not found)

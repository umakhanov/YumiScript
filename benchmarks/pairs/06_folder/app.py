# How many files of each kind a folder holds and how large they are, the largest kind first.  Argument: the folder.
import sys
from collections import Counter
from pathlib import Path

count, size = Counter(), Counter()
for file in Path(sys.argv[1]).rglob("*"):
    if file.is_file():
        count[file.suffix] += 1
        size[file.suffix] += file.stat().st_size
for kind, total in sorted(size.items(), key=lambda pair: (-pair[1], pair[0])):
    print(kind or "(none)", count[kind], total)

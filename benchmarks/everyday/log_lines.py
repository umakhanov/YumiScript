import re, sys
from collections import Counter
pattern = re.compile(r'"(\w+) (\S+) [^"]*" (\d+) (\d+)')
counts, size = Counter(), 0
with open(sys.argv[1] + "/server.log", encoding="utf-8") as f:
    for line in f:
        found = pattern.search(line)
        if not found:
            continue
        counts[found[3]] += 1
        size += int(found[4])
print("{" + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) + "}", size)

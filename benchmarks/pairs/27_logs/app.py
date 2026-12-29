# access.log of a web server: requests, share of server errors, answers by status, the three busiest addresses, the slowest path on average.
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean

LINE = re.compile(
    r"(?P<address>\S+) - - \[.*?\] "
    r'"\S+ (?P<path>\S+) \S+" (?P<status>\d+) \d+ (?P<time>\S+)'
)

statuses, addresses, times = Counter(), Counter(), defaultdict(list)
for line in Path("access.log").read_text(encoding="utf-8").splitlines():
    if found := LINE.fullmatch(line):
        statuses[found["status"]] += 1
        addresses[found["address"]] += 1
        times[found["path"]].append(float(found["time"]))

requests = statuses.total()
errors = sum(count for status, count in statuses.items() if status >= "500")
print(f"requests: {requests}")
print(f"server errors: {100 * errors / requests:.1f}%")
for status, count in sorted(statuses.items()):
    print(f"{status}: {count}")
for address, count in sorted(addresses.items(), key=lambda pair: (-pair[1], pair[0]))[
    :3
]:
    print(address, count)
path = max(times, key=lambda path: fmean(times[path]))
print(f"slowest: {path} {round(fmean(times[path]), 3)} s")

# Two dates, for example 2026-12-23 2027-01-01: the days between them, the day of the week of each, the date 30 days after the first.
import sys
from datetime import date, timedelta

first, second = map(date.fromisoformat, sys.argv[1:3])
print(f"Days between: {(second - first).days}")
print(f"{first} is a {first:%A}")
print(f"{second} is a {second:%A}")
print(f"30 days later: {first + timedelta(days=30)}")

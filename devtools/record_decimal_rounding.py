#!/usr/bin/env python3
"""record_decimal_rounding.py: the oracle table of tests/test_decimal.py RoundingTests.test_matches_python_decimal_on_random_values_for_every_mode_and_place_count.
The same generator (random.Random(11), 600 values), the expected text is Python's decimal quantize for every mode; written to tests/manifests/snippets/decimal_rounding.json
and read by tests/g2_programs/test_net3_decimal_storage_ports.yus (no Python at test time)."""
import decimal, json, random
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
MODES = {"half_up": decimal.ROUND_HALF_UP, "half_even": decimal.ROUND_HALF_EVEN, "half_down": decimal.ROUND_HALF_DOWN,
         "up": decimal.ROUND_UP, "down": decimal.ROUND_DOWN, "ceiling": decimal.ROUND_CEILING, "floor": decimal.ROUND_FLOOR}
rng = random.Random(11)
rows = []
for _ in range(600):
    text = f"{'-' if rng.random() < .5 else ''}{rng.randint(0, 10 ** rng.randint(1, 12))}.{rng.randint(0, 10 ** 9):09d}"
    places = rng.randint(0, 8)
    want = {}
    for mode, flag in MODES.items():
        out = str(decimal.Decimal(text).quantize(decimal.Decimal(1).scaleb(-places), rounding=flag))
        if out.startswith("-") and not out.strip("-0."):
            out = out[1:]  # the language has no negative zero (the Python test compares the values, -0 == 0)
        want[mode] = out
    rows.append([text, places, want])
(ROOT / "tests/manifests/snippets/decimal_rounding.json").write_text(json.dumps(rows, ensure_ascii=True) + "\n")
print(len(rows), "values")

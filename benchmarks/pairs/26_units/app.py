# Converts units: VALUE FROM TO, for example  10 km mi.
import sys

# kind and size in the basic unit of the kind
UNITS = {
    "m": ("length", 1),
    "km": ("length", 1000),
    "cm": ("length", 0.01),
    "mi": ("length", 1609.344),
    "ft": ("length", 0.3048),
    "kg": ("mass", 1),
    "g": ("mass", 0.001),
    "lb": ("mass", 0.45359237),
    "l": ("volume", 1),
    "ml": ("volume", 0.001),
    "gal": ("volume", 3.785411784),
}


def convert(value, source, target):
    match source, target:
        case "c", "f":
            return value * 9 / 5 + 32
        case "f", "c":
            return (value - 32) * 5 / 9
    for unit in (source, target):
        if unit not in UNITS:
            sys.exit(f"error: unknown unit {unit}")
    if UNITS[source][0] != UNITS[target][0]:
        sys.exit(f"error: {source} and {target} do not fit together")
    return value * UNITS[source][1] / UNITS[target][1]


value, source, target = sys.argv[1:]
print(round(convert(float(value), source, target), 3), target)

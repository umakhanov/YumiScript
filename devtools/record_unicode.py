#!/usr/bin/env python3
"""Record the Unicode data that the table generators need from the host's CPython (devtools: needed only to TAKE the recording, never shipped).

usage: record_unicode.py [-o tests/manifests/unicode_cpython.json]

The tables of every YumiScript runtime (yumiscript_core/unicode_data.py, native_runtime/src/unicode_data.rs, selfhost/std/_unicode_tables.yus, selfhost/native/rt/unitab.yus)
are the Unicode data of CPython 3.13 (Unicode 15.1.0), so that Python, Rust and YumiScript classify characters alike.  This script writes what the Python str methods
say, once, as a snapshot; selfhost/build/gen_unicode.yus (a YumiScript program) turns the snapshot into the four files, byte for byte what scripts/gen_unicode.py,
selfhost/std/tools/gen_tables.py and selfhost/native/tools/gen_uni.py write.  Nothing else in the build reads the Python interpreter's Unicode data.
"""
import argparse
import json
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "selfhost" / "std" / "tools"))
import gen_unicode  # noqa: E402
import gen_tables  # noqa: E402


def flat(pairs):
    return [n for pair in pairs for n in pair]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", default=str(ROOT / "tests" / "manifests" / "unicode_cpython.json"))
    opts = ap.parse_args()
    upper, lower = [], []
    for cp in range(0x110000):
        if 0xD800 <= cp <= 0xDFFF:
            continue
        c = chr(cp)
        if c.upper() != c:
            upper.append([cp, [ord(x) for x in c.upper()]])
        if c.lower() != c:
            lower.append([cp, [ord(x) for x in c.lower()]])
    ignorable, cased = gen_tables.final_sigma_probes()
    data = {
        "note": "recorded by devtools/record_unicode.py from the host CPython; selfhost/build/gen_unicode.yus generates the Unicode table files from it",
        "python": sys.version.split()[0],
        "unicode": unicodedata.unidata_version,
        "ALPHA": flat(gen_unicode.CLASSES["ALPHA"]),
        "ALNUM": flat(gen_unicode.CLASSES["ALNUM"]),
        "DIGIT": flat(gen_unicode.CLASSES["DIGIT"]),
        "SPACE": flat(gen_unicode.CLASSES["SPACE"]),
        "IGNORABLE": flat(gen_tables.to_ranges(ignorable)),
        "CASED": flat(gen_tables.to_ranges(cased)),
        "UNPRINTABLE": flat(gen_tables.ranges(lambda c: not c.isprintable())),
        "ID_START": flat(gen_tables.ranges(lambda c: c.isidentifier())),
        "ID_CONTINUE": flat(gen_tables.ranges(lambda c: ("a" + c).isidentifier())),
        "UPPER": upper,
        "LOWER": lower,
    }
    Path(opts.o).write_text(json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
    print(opts.o, Path(opts.o).stat().st_size, "bytes; Unicode", data["unicode"], "CPython", data["python"])


if __name__ == "__main__":
    main()

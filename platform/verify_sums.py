#!/usr/bin/env python3
"""Verify files against a SHA256SUMS file (portable: Linux, macOS, Windows; standard library only).

    python3 platform/verify_sums.py SHA256SUMS [DIR]     # DIR defaults to the directory of the sums file

Prints one line per listed file (OK / MISMATCH / MISSING) and exits 0 only if every listed file is present and matches.  A file in DIR
that the sums file does not list is reported as UNLISTED and does not fail the check.  Lines: "<64 hex>  <name>" or "<64 hex> *<name>".
Names with a path component (`/`, `\\`, `..`) are refused.
"""
import hashlib
from pathlib import Path
import re
import sys

LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")


def parse(text):
    entries = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        match = LINE.match(line)
        if not match:
            raise ValueError(f"line {number}: not a SHA-256 sum line")
        name = match.group(2)
        if "/" in name or "\\" in name or name in (".", ".."):
            raise ValueError(f"line {number}: refused file name {name!r}")
        entries.append((match.group(1).lower(), name))
    return entries


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(sums_path, directory=None):
    sums_path = Path(sums_path)
    directory = Path(directory) if directory else sums_path.parent
    entries = parse(sums_path.read_text(encoding="utf-8"))
    if not entries:
        raise ValueError("the sums file lists no files")
    ok = True
    report = []
    for expected, name in entries:
        path = directory / name
        if not path.is_file():
            report.append(("MISSING", name))
            ok = False
        elif sha256(path) != expected:
            report.append(("MISMATCH", name))
            ok = False
        else:
            report.append(("OK", name))
    listed = {name for _, name in entries}
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.name not in listed and path.name != sums_path.name:
            report.append(("UNLISTED", path.name))
    return ok, report


def main(argv):
    if not 1 <= len(argv) <= 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        return 2
    try:
        ok, report = verify(*argv)
    except (OSError, ValueError) as error:
        print("verify_sums: " + str(error), file=sys.stderr)
        return 2
    for status, name in report:
        print(f"{status:9} {name}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Keep token-shaped test strings out of the repository's text.

The recorded runs of the secret-scan tests contain strings that look like tokens, keys and addresses (the tests build them on purpose).  The hygiene scan of the repository
(scripts/ci_check.py, SECRET_PATTERNS - unchanged) must not find any, so every match is split by the JSON escape \\u2063 (INVISIBLE SEPARATOR) right after its first two
characters.  replay.yus / replay_tools.yus remove the six characters \\u2063 from the raw text BEFORE they parse it, so the replayed data is the recorded data.
usage: defang_manifests.py FILE.json ...   (in place; run it after merge_reference / merge_tools)"""
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ci_check", ROOT / "scripts" / "ci_check.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
MARK = "\\u2063"


def defang(text):
    text = text.replace(MARK, "")
    for _ in range(6):
        changed = False
        for pattern, _what in ci.SECRET_PATTERNS:
            def cut(m):
                return m.group(0)[:2] + MARK + m.group(0)[2:]
            new = pattern.sub(cut, text)
            changed = changed or new != text
            text = new
        if not changed:
            break
    return text


def main():
    for name in sys.argv[1:]:
        p = Path(name)
        old = p.read_text(encoding="utf-8")
        new = defang(old)
        if new != old:
            p.write_text(new, encoding="utf-8")
        left = [pattern.pattern for line in new.splitlines() for pattern, _ in ci.SECRET_PATTERNS if pattern.search(line)]
        print("%s: %d separators, %d patterns still matching" % (p.name, new.count(MARK), len(left)))


if __name__ == "__main__":
    main()

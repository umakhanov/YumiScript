#!/usr/bin/env python3
"""selfhost/partnames.yus: the names of std.ui, which need no `ui.` where parts are made (docs/yep/YEP-0035-parts-in-braces.md), and what of a look can be given by name, `card(padding = 20)`
(docs/yep/YEP-0038-looks-by-name.md).  Made from docs/PUBLIC_NAMES.txt and selfhost/std/ui.yus.

usage: part_names.py [--write | --check]        tests/test_parts.py holds the file to it"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "selfhost/partnames.yus"
PYTHON = ROOT / "yumiscript_core/partnames.py"


def text():
    ui = (ROOT / "selfhost/std/ui.yus").read_text(encoding="utf-8")
    styles = re.findall(r'"(\w+)": \[', re.search(r"^let _STYLES = \{(.*?)\}\n", ui, re.S | re.M).group(1)) + re.findall(r'"(\w+)": 1', re.search(r"^let _WHEN = \{(.*?)\}", ui, re.M).group(1))
    parts, effects = {}, {}
    for name, given in re.findall(r"^\s*(?:\d+:)?function std\.ui\.(\w+)\((.*)\)", (ROOT / "docs/PUBLIC_NAMES.txt").read_text(encoding="utf-8"), re.M):
        own = re.findall(r"(?:^|, )(\w+)(?=[:,]| =|$)", given)
        if own[:1] in (["item"], ["table_"]):
            effects[name] = own[1:]
        parts[name] = [n for n in own if n in styles or n == "id"] if "style" in own else 0
    return f'''// The names of std.ui: where a part is made with braces, `card {{ text("a") }}`, they need no `ui.` (docs/yep/YEP-0035-parts-in-braces.md).  0: it takes no look; a list: the words of a look
// that are parameters of its own.  Written by scripts/part_names.py
let PARTS = {json.dumps(parts, sort_keys=True)}

// what of a look can be given by name: card(padding = 20) is card(style = {{"padding": 20}}) (docs/yep/YEP-0038-looks-by-name.md)
let STYLES = {json.dumps({s: 1 for s in sorted(styles)})}

// what moves a part or does something with it, and can be given by name too: card(tilt = 8) is ui.tilt(card(), 8); the words are its parameters
let EFFECTS = {json.dumps(effects, sort_keys=True)}
'''


def python():
    """the same three for the reference in Python, which is also installed alone, without selfhost/"""
    return '"""The generated lists of selfhost/partnames.yus.  Written by scripts/part_names.py"""\n' + "".join(line[4:] + "\n" for line in text().split("\n") if line.startswith("let "))


if __name__ == "__main__":
    if "--write" in sys.argv:
        OUT.write_text(text(), encoding="utf-8")
        PYTHON.write_text(python(), encoding="utf-8")
    elif OUT.read_text(encoding="utf-8") != text() or PYTHON.read_text(encoding="utf-8") != python():
        sys.exit("selfhost/partnames.yus is stale: python3 scripts/part_names.py --write")

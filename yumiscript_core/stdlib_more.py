"""The reference of the standard functions that native programs get from selfhost/std/_more_NAME.yus: files.walk, csv.records, json.encode(value, indent), cli.options."""
import json
import math
import os
import random
import re
import shutil
import sys
from pathlib import Path

from . import fsprobe, stdlib_data as data


def walk(folder, ending=""):
    if not isinstance(folder, str) or not isinstance(ending, str):
        raise ValueError("expected text")
    start = folder.rstrip("/") or folder[:1]
    out, waiting = [], [start]
    while waiting:
        here = waiting.pop()
        for entry in os.scandir(here):
            path = ("" if here == "/" else here) + "/" + entry.name
            if entry.is_dir(follow_symlinks=False):
                waiting.append(path)
            elif entry.name.endswith(ending) and fsprobe.is_file(path):
                out.append(path)
    return sorted(out)


def remove(path):
    """one file or link; false when there is none (rt_files_remove)"""
    try:
        os.unlink(Path(path))
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def remove_tree(path):
    """a folder and everything in it (selfhost/std/_more_files.yus)"""
    if not isinstance(path, str):
        raise ValueError("expected the name of a folder")
    start = path.rstrip("/") or path[:1]
    if not start.strip():
        raise ValueError("the name of the folder is empty")
    if os.path.islink(start):
        return os.unlink(start)
    if not os.path.isdir(start):
        os.lstat(start)
        raise ValueError("%s is no folder; files.remove removes a file" % start)
    whole = os.path.realpath(start)
    if whole == os.path.dirname(whole):
        raise ValueError("%s is the whole disk" % start)
    whole = whole.lower()                        # on a Mac and on Windows WORK and work are one folder
    for what, held in [("the folder where the program works", os.getcwd())] + [("the home folder", os.environ[n]) for n in ("HOME", "USERPROFILE") if os.environ.get(n)]:
        held = os.path.realpath(held).lower()
        if held == whole or held.startswith(whole.rstrip(os.sep) + os.sep):
            raise ValueError("%s %s %s" % (start, "is" if held == whole else "holds", what))
    shutil.rmtree(start)


def _whole(where, *numbers):
    for x in numbers:
        if type(x) is not int:
            raise ValueError("expected a whole number, not %s" % ("NoneType" if x is None else data.type_word(x) if hasattr(data, "type_word") else type(x).__name__))


def _bits(where, work):
    def run(*numbers):
        _whole(where, *numbers)
        if where.startswith("shift") and numbers[1] < 0:
            raise ValueError("the number of places cannot be negative")
        if where == "shift_left" and numbers[0] and numbers[1] > 1000000:
            raise ValueError("more than 1000000 places")
        return work(*numbers)
    return run


BITS = {"bit_and": _bits("bit_and", lambda a, b: a & b), "bit_or": _bits("bit_or", lambda a, b: a | b), "bit_xor": _bits("bit_xor", lambda a, b: a ^ b), "bit_not": _bits("bit_not", lambda a: ~a),
        "shift_left": _bits("shift_left", lambda a, n: a << n if a else 0), "shift_right": _bits("shift_right", lambda a, n: a >> n)}


def csv_records(text):
    rows = [(n, row) for n, row in enumerate(data.csv_parse(text.removeprefix("\ufeff"))) if row]
    if not rows:
        return []
    names = rows[0][1]
    for name in names:
        if names.count(name) > 1:
            raise ValueError('the first row has the name "%s" twice' % name)
    for n, row in rows[1:]:
        if len(row) != len(names):
            raise ValueError("row %d has %d fields, the first row has %d" % (n + 1, len(row), len(names)))
    return [dict(zip(names, row)) for _, row in rows[1:]]


def json_encode(value, indent=None):
    if indent is None:
        return data.json_encode(value)
    if type(indent) is not int or not 1 <= indent <= 8:
        raise ValueError("the second argument is the number of spaces of a level, 1 to 8")
    value = data.plain(value)
    data.validate_json(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=indent, default=str)


def lines(path):
    """the lines of a file, one after the other, as read_text(path).lines() gives them (selfhost/std/_more_files.yus)"""
    stream = open(path, "rb")

    def walk():
        with stream:
            for line in stream:
                line = line[:-2] if line.endswith(b"\r\n") else line[:-1] if line.endswith(b"\n") else line
                try:
                    yield line.decode("utf-8")
                except UnicodeDecodeError:
                    raise ValueError(f"std.files.lines: {path}: this is no text in UTF-8") from None
    return walk()


def _with_the_file(path, work):
    try:
        return work()
    except (OSError, ValueError, TypeError) as problem:
        said = str(problem)
        raise ValueError(said if str(path) in said else "%s: %s" % (path, said)) from None


def json_load(path, shape=None, extra=False, limit=None):
    from . import stdlib_io
    text = _with_the_file(path, lambda: stdlib_io.read_text(path, limit))
    return _with_the_file(path, lambda: data.json_parse(text, shape, extra))


json_load.yumiscript_names = True


def json_save(path, value):
    from . import stdlib_io
    text = _with_the_file(path, lambda: data.json_encode(value))
    _with_the_file(path, lambda: stdlib_io.write_text(path, text))


def shuffle(items):
    if not isinstance(items, list):
        raise ValueError("expected a list")
    return random.SystemRandom().sample(items, len(items))


def sample(items, count):
    if not isinstance(items, list):
        raise ValueError("expected a list")
    if type(count) is not int or not 0 <= count <= len(items):
        raise ValueError("the number of items must be from 0 to %d, the length of the list" % len(items))
    return random.SystemRandom().sample(items, count)


def _kind(value):
    if value is None or isinstance(value, str):
        return "TEXT"
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return "N"
    if isinstance(value, float):
        return "NUMBER"
    if isinstance(value, list):
        return "TEXT..."
    raise ValueError("the default of an option must be a number, a text, true or false, a list or null")


def _shown(value):
    from .runtime import display
    return display(value)


def options(program, defaults, usage=""):
    words = [w for w in usage.split(" ") if w]
    name_of = os.path.basename(program["name"])
    flag_of = {"--" + name.replace("_", "-"): name for name in defaults}
    out = dict(defaults)
    line, rows = "usage: " + name_of, []
    for flag, name in flag_of.items():
        value, kind = defaults[name], _kind(defaults[name])
        form = flag + (" " + kind if kind else "")
        line += " [" + form + "]"
        said = "" if value is None or value is False or value == [] or value == "" else "on; " + flag + "=false turns it off" if value is True else "default " + _shown(value)
        rows.append(("  " + form + " " * max(2, 24 - len(form)) + said).rstrip())
    line = " ".join([line, *words])
    full = "\n".join([line, "", *rows, "  --help", ""])

    def wrong(text):
        sys.stdout.flush()
        print(name_of + ": " + text + "\n" + line, file=sys.stderr, flush=True)
        raise SystemExit(2)

    bare, least, many = [], 0, -1
    for i, word in enumerate(words):
        m = re.fullmatch(r"(\[?)(\w+?)(\.\.\.)?(\]?)", word)
        if not m or not m[2].isidentifier() or bool(m[1]) != bool(m[4]):
            raise ValueError('"%s" is no name for a word: FILE, [FILE], FILES... or [FILES...]' % word)
        bare.append(m[2].lower())
        if bare[-1] in out:
            raise ValueError('"%s" is there twice' % bare[-1])
        out[bare[-1]] = None
        if m[3]:
            many = i
        if not m[1]:
            if least != i:
                raise ValueError("a word that must be there cannot follow one that may be missing")
            least = i + 1
        if 0 <= many < i:
            raise ValueError("nothing can follow a word with ...")
    given, fresh, only_words, args = [], set(), False, list(program["args"])
    while args:
        arg = args.pop(0)
        if only_words or not re.match(r"-[^0-9.]", arg, re.S):
            given.append(arg)
        elif arg == "--":
            only_words = True
        elif arg in ("--help", "-h"):
            sys.stdout.write(full)
            sys.stdout.flush()
            raise SystemExit(0)
        else:
            flag, has, value = arg.partition("=")
            if flag not in flag_of:
                wrong("there is no option " + flag)
            name = flag_of[flag]
            kind = _kind(defaults[name])
            if not kind:
                if has and value not in ("true", "false"):
                    wrong('%s takes true or false, not "%s"' % (flag, value))
                out[name] = value != "false"
                continue
            if not has:
                if not args:
                    wrong(flag + " needs a value")
                value = args.pop(0)
            if kind == "N":
                if not re.fullmatch(r"[+-]?[0-9]{1,4000}", value):
                    wrong('%s takes a whole number, not "%s"' % (flag, value))
                out[name] = int(value)
            elif kind == "NUMBER":
                if not re.fullmatch(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?", value) or not math.isfinite(float(value)):
                    wrong('%s takes a number, not "%s"' % (flag, value))
                out[name] = float(value)
            elif kind == "TEXT...":
                out[name] = (out[name] if name in fresh else []) + [value]
                fresh.add(name)
            else:
                out[name] = value
    if len(given) < least:
        wrong(words[len(given)] + " is missing")
    if len(given) > len(words) and many < 0:
        wrong('"%s" is one word too many' % given[len(words)])
    for k, name in enumerate(bare):
        if k == many:
            out[name] = given[k:]
        elif k < len(given):
            out[name] = given[k]
    return out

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


# ---- the functions of numbers in selfhost/std/_more_math.yus, step for step the same: an answer has to be the same to the last bit
def _number(x):
    if type(x) not in (int, float):
        raise ValueError("expected a number, not %s" % type(x).__name__)
    try:
        return x * 1.0
    except OverflowError:
        raise ValueError("int too large to convert to float") from None


def _atan_of(x):
    a = abs(x)
    if a != a:
        return x
    if a >= 73786976294838206464.0:
        return 1.5707963267948966 if x > 0 else -1.5707963267948966
    if a < 0.00000001:
        return x
    t, high, low = a, 0.0, 0.0
    if a >= 0.4375:
        if a < 0.6875:
            t, high, low = (2.0 * a - 1.0) / (2.0 + a), 0.4636476090008061, 2.2698777452961687e-17
        elif a < 1.1875:
            t, high, low = (a - 1.0) / (a + 1.0), 0.7853981633974483, 3.061616997868383e-17
        elif a < 2.4375:
            t, high, low = (a - 1.5) / (1.0 + 1.5 * a), 0.982793723247329, 1.3903311031230998e-17
        else:
            t, high, low = -1.0 / a, 1.5707963267948966, 6.123233995736766e-17
    z = t * t
    w = z * z
    s1 = z * (0.3333333333333293 + w * (0.14285714272503466 + w * (0.09090887133436507 + w * (0.06661073137387531 + w * (0.049768779946159324 + w * 0.016285820115365782)))))
    s2 = w * (-0.19999999999876483 + w * (-0.11111110405462356 + w * (-0.0769187620504483 + w * (-0.058335701337905735 + w * -0.036531572744216916))))
    r = t - t * (s1 + s2) if a < 0.4375 else high - ((t * (s1 + s2) - low) - t)
    return -r if x < 0 else r


def _atan2_of(y, x):
    if x != x or y != y:
        return x + y
    under, below = math.copysign(1, x) < 0, math.copysign(1, y) < 0
    if y == 0:
        r = math.pi if under else 0.0
    elif x == 0:
        r = 1.5707963267948966
    elif math.isinf(x) and math.isinf(y):
        r = 2.356194490192345 if under else 0.7853981633974483
    elif math.isinf(x):
        r = math.pi if under else 0.0
    elif math.isinf(y):
        r = 1.5707963267948966
    else:
        r = _atan_of(abs(y / x))
        if under:
            r = math.pi - (r - 1.2246467991473532e-16)
    return -r if below else r


def _unit(x):
    from .runtime import display
    v = _number(x)
    if v < -1 or v > 1:
        raise ValueError("a number from -1 to 1 is needed, not " + display(x))
    return v


def _asin(x):
    v = _unit(x)
    return v if v == 0 else _atan2_of(v, math.sqrt((1.0 - v) * (1.0 + v)))


def _acos(x):
    v = _unit(x)
    return 2.0 * _atan2_of(math.sqrt(1.0 - v), math.sqrt(1.0 + v))


def _tan(x):
    v = _number(x)
    return math.sin(v) / math.cos(v)


def _two_to(k):
    return 2 ** k * 1.0 if k >= 0 else 1.0 / (2 ** -k * 1.0)


def _exp(x):
    v = _number(x)
    if v != v:
        return v
    if v == 1:
        return math.e
    if v > 709.782712893384:
        if math.isinf(v):
            return v
        raise ValueError("the result is too large")
    if v < -745.1332191019411:
        return 0.0
    k, high, low = 0, v, 0.0
    if abs(v) > 0.34657359027997264:
        k = int(1.4426950408889634 * v + (-0.5 if v < 0 else 0.5))
        high = v - k * 0.6931471803691238
        low = k * 1.9082149292705877e-10
    r = high - low
    t = r * r
    c = r - t * (0.16666666666666602 + t * (-0.0027777777777015593 + t * (0.00006613756321437934 + t * (-0.0000016533902205465252 + t * 0.00000004138136797057238))))
    y = 1.0 - ((low - (r * c) / (2.0 - c)) - high)
    if k == 0:
        return y
    if k > 1023:
        return y * 2.0 * _two_to(k - 1)
    if k < -1021:
        return y * _two_to(k + 1000) * _two_to(-1000)
    return y * _two_to(k)


def _log_to(base):
    def run(x):
        from .runtime import display
        if type(x) not in (int, float):
            raise ValueError("expected a number, not %s" % type(x).__name__)
        if x <= 0:
            raise ValueError("a number above 0 is needed, not " + display(x))
        r = math.log(x) / (0.6931471805599453 if base == 2 else 2.302585092994046)
        if r != r or abs(r) > 1000000000.0:
            return r
        whole = round(r)
        if abs(r - whole) <= abs(whole) * 4.5e-16:
            return whole * 1.0
        return r
    return run


def _hypot(a, b):
    x, y = abs(_number(a)), abs(_number(b))
    most = max(x, y)
    if 1e-140 < most < 1e150:
        return math.sqrt(x * x + y * y)
    if math.isinf(x) or math.isinf(y) or most == 0 or most != most:
        return x + y
    p, q = x / most, y / most
    return most * math.sqrt(p * p + q * q)


NUMBERS = {"tan": _tan, "asin": _asin, "acos": _acos, "atan": lambda x: _atan_of(_number(x)), "atan2": lambda y, x: _atan2_of(_number(y), _number(x)), "degrees": lambda x: _number(x) * 57.29577951308232,
           "radians": lambda x: _number(x) * 0.017453292519943295, "exp": _exp, "log2": _log_to(2), "log10": _log_to(10), "hypot": _hypot}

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

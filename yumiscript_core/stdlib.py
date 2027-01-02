"""Public YumiScript standard-library bindings; import by an explicit allowlist."""
import calendar
import configparser
import csv
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, available_timezones
from functools import wraps
import hashlib
import hmac
from http.client import HTTPException
import ipaddress
import math
import os
from pathlib import Path
import platform
import random
import re
import secrets
import sqlite3
import statistics
import subprocess
import sys
import time
from urllib.parse import quote, unquote, urljoin
from xml.etree import ElementTree
import zlib

from .contracts import set_method
from . import buffers
from . import concurrency
from . import db as db_api
from . import stdlib_data as data
from . import stdlib_decimal
from . import stdlib_io as host
from . import stdlib_more as more
from . import unicode_data
from . import fsprobe


def _range(value, minimum, maximum):
    return minimum <= value <= maximum


def _require(condition, message="assertion failed"):
    if not condition:
        raise ValueError(message)


def _equal(left, right):
    if left == right:
        return
    from .runtime import display
    got, wanted = (f'"{v}"' if type(v) is str else display(v) for v in (left, right))
    got, wanted = (t[:300] + "..." if len(t) > 300 else t for t in (got, wanted))
    if got == wanted:
        raise ValueError(f"values are not equal, but they look the same: {got} (a number and a text inside a list, or two objects)")
    if len(got) + len(wanted) < 80:
        raise ValueError(f"values are not equal: got {got}, expected {wanted}")
    raise ValueError(f"values are not equal:\n  got      {got}\n  expected {wanted}")


def _fail(message):
    raise ValueError(str(message))


def _get(mapping, key, default=None):
    if not isinstance(mapping, dict):
        raise TypeError("expected map")
    return mapping.get(key, default)


def _items(mapping):
    if not isinstance(mapping, dict):
        raise TypeError("expected map")
    return [[key, value] for key, value in mapping.items()]


def _sorted(iterable, key=None, reverse=False):
    return sorted(iterable, key=key, reverse=bool(reverse))


_sorted.yumiscript_names = True          # sorted(xs, reverse = true), as in selfhost/std/collections.yus


def _unique(values):
    return list(dict.fromkeys(values))


def _utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


def _timestamp(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("ISO timestamp requires a timezone")
    return value.timestamp()


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
FORMAT = re.compile(r"\[([^\]]*)\]|YYYY|MMMM|dddd|MMM|ddd|YY|MM|DD|HH|mm|ss|[MDH]")


def _moment(value):
    """a day "2026-12-23" or a moment with its time zone -> datetime in its own zone"""
    if not isinstance(value, str):
        raise TypeError('expected a day such as "2026-12-23"')
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", value[:10], re.A):
        raise ValueError("no such day: " + value)
    try:
        day = datetime.strptime(value[:10], "%Y-%m-%d")
    except ValueError:
        raise ValueError("no such day: " + value) from None
    if len(value) == 10:
        return day
    try:
        _timestamp(value)
    except ValueError:
        raise ValueError("expected a day or a moment with its time zone, got " + value) from None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _day(value):
    if not isinstance(value, str) or len(value) != 10:
        raise TypeError('expected a day such as "2026-12-23"')
    return _moment(value)


def _place(zone):
    if zone is None:
        return None
    if not isinstance(zone, str):
        raise TypeError('expected the name of a time zone such as "Europe/Moscow"')
    try:
        return ZoneInfo({"Z": "UTC"}.get(zone, zone))
    except (OSError, ValueError, KeyError):
        low = zone.lower().replace(" ", "_")
        near = sorted(n for n in available_timezones() if n.lower() == low or n.lower().endswith("/" + low))
        near = [n for n in near if not n.startswith(("US/", "Etc/", "posix/", "right/"))]
        raise ValueError(f"there is no time zone {zone!r}" + (f'; did you mean "{near[0]}"?' if near else "")) from None


def _clock(text, zone=None):
    place = _place(zone)
    form = 'expected a day and a time such as "2027-01-05 09:00"'
    if not isinstance(text, str) or len(text) not in (10, 16, 19):
        raise ValueError(f"{form}, got {text!r}")
    day = _moment(text[:10])
    if len(text) > 10:
        m = re.fullmatch(r"[ T](\d\d):(\d\d)(?::(\d\d))?", text[10:], re.A)
        if not m:
            raise ValueError(f"{form}, got {text!r}")
        hour, minute, second = (int(x or 0) for x in m.groups())
        if hour > 23 or minute > 59 or second > 59:
            raise ValueError("no such time: " + text[11:])
        day = day.replace(hour=hour, minute=minute, second=second)
    return _local(day.replace(tzinfo=place).timestamp() if place else day.timestamp(), zone)


def _local(value, zone=None):
    place = _place(zone)
    if isinstance(value, str):
        value = _timestamp(value)
    elif type(value) not in (int, float):
        raise TypeError("expected seconds or a moment with its time zone")
    try:
        return datetime.fromtimestamp(math.floor(value), timezone.utc).astimezone(place).isoformat()
    except (OverflowError, ValueError):
        raise ValueError("the year is out of range 1..9999") from None


def _date(value):
    return _local(value)[:10] if type(value) in (int, float) else _moment(value).date().isoformat()


def _add(day, days=0, months=0, years=0):
    if any(type(n) is not int for n in (days, months, years)):
        raise TypeError("days, months and years are whole numbers")
    start = _day(day)
    year, month = divmod(start.year * 12 + start.month - 1 + years * 12 + months, 12)
    if not 1 <= year <= 9999:
        raise ValueError("the year is out of range 1..9999")
    try:
        first = start.replace(year=year, month=month + 1, day=min(start.day, calendar.monthrange(year, month + 1)[1]))
        return (first + timedelta(days=days)).date().isoformat()
    except OverflowError:
        raise ValueError("the year is out of range 1..9999") from None


def _parts(value):
    m = _moment(value)
    return {"year": m.year, "month": m.month, "day": m.day, "hour": m.hour, "minute": m.minute, "second": m.second, "weekday": m.isoweekday()}


def _format_date(value, pattern):
    if not isinstance(pattern, str):
        raise TypeError('the pattern is text such as "DD.MM.YYYY"')
    m = _moment(value)
    month, day = MONTHS[m.month - 1], WEEKDAYS[m.weekday()]
    words = {"YYYY": f"{m.year:04}", "YY": f"{m.year % 100:02}", "MMMM": month, "MMM": month[:3], "MM": f"{m.month:02}", "M": str(m.month), "DD": f"{m.day:02}", "D": str(m.day),
             "dddd": day, "ddd": day[:3], "HH": f"{m.hour:02}", "H": str(m.hour), "mm": f"{m.minute:02}", "ss": f"{m.second:02}"}
    if "[" in FORMAT.sub("", pattern):
        raise ValueError("a [ without its ]")
    return FORMAT.sub(lambda found: words.get(found[0], found[1]), pattern)


def _matches(pattern, text):
    return re.fullmatch(pattern, text) is not None


def _groups(pattern, text):
    compiled = re.compile(pattern)
    if not compiled.groups:
        raise ValueError("the pattern has no group ( )")
    return [found.groupdict() if compiled.groupindex else list(found.groups()) for found in compiled.finditer(text)]


def _join_address(address, link):
    if not isinstance(address, str) or not isinstance(link, str):
        raise TypeError("expected two texts")
    return urljoin(address, link)


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _bytes_of(value):
    """text -> its UTF-8 bytes; a list of bytes -> those bytes (std.crypto accepts both)"""
    return data.octets(value) if isinstance(value, list) else value.encode("utf-8")


def _hmac(key, text):
    return hmac.digest(_bytes_of(key), _bytes_of(text), "sha256").hex()


def _digest_of_text(algorithm):
    return lambda text: hashlib.new(algorithm, text.encode("utf-8")).hexdigest()


def _digest_of_bytes(algorithm):
    return lambda values: hashlib.new(algorithm, data.octets(values)).hexdigest()


def _executable():
    return os.path.realpath(sys.executable)


def _token(size=32):
    if type(size) is not int or not 1 <= size <= 4096:
        raise ValueError("token length must be in 1..4096")
    return secrets.token_hex(size)


def _log(level, text, fields=None):
    """std.logging.write(level, text, fields = null): one JSON line on standard error; `fields` (a map with text keys) adds its entries after "level" and "message" (G2 round 7)"""
    if level not in ("debug", "info", "warning", "error"):
        raise ValueError("unknown log level")
    line = {"level": level, "message": str(text)}
    if fields is not None:
        if not isinstance(fields, dict):
            raise ValueError("fields must be a map")
        for key in fields:
            if not isinstance(key, str):
                raise ValueError("field names must be text")
            if key in line:
                raise ValueError("field name '" + key + "' is reserved")
        line.update(fields)
    print(data.json_encode(line), file=sys.stderr)


def _identifier(text):
    return isinstance(text, str) and text.isidentifier()


def _error_record(code, message):
    if not isinstance(code, str) or not isinstance(message, str):
        raise ValueError("expected text error code and message")
    return {"code": code, "message": message}


def _cli_parse(arguments):
    """Parse --name=value, --flag, -- and positional arguments."""
    flags, positions = {}, []
    positional_only = False
    for argument in arguments:
        if not isinstance(argument, str):
            raise ValueError("command-line arguments must be text")
        if positional_only:
            positions.append(argument)
        elif argument == "--":
            positional_only = True
        elif argument.startswith("--"):
            name, sep, value = argument[2:].partition("=")
            if not name or name in flags:
                raise ValueError("empty or duplicate option name")
            flags[name] = value if sep else True
        else:
            positions.append(argument)
    return {"options": flags, "arguments": positions}


PROGRAM = {"name": "", "args": []}


def set_program(name, args):
    """Record the running program's name and its command-line arguments (what `std.cli.args()` returns)."""
    PROGRAM["name"] = str(name)
    PROGRAM["args"] = [str(a) for a in args]


def _cli_args():
    return list(PROGRAM["args"])


def _in_table(table, code):
    low, high = 0, len(table)
    while low < high:
        mid = (low + high) // 2
        if table[mid][1] < code:
            low = mid + 1
        else:
            high = mid
    return low < len(table) and table[low][0] <= code


def _chars_in(table, text):
    if not isinstance(text, str):
        raise ValueError("expected text")
    return bool(text) and all(_in_table(table, ord(c)) for c in text)


def _is_identifier_text(text):
    if not isinstance(text, str):
        raise ValueError("expected text")
    if not text:
        return False
    first = text[0]
    if not (first == "_" or (_in_table(unicode_data.ALNUM, ord(first)) and not _in_table(unicode_data.DIGIT, ord(first)))):
        return False
    return all(c == "_" or _in_table(unicode_data.ALNUM, ord(c)) for c in text[1:])


def _exit(code=0):
    if isinstance(code, str):       # system.exit("no such file"): the reason on standard error, code 1
        sys.stdout.flush()
        print(code, file=sys.stderr, flush=True)
        raise SystemExit(1)
    if type(code) is not int or not 0 <= code <= 255:
        raise ValueError("exit code must be an integer in 0..255")
    sys.stdout.flush()
    sys.stderr.flush()
    raise SystemExit(code)


def _chars(text):
    if not isinstance(text, str):
        raise ValueError("expected text")
    return list(text)


def _slice(text, start, stop):
    if not isinstance(text, str):
        raise ValueError("expected text")
    if type(start) is not int or type(stop) is not int:
        raise ValueError("expected integer positions")
    if not 0 <= start <= stop <= len(text):
        raise ValueError("slice out of range")
    return text[start:stop]


def _valid_code(code):
    if type(code) is not int:
        raise ValueError("expected an integer")
    return 0 <= code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF


def _int_to_bytes(value, size, order="little", signed=False):
    if type(size) is not int or not 1 <= size <= 8:
        raise ValueError("size must be an integer in 1..8")
    if order not in ("little", "big"):
        raise ValueError('byte order must be "little" or "big"')
    if type(signed) is not bool:
        raise ValueError("signed must be true or false")
    return buffers.int_to_bytes("", value, size, order, signed)


def _bytes_to_int(items, order="little", signed=False):
    if type(signed) is not bool:
        raise ValueError("signed must be true or false")
    return buffers.bytes_to_int("", items, order, signed)


SYSTEM_RANDOM = random.SystemRandom()


def _domain_checked(function):
    # Python 3.14 reworded the domain errors ("expected a nonnegative input, got ..."); keep the old text on every Python.
    def call(*args):
        try:
            return function(*args)
        except ValueError as error:
            if str(error).startswith("expected "):
                raise ValueError("math domain error") from None
            raise
        except ZeroDivisionError:
            raise ZeroDivisionError("float division by zero") from None
    call.__name__ = function.__name__
    return call


IO_READ_LIMIT = 64 * 1024 * 1024


def _stdin_stream():
    """standard input as bytes: read_line and read_exact share one buffer, so header lines and a body of exact length can be mixed"""
    return getattr(sys.stdin, "buffer", None)


def _io_read_line():
    stream = _stdin_stream()
    if stream is None:
        return input()
    line = stream.readline()
    if not line:
        raise EOFError("EOF when reading a line")
    if line.endswith(b"\n"):
        line = line[:-1]
    return line.decode("utf-8", "replace")


def _io_read_exact(count):
    if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= IO_READ_LIMIT:
        raise ValueError("byte count must be an integer in 0..67108864")
    stream = _stdin_stream()
    if stream is None:
        data = sys.stdin.read(count).encode("utf-8")
        got = len(data)
    else:
        data = stream.read(count)
        got = len(data)
    if got < count:
        raise EOFError(f"unexpected end of stream after {got} of {count} bytes")
    return data.decode("utf-8", "replace")


MODULES = {
    "math": {"pi": math.pi, "e": math.e, "sqrt": _domain_checked(math.sqrt), "floor": math.floor,
             "ceil": math.ceil, "sin": _domain_checked(math.sin), "cos": _domain_checked(math.cos), "gcd": math.gcd, **more.BITS, **more.NUMBERS,
             "log": _domain_checked(math.log), "is_finite": math.isfinite},
    "string": {"upper": str.upper, "lower": str.lower, "trim": str.strip, "split": str.split,
               "join": str.join, "replace": str.replace, "starts_with": str.startswith,
               "ends_with": str.endswith, "is_letter": lambda t: _chars_in(unicode_data.ALPHA, t),
               "is_digit": lambda t: _chars_in(unicode_data.DIGIT, t), "is_alnum": lambda t: _chars_in(unicode_data.ALNUM, t),
               "is_space": lambda t: _chars_in(unicode_data.SPACE, t), "is_identifier": _is_identifier_text,
               "valid_code": _valid_code, "chars": _chars, "slice": _slice},
    "collections": {"sorted": _sorted, "unique": _unique, "items": _items, "get": _get,
                    "reversed": lambda xs: list(reversed(xs)), "contains": lambda xs, x: x in xs,
                    "set_union": set_method("union"), "set_intersection": set_method("intersection"),
                    "list_builder": buffers.ListBuilder, "string_builder": buffers.StringBuilder,
                    "byte_buffer": buffers.ByteBuffer},
    "files": {"read_text": host.read_text, "write_text": host.write_text, "read_bytes": host.read_bytes,
              "write_bytes": host.write_bytes, "append_text": host.append_text, "append_bytes": host.append_bytes, "make_executable": host.make_executable,
              "exists": lambda p: fsprobe.exists(Path(p)), "list": lambda p: sorted(x.name for x in Path(p).iterdir()),
              "mkdir": lambda p: Path(p).mkdir(parents=True, exist_ok=True),
              "rename": lambda source, target: os.replace(Path(source), Path(target)), "walk": more.walk, "remove": more.remove, "remove_tree": more.remove_tree, "lines": more.lines},
    "path": {"join": os.path.join, "name": os.path.basename, "parent": os.path.dirname,
             "suffix": lambda p: Path(p).suffix, "normalize": os.path.normpath},
    "json": {"parse": data.json_parse, "encode": more.json_encode, "load": more.json_load, "save": more.json_save},
    "csv": {"parse": data.csv_parse, "encode": data.csv_encode, "records": more.csv_records},
    "xml": {"parse": data.xml_parse},
    "time": {"unix": time.time, "monotonic": time.monotonic, "sleep": concurrency.sleep},
    "datetime": {"utc": _utc, "timestamp": _timestamp, "date": _date, "today": lambda zone=None: _local(time.time(), zone)[:10], "now": lambda zone=None: _local(time.time(), zone), "moment": _clock, "local": _local, "add": _add,
                 "days": lambda first, second: (_day(second) - _day(first)).days, "weekday": lambda value: WEEKDAYS[_moment(value).weekday()], "parts": _parts, "format": _format_date},
    "random": {"integer": SYSTEM_RANDOM.randint, "choice": SYSTEM_RANDOM.choice,
               "real": SYSTEM_RANDOM.random, "shuffle": more.shuffle, "sample": more.sample},
    "regex": {"has": lambda p, s: re.search(p, s) is not None, "whole": _matches, "all": lambda p, s: [m.group() for m in re.finditer(p, s)], "matches": _matches, "find": lambda p, s: [m.group() for m in re.finditer(p, s)],
              "groups": _groups, "replace": re.sub, "escape": re.escape},
    "http": {"request": concurrency.blocking(host.http_request), "json": concurrency.blocking(host.request_json), "quote": lambda s: quote(s, safe=""), "unquote": unquote, "join": _join_address},
    "network": {"ip": lambda s: str(ipaddress.ip_address(s)), "contains": host.contains},
    "crypto": {"sha256": _sha256, "hmac_sha256": _hmac, "token_hex": _token,
               "sha1": _digest_of_text("sha1"), "md5": _digest_of_text("md5"), "sha256_bytes": _digest_of_bytes("sha256"),
               "sha1_bytes": _digest_of_bytes("sha1"), "md5_bytes": _digest_of_bytes("md5"),
               "equal": lambda a, b: hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))},
    "encoding": {"utf8": lambda s: list(s.encode("utf-8")),
                 "text": lambda xs: data.octets(xs).decode("utf-8"),
                 "base64": data.encode64, "unbase64": data.decode64,
                 "base64url": data.encode64url, "unbase64url": data.decode64url,
                 "int_to_bytes": _int_to_bytes, "bytes_to_int": _bytes_to_int},
    "compression": {"gzip": data.compress, "gunzip": data.unzip},
    "decimal": stdlib_decimal.BINDINGS,
    "database": db_api.BINDINGS,
    "sqlite": {"transaction": host.transaction, "query": host.query_sql, "execute": host.execute_sql, "backup": host.backup_sql},
    "system": {"platform": platform.system, "architecture": platform.machine, "getenv": os.getenv, "exit": _exit, "executable": _executable},
    "process": {"run": concurrency.blocking(host.run_process)},
    "logging": {"write": _log},
    "testing": {"require": _require, "equal": _equal},
    "async": {"gather": host.async_gather},
    "tasks": concurrency.BINDINGS,
    "threading": {"map": host.threaded_map},
    "io": {"read_line": _io_read_line, "read_exact": _io_read_exact,
           "write": lambda text: print(text, end="", flush=True), "write_line": print},
    "statistics": {"mean": statistics.mean, "median": statistics.median,
                   "variance": statistics.variance, "stdev": statistics.stdev},
    "validation": {"in_range": _range, "identifier": _identifier, "matches": _matches},
    "cli": {"parse": _cli_parse, "args": _cli_args, "options": lambda defaults, usage="": more.options(PROGRAM, defaults, usage), "program": lambda: PROGRAM["name"]},
    "config": {"parse": data.config_parse, "load": lambda path: data.config_parse(host.read_text(path))},
    "errors": {"make": _error_record, "fail": _fail},
}


def _export(module, name, fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, TypeError, IndexError, AttributeError, OSError, ArithmeticError, EOFError,
                re.error, csv.Error, sqlite3.Error, ElementTree.ParseError, configparser.Error,
                HTTPException, subprocess.SubprocessError, zlib.error) as error:
            detail = str(error) or type(error).__name__
            # Host adapters may embed argv, paths or URLs in their exceptions.
            if module in {"process", "http"}:
                detail = type(error).__name__
            raise ValueError(f"std.{module}.{name}: {detail}") from None
    return call


def _spec_text(spec):
    if spec.name == "union" and len(spec.args) == 2 and spec.args[1].name == "null":
        return _spec_text(spec.args[0]) + "?"
    if spec.name == "union":
        return " | ".join(map(_spec_text, spec.args))
    return str(spec) if spec.name == "nominal" or not spec.args else "%s[%s]" % (spec.name, ", ".join(map(_spec_text, spec.args)))


def _params(function):
    """the hidden std._fn.params: [[name, type or null, required], ...]"""
    from .bytecode import Closure, decode_type
    from .runtime import Function
    if isinstance(function, Function):
        return [[name, _spec_text(spec) if spec else None, name not in function.defaults] for name, spec in function.params.items()]
    if isinstance(function, Closure):
        chunk = function.program.chunks[function.index]
        optional = {insn[1][0] for insn in chunk["code"] if insn[0] == "PARAM" and insn[1][2]}
        rows = [(name, decode_type(spec)) for name, spec in chunk["params"]]
        return [[name, _spec_text(spec) if spec else None, i not in optional] for i, (name, spec) in enumerate(rows)]
    raise ValueError("value is not callable")


def get_module(name):
    if name in {"web", "ui", "game", "ai", "telegram"}:
        from .apps import get_module as app_module
        return app_module(name)
    if name == "_fn":
        return {"params": _params}
    return {key: _export(name, key, value) if callable(value) else value
            for key, value in MODULES[name].items()}

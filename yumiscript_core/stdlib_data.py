"""Portable value conversions and structured data formats for YumiScript."""
import base64
import configparser
import csv
import gzip
import io
import json
import math
from xml.etree import ElementTree as ET

from .stdlib_decimal import Dec

# Bound the output of data decoders that can expand small inputs.
LIMIT = 8 * 1024 * 1024


def octets(values):
    if not isinstance(values, list) or not all(type(v) is int and 0 <= v <= 255 for v in values):
        raise ValueError("expected list of bytes (integers in 0..255)")
    return bytes(values)


def reject_constant(token):
    raise ValueError(f"invalid JSON number: {token}")


def validate_json(value, depth=0):
    if depth > 128:
        raise ValueError("JSON nesting exceeds 128")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object keys must be strings")
            validate_json(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            validate_json(item, depth + 1)
    elif isinstance(value, Dec):
        pass  # encoded as a JSON string: lossless, and no float ever sees it
    elif value is not None and type(value) not in (str, bool, int, float):
        raise ValueError("unsupported JSON value")
    elif type(value) is float and not math.isfinite(value):
        raise ValueError("JSON number must be finite")


def plain(value, path="$", around=(), depth=0):
    """objects as maps of their public fields, members of enums as their names (docs/yep/YEP-0026-classes.md)"""
    if depth > 128: raise ValueError("JSON nesting exceeds 128")
    from .runtime import EnumItem, Instance
    if isinstance(value, EnumItem):
        return value.name
    if isinstance(value, Instance):
        name = value.declaration.name
        if any(value is other for other in around):
            raise ValueError(f"{path}: this {name} is already around it")
        public = {key: item for key, item in value.fields.items() if not key.startswith("_")}
        if value.fields and not public:
            raise ValueError(f"{path}: {name} has only private fields, nothing of it can go into JSON")
        return {key: plain(item, f"{path}.{key}", (*around, value), depth + 1) for key, item in public.items()}
    if isinstance(value, list):
        return [plain(item, f"{path}[{i}]", around, depth + 1) for i, item in enumerate(value)]
    if isinstance(value, dict):
        return {key: plain(item, f"{path}.{key}", around, depth + 1) for key, item in value.items()}
    return value


def _got(value):
    return {type(None): "null", bool: "bool", int: "int", float: "float", str: "str", list: "list", dict: "map"}[type(value)]


def _near(name, names):
    """the name that needs the fewest changed letters, when they are at most a third of it"""
    best, found = (len(name) + 1) // 3, ""
    for other in names:
        row = list(range(len(other) + 1))
        for i, a in enumerate(name, 1):
            last, row[0] = row[0], i
            for j, b in enumerate(other, 1):
                last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (a != b))
        if row[-1] <= best and (not found or row[-1] < best):
            best, found = row[-1], other
    return f", did you mean {found}?" if found else ""


def _object(value, cls, path, extra):
    from .runtime import EnumType
    if isinstance(cls, EnumType):
        if type(value) is str and value in cls.members:
            return cls.members[value]
        raise ValueError(f"{path}: expected one of {', '.join(cls.members)}")
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected {cls.name}, got {_got(value)}")
    if cls.kind in ("abstract", "interface"):
        raise ValueError(f"{path}: {cls.name} is {'abstract' if cls.kind == 'abstract' else 'an interface'}, JSON does not say which class to make")
    for name in cls.fields:
        if name.startswith("_") and name not in cls.defaults:
            raise ValueError(f"{path}: {cls.field_owners[name].name} has the private field {name} without a default value, so it cannot be made from JSON")
    values, kept = {}, {}
    names = [n for n in (*cls.fields, *cls.own) if not n.startswith("_")]
    for key, item in value.items():
        if key not in names:
            if extra:
                continue
            raise ValueError(f"{path}.{key}: {cls.name} has no field {key}{_near(key, names)} (extra = true leaves unknown keys out)")
        if key in cls.own:
            mutable, annotation, _, owner = cls.own[key]
            if mutable:
                kept[key] = shaped(item, annotation, owner.env, f"{path}.{key}", extra)
        else:
            values[key] = shaped(item, cls.fields[key], cls.field_owners[key].env, f"{path}.{key}", extra)
    for name, annotation in cls.fields.items():
        if name not in values and name not in cls.defaults:
            if annotation is not None and annotation.accepts(None):
                values[name] = None
            else:
                raise ValueError(f"{path}.{name}: missing")
    return cls.make(values, kept)


def shaped(value, spec, env, path, extra):
    """a value of json.parse as a value of the type"""
    if spec is None or spec.name == "any":
        return value
    members = spec.args if spec.name == "union" else (spec,)
    if isinstance(value, dict) and sum(m.name == "nominal" for m in members) > 1:
        raise ValueError(f"{path}: the type {spec} names two classes, JSON does not say which")
    for m in members:
        if m.name in ("null", "int", "float", "str", "bool") and m.accepts(value):
            return value
    for m in members:
        if m.name == "any":
            return value
        if m.name == "float" and type(value) is int:
            return float(value)
        if m.name == "list" and isinstance(value, list):
            return [shaped(item, m.args[0], env, f"{path}[{i}]", extra) for i, item in enumerate(value)]
        if m.name == "map" and isinstance(value, dict):
            if value and m.args[0].name not in ("str", "any"):
                raise ValueError(f"{path}: the type is {m}, but the keys of JSON are texts")
            return {key: shaped(item, m.args[1], env, f"{path}.{key}", extra) for key, item in value.items()}
        if m.name in ("set", "tuple"):
            raise ValueError(f"{path}: a {m.name} cannot be made from JSON")
        if m.name == "nominal":
            cls = env.get(m.args[0])
            if len(members) == 1 or isinstance(value, dict) or type(value) is str and hasattr(cls, "members"):
                return _object(value, cls, path, extra)
    raise ValueError(f"{path}: expected {spec}, got {_got(value)}")


def json_parse(text, shape=None, extra=False):
    value = json_read(text)
    if shape is None:
        return value
    from .runtime import RecordType
    many = isinstance(shape, list) and len(shape) == 1
    cls = shape[0] if many else shape
    if not isinstance(cls, RecordType):
        raise ValueError("the second argument is a class or a list with one class: User or [User]")
    if not many:
        return _object(value, cls, "$", extra)
    if not isinstance(value, list):
        raise ValueError(f"$: expected a list of {cls.name}, got {_got(value)}")
    return [_object(item, cls, f"$[{i}]", extra) for i, item in enumerate(value)]


json_parse.yumiscript_names = True


def json_encode(value):
    value = plain(value)
    validate_json(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), default=str)


def json_read(text):
    try:
        value = json.loads(text, parse_constant=reject_constant)
    except RecursionError:
        raise ValueError("JSON nesting exceeds supported depth") from None
    validate_json(value)
    return value


def csv_parse(text):
    if text is None: raise TypeError("initial_value must be str or None, not NoneType")
    return list(csv.reader(io.StringIO(text, newline=""), strict=True))


def csv_encode(rows):
    if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
        raise ValueError("expected a list of rows")
    output = io.StringIO(newline="")
    csv.writer(output, lineterminator="\r\n").writerows(rows)
    return output.getvalue()


class XMLTree(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("DOCTYPE is unsupported")


def xml_parse(text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > LIMIT:
        raise ValueError("expected XML text up to 8 MiB")
    root = ET.fromstring(text, parser=ET.XMLParser(target=XMLTree()))
    def convert(node, depth):
        if depth > 128:
            raise ValueError("XML nesting exceeds 128")
        return {"tag": node.tag, "attributes": dict(node.attrib), "text": node.text or "",
                "tail": node.tail or "", "children": [convert(child, depth + 1) for child in node]}
    return convert(root, 1)


def config_parse(text):
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read_string(text)
    return {name: dict(parser[name]) for name in parser.sections()}


def unzip(values):
    with gzip.GzipFile(fileobj=io.BytesIO(octets(values))) as source:
        result = source.read(LIMIT + 1)
    if len(result) > LIMIT:
        raise ValueError("gzip output exceeds 8 MiB")
    return list(result)


def compress(values):
    return list(gzip.compress(octets(values), mtime=0))


def decode64(text):
    return list(base64.b64decode(text, validate=True))


def encode64(values):
    return base64.b64encode(octets(values)).decode("ascii")


def encode64url(values):
    """URL-safe alphabet, no "=" padding (RFC 7515 style)"""
    return base64.urlsafe_b64encode(octets(values)).decode("ascii").rstrip("=")


def decode64url(text):
    """the strict decoder of decode64 over the URL-safe alphabet; "=" padding is optional (added when the text has none)"""
    if isinstance(text, str) and text.isascii():
        text = text.replace("+", "!").replace("/", "!").replace("-", "+").replace("_", "/")
        if "=" not in text:
            text += "=" * (-len(text) % 4)
    return decode64(text)

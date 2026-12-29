"""Building blocks for std.web: validation, templates, multipart, static files,
rate limiting, OpenAPI, error pages and the RFC 6455 framing used by the
development server.  Everything here is transport independent."""
import ast
from dataclasses import dataclass
from email.message import Message
from email.parser import BytesHeaderParser
from html import escape
from http import HTTPStatus
import base64
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import struct
import threading
import time
from urllib.parse import unquote
from . import fsprobe

# ------------------------------------------------------------ validation
TYPES = {"str", "int", "float", "bool", "list", "map", "any", "email"}
EMAIL = re.compile(r"[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}\Z")
TRUE, FALSE = {"true", "1", "on", "yes"}, {"false", "0", "off", "no", ""}


def normalize(spec):
    if isinstance(spec, str):
        optional = spec.endswith("?")
        spec = {"type": spec.rstrip("?"), "required": not optional}
    if not isinstance(spec, dict):
        raise ValueError("field specification must be a type name or a map")
    kind = spec.get("type", "str")
    if kind not in TYPES:
        raise ValueError(f"unknown field type {kind!r}")
    known = {"type", "required", "default", "min", "max", "pattern", "enum", "items", "fields", "doc"}
    if set(spec) - known:
        raise ValueError("unknown field option " + sorted(set(spec) - known)[0])
    out = dict(spec, type=kind)
    out["required"] = bool(spec.get("required", "default" not in spec))
    return out


def _bounds(spec, size, label, errors_key):
    low, high = spec.get("min"), spec.get("max")
    if low is not None and size < low:
        return f"must be at least {low}" if label == "value" else f"must have at least {low} {label}"
    if high is not None and size > high:
        return f"must be at most {high}" if label == "value" else f"must have at most {high} {label}"
    return None


def check_value(spec, value, coerce, depth=0):
    """Return (cleaned, error)."""
    if depth > 8:
        return None, "nesting is too deep"
    kind = spec["type"]
    if kind == "any":
        return value, None
    if kind in ("str", "email"):
        if not isinstance(value, str):
            if coerce is True and type(value) in (int, float) and not isinstance(value, bool):  # "json": a JSON number is not text
                value = str(value)
            else:
                return None, "must be text"
        if len(value) > 10_000 and spec.get("max") is None:
            return None, "text is too long"
        problem = _bounds(spec, len(value), "characters", "")
        if problem:
            return None, problem
        if kind == "email" and not EMAIL.fullmatch(value):
            return None, "must be an email address"
        if spec.get("pattern") is not None and not re.fullmatch(spec["pattern"], value):
            return None, "has an invalid format"
    elif kind == "int":
        if isinstance(value, str) and coerce and re.fullmatch(r"[+-]?[0-9]{1,18}", value.strip()):
            value = int(value)
        if type(value) is not int:
            return None, "must be an integer"
        problem = _bounds(spec, value, "value", "")
        if problem:
            return None, problem
    elif kind == "float":
        if isinstance(value, str) and coerce and re.fullmatch(r"[+-]?[0-9]{1,18}(\.[0-9]{1,18})?", value.strip()):
            value = float(value)
        if type(value) not in (int, float) or isinstance(value, bool) or value != value or value in (float("inf"), float("-inf")):
            return None, "must be a number"
        problem = _bounds(spec, value, "value", "")
        if problem:
            return None, problem
    elif kind == "bool":
        if isinstance(value, str) and coerce:
            low = value.strip().lower()
            value = True if low in TRUE else False if low in FALSE else value
        if type(value) is not bool:
            return None, "must be true or false"
    elif kind == "list":
        if not isinstance(value, list):
            return None, "must be a list"
        problem = _bounds(spec, len(value), "items", "")
        if problem:
            return None, problem
        if "items" in spec:
            inner, cleaned = normalize(spec["items"]), []
            for index, item in enumerate(value):
                done, err = check_value(inner, item, coerce, depth + 1)
                if err:
                    return None, f"item {index}: {err}"
                cleaned.append(done)
            value = cleaned
    elif kind == "map":
        if not isinstance(value, dict):
            return None, "must be an object"
        if "fields" in spec:
            result = validate(value, spec["fields"], coerce, depth + 1)
            if not result["ok"]:
                return None, "; ".join(f"{k}: {v}" for k, v in result["errors"].items())
            value = result["value"]
    if "enum" in spec and value not in spec["enum"]:
        return None, "must be one of " + ", ".join(map(str, spec["enum"]))
    return value, None


def validate(data, schema, coerce=True, depth=0):
    """Validate a map against a schema. Unknown fields are dropped."""
    if not isinstance(schema, dict):
        raise ValueError("schema must be a map of field specifications")
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return {"ok": False, "value": {}, "errors": {"_": "expected an object"}}
    clean, errors = {}, {}
    for name, raw in schema.items():
        spec = normalize(raw)
        present, value = name in data, data.get(name)
        if isinstance(value, list) and spec["type"] != "list" and coerce:
            if len(value) > 1:
                errors[name] = "expected a single value"
                continue
            present, value = bool(value), (value[0] if value else None)
        if not present or value is None:
            if "default" in spec:
                clean[name] = spec["default"]
            elif spec["required"]:
                errors[name] = "is required"
            continue
        done, problem = check_value(spec, value, coerce, depth)
        if problem:
            errors[name] = problem
        else:
            clean[name] = done
    return {"ok": not errors, "value": clean, "errors": errors}


def json_schema(spec):
    spec = normalize(spec)
    kind = spec["type"]
    out = {"type": {"str": "string", "email": "string", "int": "integer", "float": "number",
                    "bool": "boolean", "list": "array", "map": "object", "any": None}[kind]}
    if out["type"] is None:
        del out["type"]
    if kind == "email":
        out["format"] = "email"
    if kind in ("str", "email"):
        for key, name in (("min", "minLength"), ("max", "maxLength"), ("pattern", "pattern")):
            if spec.get(key) is not None:
                out[name] = spec[key]
    if kind in ("int", "float"):
        for key, name in (("min", "minimum"), ("max", "maximum")):
            if spec.get(key) is not None:
                out[name] = spec[key]
    if kind == "list":
        if "items" in spec:
            out["items"] = json_schema(spec["items"])
        for key, name in (("min", "minItems"), ("max", "maxItems")):
            if spec.get(key) is not None:
                out[name] = spec[key]
    if kind == "map" and "fields" in spec:
        out["properties"] = {k: json_schema(v) for k, v in spec["fields"].items()}
        out["required"] = [k for k, v in spec["fields"].items() if normalize(v)["required"]]
    if "enum" in spec:
        out["enum"] = list(spec["enum"])
    if "default" in spec:
        out["default"] = spec["default"]
    if spec.get("doc"):
        out["description"] = str(spec["doc"])
    return out


# ------------------------------------------------------------ templates
class Safe(str):
    """Text that is already escaped/trusted and must not be escaped again."""


TOKEN = re.compile(r"(\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})", re.S)
LITERAL = re.compile(r'''\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|-?\d+(?:\.\d+)?|true|false|null)\s*\Z''')
NAME_PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*\Z")
MAX_OUTPUT = 8 * 1024 * 1024


class TemplateError(ValueError):
    pass


def tokenize_expr(text):
    return re.findall(r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|==|!=|<=|>=|<|>|\(|\)|,|[^\s=!<>(),]+''', text)


def parse_template(source):
    root, stack = [], []
    current = root
    for part in TOKEN.split(source):
        if not part:
            continue
        if part.startswith("{#"):
            continue
        if part.startswith("{{"):
            inner = part[2:-2].strip()
            segments = [s.strip() for s in re.split(r"\|(?![^()]*\))", inner)]
            current.append(("var", segments[0], segments[1:]))
        elif part.startswith("{%"):
            words = part[2:-2].strip().split(None, 1)
            if not words:
                raise TemplateError("empty template tag")
            tag, rest = words[0], (words[1] if len(words) > 1 else "")
            if tag == "if":
                node = ["if", [[rest, []]], None]
                current.append(node)
                stack.append((node, current))
                current = node[1][0][1]
            elif tag == "elif":
                node = stack[-1][0] if stack and stack[-1][0][0] == "if" else None
                if node is None:
                    raise TemplateError("elif without if")
                node[1].append([rest, []])
                current = node[1][-1][1]
            elif tag == "else":
                if not stack:
                    raise TemplateError("else without if/for")
                node = stack[-1][0]
                if node[0] == "if":
                    node[2] = []
                    current = node[2]
                else:
                    node[4] = []
                    current = node[4]
            elif tag == "endif" or tag == "endfor" or tag == "endblock":
                want = {"endif": "if", "endfor": "for", "endblock": "block"}[tag]
                if not stack or stack[-1][0][0] != want:
                    raise TemplateError(f"unexpected {tag}")
                _, current = stack.pop()
            elif tag == "for":
                match = re.fullmatch(r"([A-Za-z_]\w*)\s+in\s+(.+)", rest)
                if not match:
                    raise TemplateError("for needs: for item in items")
                node = ["for", match.group(1), match.group(2), [], None]
                current.append(node)
                stack.append((node, current))
                current = node[3]
            elif tag == "include":
                current.append(("include", rest.strip().strip("\"'")))
            elif tag == "extends":
                current.append(("extends", rest.strip().strip("\"'")))
            elif tag == "block":
                node = ["block", rest.strip(), []]
                current.append(node)
                stack.append((node, current))
                current = node[2]
            else:
                raise TemplateError(f"unknown template tag {tag!r}")
        else:
            current.append(("text", part))
    if stack:
        raise TemplateError("unclosed template block")
    return root


def lookup(scopes, path):
    parts = path.split(".")
    for scope in reversed(scopes):
        if isinstance(scope, dict) and parts[0] in scope:
            value = scope[parts[0]]
            break
    else:
        return None
    for part in parts[1:]:
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, (list, tuple)) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def operand(token, scopes):
    match = LITERAL.fullmatch(token)
    if match:
        text = match.group(1)
        if text in ("true", "false", "null"):
            return {"true": True, "false": False, "null": None}[text]
        return ast.literal_eval(text)
    if NAME_PATH.fullmatch(token):
        return lookup(scopes, token)
    raise TemplateError(f"bad template expression {token!r}")


def evaluate(expr, scopes):
    tokens = tokenize_expr(expr)
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def take():
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def parse_or():
        left = parse_and()
        while peek() == "or":
            take()
            right = parse_and()
            left = bool(left) or bool(right)
        return left

    def parse_and():
        left = parse_not()
        while peek() == "and":
            take()
            right = parse_not()
            left = bool(left) and bool(right)
        return left

    def parse_not():
        if peek() == "not":
            take()
            return not parse_not()
        return parse_compare()

    def parse_compare():
        left = parse_atom()
        if peek() in ("==", "!=", "<", ">", "<=", ">=", "in"):
            op, right = take(), parse_atom()
            try:
                return {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
                        ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b,
                        "in": lambda a, b: a in b if b is not None else False}[op](left, right)
            except TypeError:
                return False
        return left

    def parse_atom():
        if peek() is None:
            raise TemplateError("incomplete template expression")
        token = take()
        if token == "(":
            value = parse_or()
            if peek() != ")":
                raise TemplateError("missing ) in template expression")
            take()
            return value
        return operand(token, scopes)

    value = parse_or()
    if pos != len(tokens):
        raise TemplateError("unexpected text in template expression")
    return value


def stringify(value):
    if value is None:
        return ""
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def apply_filter(value, spec):
    match = re.fullmatch(r"(\w+)(?:\((.*)\))?", spec.strip())
    if not match:
        raise TemplateError(f"bad template filter {spec!r}")
    name, arg = match.group(1), match.group(2)
    argument = None if arg is None else operand(arg.strip(), [])
    if name == "raw":
        return Safe(stringify(value))
    if name == "upper":
        return stringify(value).upper()
    if name == "lower":
        return stringify(value).lower()
    if name == "title":
        return stringify(value).title()
    if name == "length":
        return len(value) if hasattr(value, "__len__") else 0
    if name == "default":
        return argument if value in (None, "", [], {}) else value
    if name == "truncate":
        text, limit = stringify(value), int(argument if argument is not None else 80)
        return text if len(text) <= limit else text[:max(0, limit - 1)] + "…"
    if name == "join":
        return stringify(argument if argument is not None else ", ").join(map(stringify, value or []))
    if name == "json":
        text = json.dumps(value, ensure_ascii=False, allow_nan=False)
        return Safe(text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
    raise TemplateError(f"unknown template filter {name!r}")


def render_nodes(nodes, scopes, loader, blocks, out, depth):
    if depth > 12:
        raise TemplateError("template nesting is too deep")
    for node in nodes:
        kind = node[0]
        if kind == "text":
            out.append(node[1])
        elif kind == "var":
            value = evaluate(node[1], scopes)
            for spec in node[2]:
                value = apply_filter(value, spec)
            out.append(value if isinstance(value, Safe) else escape(stringify(value), quote=True))
        elif kind == "if":
            for cond, body in node[1]:
                if evaluate(cond, scopes):
                    render_nodes(body, scopes, loader, blocks, out, depth + 1)
                    break
            else:
                if node[2] is not None:
                    render_nodes(node[2], scopes, loader, blocks, out, depth + 1)
        elif kind == "for":
            items = evaluate(node[2], scopes)
            if isinstance(items, dict):
                items = list(items.items())
            if not isinstance(items, (list, tuple)):
                items = []
            if len(items) > 10_000:
                raise TemplateError("loop is too large")
            if not items and node[4] is not None:
                render_nodes(node[4], scopes, loader, blocks, out, depth + 1)
            for index, item in enumerate(items):
                loop = {"index": index + 1, "index0": index, "first": index == 0, "last": index == len(items) - 1}
                render_nodes(node[3], [*scopes, {node[1]: item, "loop": loop}], loader, blocks, out, depth + 1)
        elif kind == "include":
            render_nodes(loader(node[1]), scopes, loader, blocks, out, depth + 1)
        elif kind == "block":
            body = blocks.get(node[1], node[2])
            render_nodes(body, scopes, loader, blocks, out, depth + 1)
        if sum(map(len, out)) > MAX_OUTPUT:
            raise TemplateError("template output is too large")


def flatten(nodes, loader):
    """Resolve {% extends %} chains; returns (root nodes, block overrides)."""
    blocks, depth = {}, 0
    while nodes:
        index = 0 if nodes[0][0] == "extends" else (1 if len(nodes) > 1 and nodes[0][0] == "text"
                                                    and not nodes[0][1].strip() and nodes[1][0] == "extends" else None)
        if index is None:
            break
        for item in nodes:
            if item[0] == "block":
                blocks.setdefault(item[1], item[2])
        nodes = loader(nodes[index][1])
        depth += 1
        if depth > 8:
            raise TemplateError("template inheritance is too deep")
    return nodes, blocks


def _no_loader(name):
    raise TemplateError("include/extends need web.templates(app, dir)")


def render(source, context, loader=None):
    """Render template text. Variables are HTML-escaped unless filtered with |raw."""
    if not isinstance(source, str):
        raise ValueError("template must be text")
    if not isinstance(context, dict):
        raise ValueError("template context must be a map")
    loader = loader or _no_loader
    nodes, blocks = flatten(parse_template(source), loader)
    out = []
    render_nodes(nodes, [context], loader, blocks, out, 0)
    return "".join(map(str, out))


class TemplateStore:
    def __init__(self, directory):
        self.root = fsprobe.of_project(directory).resolve()
        if not fsprobe.is_dir(self.root):
            raise ValueError("template directory does not exist")
        self.cache = {}

    def load(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,120}", name) or ".." in name.split("/"):
            raise TemplateError("invalid template name")
        path = (self.root / name).resolve()
        try:
            path.relative_to(self.root)
        except ValueError:
            raise TemplateError("invalid template name") from None
        info = path.stat()
        key = (info.st_mtime_ns, info.st_size)
        hit = self.cache.get(name)
        if hit is None or hit[0] != key:
            if info.st_size > 1024 * 1024:
                raise TemplateError("template file is too large")
            hit = (key, parse_template(path.read_text(encoding="utf-8")))
            self.cache[name] = hit
        return hit[1]

    def render(self, name, context):
        if not isinstance(context, dict):
            raise ValueError("template context must be a map")
        nodes, blocks = flatten(self.load(name), self.load)
        out = []
        render_nodes(nodes, [context], self.load, blocks, out, 0)
        return "".join(map(str, out))


# ------------------------------------------------------------ multipart
MAX_PARTS, MAX_FILES, MAX_FIELD = 100, 10, 256 * 1024


def safe_filename(name):
    name = re.split(r"[\\/]", name or "")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:120]


def parse_multipart(body, content_type, max_file):
    message = Message()
    message["Content-Type"] = content_type
    boundary = message.get_param("boundary")
    if not isinstance(boundary, str) or not re.fullmatch(r"[A-Za-z0-9'()+_,./:=?-]{1,70}", boundary):
        raise ValueError("invalid multipart boundary")
    delimiter = b"--" + boundary.encode("ascii")
    pieces = body.split(delimiter)
    if len(pieces) < 2 or pieces[0].strip(b"\r\n") not in (b"",):
        # preamble text is permitted but must be before the first delimiter only
        if len(pieces) < 2:
            raise ValueError("malformed multipart body")
    fields, files, count, file_count = {}, {}, 0, 0
    ended = False
    for piece in pieces[1:]:
        if piece.startswith(b"--"):
            ended = True
            break
        if not piece.startswith(b"\r\n"):
            raise ValueError("malformed multipart part")
        piece = piece[2:]
        if piece.endswith(b"\r\n"):
            piece = piece[:-2]
        head, sep, content = piece.partition(b"\r\n\r\n")
        if not sep and piece.startswith(b"\r\n"):
            head, content = b"", piece[2:]
        elif not sep:
            raise ValueError("malformed multipart part")
        count += 1
        if count > MAX_PARTS:
            raise ValueError("too many multipart fields")
        headers = BytesHeaderParser().parsebytes(head)
        disposition = headers.get("Content-Disposition", "")
        holder = Message()
        holder["Content-Disposition"] = disposition
        if holder.get_content_disposition() != "form-data":
            raise ValueError("expected form-data")
        name = holder.get_param("name", header="content-disposition")
        if not isinstance(name, str) or not 0 < len(name) <= 200:
            raise ValueError("multipart field needs a name")
        filename = holder.get_filename()
        if filename is not None:
            file_count += 1
            if file_count > MAX_FILES:
                raise ValueError("too many uploaded files")
            if len(content) > max_file:
                raise ValueError("uploaded file is too large")
            files.setdefault(name, []).append({
                "filename": safe_filename(filename), "content_type": headers.get_content_type(),
                "size": len(content), "data": bytes(content)})
        else:
            if len(content) > MAX_FIELD:
                raise ValueError("form field is too large")
            fields.setdefault(name, []).append(content.decode("utf-8"))
    if not ended:
        raise ValueError("multipart body is not terminated")
    return fields, files


def save_upload(file, directory, allowed, max_size=None):
    """Store an uploaded file under a random name; extension must be allowed."""
    if not isinstance(file, dict) or not isinstance(file.get("data"), bytes):
        raise ValueError("expected an uploaded file")
    if isinstance(allowed, list):
        allowed = ["." + x if isinstance(x, str) and x and not x.startswith(".") else x for x in allowed]
    if not isinstance(allowed, list) or not allowed or not all(isinstance(x, str) and re.fullmatch(r"\.[a-z0-9]{1,8}", x) for x in allowed):
        raise ValueError("allowed must list extensions such as [\".png\", \".jpg\"]")
    suffix = Path(file["filename"]).suffix.lower()
    if suffix not in allowed:
        raise ValueError("file type is not allowed")
    if max_size is not None and len(file["data"]) > max_size:
        raise ValueError("uploaded file is too large")
    folder = Path(directory).resolve()
    if not fsprobe.is_dir(folder):
        raise ValueError("upload directory does not exist")
    for _ in range(5):
        name = secrets.token_hex(16) + suffix
        try:
            descriptor = os.open(folder / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except FileExistsError:
            continue
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(file["data"])
        return {"name": name, "path": str(folder / name), "size": len(file["data"])}
    raise ValueError("unable to allocate an upload name")


# ------------------------------------------------------------ static files
STATIC_LIMIT = 16 * 1024 * 1024
TEXT_TYPES = ("text/", "application/javascript", "application/json", "image/svg+xml", "application/xml")


@dataclass
class Mount:
    parts: tuple
    root: Path
    cache: int
    download: bool
    index: str


def make_mount(prefix, directory, cache=3600, download=False, index=""):
    if not isinstance(prefix, str) or not prefix.startswith("/") or prefix.endswith("/") and prefix != "/" or "?" in prefix:
        raise ValueError("static prefix must look like /static")
    root = fsprobe.of_project(directory).resolve()
    if not fsprobe.is_dir(root):
        raise ValueError("static directory does not exist")
    if type(cache) is not int or not 0 <= cache <= 31536000:
        raise ValueError("static cache seconds must be 0..31536000")
    parts = tuple(p for p in prefix.split("/") if p)
    return Mount(parts, root, cache, bool(download), index or "")


def static_lookup(mount, remainder):
    """Resolve a raw URL remainder to a file below the mount root, or None."""
    text = unquote(remainder)
    if "\x00" in text or "\\" in text:
        return None
    pieces = [p for p in text.split("/")]
    if pieces and pieces[-1] == "" and mount.index:
        pieces[-1] = mount.index
    for piece in pieces:
        if piece in ("", ".", "..") or piece.startswith("."):
            return None
    try:
        path = (mount.root / "/".join(pieces)).resolve()
        path.relative_to(mount.root)
        if not fsprobe.is_file(path):
            return None
        return path
    except (ValueError, OSError):
        return None


def static_response(mount, path, headers, head=False):
    """Return (status, header list, body bytes) for a resolved static file."""
    info = path.stat()
    if info.st_size > STATIC_LIMIT:
        return 413, [], b"File too large"
    etag = 'W/"%x-%x"' % (info.st_mtime_ns, info.st_size)
    media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if media.startswith(TEXT_TYPES) and "charset" not in media:
        media += "; charset=utf-8"
    base = [("Content-Type", media), ("ETag", etag),
            ("Cache-Control", f"public, max-age={mount.cache}" if mount.cache else "no-cache")]
    if mount.download:
        base += [("Content-Disposition", "attachment"), ("Content-Security-Policy", "sandbox")]
    elif re.fullmatch(r"[0-9a-f]{32}\.(?:[a-z]*html?|svgz?|xml|xsl|xslt)", path.name):     # sent by a visitor (save_upload): its scripts do not run in the name of this site
        base += [("Content-Security-Policy", "sandbox")]
    if headers.get("If-None-Match") == etag:
        return 304, base, b""
    return 200, base, b"" if head else path.read_bytes()


# ------------------------------------------------------------ rate limiting
class Limiter:
    def __init__(self, limit, window, key):
        if type(limit) is not int or limit < 1 or type(window) not in (int, float) or window <= 0:
            raise ValueError("rate limit needs a positive count and window seconds")
        self.limit, self.window, self.key = limit, float(window), key
        self.hits, self.lock = {}, threading.Lock()

    def check(self, identity):
        """Return 0 when allowed, otherwise seconds to wait."""
        now = time.monotonic()
        with self.lock:
            if len(self.hits) >= 20_000:
                self.hits = {k: v for k, v in self.hits.items() if v[0] + self.window > now}
                if len(self.hits) >= 20_000:
                    for stale in list(self.hits)[:2000]:
                        self.hits.pop(stale, None)
            start, count = self.hits.get(identity, (now, 0))
            if start + self.window <= now:
                start, count = now, 0
            count += 1
            self.hits[identity] = (start, count)
            if count > self.limit:
                return max(1, int(start + self.window - now) + 1)
        return 0


# ------------------------------------------------------------ error pages
HINTS = {400: ("Некорректный запрос", "Сервер не смог разобрать запрос. Проверьте отправленные данные."),
         401: ("Нужен вход", "Войдите в систему или передайте корректный токен."),
         403: ("Доступ запрещён", "У вас нет прав на это действие или запрос пришёл с чужого сайта."),
         404: ("Страница не найдена", "Такого адреса нет. Проверьте ссылку или вернитесь на главную."),
         405: ("Метод не разрешён", "Для этого адреса такой способ запроса не поддерживается."),
         408: ("Время ожидания истекло", "Запрос шёл слишком долго. Попробуйте ещё раз."),
         413: ("Слишком большой запрос", "Отправляемые данные превышают допустимый размер."),
         415: ("Неподдерживаемый формат", "Отправьте данные как JSON, форму или multipart."),
         422: ("Данные не прошли проверку", "Исправьте отмеченные поля и повторите."),
         429: ("Слишком много запросов", "Подождите немного и повторите попытку."),
         500: ("Внутренняя ошибка", "Что-то пошло не так на сервере. Мы уже записали ошибку в журнал."),
         502: ("Ошибка внешнего сервиса", "Внешний сервис не ответил как ожидалось."),
         503: ("Сервис перегружен", "Сейчас слишком много запросов. Попробуйте чуть позже."),
         504: ("Сервер не успел ответить", "Обработка заняла слишком много времени.")}
ERROR_CSS = ("body{font:17px/1.55 system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;"
             "background:#f4f5fb;color:#17192b}main{max-width:34rem;padding:2rem;margin:1rem;border-radius:1.4rem;"
             "background:#fff;box-shadow:0 12px 40px #2a2f6a22}h1{font-size:4.5rem;margin:0;line-height:1;color:#5d55ed}"
             "h2{margin:.3rem 0 .6rem}p{margin:.4rem 0;color:#4b4f6e}code,pre{background:#eef0ff;padding:.2em .5em;border-radius:.5rem;"
             "white-space:pre-wrap;word-break:break-word}a{color:#5d55ed;font-weight:600}"
             "@media(prefers-color-scheme:dark){body{background:#12142a;color:#edf0ff}main{background:#1b1e3a;box-shadow:none}"
             "p{color:#aab0d8}code,pre{background:#262a50}}")


def wants(accept):
    accept = (accept or "").lower()
    if "text/html" in accept:
        return "html"
    if "application/json" in accept:
        return "json"
    return "text"


def error_body(status, accept, detail="", request_id="", fields=None, dev=False):
    phrase = HTTPStatus(status).phrase if status in {s.value for s in HTTPStatus} else "Error"
    kind = wants(accept)
    if kind == "json":
        payload = {"error": phrase, "status": status}
        if detail and (dev or status != 500):       # SEC-23: it may hold a secret; the log has it under the request_id
            payload["message"] = detail
        if fields:
            payload["fields"] = fields
        if request_id:
            payload["request_id"] = request_id
        return "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode()
    if kind == "text":
        return "text/plain; charset=utf-8", (phrase + ("\n" + detail if detail and status != 500 else "")).encode()
    title, hint = HINTS.get(status, (phrase, "Попробуйте повторить запрос позже."))
    extra = ""
    if fields:
        extra += "<ul>" + "".join(f"<li><code>{escape(str(k))}</code>: {escape(str(v))}</li>" for k, v in fields.items()) + "</ul>"
    if detail and (dev or status < 500):
        extra += f"<pre>{escape(detail)}</pre>"
    if request_id:
        extra += f"<p>Код запроса: <code>{escape(request_id)}</code></p>"
    page = (f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{status} — {escape(title)}</title>'
            f'<style>{ERROR_CSS}</style></head><body><main><h1>{status}</h1><h2>{escape(title)}</h2>'
            f'<p>{escape(hint)}</p>{extra}<p><a href="/">На главную</a></p></main></body></html>')
    return "text/html; charset=utf-8", page.encode()


# ------------------------------------------------------------ OpenAPI
def path_template(path):
    return "/" + "/".join("{" + p[1:] + "}" if p.startswith(":") else p for p in path.strip("/").split("/")) if path != "/" else "/"


def openapi_spec(app, title, version, description=""):
    paths = {}
    for entry in app.routes:
        method, _, parts, _, group, doc = entry
        if method == "WS" or (doc or {}).get("hidden"):
            continue
        full = "/" + "/".join(parts)
        item = paths.setdefault(path_template(full) if full != "/" else "/", {})
        doc = doc or {}
        operation = {"summary": doc.get("summary", f"{method} {full}"),
                     "responses": {str(k): {"description": str(v)} for k, v in doc.get("responses", {"200": "OK"}).items()}}
        if doc.get("description"):
            operation["description"] = doc["description"]
        if doc.get("tags"):
            operation["tags"] = list(doc["tags"])
        params = [{"name": p[1:], "in": "path", "required": True, "schema": {"type": "string"}} for p in parts if p.startswith(":")]
        if doc.get("query"):
            for name, spec in doc["query"].items():
                params.append({"name": name, "in": "query", "required": normalize(spec)["required"], "schema": json_schema(spec)})
        if params:
            operation["parameters"] = params
        if doc.get("body"):
            schema = json_schema({"type": "map", "fields": doc["body"]})
            operation["requestBody"] = {"required": True, "content": {
                "application/json": {"schema": schema},
                "application/x-www-form-urlencoded": {"schema": schema}}}
            operation["responses"].setdefault("422", {"description": "Validation failed"})
        if doc.get("auth") or app.bearer:
            operation["security"] = [{"bearer": []}]
        paths.setdefault(path_template(full) if full != "/" else "/", {})[method.lower()] = operation
    spec = {"openapi": "3.0.3", "info": {"title": title, "version": version}, "paths": paths}
    if description:
        spec["info"]["description"] = description
    if app.bearer or any((r[5] or {}).get("auth") for r in app.routes):
        spec["components"] = {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}}
    return spec


def docs_page(spec):
    rows = []
    for path, operations in spec["paths"].items():
        for method, op in operations.items():
            params = "".join(f"<li><code>{escape(p['name'])}</code> ({escape(p['in'])}{', required' if p.get('required') else ''})</li>"
                             for p in op.get("parameters", []))
            body = ""
            if "requestBody" in op:
                schema = op["requestBody"]["content"]["application/json"]["schema"]
                body = f"<p>Тело запроса:</p><pre>{escape(json.dumps(schema, ensure_ascii=False, indent=2))}</pre>"
            answers = ", ".join(f"{escape(k)}: {escape(v['description'])}" for k, v in op["responses"].items())
            rows.append(f'<section><h3><span class="m {escape(method)}">{escape(method.upper())}</span> <code>{escape(path)}</code></h3>'
                        f'<p>{escape(op["summary"])}</p>{"<ul>" + params + "</ul>" if params else ""}{body}<small>{answers}</small></section>')
    css = (ERROR_CSS.split("main{")[0] + "main{max-width:60rem;margin:auto;padding:1.5rem;display:block;background:none;box-shadow:none}"
           "body{display:block;place-items:initial}section{padding:1rem 1.2rem;margin:1rem 0;border-radius:1rem;background:#fff8;border:1px solid #8884}"
           "h1{font-size:2rem}h3{margin:.2rem 0}.m{font-size:.8rem;padding:.2em .6em;border-radius:.5rem;color:#fff;background:#5d55ed}"
           ".POST{background:#1a9e5c}.DELETE{background:#d33}.PUT,.PATCH{background:#d98a00}pre{overflow:auto}"
           "@media(prefers-color-scheme:dark){section{background:#1b1e3a}code,pre{background:#262a50}}")
    return (f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(spec["info"]["title"])} — API</title><style>{css}</style></head><body><main>'
            f'<h1>{escape(spec["info"]["title"])} <small>v{escape(spec["info"]["version"])}</small></h1>'
            f'<p><a href="/openapi.json">openapi.json</a></p>{"".join(rows)}</main></body></html>')


# ------------------------------------------------------------ WebSocket framing (RFC 6455)
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_WS_MESSAGE = 1024 * 1024


def ws_accept(key):
    return base64.b64encode(hashlib.sha1(key.encode("ascii") + WS_GUID).digest()).decode()


def ws_valid_key(key):
    try:
        return len(base64.b64decode(key, validate=True)) == 16
    except (ValueError, TypeError):
        return False


def ws_frame(opcode, payload=b""):
    head = bytes([0x80 | opcode])
    size = len(payload)
    if size < 126:
        head += bytes([size])
    elif size < 65536:
        head += b"\x7e" + struct.pack(">H", size)
    else:
        head += b"\x7f" + struct.pack(">Q", size)
    return head + payload


class ProtocolError(Exception):
    def __init__(self, code):
        self.code = code


def ws_read_frame(read, max_message=MAX_WS_MESSAGE):
    """Read one frame via read(n); returns (fin, opcode, payload). Client frames must be masked."""
    first = read(2)
    b1, b2 = first[0], first[1]
    if b1 & 0x70:
        raise ProtocolError(1002)
    fin, opcode, masked, size = bool(b1 & 0x80), b1 & 0x0F, bool(b2 & 0x80), b2 & 0x7F
    if not masked:
        raise ProtocolError(1002)
    if size == 126:
        size = struct.unpack(">H", read(2))[0]
    elif size == 127:
        size = struct.unpack(">Q", read(8))[0]
    if opcode >= 8 and (size > 125 or not fin):
        raise ProtocolError(1002)
    if size > max_message:
        raise ProtocolError(1009)
    mask = read(4)
    data = read(size) if size else b""
    if size:
        key = (mask * (size // 4 + 1))[:size]
        data = (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(size, "big")
    return fin, opcode, bytes(data)

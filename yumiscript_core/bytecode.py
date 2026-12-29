"""Portable YumiScript stack bytecode, symbolic compiler and interpreter.

The file decoder treats bytecode as data and verifies control-flow joins before
execution. This does not isolate native builtins or bound the size of values.
"""
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import math
from pathlib import Path

from .contracts import ARITY, PRIMITIVES, OrderedSet, TypeSpec, Written, is_written, plain, takes_floats, written_shape
from .frontend import YumiScriptError, Node, Parser, Token
from .methods import FUNCTION_NAMES, Method, not_called
from .runtime import Break, Continue, Return, Thrown, Env, EnumType, Instance, KINDS, above, called_at, has_next, of_kind, next_of, items_of, pairs_of, print_values, takes_names, RecordType, OPERATORS, _legacy_text, _missing_key_text, check, display, match_arguments, member_value, replaced, root

MAGIC_V1 = b"YUMISCBC\x01\n"
MAGIC_V2 = b"YUMISCBC\x02\n"
MAGIC = b"YUMISCBC\x03\n"
# Verifier envelope (0.4.9; see reports/YBC_LIMITS_0.4.9.md). These are deliberate safety caps, not part of the file
# format: they bound the memory and time that decoding and verifying untrusted bytecode can take. The same values are
# enforced by the Rust compiler/loader (native_runtime/src/vm.rs) and the YumiScript compiler (selfhost/compiler.yus).
MAX_BYTES = 16 * 1024 * 1024   # whole .ybc file (was 4 MiB up to 0.4.8)
MAX_INSNS = 500_000            # instructions in all chunks together (was 100_000)
MAX_CHUNKS = 16_384            # functions, lambdas, methods and protected regions (was 2048)
MAX_OPERAND = 100_000          # one operand count: LIST/TUPLE/SET/JOIN/CALL arity, named arguments, UPDATE depth (unchanged)


@dataclass
class Program:
    source: str
    chunks: list


def invalid(reason):
    raise YumiScriptError(f"invalid YumiScript bytecode: {reason}")


def encode_type(spec):
    if spec is None:
        return None
    if spec.name == "nominal":
        return [spec.name, list(spec.args)]
    return [spec.name, [encode_type(arg) for arg in spec.args]]


def decode_type(data, depth=0):
    if data is None:
        return None
    if depth >= 64 or type(data) is not list or len(data) != 2:
        invalid("malformed type")
    name, args = data
    if type(name) is not str or type(args) is not list:
        invalid("malformed type operands")
    if name == "nominal":
        if len(args) != 1 or not identifier(args[0]):
            invalid("malformed nominal type")
        return TypeSpec(name, tuple(args))
    if name == "union":
        if len(args) < 2:
            invalid("union needs at least two alternatives")
    elif name not in {*PRIMITIVES, *ARITY, "any"} or len(args) != ARITY.get(name, 0):
        invalid("unsupported type " + name)
    if None in args:
        invalid("missing inner type")
    return TypeSpec(name, tuple(decode_type(arg, depth + 1) for arg in args))


class Label:
    def __init__(self):
        self.address = None


@dataclass
class Loop:
    start: Label
    finish: Label
    depth: int


class Facts:
    """What a file says about places that take list[float] (YEP-0027): a call, an assignment or a result that writes a list there marks it, and only such a one"""

    def __init__(self, nodes):
        self.functions = {}      # name -> has one of that name a parameter or a field that takes list[float]?
        self.variables = set()   # names that hold values
        self.lists = set()       # variables that take list[float]
        self.library = set()     # names of modules of the library
        self.walk(nodes)

    def callee(self, name, specs):
        self.functions[name] = self.functions.get(name, False) or any(takes_floats(spec) for spec in specs)

    def walk(self, x):
        if isinstance(x, (list, tuple)):
            for item in x: self.walk(item)
        elif isinstance(x, dict):
            for item in x.values(): self.walk(item)
        elif isinstance(x, Node):
            k, a = x.kind, x.args
            if k in ("fn", "fn_defaults"):
                self.callee(a[0], a[1].values())
                self.variables.update(a[1])
            elif k == "lambda": self.variables.update(a[0])
            elif k == "record":
                self.callee(a[1], a[2].values())
                if a[4]: self.functions[a[1]] = True          # the fields of the parent may stand in another file
                for method in a[6]: self.variables.update(method[1])
            elif k == "declare":
                self.variables.add(a[0])
                if takes_floats(a[3]): self.lists.add(a[0])
            elif k == "for": self.variables.update([a[0], *a[3:]])
            elif k == "try" and a[1]: self.variables.add(a[1])
            elif k == "std_import": self.library.add(a[1])
            self.walk(a)

    def takes(self, callee):
        """may the function that is called here have a place for list[float]?"""
        if callee.kind == "name":
            name = callee.args[0]
            if name in self.variables: return True
            return self.functions.get(name, False)
        if callee.kind == "member":
            base, name = callee.args
            if base.kind == "name" and base.args[0] in self.library and base.args[0] not in self.variables: return False
            return name not in FUNCTION_NAMES
        return True


class Builder:
    def __init__(self, chunks, name, params, result, *, region=False, facts=None, spec=None):
        self.facts = facts
        self.spec = spec             # what the function promises to give
        self.chunks = chunks
        self.code = []
        self.depth = 0
        self.loops = []
        self.region = region
        self.index = len(chunks)
        chunks.append({"name": name, "params": params, "result": result, "code": self.code})

        if region:
            chunks[-1]["region"] = True

    def emit(self, op, arg, tok):
        self.code.append([op, arg, tok.line, tok.col])

    def written(self, nodes, token):
        """the lists and maps among the values on the stack that are written here: how deep they lie, [depth, shape] when there are lists or maps in them"""
        shaped = [(len(nodes) - i, written_shape(node)) for i, node in enumerate(nodes) if is_written(node)]
        deep = [[at, shape] if shape else at for at, shape in shaped]
        if deep: self.emit("WRITTEN", deep, token)

    def mark(self, label):
        label.address = len(self.code)

    def scoped(self, body, tok):
        self.emit("ENTER", None, tok)
        self.depth += 1
        self.statements(body)
        self.depth -= 1
        self.emit("LEAVE", None, tok)

    def statements(self, nodes):
        for node in nodes:
            self.statement(node)
            if node.kind in ("return", "break", "continue"):
                break

    def function(self, name, params, body, result, token, defaults=None):
        signature = [[key, encode_type(spec)] for key, spec in params.items()]
        child = Builder(self.chunks, name, signature, encode_type(result), facts=self.facts, spec=result)
        defaults = defaults or {}
        for index, (key, spec) in enumerate(signature):
            finish = Label()
            child.emit("PARAM", [index, finish, key in defaults], token)
            if key in defaults:
                child.expr(defaults[key])
                if takes_floats(params[key]): child.written([defaults[key]], token)
                child.emit("DECLARE", [key, False, spec], token)
            child.mark(finish)
        child.statements(body)
        child.emit("CONST", None, token)
        child.emit("RETURN", None, token)
        return child.index

    def closure(self, name, params, body, result, token, defaults=None):
        self.emit("CLOSURE", self.function(name, params, body, result, token, defaults), token)

    def record(self, arg, token):
        kind, name, fields, defaults, parent, interfaces, methods, own = arg
        compiled = []
        for field_name, spec in fields.items():
            value = defaults.get(field_name)
            chunk = None
            if value is not None:
                child = Builder(self.chunks, "<field default>", [], None, facts=self.facts)
                child.expr(value)
                if takes_floats(spec): child.written([value], token)
                child.emit("RETURN", None, token)
                chunk = child.index
            compiled.append([field_name, encode_type(spec), chunk])
        functions = []
        for key, params, optionals, result, body in methods:
            chunk = self.function(key, params, body, result, token, optionals) if body is not None else None
            spec = [[param, encode_type(annotation)] for param, annotation in params.items()]
            functions.append([key, spec, list(optionals), encode_type(result), chunk])
        held = []
        for key, mutable, annotation, value in own:
            child = Builder(self.chunks, "<field default>", [], None, facts=self.facts)
            child.expr(value)
            if takes_floats(annotation): child.written([value], token)
            child.emit("RETURN", None, token)
            held.append([key, mutable, encode_type(annotation), child.index])
        self.emit("RECORD", [kind, name, compiled, parent, interfaces, functions] + ([held] if held else []), token)


    def protected(self, body, token):
        if body is None:
            return None
        child = Builder(self.chunks, "<protected>", [], None, region=True, facts=self.facts, spec=self.spec)
        child.statements(body)
        child.emit("HALT", None, token)
        return child.index

    def statement(self, node):
        k, a, t = node.kind, node.args, node.token
        if k == "declare":
            self.expr(a[1])
            if takes_floats(a[3]): self.written([a[1]], t)
            self.emit("DECLARE", [a[0], a[2], encode_type(a[3])], t)
        elif k in ("std_import", "import", "pkg_import"):
            self.emit({"std_import":"STANDARD", "import":"FILE", "pkg_import":"PACKAGE"}[k], a[0], t)
            self.emit("DECLARE", [a[1], False, None], t)
        elif k == "index_assign":
            self.emit("MUTABLE", a[0], t)
            for key in a[1]:
                self.expr(key)
            self.expr(a[2])
            self.emit("UPDATE", [a[0], len(a[1])], t)
        elif k == "field_index_assign":
            # OBJECT.FIELD[KEYS] = VALUE: a copy of the field is changed and put back; everything is computed before the field is read
            self.emit("ENTER", None, t)
            self.expr(a[0])
            self.emit("CHECK_INSTANCE", None, t)
            parts = ["\x01o"] + ["\x01k%d" % i for i in range(len(a[2]))] + ["\x01v"]
            for i, name in enumerate(parts):
                if i:
                    self.expr((a[2] + [a[3]])[i - 1])
                self.emit("DECLARE", [name, False, None], t)
            self.emit("LOAD", "\x01o", t)
            self.emit("MEMBER", a[1], t)
            self.emit("DECLARE", ["\x01f", True, None], t)
            self.emit("MUTABLE", "\x01f", t)
            for name in parts[1:]:
                self.emit("LOAD", name, t)
            self.emit("UPDATE", ["\x01f", len(a[2])], t)
            self.emit("LOAD", "\x01o", t)
            self.emit("LOAD", "\x01f", t)
            self.emit("SET_MEMBER", a[1], t)
            self.emit("LEAVE", None, t)
        elif k == "assign":
            name, value = a
            if (value.kind == "binary" and value.args[0] == "+"
                    and value.args[1].kind == value.args[2].kind == "name"
                    and value.args[1].args[0] == name):
                _, left, right = value.args
                self.emit("ADD_STORE", [name, right.args[0], left.token.line, left.token.col,
                                        right.token.line, right.token.col, value.token.line,
                                        value.token.col], t)
            else:
                self.expr(value)
                if name in self.facts.lists: self.written([value], t)
                self.emit("STORE", name, t)
        elif k == "expr":
            self.expr(a[0])
            self.emit("DROP", None, t)
        elif k == "if":
            otherwise, finish = Label(), Label()
            self.expr(a[0])
            self.emit("JFALSE", otherwise, t)
            self.scoped(a[1], t)
            self.emit("JUMP", finish, t)
            self.mark(otherwise)
            if a[2]:
                self.scoped(a[2], t)
            self.mark(finish)
        elif k in ("for", "while"):
            start, finish, after = Label(), Label(), Label()
            if k == "for":
                self.expr(a[1])
                self.emit("ITER", True if len(a) > 3 else None, t)
            self.mark(start)
            self.loops.append(Loop(start, finish, self.depth))
            if k == "while":
                self.expr(a[0])
                self.emit("JFALSE", finish, t)
                self.scoped(a[1], t)
            else:
                self.emit("NEXT_BIND", [after, a[0], *a[3:]], t)
                self.depth += 1
                self.statements(a[2])
                self.depth -= 1
                self.emit("LEAVE", None, t)
            self.loops.pop()
            self.emit("JUMP", start, t)
            self.mark(finish)
            if k == "for":
                self.emit("DROP", None, t)
            self.mark(after)
        elif k == "record":
            self.record(a, t)
        elif k == "enum":
            self.emit("ENUM", list(a), t)
        elif k == "member_assign":
            self.expr(a[0])
            self.emit("CHECK_INSTANCE", None, t)
            self.expr(a[2])
            self.written([a[2]], t)
            self.emit("SET_MEMBER", a[1], t)
        elif k == "match":
            end = Label()
            self.expr(a[0])
            for pattern, body in a[1]:
                next_arm, fits = Label(), Label()
                patterns, condition = pattern.args if pattern.kind == "cases" else ([pattern], None)
                for i, pattern in enumerate(patterns):
                    other = next_arm if i == len(patterns) - 1 else Label()
                    self.emit("DUP", None, t)
                    if pattern.kind == "name" and pattern.args[0] in KINDS:
                        self.emit("KIND", pattern.args[0], pattern.token)
                    else:
                        self.expr(pattern)
                        self.emit("BINARY", "==" if pattern.kind == "literal" else "case", t)
                    self.emit("JFALSE", other, t)
                    if other is not next_arm:
                        self.emit("JUMP", fits, t)
                        self.mark(other)
                self.mark(fits)
                if condition is not None:
                    self.expr(condition)
                    self.emit("JFALSE", next_arm, t)
                self.emit("DROP", None, t)
                self.scoped(body, t)
                self.emit("JUMP", end, t)
                self.mark(next_arm)
            self.emit("DROP", None, t)
            self.scoped(a[2], t)
            self.mark(end)
        elif k == "try":
            body, name, handler, final = a
            loop = self.loops[-1] if self.loops else None
            targets = [loop.start, loop.finish, self.depth-loop.depth] if loop else None
            self.emit("TRY", [self.protected(body, t), name, self.protected(handler, t),
                              self.protected(final, t), targets], t)
        elif k == "throw":
            self.expr(a[0])
            self.emit("THROW", None, t)
        elif k in ("break", "continue"):
            if not self.loops:
                self.emit("SIGNAL", k, t)
                return
            loop = self.loops[-1]
            for _ in range(self.depth - loop.depth):
                self.emit("LEAVE", None, t)
            self.emit("JUMP", loop.start if k == "continue" else loop.finish, t)
        elif k in ("fn", "fn_defaults"):
            self.closure(a[0], a[1], a[2], a[3], t, a[4] if k == "fn_defaults" else None)
            self.emit("DECLARE", [a[0], False, None], t)
        elif k == "return":
            if a[0] is None:
                self.emit("CONST", None, t)
            else:
                self.expr(a[0])
                if takes_floats(self.spec): self.written([a[0]], t)
            self.emit("SIGNAL", "return", t) if self.region else self.emit("RETURN", None, t)
        else:
            raise YumiScriptError(f"bytecode backend: unsupported statement {k}", t)

    def expr(self, node):
        k, a, t = node.kind, node.args, node.token
        if k == "literal":
            self.emit("CONST", a[0], t)
        elif k == "lambda":
            self.closure("<lambda>", a[0], a[1], a[2], t, a[3])
        elif k == "template":
            for item in a[0]:
                if isinstance(item, str):
                    self.emit("CONST", item, t)
                else:
                    self.expr(item)
                    self.emit("TEXT", None, t)
            self.emit("JOIN", len(a[0]), t)
        elif k == "name":
            self.emit("LOAD", a[0], t)
        elif k in ("list", "tuple", "set"):
            for item in a[0]:
                self.expr(item)
            self.emit(k.upper(), len(a[0]), t)
        elif k == "map":
            self.emit("MAP", None, t)
            for key, value in a[0]:
                self.expr(key)
                self.expr(value)
                self.emit("PAIR", None, t)
        elif k == "member":
            self.expr(a[0])
            self.emit("MEMBER", a[1], t)
        elif k == "index":
            self.expr(a[0])
            self.expr(a[1])
            self.emit("INDEX", None, t)
        elif k in ("call", "named_call"):
            self.expr(a[0])
            self.emit("CHECK_CALL", None, t)
            for argument in a[1]:
                self.expr(argument)
            takes = self.facts.takes(a[0])
            if k == "call":
                if takes: self.written(a[1], t)
                self.emit("CALL", len(a[1]), t)
            else:
                self.emit("CHECK_NAMED", len(a[1]), t)
                for argument in a[2].values():
                    self.expr(argument)
                if takes: self.written([*a[1], *a[2].values()], t)
                self.emit("NAMED", [len(a[1]), list(a[2])], t)
        elif k == "choose":
            other, end = Label(), Label()
            self.expr(a[0])
            self.emit("JFALSE", other, t)
            self.expr(a[1])
            self.emit("JUMP", end, t)
            self.mark(other)
            self.expr(a[2])
            self.mark(end)
        elif k == "once":
            # a value that is computed once and read several times (docs/yep/YEP-0016-between.md)
            self.emit("ENTER", None, t)
            self.expr(a[1])
            self.emit("DECLARE", [a[0], False, None], t)
            self.expr(a[2])
            self.emit("LEAVE", None, t)
        elif k == "change":
            # docs/yep/YEP-0014-methods-of-values.md: a list or a map gets its changed copy, any other value the ordinary call
            hidden, call, store = a
            target, name = call.args[0].args
            hide = lambda word: Node("name", ("\x01" + word,), t)
            other, end = Label(), Label()
            self.emit("ENTER", None, t)
            self.statements(hidden)
            self.expr(Node("call", (hide("changes"), [target, Node("literal", (name,), t)]), t))
            self.emit("JFALSE", other, t)
            self.expr(Node("call", (hide("change"), [Node("literal", (name,), t), Node("list", (call.args[1],), t), target]), t))
            self.emit("DUP", None, t)
            self.expr(Node("literal", (0,), t))
            self.emit("INDEX", None, t)
            self.emit("DECLARE", ["\x01r", False, None], t)
            self.statements([store])
            self.expr(Node("literal", (1,), t))
            self.emit("INDEX", None, t)
            self.emit("JUMP", end, t)
            self.mark(other)
            self.expr(call)
            self.mark(end)
            self.emit("LEAVE", None, t)
        elif k == "super":
            self.emit("SUPER", a[0], t)
        elif k == "is":
            self.expr(a[0])
            self.emit("IS", encode_type(a[1]), t)
        elif k == "unary":
            self.expr(a[1])
            self.emit("UNARY", a[0], t)
        elif k == "binary":
            op, lhs, rhs = a
            if op in ("and", "or"):
                finish = Label()
                self.expr(lhs)
                self.emit("BOOL", None, t)
                self.emit("AND" if op == "and" else "OR", finish, t)
                self.expr(rhs)
                self.emit("BOOL", None, t)
                self.mark(finish)
            else:
                # Fold bounded small integer arithmetic only. Preserve raising
                # or expensive operations for the exact point of execution.
                if op in ("+", "-", "*") and lhs.kind == rhs.kind == "literal":
                    x, y = lhs.args[0], rhs.args[0]
                    if type(x) is int and type(y) is int and max(x.bit_length(), y.bit_length()) < 128:
                        self.emit("CONST", OPERATORS[op](x, y), t)
                        return
                self.expr(lhs)
                self.expr(rhs)
                self.emit("BINARY", op, t)
        else:
            raise YumiScriptError(f"bytecode backend: unsupported expression {k}", t)


def compile_source(source, filename=""):
    nodes = Parser(source, filename).program()
    entry = Builder([], "<main>", [], None, facts=Facts(nodes))
    entry.statements(nodes)
    entry.emit("HALT", None, nodes[-1].token if nodes else Token("EOF", None, 1, 1))
    def resolve(value):
        if isinstance(value, Label):
            return value.address
        if isinstance(value, list):
            return [resolve(item) for item in value]
        return value

    for chunk in entry.chunks:
        for insn in chunk["code"]:
            insn[1] = resolve(insn[1])
    program = Program(str(filename), entry.chunks)
    verify(program)
    return program


# consumed, produced. Variable arities and branching are handled separately.
EFFECTS = {
    "STANDARD": (0, 1), "FILE": (0, 1), "PACKAGE": (0, 1), "MEMBER": (1, 1), "MUTABLE": (0, 0), "CONST": (0, 1), "LOAD": (0, 1), "STORE": (1, 0), "DECLARE": (1, 0),
    "DROP": (1, 0), "UNARY": (1, 1), "BOOL": (1, 1), "BINARY": (2, 1),
    "TEXT": (1, 1), "INDEX": (2, 1), "MAP": (0, 1), "PAIR": (3, 1), "CLOSURE": (0, 1),
    "ADD_STORE": (0, 0), "RECORD": (0, 0), "ENUM": (0, 0), "DUP": (1, 2), "CHECK_INSTANCE": (1, 1), "SET_MEMBER": (2, 0),
    "CHECK_CALL": (1, 1), "ITER": (1, 1), "IS": (1, 1), "KIND": (1, 1), "SUPER": (0, 1), "ENTER": (0, 0), "LEAVE": (0, 0),
}
JUMPS = {"JUMP", "JFALSE", "NEXT", "AND", "OR"}
SPECIAL = {"HALT", "RETURN", "LIST", "TUPLE", "SET", "JOIN", "CALL", "UPDATE", "PARAM", "NAMED", "CHECK_NAMED", "WRITTEN", "TRY", "SIGNAL", "THROW", "NEXT_BIND"}


def valid_shape(shape):
    """what stands in WRITTEN about the lists and maps inside of one (contracts.written_shape)"""
    if type(shape) is bool: return True
    return (type(shape) is list and len(shape) % 2 == 1 and all(integer(at) for at in shape[:1] + shape[1::2]) and 0 <= shape[0] <= MAX_OPERAND
            and all(a < b for a, b in zip([-1] + shape[1::2], shape[1::2] + [shape[0]])) and all(valid_shape(inner) for inner in shape[2::2]))


def integer(x):
    return type(x) is int


def identifier(x):
    return type(x) is str and bool(x) and len(x) <= 8192


def identifiers(values):
    return type(values) is list and all(identifier(x) for x in values)


def validate_record(arg, chunks):
    if type(arg) is not list or len(arg) not in (6, 7):
        return False
    kind, name, fields, parent, interfaces, methods = arg[:6]
    if (kind not in ("class", "abstract", "struct", "interface") or not identifier(name)
            or not (parent is None or identifier(parent)) or not identifiers(interfaces)
            or type(fields) is not list or type(methods) is not list):
        return False
    def reference(ref):
        return ref is None or integer(ref) and 0 < ref < chunks
    if len(arg) == 7:
        if type(arg[6]) is not list or not arg[6]:
            return False
        for field in arg[6]:
            if type(field) is not list or len(field) != 4 or not identifier(field[0]) or type(field[1]) is not bool or field[3] is None or not reference(field[3]):
                return False
            decode_type(field[2])
    for field in fields:
        if type(field) is not list or len(field) != 3 or not identifier(field[0]) or not reference(field[2]):
            return False
        decode_type(field[1])
    for method in methods:
        if type(method) is not list or len(method) != 5:
            return False
        key, params, defaults, result, chunk = method
        if not identifier(key) or type(params) is not list or not identifiers(defaults) or not reference(chunk):
            return False
        for param in params:
            if type(param) is not list or len(param) != 2 or not identifier(param[0]):
                return False
            decode_type(param[1])
        decode_type(result)
    return True


def validate_operand(op, arg, size, chunks):
    if op == "ADD_STORE":
        return (type(arg) is list and len(arg) == 8 and all(identifier(x) for x in arg[:2])
                and all(integer(x) and x >= 1 for x in arg[2:]))
    if op == "NEXT_BIND":
        return (type(arg) is list and len(arg) in (2, 3) and integer(arg[0])
                and 0 <= arg[0] < size and all(identifier(x) for x in arg[1:]))
    if op == "ITER":
        return arg is None or arg is True
    if op == "RECORD":
        return validate_record(arg, chunks)
    if op == "ENUM":
        return type(arg) is list and len(arg) == 2 and identifier(arg[0]) and identifiers(arg[1])

    if op == "TRY":
        if type(arg) is not list or len(arg) != 5:
            return False
        body, name, handler, final, targets = arg
        return (integer(body) and 0 < body < chunks
                and (handler is not None or final is not None)
                and (name is None if handler is None else identifier(name))
                and all(x is None or integer(x) and 0 < x < chunks for x in (handler, final))
                and (targets is None or type(targets) is list and len(targets) == 3
                     and all(integer(x) and 0 <= x < size for x in targets[:2])
                     and integer(targets[2]) and targets[2] >= 0))
    if op == "SIGNAL":
        return arg in ("return", "break", "continue")
    if op == "PARAM":
        return (type(arg) is list and len(arg) == 3 and integer(arg[0]) and arg[0] >= 0
                and integer(arg[1]) and 0 <= arg[1] < size and type(arg[2]) is bool)
    if op == "NAMED":
        return (type(arg) is list and len(arg) == 2 and integer(arg[0]) and 0 <= arg[0] <= MAX_OPERAND
                and type(arg[1]) is list and all(identifier(k) for k in arg[1])
                and len(set(arg[1])) == len(arg[1]) <= MAX_OPERAND)

    if op == "WRITTEN":
        if type(arg) is not list or not arg: return False
        deep = [x[0] if type(x) is list and len(x) == 2 and x[1] is not False and valid_shape(x[1]) else x for x in arg]
        return all(integer(at) and 1 <= at <= MAX_OPERAND for at in deep) and all(a > b for a, b in zip(deep, deep[1:]))
    if op in JUMPS:
        return integer(arg) and 0 <= arg < size
    if op in ("LIST", "TUPLE", "SET", "JOIN", "CALL", "CHECK_NAMED"):
        return integer(arg) and 0 <= arg <= MAX_OPERAND
    if op == "CLOSURE":
        return integer(arg) and 0 < arg < chunks
    if op == "CONST":
        return arg is None or type(arg) in (str, bool, int) or type(arg) is float and math.isfinite(arg)
    if op == "UPDATE":
        return type(arg) is list and len(arg) == 2 and identifier(arg[0]) and integer(arg[1]) and 1 <= arg[1] <= MAX_OPERAND
    if op in ("LOAD", "STORE", "MUTABLE", "STANDARD", "MEMBER", "FILE", "PACKAGE", "SET_MEMBER"):
        return identifier(arg)
    if op == "DECLARE":
        if type(arg) is not list or len(arg) != 3 or not identifier(arg[0]) or type(arg[1]) is not bool:
            return False
        decode_type(arg[2])
        return True
    if op == "BINARY":
        return type(arg) is str and arg in OPERATORS
    if op == "IS":
        return decode_type(arg) is not None
    if op == "SUPER":
        return identifier(arg)
    if op == "KIND":
        return type(arg) is str and arg in KINDS
    if op == "UNARY":
        return arg in ("+", "-", "!", "not")
    return arg is None


def verify(program):
    if type(program) is not Program or type(program.source) is not str:
        invalid("invalid header")
    chunks = program.chunks
    if type(chunks) is not list or not 1 <= len(chunks) <= MAX_CHUNKS:
        invalid("invalid chunk table")
    total = 0
    for index, chunk in enumerate(chunks):
        if type(chunk) is not dict or set(chunk) - {"region"} != {"name", "params", "result", "code"}:
            invalid("invalid chunk")
        if "region" in chunk and (chunk["region"] is not True or index == 0):
            invalid("invalid protected chunk")
        region = chunk.get("region", False)
        if region and (chunk["params"] or chunk["result"] is not None):
            invalid("invalid chunk")
        if not identifier(chunk["name"]) or type(chunk["params"]) is not list:
            invalid("invalid signature")
        seen = set()
        for param in chunk["params"]:
            if type(param) is not list or len(param) != 2 or not identifier(param[0]) or param[0] in seen:
                invalid("invalid parameter")
            seen.add(param[0])
            decode_type(param[1])
        decode_type(chunk["result"])
        if index == 0 and (seen or chunk["result"] is not None):
            invalid("invalid main signature")
        code = chunk["code"]
        if type(code) is not list or not code:
            invalid("empty code")
        total += len(code)
        if total > MAX_INSNS:
            invalid("instruction limit exceeded")
        for insn in code:
            if type(insn) is not list or len(insn) != 4:
                invalid("malformed instruction")
            op, arg, line, col = insn
            if type(op) is not str or (op not in EFFECTS and op not in JUMPS and op not in SPECIAL):
                invalid("unknown opcode")
            if not integer(line) or line < 1 or not integer(col) or col < 1:
                invalid("invalid source position")
            if not validate_operand(op, arg, len(code), len(chunks)):
                invalid("invalid operand for " + op)
            if op == "PARAM" and (index == 0 or arg[0] >= len(chunk["params"])):
                invalid("invalid parameter index")
            if op == "TRY":
                for ref in (arg[0], arg[2], arg[3]):
                    if ref is not None and (ref <= index or type(chunks[ref]) is not dict
                                            or chunks[ref].get("region") is not True):
                        invalid("invalid protected region reference")
            if op == "RECORD":
                for ref in [f[2] for f in arg[2]] + [m[4] for m in arg[5]]:
                    if ref is not None and (ref <= index or type(chunks[ref]) is not dict or chunks[ref].get("region")):
                        invalid("invalid record code reference")
            if op == "CLOSURE" and type(chunks[arg]) is dict and chunks[arg].get("region"):
                invalid("protected region is not callable")
            if (op == "HALT" and index != 0 and not region
                    or op == "RETURN" and (index == 0 or region)
                    or op == "SIGNAL" and not region):
                invalid("invalid terminator")
        verify_flow(code)


def verify_flow(code):
    states = {}
    pending = deque([(0, 0, 0)])
    while pending:
        i, height, scopes = pending.popleft()
        if not 0 <= i < len(code):
            invalid("fallthrough outside code")
        if height < 0 or scopes < 0:
            invalid("stack or lexical scope underflow")
        if i in states:
            if states[i] != (height, scopes):
                invalid("inconsistent join")
            continue
        states[i] = (height, scopes)
        op, arg, _, _ = code[i]
        if op == "HALT":
            if height or scopes:
                invalid("unbalanced exit")
            continue
        if op in ("RETURN", "THROW", "SIGNAL"):
            if height < 1 and (op != "SIGNAL" or arg == "return"):
                invalid("missing return value")
            continue
        if op in JUMPS:
            if op == "JUMP":
                pending.append((arg, height, scopes))
                continue
            if height < 1:
                invalid("branch stack underflow")
            jump_delta = 0 if op in ("AND", "OR") else -1
            pending.append((arg, height + jump_delta, scopes))
            delta = 1 if op == "NEXT" else -1
            pending.append((i + 1, height + delta, scopes))
            continue
        if op == "NEXT_BIND":
            if height < 1:
                invalid("iterator stack underflow")
            pending.append((arg[0], height-1, scopes))
            pending.append((i+1, height, scopes+1))
            continue
        if op == "TRY":
            if arg[4]:
                start, finish, leave = arg[4]
                pending.append((start, height, scopes-leave))
                pending.append((finish, height, scopes-leave))
            pending.append((i+1, height, scopes))
            continue
        if op == "PARAM":
            pending.append((arg[1], height, scopes))
            if arg[2]:
                pending.append((i + 1, height, scopes))
            continue
        if op == "NAMED":
            consumed, produced = arg[0] + len(arg[1]) + 1, 1
        elif op == "CHECK_NAMED":
            consumed = produced = arg + 1
        elif op == "WRITTEN":
            consumed = produced = arg[0] if integer(arg[0]) else arg[0][0]
        elif op == "UPDATE":
            consumed, produced = arg[1] + 1, 0
        elif op in ("CALL", "JOIN", "LIST", "TUPLE", "SET"):
            consumed, produced = arg + (op == "CALL"), 1
        else:
            consumed, produced = EFFECTS[op]
        if height < consumed:
            invalid("operand stack underflow")
        pending.append((i + 1, height - consumed + produced,
                        scopes + (op == "ENTER") - (op == "LEAVE")))


def dumps(program):
    verify(program)
    try:
        payload = json.dumps([program.source, program.chunks], separators=(",", ":"), allow_nan=False)
    except (ValueError, RecursionError) as exc:
        invalid(str(exc))
    blob = MAGIC + payload.encode("ascii")
    if len(blob) > MAX_BYTES:
        invalid("file too large")
    return blob


def loads(data):
    if type(data) is not bytes or len(data) > MAX_BYTES or not data.startswith((MAGIC, MAGIC_V2, MAGIC_V1)):
        invalid("invalid magic, version or size")
    try:
        body = json.loads(data[len(MAGIC):].decode("utf-8"))
        if type(body) is not list or len(body) != 2:
            invalid("invalid payload")
        program = Program(*body)
        verify(program)
        return program
    except (UnicodeError, ValueError, RecursionError) as exc:
        invalid(str(exc))


def disassemble(program):
    verify(program)
    lines = []
    for index, chunk in enumerate(program.chunks):
        lines.append(f"[{index}] {chunk['name']}")
        for i, (op, arg, line, col) in enumerate(chunk["code"]):
            lines.append(f"  {i:04d} {op:12} {arg!r:22} {line}:{col}")
    return "\n".join(lines)


@dataclass(eq=False)
class ObjectWalk:
    """The iterator of `for x in OBJECT`; `asked`: its next() is running or has just returned."""
    value: object
    asked: bool = False
    at: int = 0          # rounds so far


class PairWalk:
    """The iterator of `for a, b in ...` (ITER with the argument true) over anything but an object."""
    def __init__(self, value):
        self.pairs = pairs_of(value)

    def __next__(self):
        return next(self.pairs)


def bind_round(env, names, value):
    """the scope of one round; names: [what] or [what, where]"""
    scope = Env(env)
    if len(names) > 1:
        where, value = value
        scope.define(names[1], where)
    scope.define(names[0], value)
    return scope


@dataclass(eq=False)
class Closure:
    program: Program
    index: int
    scope: Env
    limits: tuple = (1_000_000, 5000)

    def __call__(self, *args, **kwargs):
        budget, depth = active_vm.get() or (Budget(*self.limits), 0)
        return interpret(call_frame(self, args, kwargs), budget, depth)


Closure.__name__ = "Function"        # every machine calls it so in an error


active_vm = ContextVar("active_vm", default=None)


class VMRecord(RecordType):
    def __init__(self, program, limits, *args):
        self.program, self.limits = program, limits
        super().__init__(*args)

    def evaluate_default(self, default, scope):
        budget, depth = active_vm.get() or (Budget(*self.limits), 0)
        return interpret(Frame(self.program, default, scope, default=True), budget, depth)

    def bind_method(self, name, params, defaults, result, body, scope):
        return Closure(self.program, body, scope, self.limits)


VMRecord.__name__ = "Function"        # every machine calls it so in an error


@dataclass
class Frame:
    program: Program
    index: int
    env: Env
    ip: int = 0
    stack: list = field(default_factory=list)
    arguments: dict = field(default_factory=dict)
    call_site: Token = None
    result_env: Env = None
    default: bool = False        # the default value of a field: worked out, not called

    def __post_init__(self):
        self.chunk = self.program.chunks[self.index]
        self.code = self.chunk["code"]


def call_frame(fun, args, kwargs, token=None):
    chunk = fun.program.chunks[fun.index]
    scope = Env(fun.scope)
    values = match_arguments(chunk["name"], dict(chunk["params"]), args, kwargs)
    if chunk["params"] and chunk["code"][0][0] != "PARAM":
        for name, spec in chunk["params"]:
            if name not in values:
                raise YumiScriptError(f"{chunk['name']}: missing argument {name}")
            scope.define(name, values[name], annotation=decode_type(spec))
    return Frame(fun.program, fun.index, scope, arguments=values, call_site=token, result_env=fun.scope)



def pop_many(stack, n):
    if n == 0:
        return []
    items = stack[-n:]
    del stack[-n:]
    return items


NO_LIMIT = 1 << 62      # more steps than a program can make


def run_program(program, env=None, *, max_steps=NO_LIMIT, max_frames=5000,
                entry_path=None):
    verify(program)
    if not integer(max_steps) or max_steps < 1 or not integer(max_frames) or max_frames < 1:
        raise YumiScriptError("VM limits must be positive integers")
    if entry_path is None and Path(program.source).is_absolute():
        entry_path = Path(program.source)
    path = Path(entry_path).resolve() if entry_path is not None else None
    if path and entry_path is not None:
        program = Program(str(path), program.chunks)
    if env is None:
        env = root(directory=path.parent) if path else root()
    budget = Budget(max_steps, max_frames)
    try:
        if path:
            with env.loader.loading(path):
                return interpret(Frame(program, 0, env), budget)
        return interpret(Frame(program, 0, env), budget)
    except (Break, Continue, Return):
        invalid("control signal escaped its region")


@dataclass
class Budget:
    remaining: int
    max_frames: int

    def __post_init__(self):
        self.limits = self.remaining, self.max_frames


class LimitError(YumiScriptError):
    pass


def told_at_call(exc, frames):
    """a contract is told at the place of the call: the called function counts as closed"""
    frame = frames[-1]
    if frame.call_site is not None:
        frames.pop()
    return YumiScriptError(exc.detail, frame.call_site)


def note_calls(exc, frames):
    """the calls that were open (docs/yep/YEP-0024-who-called.md); a region of `try` and a file are run, not called"""
    for frame in reversed(frames):
        if frame.index != 0 and not frame.chunk.get("region") and not frame.default:
            exc.calls.append([frame.chunk["name"], frame.call_site])


def interpret(entry, budget, depth=0):
    frames = [entry]
    if depth >= budget.max_frames:
        raise LimitError("VM call frame limit exceeded")
    while frames:
        frame = frames[-1]
        op, arg, line, col = frame.code[frame.ip]
        frame.ip += 1
        s = frame.stack
        try:
            if budget.remaining == 0:
                raise LimitError("VM instruction limit exceeded")
            budget.remaining -= 1
            if op == "HALT":
                return entry.env
            if op == "NEXT_BIND" and isinstance(s[-1], ObjectWalk):
                # `for` over an object: first its `next` is called, with this instruction as the place it returns to; then the result is on the stack above the walk (see below)
                s[-1].asked = True
                s.append(member_value(s[-1].value, "next", None))
                frame.ip -= 1
                op, arg = "CALL", 0
            if op == "CONST":
                s.append(arg)
            elif op == "LOAD":
                s.append(frame.env.get(arg))
            elif op == "STANDARD":
                s.append(frame.env.loader.load_std(arg))
            elif op in ("FILE", "PACKAGE"):
                def runner(source, scope, *, filename):
                    if depth + len(frames) >= budget.max_frames:
                        raise LimitError("VM call frame limit exceeded")
                    module = compile_source(source, filename)
                    return interpret(Frame(module, 0, scope), budget, depth + len(frames))

                loader = frame.env.loader
                if op == "FILE":
                    module = loader.load(arg, frame.env.directory, runner=runner, backend="vm")
                else:
                    module = loader.load_package(arg, frame.env.directory, runner=runner, backend="vm")
                s.append(module)
            elif op == "MEMBER":
                s[-1] = member_value(s[-1], arg, frame.env.owner)
                if frame.code[frame.ip][0] != "CHECK_CALL": not_called(s[-1])
            elif op == "ENUM":
                frame.env.define(arg[0], EnumType(*arg))
            elif op == "RECORD":
                kind, name, fields, parent, interfaces, methods = arg[:6]
                own = [(key, mutable, decode_type(annotation), chunk) for key, mutable, annotation, chunk in (arg[6] if len(arg) > 6 else ())]
                base = frame.env.get(parent) if parent else None
                contracts = [frame.env.get(key) for key in interfaces]
                specs = {key: decode_type(spec) for key, spec, _ in fields}
                defaults = {key: ref for key, _, ref in fields if ref is not None}
                compiled = [(key, {p: decode_type(t) for p,t in params}, dict.fromkeys(optional),
                             decode_type(result), idx) for key,params,optional,result,idx in methods]
                frame.env.define(name, VMRecord(frame.program, budget.limits, kind, name, specs,
                                                defaults, base, contracts, compiled, frame.env, own))
            elif op == "DUP":
                s.append(s[-1])
            elif op == "CHECK_INSTANCE":
                if not isinstance(s[-1], Instance):
                    raise YumiScriptError("field assignment requires an object")
            elif op == "SET_MEMBER":
                value = s.pop()
                receiver = s.pop()
                if not isinstance(receiver, Instance):
                    raise YumiScriptError("field assignment requires an object")
                receiver.set(arg, value, frame.env.owner)
            elif op == "MUTABLE":
                if not frame.env.find(arg).mutable:
                    raise YumiScriptError(f"{arg} is immutable; declare with var to reassign")
            elif op == "UPDATE":
                name, count = arg
                value = s.pop()
                keys = pop_many(s, count)
                frame.env.set(name, replaced(frame.env.get(name), keys, value))
            elif op == "ADD_STORE":
                name, rhs, ll, lc, rl, rc, bl, bc = arg
                current = frame.env
                direct = current.parent
                # Hot loop scope: a local induction variable and accumulator one level up.
                # Generic path keeps name lookup and type/mutability checks.
                if (direct is not None and name not in current.values
                        and (local := current.values.get(rhs)) is not None
                        and (binding := direct.values.get(name)) is not None
                        and binding.mutable and binding.annotation is None
                        and type(binding.value) is type(local.value) is int):
                    binding.value += local.value
                else:
                    pos = (ll, lc)
                    try:
                        left = current.get(name)
                        pos = (rl, rc)
                        right = current.get(rhs)
                        pos = (bl, bc)
                        value = OPERATORS['+'](left, right)
                    except (YumiScriptError, TypeError, ArithmeticError, ValueError) as exc:
                        detail = exc.detail if isinstance(exc, YumiScriptError) else _legacy_text(str(exc))
                        raise YumiScriptError(detail, Token("", None, *pos, frame.program.source)) from None
                    current.set(name, value)
            elif op == "WRITTEN":
                for x in arg:
                    deep, shape = x if type(x) is list else (x, False)
                    if type(s[-deep]) in (list, dict): s[-deep] = Written(s[-deep], shape)
            elif op == "STORE":
                frame.env.set(arg, s.pop())
            elif op == "DECLARE":
                frame.env.define(arg[0], s.pop(), arg[1], decode_type(arg[2]))
            elif op == "ENTER":
                frame.env = Env(frame.env)
            elif op == "LEAVE":
                frame.env = frame.env.parent
            elif op == "DROP":
                s.pop()
            elif op == "TEXT":
                s[-1] = display(s[-1])
            elif op == "JOIN":
                s.append("".join(pop_many(s, arg)))
            elif op == "LIST":
                s.append(pop_many(s, arg))
            elif op == "TUPLE":
                s.append(tuple(pop_many(s, arg)))
            elif op == "SET":
                s.append(OrderedSet(pop_many(s, arg)))
            elif op == "MAP":
                s.append({})
            elif op == "PAIR":
                value, key = s.pop(), s.pop()
                s[-1][key] = value
            elif op == "INDEX":
                key, value = s.pop(), s.pop()
                s.append(value[key])
            elif op == "UNARY":
                value = s.pop()
                s.append(+value if arg == "+" else -value if arg == "-" else not value)
            elif op == "IS":
                s[-1] = decode_type(arg).accepts(s[-1], frame.env.get)
            elif op == "SUPER":
                if frame.env.owner is None or frame.env.owner.base is None:
                    raise YumiScriptError("super stands outside of a method")
                s.append(above(frame.env, arg))
            elif op == "KIND":
                s[-1] = of_kind(s[-1], arg, frame.env)
            elif op == "BOOL":
                s[-1] = bool(s[-1])
            elif op == "BINARY":
                rhs, lhs = s.pop(), s.pop()
                s.append(OPERATORS[arg](lhs, rhs))
            elif op == "JUMP":
                frame.ip = arg
            elif op == "JFALSE":
                if not s.pop():
                    frame.ip = arg
            elif op in ("AND", "OR"):
                if bool(s[-1]) == (op == "OR"):
                    frame.ip = arg
                else:
                    s.pop()
            elif op == "ITER":
                s[-1] = ObjectWalk(s[-1]) if has_next(s[-1]) else PairWalk(s[-1]) if arg else iter(items_of(s[-1]))
            elif op == "NEXT_BIND" and len(s) > 1 and isinstance(s[-2], ObjectWalk) and s[-2].asked:
                item, walk = s.pop(), s[-1]
                walk.asked = False
                item = next_of(walk.value, item)
                if item is None:
                    s.pop()
                    frame.ip = arg[0]
                else:
                    frame.env = bind_round(frame.env, arg[1:], (walk.at, item) if len(arg) > 2 else item)
                    walk.at += 1
            elif op == "NEXT_BIND":
                if isinstance(s[-1], PairWalk) != (len(arg) > 2):
                    raise YumiScriptError("invalid bytecode: NEXT_BIND does not fit its iterator")
                try:
                    value = next(s[-1])
                except StopIteration:
                    s.pop()
                    frame.ip = arg[0]
                else:
                    frame.env = bind_round(frame.env, arg[1:], value)
            elif op == "NEXT":
                try:
                    value = next(s[-1])
                except StopIteration:
                    s.pop()
                    frame.ip = arg
                else:
                    s.append(value)
            elif op == "CLOSURE":
                s.append(Closure(frame.program, arg, frame.env, budget.limits))
            elif op == "CHECK_CALL":
                if not isinstance(s[-1], Closure) and not callable(s[-1]):
                    raise YumiScriptError("value is not callable")
            elif op == "CHECK_NAMED":
                if not isinstance(s[-arg - 1], (Closure, RecordType, Method)) and s[-arg - 1] is not print_values and not getattr(s[-arg - 1], "yumiscript_names", False):
                    raise YumiScriptError("named arguments require a YumiScript function")
            elif op == "PARAM":
                name, spec = frame.chunk["params"][arg[0]]
                try:
                    if name in frame.arguments:
                        frame.env.define(name, frame.arguments[name], annotation=decode_type(spec))
                        frame.ip = arg[1]
                    elif not arg[2]:
                        raise YumiScriptError(f"{frame.chunk['name']}: missing argument {name}")
                except YumiScriptError as exc:
                    raise told_at_call(exc, frames) from None
            elif op in ("CALL", "NAMED"):
                kwargs = dict(zip(arg[1], pop_many(s, len(arg[1])))) if op == "NAMED" else {}
                args = pop_many(s, arg[0] if op == "NAMED" else arg)
                fun = s.pop()
                if isinstance(fun, Closure):
                    if depth + len(frames) >= budget.max_frames:
                        raise LimitError("VM call frame limit exceeded")
                    site = Token("", None, line, col, frame.program.source)
                    frames.append(call_frame(fun, args, kwargs, site))
                else:
                    if kwargs and not takes_names(fun, kwargs):
                        raise YumiScriptError("named arguments require a YumiScript function")
                    if not isinstance(fun, RecordType):
                        args = [plain(x) for x in args]
                        kwargs = {key: plain(x) for key, x in kwargs.items()}
                    context = active_vm.set((budget, depth + len(frames)))
                    try:
                        s.append(fun(*args, **kwargs))
                    finally:
                        active_vm.reset(context)
            elif op == "THROW":
                raise Thrown(s.pop(), Token("", None, line, col, frame.program.source))
            elif op == "SIGNAL":
                if arg == "return":
                    raise Return(s.pop())
                raise Break() if arg == "break" else Continue()
            elif op == "TRY":
                body, name, handler, final, targets = arg

                def region(index, error=None):
                    scope = Env(frame.env)
                    if error is not None:
                        scope.define(name, error.value if isinstance(error, Thrown) else str(error))
                    interpret(Frame(frame.program, index, scope), budget, depth + len(frames))

                try:
                    try:
                        region(body)
                    except YumiScriptError as exc:
                        if handler is None or isinstance(exc, LimitError):
                            raise
                        region(handler, exc)
                    finally:
                        if final is not None and budget.remaining:
                            region(final)
                except (Break, Continue) as signal:
                    if targets is None:
                        raise
                    start, finish, leave = targets
                    for _ in range(leave):
                        frame.env = frame.env.parent
                    frame.ip = finish if isinstance(signal, Break) else start
                except Return as signal:
                    if frame.chunk.get("region"):
                        raise
                    s.append(signal.value)
                    op = "RETURN"
            if op == "RETURN":
                value = s.pop()
                try:
                    if not frame.default:         # (what a field takes is asked where it is made)
                        value = check(decode_type(frame.chunk["result"]), value, frame.chunk["name"] + " return", frame.result_env or frame.env)
                except YumiScriptError as exc:
                    raise told_at_call(exc, frames) from None
                frames.pop()
                if not frames:
                    return value
                frames[-1].stack.append(value)
        except YumiScriptError as exc:
            here = Token("", None, line, col, frame.program.source)
            called_at(exc, here)
            if exc.token is not None:
                note_calls(exc, frames)
                raise
            exc = type(exc)(exc.detail, here)
            note_calls(exc, frames)
            raise exc from None
        except (TypeError, ValueError, KeyError, IndexError, ArithmeticError, EOFError, RecursionError) as exc:
            failure = YumiScriptError(_missing_key_text(exc) if isinstance(exc, KeyError) else _legacy_text(str(exc)) or "end of input", Token("", None, line, col, frame.program.source))
            note_calls(failure, frames)
            raise failure from None

"""Runtime contracts for optional YumiScript annotations."""
from dataclasses import dataclass

PRIMITIVES = {"int": int, "float": float, "str": str, "bool": bool,
              "null": type(None)}
ARITY = {"list": 1, "map": 2, "tuple": 1, "set": 1}


@dataclass(frozen=True)
class TypeSpec:
    name: str
    args: tuple = ()

    def __str__(self):
        if self.name == "nominal":
            return self.args[0]
        if self.name == "union":
            return " | ".join(map(str, self.args))
        if not self.args:
            return self.name
        return f"{self.name}[{', '.join(map(str, self.args))}]"

    def accepts(self, value, resolve=None):
        if self.name == "nominal":
            return resolve is not None and isinstance(value, NominalValue) and value.belongs_to(resolve(self.args[0]))
        if self.name == "union":
            return any(member.accepts(value, resolve) for member in self.args)
        if self.name == "any":
            return True
        if self.name == "list":
            return isinstance(value, list) and all(self.args[0].accepts(x, resolve) for x in value)
        if self.name in ("tuple", "set"):
            kind = tuple if self.name == "tuple" else frozenset
            return (type(value) is kind or kind is frozenset and isinstance(value, kind)) and all(self.args[0].accepts(x, resolve) for x in value)
        if self.name == "map":
            key, item = self.args
            return isinstance(value, dict) and all(
                key.accepts(k, resolve) and item.accepts(v, resolve) for k, v in value.items()
            )
        return type(value) is PRIMITIVES[self.name]


class Written:
    """a list or a map that is written at the place that takes it: `f([1, 2])`.  It lives until that place has looked at it (docs/yep/YEP-0027-whole-number-for-a-float.md)"""

    __slots__ = ("value", "shape")

    def __init__(self, value, shape):
        self.value, self.shape = value, shape


def plain(value):
    return value.value if type(value) is Written else value


CLOSED = ("literal", "template", "lambda", "tuple", "set", "unary")


def written_items(node):
    return node.args[0] if node.kind == "list" else [item for _, item in node.args[0]]


def is_written(node):
    """a list or a map literal in which a whole number may stand, also deeper inside"""
    if node.kind not in ("list", "map"): return False
    return any(type(item.args[0]) is int if item.kind == "literal" else is_written(item) if item.kind in ("list", "map")
               else item.kind not in ("tuple", "set", "template", "lambda") for item in written_items(node))


def written_shape(node):
    """which of the lists and maps inside of a literal are written there too: False none is there, True all that are there, else [number of items, place, its shape, place, its
    shape, ...] (the others are values that existed before, and those are never converted)"""
    items = written_items(node)
    inside = [(at, item) for at, item in enumerate(items) if item.kind in ("list", "map")]
    if not inside: return False
    if closed(node): return True
    return [len(items)] + [x for at, item in inside for x in (at, written_shape(item))]


def closed(node):
    return all(closed(item) for item in written_items(node)) if node.kind in ("list", "map") else node.kind in CLOSED


def shapes(shape, count):
    """the shape of every item, None for one that is not written there"""
    if shape is True: return [True] * count
    out = [None] * count
    # (a key that is written twice: the places are not those of the text any more)
    if shape and shape[0] == count:
        for at, inner in zip(shape[1::2], shape[2::2]): out[at] = inner
    return out


class NotExact(Exception):
    """a whole number that no float holds"""


def wants_float(spec):
    return spec.name == "float" or spec.name == "union" and any(member.name == "float" for member in spec.args)


def takes_floats(spec):
    """is it list[float], map[str, float], or a list or a map of those (or that or something else)?"""
    if spec is None: return False
    if spec.name == "union": return any(takes_floats(member) for member in spec.args)
    return spec.name in ("list", "map") and (wants_float(spec.args[-1]) or takes_floats(spec.args[-1]))


def as_float(value):
    """the float of the same value"""
    try: near = float(value)
    except OverflowError: raise NotExact(value) from None
    if int(near) != value: raise NotExact(value)
    return near


def taken(spec, value, resolve=None, shape=None):
    """(does the place take the value?, what it takes).  YEP-0027: a place that says `float` makes one of a whole number, and nothing else is converted.  `shape`: of a list or a
    map that is written there (written_shape)"""
    if spec.accepts(value, resolve): return True, value
    if type(value) is int and wants_float(spec): return True, as_float(value)
    if shape is not None and takes_floats(spec):
        for member in spec.args if spec.name == "union" else (spec,):
            if not takes_floats(member) or type(value) is not (list if member.name == "list" else dict): continue
            if type(value) is dict and not all(member.args[0].accepts(key, resolve) for key in value): continue
            items = [taken(member.args[-1], item, resolve, inner)
                     for item, inner in zip(value.values() if type(value) is dict else value, shapes(shape, len(value)))]
            if all(fits for fits, _ in items):
                made = [item for _, item in items]
                return True, dict(zip(value, made)) if type(value) is dict else made
    return False, value


class OrderedSet(frozenset):
    """a set of a program: a loop meets whole numbers from the smallest on, anything else in the order in which it was added, as in built programs (docs/yep/YEP-0032-sets-everywhere.md)"""

    def __new__(cls, items=()):
        items = tuple(dict.fromkeys(items))
        made = super().__new__(cls, items)
        made.added = items              # what is made of this set goes on from the order in which it was filled
        made.items = tuple(sorted(items)) if all(type(x) is int for x in items) else items
        return made

    def __iter__(self): return iter(self.items)
    def __reduce__(self): return OrderedSet, (self.added,)
    def __sub__(self, other): return OrderedSet(x for x in self.added if x not in other) if isinstance(other, frozenset) else NotImplemented
    def union(self, other): return OrderedSet(list(self.added) + list(other))
    def intersection(self, other):
        other = tuple(other)
        for x in other: hash(x)
        return OrderedSet(x for x in other if x in self)


OrderedSet.__name__ = 'frozenset'           # what the errors call it


def set_method(name):
    def call(a, *others):
        if not isinstance(a, frozenset): return getattr(frozenset, name)(a, *others)          # its own error
        for b in others: a = getattr(OrderedSet, name)(a, b)
        return a
    return call


class NominalValue:
    """Marker for values created by YumiScript nominal type declarations."""

    def belongs_to(self, declaration):
        raise NotImplementedError

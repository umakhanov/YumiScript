from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
import operator
import re
import unicodedata

from . import methods
from .frontend import YumiScriptError, Parser, std_names
from .contracts import ARITY, NominalValue, NotExact, OrderedSet, TypeSpec, Written, is_written, plain, taken, written_shape
from .buffers import Buffer
from .version import SOURCE_SUFFIX


def check(annotation, value, name, env=None):
    """what the place takes: the value, or the float of a whole number (YEP-0027)"""
    shape = value.shape if type(value) is Written else None
    value = plain(value)
    if not annotation: return value
    try: fits, value = taken(annotation, value, env.get if env is not None else None, shape)
    except NotExact as problem: raise YumiScriptError(f'{name}: {problem.args[0]} does not fit exactly into a float; float(...) rounds it') from None
    if fits: return value
    actual = 'null' if value is None else _OF_PYTHON.get(type(value).__name__, type(value).__name__)
    raise YumiScriptError(f'{name} expects {annotation}, incompatible value of type {actual}')


def evaluate_written(node, env):
    value = evaluate(node, env)
    return Written(value, written_shape(node)) if is_written(node) else value


@dataclass
class Binding:
    value: object
    mutable: bool
    annotation: object


class Env:
    def __init__(self, parent=None, *, loader=None, directory=None):
        self.parent = parent
        self.owner = parent.owner if parent else None
        self.values = {}
        self.replaceable = ()     # built-in functions that a file may have a name of its own for (`var sum = 0`), as in every other executor
        self.loader = loader if loader is not None else (parent.loader if parent else Loader())
        self.directory = directory if directory is not None else (parent.directory if parent else Path.cwd())
    def define(self,name,value,mutable=False,annotation=None):
        if name in self.values and name not in self.replaceable: raise YumiScriptError(f'{name} already declared in this scope')
        self.replaceable = tuple(n for n in self.replaceable if n != name)
        value = check(annotation, value, name, self)
        self.values[name]=Binding(value,mutable,annotation)
    def find(self,name):
        if name in self.values: return self.values[name]
        if self.parent: return self.parent.find(name)
        raise YumiScriptError(f'unknown name: {name}')
    def get(self,name):
        if '.' in name and name not in self.values: return self.of_module(*name.split('.'))
        return self.find(name).value
    def outermost(self):
        scope = self
        while scope.parent: scope = scope.parent
        return scope
    def of_module(self, alias, name):
        """ALIAS.NAME as a type: the import, also where a variable of the same name hides it"""
        scope = self
        while scope:
            found = scope.values.get(alias)
            if found is not None and isinstance(found.value, Module): return found.value.member(name)
            scope = scope.parent
        raise YumiScriptError(f'unknown name: {alias}')
    def set(self,name,value):
        binding=self.find(name)
        if not binding.mutable: raise YumiScriptError(f'{name} is immutable; declare with var to reassign')
        binding.value = check(binding.annotation, value, name, self)

class Return(Exception):
    def __init__(self,value): self.value=value
class Break(Exception): pass
class Continue(Exception): pass

def match_arguments(label, params, args, kwargs):
    if len(args) > len(params):
        raise YumiScriptError(f'{label} expects at most {len(params)} arguments')
    values = dict(zip(params, args))
    for name, value in kwargs.items():
        if name not in params:
            raise YumiScriptError(f'{label}: unknown argument {name}')
        if name in values:
            raise YumiScriptError(f'{label}: duplicate argument {name}')
        values[name] = value
    return values


def bind_arguments(label, params, defaults, args, kwargs, scope):
    values = match_arguments(label, params, args, kwargs)
    for name, annotation in params.items():
        if name in values:
            value = values[name]
        elif name in defaults:
            value = evaluate_written(defaults[name], scope)
        else:
            raise YumiScriptError(f'{label}: missing argument {name}')
        scope.define(name, value, annotation=annotation)


@dataclass(eq=False, repr=False)
class Function:
    name: str
    params: dict
    body: list
    env: Env
    result_type: object
    defaults: dict = field(default_factory=dict)

    def __repr__(self):
        # not the dataclass dump of the whole syntax tree (KL-38): the native runtime prints `<function>` too
        return '<function>'

    def __call__(self, *args, **kwargs):
        scope = Env(self.env)
        bind_arguments(self.name, self.params, self.defaults, args, kwargs, scope)
        try: run(self.body,scope)
        except Return as r: value = r.value
        except (Break,Continue): raise YumiScriptError('loop control outside a loop') from None
        except YumiScriptError as exc:
            exc.calls.append([self.name, None])
            raise
        else: value = None
        return check(self.result_type, value, f"{self.name} return", self.env)

def print_values(*values, end="\n"):
    print(*map(display, values), end=display(end))


def takes_names(function, names):
    """may the call have these named arguments?  Only functions of YumiScript and classes, and `end` for print"""
    return isinstance(function, (Function, RecordType, methods.Method)) or getattr(function, 'yumiscript_names', False) or function is print_values and list(names) == ["end"]


def display(x):
    if x is None: return 'null'
    if x is True: return 'true'
    if x is False: return 'false'
    if type(x) is tuple:
        return "(" + ", ".join(map(display, x)) + ("," if len(x) == 1 else "") + ")"
    if isinstance(x, frozenset):
        return "@{" + ", ".join(sorted(map(display, x))) + "}"
    if isinstance(x,list): return '['+', '.join(map(display,x))+']'
    if isinstance(x,dict): return '{'+', '.join(f'{display(k)}: {display(v)}' for k,v in x.items())+'}'
    if callable(x) and not isinstance(x, type):
        return '<function>'      # Python built-ins used as values (their repr has a memory address)
    return str(x)

def _ord(text):
    if not isinstance(text, str) or len(text) != 1:
        raise ValueError('ord() expects a string of exactly one character')
    return ord(text)


def _chr(code):
    if type(code) is not int:
        raise ValueError('chr() expects an integer')
    if not 0 <= code <= 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        raise ValueError('chr() argument is not a valid Unicode code point')
    return chr(code)


def _has_non_ascii_digit(text):
    return any(ord(c) > 127 and unicodedata.decimal(c, None) is not None for c in text)


_NO_ARGUMENT = object()


def _int(value=_NO_ARGUMENT, *rest):
    """`int()`: CPython's rules (surrounding Unicode whitespace, optional underscores) except that digits must be ASCII.

    CPython also accepts any Unicode decimal digit (`int("१२")` is 12); the Rust VM and the native runtime never did, and the language
    does not promise it, so text with a non-ASCII digit is the usual `invalid literal` error (LANGUAGE_SPEC.md, "Conversions")."""
    if value is _NO_ARGUMENT:
        return int()
    if type(value) is str and not value.isascii() and _has_non_ascii_digit(value):
        raise ValueError(f"invalid literal for int() with base {rest[0] if rest else 10}: {value!r}")
    return int(value, *rest)


def _float(value=_NO_ARGUMENT):
    """`float()`: CPython's rules (`inf`, `nan`, exponent, underscores, surrounding whitespace) with ASCII digits only (see `_int`)."""
    if value is _NO_ARGUMENT:
        return float()
    if type(value) is str and not value.isascii() and _has_non_ascii_digit(value):
        raise ValueError(f"could not convert string to float: {value!r}")
    return float(value)


def root(**options):
    e=Env(**options)
    for name,value in {'print':print_values, 'input':input, 'len':len,'range':range,'int':_int,'float':_float,'str':display,'abs':abs,'min':min,'max':max,'sum':sum,'round':round,'append':lambda xs,x: xs+[x],'ord':_ord,'chr':_chr,**methods.HIDDEN}.items(): e.define(name,value)
    e.replaceable = tuple(name for name in e.values if name[0] != '\x01' and name != 'print')
    return e

_UNHASHABLE = re.compile(r"cannot use '([^']+)' as a (?:dict key|set element)(?: \(unhashable type: '([^']+)'\))?")


# what a function that Python gives (len, print ...) is called in an error: every machine says Function
_OF_PYTHON = {'builtin_function_or_method': 'Function', 'function': 'Function', 'type': 'Function'}


def _legacy_text(text):
    text = re.sub(r"""(['"]|not )(builtin_function_or_method)\b|(['"])(function|type)(?=['"])|(not )(function|type)$""", lambda m: (m[1] or m[3] or m[5]) + 'Function', text)
    # Python 3.14 reworded a few built-in error texts; keep the older wording so every Python agrees.
    text = _UNHASHABLE.sub(lambda m: "unhashable type: '" + (m.group(2) or m.group(1)) + "'", text)
    if text.startswith('maximum recursion depth exceeded'):
        return 'maximum nesting or recursion depth exceeded'
    if text == 'zero to a negative power':
        return '0.0 cannot be raised to a negative power'
    # (CPython names a function of its own module sys here, which a program in YumiScript does not have)
    return text.replace('use sys.set_int_max_str_digits() to increase the limit', 'split the number into parts first')


def called_at(exc, token):
    """the innermost expression around a call that failed is the place of the call"""
    if exc.calls and exc.calls[-1][1] is None: exc.calls[-1][1] = token


def evaluate(n,e):
    try: return _evaluate(n,e)
    except YumiScriptError as exc:
        if exc.token:
            called_at(exc, n.token)
            raise
        raise YumiScriptError(exc.detail, n.token) from None
    except KeyError as exc:
        raise YumiScriptError(_missing_key_text(exc), n.token) from None
    except (TypeError,ValueError,IndexError,ZeroDivisionError,OverflowError,EOFError) as exc:
        raise YumiScriptError(_legacy_text(str(exc)) or 'end of input', n.token) from None


def _missing_key_text(exc):
    """The text of a missing-key error.  `str(KeyError(k))` is Python's `repr(k)`; for objects, enum values, functions, sets and tuples that is a
    dump of interpreter internals (with a memory address in it, so the text changed from run to run: KL-26).  Those keys are shown the way `print`
    shows them (`<T>`, `E.p`, `<function>`, `@{1}`, `(1, x)`), which is also what the native runtime says; every other key keeps Python's repr."""
    if exc.args and isinstance(exc.args[0], (Function, NominalValue, frozenset, tuple)):
        return display(exc.args[0])
    return _legacy_text(str(exc)) or 'end of input'

def _truediv(v, w):
    try: return operator.truediv(v, w)
    except ZeroDivisionError:
        # Python 3.14 merged the zero-division texts; keep the long-standing ones so every Python gives the same error.
        raise ZeroDivisionError('division by zero' if isinstance(v, int) and isinstance(w, int) else 'float division by zero') from None


def _pow(v, w):
    made = operator.pow(v, w)
    if type(made) is complex: raise ValueError("a negative number cannot be raised to a fraction")          # Python answers a complex number, YumiScript has none
    return made


def _mod(v, w):
    if isinstance(v, str): raise TypeError(f"unsupported operand type(s) for %: 'str' and '{type(w).__name__}'")          # not the filling of a pattern of Python
    try: return operator.mod(v, w)
    except ZeroDivisionError:
        raise ZeroDivisionError('integer modulo by zero' if isinstance(v, int) and isinstance(w, int) else 'float modulo by zero') from None


def _matches(value, pattern):
    """`match value { case pattern`: equal, or an object of the class that the pattern names, of a child of it or of a class that implements it
    (docs/yep/YEP-0023-match-by-class.md)"""
    if isinstance(pattern, (RecordType, EnumType)) and isinstance(value, NominalValue):
        return value.belongs_to(pattern)
    return value == pattern


KINDS = {'int', 'float', 'str', 'bool', 'list', 'map', 'set', 'tuple'}


def of_kind(value, name, e):
    """does `case int`, `case list` ... fit?  The type, unless the program gave the name to something of its own: then its value counts"""
    scope = e
    while scope.parent is not None:
        if name in scope.values: return _matches(value, e.get(name))
        scope = scope.parent
    return TypeSpec(name, (TypeSpec('any'),) * ARITY.get(name, 0)).accepts(value)


def _holds(collection, item):
    """`item in collection` (docs/yep/YEP-0008-in.md): an item of a list, tuple, set or range, a key of a map, a part of a text"""
    if isinstance(collection, str) and not isinstance(item, str):
        raise YumiScriptError('only text can be looked for in a text, not ' + type(item).__name__)
    if not isinstance(collection, (str, list, tuple, dict, frozenset, range)):
        raise YumiScriptError(f"'in' needs a list, a map, a set or a text, not {type(collection).__name__}")
    return item in collection


def _add(a, b):
    """`a + b`; of two maps a new one: the items of a, then the new ones of b, and b wins for a key of both (docs/yep/YEP-0028-join-maps.md)"""
    return {**a, **b} if type(a) is dict and type(b) is dict else a + b


OPERATORS = {'+':_add,'-':operator.sub,'*':operator.mul,'/':_truediv,'%':_mod,'**':_pow,'==':operator.eq,'!=':operator.ne,'<':operator.lt,'>':operator.gt,'<=':operator.le,'>=':operator.ge,'in':lambda x, xs: _holds(xs, x),'not in':lambda x, xs: not _holds(xs, x),'case':lambda value, pattern: _matches(value, pattern)}


# `for x in OBJECT` (docs/yep/YEP-0004-for-over-objects.md)
def has_next(value):
    return isinstance(value, Instance) and ("next" in value.fields or "next" in value.declaration.methods)


def next_of(value, item):
    """what the loop variable is for the result of `next()`; None: the end"""
    return None if item is None or item is False else value if item is True else item


def items_of(value):
    if isinstance(value, EnumType): return list(value.members.values())       # docs/yep/YEP-0031-enums-in-loops.md
    if not has_next(value):
        return value
    def walk():
        while (item := next_of(value, value.member("next", None)())) is not None:
            yield item
    return walk()


def pairs_of(value):
    """`for a, b in value` (docs/yep/YEP-0006-for-with-two-names.md): the key and the value of a map, else the number from 0 and the item"""
    return iter(value.items()) if type(value) is dict else enumerate(items_of(value))


def member_value(value, name, caller):
    if isinstance(value, Instance):
        return value.member(name, caller)
    if isinstance(value, (Module, EnumType, Buffer)):
        return value.member(name)
    if name == 'name' and isinstance(value, EnumItem): return value.name
    return methods.method_of(value, name)


def above(e, name):
    """super.NAME: the method that the class of the running method would have without its own"""
    owner = e.owner
    if name in owner.base.fields or name in owner.base.own: raise YumiScriptError(f'super is for methods; the field is self.{name}')
    if name not in owner.base.methods: raise YumiScriptError(f'unknown member: {name}')
    if owner.base.methods[name][-1] is None: raise YumiScriptError(f'{name} is abstract in {owner.base.methods[name][0].name}: there is nothing to call')
    return e.get('self').method(owner.base, name, owner)


def evaluate_callee(n, e):
    if n.kind == 'super': return above(e, n.args[0])
    if n.kind != 'member': return evaluate(n, e)
    value = evaluate(n.args[0], e)
    try: return member_value(value, n.args[1], e.owner)
    except YumiScriptError as exc:
        if exc.token: raise
        raise YumiScriptError(exc.detail, n.token) from None


def _evaluate(n,e):
    k=n.kind; a=n.args
    if k=='template':
        return ''.join(x if isinstance(x, str) else display(evaluate(x, e)) for x in a[0])
    if k=='lambda':
        return Function('<lambda>', a[0], a[1], e, a[2], a[3])
    if k=='literal': return a[0]
    if k=='name': return e.get(a[0])
    if k=='list': return [evaluate(x,e) for x in a[0]]
    if k in ('tuple', 'set'):
        values = [evaluate(x,e) for x in a[0]]
        return tuple(values) if k == 'tuple' else OrderedSet(values)
    if k=='map': return {evaluate(x,e):evaluate(y,e) for x,y in a[0]}
    if k=='member':
        return methods.not_called(member_value(evaluate(a[0], e), a[1], e.owner))
    if k=='index': return evaluate(a[0],e)[evaluate(a[1],e)]
    if k in ('call', 'named_call'):
        f=evaluate_callee(a[0],e)
        if not callable(f): raise YumiScriptError('value is not callable')
        take = evaluate_written if isinstance(f, (Function, RecordType)) else evaluate
        positional = [take(x,e) for x in a[1]]
        if k == 'named_call':
            if f is not print_values and not takes_names(f, a[2]):
                raise YumiScriptError('named arguments require a YumiScript function')
            named = {key:take(x, e) for key, x in a[2].items()}
            if not takes_names(f, named):      # print knows `end` only; its arguments are computed before that is said, as the bytecode does
                raise YumiScriptError('named arguments require a YumiScript function')
            return f(*positional, **named)
        return f(*positional)
    if k=='choose': return evaluate(a[1] if evaluate(a[0],e) else a[2],e)
    if k=='once':
        value = evaluate(a[1], e); e = Env(e); e.define(a[0], value)
        return evaluate(a[2], e)
    if k=='change':
        hidden, call, store = a
        e = Env(e); run(hidden, e)
        target, name = call.args[0].args
        if not methods.changes(evaluate(target, e), name): return evaluate(call, e)
        args = [evaluate(x, e) for x in call.args[1]]
        e.define('\x01r', None, True)
        changed, result = methods.change(name, args, evaluate(target, e))
        e.set('\x01r', changed); step(store, e)
        return result
    if k=='is': return a[1].accepts(evaluate(a[0], e), e.get)
    if k=='unary':
        op,x=a; v=evaluate(x,e)
        return -v if op=='-' else +v if op=='+' else not v
    if k=='binary':
        op,x,y=a; v=evaluate(x,e)
        if op=='and': return bool(v) and bool(evaluate(y,e))
        if op=='or': return bool(v) or bool(evaluate(y,e))
        w=evaluate(y,e)
        try: return OPERATORS[op](v,w)
        except ZeroDivisionError:
            if op not in ('/', '%'): raise
            # Python 3.14 merged the texts; keep the long-standing ones so every Python gives the same error.
            both_int = isinstance(v, int) and isinstance(w, int)
            if op == '%': text = 'integer modulo by zero' if both_int else 'float modulo by zero'
            else: text = 'division by zero' if both_int else 'float division by zero'
            raise ZeroDivisionError(text) from None
    raise YumiScriptError(f'unknown expression {k}')

def run(nodes,e):
    for n in nodes:
        try: step(n,e)
        except YumiScriptError as exc:
            if exc.token:
                called_at(exc, n.token)
                raise
            raise YumiScriptError(_legacy_text(str(exc)), n.token) from None
        except (TypeError,ValueError) as exc: raise YumiScriptError(_legacy_text(str(exc)), n.token) from None

class Thrown(YumiScriptError):
    def __init__(self, value, token):
        self.value = value
        super().__init__('uncaught exception: ' + display(value), token)


def replaced(collection, keys, value):
    """Path-copy on update so other typed bindings retain their contracts."""
    key = keys[0]
    if type(collection) is list:
        if type(key) is not int:
            raise YumiScriptError('list index must be int')
        copy = list(collection)
    elif type(collection) is dict:
        copy = dict(collection)
    else:
        raise YumiScriptError('index assignment requires list or map')
    try:
        copy[key] = replaced(collection[key], keys[1:], value) if len(keys) > 1 else value
    except (TypeError, KeyError, IndexError) as exc:
        raise YumiScriptError(_legacy_text(str(exc))) from None
    return copy


def step(n,e):
    k=n.kind; a=n.args
    if k=='declare': e.define(a[0],evaluate_written(a[1],e),a[2],a[3])
    elif k=='import': e.define(a[1], e.loader.load(a[0], e.directory))
    elif k=='std_import':
        e.define(a[1], e.loader.load_std(a[0]))
    elif k=='pkg_import':
        e.define(a[1], e.loader.load_package(a[0], e.directory))
    elif k=='index_assign':
        name, indexes, rhs = a
        binding = e.find(name)
        if not binding.mutable:
            raise YumiScriptError(f'{name} is immutable; declare with var to reassign')
        keys = [evaluate(index, e) for index in indexes]
        value = evaluate(rhs, e)
        e.set(name, replaced(binding.value, keys, value))
    elif k=='field_index_assign':
        receiver = evaluate(a[0], e)
        if not isinstance(receiver, Instance):
            raise YumiScriptError('field assignment requires an object')
        keys = [evaluate(index, e) for index in a[2]]
        value = evaluate(a[3], e)
        receiver.set(a[1], replaced(receiver.member(a[1], e.owner), keys, value), e.owner)
    elif k=='member_assign':
        receiver = evaluate(a[0], e)
        if not isinstance(receiver, Instance):
            raise YumiScriptError('field assignment requires an object')
        receiver.set(a[1], evaluate_written(a[2], e), e.owner)
    elif k=='record':
        kind, name, params, defaults, parent, interfaces, methods, own = a
        base = e.get(parent) if parent else None
        contracts = [e.get(ident) for ident in interfaces]
        e.define(name, RecordType(kind, name, params, defaults, base, contracts, methods, e, own))
    elif k=='enum':
        e.define(a[0], EnumType(a[0], a[1]))
    elif k=='match':
        subject = evaluate(a[0], e)
        for pattern, body in a[1]:
            patterns, condition = pattern.args if pattern.kind == 'cases' else ([pattern], None)
            if any(of_kind(subject, p.args[0], e) if p.kind == 'name' and p.args[0] in KINDS else _matches(subject, evaluate(p, e)) for p in patterns) and (condition is None or evaluate(condition, e)):
                run(body, Env(e))
                break
        else:
            run(a[2], Env(e))
    elif k=='throw':
        raise Thrown(evaluate(a[0], e), n.token)
    elif k=='try':
        body, name, handler, final = a
        try:
            run(body, Env(e))
        except YumiScriptError as exc:
            if handler is None:
                raise
            scope = Env(e)
            scope.define(name, exc.value if isinstance(exc, Thrown) else str(exc))
            run(handler, scope)
        finally:
            if final is not None:
                run(final, Env(e))
    elif k=='assign': e.set(a[0],evaluate_written(a[1],e))
    elif k=='expr': evaluate(a[0],e)
    elif k=='fn_defaults': e.define(a[0],Function(a[0],a[1],a[2],e,a[3],a[4]))
    elif k=='fn': e.define(a[0],Function(a[0],a[1],a[2],e,a[3]))
    elif k=='if': run(a[1] if evaluate(a[0],e) else a[2],Env(e))
    elif k=='while':
        while evaluate(a[0],e):
            try: run(a[1],Env(e))
            except Break: break
            except Continue: continue
    elif k=='for':
        items = evaluate(a[1],e)
        for x in pairs_of(items) if len(a) > 3 else items_of(items):
            scope=Env(e)
            if len(a) > 3: scope.define(a[3],x[0]); x = x[1]
            scope.define(a[0],x)
            try: run(a[2],scope)
            except Break: break
            except Continue: continue
    elif k=='return': raise Return(evaluate_written(a[0],e) if a[0] else None)
    elif k=='break': raise Break()
    elif k=='continue': raise Continue()
    else: raise YumiScriptError(f'unknown statement {k}')

@dataclass(eq=False)
class EnumItem(NominalValue):
    enum: object
    name: str

    def belongs_to(self, declaration):
        return self.enum is declaration

    def __str__(self):
        return f'{self.enum.name}.{self.name}'


class EnumType:
    def __init__(self, name, members):
        self.name = name
        self.members = {key: EnumItem(self, key) for key in members}

    def member(self, name):
        if name not in self.members:
            raise YumiScriptError(f'unknown enum member: {name}')
        return self.members[name]


def same_contract(a, there, b, here):
    """do two contracts mean the same?  The same class can be Order in one file and shop.Order in another"""
    if a is None or b is None: return a is b
    if a.name != b.name or len(a.args) != len(b.args): return False
    if a.name != 'nominal': return all(same_contract(x, there, y, here) for x, y in zip(a.args, b.args))
    if there.outermost() is here.outermost() and a.args == b.args: return True
    try: return there.get(a.args[0]) is here.get(b.args[0])
    except YumiScriptError: return False


class RecordType:
    def __init__(self, kind, name, fields, defaults, base, interfaces, methods, env, own=()):
        self.kind, self.name, self.env, self.base = kind, name, env, base
        self.own = {}            # the fields that no caller gives: name -> (can it change, contract, value, class)
        if base is not None and (not isinstance(base, RecordType) or base.kind not in ('class', 'abstract')):
            raise YumiScriptError('extends requires a class')
        if any(not isinstance(it, RecordType) or it.kind != 'interface' for it in interfaces):
            raise YumiScriptError('implements requires an interface')
        self.lineage = {self, *interfaces}
        self.fields, self.defaults, self.field_owners, self.methods = {}, {}, {}, {}
        if base:
            self.lineage.update(base.lineage)
            self.fields.update(base.fields)
            self.defaults.update(base.defaults)
            self.field_owners.update(base.field_owners)
            self.methods.update(base.methods)
            self.own.update(base.own)
        if 'self' in fields or set(fields) & (self.fields.keys() | self.methods.keys() | self.own.keys()):
            raise YumiScriptError('duplicate or reserved field')
        self.fields.update(fields)
        self.defaults.update(defaults)
        self.field_owners.update(dict.fromkeys(fields, self))
        for key, mutable, annotation, value in own:
            if key in self.fields or key in self.own or key in self.methods:
                raise YumiScriptError(f'duplicate member: {key}')
            self.own[key] = (mutable, annotation, value, self)
        requirements = {}
        for interface in interfaces:
            for key, method in interface.methods.items():
                if key in requirements:
                    self.compatible(requirements[key], method)
                requirements[key] = method
        seen = set()
        for key, params, optional, result, body in methods:
            if key in self.fields or key in self.own or key in seen:
                raise YumiScriptError(f'duplicate member: {key}')
            seen.add(key)
            method = (self, params, optional, result, body)
            if key in self.methods:
                self.compatible(self.methods[key], method)
            self.methods[key] = method
        for key, method in requirements.items():
            if key in self.methods:
                self.compatible(method, self.methods[key])
            else:
                self.methods[key] = method
        if kind in ('struct', 'class') and any(v[-1] is None for v in self.methods.values()):
            raise YumiScriptError(f'{name} has unimplemented methods')

    def evaluate_default(self, default, scope):
        return evaluate_written(default, scope)

    def bind_method(self, name, params, defaults, result, body, scope):
        return Function(name, params, body, scope, result, defaults)

    @staticmethod
    def compatible(parent, child):
        _, old_params, old_defaults, old_result, _ = parent
        _, params, defaults, result, _ = child
        there, here = parent[0].env, child[0].env
        if (list(old_params) != list(params) or not old_defaults.keys() <= defaults.keys()
                or not all(same_contract(old_params[name], there, params[name], here) for name in params) or not same_contract(old_result, there, result, here)):
            raise YumiScriptError('incompatible method signature')

    def __call__(self, *args, **kwargs):
        if self.kind in ('abstract', 'interface'):
            raise YumiScriptError(f'cannot construct {self.kind} {self.name}')
        if len(args) > len(self.fields):
            raise YumiScriptError(f'{self.name}: too many constructor arguments')
        names = list(self.fields)
        for at, key in enumerate(names[:len(args)], 1):
            if self.closed(key):
                given = [other for other in names[at:] if not self.closed(other)]
                raise YumiScriptError(f'{self.name}: argument {at} would go into {key}, which is private in {self.field_owners[key].name}' + (f'; give {given[0]} by name' if given else ''))
        values = dict(zip(names, args))
        for key, value in kwargs.items():
            if key not in self.fields or key in values or self.closed(key):
                raise YumiScriptError(f'invalid constructor argument: {key}')
            values[key] = value
        return self.make(values)

    def closed(self, key):
        """a private field of a parent that has a default value is no argument of the heir"""
        return key.startswith('_') and key in self.defaults and self.field_owners[key] is not self

    def make(self, values, kept=()):
        """the object; kept: values of own fields that a saved object had"""
        resolved = {}
        for key, annotation in self.fields.items():
            owner = self.field_owners[key]
            if key in values:
                value = values[key]
            elif key in self.defaults:
                scope = Env(owner.env)
                for earlier, item in resolved.items():
                    scope.define(earlier, item)
                value = owner.evaluate_default(self.defaults[key], scope)
            else:
                raise YumiScriptError(f'{self.name}: missing argument {key}')
            resolved[key] = check(annotation, value, key, owner.env)
        for key, (_, annotation, default, owner) in self.own.items():
            if key in kept: value = kept[key]
            else:
                scope = Env(owner.env)
                for earlier, item in resolved.items():
                    scope.define(earlier, item)
                value = owner.evaluate_default(default, scope)
            resolved[key] = check(annotation, value, key, owner.env)
        return Instance(self, resolved)


RecordType.__name__ = 'Function'            # what the errors call a class that stands where a value belongs


@dataclass(eq=False)
class Instance(NominalValue):
    declaration: RecordType
    fields: dict

    def belongs_to(self, declaration):
        return declaration in self.declaration.lineage if isinstance(declaration, RecordType) else False

    def authorize(self, name, owner, caller):
        if name.startswith('_') and caller is not owner:
            raise YumiScriptError(f'private member: {name}')

    def member(self, name, caller):
        cls = self.declaration
        if name in self.fields:
            self.authorize(name, cls.own[name][3] if name in cls.own else cls.field_owners[name], caller)
            return self.fields[name]
        if name not in cls.methods:
            raise YumiScriptError(f'unknown member: {name}')
        return self.method(cls, name, caller)

    def method(self, cls, name, caller):
        owner, params, defaults, result, body = cls.methods[name]
        self.authorize(name, owner, caller)
        scope = Env(owner.env)
        scope.owner = owner
        scope.define('self', self)
        return owner.bind_method(name, params, defaults, result, body, scope)

    def set(self, name, value, caller):
        cls = self.declaration
        if name not in self.fields or cls.kind == 'struct':
            raise YumiScriptError(f'field cannot be assigned: {name}')
        mutable, annotation, _, owner = cls.own[name] if name in cls.own else (True, cls.fields[name], None, cls.field_owners[name])
        self.authorize(name, owner, caller)
        if not mutable:
            raise YumiScriptError(f'field cannot be assigned: {name}')
        self.fields[name] = check(annotation, value, name, owner.env)

    # a struct is a value: two are equal when their fields are (docs/history/DECIDED_BEFORE_1_0.md, A4)
    def __eq__(self, other):
        if self is other: return True
        if not isinstance(other, Instance) or self.declaration is not other.declaration or self.declaration.kind != 'struct': return False
        return list(self.fields.values()) == list(other.fields.values())

    def __hash__(self):
        return hash(tuple(self.fields.values())) if self.declaration.kind == 'struct' else id(self) >> 4

    def __str__(self):
        cls = self.declaration
        if cls.kind != 'struct': return f'<{cls.name}>'
        # what a caller gives, as it is written; `...` stands for private fields
        shown = [display(self.fields[name]) for name in cls.fields if name[0] != '_']
        if any(name[0] == '_' for name in cls.fields): shown.append('...')
        return f"{cls.name}({', '.join(shown)})"


@dataclass(frozen=True, eq=False)
class Module:
    scope: Env

    def member(self, name):
        if name.startswith('_') or name not in self.scope.values:
            raise YumiScriptError(f'unknown public module member: {name}')
        return self.scope.get(name)


class Loader:
    def __init__(self, *, import_root=None, allowed_std=None, python_capabilities=None):
        self.import_root = Path(import_root).resolve() if import_root is not None else None
        self.allowed_std = None if allowed_std is None else frozenset(allowed_std)
        self.python_capabilities = dict(python_capabilities or {})
        self.standard = {}
        self.cache = {}
        self.active = []

    def load_std(self, name):
        if self.allowed_std is not None and name not in self.allowed_std:
            raise YumiScriptError(f'standard module denied: {name}')
        if name not in self.standard:
            from .stdlib import get_module
            try:
                if name == 'python' and self.python_capabilities:
                    from .interop import bridge
                    exports = bridge(self.python_capabilities)
                else:
                    exports = get_module(name)
            except KeyError:
                raise YumiScriptError(f'unknown standard module: {name}') from None
            scope = Env(loader=self)
            for public_name, value in exports.items():
                scope.define(public_name, value)
            self.standard[name] = Module(scope)
        return self.standard[name]

    def load_package(self, name, directory, *, runner=None, backend="ast"):
        from .ypm import package_entry
        try:
            path = package_entry(directory, name)
        except (ValueError, OSError) as exc:
            raise YumiScriptError(str(exc)) from None
        return self.load_path(path, runner=runner, backend=backend)

    def load(self, spec, directory, *, runner=None, backend="ast"):
        if not spec or chr(0) in spec or Path(spec).suffix != SOURCE_SUFFIX or PureWindowsPath(spec).anchor or '\\' in spec:
            raise YumiScriptError('expected a relative .yus path with / separators')
        return self.load_path(directory / spec, runner=runner, backend=backend)

    def load_path(self, path, *, runner=None, backend="ast"):
        try:
            path = Path(path).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise YumiScriptError(f'invalid module path: {exc}') from None
        if self.import_root is not None and not path.is_relative_to(self.import_root):
            raise YumiScriptError('import outside configured root')
        key = (backend, path)
        if key in self.cache:
            return self.cache[key]
        scope = Env(root(loader=self, directory=path.parent))
        self.run_file(path, scope, runner=runner)
        module = Module(scope)
        self.cache[key] = module
        return module

    def run_file(self, path, scope, *, runner=None):
        with self.loading(path):
            try: source = path.read_text(encoding='utf-8')
            except (OSError, UnicodeError) as exc: raise YumiScriptError(str(exc)) from None
            return (runner or execute)(source, scope, filename=str(path))

    @contextmanager
    def loading(self, path):
        if path in self.active:
            chain = ' -> '.join(p.name for p in [*self.active, path])
            raise YumiScriptError(f'circular import: {chain}')
        self.active.append(path)
        try:
            yield
        finally:
            self.active.pop()


def execute_file(path):
    path = Path(path).resolve()
    env = root(directory=path.parent)
    return env.loader.run_file(path, env)


def execute(source,env=None, *, filename=""):
    env=env if env is not None else root()
    known = []; scope = env
    while scope.parent: known += scope.values; scope = scope.parent
    known += (name for name in scope.values if name in std_names())
    try: run(Parser(source, filename, known).program(),env)
    except RecursionError: raise YumiScriptError('maximum nesting or recursion depth exceeded') from None
    except Return: raise YumiScriptError('return outside a function') from None
    except (Break,Continue): raise YumiScriptError('loop control outside a loop') from None
    return env


"""The methods of built-in values: `text.upper()`, `xs.add(1)`, `m.get("k")` (docs/yep/YEP-0014-methods-of-values.md), and the hidden functions that the parser
puts into a program for `E[a:b]`, `let a, b = E` and `${value:format}`.  A hidden name starts with the character 1: no program can write it."""
from functools import lru_cache
from pathlib import Path
import re

from .contracts import OrderedSet
from .frontend import CHANGERS, YumiScriptError

FUNCTION_NAMES = {}          # method -> the names of its parameters; one that starts with ? may be left out
for _line in ("split ?separator ?limit", "lines", "trim ?characters", "upper", "lower", "replace old new ?count", "starts text", "ends text", "find item", "has item", "count item",
              "add item ?n", "insert index item", "remove key", "sort ?key ?reverse", "top n", "reverse", "map function", "keep function", "join separator", "first", "last",
              "get key ?default", "keys", "values", "items"):
    _name, *_params = _line.split()
    FUNCTION_NAMES[_name] = _params
OF_TEXT = ("split", "lines", "trim", "upper", "lower", "replace", "starts", "ends", "find", "has", "reverse", "count")
OF_LIST = ("add", "insert", "remove", "has", "find", "sort", "reverse", "map", "keep", "join", "first", "last", "get", "count")
OF_MAP = ("get", "has", "add", "remove", "sort", "top", "keys", "values", "items")
OF_RANGE = ("find", "has", "sort", "reverse", "map", "keep", "join", "first", "last", "get", "count")   # what only reads a list
LABELS = {int: 'an int', float: 'a float', bool: 'a bool', type(None): 'null', tuple: 'a tuple', frozenset: 'a set', OrderedSet: 'a set'}


def kind_of(value):
    """1 a text, 2 a list, 3 a map, 4 a range, 0 anything else"""
    return {str: 1, list: 2, dict: 3, range: 4}.get(type(value), 0)


def place(index, count, what):
    if type(index) is not int:
        raise YumiScriptError(f'{what} needs the position of an item (an int), not {type(index).__name__}')
    return index + count if index < 0 else index


def text_argument(name, value):
    if type(value) is not str:
        raise YumiScriptError(f'{name} needs a text, not {type(value).__name__}')
    return value


def number_argument(name, value):
    """how many times, at most; null and a negative number: as often as it fits"""
    if value is None: return -1
    if type(value) is not int: raise YumiScriptError(f'{name} needs a number (an int), not {type(value).__name__}')
    return value if 0 <= value < 2 ** 62 else -1


def t_split(text, separator=None, limit=None):
    if separator is not None and text_argument('split', separator) == '': raise YumiScriptError('split needs a separator that is not empty')
    return text.split(separator, number_argument('split', limit))


def t_trim(text, characters=None):
    return text.strip() if characters is None else text.strip(text_argument('trim', characters))


def t_lines(text):
    lines = [line.removesuffix('\r') for line in text.split('\n')]
    return lines[:-1] if lines[-1] == '' else lines


def t_replace(text, old, new, count=None):
    if text_argument('replace', old) == '': raise YumiScriptError('replace needs a text to look for that is not empty')
    text_argument('replace', new)
    return text.replace(old, new, number_argument('replace', count))


def t_find(text, part):
    at = text.find(text_argument('find', part))
    return None if at < 0 else at                  # not -1: that is the place of the last letter


def t_count(text, part):
    if text_argument('count', part) == '': raise YumiScriptError('count needs a text to look for that is not empty')
    return text.count(part)


def l_find(items, item):
    return next((i for i, x in enumerate(items) if x == item), None)


def called(f, x):
    if not callable(f): raise YumiScriptError('value is not callable')
    return f(x)


def l_sort(items, key=None, reverse=False):
    return sorted(items, key=None if key is None else lambda x: called(key, x), reverse=bool(reverse))


def m_sort(table, key=None, reverse=False):
    """the same map in the order of its values, or of key(name, value)"""
    if table and key is not None and not callable(key): raise YumiScriptError('value is not callable')
    return dict(sorted(table.items(), key=lambda pair: pair[1] if key is None else key(*pair), reverse=bool(reverse)))


def m_top(table, n):
    if type(n) is not int or n < 0: raise YumiScriptError('top needs how many: a whole number from 0 on')
    return dict(list(m_sort(table, reverse=True).items())[:n])


def m_add(table, key, n):
    """table[key] + n; a key that is not there starts at 0"""
    from .stdlib_decimal import Dec
    for value, what in ((n, 'add needs a number to add'), (table.get(key, 0), f'add needs a number at {key!r}')):
        if type(value) not in (int, float, Dec): raise YumiScriptError(f'{what}, not {type(value).__name__}')
    return table.get(key, 0) + n


def l_end(at):
    def end(items):
        if not items: raise YumiScriptError('the list is empty')
        return items[at]
    return end


def l_get(items, index, default=None):
    """items[index], or the default when there is no such place"""
    at = place(index, len(items), 'get')
    return items[at] if 0 <= at < len(items) else default


def l_join(items, separator):
    from .runtime import display
    return text_argument('join', separator).join(map(display, items))


def has(value, item):
    from .runtime import _holds
    return _holds(value, item)


READERS = {
    (1, 'split'): t_split, (1, 'lines'): t_lines, (1, 'trim'): t_trim, (1, 'upper'): str.upper, (1, 'lower'): str.lower, (1, 'reverse'): lambda text: text[::-1], (1, 'replace'): t_replace,
    (1, 'starts'): lambda text, part: text.startswith(text_argument('starts', part)), (1, 'ends'): lambda text, part: text.endswith(text_argument('ends', part)),
    (1, 'find'): t_find, (1, 'has'): has, (1, 'count'): t_count,
    (2, 'has'): has, (2, 'find'): l_find, (2, 'sort'): l_sort, (2, 'reverse'): lambda items: items[::-1], (2, 'map'): lambda items, f: [called(f, x) for x in items],
    (2, 'keep'): lambda items, f: [x for x in items if called(f, x)], (2, 'join'): l_join, (2, 'first'): l_end(0), (2, 'last'): l_end(-1), (2, 'get'): l_get, (2, 'count'): lambda items, item: sum(x == item for x in items),
    (3, 'sort'): m_sort, (3, 'top'): m_top, (3, 'get'): lambda table, key, default=None: table.get(key, default), (3, 'has'): has, (3, 'keys'): list, (3, 'values'): lambda table: list(table.values()),
    (3, 'items'): lambda table: [[key, value] for key, value in table.items()],
}


READERS.update({(4, name): READERS[2, name] for name in OF_RANGE})
READERS[4, 'sort'] = lambda items, key=None, reverse=False: l_sort(list(items), key, reverse)
READERS[4, 'reverse'] = lambda items: list(items)[::-1]


def count_checked(name, args, kind=0):
    names = FUNCTION_NAMES[name][:1] if name == 'add' and kind == 2 else FUNCTION_NAMES[name]
    most = len(names)
    least = sum(not n.startswith('?') for n in names)
    if not least <= len(args) <= most:
        wanted = str(most) if least == most else f'{least} to {most}'
        raise YumiScriptError(f"{name} expects {wanted} argument{'' if wanted == '1' else 's'}, got {len(args)}")


class Method:
    """`value.name`: a method taken from a built-in value"""
    def __init__(self, value, name, kind):
        self.value, self.name, self.kind = value, name, kind

    def __call__(self, *args, **named):
        names = [n.lstrip('?') for n in FUNCTION_NAMES[self.name]]
        args = list(args)
        for key in named:
            if key not in names: raise YumiScriptError(f'{self.name}: unknown argument {key}')
            if names.index(key) < len(args): raise YumiScriptError(f'{self.name}: duplicate argument {key}')
        for key in names[len(args):]:
            if not named: break
            args.append(named.pop(key) if key in named else False if key == 'reverse' else None)
        count_checked(self.name, args, self.kind)
        if self.name in CHANGERS:
            raise YumiScriptError(f"{self.name} changes {'a list' if self.kind == 2 else 'a map'}, so it needs a variable, a field or an item to change: "
                              f"write var xs = ... first, then xs.{self.name}(...)")
        return READERS[self.kind, self.name](self.value, *args)


PLACE = re.compile(r'[^\n]*?(?:\.yus|\.yumiscript|>):[0-9]+:[0-9]+: ')
@lru_cache(None)
def kinds():
    """[kind, words] in turn: the table of the native runtime (a copy of yumiscript_core alone does not have it: every error is "other" there)"""
    try: source = (Path(__file__).resolve().parent.parent / 'selfhost/native/rt/errkind.yus').read_text(encoding='utf-8')
    except OSError: return []
    table = re.search(r'fn rt_error_table\(\) \{\n    return "(.*)"', source)[1]
    return [line.split('|') for line in table.split('\\n') if line]


def error_part(text, name):
    """what a caught error says about itself (docs/yep/YEP-0018-kinds-of-errors.md): E.kind, E.message, E.place"""
    found = PLACE.match(text)
    message = text[found.end():] if found else text
    if name == 'message': return message
    if name == 'place': return found.group()[:-2] if found else ''
    if not found: return 'user'
    if re.fullmatch(r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|\(.*\)|[0-9.-]+""", message, re.S): return 'key'
    return next((kind for kind, words in kinds() if words in message), 'other')


def method_of(value, name):
    if type(value) is str and name in ('kind', 'message', 'place'): return error_part(value, name)
    kind = kind_of(value)
    if not kind:
        label = LABELS.get(type(value)) or ('a decimal' if type(value).__name__ == 'Dec' else 'a function' if callable(value) else 'this value')
        missing = ': the value is missing (a function without return, or nothing was found)' if value is None else ''
        raise YumiScriptError(f"{label} has no '{name}'{missing}")
    names = (OF_TEXT, OF_LIST, OF_MAP, OF_RANGE)[kind - 1]
    if name in names: return Method(value, name, kind)
    label = ('a text', 'a list', 'a map', 'a range')[kind - 1]
    advice = f'; a value is read with ["{name}"]' if kind == 3 else ''
    raise YumiScriptError(f"{label} has no method '{name}', it has {', '.join(names)}{advice}")


def not_called(value):
    """what `xs.first` without a call gives: nothing but an error (a method of a value is no value of its own)"""
    if type(value) is Method: raise YumiScriptError(f"'{value.name}' is a method, call it: .{value.name}()")
    return value


def changes(value, name):
    """does VALUE.name(...) change a built-in value?"""
    return kind_of(value) == 2 or kind_of(value) == 3 and name in ('add', 'remove')


def change(name, args, value):
    """[the changed copy, the result] of VALUE.name(args)"""
    count_checked(name, args, kind_of(value))
    if type(value) is dict:
        copy = dict(value)
        if name == 'add':
            copy[args[0]] = m_add(value, args[0], args[1] if len(args) > 1 else 1)
            return [copy, None]
        hash(args[0])           # (an empty dict of Python does not ask whether it can be a key)
        return [copy, copy.pop(args[0])]
    copy = list(value)
    if name == 'add':
        copy.append(args[0])
        return [copy, None]
    at = place(args[0], len(copy), name)
    if name == 'insert':
        if not 0 <= at <= len(copy): raise YumiScriptError('list insert position out of range')
        copy.insert(at, args[1])
        return [copy, None]
    if not 0 <= at < len(copy): raise YumiScriptError('list index out of range')
    return [copy, copy.pop(at)]


def cut(value, start, stop):
    """E[a:b]"""
    if type(value) not in (str, list, tuple):
        raise YumiScriptError(f'a part [a:b] can be taken from a text, a list or a tuple, not from {type(value).__name__}')
    for end in (start, stop):
        if end is not None and type(end) is not int: raise YumiScriptError(f'the ends of [a:b] must be int, not {type(end).__name__}')
    return value[start:stop]


def gap(value, key):
    """value?[key]: is there no value, or no such key or place in it?  A key of a wrong kind is no gap: value[key] says what is wrong"""
    if value is None: return True
    if type(value) is dict: return key not in value
    if type(value) in (str, list, tuple, range) and type(key) is int: return not -len(value) <= key < len(value)
    return False


def unpack(value, count):
    """the value of `let a, b = value`, when it has as many items as there are names"""
    if type(value) not in (list, tuple): raise YumiScriptError(f'{count} names need a list or a tuple of {count} items, not {type(value).__name__}')
    if len(value) != count: raise YumiScriptError(f"{count} names, but the value has {len(value)} item{'' if len(value) == 1 else 's'}")
    return value


def div(a, b):
    """a div b: the whole number of times, rounded down"""
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        raise YumiScriptError(f"unsupported operand type(s) for div: '{type(a).__name__}' and '{type(b).__name__}'")
    if b == 0: raise YumiScriptError('float division by zero' if isinstance(a, float) or isinstance(b, float) else 'division by zero')
    return a // b


SPEC = re.compile(r'(?:(.)?([<>^]))?([+-])?(0)?(\d{1,4})?(,)?(?:\.(\d{1,3}))?([dfxb%])?', re.S | re.A)


def form(value, spec):
    """${value:spec}: [[fill]align][sign][0][width][,][.precision][d f x b %]"""
    from .runtime import display
    m = SPEC.fullmatch(spec)
    if not m or not spec:
        raise YumiScriptError(f"unknown format '{spec}': write for example ${{x:.2f}}, ${{n:05}}, ${{n:,}} or ${{name:>10}}")
    fill, align, sign, zero, width, comma, precision, letter = m.groups()
    number = type(value) in (int, float)
    if not number and (sign or zero or comma or precision or letter):
        raise YumiScriptError(f"the format '{spec}' needs a number, not {type(value).__name__}")
    if type(value) is float and letter in ('d', 'x', 'b'): raise YumiScriptError(f"the format '{letter}' needs an int, not float")
    if precision is not None and letter in ('d', 'x', 'b'): raise YumiScriptError(f"the format '{letter}' has no precision")
    body = display(value)
    before = ''
    if number:
        if letter in ('f', '%') or precision is not None: body = format(value, f".{6 if precision is None else int(precision)}{letter or 'f'}")
        elif letter in ('x', 'b'): body = format(value, letter)
        if body[0] == '-': before, body = '-', body[1:]
        elif sign == '+': before = '+'
        if comma:
            digits = re.match(r'[0-9a-f]*', body).group() if body[0].isdigit() or letter == 'x' else ''
            body = re.sub(r'(?<=.)(?=(?:...)+$)', ',', digits) + body[len(digits):]
    room = max(int(width or 0) - len(before) - len(body), 0)
    if zero and not align: return before + '0' * room + body
    align = align or ('>' if number else '<')
    left = 0 if align == '<' else room if align == '>' else room // 2
    fill = fill or ' '
    return fill * left + before + body + fill * (room - left)


HIDDEN = {'\x01div': div, '\x01cut': cut, '\x01gap': gap, '\x01unpack': unpack, '\x01form': form, '\x01changes': changes, '\x01change': change}

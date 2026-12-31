import ast
import os
import re
from .contracts import ARITY, PRIMITIVES, TypeSpec
from dataclasses import dataclass, replace



class YumiScriptError(Exception):
    def __init__(self, message, token=None):
        self.detail = message
        self.token = token
        self.calls = []          # who called the function that failed, the innermost first: [name, token of the call] (docs/yep/YEP-0024-who-called.md)
        if token is not None:
            prefix = f"{token.source}:" if token.source else ""
            message = f"{prefix}{token.line}:{token.col}: {message}"
        super().__init__(message)

@dataclass(frozen=True)
class Token:
    kind: str
    value: object
    line: int
    col: int
    source: str = ""
    block: tuple = None      # a text over several lines, for the formatter: its last line, how many characters at the left of its lines may go (-1: every character belongs to the text)
    parts: tuple = None      # an f-string with ${...}: texts and lists of tokens in turn (docs/yep/YEP-0007-expressions-in-texts.md)

PATTERN = re.compile(r'(?P<COMMENT>//[^\n]*|\#[^\n]*)|(?P<SPACE>[ \t\r]+)|(?P<NL>\n|;)|(?P<NUMBER>0[xX][0-9a-fA-F]+|0[bB][01]+|\d+(?:\.\d+)?)|(?P<FSTRING>f"(?:\\.|[^"\\\n])*"|f\'(?:\\.|[^\'\\\n])*\')|(?P<STRING>"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')|(?P<ID>[^\W\d]\w*)|(?P<OP>=>|->|==|!=|<=|>=|\+=|-=|\*=|/=|\*\*|[+\-*/%<>=!?|@.,:()\[\]{}])', re.UNICODE)
KEYWORDS = set('let var fn if else while for in return true false null and or not break continue'.split())

def text_end(source, at):
    """the index after the closing quote of the one-line text that starts at `at`, or -1"""
    quote = source[at]; i = at + 1
    while i < len(source) and source[i] != '\n':
        if source[i] == quote: return i + 1
        if source[i] == '\\':
            if source[i+1:i+2] in ('', '\n'): return -1
            i += 1
        i += 1
    return -1


MAX_TEXTS = 100          # a text inside of ${...} inside of a text ...: so many
endings = 0


def nested_text(search):
    """the search for the end of a text goes into the texts inside of it, not deeper than MAX_TEXTS"""
    def deeper(source, at, line, col, filename):
        global endings
        endings += 1
        try:
            if endings > MAX_TEXTS: raise YumiScriptError("maximum nesting or recursion depth exceeded", Token('', None, line, col, filename))
            return search(source, at, line, col, filename)
        finally: endings -= 1
    return deeper


def expression_end(source, at, line, col, filename):
    """the index of the } that closes the ${ whose { stands at `at`, and that of the `:` before a format (-1: none); (line, col) is the place of source[at]"""
    depth = 0; i = at + 1; inside = 0; colon = -1
    while i < len(source) and source[i] != '\n':
        c = source[i]
        if c == '"' or c == "'":
            if source[i-1] == 'f' and not (source[i-2].isalnum() or source[i-2] == '_'):
                end = template_end(source, i, line, col + i - at, filename)[0]
            else: end = text_end(source, i)
            if end < 0: break
            i = end; continue
        if c == '#' or source.startswith('//', i):
            raise YumiScriptError('a comment cannot stand inside ${ }', Token('', None, line, col + i - at, filename))
        if c == '{': depth += 1
        elif c in '([': inside += 1
        elif c in ')]': inside -= 1
        elif c == ':' and depth == inside == 0 and colon < 0: colon = i
        elif c == '}':
            if depth == 0: return i, colon
            depth -= 1
        i += 1
    raise YumiScriptError('missing } after ${ (the character $ itself is written $$)', Token('', None, line, col - 1, filename))


@nested_text
def template_end(source, at, line, col, filename):
    """an f-string whose quote stands at `at` = (line, col): the index after it (-1: not closed) and the places [$, }, : or -1] of its ${...}"""
    quote = source[at]; i = at + 1; found = []
    while i < len(source) and source[i] != '\n':
        c = source[i]
        if c == quote: return i + 1, found
        if c == '\\' and source[i+1:i+2] != '$':
            if source[i+1:i+2] in ('', '\n'): break
            i += 2
        elif c == '$' and source[i+1:i+2] == '$': i += 2
        elif c == '$' and source[i+1:i+2] == '{':
            end, colon = expression_end(source, i + 1, line, col + i + 1 - at, filename)
            found.append((i, end, colon)); i = end + 1
        else: i += 1
    return -1, found


def block_of(source, start, stop, line, filename):
    """texts over several lines (docs/yep/YEP-0034-texts-over-lines.md): [the first character, the index behind the last one, how many characters of every line are not text]"""
    first = start
    while first < stop and source[first] in ' \t\r': first += 1
    if first >= stop or source[first] != '\n': return start, stop, 0
    first += 1; common = None; at = first; last = stop
    while at <= stop:
        begin = at
        while begin < stop and source[begin] in ' \t': begin += 1
        end = source.find('\n', begin, stop)
        if end < 0: end = stop
        closing = end == stop and begin == stop
        if closing or (begin < end and source[begin] != '\r'):
            blank = source[at:begin]
            if common is None: common = blank
            k = len(os.path.commonprefix([common, blank]))
            if k < len(common) and k < len(blank):
                raise YumiScriptError('the lines of this text begin some with tabs and some with spaces: use the same for all of them', Token('', None, *place_of(source, start, line, 1, at + k), filename))
            common = common[:k]
        if closing:
            last = max(at - 1, first)
            if last > first and source[last-1] == '\r': last -= 1
        at = end + 1
    return first, last, len(common or '')


def block_text(source, start, stop, block):
    """source[start:stop] without what does not belong to the text: the characters at the left of every line and the \\r of a file from Windows"""
    out = []; i = max(start, block[0]); stop = min(stop, block[1])
    while i < stop:
        if block[2] and source[i-1] == '\n':
            left = block[2]
            while left and i < stop and source[i] in ' \t': i += 1; left -= 1
            if i >= stop: break
        if source[i] != '\r' or source[i+1:i+2] != '\n': out.append(source[i])
        i += 1
    return ''.join(out)


def block_note(source, start, stop, line):
    lines = source.count('\n', start, stop)
    block = block_of(source, start, stop, line, "")
    return (line + lines, -1 if block[0] == start else block[2]) if lines else None


def place_of(source, pos, line, col, at):
    """the line and the column of source[at]; source[pos] stands at line:col"""
    lines = source.count('\n', pos, at)
    return (line + lines, at - source.rfind('\n', pos, at)) if lines else (line, col + at - pos)


@nested_text
def block_end(source, at, line, col, filename):
    """like template_end for f\"\"\" ... \"\"\" at `at`, the first of the three quotes"""
    mark = source[at] * 3; i = at + 3; found = []
    while i < len(source):
        c = source[i]
        if source.startswith(mark, i): return i + 3, found
        if c == '\\' and source[i+1:i+2] != '$' or c == '$' and source[i+1:i+2] == '$': i += 2
        elif c == '$' and source[i+1:i+2] == '{':
            end, colon = expression_end(source, i + 1, *place_of(source, at, line, col, i + 1), filename)
            found.append((i, end, colon)); i = end + 1
        else: i += 1
    return -1, found


def text_value(raw):
    """what `raw` between quotes means; it may have line ends and every kind of quote in it"""
    out = []; i = 0
    while i < len(raw):
        if raw[i] == '\\': out.append(raw[i:i+2]); i += 2; continue
        out.append('\\"' if raw[i] == '"' else '\\r' if raw[i] == '\r' else raw[i]); i += 1
    return ast.literal_eval('"""' + ''.join(out) + '"""')


def template_token(source, pos, line, col, filename):
    """the token of an f-string with ${...} at `pos` and the index after it, or None when it has none (the pattern reads it then)"""
    long = source.startswith(source[pos + 1] * 3, pos + 1)
    if long:
        end, found = block_end(source, pos + 1, line, col + 1, filename)
        if end < 0: raise YumiScriptError('unterminated multiline string', Token('', None, line, col, filename))
        block = block_of(source, pos + 4, end - 3, line, filename)
        if not found:
            try: return Token('FSTRING', text_value(block_text(source, pos + 4, end - 3, block)), line, col, filename), end
            except (ValueError, SyntaxError): raise YumiScriptError('invalid multiline string', Token('', None, line, col, filename)) from None
    else: end, found = template_end(source, pos + 1, line, col + 1, filename)
    if not found: return None
    if end < 0: raise YumiScriptError(f'unexpected character {source[pos + 1]!r}', Token('', None, line, col + 1, filename))
    quote = source[pos + 1]; parts = []; size = 3 if long else 1; start = pos + 1 + size
    def text(stop):
        raw = block_text(source, start, stop, block) if long else source[start:stop]
        if (len(raw) - len(raw.rstrip('\\'))) % 2: raw += '\\'       # the backslash of \\$ stays a backslash
        try: parts.append(text_value(raw) if long else ast.literal_eval(quote + raw + quote))
        except (ValueError, SyntaxError): raise YumiScriptError('invalid string', Token('', None, line, col, filename)) from None
    for dollar, close, colon in found:
        text(dollar)
        here, column = place_of(source, pos, line, col, dollar)         # the ${...} stands on one line
        inner = lex(source[dollar + 2:close if colon < 0 else colon], filename, here, column + 2)
        if len(inner) == 1: raise YumiScriptError('empty ${}: write an expression inside, or $$ for the character $', Token('', None, here, column, filename))
        if colon >= 0: inner.insert(-1, Token('FORMAT', source[colon + 1:close], here, column + colon - dollar, filename))
        parts.append(inner[:-1] + [Token('}', '}', here, column + close - dollar, filename), inner[-1]])
        start = close + 1
    text(end - size)
    return Token('FSTRING', block_text(source, pos + 4, end - 3, block) if long else source[pos + 2:end - 1], line, col, filename, parts=tuple(parts)), end


def lex(source, filename="", line=1, col=1):
    if source.startswith("\ufeff") and col == 1:  # a leading UTF-8 byte order mark (EF BB BF) is not part of the program; columns count from the first real character (KL-50); a mark anywhere else is still an error
        source = source[1:]
    out = []; pos = 0
    depth = 0
    # A function literal's body `fn(x) { ... }` may stand inside ( ) or [ ], and its newlines still end statements (selfhost/lexer.yus has the same rule).
    literals = []; braces = []; after_parameters = -1; previous = ''
    while pos < len(source):
        m = PATTERN.match(source, pos)
        location = Token('', None, line, col, filename)
        # Triple-quoted text is consumed as one token before the short-string pattern.
        if source.startswith((chr(34)*3, chr(39)*3), pos):
            delimiter = source[pos:pos + 3]
            end = pos + 3
            while end < len(source) and not source.startswith(delimiter, end):
                end += 2 if source[end] == chr(92) else 1
            if end >= len(source):
                raise YumiScriptError('unterminated multiline string', location)
            raw = source[pos:end + 3]
            try:
                value = text_value(block_text(source, pos + 3, end, block_of(source, pos + 3, end, line, filename)))
            except (SyntaxError, ValueError):
                raise YumiScriptError('invalid multiline string', location) from None
            out.append(Token('STRING', value, line, col, filename, block=block_note(source, pos + 3, end, line)))
            line += raw.count(chr(10))
            if chr(10) in raw:
                col = len(raw.rsplit(chr(10), 1)[1]) + 1
            else:
                col += len(raw)
            pos = end + 3
            continue
        if source[pos] == 'f' and source[pos+1:pos+2] in ('"', "'"):
            template = template_token(source, pos, line, col, filename)
            if template:
                if source.startswith(source[pos+1] * 3, pos + 1): template = (replace(template[0], block=block_note(source, pos + 4, template[1] - 3, line)), template[1])
                out.append(template[0]); previous = 'FSTRING'; line, col = place_of(source, pos, line, col, template[1]); pos = template[1]
                continue
        if not m: raise YumiScriptError(f'unexpected character {source[pos]!r}', location)
        kind = m.lastgroup; raw = m.group(); value = raw
        if kind == 'NUMBER':
            try:
                if len(raw) > 3000 and raw[1] in "xXbB": str(int(raw, 0) if len(raw) <= 15000 else 10 ** 5000)
                value = int(raw, 0) if raw[:2] in ('0x','0X','0b','0B') else float(raw) if '.' in raw else int(raw)
                if value == float('inf'): raise ValueError
            except ValueError: raise YumiScriptError('invalid numeric literal', location) from None
        elif kind in ('STRING', 'FSTRING'):
            try: value = ast.literal_eval(raw[1:] if kind == 'FSTRING' else raw)
            except (ValueError, SyntaxError): raise YumiScriptError('invalid string', location) from None
        elif kind == 'OP' or (kind == 'ID' and raw in KEYWORDS): kind = raw
        if kind not in ('COMMENT','SPACE') and not (depth and raw == '\n'):
            out.append(Token(kind,value,line,col,filename))
        if kind in ('(', '['):
            depth += 1; literals.append(kind == '(' and previous == 'fn')
        elif kind in (')', ']'):
            depth = max(0, depth - 1)
            if literals and literals.pop(): after_parameters = len(literals)
        elif kind == '{':
            if after_parameters >= 0 and after_parameters == len(literals): braces.append(depth); depth = 0
            else: braces.append(-1)
            after_parameters = -1
        elif kind == '}':
            outer = braces.pop() if braces else -1
            if outer >= 0: depth = outer
        elif kind == '=>': after_parameters = -1
        if kind not in ('COMMENT', 'SPACE') and raw != '\n': previous = kind
        if '\n' in raw:
            line += raw.count('\n')
            col = len(raw.rsplit('\n', 1)[1]) + 1
        else: col += len(raw)
        pos = m.end()
    return out + [Token('EOF',None,line,col,filename)]

@dataclass
class Node:
    kind: str
    args: tuple
    token: Token

CHANGERS = ('add', 'insert', 'remove')       # the methods of lists and maps that change the variable they are called on (docs/yep/YEP-0014-methods-of-values.md)
_STD = None


def std_names():
    """the std modules whose names need no import (docs/yep/YEP-0013-imports.md): the generated list of selfhost/analyzer_std.yus"""
    global _STD
    if _STD is None:
        from .tooling import std_modules
        try: _STD = frozenset(n for n in std_modules() if n[0] != '_' and n != 'clib')
        except OSError: _STD = frozenset()
    return _STD


def has_call(x):
    if isinstance(x, Node): return x.kind in ('call', 'named_call') or has_call(x.args)
    return any(map(has_call, x.values() if isinstance(x, dict) else x)) if isinstance(x, (list, tuple, dict)) else False

class Parser:
    def __init__(self, source, filename="", known=()):
        """`known`: names that the program has already (a session), they are never std modules"""
        self.ts = lex(source, filename)
        self.bound = set(known)      # the names that the file declares anywhere
        self.modules = set()         # the names of its imports so far
        self.file_modules = set()    # those of them that are files or packages: ALIAS.NAME can be a type
        self.std_used = {}           # std module names that it uses -> the first token
        self.i = 0
        self.in_function = False
        self.loop_depth = 0
        self.above = None            # what `super` is here: None nothing, False a variable, True the parent of the class, or the name of a class without a parent
        self.type_names = set()
    @property
    def t(self): return self.ts[self.i]
    def take(self): t = self.t; self.i += 1; return t
    def accept(self, kind): return self.take() if self.t.kind == kind else None
    def need(self, kind):
        if self.t.kind != kind: self.fail(f'expected {kind}, got {self.t.kind}')
        return self.take()
    def bind(self):
        token = self.need('ID'); self.bound.add(token.value)
        if token.value == 'super': self.above = False
        return token
    def fail(self, message): raise YumiScriptError(message, self.t)
    # the limits of selfhost/parser.yus: levels of values and blocks, steps of a + b + ... and a.b.c..., ?. behind each other, types in types
    MAX_NESTING, MAX_STEPS, MAX_NULLS, MAX_TYPES = 1000, 5000, 100, 100
    nesting = nulls = types_open = blocks_open = 0
    def not_deeper(self, count, most):
        if count > most: self.fail("maximum nesting or recursion depth exceeded")
    def skip(self):
        while self.accept('NL'): pass
    def node(self, kind, token, *args): return Node(kind,args,token)
    def program(self, end='EOF'):
        out = []; self.skip()
        while self.t.kind != end:
            if self.t.kind == 'EOF': self.fail(f'expected {end}')
            statement = self.statement()
            if statement.kind == 'group': out += statement.args[0]
            else: out.append(statement)
            if self.t.kind not in (end,'NL'): self.fail('expected newline or semicolon')
            self.skip()
        if end == 'EOF':       # a std module that is used and not declared anywhere is imported (docs/yep/YEP-0013-imports.md)
            out = [self.node('std_import', token, name, name) for name, token in self.std_used.items() if name not in self.bound] + out
        return out
    def block(self):
        self.need('{'); self.blocks_open += 1; self.not_deeper(self.blocks_open, self.MAX_NESTING); out = self.program('}'); self.blocks_open -= 1; self.need('}'); return out
    def scoped_block(self, function=False):
        previous = self.in_function, self.loop_depth
        if function:
            self.in_function, self.loop_depth = True, 0
        else:
            self.loop_depth += 1
        try:
            return self.block()
        finally:
            self.in_function, self.loop_depth = previous

    def type_spec(self):
        members = []
        self.types_open += 1; self.not_deeper(self.types_open, self.MAX_TYPES)
        while True:
            members.append(self.type_atom())
            if self.accept('?'):
                members.append(TypeSpec('null'))
            if not self.accept('|'):
                break
        self.types_open -= 1
        return members[0] if len(members) == 1 else TypeSpec('union', tuple(members))

    def of_file(self, name):
        """the rest of ALIAS.NAME, a class, interface or enum of an imported file (docs/yep/YEP-0021-types-of-other-files.md): one text with a point; else the name itself"""
        if name in self.file_modules and self.accept('.'):
            return name + '.' + self.need('ID').value
        return name

    def type_atom(self):
        token = self.t
        name = self.take().value
        if token.kind == 'ID' and name in self.type_names and self.t.kind != '[':
            return TypeSpec('nominal', (name,))
        if token.kind == 'ID' and self.t.kind == '.' and name in self.file_modules:
            return TypeSpec('nominal', (self.of_file(name),))
        if token.kind not in ('ID', 'null') or name not in {*PRIMITIVES, *ARITY, 'any'}:
            raise YumiScriptError(f'unknown type: {name}', token)
        args = []
        if name in ARITY and self.t.kind != '[':
            return TypeSpec(name, (TypeSpec('any'),) * ARITY[name])
        if name in ARITY:
            self.need('[')
            for i in range(ARITY[name]):
                if i: self.need(',')
                args.append(self.type_spec())
            self.need(']')
        return TypeSpec(name, tuple(args))

    def annotation(self):
        return self.type_spec() if self.accept(':') else None

    def word(self, name):
        return self.t.kind == 'ID' and self.t.value == name

    def need_word(self, name):
        if not self.word(name):
            self.fail(f'expected {name}')
        return self.take()

    def clause(self, word):
        position = self.i
        self.skip()
        if self.word(word):
            return self.take()
        self.i = position
        return None

    def parameters(self):
        self.need('(')
        params, defaults = {}, {}
        while self.t.kind != ')':
            token = self.bind()
            name = token.value
            if name in params:
                raise YumiScriptError(f'duplicate parameter {name}', token)
            params[name] = self.annotation()
            if self.accept('='):
                defaults[name] = self.expr()
            elif defaults:
                raise YumiScriptError('required parameter after default parameter', token)
            if not self.accept(','):
                break
        self.need(')')
        return params, defaults

    def call_args(self, token, callee):
        positional, named = [], {}
        while self.t.kind != ')':
            if self.t.kind == 'ID' and self.ts[self.i + 1].kind == '=':
                key = self.take()
                self.take()
                if key.value in named:
                    raise YumiScriptError(f'duplicate argument {key.value}', key)
                named[key.value] = self.expr()
            else:
                if named:
                    self.fail('positional argument after named argument')
                positional.append(self.expr())
            if not self.accept(','):
                break
        self.need(')')
        if named:
            return self.node('named_call', token, callee, positional, named)
        return self.node('call', token, callee, positional)

    def record(self, token, kind):
        name = self.bind().value
        if name in PRIMITIVES or name in ('list', 'map', 'any'):
            raise YumiScriptError('reserved type name', token)
        self.type_names.add(name)
        outside = self.above
        params, defaults = self.parameters() if self.t.kind == '(' else ({}, {})
        self.above = outside
        parent = None
        interfaces = []
        if self.word('extends'):
            self.take()
            parent = self.of_file(self.need('ID').value)
        if self.word('implements'):
            self.take()
            while True:
                interfaces.append(self.of_file(self.need('ID').value))
                if not self.accept(','):
                    break
        if kind in ('interface', 'struct') and (parent or interfaces):
            self.fail(f'{kind} cannot declare inheritance')
        if kind == 'interface' and params:
            self.fail('interfaces cannot declare fields')
        methods, own = [], []
        if kind != 'struct' or self.t.kind == '{':
            self.need('{')
            self.skip()
            while self.t.kind != '}':
                if self.t.kind in ('let', 'var'):
                    # a field that the caller does not give (docs/yep/YEP-0026-classes.md): (name, can it change, contract, value)
                    if kind == 'interface': self.fail('interfaces cannot declare fields')
                    if kind == 'struct' and self.t.kind == 'var': self.fail('a field of a struct cannot change: write let')
                    word = self.take()
                    held = self.need('ID')
                    if held.value == 'self': raise YumiScriptError('duplicate or reserved field', held)
                    contract = self.annotation()
                    self.need('=')
                    own.append((held.value, word.kind == 'var', contract, self.expr()))
                    if self.t.kind != '}':
                        self.need('NL')
                        self.skip()
                    continue
                abstract = kind == 'interface'
                if self.word('abstract'):
                    self.take()
                    abstract = True
                self.need('fn')
                method = self.need('ID')
                if outside is not False: self.above = True if parent else name
                arguments, optional = self.parameters()
                if 'self' in arguments:
                    raise YumiScriptError('self is implicit', method)
                result = self.type_spec() if self.accept('->') else None
                body = None if abstract else self.scoped_block(function=True)
                self.above = outside
                methods.append((method.value, arguments, optional, result, body))
                if self.t.kind != '}':
                    self.need('NL')
                    self.skip()
            self.take()
        return self.node('record', token, kind, name, params, defaults, parent, interfaces, methods, own)

    def match_block(self, token):
        subject = self.expr()
        self.need('{')
        self.skip()
        arms = []
        default = []
        while self.word('case'):
            self.take()
            first = self.ts[self.i]
            patterns = [self.expr()]
            while self.accept(','):
                self.skip()
                patterns.append(self.expr())
            condition = self.expr() if self.accept('if') else None
            pattern = patterns[0] if len(patterns) == 1 and condition is None else self.node('cases', first, patterns, condition)
            arms.append((pattern, self.block()))
            self.skip()
        if self.accept('else'):
            default = self.block()
            self.skip()
        self.need('}')
        return self.node('match', token, subject, arms, default)

    def statement(self):
        t = self.t; k = t.kind
        if k == 'ID' and t.value in ('class', 'interface', 'struct', 'enum') and self.ts[self.i+1].kind == 'ID':
            self.take()
            if t.value != 'enum':
                return self.record(t, t.value)
            name = self.bind().value
            if name in PRIMITIVES or name in ('list', 'map', 'any'):
                self.fail('reserved type name')
            self.type_names.add(name)
            self.need('{')
            self.skip()
            names = []
            while self.t.kind != '}':
                item = self.need('ID')
                if item.value in names:
                    raise YumiScriptError('duplicate enum member', item)
                names.append(item.value)
                self.skip()
                if not self.accept(','):
                    break
                self.skip()
            self.need('}')
            return self.node('enum', t, name, names)
        if self.word('abstract') and self.ts[self.i + 1].value == 'class':
            self.take()
            self.need_word('class')
            return self.record(t, 'abstract')
        if self.word('match') and (self.ts[self.i + 1].kind not in ('=', '(', 'NL', 'EOF', '}') or self.ts[self.i + 1].kind == '(' and self.block_follows()):
            self.take()
            return self.match_block(t)
        if k == 'ID' and t.value == 'import' and self.ts[self.i+1].kind == 'STRING':
            self.take()
            path = self.take().value
            if self.t.kind != 'ID' or self.t.value != 'as': self.fail('expected as')
            self.take()
            alias = self.bind().value
            self.modules.add(alias); self.file_modules.add(alias)
            return self.node('import', t, path, alias)
        if self.word('import') and self.ts[self.i + 1].kind == 'ID' and self.ts[self.i + 1].value in ('std', 'pkg'):
            self.take()
            return self.imports(t)
        if self.word('try') and self.ts[self.i + 1].kind == '{':
            self.take()
            body = self.block()
            handler = final = None
            name = None
            if self.clause('catch'):
                name = '\x01e' if self.t.kind == '{' else self.bind().value
                handler = self.block()
            if self.clause('finally'):
                final = self.block()
            if handler is None and final is None:
                self.fail('expected catch or finally')
            return self.node('try', t, body, name, handler, final)
        if self.word('throw') and self.ts[self.i + 1].kind not in ('=', 'NL', 'EOF', '}') and not (self.ts[self.i + 1].kind == '(' and 'throw' in self.bound):
            self.take()
            return self.node('throw', t, self.expr())
        if k in ('let','var'):
            self.take(); names = [(self.bind().value, self.annotation())]
            while self.accept(','): names.append((self.bind().value, self.annotation()))
            self.need('=')
            if len(names) == 1: return self.node('declare',t,names[0][0],self.expr(),k=='var',names[0][1])
            before, parts = self.unpack(t, len(names))
            return self.node('group', t, before + [self.node('declare',t,name,part,k=='var',annotation) for (name, annotation), part in zip(names, parts)])
        if k == 'fn' and self.ts[self.i + 1].kind == 'ID':
            self.take()
            name = self.bind().value
            outer = self.above
            params, defaults = self.parameters()
            result = self.type_spec() if self.accept('->') else None
            body = self.scoped_block(function=True)
            self.above = outer
            if defaults:
                return self.node('fn_defaults', t, name, params, body, result, defaults)
            return self.node('fn', t, name, params, body, result)
        if k == 'if':
            self.take(); cond = self.expr(); yes = self.block(); no = []
            old = self.i; self.skip()
            if self.accept('else'):
                no = [self.statement()] if self.t.kind == 'if' else self.block()
            else: self.i = old
            return self.node('if',t,cond,yes,no)
        if k == 'while':
            self.take(); cond = self.expr(); return self.node('while',t,cond,self.scoped_block())
        if k == 'for':
            self.take(); name = self.bind().value; where = ()
            if self.accept(','):       # for WHERE, WHAT in ...: args are (what, sequence, body, where), docs/yep/YEP-0006-for-with-two-names.md
                second = self.bind()
                if second.value == name: raise YumiScriptError(f'duplicate loop variable {name}', second)
                name, where = second.value, (name,)
            self.need('in'); seq = self.expr()
            return self.node('for',t,name,seq,self.scoped_block(),*where)
        if k == 'return':
            if not self.in_function: self.fail('return outside a function')
            self.take(); return self.node(k,t,None if self.t.kind in ('NL','}','EOF') else self.expr())
        if k in ('break','continue'):
            if not self.loop_depth: self.fail('loop control outside a loop')
            self.take()
            return self.node(k,t)
        if k == 'ID' and self.ts[self.i+1].kind == '=':
            name = self.take().value; self.take(); return self.node('assign',t,name,self.expr())
        expr = self.expr()
        if self.t.kind in ('+=','-=','*=','/='):
            op = self.take().kind[0]
            return self.compound(t, expr, op, self.expr())
        if self.t.kind == ',':          # a, b = b, a (docs/yep/YEP-0012-unpacking.md)
            targets = [expr]
            while self.accept(','): targets.append(self.expr())
            self.need('=')
            for target in targets: self.assignment(t, target, None)
            before, parts = self.unpack(t, len(targets))
            return self.node('if', t, self.node('literal', t, True), before + [self.assignment(t, target, part) for target, part in zip(targets, parts)], [])
        if self.accept('='):
            self.assignment(t, expr, None)
            return self.assignment(t, expr, self.expr())
        return self.node('expr',t,expr)
    def imports(self, t):
        """import std.json, std.files as f: the name of a module is its own when there is no `as` (docs/yep/YEP-0013-imports.md)"""
        out = []
        while True:
            namespace = self.take().value
            self.need('.')
            module = self.need('ID')
            alias = self.bind().value if self.word('as') and self.take() else module.value
            self.bound.add(alias); self.modules.add(alias)
            if namespace == 'pkg': self.file_modules.add(alias)
            plain = alias == module.value and self.ts[self.i - 1] is module
            out.append(self.node(namespace + '_import', module if out or plain else t, module.value, alias))
            if not self.accept(','): break
            if not (self.word('std') or self.word('pkg')): self.fail('expected std.NAME or pkg.NAME')
        return out[0] if len(out) == 1 else self.node('group', t, out)
    def unpack(self, t, count):
        """what stands after `a, b =`: the declarations of hidden names and an expression for each of the `count` names"""
        values = [self.expr()]
        while self.accept(','): values.append(self.expr())
        def hold(i, value):
            name = f'\x01{t.line}:{t.col}:{i}'
            before.append(self.node('declare', t, name, value, False, None))
            return self.node('name', t, name)
        before = []
        if len(values) == 1:
            whole = hold(0, self.hidden_call(t, 'unpack', values[0], self.node('literal', t, count)))
            return before, [self.node('index', t, whole, self.node('literal', t, i)) for i in range(count)]
        if len(values) != count: raise YumiScriptError(f'{count} names, but {len(values)} values', t)
        return before, [hold(i, value) for i, value in enumerate(values)]
    def hidden_call(self, t, name, *args): return self.node('call', t, self.node('name', t, '\x01' + name), list(args))
    def assignment(self, t, target, value):
        """TARGET = VALUE; the value None: only the check that it is a target"""
        keys = []
        base = target
        while base.kind == 'index':
            keys.insert(0, base.args[1]); base = base.args[0]
        if base.kind == 'member': return self.node('field_index_assign', t, *base.args, keys, value) if keys else self.node('member_assign', t, *base.args, value)
        if base.kind != 'name' or not keys and value is None and target is not base: raise YumiScriptError('assignment requires an indexed variable', t)
        return self.node('index_assign', t, base.args[0], keys, value) if keys else self.node('assign', t, base.args[0], value)
    def settle(self, t, target, calm):
        """a target whose parts are computed once: the declarations of hidden names (they start with \\x01, no program can write them) and the target made of them; the
        parts that nothing can change meanwhile (`calm`: what follows has no call) stay"""
        hidden = []
        def once(part):
            if part.kind == 'literal' or part.kind == 'name' and (calm or part.args[0] == 'self'): return part
            name = '\x01%d' % len(hidden)
            hidden.append(self.node('declare', t, name, part, False, None))
            return self.node('name', part.token, name)
        keys = []
        base = target
        while base.kind == 'index':
            keys.insert(0, base.args[1]); base = base.args[0]
        if base.kind == 'member': base = self.node('member', base.token, once(base.args[0]), base.args[1])
        elif base.kind != 'name': raise YumiScriptError('assignment requires an indexed variable', t)
        for key in keys: base = self.node('index', t, base, once(key))
        return hidden, base
    def changing(self, call):
        """TARGET.add(...), .insert, .remove may change the target (docs/yep/YEP-0014-methods-of-values.md): [hidden declarations, the call, what assigns the changed value]"""
        if call.kind != 'call' or call.args[0].kind != 'member' or call.args[0].args[1] not in CHANGERS: return call
        t, (callee, args) = call.token, call.args
        target, method = callee.args
        base = target
        while base.kind == 'index': base = base.args[0]
        if base.kind not in ('name', 'member'): return call
        if target.kind == 'name':
            name = target.args[0]
            if name == 'self' or name in self.modules or name in self.std_used and name not in self.bound: return call
        hidden, target = self.settle(t, target, not has_call(args))
        return self.node('change', t, hidden, self.node('call', t, self.node('member', callee.token, target, method), args), self.assignment(t, target, self.node('name', t, '\x01r')))
    def choice(self, t):
        """if C { A } else { B } as a value (docs/yep/YEP-0011-if-as-a-value.md)"""
        def branch():
            self.need('{'); self.skip(); value = self.expr(); self.skip()
            if self.t.kind != '}': self.fail('a branch of an if that gives a value is one expression')
            self.take(); return value
        condition = self.expr(); yes = branch(); self.skip()
        if not self.accept('else'): self.fail('an if that gives a value needs an else')
        return self.node('choose', t, condition, yes, self.choice(self.take()) if self.t.kind == 'if' else branch())
    def part(self, t, left):
        """[index] or [from:to] (docs/yep/YEP-0010-slices.md)"""
        self.take()
        start = self.node('literal', t, None) if self.t.kind == ':' else self.expr()
        if not self.accept(':'):
            self.need(']')
            return self.node('index', t, left, start)
        stop = self.node('literal', t, None) if self.t.kind == ']' else self.expr()
        self.need(']')
        return self.hidden_call(t, 'cut', left, start, stop)
    PRE = {'or':1,'and':2,'in':4,'not in':4,'==':3,'!=':3,'<':4,'>':4,'<=':4,'>=':4,'+':5,'-':5,'*':6,'/':6,'%':6,'**':8}
    CHAIN = ('<', '<=', '>', '>=', '==')
    def pair(self, second):
        """do `?.` or `??` stand here?  Both characters without a space between them"""
        after = self.ts[self.i + 1] if self.t.kind == '?' else None
        return after is not None and after.kind == second and after.line == self.t.line and after.col == self.t.col + 1
    def unless_null(self, t, value, make):
        """VALUE ?? OTHER and VALUE?.NAME (docs/yep/YEP-0030-short-ways-with-null.md): make(the value) builds `if VALUE == null { ... } else { ... }`; what has a call in it is worked out once"""
        def calm(n): return n.kind == 'name' or n.kind == 'member' and calm(n.args[0]) or n.kind == 'index' and calm(n.args[0]) and n.args[1].kind in ('literal', 'name')
        if calm(value): return make(value)
        name = f'\x01q{t.line}:{t.col}'
        return self.node('once', t, name, value, make(Node('name', (name,), value.token)))
    def is_null(self, t, value): return self.node('binary', t, '==', value, self.node('literal', t, None))
    def instead(self, left):
        self.take(); t = self.take(); self.skip_lines(); other = self.expr(5)
        return self.unless_null(t, left, lambda value: self.node('choose', t, self.is_null(t, value), other, value))
    def maybe(self, start, left):
        """LEFT?.NAME and everything that follows in the same chain: nothing of it is worked out when LEFT is null"""
        self.take(); dot = self.take(); name = self.need('ID').value
        return self.unless_null(dot, left, lambda value: self.node('choose', dot, self.is_null(dot, value), self.node('literal', dot, None),
            self.chain_of(start, self.node('member', dot, value, name))))
    def maybe_part(self, start, left):
        """LEFT?[KEY] and the rest of its chain: null when LEFT is null or has no such key or place; LEFT?[A:B]: null when LEFT is null"""
        self.take(); t = self.t
        def nothing(): return self.node('literal', t, None)
        def of(value):
            found = self.part(t, value)
            if found.kind != 'index': return self.node('choose', t, self.is_null(t, value), nothing(), self.chain_of(start, found))
            key = found.args[1]
            def there(key): return self.node('choose', t, self.hidden_call(t, 'gap', value, key), nothing(), self.chain_of(start, self.node('index', t, value, key)))
            if key.kind in ('literal', 'name'): return there(key)
            name = f'\x01j{t.line}:{t.col}'
            return self.node('choose', t, self.is_null(t, value), nothing(), self.node('once', t, name, key, there(Node('name', (name,), key.token))))
        return self.unless_null(t, left, of)
    def chain_of(self, start, left):
        """what stands behind a value without a space of its own: .NAME, (...), [...], ?.NAME, ?[KEY]"""
        steps = 0
        while True:
            op = self.t.kind
            steps += 1; self.not_deeper(steps, self.MAX_STEPS)
            if op == '.':
                dot = self.take()
                left = self.node('member', dot, left, self.need('ID').value)
            elif op == '(':
                self.take(); left = self.changing(self.call_args(start, left))
            elif op == '[': left = self.part(start, left)
            elif self.pair('.') or self.pair('['):
                self.nulls += 1; self.not_deeper(self.nulls, self.MAX_NULLS)
                made = self.maybe(start, left) if self.pair('.') else self.maybe_part(start, left)
                self.nulls -= 1
                return made
            else: return left
    def comparison(self, t, left):
        """A OP B OP C ...: a chain like 0 < x < 10 (docs/yep/YEP-0016-between.md), else the binary operators by their precedence"""
        operands, starts, ops = [left], [t], []
        while True:
            op = self.t.kind
            if op == 'not' and self.ts[self.i + 1].kind == 'in': op = 'not in'
            if self.PRE.get(op) not in (3, 4): break
            if op == 'not in': self.take()
            self.take(); self.skip_lines()
            starts.append(self.t); ops.append(op); self.not_deeper(len(ops), self.MAX_NESTING); right = self.expr(5)
            while self.pair('?'): right = self.instead(right)
            operands.append(right)
        if len(ops) > 1 and all(op in self.CHAIN for op in ops): return self.chain(t, operands[0], ops, operands[1:], 0)
        for level in (4, 3):
            i = 0
            while i < len(ops):
                if self.PRE[ops[i]] == level:
                    operands[i:i + 2] = [self.node('binary', starts[i], ops.pop(i), operands[i], operands[i + 1])]
                    starts.pop(i + 1)
                else: i += 1
        return operands[0]
    def chain(self, t, first, ops, rest, depth):
        """FIRST OP B OP C ...: every value is computed once, from the left, and nothing after the first false"""
        if len(ops) == 1: return self.node('binary', t, ops[0], first, rest[0])
        second, held = rest[0], has_call(rest[0])
        name, before = f'\x01b{depth}', f'\x01a{depth}'
        here = first
        if held:
            if first.kind != 'literal': here = Node('name', (before,), first.token)
            second = Node('name', (name,), second.token)
        made = self.node('binary', t, 'and', self.node('binary', t, ops[0], here, second), self.chain(t, second, ops[1:], rest[1:], depth + 1))
        if held:
            made = self.node('once', t, name, rest[0], made)
            if here is not first: made = self.node('once', t, before, first, made)
        return made
    def expr(self, minimum=0):
        self.nesting += 1; self.not_deeper(self.nesting, self.MAX_NESTING)
        made = self.expr_inner(minimum)
        self.nesting -= 1
        return made
    def expr_inner(self, minimum):
        t = self.take(); k = t.kind
        if k in ('NUMBER','STRING','true','false','null'):
            left = self.node('literal',t,{'true':True,'false':False,'null':None}.get(k,t.value))
        elif k == 'FSTRING':
            parts = []
            for piece in t.parts or (t.value,):
                if isinstance(piece, str): parts += self.text_parts(piece, t)
                else:
                    outer = self.ts, self.i
                    self.ts, self.i = piece, 0
                    try:
                        value = self.expr()
                        if self.t.kind == 'FORMAT': value = self.hidden_call(self.t, 'form', value, self.node('literal', self.t, self.take().value))
                        parts.append(value); self.need('}')
                    finally: self.ts, self.i = outer
            left = self.node('template', t, parts)
        elif k == 'fn':
            outer = self.above
            params, defaults = self.parameters()
            result = self.type_spec() if self.accept('->') else None
            if self.t.kind == '{':
                body = self.scoped_block(True)
            else:
                self.need('=>')
                body = [self.node('return', t, self.expr())]
            self.above = outer
            left = self.node('lambda', t, params, body, result, defaults)
        elif k == 'if': left = self.choice(t)
        elif k == 'ID':
            if t.value == 'super' and self.above and self.t.kind == '.':
                # super.NAME(...): the method that the class would have without its own (docs/yep/YEP-0026-classes.md)
                if self.above is not True: raise YumiScriptError(f'{self.above} has no parent, so there is no super', t)
                dot = self.take()
                name = self.need('ID').value
                if self.t.kind != '(': raise YumiScriptError(f'super is for calls: super.{name}(...)', t)
                left = self.node('super', dot, name, self.node('name', t, 'self'))
            else: left = self.node('name',t,t.value)
            if t.value in std_names(): self.std_used.setdefault(t.value, t)
        elif k in ('-','+','!','not'): left = self.node('unary',t,k,self.expr(7 if k in ('-','+') else 3))
        elif k == '(':
            if self.accept(')'):
                left = self.node('tuple', t, [])
            else:
                first = self.expr()
                if self.accept(','):
                    left = self.node('tuple', t, [first, *self.items(')')])
                else:
                    self.need(')')
                    left = first
        elif k == '@':
            self.need('{')
            left = self.node('set', t, self.items('}'))
        elif k == '[': left = self.node('list',t,self.items(']'))
        elif k == '{':
            pairs=[]; self.skip_lines()
            if self.t.kind != '}':
                while True:
                    key=self.expr(); self.need(':'); self.skip_lines(); pairs.append((key,self.expr())); self.skip_lines()
                    if not self.accept(','): break
                    self.skip_lines()
                    if self.t.kind == '}': break
            self.need('}'); left=self.node('map',t,pairs)
        else: raise YumiScriptError(f'expected expression, got {k}', t)
        steps = 0
        while True:
            left = self.chain_of(t, left)
            steps += 1; self.not_deeper(steps, self.MAX_STEPS)
            op=self.t.kind
            if minimum <= 4 and self.pair('?'):
                left = self.instead(left); continue
            if op == 'not' and self.ts[self.i + 1].kind == 'in': op = 'not in'
            if op == 'ID' and self.t.value == 'div' and minimum <= 6:
                # a div b (docs/yep/YEP-0017-div.md): the word stands where only an operator can
                self.take(); self.skip_lines(); left = self.hidden_call(t, 'div', left, self.expr(7)); continue
            if op == 'ID' and self.t.value == 'is' and minimum <= 4:
                # value is TYPE (docs/yep/YEP-0026-classes.md): a word only here, where no name can stand
                word = self.take()
                if self.t.kind in ('NUMBER', 'STRING', 'FSTRING', 'true', 'false'): raise YumiScriptError('`is` asks for a type; two values are compared with ==', word)
                left = self.node('is', word, left, self.type_spec()); continue
            p=self.PRE.get(op,-1)
            if p < minimum: break
            if p in (3, 4):
                left = self.comparison(t, left); continue
            self.take(); self.skip_lines(); right=self.expr(p if op=='**' else p+1); left=self.node('binary',t,op,left,right)
        return left
    def compound(self, t, target, op, value):
        """TARGET op= VALUE (docs/yep/YEP-0009-compound-assignment.md) as an ordinary assignment"""
        hidden, target = self.settle(t, target, not has_call(value))
        done = self.assignment(t, target, self.node('binary', t, op, target, value))
        return self.node('if', t, self.node('literal', t, True), hidden + [done], []) if hidden else done
    def text_parts(self, text, t):
        """the pieces of the text of an f-string: texts and a name for each $name ($$ is the character $)"""
        parts = []
        position = 0
        for match in re.finditer(r'\$(?:\$|[^\W\d]\w*)', text):
            parts.append(text[position:match.start()])
            name = match.group()[1:]
            parts.append('$' if name == '$' else self.node('name', t, name))
            position = match.end()
        return parts + [text[position:]]
    def block_follows(self):
        """`match (x) {`, as other languages write it, is no call of a function `match`: behind the value a block begins on the same line"""
        depth = 0; i = self.i + 1
        while self.ts[i].kind not in ('NL', 'EOF'):
            k = self.ts[i].kind
            if k == '{' and depth == 0: return self.ts[i-1].kind in (')', ']', 'ID', 'NUMBER', 'STRING', 'FSTRING', 'true', 'false', 'null')
            depth += (k in ('(', '[', '{')) - (k in (')', ']', '}')); i += 1
        return False
    def skip_lines(self):
        """Line ends where a map, a set or an expression cannot end yet (YEP-0003); a `;` still ends the statement."""
        while self.t.kind == 'NL' and self.t.value == '\n': self.take()
    def items(self,end):
        out=[]; self.skip_lines()
        if self.t.kind != end:
            while True:
                out.append(self.expr()); self.skip_lines()
                if not self.accept(','): break
                self.skip_lines()
                if self.t.kind == end: break
        self.need(end); return out


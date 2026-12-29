"""Checked integer/boolean YumiScript backend for GCC/Clang hosts."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .frontend import YumiScriptError, Parser

PRELUDE = r"""
#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
static void overflow(void) { fputs("YumiScript error: integer overflow\n", stderr); exit(1); }
static int64_t add(int64_t a,int64_t b) {
    int64_t r; if (__builtin_add_overflow(a,b,&r)) overflow(); return r;
}
static int64_t sub(int64_t a,int64_t b) {
    int64_t r; if (__builtin_sub_overflow(a,b,&r)) overflow(); return r;
}
static int64_t mul(int64_t a,int64_t b) {
    int64_t r; if (__builtin_mul_overflow(a,b,&r)) overflow(); return r;
}
"""
BUILTINS = set('print input len range int float str abs min max sum round append ord chr'.split())


class Emitter:
    def __init__(self, target="c"):
        self.target = target
        self.lines = []
        self.scopes = [{}]
        self.serial = 0

    def lookup(self, name, node):
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        raise YumiScriptError(f'native: unknown variable {name}', node.token)

    def expr(self, node):
        k, a = node.kind, node.args
        if k == 'literal':
            x = a[0]
            if type(x) is bool:
                return str(x).lower(), 'bool'
            if type(x) is int and 0 <= x < (1 << 63):
                return (f'{x}n' if self.target == 'js' else f'INT64_C({x})'), 'int'
        elif k == 'name':
            symbol, kind, _ = self.lookup(a[0], node)
            return symbol, kind
        elif k == 'unary':
            op, operand = a
            val, kind = self.expr(operand)
            if op in ('not', '!'):
                return f'(!({val}))', 'bool'
            if kind == 'int' and op in ('-', '+'):
                return (f'sub({"0n" if self.target == "js" else "0"},{val})'  if op == '-' else val), kind
        elif k == 'binary':
            op, lhs, rhs = a
            left, lt = self.expr(lhs)
            right, rt = self.expr(rhs)
            if op in ('and', 'or'):
                cop = '&&' if op == 'and' else '||'
                expression = f'(({left}) {cop} ({right}))'
                return (f'Boolean({expression})' if self.target == 'js' else expression), 'bool'
            if lt == rt and op in ('<', '<=', '==', '!=', '>', '>='):
                return f'(({left}) {op} ({right}))', 'bool'
            if lt == rt == 'int' and op in ('+', '-', '*'):
                helper = {'+': 'add', '-': 'sub', '*': 'mul'}[op]
                return f'{helper}({left},{right})', 'int'
        raise YumiScriptError(f'native: unsupported {k} expression or operand types', node.token)

    def block(self, nodes):
        self.lines.append('{')
        self.scopes.append({})
        for node in nodes:
            self.statement(node)
        self.scopes.pop()
        self.lines.append('}')

    def statement(self, node):
        k, a = node.kind, node.args
        if k == 'declare':
            name, expr, mutable, annotation = a
            scope = self.scopes[-1]
            if name in scope or (len(self.scopes) == 1 and name in BUILTINS):
                raise YumiScriptError(f'{name} already declared', node.token)
            value, kind = self.expr(expr)
            if annotation and str(annotation) not in (kind, 'any'):
                raise YumiScriptError('native: unsupported or incompatible annotation', node.token)
            self.serial += 1
            symbol = f'v{self.serial}'
            scope[name] = symbol, kind, mutable
            ctype = 'int64_t' if kind == 'int' else 'bool'
            declaration = 'let' if self.target == 'js' else ctype
            self.lines.append(f'{declaration} {symbol} = {value};')
        elif k == 'assign':
            symbol, kind, mutable = self.lookup(a[0], node)
            value, actual = self.expr(a[1])
            if not mutable or actual != kind:
                raise YumiScriptError('native: assignment requires mutable binding of same type', node.token)
            self.lines.append(f'{symbol} = {value};')
        elif k in ('if', 'while'):
            condition, _ = self.expr(a[0])
            self.lines.append(f'{k} ({condition})')
            self.block(a[1])
            if k == 'if' and a[2]:
                self.lines.append('else')
                self.block(a[2])
        elif k in ('break', 'continue'):
            self.lines.append(k + ';')
        elif k == 'expr' and a[0].kind == 'call':
            callee, args = a[0].args
            if callee.kind != 'name' or callee.args != ('print',) or len(args) != 1 or any('print' in s for s in self.scopes):
                raise YumiScriptError('native: only print(int_or_bool) is supported', node.token)
            value, kind = self.expr(args[0])
            if self.target == 'js':
                self.lines.append(f'output(String({value}));')
            elif kind == 'int':
                self.lines.append(f'printf("%" PRId64 "\\n", (int64_t)({value}));')
            else:
                self.lines.append(f'puts(({value}) ? "true" : "false");')
        else:
            raise YumiScriptError(f'native: unsupported statement {k}', node.token)


def emit_c(source, filename=''):
    emitter = Emitter()
    for node in Parser(source, filename).program():
        emitter.statement(node)
    return PRELUDE + '\nint main(void) {\n' + '\n'.join(emitter.lines) + '\nreturn 0;\n}\n'


def build(source, filename, target):
    code = emit_c(source, filename)
    compiler = next((path for name in ('cc', 'gcc', 'clang') if (path := shutil.which(name))), None)
    if compiler is None:
        raise YumiScriptError('native: install GCC or Clang')
    target = Path(target).absolute()
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        src = Path(tmp) / 'program.c'
        binary = Path(tmp) / ('program.exe' if os.name == 'nt' else 'program')
        src.write_text(code, encoding='utf-8')
        proc = subprocess.run([compiler, '-std=c11', '-O2', str(src), '-o', str(binary)],
                              capture_output=True, text=True, timeout=60)
        if proc.returncode:
            raise YumiScriptError('native toolchain: ' + proc.stderr[:1500])
        os.replace(binary, target)

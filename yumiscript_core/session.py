"""Interactive tools for execution of local YumiScript programs."""
import cProfile
import pstats
from pathlib import Path
import sys

from . import runtime
from . import fsprobe
from .frontend import YumiScriptError, lex


def repl():
    env = runtime.root()
    pending = []
    interactive = sys.stdin.isatty()
    while True:
        try:
            line = input(('... ' if pending else 'yumiscript> ') if interactive else '')
        except EOFError:
            if pending:
                runtime.execute('\n'.join(pending), env, filename='<repl>')
            return 0
        except KeyboardInterrupt:
            pending.clear()
            print()
            continue
        if not pending and line.strip() == ':quit':
            return 0
        pending.append(line)
        source = '\n'.join(pending)
        try:
            tokens = lex(source)
            depth = sum(t.kind in ('(', '[', '{') for t in tokens) - sum(
                t.kind in (')', ']', '}') for t in tokens)
            if depth > 0 and line.strip():
                continue
            runtime.execute(source, env, filename='<repl>')
        except (YumiScriptError, RecursionError) as exc:
            print(f'YumiScript error: {exc}', file=sys.stderr)
        pending.clear()


def break_target(word, current):
    """`LINE` (a line of the file of the stop) or `FILE:LINE` (a path next to the file of the stop, or an absolute one) -> (source, line) or None.
    The YumiScript debugger (selfhost/vm/yumiscript_vm.yus dbg_parse_target) takes the same words; it also finds a file by the end of a loaded path."""
    name, _, number = word.rpartition(':')
    if not (number.isascii() and number.isdigit()):
        return None
    if not name:
        return current, int(number)
    candidate = Path(name)
    if not candidate.is_absolute():
        candidate = Path(current).parent / name
    try:
        if not fsprobe.is_file(candidate):
            return None
        return str(candidate.resolve()), int(number)
    except OSError:
        return None


def debugger(path):
    """Stop before a YumiScript statement. No Python evaluation at the prompt."""
    breaks = set()
    stepping = True
    target = Path(path).resolve()

    def trace(frame, event, arg):
        nonlocal stepping
        if event != 'call' or frame.f_code is not runtime.step.__code__:
            return None
        node = frame.f_locals['n']
        token = node.token
        if not stepping and (token.source, token.line) not in breaks:
            return None
        print(f'{token.source}:{token.line} {node.kind}', file=sys.stderr)
        while True:
            try:
                words = input('(yumiscript) ').split()
            except EOFError:
                words = ['continue']
            command = words[0] if words else 'step'
            if command in ('c', 'continue', 's', 'step'):
                stepping = command in ('s', 'step')
                return None
            if command in ('q', 'quit'):
                raise KeyboardInterrupt
            if command == 'break' and len(words) == 2:
                where = break_target(words[1], token.source)
                if where is None:
                    print(f'no such file or line: {words[1]}', file=sys.stderr)
                else:
                    breaks.add(where)
            elif command == 'print' and len(words) == 2:
                try:
                    print(runtime.display(frame.f_locals['e'].get(words[1])))
                except YumiScriptError as exc:
                    print(exc, file=sys.stderr)
            else:
                print('step | continue | break [FILE:]LINE | print NAME | quit', file=sys.stderr)

    previous = sys.gettrace()
    try:
        sys.settrace(trace)
        runtime.execute_file(target)
    finally:
        sys.settrace(previous)


def profile(path):
    profiler = cProfile.Profile()
    try:
        profiler.runcall(runtime.execute_file, path)
    finally:
        pstats.Stats(profiler, stream=sys.stderr).strip_dirs().sort_stats('cumulative').print_stats(20)

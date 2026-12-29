#!/usr/bin/env python3
"""YumiScript command-line entry point and compatible embedding API."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

from yumiscript_core.frontend import YumiScriptError, Node, Parser, Token, lex
from yumiscript_core.runtime import Env, execute, execute_file, root
from yumiscript_core.version import VERSION
from yumiscript_core import fsprobe

PACKAGE_COMMANDS = {'init', 'add', 'remove', 'install', 'update', 'publish', 'clean'}
EDITOR_COMMANDS = {'check', 'lint', 'fmt', 'doc', 'lsp'}


def write_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            out.write(data)
            out.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def entry(file):
    if file:
        return Path(file)
    from yumiscript_core.ypm import project_entry
    try:
        return project_entry(Path.cwd())
    except ValueError as exc:
        raise YumiScriptError(str(exc)) from None


def compile_file(path):
    from yumiscript_core.bytecode import compile_source
    return compile_source(path.read_text(encoding='utf-8'), str(path.resolve()))


def read_ybc(path, limit):
    with path.open('rb') as stream:
        return stream.read(limit + 1)


def run_vm(path, limit, cached=False, source_root=None):
    from yumiscript_core.bytecode import MAX_BYTES, compile_source, dumps, loads, run_program
    if path.suffix == '.ybc':
        program = loads(read_ybc(path, MAX_BYTES))
    elif cached:
        raw = path.read_bytes()
        identity = '\0'.join([VERSION, str(path.resolve())]).encode() + b'\0' + raw
        cache = path.parent / '.yumiscript-cache' / (hashlib.sha256(identity).hexdigest()+'.ybc')
        try:
            program = loads(read_ybc(cache, MAX_BYTES))
        except (FileNotFoundError, YumiScriptError):
            program = compile_source(raw.decode('utf-8'), str(path.resolve()))
            write_atomic(cache, dumps(program))
    else:
        program = compile_file(path)
    source_entry = path if path.suffix != '.ybc' else None
    if source_root is not None:
        if path.suffix != '.ybc':
            raise YumiScriptError('--source-root is for saved .ybc files')
        original = Path(program.source).name
        if not original.endswith(('.yus', '.yumiscript')):
            raise YumiScriptError('bytecode has no original .yus filename')
        source_entry = source_root / original
    run_program(program, max_steps=limit, entry_path=source_entry)


def test_files(target):
    path = Path(target)
    if fsprobe.is_file(path):
        files = [path]
    else:
        files = sorted(path.rglob('test_*.yus')) if fsprobe.is_dir(path) else []
    if not files:
        raise YumiScriptError(f'no test_*.yus files under {path}')
    failures = 0
    for file in files:
        try:
            execute_file(file)
            print('PASS', file)
        except (OSError, YumiScriptError, RecursionError) as exc:
            if isinstance(exc, YumiScriptError):
                from yumiscript_core.diagnostic import describe
                print('FAIL', file, describe(exc), file=sys.stderr)
            else:
                print('FAIL', file, exc, file=sys.stderr)
            failures += 1
    print(f'{len(files)-failures}/{len(files)} passed')
    return int(bool(failures))


COMMAND_NAMES = {'version', 'run', 'build', 'compile', 'disasm', 'test', 'repl', 'debug', 'profile', 'doctor',
                 'playground', 'dev', 'deploy', 'rollback', 'telegram-sim'} | PACKAGE_COMMANDS | EDITOR_COMMANDS


RUN_FLAGS, RUN_VALUES = ('--vm', '--cache'), ('--release', '--source-root', '--max-steps', '--workers')


def split_run_args(argv):
    """`yumiscript run FILE ARGS...`: from the first word behind the file that is no option of `run` everything belongs to the program."""
    at, seen = 1, False
    while at < len(argv):
        word = argv[at]
        if word in RUN_VALUES:
            at += 2
        elif word in RUN_FLAGS or word.split('=')[0] in RUN_VALUES or (word.startswith('-') and not seen):
            at += 1
        elif not seen:
            seen, at = True, at + 1
        else:
            break
    return argv[:at], argv[at:]


def split_program_args(argv):
    """`yumiscript run FILE [options] ARGS...` or `... -- ARGS...` (std.cli.args)."""
    if argv and argv[0] == 'run' and '--release' not in argv:
        head, rest = split_run_args(argv[:argv.index('--')] if '--' in argv else argv)
        if rest:
            return head, rest + (argv[argv.index('--'):] if '--' in argv else [])
    if '--' not in argv:
        return argv, []
    head = argv.index('--')
    if argv[0] == '-c' or (argv[0] != 'run' and argv[0] in COMMAND_NAMES):
        return argv, []
    return argv[:head], argv[head + 1:]


def dispatch(argv):
    if argv and not argv[0].startswith('-') and Path(argv[0]).suffix in ('.yus', '.yumiscript', '.ybc'):
        argv = ['run', *argv]
    argv, program_args = split_program_args(argv)
    if argv and argv[0] in PACKAGE_COMMANDS:
        from yumiscript_core.ypm import dispatch as packages
        return packages(argv)
    if argv and argv[0] in EDITOR_COMMANDS:
        from yumiscript_core.tooling import command
        return command(argv[0], argv[1:])
    commands = {'version', 'run', 'build', 'compile', 'disasm', 'test', 'repl',
                'debug', 'profile', 'doctor', 'playground', 'dev', 'deploy', 'rollback', 'telegram-sim'}
    if not argv or argv[0] in ('-h','--help'):
        print('YumiScript ' + VERSION)
        print('yumiscript FILE.yus | yumiscript -c CODE | yumiscript COMMAND --help')
        print('Commands: ' + ' '.join(sorted(commands | PACKAGE_COMMANDS | EDITOR_COMMANDS)))
        return 0
    if argv[0] == '--version':
        argv = ['version', *argv[1:]]
    if argv[0] == '-c':
        p = argparse.ArgumentParser(prog='yumiscript -c')
        p.add_argument('code')
        execute(p.parse_args(argv[1:]).code)
        return 0
    if argv[0] not in commands:
        p = argparse.ArgumentParser(prog='yumiscript')
        p.add_argument('file')
        return dispatch(['run', p.parse_args(argv).file])
    name = argv[0]
    p = argparse.ArgumentParser(prog=f'yumiscript {name}')
    if name in ('run','build','compile','disasm','profile','debug'):
        p.add_argument('file', nargs='?')
    if name == 'run':
        p.add_argument('--release', type=Path, help='run the selected local release')
        p.add_argument('--vm', action='store_true')
        p.add_argument('--source-root', type=Path, help='directory containing relocated source modules')
        p.add_argument('--cache', action='store_true', help='cache compiled VM bytecode beside source')
        p.add_argument('--max-steps', type=int, default=1 << 62)
        p.add_argument('--workers', type=int, default=1, metavar='N',
                       help='serve the web app from N processes on one port (sessions and login limits are shared; see docs/WORKERS.md)')
    if name in ('build','compile'):
        p.add_argument('-o','--output')
        target = p.add_mutually_exclusive_group()
        target.add_argument('--web', action='store_true', help='standalone browser HTML')
        target.add_argument('--native', action='store_true', help='checked integer/boolean native subset')
    if name == 'telegram-sim':
        p.add_argument('scenario', nargs='?', help='JSON file: a list of updates or {"updates": [...], "failures": {...}, "expect": [...]}')
        p.add_argument('--port', type=int, default=8081, help='port for the simulator (default 8081)')
        p.add_argument('--run', nargs='?', const='', metavar='BOT.yus', help='start your bot against the simulator, run the scenario and check the result')
        p.add_argument('--redeliver', action='store_true', help='with --run: redeliver every update and check the bot does not answer twice')
        p.add_argument('--timeout', type=float, default=30.0, help='with --run: seconds to wait for the bot (default 30)')
    if name == 'test':
        p.add_argument('target', nargs='?', help='a test file or a folder with test files')
        p.add_argument('names', nargs='*', help='only these functions test_...')
    if name in ('deploy', 'rollback'):
        p.add_argument('--to', required=True, type=Path, help='explicit local deployment directory')
    opts = p.parse_args(argv[1:])
    if name in ('deploy', 'rollback'):
        from yumiscript_core.releases import deploy, rollback
        try:
            revision, said = deploy(opts.to, Path.cwd()) if name == 'deploy' else (rollback(opts.to), '')
        except ValueError as exc:
            raise YumiScriptError(str(exc)) from None
        print(end=said)
        print(f'Selected {revision}. Restart the application to use it.')
    elif name == 'telegram-sim':
        from yumiscript_core import telegram_sim
        try:
            scenario = telegram_sim.load_scenario(opts.scenario) if opts.scenario else {'updates': [], 'failures': {}, 'expect': [], 'redeliver': False}
            if opts.run is None:
                return telegram_sim.serve_forever(scenario, opts.port)
            bot_file = Path(opts.run).resolve() if opts.run else entry(None).resolve()
            return telegram_sim.run_checked(scenario, bot_file, Path.cwd(),
                                            opts.redeliver or scenario['redeliver'], opts.timeout)
        except ValueError as exc:
            raise YumiScriptError(str(exc)) from None
    elif name == 'dev':
        from yumiscript_core.watch import watch
        try:
            watch(Path.cwd())
        except ValueError as exc:
            raise YumiScriptError(str(exc)) from None
    elif name == 'version':
        print(f'YumiScript {VERSION}')
    elif name == 'doctor':
        print(f'YumiScript {VERSION}\nPython {platform.python_version()}\n{platform.platform()}')
        print('C compiler:', next((x for x in ('cc','gcc','clang') if shutil.which(x)), 'unavailable'))
    elif name == 'test':
        from yumiscript_core.ypm import PackageError, root_of
        wrong = [one for one in opts.names if not one.startswith('test_')]
        if wrong:
            print('usage: yumiscript test [-h] [target] [names ...]\nyumiscript test: error: unrecognized arguments: ' + ' '.join(wrong), file=sys.stderr)
            return 2
        if opts.names or (opts.target or '').startswith('test_') and not fsprobe.exists(Path(opts.target)) and Path(opts.target).name == opts.target and '.' not in opts.target:
            raise YumiScriptError('the Python version runs whole test files, it cannot choose functions')
        if opts.target is not None:
            return test_files(opts.target)
        try:
            base = root_of(Path.cwd())
        except PackageError:
            base = Path.cwd()
        return test_files(base / 'tests')
    elif name == 'repl':
        from yumiscript_core.session import repl
        return repl()
    elif name == 'playground':
        from yumiscript_core.playground import launch
        launch()
    else:
        if name == 'run' and opts.release:
            from yumiscript_core.releases import release_entry
            if opts.file:
                p.error('choose a file or --release')
            try:
                path = release_entry(opts.release)
                import re
                os.environ["YUMI_APP_FILES"] = re.match(r"(.*/releases/[0-9a-f]{64})/", path.as_posix())[1]
            except ValueError as exc:
                raise YumiScriptError(str(exc)) from None
        else:
            path = entry(opts.file)
        if name == 'run' and opts.workers != 1:
            from yumiscript_core.workers import run_supervised, info
            if info() is not None:
                raise YumiScriptError('--workers cannot be nested')
            here = str(Path(__file__).resolve().parent)
            child = [sys.executable, '-c', 'import sys; sys.path.insert(0, sys.argv[1]); from yumiscript import main; sys.exit(main(sys.argv[2:]))', here, 'run', str(path)]
            for flag, on in (('--vm', opts.vm), ('--cache', opts.cache)):
                if on:
                    child.append(flag)
            if opts.source_root:
                child += ['--source-root', str(opts.source_root)]
            child += ['--max-steps', str(opts.max_steps)]
            return run_supervised(opts.workers, child)
        if name == 'run':
            from yumiscript_core import stdlib
            stdlib.set_program(path, program_args)
            if opts.vm or opts.cache or opts.source_root or path.suffix == '.ybc':
                run_vm(path, opts.max_steps, opts.cache, opts.source_root)
            else:
                execute_file(path)
        elif name in ('compile','build'):
            suffix = ('.exe' if os.name == 'nt' else '.bin') if opts.native else '.ybc'
            if opts.web:
                suffix = '.html'
            default = path.with_suffix(suffix)
            if name == 'build':
                default = Path('build') / default.name
            out = Path(opts.output) if opts.output else default
            if out.resolve() == path.resolve():
                raise YumiScriptError('output would overwrite the source file')
            if opts.web:
                from yumiscript_core.playground import standalone_html
                write_atomic(out, standalone_html(path.read_text(encoding="utf-8")).encode())
            elif opts.native:
                from yumiscript_core.native import build
                out.parent.mkdir(parents=True, exist_ok=True)
                build(path.read_text(encoding='utf-8'), str(path.resolve()), out)
            else:
                from yumiscript_core.bytecode import dumps
                write_atomic(out, dumps(compile_file(path)))
            print(out)
        elif name == 'disasm':
            from yumiscript_core.bytecode import MAX_BYTES, disassemble, loads
            program = loads(read_ybc(path, MAX_BYTES)) if path.suffix == '.ybc' else compile_file(path)
            print(disassemble(program))
        else:
            from yumiscript_core.session import debugger, profile
            (debugger if name == 'debug' else profile)(path)
    return 0


def main(argv=None):
    sys.setrecursionlimit(max(40000, sys.getrecursionlimit()))      # a call in a program is several in here (docs/yep/YEP-0033-deep-recursion.md)
    try:
        return dispatch(sys.argv[1:] if argv is None else argv)
    except YumiScriptError as exc:
        from yumiscript_core.diagnostic import describe
        args = sys.argv[1:] if argv is None else argv
        inline = args[1] if len(args) > 1 and args[0] == '-c' else None
        print(f'YumiScript error: {describe(exc, inline)}', file=sys.stderr)
        return 1
    except (OSError, UnicodeError, RecursionError, subprocess.TimeoutExpired) as exc:
        print(f'YumiScript error: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())

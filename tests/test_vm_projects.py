from pathlib import Path
import shutil
import tempfile
import unittest

from test_workflow import cli
from yumiscript import YumiScriptError, execute, root
from yumiscript_core.runtime import Loader
from yumiscript_core.bytecode import compile_source, dumps, loads, run_program


class VMProjects(unittest.TestCase):
    def tree(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_import_identity_defaults_and_mbcs(self):
        base = self.tree()
        path = base/'p'
        path.mkdir()
        (path/'shared.yus').write_text('var n=0; fn next(step=1) { n=n+step; return n }; let _secret=3')
        (path/'api.yus').write_text('fn go() { import "shared.yus" as data; return data.next(step=2) }')
        main = path/'main.yus'
        main.write_text('import "api.yus" as a; import "./shared.yus" as b; print(a.go(), b.next())')
        args = ('run','--vm',main)
        self.assertEqual(cli(*args,cwd=base).stdout, cli('run',main,cwd=base).stdout)
        ybc = base/'other.ybc'
        cli('compile',main,'-o',ybc,cwd=base)
        self.assertEqual(cli('run',ybc,cwd=base).stdout.strip(),'2 3')
        moved = base/'new'
        shutil.move(path, moved)
        self.assertEqual(cli('run',ybc,'--source-root',moved,cwd=base).stdout.strip(),'2 3')

    def test_cycle_private_error_and_shared_budget(self):
        base = self.tree()
        main = base/'main.yus'
        lib = base/'lib.yus'
        for fragment, entry, dependency in [
            ('circular import: main.yus -> lib.yus -> main.yus',
             'import "lib.yus" as lib','import "main.yus" as main'),
            ('lib.yus:1:9: unknown name: missing',
             'import "lib.yus" as lib','let x = missing'),
            ('unknown public module member: _private',
             'import "lib.yus" as lib; print(lib._private)','let _private = 2'),
            ('VM instruction limit exceeded',
             'import "lib.yus" as lib','while true {}'),
            ('field cannot be assigned: x',
             'import "lib.yus" as lib; let p=lib.Point(2); p.x=3','struct Point(x: int)'),
        ]:
            with self.subTest(fragment=fragment):
                main.write_text(entry)
                lib.write_text(dependency)
                result = cli('run','--vm','--max-steps','30',main,cwd=base,ok=False)
                self.assertEqual(result.returncode,1)
                self.assertIn(fragment,result.stderr)

    def test_package_import(self):
        base = self.tree()
        for project in ('demo','lib'):
            cli('init',project,cwd=base)
        (base/'lib/src/main.yus').write_text('let value = 42')
        (base/'demo/src/main.yus').write_text('import pkg.lib as lib; print(lib.value)')
        cli('add','lib','--path','../lib',cwd=base/'demo')
        ast = cli('run',cwd=base/'demo')
        vm = cli('run','--vm',cwd=base/'demo')
        self.assertEqual(vm.stdout, ast.stdout)
        self.assertEqual(vm.stdout.strip(), '42')

    def test_lambda_default_and_changed_scope(self):
        text = ('var tick=1; fn apply(x: int, b: int = x+tick) { return b }; '
                'let f=fn(x=4) => apply(x); tick=10; let result=[apply(2,b=5), f()]')
        self.assertEqual(run_program(loads(dumps(compile_source(text)))).get('result'),
                         execute(text).get('result'))

    def test_call_failures_match(self):
        for text in ['fn f(x) {}; f()', 'fn f(x) {}; f(1,x=2)', 'fn f(x: int) {}; f("text")',
                     'fn f(x = missing) {}; f()', 'print(x=missing)']:
            with self.subTest(text=text):
                with self.assertRaises(YumiScriptError) as ast:
                    execute(text)
                with self.assertRaises(YumiScriptError) as vm:
                    run_program(compile_source(text))
                self.assertEqual(ast.exception.detail, vm.exception.detail)

    def test_diagnostics_have_source_and_hint(self):
        base = self.tree()
        file = base/'main.yus'
        file.write_text('var amount: int = "wrong"\n')
        error = cli(file,cwd=base,ok=False).stderr
        self.assertIn('main.yus:1:1:',error)
        self.assertIn('var amount: int = "wrong"\n  ^',error)
        self.assertIn('Hint:',error)
        for snippet in ('print(3', 'import std.maths as m'):
            self.assertIn('Hint:',cli('-c',snippet,cwd=base,ok=False).stderr)

    def test_import_root_matches_both_backends(self):
        base = self.tree()
        path = base/'allowed'
        path.mkdir()
        (base/'outside.yus').write_text('let value=9')
        code = 'import "../outside.yus" as outside'
        for run in (execute, lambda src, env: run_program(compile_source(src), env)):
            env = root(directory=path, loader=Loader(import_root=path))
            with self.assertRaisesRegex(YumiScriptError, 'import outside configured root'):
                run(code, env)

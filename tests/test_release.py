import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from yumiscript import YumiScriptError, execute, execute_file, root


class Contracts(unittest.TestCase):
    def test_primitives(self):
        for kind, value in [('bool', 'true'), ('int', '1'), ('float', '1.0'),
                            ('null', 'null'), ('str', '"s"'), ('any', 'range(2)')]:
            with self.subTest(kind=kind):
                execute(f'let x: {kind} = {value}')

    def test_strict_types(self):
        for code in ['let x: int = true', 'let x: float = "1"', 'let x: float = true', 'let x: int = 1.0',
                     'let x: map[str, list[int]] = {"x": [1, false]}',
                     'let x: map[str, int] = {1: 2}']:
            with self.subTest(code=code), self.assertRaisesRegex(YumiScriptError, 'expects'):
                execute(code)

    def test_a_whole_number_becomes_a_float(self):
        self.assertIsInstance(execute('let x: float = 1').get('x'), float)     # YEP-0027

    def test_failed_assignment_preserves_binding(self):
        env = execute('var x: int = 0; x = 7')
        with self.assertRaisesRegex(YumiScriptError, 'x expects int'):
            execute('x = "bad"', env)
        self.assertEqual(env.get('x'), 7)

    def test_nested_and_empty(self):
        execute('let x: list[map[str, list[int]]] = [{}, {"n": [2]}]')

    def test_function(self):
        env = execute('fn id(x: str) -> str { return x }; let s = id("ok")')
        self.assertEqual(env.get('s'), 'ok')
        with self.assertRaisesRegex(YumiScriptError, 'x expects str'):
            execute('id(false)', env)

    def test_return_contract(self):
        for body in ['return false', 'return', '']:
            with self.subTest(body=body), self.assertRaisesRegex(YumiScriptError, 'f return expects int'):
                execute(f'fn f() -> int {{ {body} }}; f()')
        execute('fn f() -> null {}; f()')

    def test_invalid_type_syntax(self):
        for spec in ['Thing', 'map[int]', 'list', 'list[str, int]', 'int[int]']:
            with self.subTest(spec=spec), self.assertRaises(YumiScriptError):
                execute(f'let x: {spec} = null')

    def test_multiline(self):
        code = 'fn add(\na: int,\nb: int\n) -> int { return a+b }\nlet n = add(\n1, // left\n[\n2,\n][0]\n)'
        self.assertEqual(execute(code).get('n'), 3)
        with self.assertRaises(YumiScriptError):
            execute('let xs = [1;2]')

    def test_contextual_words(self):
        self.assertEqual(execute('fn import(as) { return as }; let x = import(3)').get('x'), 3)

    def test_control_context(self):
        for code in ['if false { return 1 }', 'while false { fn f() { continue } }', 'break']:
            with self.subTest(code=code), self.assertRaisesRegex(YumiScriptError, '1:.*outside'):
                execute(code)


class Modules(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.env = root(directory=self.base)

    def write(self, name, source):
        path = self.base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding='utf-8')
        return path

    def test_nested_import_from_closure(self):
        self.write('lib/data.yus', 'let value = 42')
        self.write('lib/api.yus', 'fn get() { import "data.yus" as d; return d.value }')
        path = self.write('main.yus', 'import "lib/api.yus" as api; let result = api.get()')
        self.assertEqual(execute_file(path).get('result'), 42)

    def test_identity_state_and_isolation(self):
        self.write('m.yus', 'var n = 0; fn inc() { n = n + 1 }')
        code = 'import "m.yus" as a; import "./m.yus" as b; a.inc(); let n = b.n'
        self.assertEqual(execute(code, self.env).get('n'), 1)
        self.assertIs(self.env.get('a'), self.env.get('b'))
        self.assertEqual(execute(code, root(directory=self.base)).get('n'), 1)

    def test_namespace(self):
        self.write('m.yus', 'let _secret = 1; let answer = 2')
        execute('import "m.yus" as m', self.env)
        for expr in ['answer', 'm._secret', 'm.print', 'm.missing', '1.answer', 'm.answer = 3']:
            with self.subTest(expr=expr), self.assertRaises(YumiScriptError):
                execute(expr, self.env)

    def test_cycle_including_entry(self):
        self.write('lib.yus', 'import "main.yus" as main')
        main = self.write('main.yus', 'import "lib.yus" as lib')
        with self.assertRaisesRegex(YumiScriptError, 'lib.yus:1:1: circular import: main.yus -> lib.yus -> main.yus'):
            execute_file(main)

    def test_failure_is_retryable(self):
        for source in [None, 'let n = 1/0']:
            if source:
                self.write('m.yus', source)
            with self.assertRaises(YumiScriptError):
                execute('import "m.yus" as m', self.env)
        self.write('m.yus', 'let n = 5')
        self.assertEqual(execute('import "m.yus" as m; let x = m.n', self.env).get('x'), 5)

    def test_file_diagnostic(self):
        self.write('m.yus', 'fn get() {\n    return missing\n}')
        with self.assertRaisesRegex(YumiScriptError, 'm.yus:2:12: unknown name: missing'):
            execute('import "m.yus" as m; m.get()', self.env)

    def test_invalid_paths(self):
        for path in ['/abs.yus', 'C:/abs.yus', 'm.py', '']:
            with self.subTest(path=path), self.assertRaisesRegex(YumiScriptError, 'relative .yus'):
                execute(f'import "{path}" as m', self.env)

    def cli(self, *args, stdin=''):
        return subprocess.run([sys.executable, str(PROJECT / 'yumiscript.py'), *args],
                              cwd=self.base, input=stdin, text=True, capture_output=True,
                              env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})

    def test_cli_examples(self):
        for name, output in [('modules/main', '80.0'), ('hello', 'Hello, YumiScript!'), ('grade', '42 Try again')]:
            proc = self.cli(str(PROJECT / 'examples' / (name + '.yus')))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(output, proc.stdout.splitlines())

    def test_cli_inline_import(self):
        self.write('м.yus', 'let value = 7')
        proc = self.cli('-c', 'import "м.yus" as m; print(m.value)')
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, '7'))

    def test_cli_eof(self):
        proc = self.cli('-c', 'input()')
        self.assertEqual(proc.returncode, 1)
        self.assertIn('YumiScript error: 1:1:', proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)


class Inventory(unittest.TestCase):
    """The release ZIP must contain everything the tests and documented commands need (0.4.4 shipped without
    tests/fixtures, so a fresh unzip could not run the web tests)."""

    def test_zip_has_fixtures_runtime_sources_and_no_caches(self):
        from zipfile import ZipFile
        sys.path.insert(0, str(PROJECT / 'scripts'))
        import release
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'out.zip'
            release.build(target)
            with ZipFile(target) as archive:
                names = set(archive.namelist())
        self.assertFalse([n for n in names if '__pycache__' in n or n.endswith('.pyc')])
        for folder in ('tests/fixtures', 'native_runtime/src', 'native_runtime/vendor', 'native_runtime/.cargo', 'benchmarks/vs_python/loadgen'):
            for path in (PROJECT / folder).rglob('*'):
                if path.is_file() and '__pycache__' not in path.parts and not path.name.endswith(('.sqlite', '.pyc')) and 'target' not in path.parts:
                    self.assertIn('yumiscript/' + path.relative_to(PROJECT).as_posix(), names, path)
        for required in ('yumiscript/native_runtime/Cargo.toml', 'yumiscript/native_runtime/.cargo/config.toml', 'yumiscript/native_runtime/vendor/num-bigint/Cargo.toml', 'yumiscript/WORKERS.md', 'yumiscript/scripts/test_protocol.py',
                         'yumiscript/tests/fixtures/webapp/app.yus', 'yumiscript/tests/fixtures/sessionapp/app.yus',
                         'yumiscript/tests/fixtures/schemaapp/app.yus'):
            self.assertIn(required, names)

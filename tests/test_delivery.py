import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from urllib.request import urlopen
from unittest.mock import patch

from yumiscript import YumiScriptError, execute, execute_file, main
from yumiscript_core.apps_web import LocalServer
from yumiscript_core.playground import javascript
from yumiscript_core.tooling import analyze, format_source
from yumiscript_core.stdlib import get_module

BASE = Path(__file__).resolve().parents[1]
# the reference serves the applications of the time before 1.0: those of today are made of the parts of std.ui and take their arguments by name, which only built programs know
APPS = BASE / 'tests' / 'fixtures' / 'older_ways'


class DeliveryTests(unittest.TestCase):
    def test_object_model(self):
        env = execute_file(BASE / 'examples/model.yus')
        self.assertEqual(env.get('state'), 'YumiScript?')
        for src in ['Entity()', 'Named()', 'struct X(v: int); let x=X(1); x.v=2',
                    'interface I { fn f() }; class Wrong implements I {}']:
            with self.subTest(src=src), self.assertRaises(YumiScriptError):
                execute(src, env)

    def test_typed_copy_and_exceptions(self):
        env = execute('var xs: list[int] = [1]; let original=xs; xs[0]=4; '
                      'var s: int | str = 0; try { throw "sent" } catch e { s=e } '
                      'finally { xs[0] = 9 }')
        self.assertEqual([env.get(x) for x in ('xs','original','s')], [[9],[1],'sent'])

    def test_calculator(self):
        output = io.StringIO()
        with patch('builtins.input', side_effect=['8','/','2']), contextlib.redirect_stdout(output):
            execute_file(BASE / 'examples/calculator.yus')
        self.assertEqual(output.getvalue().strip(), '4.0')

    def test_web_applications(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', YUMI_NOTES_DB=str(Path(tmp)/'n.db')):
            for name, route, expected in [('api','/hello/Test','"Test"'),('notes','/','Save note'),
                                          ('game','/','canvas'),('site','/','Page views')]:
                env = execute_file((BASE / 'examples' / 'apps' if name == 'game' else APPS) / (name+'.yus'))
                with self.subTest(name=name), LocalServer(env.get('app'), 0) as server:
                    thread = threading.Thread(target=server.handle_request, daemon=True)
                    thread.start()
                    with urlopen(f'http://127.0.0.1:{server.server_port}{route}', timeout=4) as resp:
                        self.assertIn(expected, resp.read().decode())
                    thread.join(5)

    def test_ai_vector(self):
        self.assertEqual(get_module('ai')['dot']([1, 2], [3, 4]), 11)

    def test_editor(self):
        self.assertTrue(analyze('let x: int = "wrong"').issues)
        self.assertFalse(analyze('let x: str = "ok"').issues)
        self.assertEqual(format_source('let x=2\n'), format_source(format_source('let x=2\n')))

    @unittest.skipUnless(shutil.which('node'), 'requires Node.js')
    def test_web_compiler(self):
        code = javascript((BASE/'examples/native/squares.yus').read_text())
        result = subprocess.run(['node','-e','const output=console.log;'+code], text=True,
                                capture_output=True, check=True)
        self.assertEqual(result.stdout.strip(), '333283335000')

    def test_vm_cli(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as output:
            target = str(Path(tmp)/'hello.ybc')
            self.assertEqual(main(['compile',str(BASE/'examples/hello.yus'),'-o',target]),0)
            self.assertEqual(main(['run',target]),0)
            self.assertIn('Factorial: 120', output.getvalue())

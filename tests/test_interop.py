import statistics
import unittest

from yumiscript import YumiScriptError, execute, root
from yumiscript_core.runtime import Loader
from yumiscript_core.bytecode import compile_source, run_program


class InteropTests(unittest.TestCase):
    def test_permission_and_conversion(self):
        code = 'import std.python as py; let n = py.call("median", [1,2,9])'
        for runner in (execute, lambda code, env: run_program(compile_source(code), env)):
            env = root(loader=Loader(allowed_std=['python'], python_capabilities={'median': statistics.median}))
            self.assertEqual(runner(code, env).get('n'), 2)
            with self.assertRaises(YumiScriptError):
                runner('py.call("unknown")', env)
            with self.assertRaisesRegex(YumiScriptError, 'TypeError'):
                runner('py.call("median", 4)', env)
            with self.assertRaises(YumiScriptError):
                runner(code, root())
            with self.assertRaises(YumiScriptError):
                runner(code, root(loader=Loader(allowed_std=[], python_capabilities={'median': statistics.median})))

    def test_host_value_not_leaked(self):
        env = root(loader=Loader(python_capabilities={'get': object,
                                                       'modify': lambda xs: xs.append(9)}))
        execute('import std.python as py; let xs=[1]; py.call("modify", xs)', env)
        self.assertEqual(env.get('xs'), [1])
        with self.assertRaises(YumiScriptError):
            execute('py.call("get")', env)

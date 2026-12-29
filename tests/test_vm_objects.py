from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from yumiscript import YumiScriptError, execute, execute_file
from yumiscript_core.bytecode import compile_source, dumps, loads, run_program


class VMObjects(unittest.TestCase):
    def compare(self, source, variable=None):
        outputs = []
        values = []
        for run in (lambda: execute(source),
                    lambda: run_program(loads(dumps(compile_source(source))))):
            with redirect_stdout(StringIO()) as out:
                env = run()
            outputs.append(out.getvalue())
            if variable:
                values.append(env.get(variable))
        self.assertEqual(*outputs)
        if variable:
            self.assertEqual(*values)

    def test_finally_unwinds_loops_and_returns(self):
        self.compare("""
var trace = []
fn f() {
    try { try { return 1 } finally { trace = append(trace, "inner") } }
    finally { trace = append(trace, "outer"); return 2 }
}
for x in range(4) {
    try {
        try {
            if x == 1 { continue }
            if x == 2 { break }
            throw x
        } catch e { trace = append(trace, e) }
    } finally { trace = append(trace, x+10) }
}
print(f(), trace)
""", 'trace')

    def test_errors_from_import_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)/'lib.yus'
            main = Path(tmp)/'main.yus'
            lib.write_text('fn fail() { throw ["error", 42] }', encoding='utf-8')
            source = ('var result=[]; try { import "lib.yus" as lib; lib.fail() } '
                      'catch err { result=err } finally { result=append(result, "cleanup") }')
            main.write_text(source, encoding='utf-8')
            self.assertEqual(execute_file(main).get('result'),
                             run_program(compile_source(source, str(main))).get('result'))

    def test_classes_methods_and_nominal_checks(self):
        self.compare("""
interface Named { fn label(suffix: str = "!") -> str }
abstract class Base(_name: str = "YumiScript") implements Named {
    fn label(suffix: str = "!") -> str { return self._name + suffix }
}
class Item(id: int = 2) extends Base { fn change(id: int) { self.id = id } }
enum State { idle, ready }
fn describe(x: Named) -> str { return x.label(suffix="?") }
let item = Item(id=6)
item.change(9)
match State.ready {
    case State.idle { print("idle") }
    case State.ready { print(describe(item), item.id) }
}
""")

    def test_privacy_and_caught_runtime_errors(self):
        self.compare("""
class Box(_value: int = 9) {}
let box = Box()
try { print(box._value) } catch e { print(e) } finally { print("done") }
try { let x = 1/0 } catch e { print(e) }
""")

    def test_host_callable_and_parallel_map(self):
        self.compare('import std.threading as t; let f=fn(n) => n*n; print(t.map(f,[2,3,4],2))')
        vm = run_program(compile_source('fn f(x: int = 9) { return x+1 }'))
        self.assertEqual(vm.get('f')(), 10)

    def test_instruction_budget_not_catchable(self):
        program = compile_source('try { while true {} } catch e { print(e) }')
        with self.assertRaisesRegex(YumiScriptError, 'VM instruction limit exceeded'):
            run_program(program, max_steps=20)

    def test_tuples_sets_and_contracts(self):
        self.compare("""
import std.collections as c
let a: tuple[int] = (1, 2, 3)
let b: set[int] = @{3, 5, 5}
let result = [a[1], c.contains(b, 5), len(b), len(()), c.set_union(b, @{2, 3})]
print(result, (1,))
""", 'result')
        self.compare('try { let a: tuple[int] = ("bad",) } catch e { print(e) }')

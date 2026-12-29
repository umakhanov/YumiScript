import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from yumiscript import execute, YumiScriptError

class TestYumiScript(unittest.TestCase):
    def value(self,code,name='result'): return execute(code).get(name)
    def test_math(self): self.assertEqual(self.value('let result = 2 + 3 * 4 ** 2'),50)
    def test_power(self): self.assertEqual(self.value('let result = 2 ** 3 ** 2'),512)
    def test_negative(self): self.assertEqual(self.value('let result = -2 ** 2'),-4)
    def test_unicode(self): self.assertEqual(self.value('let имя = "Привет"\nlet result = имя'),'Привет')
    def test_if(self): self.assertEqual(self.value('var result = 0\nif false { result = 1 }\nelse { result = 2 }'),2)
    def test_for(self): self.assertEqual(self.value('var result = 0\nfor i in range(5) { result = result + i }'),10)
    def test_while(self): self.assertEqual(self.value('var result = 0\nwhile result < 4 { result = result + 1 }'),4)
    def test_function(self): self.assertEqual(self.value('fn f(n) { if n <= 1 { return 1 }; return n * f(n-1) }\nlet result = f(5)'),120)
    def test_list_map(self): self.assertEqual(self.value('let xs = [1,2,3]\nlet d = {"x": xs[1]}\nlet result = d["x"]'),2)
    def test_immutable(self):
        with self.assertRaises(YumiScriptError): execute('let x = 1\nx = 2')
    def test_syntax_error(self):
        with self.assertRaises(YumiScriptError): execute('let x =')
    def test_short_circuit(self): self.assertFalse(self.value('let result = false and (1/0)'))
    def test_loop_control(self): self.assertEqual(self.value('var result = 0\nfor i in range(8) { if i == 2 { continue }; if i == 5 { break }; result = result + i }'),8)
    def test_scope(self):
        with self.assertRaises(YumiScriptError): execute('if true { let x = 1 }\nprint(x)')
    def test_runtime_error(self):
        with self.assertRaises(YumiScriptError): execute('let x = 1 / 0')

if __name__=='__main__': unittest.main()

"""Stage G, phase 7: error texts of the native runtime equal the reference's (KL-22..KL-25 of docs/FINDINGS_KL.md): constructor called through a value with too many
arguments, len / int / index applied to objects, functions, floats and None, list / tuple / string indices of the wrong type.  KL-26 (the reference printed a Python repr
with a memory address for an object used as a map key) was closed in round 7: `CLOSED_FINDINGS` in tests/fuzz.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_errtexts
"""
import unittest

from test_native_classes import ClassCase

PROGRAM = r'''class P(a: int) { }
struct S(x: int, y: int = 2)
enum E { p, q }
fn f(a) { return a }
let g = f
try { g(1, 2) } catch e { print(e) }
try { g() } catch e { print(e) }
let mk = P
try { mk(1, 2) } catch e { print(e) }
try { mk() } catch e { print(e) }
let ms = S
try { ms(1, 2, 3) } catch e { print(e) }
try { ms() } catch e { print(e) }
try { print([1, 2]["a"]) } catch e { print(e) }
try { print([1, 2][null]) } catch e { print(e) }
try { print([1, 2][P(1)]) } catch e { print(e) }
try { print((1, 2)["a"]) } catch e { print(e) }
try { print((1, 2)[P(1)]) } catch e { print(e) }
try { print("ab"[P(1)]) } catch e { print(e) }
try { print("ab"["x"]) } catch e { print(e) }
try { print(len(1.5)) } catch e { print(e) }
try { print(len(g)) } catch e { print(e) }
try { print(len(P(1))) } catch e { print(e) }
try { print(len(E.p)) } catch e { print(e) }
try { print(len(null)) } catch e { print(e) }
try { print(len(7)) } catch e { print(e) }
try { print(int(null)) } catch e { print(e) }
try { print(int([1])) } catch e { print(e) }
try { print(int(g)) } catch e { print(e) }
try { print(int(P(1))) } catch e { print(e) }
try { print(int(E.q)) } catch e { print(e) }
'''


class ErrorTexts(ClassCase):
    def test_runtime_error_texts_equal_the_reference(self):
        self.same(PROGRAM, "errtexts")


if __name__ == "__main__":
    unittest.main()

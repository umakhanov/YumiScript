"""Stage G, phase 4: return / break / continue that leave a try body with a finally block (profile v3), differential against the reference.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_finally
"""
import unittest

from test_native_classes import ClassCase
from test_native_closures import HEADER


class FinallyExitTests(ClassCase):
    def test_return_break_continue(self):
        self.same(HEADER + r'''
fn r1() {
    try { return 1 } finally { print("fin r1") }
}
fn r2(x) {
    try {
        if x > 0 { return "pos" }
        print("not pos")
    } finally { print("fin r2", x) }
    return "end"
}
fn r3() {
    var log = []
    try {
        try { return "inner" } finally { print("inner fin") }
    } finally { print("outer fin") }
}
fn r4(n) {
    try {
        try {
            if n == 0 { return "a" }
            throw "boom"
        } catch e { print("caught", e)
            return "c" } finally { print("f1") }
    } finally { print("f2") }
}
fn r5() {
    var total = 0
    for i in range(5) {
        try {
            if i == 1 { continue }
            if i == 3 { break }
            total = total + i
        } finally { total = total + 100 }
    }
    return total
}
fn r6() {
    // return value computed before the finally block runs, which changes the variable and opens new blocks
    var x = [1, 2]
    try { return x } finally {
        x = x + [3]
        if len(x) > 2 and x[0] == 1 { print("grew", x) }
    }
}
fn r7() {
    var out = []
    for i in range(3) {
        for j in range(3) {
            try {
                if j == 1 { continue }
                if i == 1 { break }
                out = out + [i * 10 + j]
            } finally { out = out + [-1] }
        }
    }
    return out
}
fn r8() {
    // an exit inside the finally block of an exit
    try {
        try { return 1 } finally { print("a") }
    } finally {
        print("b")
    }
}
print(r1(), r2(1), r2(0), r3(), r4(0), r4(1), r5(), r6(), r7(), r8())
let k = 5
fn r9() {
    while true {
        try {
            try { break } finally { print("x1") }
        } finally { print("x2", k) }
    }
    return "after"
}
print(r9())
''', "finally_exits")

    def test_scopes_of_the_finally_block(self):
        self.same(HEADER + r'''
fn f() {
    let tag = "outer"
    try {
        let tag = "inner"
        let more = 7
        return tag + str(more)
    } finally { print("finally sees", tag) }
}
print(f())
fn g() {
    var n = 0
    for i in range(3) {
        let n2 = i
        try {
            let n2 = 99
            if i == 1 { continue }
            n = n + n2
        } finally { n = n + n2 * 1000 }
    }
    return n
}
print(g())
''', "finally_scopes", stress=(None, 3))

    def test_exceptions_in_and_after_finally(self):
        self.same(HEADER + r'''
fn f() {
    try {
        try { return 1 } finally { throw "from finally" }
    } catch e { print("caught", e)
        return 2 }
}
print(f())
fn h() {
    for i in range(3) {
        try { break } finally { print("fin", i) }
    }
    try { throw "late" } catch e { print("late ok", e) }
}
h()
class Res(name: str) {
    fn close() { print("close", self.name) }
}
fn use(n) {
    let r = Res("r" + str(n))
    try {
        if n > 1 { return n * 2 }
        return n
    } finally { r.close() }
}
print(use(1), use(2))
''', "finally_exceptions")


if __name__ == "__main__":
    unittest.main()

"""Stage G, phase 5: std.csv (rt/csv.yus) in profile v3, differential against the reference (Python csv: excel dialect, strict, "\r\n").

Not done natively: the field size limit error (131072 characters); sets and functions as cells.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_csv
"""
import unittest

from test_native_classes import ClassCase
from test_native_closures import HEADER


class CsvTests(ClassCase):
    def test_parse_and_encode(self):
        self.same(HEADER + "import std.csv as csv\n" + r'''fn t(s) {
    try { print(csv.parse(s)) } catch e { print("ERR", e) }
}
t("a,b,c\n1,2,3\n")
t("a,b,c\r\n1,2,3")
t("")
t("\n")
t("a\n\nb\n")
t("\"a,b\",\"c\"\"d\",e\n")
t("\"multi\nline\",x\n")
t("a,\"b\"c\n")
t("\"abc\n")
t("a,b\rc,d\r")
t(",,\n")
t("\"\"\n")
t("a b, c \n")
t("\"a\" ,b\n")
t("a\"b,c\n")
t("é,ü\n")
t("\"x\"")
t("x,\"\"")
t("a\n\r\nb")
fn e(rows) {
    try { print(csv.encode(rows)) } catch err { print("ERR", err) }
}
e([["a", "b"], [1, 2]])
e([["a,b", "c\"d", "e\nf", " x", ""]])
e([[null, true, false, 1.5, 3]])
e([])
e([[]])
e([[""]])
e([["\r"]])
e("x")
e([1])
e([["a"], 5])
e([[[1, 2]]])
e([[{"a": 1}]])
e([["é", "ü"]])
e([["a'b"]])
e([[2 ** 70, -3]])
e([[["a", 1, null, true, 2.5, [1], (1,), (1, 2), {"k": "v'q"}]]])
e([["x\ty", "é\"", "nul"]])
t("a,\"b\r\nc\",d\r\n\"e\"\r\n")
t("\"a\"\"\"\n")
t("a,,\"\",b,\n")
t(" \"a\",b\n")
t("\"a\"\"b\"c\n")
t("a\rb\r\nc\n\n")
t("\"\r\"")
t("x,\"y")
''', "csv_all")

    def test_round_trip_and_big_input(self):
        self.same(HEADER + "import std.csv as csv\n" + r'''
var rows = []
var i = 0
while i < 300 {
    rows = rows + [[i, "name " + str(i), "a,b", null]]
    i = i + 1
}

let text = csv.encode(rows)
let back = csv.parse(text)
print(len(text), len(back), back[0], back[299])
print(csv.encode(back) == text, back == rows)
''', "csv_round")


if __name__ == "__main__":
    unittest.main()

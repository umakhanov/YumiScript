"""Stage G.4: std.random (selfhost/std/random.yus, compiled with the program) in profile v3, differential against the reference.

The reference is Python's random.SystemRandom: it reads the operating system's random bytes and has NO seed, so a sequence can not be reproduced byte for byte by
anything (the reference itself differs from run to run).  What is compared is what is deterministic: the errors (texts of Python), the results of a range of one value,
and statistics that must hold for any uniform source (every value of a small range appears, counts within wide bounds, the mean of real() near 0.5, the type of the
result); the program prints booleans, so reference and native lines are equal.

Run:  cd tests && YUMI_NATIVE_VM=$PWD/../native_runtime/target/release/yumiscript PYTHONPATH=$PWD/.. python3 -m unittest test_native_random
"""
import unittest

from test_native_closures import ClosureCase

PRELUDE = '''import std.random as random
fn t(f) {
    try { print(f()) } catch e { print("ERR", e) }
}
'''

ERRORS = '''
t(fn() => random.integer(1, 1))
t(fn() => random.integer(5, 1))
t(fn() => random.integer(1.5, 2))
t(fn() => random.integer(1, 2.5))
t(fn() => random.integer("a", 2))
t(fn() => random.integer(null, 2))
t(fn() => random.integer(1.0, 3))
t(fn() => random.integer(-3, -3))
t(fn() => random.integer(10 ** 30, 10 ** 30))
t(fn() => random.integer(1, "x"))
t(fn() => random.integer(1, null))
t(fn() => random.integer("a", "x"))
t(fn() => random.integer(true, 0))
t(fn() => random.integer(1, [2]))
t(fn() => random.choice([]))
t(fn() => random.choice([7]))
t(fn() => random.choice("a"))
t(fn() => random.choice(""))
t(fn() => random.choice((9,)))
t(fn() => random.choice(5))
t(fn() => random.choice(null))
t(fn() => random.choice({"a": 1}))
t(fn() => random.choice({}))
t(fn() => random.choice(@{1}))
t(fn() => random.choice(@{}))
t(fn() => random.choice(1.5))
t(fn() => random.choice(true))
t(fn() => random.shuffle([]))
t(fn() => random.shuffle([7]))
t(fn() => random.shuffle("ab"))
t(fn() => random.shuffle((1, 2)))
t(fn() => random.shuffle(null))
t(fn() => random.sample([1, 2], 3))
t(fn() => random.sample([1, 2], -1))
t(fn() => random.sample([1, 2], 1.0))
t(fn() => random.sample([1, 2], true))
t(fn() => random.sample([1, 2], "1"))
t(fn() => random.sample("ab", 1))
t(fn() => random.sample([], 0))
t(fn() => random.sample([5, 5], 2))
'''


class RandomTests(ClosureCase):
    def test_errors_and_fixed_values(self):
        self.same(PRELUDE + ERRORS, "random_errors", stress=(None,))

    def test_distribution(self):
        body = PRELUDE + '''
var counts = [0, 0, 0, 0, 0, 0]
var i = 0
var in_range = true
while i < 3000 {
    let v = random.integer(1, 6)
    if v < 1 or v > 6 { in_range = false } else { counts[v - 1] = counts[v - 1] + 1 }
    i = i + 1
}
var balanced = true
for c in counts { if c < 380 or c > 620 { balanced = false } }
print(in_range, balanced)
var total = 0.0
var low = true
i = 0
while i < 2000 {
    let r = random.real()
    if r < 0.0 or r >= 1.0 { low = false }
    total = total + r
    i = i + 1
}
print(low, total / 2000.0 > 0.45, total / 2000.0 < 0.55)
var picked = {}
i = 0
while i < 300 {
    picked[random.choice(["a", "b", "c"])] = true
    i = i + 1
}
print(len(picked))
var chars = {}
i = 0
while i < 300 {
    chars[random.choice("xyz")] = true
    i = i + 1
}
print(len(chars))
var big_ok = true
i = 0
while i < 50 {
    let v = random.integer(10 ** 20, 10 ** 20 + 5)
    if v < 10 ** 20 or v > 10 ** 20 + 5 { big_ok = false }
    let w = random.integer(-2 ** 70, 2 ** 70)
    if w < -2 ** 70 or w > 2 ** 70 { big_ok = false }
    i = i + 1
}
print(big_ok)
var distinct = {}
i = 0
while i < 20 {
    distinct[str(random.real())] = true
    i = i + 1
}
print(len(distinct) > 15)
let cards = [0, 1, 2, 3]
var orders = {}
var places = [0, 0, 0, 0]
var pairs = {}
i = 0
var whole = true
while i < 2400 {
    let mixed = random.shuffle(cards)
    if str(mixed.sort()) != str(cards) { whole = false }
    orders[str(mixed)] = true
    places[mixed.find(0)] += 1
    let two = random.sample(cards, 2)
    if len(two) != 2 or two[0] == two[1] { whole = false }
    pairs[str(two)] = true
    i = i + 1
}
print(whole, str(cards), len(orders), len(pairs))
var fair = true
for n in places { if n < 480 or n > 720 { fair = false } }
print(fair)
''' 
        self.same(body, "random_stats", stress=(None,))


if __name__ == "__main__":
    unittest.main()

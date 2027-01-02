# YEP-0036: lists made by loops / Список, который делает цикл

**Status:** Draft · **Author:** YumiScript project · **Created:** 2026-12-30

## Summary
```yumiscript
let prices = [120, 80, 300]
print([for p in prices { p * 2 }])
print([for p in prices { if p > 100 { p } }])
```

prints `[240, 160, 600]` and `[120, 300]`.

## Motivation
A new list out of an old one was one of the six topics where a beginner has more to learn than with Python: `map`, `keep` and a function without a name, `fn(p) => p * 2`. A function that is given to a function is the hardest of the three,
and everything else in the line he knows from `for` and `if`.

## Specification
* `[for NAME in VALUES { ... }]`, also `for i, x in xs` and `for key, value in m`. The loop stands alone in the brackets.
* **Every value on a line of its own is an item**, as it is: `null` and lists too. All statements work inside, `let`, `if`, `match`, a second `for`, `continue` and `break`. An `if` that is false gives nothing.
* `return` inside is an error. A variable of the function around may be changed, as in every loop.
* It is the rule of [0035](YEP-0035-parts-in-braces.md) with one difference: parts of a page are put side by side, so a list there is its items; here `[for x in xs { [x, x] }]` is a list of lists.

`xs.map(f)` and `xs.keep(f)` stay, and are the shorter way when the function has a name already: `names.map(string.upper)`.

## Compatibility
`[for` was an error.

## Rejected
`[p * 2 for p in prices if p > 100]`, as in Python: what is made stands before the name that it needs, the `if` stands at the other end, and two loops are read in an order that nobody guesses. The same words in the order of a loop need no new rule.

## Speed
A list of a million numbers: 10 ms, with `map` 19 ms, with `for` and `add` 32 ms, in Python 3.13 `[i * 2 for i in range(1000000)]` 51 ms (one run on the server of the project, 2026-12-30; to be measured again for the release).

## Tests
`tests/fixtures/loop_lists.yus` and the errors in `tests/test_short_forms.py`.

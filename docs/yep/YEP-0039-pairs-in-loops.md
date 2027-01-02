# YEP-0039: pairs in loops / Пары в цикле

**Status:** Draft · **Author:** YumiScript project · **Created:** 2026-12-30

## Summary
```yumiscript
let goods = [["Tea", 3], ["Milk", 1]]
for (name, price) in goods { print(name, price) }
for i, (name, price) in goods { print(i + 1, name) }
print([for (name, price) in goods { f"$name: $price" }])
```

## Motivation
`for a, b in goods` gives the place and the value ([0006](YEP-0006-for-with-two-names.md)), in Python it takes the pair apart. Whoever has a list of pairs wrote `for one in goods` and `one[0]`, `one[1]`, which says nothing to the reader.
The first page that we wrote with parts in braces had this at two places and one of them was wrong at first.

## Specification
* `(a, b)`, also with more names, stands where one name of a `for` can stand. The value is a list or a tuple with exactly so many items, else it is the error of `let a, b = value`.
* `let (a, b) = value` and `var (a, b) = value` mean the same as `let a, b = value` ([0012](YEP-0012-unpacking.md)): who has learnt the brackets here writes them there too.
* The names are constant, as every name of a loop.
* One name in the brackets is an error, and so is a name that stands there twice.

## Compatibility
`for (` was an error. `for a, b in xs` means what it meant.

## Rejected
Taking apart without brackets when the items are pairs: the same line would mean two things, by the data.

## Tests
`tests/fixtures/loop_lists.yus` and the errors in `tests/test_short_forms.py`.

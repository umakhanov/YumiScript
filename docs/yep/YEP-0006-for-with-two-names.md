# YEP-0006: `for` with two names / `for` с двумя именами

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`for a, b in E`: **the first name is WHERE, the second is WHAT.** One rule for every collection.

## Motivation
Numbering a list and reading a map are the two loops that every beginner needs in the first hour. Python has a separate word for each: `enumerate(xs)` and `m.items()`; without them one writes `range(len(xs))`.

```yumiscript
let fruits = ["apple", "pear"]
let ages = {"ann": 31, "bo": 27}
for i, fruit in fruits { print(i, fruit) }
for name, age in ages { print(name, age) }
```

## Specification
| E | the first name | the second name |
|---|---|---|
| list, tuple, text, range, set, object with `next()` | the number of the round from 0 | the item |
| map | the key | the value |

* So `E[a] == b` for a list, a tuple, a text and a map.
* **The loop does not take pairs apart:** `for a, b in [[1, 2]]` gives `0` and `[1, 2]`, where Python gives `1` and `2`.
* Both names are new in every round and cannot be assigned, like the name of `for x in E`. `break`, `continue`, closures and nesting are those of the plain loop. The two names must differ: `duplicate loop variable a`.
* The collection may be changed in the body: the loop goes on over what it started with, keys and values, like the plain loop.
* An object is counted within one loop; a later loop over the same object starts at 0 again.
* The profiles v1 and v2 of the native compiler refuse the form by name.

## Implementation
The syntax node keeps the item at the place of the plain loop's name and has a fourth argument, the first name. Bytecode: no new instruction; `ITER` has the argument `true` and `NEXT_BIND` a third element.
Old `.ybc` files run as before; a machine older than this YEP refuses a program with the new form when it loads it (`invalid NEXT_BIND`). Native: a counter beside the loop; a map gives its keys and its
values as two lists once, before the first round. No round allocates memory, and the code of the plain loop has not changed (the same bytes for a program without the form).

## Rejected
`enumerate` and `items` as functions: two more words, and a user may give a name of his own to every function. The item first (`for x, i in xs`): then a map would read value, key. Taking pairs apart as well:
the meaning would depend on what the list holds.

## Tests
`tests/test_short_forms.py`: `tests/fixtures/for_pairs.yus` in every executor, also with the collector at every third allocation and with the heap check.

# YEP-0008: `x in E` and `x not in E` / Проверка «есть ли»

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`if name in ages { ... }`: is `x` an item of a list, a tuple, a set or a range, a key of a map, a part of a text? `not in` is the opposite.

## Specification
* The result is `true` or `false`. The precedence is that of `<`, so `1 + 1 in xs and ready` reads as it looks, and `not x in xs` is `x not in xs`. `x` is computed before `E`.
* Items are compared like `==`. In a text only a text can be looked for: `only text can be looked for in a text, not int`. Anything else: `'in' needs a list, a map, a set or a text, not int`.
* `for x in E` is not affected: a name stands before its `in`.

## Compatibility
`in` outside `for` was a syntax error. Bytecode: `BINARY` has two more operators, `in` and `not in`; an older machine refuses such a file when it loads it. `collections.contains(E, x)` stays.

## Tests
`tests/test_short_forms.py`, `tests/fixtures/in_and_compound.yus`.

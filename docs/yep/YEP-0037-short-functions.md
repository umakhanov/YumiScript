# YEP-0037: functions of one value / Функция в одну строку

**Status:** Draft · **Author:** YumiScript project · **Created:** 2026-12-30

## Summary
```yumiscript
fn double(x) => x * 2
fn area(w: float, h: float) -> float => w * h
print(double(4), area(2.5, 2))
```

## Motivation
A function without a name could be written `fn(x) => x * 2` ([0002](YEP-0002-function-literals.md)), one with a name could not, and people tried it. The same words now mean the same in both places.

## Specification
`=> VALUE` in place of `{ return VALUE }`, for functions and for the functions of a class. The value begins on the line of the `=>`. `{ ... }` behind `=>` is a map, as in a function without a name; for several lines the braces come without `=>`.

## Compatibility
`fn NAME(...) =>` was an error.

## Tests
`tests/fixtures/loop_lists.yus` and the errors in `tests/test_short_forms.py`.

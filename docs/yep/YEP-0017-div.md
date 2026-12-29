# YEP-0017: `a div b`, whole division / Деление нацело

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
How many whole times `b` goes into `a`.

```yumiscript
let minutes = 135
print(minutes div 60, "h", minutes % 60, "min")
print(7 div 2, -7 div 2)
```

## Specification
* The result is rounded down: `-7 div 2` is `-4`. For all signs `a == (a div b) * b + a % b`.
* Whole numbers of any size are exact (`int(a / b)` goes through a float and is not). With a float on one side the result is a whole number as a float: `7.5 div 2` is `3.0`.
* The same precedence as `*`, `/` and `%`, from left to right.
* Errors: `division by zero`, with a float `float division by zero`; `unsupported operand type(s) for div: 'str' and 'int'`. Decimals (`std.decimal`) do not have it.
* `div` stays an ordinary name everywhere else: it is the operator only after a value on the same line. There is no `div=`.

## Alternatives
`//` starts a comment. A function `whole(a, b)` hides the calculation in brackets.

## Implementation
The parsers write a call of the hidden function `div`. Bytecode: no new instruction. Native: `rt_whole_div`.

## Compatibility
A name after a value on the same line was a syntax error.

## Tests
`tests/fixtures/whole_division.yus` in every executor: 90 pairs of whole numbers up to 2 ** 100 in both signs, floats, `div` as a name, errors.

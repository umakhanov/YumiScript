# YEP-0040: large and small numbers / Большие и маленькие числа

**Status:** Draft · **Author:** YumiScript project · **Created:** 2027-01-02

## Summary
```yumiscript
let people = 1_000_000
let light = 3e8
let small = 2.5e-3
print(people, light, small, 0xFF_FF, 0b1010_0101)
```

## Motivation
Six zeros in a row cannot be counted at a glance, and a number of physics or of a game needs an exponent. Both are written so in Python, JavaScript, C# and C++, and a beginner who copied such a line got "expected ), got ID".

## Specification
* One `_` may stand between two digits of a number, also behind `0x` and `0b`. It means nothing. `_1`, `1_` and `1__0` are no numbers.
* `e` or `E`, then `+` or `-` if wanted, then digits: the number times ten to this power. The result is a `float`, also for `1e3`.
* A number that is larger than every float (`1e400`) is the error "invalid numeric literal", as it was for long ones.

## Compatibility
Each of these was an error.

## Tests
`tests/fixtures/number_forms.yus`, run by `tests/test_short_forms.py` with the reference, the native compiler and the machines.

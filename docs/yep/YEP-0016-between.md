# YEP-0016: `a < b < c`, between / Сравнение цепочкой

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`0 < x < 10` asks whether `x` lies between.

```yumiscript
let age = 15
if 13 <= age < 20 { print("teenager") }
print(1 < 2 < 3, 3 < 2 < 1)
```

## Specification
* A chain is two or more of `<`, `<=`, `>`, `>=`, `==` in a row without parentheses. `a < b < c` is `a < b and b < c`, `a == b == c` is `a == b and b == c`, and so on for longer ones.
* Every value is computed once, from left to right. The first comparison that is false ends the chain: what follows is not computed. The result is `true` or `false`.
* `!=`, `in` and `not in` do not form chains. With one of them in the row the old order stays: `a < b != c` is `(a < b) != c`.
* Parentheses end a chain: `(a < b) == c` compares a boolean.

## Implementation
The parsers write `and`; a middle value with a call in it gets a hidden name (node `once`). Bytecode: no new instruction. Native: no call and no allocation is added.

## Compatibility
`0 < x < 10` was legal and compared a boolean with a number, `a == b == c` compared a boolean with `c`. No program of this repository did that (all `.yus` files were read with a parser that reports chains: none in the 993 that parse). A program that relied on it needs parentheses.

## Tests
`tests/fixtures/between.yus` in every executor.

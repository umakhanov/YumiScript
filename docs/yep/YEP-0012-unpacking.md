# YEP-0012: `let a, b = pair` and `a, b = b, a` / Несколько имён сразу

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
Several names on the left of `=`.

```yumiscript
let low, high = [1, 9]
var a, b = 1, 2
a, b = b, a
var xs = [1, 2, 3]
xs[0], xs[2] = xs[2], xs[0]
print(low, high, a, b, xs)
```

## Specification
* `let a, b = E` and `var a, b = E` take a list or a tuple with exactly as many items as names: `2 names, but the value has 3 items`; `2 names need a list or a tuple of 2 items, not int`. A contract may follow each name.
* `E1, E2` on the right: one value for each name, all computed before the first is stored. A wrong number is a syntax error: `2 names, but 3 values`.
* Without `let` or `var` each target is what may stand before `=`: a `var` name, an index, a field. The targets are assigned from left to right.
* Not nested, no "rest" name. A `for` with two names keeps its own meaning (YEP-0006).

## Implementation
The parsers write declarations of hidden names and ordinary assignments. Bytecode: no change. A swap allocates nothing in a native program.

## Compatibility
A comma after a name or an expression in a statement was a syntax error.

## Tests
`tests/fixtures/parts_and_choices.yus`, `tests/test_short_forms.py`.

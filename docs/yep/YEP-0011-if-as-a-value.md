# YEP-0011: `if` as a value / `if` как значение

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`let size = if n > 100 { "big" } else { "small" }`.

```yumiscript
fn size(n) { return if n > 100 { "big" } else if n > 10 { "middle" } else { "small" } }
print(size(5), size(50), size(500))
```

## Specification
* Where a value is expected, `if C { A } else { B }` is `A` or `B`; only that branch is computed. `else if` goes on. The `else` may stand on the next line.
* `else` is required: `an if that gives a value needs an else`. A branch is one expression: `a branch of an if that gives a value is one expression`.
* An `if` at the beginning of a statement is the statement it always was.

## Compatibility
`if` in an expression was `expected expression, got if`.

## Rejected
`C ? A : B`: two signs to learn for what a word says. Branches with several statements: a function has a name.

## Tests
`tests/fixtures/parts_and_choices.yus`, `tests/test_short_forms.py`.

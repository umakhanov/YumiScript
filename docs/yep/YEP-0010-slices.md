# YEP-0010: `E[a:b]`, a part of a text or a list / Срезы

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`word[0:3]`, `xs[2:]`, `xs[:-1]`: a part of a text (by characters), a list or a tuple.

```yumiscript
let word = "YumiScript"
let xs = [10, 20, 30, 40]
print(word[:3], word[-2:], xs[1:3], xs[:-1])
```

## Specification
* `E[a:b]` has the items from `a` up to `b` without `b`. No `a`: from the start; no `b`: to the end. A negative end counts from the end. Ends outside are cut, an empty part is no error: `[1, 2][5:]` is `[]`.
* The result is a new text, list or tuple. A change of it does not change the old one.
* It only reads: `xs[0:2] = ...` is `assignment requires an indexed variable`. There is no step.
* Errors: `the ends of [a:b] must be int, not str`; `a part [a:b] can be taken from a text, a list or a tuple, not from int`.

## Implementation
The parsers write a call of the hidden function `cut` (its name starts with the character 1, no program can write it). Bytecode: no change. Native: `rt_cut`, one copy of the part.

## Compatibility
`:` inside `[ ]` was a syntax error. `std.string.slice` stays; it refuses ends outside.

## Tests
`tests/fixtures/parts_and_choices.yus` in every executor, errors in `tests/test_short_forms.py`.

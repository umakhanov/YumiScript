# YEP-0003: maps and expressions over several lines / Словари и выражения на нескольких строках

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-22

## Summary
A line end does not end a statement where the statement cannot end: in a map or a set after `{`, `,`, `:` and before `,` or `}`, and after a binary operator.

## Motivation
A theme, a style or a table is a map of ten entries. Until now it had to stand on one line outside parentheses, while a list could be broken; the compiler had a hint for exactly this mistake.

```yumiscript
let theme = {
    "background": "#14110f",
    "accent": "#ff8a3d"
}
let wide = theme["accent"] != "" and
    len(theme) == 2
print(theme["accent"], wide)
```

## Specification
* The newline tokens at these places are skipped; comments may stand between the lines. A `;` is never skipped.
* A missing comma between two entries is an error at the second entry (`expected }, got STRING`), with a hint.
* The value of `let x =` begins on the line of the `=`. `return` alone on its line returns null, as before.
* An operator at the BEGINNING of a line does not continue the previous one (`-1` on its own line is a statement).
* Formatter: lines stay where they are. What follows an operator moves by one step. A line moves what follows it by one step at most, also when it opens several brackets (`call({`); this changes the indent of
  such lines in 6 of the 897 files of the repository, all other files come out as before.

## Compatibility
Every place was a syntax error before, so accepted programs keep their meaning. Changed: the lexers' users only, that is the parsers of YumiScript, the Python reference and the Rust virtual machine.

## Tests
`tests/test_function_literals.py` (class ContinuedLines), `tests/test_hints_yumiscript.py`.

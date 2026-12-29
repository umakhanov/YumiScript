# YEP-0007: expressions in f-strings / Выражения в f-строках

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`f"total ${price * n} for ${user.name}"`: any expression between `${` and `}`, beside the short `$name`.

## Motivation
`$name` puts a variable into a text. For a field, an item or a sum one had to declare a variable first or to write `"total " + str(price * n)`, where the forgotten `str` is a common first error.

```yumiscript
let price = 2.5
let cart = {"apple": 4}
print(f"total ${price * cart["apple"]}, in all ${len(cart)} kind")
```

## Specification
* Any expression, also calls, indexes, conditions, function literals, texts in either kind of quotes and further f-strings. It stands on one line, like the text itself. The value is shown as `print` shows it.
  Values are computed and shown from left to right.
* `$$` is the character `$`, so `$${` is written for the two characters `${`. A single `{`, `}` or `$` is an ordinary character. An escape such as `\x24{` stays a text.
* Errors have the line and the column of the place inside the text:

| written | error |
|---|---|
| `${}` | `empty ${}: write an expression inside, or $$ for the character $` |
| `${price` | `missing } after ${ (the character $ itself is written $$)`, at the `$` |
| `${a b}` | `expected }, got ID`, at the `b` |
| `${a // b}` | `a comment cannot stand inside ${ }` (YumiScript has no `//` division: `a div b`) |
| `${nope + 1}` | `unknown name: nope` (E103) by `yumiscript check` and in the editor |

* **A format after a colon**: `${price:.2f}`, `${n:05}`, `${name:>10}`. The colon is the first one outside brackets and texts. The parts, each may be left out, in this order:

| part | meaning | example |
|---|---|---|
| fill and `<` `>` `^` | left, right, in the middle; the fill is one character, a space when it is left out | `${name:*^9}` |
| `+` | the sign of a positive number too | `${change:+}` |
| `0` | zeros between the sign and the digits up to the width | `${n:05}` |
| width | at least so many characters | `${n:6}` |
| `,` | groups of three digits | `${total:,}` |
| `.N` | digits after the point (rounded, a half to the even digit, of the exact value) | `${x:.2f}` |
| `d` `f` `x` `b` `%` | an int, a fixed point, base 16, base 2, percent | `${share:.1%}` |

  Without `<` `>` `^` a number stands on the right and anything else on the left. `.N` alone means `.Nf`. Everything but the width, the fill and the side needs a number; `d`, `x` and `b` an int. The errors:
  `unknown format '?': write for example ${x:.2f}, ${n:05}, ${n:,} or ${name:>10}`, `the format '5d' needs a number, not str`.
* `{name}` in an f-string stays as it is. `yumiscript check`, `lint` and the editor say W302 for a declared name and for a value made of names of the program (`{o.total()}`), a warning; the hint of `yumiscript run` has the same words. JSON, CSS and names that the program does not have stay silent.
* The formatter does not touch the text. References and rename in the editor find the names inside `${...}`; a text with a short `$name` still forbids rename in its file, as before.

## Compatibility
`${` in an f-string was printed as it stands. No `.yus` file of the repository had it. `$name`, `$$`, `{` and `}` keep their meaning. Bytecode: no change, `TEXT` and `JOIN` do the work; a format is a call of a hidden function.

## Rejected
`{price}` as in Python: old programs print braces, and a text with JSON or CSS would need every brace doubled. The rest of Python's format language (`e`, `g`, `o`, `=`, `_`, nested fields): rare, and a function says it better.

## Tests
`tests/test_short_forms.py`: `tests/fixtures/text_expressions.yus`, `parts_and_choices.yus` in every executor, the errors and their places in the three parsers, the analyzer and the formatter.

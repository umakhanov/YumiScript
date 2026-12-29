# YEP-0009: `+=  -=  *=  /=` and assignment into a field's container / Короткое присваивание

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`i += 1`, `totals[word] += 1`, `self.count += 1`, and `self.items[key] = value`.

## Specification
* `TARGET op= VALUE` is `TARGET = TARGET op VALUE`, but what the target is made of (the object, the keys) is computed once, from left to right, before the value. The old value of the target is read before
  `VALUE` is computed.
* The target is what may stand before `=`: a `var` name, an index of one, a field, an index of a field. The errors are those of `=` and of the operator.
* It is a statement. There is no `++`.
* `OBJECT.FIELD[KEYS] = VALUE` changes the container in the field; another variable that holds the old container keeps it, as with `xs[i] = v`. The contract of the field is checked; when it is broken, the field stays as it was.

## Speed
A list that only one variable holds grows in place: `xs += [y]` and `xs = xs + [y]` take the same time however long the list is (amortised), also in a field and in an item of a map or a
list, also with a contract (`var xs: list[int]`): only what comes in is checked. To keep `print(xs, add(1))` right when `add` grows the global `xs`, a value that was read before a call in the same expression is marked shared, and the growth makes a copy.

## Implementation
The parsers turn the statement into an ordinary assignment; parts that a call could change wait in hidden names of a block of their own. Bytecode: no change.

## Compatibility
Every form was a syntax error.

## Tests
`tests/test_short_forms.py`, `tests/fixtures/in_and_compound.yus`, `contracts_in_place.yus`, `tests/test_list_growth.py`.

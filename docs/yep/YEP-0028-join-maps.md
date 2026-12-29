# YEP-0028: `a + b` joins two maps / Сложение словарей

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```yumiscript
let usual = {"color": "red", "size": 1}
let mine = {"size": 2}
print(usual + mine)          // {color: red, size: 2}
```

## Specification
* The result is a new map; `a` and `b` stay as they are.
* For a key of both maps the value of the right one is taken.
* Order: the keys of `a` as they stand, then those that only `b` has. A key of both keeps the place it has in `a`, as with `a[k] = v`.
* Only the maps themselves are joined. A map inside of them is a value like any other: `{"a": {"x": 1}} + {"a": {"y": 2}}` is `{"a": {"y": 2}}`.
* `m += other` puts the items of `other` into `m`. A contract (`var m: map[str, int]`) is checked as for every assignment.
* A map and anything else: `unsupported operand type(s) for +: 'dict' and 'list'`, as before. Sets are not joined with `+`.

## Motivation
Settings over default settings are the common case. Until now it was a loop. Lists and tuples are joined with `+` already, so there is nothing new to learn.

## Alternatives
* `a | b` as in Python: a new sign, which YumiScript does not have for sets either. `yumiscript check` names `+` to who writes it.
* `a.merge(b)`, `a.update(b)`: a word more, and it does not say whether `a` changes.

## Implementation
No new instruction in the bytecode. Native: `m += other` of a map that nothing else holds grows in place.

## Compatibility
`+` with two maps was an error (`E224`).

## Tests
`tests/fixtures/join_maps.yus` in every executor; `tests/beginner/mistakes_3.txt` 236 and 237.

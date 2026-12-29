# YEP-0032: sets do the same everywhere / Множества одинаковы везде

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```yumiscript
let a = @{3, 1, 2}
let b = @{4, 3}
print(collections.set_union(a, b), collections.set_intersection(a, b), a - b)
for x in a { print(x) }
```

`yumiscript run` and a built program now answer the same for every operation on sets. No new sign and no new name.

## Specification
* `collections.set_union(a, b)` and `collections.set_intersection(a, b)` work in every executor. `a` is a set, `b` a set, a list, a tuple, a map (its keys), a text or a range.
* **The order in a loop:** a set of whole numbers from the smallest on, any other in the order in which the items were added. The union has the items of `a` and then the new ones of `b`; the intersection has those of `b` that `a` has.
* The text of a set is sorted, as before.
* A set can be an item of a set and a key of a map.
* A list or a map as an item is an error that can be caught: `unhashable type: 'list'`. The virtual machines stopped the program there.

## What was wrong
| | Built program | The two virtual machines |
|---|---|---|
| `set_union`, `set_intersection` | worked | "not covered", the program did not run |
| `for x in @{3, 1, 2}` | 1, 2, 3 | 3, 1, 2 |
| `@{@{1}}`, `{@{1}: 2}` | worked | an error in the VM written in YumiScript |
| `collections.unique([[1]])` | an error to catch | the program ended |

## Not included
`|` and `&` stay errors. Methods of sets (`add`, `union`) come after 1.0.

## Compatibility
The order of the loop changes in `yumiscript run` for sets of whole numbers. No order was promised, and a built program has had this one.
The reference in Python has the order of Python for sets of texts, which differs from run to run.

## Tests
`tests/fixtures/sets_same.yus` in every executor.

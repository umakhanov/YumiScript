# YEP-0030: `value ?? other`, `user?.name` and `data?["key"]` / Короткая запись для null

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```yumiscript
class User(name, address = null) {}
let user = User("Ann")
print(user.address?.city, user.address?.city ?? "unknown")
let data = {"user": {"name": "Ann"}}
print(data?["user"]?["name"] ?? "guest", data?["boss"]?["name"] ?? "guest")
```

## Specification
* **`A ?? B`** is `A`, and when that is `null` it is `B`. Only `null` counts: `0 ?? 5` is `0`, `"" ?? "x"` is `""`. `B` is worked out only when it is needed.
* **`A?.NAME`** is `null` when `A` is `null`, else `A.NAME`. It also stands before a call: `user?.greet("hi")`.
* **The rest of the chain belongs to it.** In `user?.address.city.upper()` nothing behind `?.` is worked out when `user` is `null`, neither the arguments of calls. Brackets end the chain: `(user?.address).city` is an error for `null`.
* **`A?[KEY]`** is `null` when `A` is `null`, when the map `A` has no such key, and when the list, text, range or tuple `A` has no such place; else it is `A[KEY]`. The sign reads "may be missing". The rest of the chain belongs to it too, and `KEY` is not worked out when `A` is `null`. A key that is there with the value `null` is there: `data?["boss"]["name"]` is then an error, `data?["boss"]?["name"]` is not.
* A key of a wrong kind stays an error: `[1]?["a"]`, `data?[[1]]`; so does `5?[0]`, which has no `[ ]` at all.
* `A?[FROM:TO]` is `null` when `A` is `null`, else `A[FROM:TO]`.
* What stands before the signs is worked out once.
* `??` binds weaker than `+` and stronger than a comparison: `age ?? 0 > 18` is `(age ?? 0) > 18`, `n ?? 1 + 2` is `n ?? 3`.
* What is there but has no such member stays an error: `5?.size`.
* `xs?.add(1)` changes `xs` as `xs.add(1)` does.
* Each sign is two characters without a space between them. There is no `??=`, and nothing is stored through `?.` or `?[ ]`: these are errors, and `yumiscript check` names the way.

**In `yumiscript check`** the result of `?.` and `?[ ]` may be `null` (`E220` where a value is needed); `??` takes that away. `if user?.name != null { ... }` and `if user?.name == "Ann" { ... }` also tell that `user` is there.

## Motivation
Data from other programs is full of parts that may be missing. Without the signs every step needs an `if` or a `get`. They are the most frequent thing that people from C# and JavaScript look for in this area.

They are not part of the material for the first weeks: `if user == null` says the same in words that a beginner knows. The reference and the pages for people from other languages have them.

## Alternatives
* `A?[KEY]` that is `null` only for a `null` `A`, as in C# and JavaScript, and an error for a missing key. Data from JSON misses keys more often than whole maps, so every step would need `get` again. In JavaScript a missing key gives `undefined` anyway, so `data?.["a"]?.["b"]` there does what this does.
* `or` for the other value: `0 or 5` would have to give 5, and `or` gives `true` or `false` in YumiScript.
* A lower precedence than comparisons, as in C# and JavaScript: `age ?? 0 > 18` would then be `age ?? false`, a known trap. Swift and Kotlin have the order chosen here.

## Implementation
The parsers write an `if` that gives a value ([YEP-0011](YEP-0011-if-as-a-value.md)). No new node, no new instruction. For `?[ ]` its condition is a hidden function that every executor has: is there no value, or no such key or place in it?

## Compatibility
All were syntax errors.

## Tests
`tests/fixtures/null_ways.yus` and `null_index.yus` in every executor; random programs (`scripts/dev/fuzz_forms.py`); `tests/test_checker.py`; `tests/beginner/mistakes_3.txt` 238 to 241 and 300 to 302.

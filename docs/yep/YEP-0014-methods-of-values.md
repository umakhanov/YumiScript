# YEP-0014: methods of texts, lists and maps / Методы значений

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`text.upper()`, `xs.add(1)`, `m.get("k", 0)`: the everyday work with texts, lists and maps, without a module.

```yumiscript
var fruits = "pear, apple, plum".split(", ")
fruits.add("fig")
print(fruits.sort().join(" < "), fruits.has("fig"), fruits.find("plum"))
```

## The methods

| text | |
|---|---|
| `s.split()` `s.split(separator)` `s.split(separator, limit)` `s.lines()` | a list of texts; without a separator the words between white space, no empty ones; `limit`: at most so many cuts, the rest stays whole |
| `s.trim()` `s.upper()` `s.lower()` `s.replace(old, new)` | a new text; `s.trim("/")` takes these characters off both ends, `s.replace(old, new, 1)` changes at most so many places |
| `s.starts(x)` `s.ends(x)` `s.has(x)` | true or false |
| `s.find(x)` | the place, `null` when it is not there (before 0.9: -1) |
| `s.count(x)` `s.reverse()` | how many times it is there (places do not overlap); the letters from the last to the first |

| list | |
|---|---|
| `xs.add(x)` `xs.insert(i, x)` | change the variable |
| `xs.remove(i)` | changes the variable, gives the item |
| `xs.has(x)` `xs.find(x)` `xs.count(x)` | is it there; its place, `null` when not; how many times |
| `xs.sort(key = null, reverse = false)` `xs.reverse()` `xs.map(f)` `xs.keep(f)` | a new list |
| `xs.join(separator)` | a text; the items are shown as `print` shows them |
| `xs.first()` `xs.last()` | the item; an empty list is an error |
| `xs.get(i)` `xs.get(i, instead)` | the item at this place, `null` or `instead` when there is no such place (0.9.0); -1 is the last one, as in `xs[-1]`; anything but an int is an error |

A range has those that only read: `find has count sort reverse map keep join first last get`, as in `range(5).map(f)`. `first`, `last` and `has` make no list.

| map | |
|---|---|
| `m.get(key, default = null)` `m.has(key)` | the value, or the default; is the key there |
| `m.add(key, n = 1)` | changes the variable: the number under the key grows by n; a key that is not there starts at 0 |
| `m.remove(key)` | changes the variable, gives the value |
| `m.sort(key = null, reverse = false)` `m.top(n)` | a new map in the order of the values, or of `key(name, value)`; `top`: the n largest, the largest first |
| `m.keys()` `m.values()` `m.items()` | lists; `items` has `[key, value]` |

## Specification
* A value that does not have the method says what it is: `an int has no 'upper'`, `null has no 'upper': the value is missing (a function without return, or nothing was found)`, `a range has no method 'add', it has find, has, ...`.
* **Change.** `add`, `insert` and `remove` change what they are called on: a `var` name, a field, an item (`groups["a"].add(1)`). Lists and maps stay values: another variable that had the list keeps the old one. The arguments are computed
  first, then the target is read and changed. A `let` is `xs is immutable; declare with var to reassign`; a value without a place (`[1].add(2)`) is `add changes a list, so it needs a variable, a field or an item to change: ...`.
  A contract of the variable or the field is kept; a change that breaks it leaves everything as it was.
* Everything else only reads.
* A negative position counts from the end.
* `m.add(key)` needs a number (int, float or decimal) under the key: `add needs a number at 'a', not str`. `m.top(n)` with a large n gives all, n below 0 is an error.
* `sort` is stable (a map: equal values keep the order of the map), also with `reverse = true`; `key(item)` gives what is compared.
* **Whose method.** Objects of classes, modules and builders keep their own members: the value decides when the program runs. A class may have a method `add`.
* A method is called: `xs.first` without brackets is `'first' is a method, call it: .first()`.
* An unknown name lists the methods: `a list has no method 'append', it has add, insert, ...`, and the hint says `write xs.add(x)`.
* `int(text)` and `float(text)` stay as they are; there is no `number()`.

## Speed
`xs.add(x)` takes the same time however long the list is: in a local, a global or a captured variable, a field, an item, with a contract or without (only what comes in is checked). `tests/test_list_growth.py` counts the bytes.
`m.remove(k)`, `xs.insert` and `xs.remove` move what stands behind.

## Implementation
The parsers give a call of `add`, `insert` or `remove` on a place a node of its own; bytecode has no new instruction. Native: `rt/list.yus`, and `selfhost/std/_values.yus` for what calls functions of the program.

## Compatibility
Every call was an error (`member access requires a module or object`); that text now stands only for other values.
**A program that recognises a builder by trying** (`try { v.get(0) } catch e { ... }`) sees maps answer to `get` and lists to `last` now; ask for `v.len()` too, which only builders have. The virtual machine written in YumiScript did this and was changed.
Since 0.9.0 lists and ranges answer to `get` as well. Write `fn is_builder(v) { try { v.len() } catch { return false }; return true }`: no list, map, text or range has `len()`.

## Rejected
`length`, `append`, `contains` beside `len`, `add`, `has`: two names for one thing. Properties without brackets.

## Tests
`tests/fixtures/value_methods.yus`, `list_get.yus`, `contracts_in_place.yus` in every executor, `tests/test_list_growth.py`.

# YEP-0031: `for color in Color` and `color.name` / Перечисление в цикле

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```yumiscript
enum Color { Red, Green, Blue }
for color in Color { print(color, color.name) }
for i, color in Color { print(i, color.name) }
```

## Specification
* A loop over an enum gives its members in the order in which they are written. With two names the first is the number from 0. An enum of another file works the same way: `for color in paint.Color`.
* `color.name` is the name of the member as a text: `"Red"`. `str(color)` and `print(color)` stay `Color.Red`.
* A member may be called `name` itself: `Field.name` is the member, `Field.name.name` the text `"name"`.
* From a text to the member: a loop that compares `.name`, or `json.parse` with a class.

## Motivation
Lists of choices, menus and checks of what somebody typed need all members. Until now the program wrote a second list of them, which was forgotten when a member was added.

## Not included
* Values behind the members (`Red = 1`). A `match` or a map from member to value says the same; `yumiscript check` names `.name`.
* The enum as a value of its own (`len(Color)`, `let c = Color`, `Color.Red in Color`).

## Implementation
No new instruction: `ITER` takes an enum. Native: the loop goes over the list of the members, which the compiler knows.

## Compatibility
A loop over an enum and `.name` of a member were errors. The form of `print(color)` does not change.

## Tests
`tests/fixtures/enum_loops.yus` in every executor; `tests/test_checker.py`; `tests/beginner/mistakes_3.txt` 242.

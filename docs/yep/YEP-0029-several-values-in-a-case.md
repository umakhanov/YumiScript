# YEP-0029: several values and a condition in a `case` / Несколько значений и условие в ветви

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```yumiscript
let day = "Sun"
match day {
    case "Sat", "Sun" { print("free") }
    case str if len(day) == 3 { print("work") }
    else { print("this is no day") }
}
```

## Specification
* `case A, B, C` fits when one of the values fits by the rules of [YEP-0023](YEP-0023-match-by-class.md). After a comma the line may end.
* `case ... if CONDITION` also asks the condition. When it does not hold, the next branch is tried.
* Order: the values from left to right until one fits; then the condition, once; nothing behind them is worked out.
* The condition reads the names of the program. A branch makes no names of its own: the value is called as it was before `match`.
* In a branch for one class or kind `yumiscript check` knows what the value is, also in the condition (`case Circle if shape.r > 10`). In a branch for several it knows what it knew before.
* A branch with a condition does not count as "takes them all": neither for the warning about a branch that is never reached (`W406`) nor for the question whether a function always returns.

## Motivation
One of two values was `if day == "Sat" or day == "Sun"`, and a `match` with the same body twice. The condition costs nothing more: the comparison and the jump exist in every executor.

## Alternatives
* `case 1 | 2` as in Python: a sign that has no other use here.
* `case 1 or 2`: `1 or 2` is a value (1). It stays what it is, and `yumiscript check` warns (`W406`).
* `case x if x > 3` with a new name: `match` reads a name as a value (`case limit`), so it cannot also make one.

## Implementation
The parsers write one node `cases` with the values and the condition; a branch with one value and no condition stays the node it was, and so does its bytecode. No new instruction.

## Compatibility
A comma or `if` behind the value was a syntax error.

## Tests
`tests/fixtures/match_several.yus` in every executor; `tests/test_checker.py`; `tests/beginner/mistakes_3.txt` 232 to 235.

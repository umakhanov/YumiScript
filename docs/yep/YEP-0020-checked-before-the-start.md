# YEP-0020: what is checked before the start / Что проверяется до запуска

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`yumiscript check` finds the mistakes that are certain to fail and the ones that break a promise written in the program. Types stay optional. `yumiscript check` without a file checks the whole project.

```yumiscript
class Page(number: int, total: int) {
    fn last() -> int { return max(1, (self.total + 9) div 10) }
}
fn title(p: Page) -> str { return "page " + str(p.number) + " of " + str(p.last()) }
print(title(Page(1, 35)))
```

`p.totl`, `p.last(2)`, `title("x")` and `"page " + p.number` are found before the program starts.

## Motivation
Of twenty mistakes planted in `examples/large` the check found seven (docs/stages/s_large.md). Eleven would have reached a user of a program without tests.

## Specification
**Two rules.**
1. Without annotations only a mistake that certainly fails when the line runs is an error.
2. An annotation is a promise. What contradicts it is an error, also when it would fail only sometimes.

A value whose kind is not known is never reported. A warning (`W...`) does not change the exit code of `check`.

| Code | What | Rule |
|---|---|---|
| E201 | a value of another type than the annotation asks for, also in calls of methods, of classes and of functions of other files | 2 |
| E203 | too few, too many or unknown arguments, also for methods, for `User(...)`, for methods of texts, lists and maps and for the functions of the library that are written in YumiScript | 1 |
| E220 | a value that may be `null` is used: `find(3).name` where `find` promises `User?` | 2 |
| E221 | a function with a result type can end without `return` | 2 |
| E222 | a class that cannot be made: a missing method of an interface, the same member twice | 1 |
| E223 | a field, a method or an enum member that is not there, or is private | 1; for an annotated value: 2 |
| E224 | an operation that these kinds do not have: `"a" + 1`, `for x in 5`, `5["a"]`, calling a number, a key that a constant map does not have | 1 |
| W302 | `{name}` or `{o.total()}` in an f-text: without `$` the braces stay in the text | |
| W401 | an import or a variable inside a function that nobody uses (`_name` is left alone). The import of a file that does something when it is imported (adds routes, prints, starts a task), itself or through its own imports, is needed, and so are the imports of a file that holds nothing else | |
| W402 | a line that is never reached | |
| W403 | a function that returns values and can also end without one, when its result type allows `null` | |
| W404 | a function in a condition without its brackets: `if form.good { }` | |
| W406 | a branch `case CLASS` that never fits: its parent stands above it, the class stands there twice, or the value is something else (YEP-0023) | |
| W407 | a `let` in the body of a class that is worked out from a field which a method changes later (YEP-0026) | |
| W408 | `x.find(y)` compared with -1 or 0, or as a condition: it gives `null` when there is nothing, and 0 is a place | |
| W409 | a number is compared with `true` or `false`: `1 == true` | |
| W501 | an older way of doing something that `yumiscript fix` can write in the new way ([COMPATIBILITY_1_0.md](../COMPATIBILITY_1_0.md)). One line for a name, with the number of places | |
| W502 | an older way that has to be replaced by hand | |
| W405 | a mistake of the kind E2.. inside of a `try` with a `catch`: the program runs on, the `catch` hides the mistake. A `try` around one line alone asks whether it fails: nothing is said | |

**`null`.** After `if x == null { return }`, inside `if x != null { }`, after `x != null and` the value is known not to be `null`. The branch may also end with `throw`, `break`, `continue`, `system.exit` or a function that always throws.

**What a value is known to be.** Literals, annotations, `User(...)`, results of functions with a result type or with one obvious kind of result, a name that is not assigned again. After `row["total"]` the name `row` is known to be a map. A `var` that a loop or an inner function changes is not followed.

**A project.** `yumiscript check` takes the folder of `yumiscript.toml` (else the current folder) and checks every `.yus` file once, except in folders that start with `.` or hold a `yumiscript.toml` of their own. Output: `PATH:LINE:COL: CODE text`, then one line with the counts. Exit code 1 when there is an error, 0 with warnings only.

**Types of other files.** `fn f(o: shop.Order)`, `class Boss(...) extends people.User`, where `shop` and `people` are imports of the file. **Not there yet:** it needs the parser and the compiler, the order for them is [s_types_order.md](../stages/s_types_order.md).

**Tests.** `yumiscript test` runs a file and then its functions `test_...` that nothing in the file mentions. Each is named with its result; one that needs an argument has not passed. `testing.equal(got, expected)` shows both values.

## What stays free
- No annotation is ever required, and `any` switches the check off for a value.
- Rows of a database and parsed JSON are maps of unknown content: a wrong key is found only when the line runs.
- `yumiscript run` shows what it showed before: errors that stop the program and the notes of `hints.yus`. The new errors and warnings belong to `yumiscript check`, `lint` and the editor.

## Alternatives
- *Required types* as in C#: a beginner would have to learn them on the first day.
- *A warning instead of an error for rule 2*: a team could not rely on the promise.
- *`setup`, `teardown` and marks for tests*: later, when somebody misses them. A test function can call what it needs.

## The reference
`yumiscript_core/tooling.py` and `yumic check` keep the codes that they had, and the tests go on comparing the two. The new ones are written once, in `selfhost/checker.yus`: a second copy in Python would test only itself, and the behaviour of running programs does not change. `yumiscript_core` stays the reference for running programs.

## Tests
`tests/test_checker.py`: every code with a program that fails when it runs; all `.yus` files of the repository without a false alarm; the forty planted mistakes (`devtools/large/planted_mistakes.py`).

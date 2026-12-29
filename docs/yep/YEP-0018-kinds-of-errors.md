# YEP-0018: errors with a kind / Виды ошибок

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
A caught error says what kind it is.

```yumiscript
let prices = {"tea": 3}
try {
    print(prices["coffee"])
} catch e {
    if e.kind == "key" { print("no such thing: " + e.message) } else { throw e }
}
```

## Specification
* A caught error stays the text that it was. The text has three readings:
  `e.kind`, one word of the table; `e.message`, the text without the place; `e.place`, `FILE:LINE:COLUMN`, empty for an error of the program itself.

| `e.kind` | for example |
|---|---|
| `number` | division by zero, `int("abc")` |
| `index` | `xs[7]`, `[].first()` |
| `key` | a key that the map does not have |
| `type` | `"a" + 1`, a method that the value does not have, a value that does not fit its type |
| `file` | no such file, no permission |
| `data` | JSON, CSV, XML that cannot be read |
| `network` | no connection, a failed request |
| `database` | SQL, tables |
| `timeout` `cancelled` | the time is over; the task was stopped |
| `limit` | out of memory, too deep recursion |
| `user` | a text thrown by the program with `throw` |
| `other` | anything else |

* `throw` of an object keeps the object: `throw Refused("closed", 7)`, then `e.why`. Its fields are its own, also a field `kind`.
* `throw e` in a `catch` keeps the kind.

## How it is found
The kind is read from the text: an error of the runtime starts with its place, and the first words of a table that stand in the message decide (`selfhost/native/rt/errkind.yus`, one table for every executor). So it also works for a text that was stored or sent, and nothing is added to a program that does not ask. A text of the program that looks like an error (`"x.yus:1:2: ..."`) is read like one.

## Not included
`catch e if e.kind == "file"`: a second `catch` form would need rules for several of them and for `finally`; `if` with `throw e` says the same.

## Compatibility
`.kind`, `.message`, `.place` of a text were errors.

## Tests
`tests/fixtures/error_kinds.yus` in every executor.

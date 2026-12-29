# YEP-0004: `for` over an object / `for` по объекту

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-22

## Summary
`for x in OBJECT` works when the object has a method `next()`. One rule for whoever writes such a class: **return the next item; at the end return `null` or `false`.**

## Motivation
The answer of a language model, the events of a server and the lines of a large file arrive piece by piece; such things are objects with `next()`. A beginner writes `for piece in stream` and is right.

```yumiscript
class Countdown(n) {
    fn next() {
        if self.n == 0 { return null }
        self.n = self.n - 1
        return self.n + 1
    }
}
for i in Countdown(3) { print("t-minus", i) }
```

## Specification
* The collection is evaluated once. Before every round `next()` is called without arguments:

| `next()` returns | the loop |
|---|---|
| `null` or `false` | ends |
| `true` | runs; the variable is the object itself, for objects that show the current item in their fields (`for e in api.stream(c, "/events") { print(e.data) }`) |
| anything else, also `0`, `""` and `[]` | runs; the variable is that value |

* Therefore `null`, `false` and `true` cannot be items. A class that has to give them returns them in a list or shows them in a field.
* `break` leaves the object where it is; a later loop goes on from there. `next()` is not called after the end within one loop, a new loop calls it again.
* An error in `next()` is an error at the loop and can be caught there.
* A field named `next` that holds a function counts like the method. An object without `next()` is an error, as before.
* Lists, maps, sets, text and ranges keep their meaning and their speed.

## Rejected
Two methods (`has_next` and `next`) or an end marked by an exception: more to learn, and the streams of `std.ai` and `std.api` had `next()` already. `yield`: a larger change of the language, possible later without a conflict.

## Compatibility
`for` over an object was an error at run time in every executor, so accepted programs keep their meaning. Bytecode: no new instruction. `next()` of `ai.stream` returns the piece of text (it returned `true`); `while s.next() { s.text }` works as before, because a piece is never empty.

## Tests
`tests/test_for_objects.py`: one program (`tests/fixtures/for_objects.yus`) on the reference, its bytecode machine, the native compiler (also with the collector at every third allocation), the YumiScript virtual machine, the Rust virtual machine, Linux ARM64 and WebAssembly.

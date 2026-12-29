# YEP-0024: who called the function that failed / Кто вызвал функцию, которая упала

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
An error that ends the program names the calls that led to it, not only the place where it happened.

```
YumiScript error: shop.yus:2:29: 'price'
      fn price(item) { return item["price"] * 2 }
                              ^
  price called at shop.yus:5:39
  total called at shop.yus:10:24
```

## Motivation
`'price'` in a function that ten others use says nothing about who passed the wrong map. The program had to be started again with `print` in it; on a server there is often no second try.

## Specification
* The lines stand on standard error behind the error (and its line of the program), before a hint. The innermost call comes first.
* A line is `NAME called at FILE:LINE:COLUMN`: the function that was called and the place of the call. A function without a name is `fn`, a method has its own name.
* **At most ten lines.** The same call several times in a row (recursion) is one line with `(N times)`. Of a longer path the first eight lines and the last one stay, `... N more calls` stands between them.
* A contract that a call breaks is told at the place of the call, as before; the path begins with the function that made this call.
* Functions of the library have no line: `xs.map(f)` that fails in `f` gives `f called at` the place of `xs.map`.
* A file that is imported, the body of a `try` and the default value of a field are run, not called: no line.
* **Only for an error that nothing catches.** `e`, `e.message` and `e.place` stay what they were, so nothing about the inside of the program comes into an answer of a site (SEC-23).
* `finally` keeps the path. `catch e { throw ... }` is a new error with the path of the new place.
* `print` and standard output do not change, the exit status neither.

* `yumiscript build --no-call-path` leaves the lines out, and the names of the functions out of the file. The tools of YumiScript are built so: the line `// build: --no-call-path` in the first comment of a program does the same for every way to build it.

## Where
`yumiscript run` (both virtual machines), the reference, bytecode, and built programs for every target: x86-64 and ARM64 (Linux, macOS), Windows, WebAssembly.
In a built program the path of an error that comes out of a green thread or of `parallel.map` begins where the program waited for it: the calls inside the thread or the other process are not told.
Recursion without an end is told with its path in a built program too (not in WebAssembly, where the engine stops it).

## Cost
Nothing is written down while a program runs: the frames are walked when the error leaves. A built program holds the names of its functions and where they begin (the smallest one: about 4 KiB more).

## Rejected
* **A path in `e`.** It would have to be made for every error that is caught, and it would reach the visitors of a site with the first `web.text(str(e))`.
* **Outermost call first**, as in Python. The place that matters most would stand in the middle.

## Tests
`tests/test_who_called.py`: 25 programs, the same lines in every executor.

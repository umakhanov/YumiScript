# YEP-0019: functions of C libraries / Функции библиотек на C

**Status:** Accepted, in 1.0 on Linux x86-64; it also works on Linux ARM64, macOS ARM64 and Windows x86-64, which were tested without real computers (qemu, a model of macOS, Wine) · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
A native program calls functions of a C library that is installed on the computer.

```yumiscript native
import std.clib
let m = clib.open("m")
let cosine = m.function("cos(float) -> float")
print(cosine(0.0))                                   // 1.0
```

## Specification
* `import std.clib` is always needed (other std modules work without the line): it is the visible sign that the program leaves the safe ground.
* `clib.open(name)`: `"z"` finds `libz.so`, `libz.so.0` … `libz.so.39`; a name with `.so` or `/` is taken as it is. On Windows `"z"` is `z.dll` or `libz.dll`, on macOS `libz.dylib`, also in `/usr/lib` and of Homebrew. Windows: a name alone is looked for in the system folder, then beside the program, never in the current folder or in `PATH`, where a stranger can put a file; a path is taken as it is. `library.has(name)`: does it have this function?
* `library.function("NAME(TYPE, ...) -> TYPE")` gives an ordinary function, up to 12 arguments. Without `->` it gives `null`. After every call what C printed is written out, so that it stands in the right order with `print`; a function that prints nothing is quicker with `library.function("...", prints = false)`.

| Type | in C | in YumiScript |
|---|---|---|
| `int`, `int32`, `byte` | `int64_t`/`long`, `int32_t`/`int`, `uint8_t` | int; one that does not fit is an error |
| `uint32`, `uint64` | `uint32_t`, `uint64_t`/`size_t` | int |
| `bool` | `_Bool` | bool |
| `float`, `float32` | `double`, `float` | float |
| `text` | `const char *`, UTF-8 | text or null; C gets a copy that lives during the call, a result is copied |
| `bytes` | `const uint8_t *` | text, list of bytes or buffer; a copy that lives during the call (a buffer: itself) |
| `buffer` | memory that C writes into | `clib.buffer(size)` |
| `pointer` | any address | an opaque value or null; a buffer is accepted |

* `clib.read(place, type, offset = 0)`, `clib.write(place, type, offset, value)`, `clib.copy(pointer, size)`: values inside a buffer or behind a pointer, for structures and results
  that C stores through an address. Inside a buffer the borders are checked.
* A program with `std.clib` is linked with glibc's loader and needs it on the computer. A program without it stays static, as before.

## The unsafe part
* **Nobody can check a signature against the library**: a library does not contain the types. A wrong one gives a wrong number, spoils memory, or ends the program.
* What is checked: the number and types of the arguments, the range of ints, the character 0 in a text, UTF-8 of a result, the borders of a buffer, null in `read`/`write`/`copy`.
* When C crashes, the program ends with `the C function NAME crashed (signal 11): are its name and the types of its arguments right?` and status 128 + signal. It cannot be
  caught: after a crash the memory cannot be trusted.
* Memory that C allocated must be freed by C (`free`, `sqlite3_close` …). Memory behind a pointer is not checked and may be gone.
* C must not keep the address of a `text`, `bytes` or `buffer` after the call.
* A call blocks the whole program, green threads and the server included. In `parallel.map` a library opened before works in every process.

## Left out
* **Callbacks** (C calls YumiScript): an error or a switch of green threads would have to unwind through frames of C. `qsort` and the like are not needed; for others, write a few lines of C.
* Structures by value, functions with `...` that need more than the plain types, variables of a library.
* WebAssembly. The bytecode VMs do not have the module (error at the import line).
* On macOS a function with `...` (`printf`) reads its further arguments from the stack, which nobody tells YumiScript: such functions give wrong values there. On Windows and macOS a crash inside C ends the program without the message.

## Compatibility
`std.clib` is a new module; without the import line the name `clib` stays free. Tests: `tests/test_native_clib.py`.

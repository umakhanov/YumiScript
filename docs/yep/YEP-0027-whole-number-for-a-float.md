# YEP-0027: a whole number where a float is wanted / Целое число там, где нужно дробное

**Status:** Accepted and built (0.9.0, 2026-12-24) · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```text
fn area(r: float) -> float { return 3.14 * r * r }

area(5)          // r is 5.0 (up to 0.8.0: r expects float, incompatible value of type int)
```
C, C++, C#, Java, Go (for a number that is written there) and the type checkers of Python take it. A beginner writes `area(5)` in the first hour and is told that 5 is no number of the right kind.

**The rule:** a place that says `float` takes an `int` and makes the `float` of the same value from it. If there is none, it is an error. Nothing else is ever converted.

## Which places
| Place | |
|---|---|
| argument, `area(5)`, `area(r = 5)`, a default value | converted |
| result, `fn half() -> float { return 1 }` | converted: the caller gets `1.0` |
| `let x: float = 5`, `var`, and every later `x = 6` | converted |
| field of a class or a struct, when it is made and when it is set | converted (like the JSON of classes, where `2` becomes `2.0`, YEP-0026) |
| `float?`, `float \| str` | converted |
| `int \| float`, `any`, no annotation | not converted: an `int` fits as it is |
| `is`, `case float`, the keys of a map | not converted: they ask about a value or look for it |
| `bool` for `float`, `float` for `int`, text for a number | an error as today |

So behind `r: float` there is always a `float`: `print(r)` shows `5.0`, `r is float` is true. The other way, to let the `int` in as it is, would make the annotation a lie and the fast code for `float` impossible.

## Numbers that do not fit exactly
A `float` holds every whole number up to 2^53 and only some of the larger ones. `9007199254740993` would silently become `9007199254740992`.

Only a number that stays the same is converted: made into a `float` and back into an `int`, it has to be the number that it was. So `2 ** 60` is taken and `2 ** 53 + 1` is not, and the message says why: `r: 9007199254740993 does not fit exactly into a float; float(...) rounds it` (`e.kind` is `number`). C++ and C# round silently. The error
can be loosened later, silence cannot be taken back, and whoever wants the rounding writes `float(n)`.

## `list[float]` and `map[str, float]`
| | |
|---|---|
| `let xs: list[float] = [1, 2.5]`, `f([1, 2])`: the list is written at the place | its numbers are converted: `[1.0, 2.5]` |
| `let prices: map[str, float] = {"tea": 3}`: the map is written at the place | its values are converted, `{"tea": 3.0}`; its keys never |
| `list[map[str, float]]`, `map[str, list[float]]`, `list[list[float]]`: written inside of what is written | converted too, at any depth |
| `{"a": [1], "b": ys}` for `map[str, list[float]]` | `[1]` is converted, `ys` existed before: an error if it has a whole number |
| `let ys = [1, 2]` ... `f(ys)`: the list exists already | an error as today, with the hint `ys.map(float)` |
| `{"a": 1} + {"b": 2}`, `if ... { [1] } else { [2] }`: what an operation gives | exists already, an error with a hint |

To convert a list that exists means either to change it behind the back of its other owners or to copy it, and then `xs.add(...)` in the function no longer reaches the caller. Neither can be seen at the call. The same holds
for a map that exists. `set[float]` and tuples are never converted, and neither is a change of one item: `xs[0] = 1` and `xs.add(1)` on a `list[float]`, `prices["tea"] = 3` on a `map[str, float]` are errors.

Maps and what is written inside of a list came on 2026-12-24, after the first form of this rule: a table of prices is one of the first programs that somebody writes.

`json.parse(text, User)` keeps its own rule from YEP-0026: JSON has only one kind of number, so a number for a `float` field is rounded there, also a large one.

## What `yumiscript check` says
* E201 goes away where the number is converted, and stays for a list that exists already (with the hint) and for a written number that does not fit exactly.
* Behind the place the kind is `float`, never `int`: what it knows about results does not get weaker.
* The first rule of YEP-0020 stays true: an error is only what certainly fails.

## What it costs
* A value that is a `float` already goes through the same comparison as today and nothing else. The conversion stands on the path that ends with an error today.
* An `int` for a `float`: one comparison and one conversion of the processor, instead of an error.
* The check of an annotation gives back a value instead of only looking at it. In machine code that is a register that is written again; in the bytecode the instruction for the check has to store its answer.
* Lists: nothing for a list that exists (it is looked through as today), one conversion for each written number, at build time when it is a literal.
* **Measured** (x86-64, instructions): the tasks `fib32`, `methods`, `params` and `floats` do the same number as before; a call with a `float` for a typed parameter costs 5 more; an `int` that is converted while the program runs costs about 145, one that is written in the program nothing.
* A place that says `float` always holds one, so the compiler keeps it as bare bits whatever it is given: `var x: float = 0` is as fast as `var x = 0.0`. The programs `benchmarks/floats100` are written that way; the table stands in `docs/PERFORMANCE.md`.

## Old programs
Every program that runs today does the same afterwards: only errors become results. The one difference is a program that catches exactly this error to tell an `int` from a `float`; it has `is` for that now (the library and the packages of this repository had eight such places).

## Where it is
* One conversion for each executor: `taken` in `yumiscript_core/contracts.py`, `taken` in `native_runtime/src/types.rs`, `as_float` in `selfhost/vm/yumiscript_vm.yus`, `rt_exact_float` in `selfhost/native/rt/core.yus`. The check of a contract gives back what the place takes, and every place stores that.
* A list or a map that is written at the place carries a mark until the place has looked at it, and the mark says which of the lists and maps in it are written there too: the instruction `WRITTEN` of the bytecode, a register that the compiler knows in a native program, the meta text of a function value whose parameters are known only at run time.
* `yumic build --check-floats` builds a program in which everything that reads the bits of a float looks at the tag before. `tests/test_native_layouts.py` runs every place of the table above with it, on x86-64, without the optimizer, with the collector at work and on ARM64; `scripts/dev/fuzz_types.py` does the same with random programs and both virtual machines.

## Alternatives rejected
* **Leave it.** Strict and simple, but the first function with `float` fails for a beginner, and the way out, to write `5.0`, says nothing about the program.
* **`int` counts as `float` everywhere, also for `is`** (Python's type checkers). Then `5 is float` and `5 is int` are both true, a `match` depends on the order of its branches, and `r: float` says nothing about what `r` is.
* **Only numbers written in the program, `area(5)` but not `area(n)`** (Go). The error comes back with the first variable.
* **Convert lists too, with a copy.** See above: `add` in the function would be lost without a word.

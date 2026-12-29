# YEP-0033: a thousand calls inside each other / Глубокая рекурсия

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```yumiscript
class Tree(value, left = null) {
    fn sum() { return self.value + (if self.left == null { 0 } else { self.left.sum() }) }
}
var tree = null
for i in range(1000) { tree = Tree(1, tree) }
print(tree.sum())
```

`yumiscript run` stopped at 128 calls inside each other, a built program went on. Walking a tree, a folder or the parts of a text needs more.

## Specification
* **At least 1000 levels in every executor**, as in Python, whatever is on the way: a plain call, `try`, `finally`, a function given to `map` or `sort`, a method, a constructor, `next()`.
* The three bytecode machines allow 5000 open frames. A call is one frame; a call inside of `try` and one through `map` are two, so these forms reach about 2500 levels.
* A built program goes on until its stack is full: about 260 000 plain calls with the usual 8 MB on Linux, about 15 000 inside of `try`.
* **Behind the limit** the program ends with status 1 and an error that names the calls. It cannot be caught, and the process does not crash. `yumiscript run` adds the advice to begin with the case that has an answer at once.

## Implementation
The VM in Rust runs on a stack of 1 GB of address space; only what is used takes memory. The VM written in YumiScript needed only the number. The reference in Python raises the limit of Python.

## Compatibility
A program that ended with `VM call frame limit exceeded` between 128 and 5000 calls runs now. One that calls itself without an end stops later, after 5000 calls.

## Tests
`tests/fixtures/deep_calls.yus` in every executor; `test_calls_without_an_end` in `tests/test_short_forms.py`.

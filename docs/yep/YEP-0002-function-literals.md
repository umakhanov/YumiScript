# YEP-0002: function literals with a body / Литерал функции с телом

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-22

## Summary
Besides `fn(x) => expression`, a function value may have a body: `fn(x) { statements }`. The parameters, defaults and result type are written as before.

## Motivation
A handler that changes state needs an assignment, and an assignment is not an expression, so every button needed a named function:
`fn add() { count = count + 1 }` and later `ui.button("Add", add)`. Now `ui.button("Add", fn() { count = count + 1 })`. Python's `lambda` cannot do this at all.

## Specification
* Grammar: `fn` parameters [`->` type] ( `=>` expression | `{` statements `}` ).
* The meaning is that of a named inner function with the same body: the same capture of outer variables (reading and assigning), `return`, `null` when the end is reached, its own loops
  (`break` and `continue` do not leave it). `str` of it is `<function>`.
* **Lines inside parentheses.** Newlines inside `( )` and `[ ]` are normally ignored. Inside the body of a literal they separate statements again, also when the literal is an argument;
  after its `}` they are ignored again.
* **No conflict with maps.** `fn() => {"a": 1}` still returns a map. `fn() {` was always a syntax error (`expected =>`), so no program that was accepted changes its meaning.
* Formatter: the body moves by one step, whatever brackets stand before it on its line.

## Compatibility
The syntax tree node is the old one (its body was already a list of statements), so the compiler, the bytecode, both virtual machines and the analyzer needed no change; only the lexers and
parsers did (YumiScript, the Python reference, the Rust virtual machine). The formatter gives the same text as before for all
854 `.yus` files of the repository.

## Alternatives considered
A trailing block (`ui.button("Add") { ... }`): a second way to pass an argument. `do ... end`: a second kind of block.

## Tests
`tests/test_function_literals.py`.

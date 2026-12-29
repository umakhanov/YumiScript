# YEP-0013: std modules without `as`, and without an import / Импорты

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
`import std.json` binds `json`; `import std.json, std.files` binds both; and a standard module needs no import at all.

```yumiscript
print(json.encode([1, 2]), math.sqrt(16.0))
```

## Specification
* `import std.NAME` is `import std.NAME as NAME`, the same for `pkg.NAME`. Several, with or without `as`, are separated by commas. A file still needs its name: `import "shapes.yus" as shapes`.
* A name that is used, that is the name of a standard module, and that is declared nowhere in the file (`let`, `var`, `fn`, a parameter, a loop, `catch`, a class, a field, an enum, an import) is imported by the compiler
  before the first statement. So an own name always wins, wherever in the file it stands.
* In a session (`yumiscript repl`) the names of the earlier lines count as declared.
* The names come from one generated list, `STD_MODULES` in `selfhost/analyzer_std.yus` (`scripts/gen_std_names.py`); names that start with `_` are not in it.
* `yumiscript check`, the editor, `yumiscript doc`, the hints and the bundler use the parser's result. A document does not list a module that the program did not import by itself.

## Compatibility
`import std.NAME` without `as` was a syntax error, the use of an undeclared name `unknown name: json`. A new standard module can give a name to a program that used it by mistake only: such a program did not run.

## Rejected
Imports of files without a name; one import of everything (`import std`): the reader would not know where a name comes from.

## Tests
`tests/fixtures/value_methods.yus`, `tests/test_short_forms.py`.

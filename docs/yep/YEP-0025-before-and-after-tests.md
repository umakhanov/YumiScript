# YEP-0025: before and after a test, and one test alone / Подготовка, уборка и один тест

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```text
var db = null
fn before_each() { db = open_empty() }
fn after_each() { db.close() }
fn after_all() { files.remove("test.db") }

fn test_add() { ... }
fn test_remove() { ... }
```

```sh
yumiscript test                                   # all files of tests/
yumiscript test test_add                          # this function, in whatever file it stands
yumiscript test FILE.yus test_add                # this function of this file
```

## Specification
* The lines of the file run first, once: they are the preparation for all tests, so there is no `before_all`.
* `before_each()` runs before every function `test_...`, `after_each()` after it, also when it failed. `after_all()` runs once at the end, also when some failed.
* As with `test_...`, a function that the file names itself anywhere is its own business and is not run by the command. Without functions `test_...` none of the three is run.
* `before_each` fails: the test has failed (`FAIL test_add: before_each: ...`) and is not run; `after_each` runs. `after_each` fails: the test has failed (`after_each: ...`). `after_all` fails: the file has failed.
* None of them takes an argument. What a test needs stands in a variable of the file.
* `system.exit` inside a test ends the file at once, without the clean-up.
* **Choice:** a word `test_...` without a point or a slash that is no file is the name of a function. Several names may be given. Only files that have one of them are run, their own lines too. A name that no file has is an error. A test that the file calls itself cannot be chosen: that is an error, not a pass.
* The Python version runs whole files and refuses names.

## Compatibility
A test file that has a function `before_each`, `after_each` or `after_all` and never uses it runs it now. The exact text of `yumiscript test --help` changed.

## Alternatives rejected
* **`before_all`:** a second way for what the lines of the file do.
* **`fn test_add(db)`, arguments made by functions of the same name** (pytest): short, but where the value comes from is not visible, and a beginner has to learn it before the first test.
* **A class with tests and `setup`** (unittest): a class only for its two methods.
* **`yumiscript test -k part`:** parts of names choose tests that nobody meant.

## Tests
`tests/test_test_command.py`, on the virtual machine and built.

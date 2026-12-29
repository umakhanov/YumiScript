# YEP-0023: `case CLASS` fits an object of the class / Ветвь `match` по классу

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
A branch of `match` with a class, a struct or an interface fits every object of it.

```yumiscript
class Circle(r) {}
class Square(side) {}
fn area(shape) {
    match shape {
        case Circle { return 3.14 * shape.r * shape.r }
        case Square { return shape.side * shape.side }
        else { return 0 }
    }
}
print(area(Square(3)))
```

## Motivation
Until 0.8.0 `case Circle` was no error and never fitted: the object was compared with the class itself. The program printed the answer of `else` and said nothing. There was no other way to ask an object for its class.

## Specification
A branch `case PATTERN` fits when one of the two is true:

1. `value == PATTERN`, as before;
2. the value of PATTERN is a class (also an abstract one), a struct or an interface, and the value is an object of it, or of a class that has it above itself: by `extends` or by `implements`, over any number of steps.

* **The first branch that fits wins.** An heir has to stand before its parent. `yumiscript check` warns about an heir behind its parent.
* **A class as the value is compared as before.** `let k = Circle; match k { case Circle { ... } }` fits by rule 1. A class is no object of itself, and `Ring` does not fit `case Circle` although Ring extends Circle.
* **Interfaces count by name.** A class with the same methods that does not say `implements` (nor its parent) does not fit.
* **`null`** is no object and fits no class; `case null` fits it.
* **Classes of other files:** `case shop.Order`. Two classes of the same name in two files are two classes.
* **It is the value of the pattern that counts, not its form:** `case known[0]` and `case pick()` with a class in it work the same way.
* The value is worked out once; a pattern is worked out only when no branch before it fitted.
* The name of an enum fits every member of it (`case Color` for `Color.red`), and the built-in kinds fit their values (`case int`, `case list`): since [YEP-0026](YEP-0026-classes.md), with the rule of `v is T`.
* `==` does not change: `Circle(1) == Circle` is `false`.

## Not included
* The fields of the object as names of their own (`case Circle(r)`): use `shape.r`.
* A condition in a branch and several patterns in one: since [YEP-0029](YEP-0029-several-values-in-a-case.md).

## Bytecode
`BINARY` gets the operator `"case"`: the rule above on the two uppermost values. The compiler writes it for every pattern that is not a literal (a number, a text, `true`, `false`, `null`), and `"=="` for a literal, so the bytecode of a `match` over numbers and texts stays what it was.

* **Old bytecode in a new machine** keeps its `"=="` and behaves as it did: `case Circle` does not fit. Compile it again for the new meaning.
* **New bytecode in an old machine** (0.8.0 and before) is refused before the first line: `invalid operand for BINARY`. It cannot run with the wrong meaning.

## Compatibility
Only a branch that never fitted changes. A program that relied on it, with a class in a `case` and objects as values, takes another branch now.

## Alternatives rejected
* **`case CLASS` is an error.** Breaks programs that compare classes as values, and leaves no way to ask for the class of an object.
* **A new word, `case is Circle`.** One more thing to learn; every reader takes `case Circle` for this meaning already.
* **`value is Circle` as an expression.** Useful outside of `match` too, but a second way for the same question. It can be decided later.

## Tests
`tests/fixtures/match_class.yus` with its output in every executor (`tests/test_short_forms.py`); `tests/test_checker.py`.

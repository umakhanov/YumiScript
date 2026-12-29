# YEP-0021: types of other files / Типы из других файлов

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
A class, interface or enum of an imported file can be a type and a parent: `ALIAS.NAME`.

```text
import "shop.yus" as shop

fn show(o: shop.Order) -> int { return o.total() }
fn may(r: shop.Role?) -> bool { return r == shop.Role.admin }
class Big(more: int) extends shop.Order implements shop.Named { ... }
```

## Specification
* `ALIAS.NAME` stands wherever the name of a class can: in a contract (also inside `list[...]`, `map[...]`, `?`, `|`), after `extends` and after `implements`.
* `ALIAS` is an import of a file or a package, above in the file. The standard library has no such types. One point only.
* A name with `_` in front stays closed: `unknown public module member: _Order`.
* The contract of a field and the default value of a field belong to the file where the class stands: `class Order(price = next_price())` calls `next_price` of its own file, also for
  a class of another file that extends it.
* Two contracts are the same when they mean the same class: `Order` in `shop.yus` and `shop.Order` elsewhere are; two classes `Order` of two files are not.
* A variable with the name of the import does not hide the type.
* A class may add a field without a default value behind the defaults of its parent; it is given by name: `Big("tea", more = 5)`.

## Representation
The name is one text with a point: in the tree (`{"type": "nominal", "args": ["shop.Order"]}`, the parent and the interfaces of a `record`) and in the bytecode, whose format does not
change. An older VM answers `unknown name: shop.Order`.

## Compatibility
`x: shop.Order` was a syntax error before. Tests: `tests/fixtures/types_of_other_files.yus`, `tests/test_types_of_other_files.py`.

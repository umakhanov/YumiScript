# YEP-0026: classes: JSON, the class of a value, own fields, the method of the parent / Классы

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-24

## Summary
```text
class Item(name: str, price: int) {}
class Order(id: int, items: list[Item] = []) {
    let made = datetime.today()                       // 1. a field that the caller does not give
    fn title() { return f"order ${self.id}" }
}
class Express(door: str) extends Order {
    fn title() { return super.title() + " to " + self.door }      // 2. the method of the parent
}

json.save("order.json", Order(7, [Item("tea", 3)]))   // 3. an object to JSON
let order = json.load("order.json", Order)            //    and back, checked
if order is Express { print(order.door) }             // 4. the class of a value
```

Four things in one design because they meet: what is a field decides what is in the JSON, and what a class is decides what can be read back.

## What was tried first
All of this was run with 0.8.0:

* `class Order(price, count, total = price * count)` works: a default value may use the fields before it. But `total` is an argument too: `Order(2, 3, 100).total` is 100.
* That does harm with a parent. `class A(x, _cache = {})`, `class B(y = 0) extends A`: `B(1, 2)` puts the 2 into the private `_cache`, without a word.
* `json.encode(object)` is an error, also for an enum. So nothing that works today changes there.
* `Secret` of `ecosystem/secrets` keeps its text in a **public** field `value`. With any "public fields go into JSON" it would leak. See "What never goes into JSON".
* There is no way to ask whether a value is a text or a list. The programs of this repository do it with `try { let x: str = v ; return true } catch { return false }`.

## 1. Own fields
A line `let NAME = VALUE` or `var NAME = VALUE` in the body of a class, before, between or behind the methods, with a type if wished (`var items: list[Item] = []`).

* It is worked out when the object is made, top down, after all arguments; those of the parent first. The value may use the fields before it by their bare name, like a default value does, and the names of the file. `self` is not there yet.
* It is no argument: `Order(7, [], "2026-01-01")` is the error `Order: too many constructor arguments`, `made = ...` is `invalid constructor argument: made`.
* `var` can be changed like every field, `let` cannot: `field cannot be assigned: made`. The same two words with the same meaning as everywhere.
* **An argument never falls into a private field of the parent.** When a parent has private fields with default values, they are no arguments of the heir: `B(1, 2)` from above is the error
  `B: argument 2 would go into _cache, which is private in A; give y by name`, and `B(1, _cache = 2)` is `invalid constructor argument: _cache`. A private field without a default value has to be given as before.
* `_name` is private as before. In a `struct` only `let`. In an interface neither.
* A `let` is worked out **once**. `let total = price * count` keeps its value when `price` changes later. What has to follow is a method. `yumiscript check` warns (W407) when a class has such a `let` and the file changes one of the fields it was made from.

## 2. The method of the parent
`super.NAME(...)` inside a method calls the method that the class would have had without its own: the nearest one above. `self` is the same object.

* Also for the names that change lists: `super.add(x)`, `super.remove(x)`, `super.insert(...)` are methods of the parent here.
* Only a call, only inside a method (also in a function inside of it), only when the class has a parent. No `super.field`: there is one object and its fields are in `self`.
* A method that is abstract above is an error when the program is built or checked, not when the line runs. Private methods of the parent stay closed.
* `super` is a word only in this place. A variable `super` of an old program keeps its meaning.

## 3. JSON
### Writing: `json.encode(value)`, `json.save(path, value)`, `web.json`, an answer of a web handler
* An object becomes a JSON object with its public fields in the order of the class, those of the parent first, own fields behind the arguments. At any depth: in lists, in maps, in other objects.
* A member of an enum becomes its name: `"admin"`.
* The name of the class is not written.

### What never goes into JSON
| | |
|---|---|
| a private field `_x` | left out |
| an object that has fields, but only private ones, at any depth | **error**, nothing is written: `$.key: Secret has only private fields, nothing of it can go into JSON`. An empty `{}` or a missing key would hide the mistake |
| an object of the standard library (an application, a client, a connection) | **error**, with the path |
| an object inside of itself | **error** with the path: `$.items[0].owner: this Order is already around it` |
| functions, sets, classes | error, as today |

`Secret` has the private field `_value` since this YEP; `reveal()` is the only way, as its documentation always said.

A public field with a password in it goes into JSON like every other. The rule for a beginner is one sentence: *what others must not see begins with `_`*.

### Reading: `json.parse(text, User)`, `json.load(path, [User])`
The second argument is a class, or `[Class]` for a list of them; it is the writing that `api.typed(answer, ...)` has already, and that takes classes too now. Without it everything stays as it is.

| In the JSON | Result |
|---|---|
| a key is missing, the field has a default value | the default value |
| a key is missing, the type allows `null` (`str?`) | `null` |
| a key is missing otherwise | `$.users[2].age: missing` |
| a key that the class does not have | `$.users[2].agee: User has no field agee, did you mean age? (extra = true leaves unknown keys out)` |
| a value of another type | `$.users[2].age: expected int, got str` |
| `null` where the type does not allow it | `$.name: expected str, got null` |
| `2` for a `float` | `2.0` (JSON writes it so) |
| a name for an enum | the member; else `$.role: expected one of guest, admin` |
| an own field `var` | its value, with its type checked: it is state (a counter, a score) and would be lost otherwise; missing: worked out as for a new object |
| an own field `let` | allowed and not used: it is worked out again, from the fields as they were read |
| a private field, `"_pin": 1` | an unknown key, so nobody can set it from outside |

* **`extra = true`**, for `parse` and `load`, by name: unknown keys are left out, at every depth. For the answers of a foreign service: it adds a field one day, and a running program must not stop for that. A wrong type or a missing key stays an error.
* The first mistake is told: the keys in the order of the JSON, each with everything inside it, then the fields that are missing in the order of the class.
* No error text holds a value from the JSON, only the place, the name and the kind: the value may be a password.
* `json.load` puts the file in front: `std.json.load: users.json: $.users[2].age: missing`. `e.kind` is `"data"`.
* A field with a class, `list[Class]` or `map[str, Class]` as its type is read the same way at any depth. **A field without a type gets what `json.parse` gives:** objects that were in it come back as maps. Who wants them back writes the type.
* What is private is not saved: a private field starts anew. A class cannot be read when it has a private field without a default value (`Card has the private field _pin without a default value, so it cannot be made from JSON`), a field not when its type is an abstract class, an interface, two classes at once (`Circle | Box`), a set, a tuple, or a map whose keys are no texts: JSON does not say which class, or does not have it. The error names the field; `null`, a missing key and an empty map are no trouble.
* An object of an heir in a `list[Shape]` is written with all its fields and is **not** read back as the heir: its own fields are unknown keys of `Shape`, an error. Nothing is lost silently.

What was written with `json.save` can be read with `json.load` and the class, or one of the errors above says why not. The tests check that for every kind of field.

### In a web handler
`web.post(app, "/books", fn(book: NewBook) => ...)`: a parameter with a class as its type is the whole body (JSON or a form); parts of the path and `req` may stand beside it.

* A wrong, missing, unknown or refused field is answered 422 with the name of the field, never with its value: the same as for a single parameter. 400 is for a body that is no JSON.
* **A body is no saved object.** A key of a field from the body of the class, `let` or `var`, is refused here: otherwise `class User(name: str) { var admin = false }` would let a visitor make himself an administrator by sending `"admin": true`.
* Unknown keys are refused too, and there is no switch. The message of a foreign service (a webhook) is read with `fn(req)` and `json.parse(encoding.text(req["raw"]), Event, extra = true)`.
* An argument with a default value can be sent, `class User(name: str, admin = false)` too. The rule for the guide: **for a body take a class that holds only what a visitor may send.**
* `web.get` and `web.delete` have no body: a class there is an error when the route is added.

## 4. The class of a value: `value is TYPE`
`v is T` asks what the value **is**: a value of the type `T`, as annotations name types: a parent, an interface, `shop.Order`. So `5 is float` is false, for ever. Whether a place that wants a `float` takes a
whole number and makes `5.0` of it is another question (YEP-0027) and changes nothing here: `is` never changes a value and never asks what could be made of it.

* `T` is any type that an annotation takes: `Circle`, `shop.Order`, `int`, `str?`, `list[int]`, `int | float`. No list of exceptions to learn.

  | | `int` | `float` | `bool` | `null` | `str?` |
  |---|---|---|---|---|---|
  | `5` | yes | no | no | no | no |
  | `5.0` | no | yes | no | no | no |
  | `true` | no | no | yes | no | no |
  | `null` | no | no | no | yes | yes |
  | `"a"` | no | no | no | no | yes |
* New for annotations too, so that the rule has no hole: `list`, `map`, `set` and `tuple` alone mean `list[any]`, `map[any, any]` and so on.
* `case int`, `case str`, `case list` ... in a `match` follow the same rule (addition to YEP-0023; today they silently never fit). So does the name of an enum: `case Color` fits every member of it. A name that the program gave to something of its own (`fn f(int) { match 6 { case int { ...`) is compared as a value, as before.
* It binds like `==`. The other way round is `not v is Circle`.
* `v is 5` is an error with the hint to write `==`. `v is null` is allowed by the rule and says the same as `v == null`, which stays the usual form.
* Behind `if v is Circle` the check knows the class of `v`.
* `is` is a word only by its place, between a value and a type on one line. A variable, a parameter, a field or a key `is` stays possible: `is is int`. No name can stand behind a value today, so no old program can mean something else. In the 1219 files of this repository the word stands 8 times and never in this place.

## Old programs
| | |
|---|---|
| a program that runs with 0.8.0 | does the same. Every new form was a syntax error or an error of `json.encode` |
| `json.parse(text, x)`, `json.load(path, x)` | was an error (too many arguments) |
| `case int` | never fitted, fits now. Same reasoning as YEP-0023 |
| `secrets.secret("...").value` | was reachable although the documentation names `reveal()` as the only way; an error now |
| new bytecode in an old machine | refused before the first line |

## Alternatives rejected
* **JSON only by a method of the class (`fn to_json()`).** Every class writes its fields a third time, and forgets the new one.
* **`json.encode` with a list of fields to leave out.** The one place that forgets it leaks. A private field cannot be forgotten.
* **Refuse every class with a private field.** Safe, but one `_cache` would take the JSON away.
* **Write the class into the JSON (`"$class": "Circle"`) and make it again.** Then a text from outside chooses which class of the program is made. That is how `pickle` and others became holes.
* **An unknown key is ignored without a word.** `"prot": 8080` in a settings file would silently use the default port. An error can be loosened later, silence cannot be taken back.
* **`let user: User = json.parse(text)` converts by itself.** An annotation checks a value, it does not change it.
* **`kind(v) == "list"`, `v.class`.** Texts have typing errors that nobody finds; `v is lsit` is found by the check.
* **Computed on every reading (a property).** Looks like a field and may cost like a call. A method shows it.
* **`init()` that runs behind the arguments.** A second place where fields are born, and a field could be missing until then.
* **`parent.title()` or `Order.title(self)`.** `parent` is a common name for a variable; the second needs methods without an object. `super` is known from JavaScript, Java and Python.

## Left out on purpose, can come later without harm
Another name in the JSON than in the class; dates and exact decimals as types of fields; `is not`; a row of a database as an object; `==` and printing of objects by their fields; `super` for fields.

## Decided
A own fields, B unknown keys are an error with the switch `extra`, C `is` as an expression, D private fields are left out, E a class as the body of a request: all yes, on 2026-12-24, with the two additions about saved state and about bodies.

## Tests
`tests/fixtures/classes_*.yus` with their output, in every executor; `tests/apps/test_std_web_class_body.py`.

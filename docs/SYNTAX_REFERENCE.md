# YumiScript syntax on one page

The reference is `LANGUAGE_SPEC.md`; every block below is run by the documentation tests.

## Values and variables

```yumiscript
let pi = 3.14        // cannot be changed
var count = 0        // can be changed
count += 1
let typed: int = 4   // a type contract: checked when the value is stored
print(count)
print(typed)
```

Comments start with `//` or `#`. Types: `int`, `float`, `str`, `bool`, `null`, `list[T]`, `map[K, V]`, `any`. A place that says `float` makes one of a whole number (`half(5)` gets `5.0`), also in a list or a map that is written there (`let prices: map[str, float] = {"tea": 3}`). `/` always gives a float; `%` is the remainder; `7 div 2` is `3` (whole division, rounded down); `**` is the power. `0 < x < 10` asks whether `x` lies between.

## Strings, lists, dictionaries

```yumiscript
let who = "YumiScript"
let items = [1, 2, 3]
let ages = {"ann": 31, "bo": 27}
print("Hello, " + who)
print(len(items))
print(ages["ann"])
print(f"Hi, $who, next year you are ${ages["ann"] + 1}")
let long = {
    "first": 1,
    "second": 2 +
        3
}
print(long)
```

Numbers: `42`, `1_000_000` (one `_` between two digits means nothing), `0x1F`, `0b101`; with a fraction `2.5`, `3e8`, `2.5e-3`.

In a text that starts with `f`, `$name` is the value of a variable and `${...}` the value of any expression; `$$` is the character `$`. A format may follow a colon: `${price:.2f}`, `${n:05}`, `${total:,}`, `${share:.1%}`, `${name:>10}`.

```yumiscript
var xs = [3, 1, 2]
xs.add(5)
print(xs.sort(), xs.map(fn(x) => x * 2), xs.keep(fn(x) => x > 2), xs.join("-"), xs[1:3], xs[-1])
print("a,b".split(","), " hi ".trim().upper(), "hello"[:2], "hello".find("l"))
let stock = {"tea": 4}
print(stock.get("milk", 0), stock.keys(), stock.items())
let first, second = "ann bo".split(" ")
let size = if len(first) > 2 { "long" } else { "short" }
print(first, second, size, f"${2 / 3:.3f}")
```

A text over several lines stands between three quotes, with values when an `f` is in front. The indentation of the program is no part of it (the spaces that all its lines have in common; the line of the closing quotes counts):

```yumiscript
let guest = "Ann"
let page = f"""
    <ul>
      <li>$guest</li>
    </ul>
    """
print(page)
```

An empty line stays, a line further to the left than the closing quotes loses nothing, tabs mixed with spaces are an error with the line. Three quotes inside of the text: `\"""`, or `'''` outside. What stands right behind the first quotes on their line is taken as it is, every space of it. All rules: [YEP-0034](yep/YEP-0034-texts-over-lines.md).

The methods of a text: `split` `lines` `trim` `upper` `lower` `replace` `starts` `ends` `find` `has`; of a list: `add` `insert` `remove` `has` `find` `sort` `reverse` `map` `keep` `join` `first` `last`; of a map: `get` `has` `add` `remove` `sort` `top` `keys` `values` `items`. `add`, `insert` and `remove` change the variable, the others give a new value. More: [TEXT_LISTS_MAPS_EN.md](TEXT_LISTS_MAPS_EN.md).

```yumiscript
var totals = {}
for word in ["a", "b", "a"] {
    totals.add(word)         // counts: a new key starts at 0
}
var numbers = [1, 2]
numbers += [3]
print(totals, numbers, 2 in numbers, "ell" in "hello")
print("no line end", end = "")
print()
```

```yumiscript
print({"a": 1, "b": 2} + {"b": 3}, [1, 2] + [3])
let seen = @{3, 1, 2, 1}
print(seen, 2 in seen, seen - @{1}, collections.set_union(seen, [7]))
```

`+` joins two maps, the right one wins. A set has no methods and is not changed: a new one is made.

`in` asks whether a list has an item, a map a key, a text a part. `x += y`, `-=`, `*=` and `/=` also work for `xs[i]` and `object.field`. `xs[i] = v` needs a `var`. Tuples are `(1, 2)`, sets are `@{1, 2}`; both can be keys of a map. A loop over a set of whole numbers goes from the smallest on, over any other set in the order in which it was filled.

## Control flow and functions

```yumiscript
fn describe(n: int) -> str {
    if n < 0 {
        return "negative"
    } else if n == 0 {
        return "zero"
    }
    return "positive"
}
for n in range(-1, 2) {
    print(describe(n))
}
class Countdown(n) {
    fn next() {
        if self.n == 0 { return null }
        self.n -= 1
        return self.n + 1
    }
}
for left in Countdown(3) { print(left) }
for i, fruit in ["apple", "pear"] { print(i, fruit) }
for name, age in {"ann": 31, "bo": 27} { print(name, age) }
var i = 0
while i < 2 {
    i += 1
}
print(i)
let twice = fn(x) => x * 2
print(twice(21))
var clicks = 0
let press = fn() { clicks += 1 }
press()
print(clicks)
```

`for` walks a list or a `range(a, b)` (the right end is excluded), also an object whose method `next()` returns the next item and `null` at the end. With two names, `for a, b in E`, the first is WHERE and the second is WHAT: the number from 0 and the item, or the key and the value of a map (a list inside the list is not taken apart, `for a, b in [[1, 2]]` gives `0` and `[1, 2]`; Python differs here). `continue` and `break` work in both loops. Default parameters: `fn f(a, b = a + 1)`; named arguments follow positional ones: `f(a = 2)`.

A function of one value: `fn double(x) => x * 2`. A list made by a loop:

```yumiscript
let prices = [120, 80, 300]
print([for p in prices { p * 2 }])
print([for p in prices { if p > 100 { p } }])
let goods = [["Tea", 3], ["Milk", 1]]
for (name, price) in goods { print(name, price) }
for i, (name, price) in goods { print(i + 1, name) }
```

Every value on a line of its own is an item. `(name, price)` takes a pair apart ([0036](yep/YEP-0036-lists-by-loops.md), [0037](yep/YEP-0037-short-functions.md), [0039](yep/YEP-0039-pairs-in-loops.md)).

Braces behind a call hold its parts. They arrive as a list in the parameter `children`:

```yumiscript
fn box(name, children) => f"$name: ${children}"
print(box("A") {
    "first"
    for i in range(2) { i }
})
```

Inside, a value on a line of its own is a part, `null` is none and a list is its items. With the parts of `std.ui` this makes pages: [0035](yep/YEP-0035-parts-in-braces.md), [SITES_RU](SITES_RU.md).

## null

`A ?? B` is `B` when `A` is `null`. `A?.NAME` is `null` when `A` is `null`; then the rest of the chain is not worked out either ([YEP-0030](yep/YEP-0030-short-ways-with-null.md)):

```yumiscript
class User(name, friend = null) {}
let user = User("Ann")
print(user.friend?.name.upper(), user.friend?.name ?? "nobody")
```

`A?["key"]` and `xs?[2]` are `null` also when there is no such key or place. This is the short way through data from JSON:

```yumiscript expect="Ann guest null"
let data = {"user": {"name": "Ann"}, "tags": ["a"]}
print(data?["user"]?["name"] ?? "guest", data?["boss"]?["name"] ?? "guest", data["tags"]?[5])
```

They only read: `data?["user"] = 1` is an error.

## Classes, enums, match

```yumiscript
class Point(x, y) {
    fn norm1() {
        return abs(self.x) + abs(self.y)
    }
}
enum Color { Red, Green }
let p = Point(3, -4)
print(p.norm1())
let c = Color.Green
match c {
    case Color.Red { print("red") }
    case Color.Green { print("green") }
    else { print("other") }
}
```

`for color in Color { ... }` walks over the members of an enum, `color.name` is the name as a text ([YEP-0031](yep/YEP-0031-enums-in-loops.md)).

One branch takes several values, and `if` adds a condition ([YEP-0029](yep/YEP-0029-several-values-in-a-case.md)). `case CLASS` and `case int` ask what the value is:

```yumiscript
fn size(n) {
    match n {
        case 0, null { return "nothing" }
        case int, float if n < 0 { return "below zero" }
        case int, float { return "a number" }
        else { return "something else" }
    }
}
print(size(0), size(-2.5), size(7), size("x"))
```

A class can have fields that are not arguments, call the method of its parent with `super`, and `is` asks what a value is. A `struct` is a value: two with the same fields are equal, and it can be a key of a map ([YEP-0026](yep/YEP-0026-classes.md)):

```yumiscript
class Animal(name) {
    var tricks = []
    fn learn(trick) { self.tricks.add(trick) }
    fn say() { return self.name + " knows " + str(len(self.tricks)) }
}
class Dog(age) extends Animal {
    fn say() { return super.say() + ", woof" }
}
let rex = Dog("Rex", 3)
rex.learn("sit")
print(rex.say(), rex is Animal, 5 is int, 5 is float)
struct Place(x, y)
print(Place(1, 2) == Place(1, 2), Place(1, 2), {Place(1, 2): "home"}[Place(1, 2)])
```

`xs is list[int]` looks at every item. Single inheritance is `class B(...) extends A`; `interface` and `abstract class` exist. A class of an imported file is written with the name of the import: `o: shop.Order`, `extends shop.Order` ([YEP-0021](yep/YEP-0021-types-of-other-files.md)). A class, struct, interface or enum inside a function, an `if` or a loop is known in this block only.

## Errors

```yumiscript
try {
    throw "bad input"
} catch e {
    print("caught: " + str(e))
} finally {
    print("done")
}
```

`catch { ... }` without a name is enough when the error is not needed. `e.kind` is one word (`"number"`, `"index"`, `"key"`, `"type"`, `"file"`, `"network"`, `"user"` ...), `e.message` the text without the place, `e.place` the place.

## Modules and the standard library

A standard module needs no import: `json.encode([1])` works as it stands. `import std.json` says it openly, `import std.json as j` gives another name, `import std.json, std.files` takes two.

```yumiscript
import std.math, std.json as j
print(math.floor(2.7), j.encode({"a": [1, 2]}), path.name("/home/ann/notes.txt"))
```

`import std.clib` calls functions of installed C libraries from a native program on Linux x86-64: `clib.open("m").function("cos(float) -> float")`; this part is unsafe ([YEP-0019](yep/YEP-0019-c-libraries.md)).

`import "other.yus" as other` loads a file next to this one; names that start with `_` stay private. The library modules are listed in `STANDARD_LIBRARY.md`. An `import` inside an `if` is known in this block only, but a built program carries it out at its start, whatever the condition says.

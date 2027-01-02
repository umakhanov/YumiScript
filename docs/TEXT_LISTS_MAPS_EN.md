# Texts, lists and maps

The everyday work on one page. По-русски: [TEXT_LISTS_MAPS_RU.md](TEXT_LISTS_MAPS_RU.md). Every block runs; nothing has to be imported.

## Texts

What you do with a text stands behind it after a point. The text itself does not change: you get a new one. `in` asks whether a part is there, `[from:to]` takes a part, and a negative place counts from the end. `split()` gives the words, `split(", ")` cuts at your own separator.

```yumiscript
let name = "  Ann Lee "
print(name.trim().upper())
let words = "red green blue".split()
print(words, len(words), words[0], words[-1])
print("green" in words, "ree" in "green", "green".find("n"), "green".count("e"))
print("a-b".replace("-", "+"), "photo.png".ends(".png"), "one\ntwo".lines())
print("hello"[0:2], "hello"[2:], "hello"[:-1])
```

## Values inside a text

Put `f` before the text. `$name` inserts a variable, `${...}` any expression. After a colon you say how it looks: `.2f` two digits after the point, `,` groups of thousands, `03` zeros in front, `>6` and `<6` the side, `%` percent.

```yumiscript
let price = 1234.5
let item = "tea"
print(f"$item costs ${price * 2}")
print(f"[${price:.2f}] [${price:,.2f}] [${7:03}] [${item:>6}] [${item:<6}] [${0.256:.1%}]")
```

A long text stands between three quotes. Indent it like the rest of the program: that indentation does not get into the text. The closing quotes are the measure.

```yumiscript
let guest = "Ann"
let letter = f"""
    Dear $guest,

      your cake is ready.
    """
print(letter)
```

An empty line stays empty. A line further to the left than the closing quotes loses nothing: the common indentation is smaller then. Tabs in some lines and spaces in others are an error with the line. Three quotes inside the text are written `\"""`.

## Lists that change

Declare the list with `var`. `add`, `insert` and `remove` change it; `remove` takes a place and gives you the item. Places start at 0. A `for` with two names counts for you.

```yumiscript
var tasks = ["wash", "cook"]
tasks.add("sleep")
tasks.insert(0, "wake up")
let done = tasks.remove(0)
tasks += ["read", "run"]
tasks[0] = "wash up"
print(done, tasks)
for i, task in tasks { print(i + 1, task) }
```

## New lists from old ones

These leave the list as it is and give a new one. `sort` can be told what to compare, `keep` keeps the items for which the function says true.

```yumiscript
let numbers = [5, 2, 8, 1]
print(numbers.sort(), numbers.sort(reverse = true), numbers.reverse())
print(numbers.map(fn(n) => n * n), numbers.keep(fn(n) => n > 3))
print(numbers.first(), numbers.last(), numbers[1:3], sum(numbers), numbers.join(", "))
print(numbers.get(1, 0), numbers.get(9, 0))          // 2 0: there is no place 9, so the second one
let people = [{"name": "Bo", "age": 27}, {"name": "Ann", "age": 31}]
for p in people.sort(key = fn(p) => p["name"]) { print(p["name"], p["age"]) }
```

## Maps

A map finds a value by its key. `m[key]` of a missing key is an error, `m.get(key, 0)` gives the 0 instead. `if` can give a value.

```yumiscript
var stock = {"tea": 4, "milk": 0}
stock["bread"] = 2
stock["tea"] -= 1
print(stock["tea"], stock.get("salt", 0), "salt" in stock)
print(stock.remove("milk"), stock.keys(), stock.values())
for name, count in stock { print(name, if count > 2 { "enough" } else { "buy" }) }
```

Where a key or a place may be missing, `m?[key]` and `xs?[2]` give `null`, and `??` puts another value there: `data?["user"]?["name"] ?? "guest"`.

Two maps are joined with `+`. For a key that both have, the right one wins; neither of the two changes:

```yumiscript
let usual = {"color": "red", "size": 1}
print(usual + {"size": 2})
```

## A copy is a copy

A list or a map in a second variable is its own: a change of one does not touch the other. Several names can take several values at once.

```yumiscript
var a = [1, 2]
var b = a
b.add(3)
print(a, b)
let low, high = [1, 9]
var x, y = 1, 2
x, y = y, x
print(low, high, x, y)
```

## Counting and ordering

`m.add(key)` makes the number under the key larger by 1, `m.add(key, n)` by n; a new key starts at 0 by itself. `top(n)` gives the n largest, `sort()` the whole map from the smallest value on. These are maps again, so the loop gets the name and the value at once.

```yumiscript
var seen = {}
for word in "to be or not to be".split() { seen.add(word) }
for word, times in seen.top(2) { print(word, times) }
print(seen.sort(), seen.sort(key = fn(word, times) => word))
var spent = {"tea": 3}
spent.add("tea", 4.5)
spent.add("bus", 2)
print(spent)
```

## If something goes wrong

| Message | What to do |
|---|---|
| `xs is immutable; declare with var to reassign` | write `var xs = ...` instead of `let` |
| `a list has no method 'append', it has add, ...` | the hint under the message names the right one: `xs.add(x)` |
| `'first' is a method, call it: .first()` | the brackets are missing |
| `words.sort()` stands alone in a line and changes nothing | it gives a new list: `words = words.sort()` |
| `list index out of range` | the list is shorter than you think: look at `len(xs)` |

Every method with its exact rules: [YEP-0014](yep/YEP-0014-methods-of-values.md). The whole syntax: [SYNTAX_REFERENCE.md](SYNTAX_REFERENCE.md).

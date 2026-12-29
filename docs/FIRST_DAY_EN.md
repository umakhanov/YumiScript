# The language of the first day

Fifteen ideas are enough for a calculator, a to-do list, a bot, a site and a simple game. Read one, run its example, change it. По-русски: [FIRST_DAY_RU.md](FIRST_DAY_RU.md).

First unpack YumiScript and tell the terminal where it is: [GETTING_STARTED.md](GETTING_STARTED.md), section 1, one minute. Then save an example as `first.yus` and say `yumiscript run first.yus`. A test runs every example of this page; below it stands what it prints.

## 1. Say something: `print`

`print` shows what stands in the brackets. A text is written in double quotes. The computer skips everything after `//`: it is a note for people.

```yumiscript
print("Hello!")   // my first program
print("I can count to", 3)
```

```text
Hello!
I can count to 3
```

## 2. Remember something: `let` and `var`

Give a value a name and use it later. `let` means "this stays", `var` means "this will change". When in doubt write `let`: YumiScript tells you when you need `var`.

```yumiscript
let name = "Ann"
var points = 0
points = 10
print(name, points)
```

```text
Ann 10
```

## 3. Count: numbers

`+ - * /` work as at school, and so do brackets. Division always gives a number with a point. `div` gives the whole part and `%` the remainder: 7 div 2 is 3, and 1 is left. `points += 5` means "add five to points".

```yumiscript
print(2 + 3 * 4, (2 + 3) * 4)
print(7 / 2, 7 div 2, 7 % 2)
var points = 10
points += 5
print(points)
```

```text
14 20
3.5 3 1
15
```

## 4. Build a text: `$`

Put `f` before the quotes and `$name` becomes the value. `${...}` holds a calculation. A text has skills of its own, called with a dot.

```yumiscript
let name = "Ann"
let price = 3
print(f"$name pays ${price * 2} euros")
print(name.upper(), "red, green".replace("red", "blue"))
```

```text
Ann pays 6 euros
ANN blue, green
```

A text over several lines stands in three quotes. The indentation of the program is no part of it.

```yumiscript
let name = "Ann"
let letter = f"""
    Hello, $name!
    Four apples cost ${3 * 4}.
    """
print(letter)
```

```text
Hello, Ann!
Four apples cost 12.
```

## 5. Ask: `input`

`input` waits until a person writes a line and presses Enter. The answer is always a text. To count with it make it a number: `int` for whole ones, `float` for numbers with a point. `str` turns a number into a text.

```yumiscript check
let name = input("Your name: ")
let age = int(input("Your age: "))
print(f"$name, in ten years you will be ${age + 10}")
```

```text
Your name: Your age: Ann, in ten years you will be 41
```

The answers here were `Ann` and `31`.

## 6. Choose: `if`

What stands in the braces happens only when the condition is true. `==` is equal, `!=` is not equal, then `<`, `>`, `<=`, `>=`. "Between" is written as at school: `7 <= age < 18`. Conditions are joined by the words `and`, `or`, `not`. One `=` remembers, two `==` compare.

```yumiscript
let age = 15
if age < 7 {
    print("free")
} else if 7 <= age < 18 and age != 16 {
    print("half price")
} else {
    print("full price")
}
let sign = if age < 18 { "junior" } else { "senior" }
print(sign)
```

```text
half price
junior
```

The last lines show that an `if` can also give a value.

## 7. Repeat while: `while`

`while` repeats as long as the condition is true. `break` leaves at once.

```yumiscript
var left = 3
while left > 0 {
    print(left)
    left -= 1
}
print("Go!")
```

```text
3
2
1
Go!
```

A loop without an end is stopped with Ctrl+C.

## 8. Many things: a list

A list keeps things in order. Places are counted from zero: the first is `[0]`, the last is `[-1]`. `len` tells how many there are. A list that changes is declared with `var`.

```yumiscript
var fruit = ["apple", "pear"]
fruit.add("plum")
fruit[0] = "red apple"
print(fruit[0], fruit[-1], len(fruit))
print("pear" in fruit, fruit.join(" and "))
let words = "one two three".split(" ")
print(words)
```

```text
red apple plum 3
true red apple and pear and plum
[one, two, three]
```

## 9. For each: `for`

`for` takes the things one by one. With two names it also counts, from zero. `range(1, 4)` gives 1, 2, 3: the right end is not included.

```yumiscript
for i, name in ["Ann", "Bo"] { print(i + 1, name) }
var total = 0
for n in range(1, 4) { total += n }
print(total)
```

```text
1 Ann
2 Bo
6
```

## 10. Find by name: a map

A map keeps pairs of a name and a value, like a phone book. `get` gives a spare value when the name is not there.

```yumiscript
var phones = {"Ann": 112, "Bo": 911}
phones["Eve"] = 103
print(phones["Ann"], phones.get("Tom", 0), "Bo" in phones)
for name, phone in phones { print(name, phone) }
```

```text
112 0 true
Ann 112
Bo 911
Eve 103
```

## 11. An action of your own: `fn`

`fn` gives a name to some lines. The brackets hold what the action needs. `return` hands back the answer. A function stands above the place that calls it.

```yumiscript
fn price(count, one) {
    let sum = count * one
    if count >= 10 { return sum / 2 }
    return sum
}
print(price(2, 30), price(10, 30))
```

```text
60 150.0
```

## 12. Ready modules

YumiScript can already do a lot: files, random numbers, dates, sites, windows. The skills are kept in modules. Name the module, write a dot, name the skill. There is nothing to install and nothing to import.

```yumiscript
files.write_text("note.txt", "Buy milk")
print(files.read_text("note.txt"))
let dice = random.integer(1, 6)
print(dice >= 1 and dice <= 6)
print(math.sqrt(16))
```

```text
Buy milk
true
4.0
```

The modules: [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md).

## 13. When it fails: `try`

Sometimes things go wrong: letters instead of a number, no such file. Then the program goes on in `catch` instead of stopping.

```yumiscript
for answer in ["12", "twelve"] {
    try {
        print(int(answer) * 2)
    } catch problem {
        print(f"$answer is not a number")
    }
}
```

```text
24
twelve is not a number
```

## 14. Hand over an action

The name of a function without brackets means "here is the action, call it when you need it". That is how a button learns what to do and a site what to answer. A short action can be written on the spot: `fn(n) => ...`.

```yumiscript
fn big(n) { return n > 10 }
let numbers = [4, 25, 12]
print(numbers.keep(big))
print(numbers.map(fn(n) => n * 2))
```

```text
[25, 12]
[8, 50, 24]
```

## 15. A value by name

When an action has many settings, the one you want is given by its name: `name = value`. The others stay as usual.

```yumiscript
print("a", "b", end = "!\n")
print([3, 1, 2].sort(reverse = true))
```

```text
a b!
[3, 2, 1]
```

## Five programs

They use nothing beyond the fifteen ideas: a test counts it.

- [A calculator](../examples/first_day/1_calculator.yus): write `2 + 3` and get the answer.
- [A to-do list](../examples/first_day/2_todo.yus): remembers until tomorrow, in a file.
- [A Telegram bot](../examples/first_day/3_bot.yus): answers and counts your messages.
- [A site](../examples/first_day/4_site.yus): a guest book with a form, without HTML.
- [A game](../examples/first_day/5_game.yus): catch the falling stars.

They are in the archive. Run one from the folder where you unpacked it: `yumiscript run yumiscript-*/examples/first_day/1_calculator.yus` (on Windows write the name of the folder in full).

## When an error appears

That is normal, everybody meets errors. The message names the file, the line and the place in the line, and `Hint:` below it says what to do (on a Russian system, or with `YUMI_LANG=ru`, it is written in Russian). Begin with the top line of the message.

One message surprises almost everybody. A function that wants a number with a fraction (`float`) takes `half(5)`: inside it is `5.0`. But a very large whole number can give this answer:

```text
n: 9007199254740993 does not fit exactly into a float; float(...) rounds it
```

A `float` holds about 16 digits, so this number would become its neighbour. YumiScript does not change numbers silently. If the neighbour is good enough, write `half(float(9007199254740993))`.

## The rest is for later

- the exact rules and the whole syntax: [SYNTAX_REFERENCE.md](SYNTAX_REFERENCE.md)
- texts, lists and maps in depth: a part `[1:3]`, sorting, `let a, b = 1, 2`: [TEXT_LISTS_MAPS_EN.md](TEXT_LISTS_MAPS_EN.md)
- windows, buttons, phones, games: [TUTORIAL_UI_EN.md](TUTORIAL_UI_EN.md)
- a site with a database and a login: [TUTORIAL_WEBAPP_EN.md](TUTORIAL_WEBAPP_EN.md)
- classes, `match`, the types `int` and `str`, errors of your own with `throw`: [TUTORIAL_EN.md](TUTORIAL_EN.md)
- exercises with checks: [EXERCISES.md](EXERCISES.md)

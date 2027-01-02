# Day 3. A list instead of repeating

Yesterday you wrote almost the same thing three times. Today the program will do that for you.

## 1. A list

```yumiscript
let bread = ["Rye", "Wheat", "Walnut"]
print(bread[0])
print(len(bread))
for one in bread {
    print(one)
}
```

A list is written in square brackets, with commas between the items. `bread[0]` is the first one: counting starts at zero. `len` tells you how many there are.

`for one in bread { … }` means: take each one in turn, call it `one` and do what is in the braces.

**Try it:** add two more kinds of bread to the list. You do not need to change anything else.

## 2. A list on a page

`for` also works inside a page:

```yumiscript native
let bread = ["Rye", "Wheat", "Walnut"]

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    grid(columns = 200, gap = 16) {
        for one in bread {
            card(padding = 24, radius = 18) { heading(one) }
        }
    }
})
web.run()
```

One card in the program, three on the page.

## 3. Name and price together

```yumiscript native
let bread = [
    ["Rye", 4, "Dark and sour"],
    ["Wheat", 3, "Light, with a crust"],
    ["Walnut", 5, "For cheese"],
]

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    grid(columns = 220, gap = 16) {
        for (name, price, words) in bread {
            card(padding = 24, radius = 18, gap = 6) {
                heading(name)
                text(words)
                text(f"$price €", size = 28, weight = 800)
            }
        }
    }
})
web.run()
```

Each bread is a small list of three values. `for (name, price, words) in bread` gives them names.

## 4. If

```yumiscript
let price = 5
if price > 4 {
    print("the dear one")
} else {
    print("the cheap one")
}
```

`if` asks a question. If it is true, what is in the first braces runs. If it is not true, what comes after `else` runs. You compare like this: `>` more than, `<` less than, `==` equal, `!=` not equal.

On a page you can use it to show something only sometimes:

```yumiscript native
let bread = [["Rye", 4, 12], ["Wheat", 3, 0], ["Walnut", 5, 2]]

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    for (name, price, left) in bread {
        card(padding = 20, gap = 4) {
            heading(name)
            if left == 0 {
                text("Sold out", color = "#b91c1c")
            } else {
                text(f"$price €, $left left")
            }
        }
    }
})
web.run()
```

## Task

Make a list of five things you sell: name, price and how many are left. Show them in a grid. If fewer than three are left, add the text `Hurry up!`.

**Check yourself:** change a number in the list, and the message appears or disappears.

One possible answer:

```yumiscript native
let goods = [["Rye", 4, 12], ["Wheat", 3, 2], ["Walnut", 5, 1], ["Oat", 4, 9], ["Corn", 3, 7]]

web.get("/", fn() => page("Bread and Butter") {
    title("Today")
    grid(columns = 200, gap = 14) {
        for (name, price, left) in goods {
            card(padding = 20, radius = 16, gap = 4) {
                heading(name)
                text(f"$price €")
                if left < 3 { text("Hurry up!", color = "#c2410c", weight = 700) }
            }
        }
    }
})
web.run()
```

## If it did not work

| What you see | What to do |
|---|---|
| `3 names, but the value has 2 items` | a value is missing in one row of the list |
| a number shows instead of the name | you need round brackets: `for (name, price) in bread` |
| `=` stores a value | to compare, use two signs: `if left == 0` |

## From memory

1. How do you show every item from the list `goods`?
2. What is `goods[1]`?
3. How do you show a text only if `left` is zero?

<details><summary>Answers</summary>

1. `for one in goods { … }`.
2. The second item: counting starts at zero.
3. `if left == 0 { text("…") }`.

</details>

[Day 4: your own parts](day4.md)

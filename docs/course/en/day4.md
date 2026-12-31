# Day 4. Your own parts

A big website is put together from your own pieces. Today you will learn to make them.

## 1. A function

```yumiscript
fn hello(name) {
    print(f"Hello, $name!")
}
hello("Ann")
hello("Boris")

fn double(x) => x * 2
print(double(21))
```

`fn` makes a new command. The round brackets hold what you give to it. The first command does something, the second one calculates: `=>` means "the answer is this".

## 2. Your own part of a page

```yumiscript native
fn bread_card(name, price) {
    return card(padding = 24, radius = 18, gap = 6) {
        heading(name)
        text(f"$price €", size = 28, weight = 800)
    }
}

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    row(gap = 16) {
        bread_card("Rye", 4)
        bread_card("Walnut", 5)
    }
})
web.run()
```

`return` hands the finished part to the place that asked for it. If you want the cards to look different, you change one place.

## 3. A part that you can put other parts into

```yumiscript native
fn note(title_, children) {
    return card(padding = 24, radius = 18, background = "#fef3c7", gap = 8) {
        heading(title_)
        children
    }
}

web.get("/", fn() => page("Bread and Butter") {
    note("Closed on Monday") {
        text("We sleep.")
        link("When we are open", "/hours")
    }
})
web.run()
```

Everything you put in curly braces when you use the part arrives under the name `children`. The name must be exactly this.

## 4. Sections

A big page is split into sections. `section` takes the whole width of the screen and keeps the parts inside it in the middle:

```yumiscript native
let warm = {"background": "#fff7ed", "text": "#431407", "accent": "#c2410c"}

web.get("/", fn() => page("Bread and Butter", theme = warm) {
    section(background = "#431407", color = "#fff7ed") {
        title("Bread and Butter", size = fluid(44, 110), weight = 800)
        text("We bake at five in the morning.", size = 22)
        button("See the bread", "#bread")
    }
    section("Bread") {
        text("Rye, wheat, walnut.")
    }
    section("Where we are", background = "#ffedd5") {
        text("Mill Street 4, beside the old bridge.")
    }
})
web.run()
```

`section("Bread")` makes the heading and a name for links by itself: `"#bread"` scrolls the page to this section.

## Task

Make a page with three sections: a big title, your goods shown with your own part `bread_card` from a list, and the address. A button in the first section takes you to the second one.

**Check yourself:** the button scrolls to the goods; the cards are made by one function.

One possible answer:

```yumiscript native
let goods = [["Rye", 4], ["Wheat", 3], ["Walnut", 5]]

fn bread_card(name, price) {
    return card(padding = 24, radius = 18) {
        heading(name)
        text(f"$price €", size = 28, weight = 800)
    }
}

web.get("/", fn() => page("Bread and Butter") {
    section(background = "#1c1917", color = "#ffffff") {
        title("Bread and Butter", size = fluid(44, 110))
        button("See the bread", "#bread")
    }
    section("Bread") {
        grid(columns = 220, gap = 16) {
            for (name, price) in goods { bread_card(name, price) }
        }
    }
    section("Where we are") { text("Mill Street 4") }
})
web.run()
```

## If it did not work

| What you see | What to do |
|---|---|
| `takes no parts in braces` | call the last name in the function's round brackets `children` |
| the part does not show | `return` is missing in the function |
| `needs a value in its brackets` | you gave fewer values than the function asks for |

## From memory

1. Which word makes your own part, and which word hands back the finished one?
2. What is the name of what arrived in the curly braces?
3. How is a `section` different from a `card`?

<details><summary>Answers</summary>

1. `fn` and `return`.
2. `children`.
3. A section goes from one edge of the screen to the other and gives a name for links, a card stands inside it.

</details>

[Day 5: motion](day5.md)

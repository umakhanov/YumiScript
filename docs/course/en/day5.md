# Day 5. Motion

Motion is also written with words in round brackets. Today is an easy day: try things and watch.

## 1. Appearing

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    section { title("Scroll down", size = fluid(40, 90)) }
    section("Bread") {
        card(padding = 30, appear = "up") { heading("Rye") }
        card(padding = 30, appear = "left") { heading("Wheat") }
        card(padding = 30, appear = "zoom") { heading("Walnut") }
        card(padding = 30, appear = "blur") { heading("Oat") }
    }
})
web.run()
```

`appear` shows a part when you have scrolled to it. Reload the page and scroll down slowly.

To make the cards appear one after another, tell this to the grid: `grid(columns = 220, appear = {"stagger": 0.1}) { … }`. The number is the pause between them in seconds.

## 2. Answering the mouse

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    grid(columns = 220, gap = 18) {
        card(padding = 30, hover = "lift") { heading("lift") }
        card(padding = 30, hover = "grow") { heading("grow") }
        card(padding = 30, tilt = 8) { heading("tilt") }
        card(padding = 30, glow = "#f59e0b") { heading("glow") }
    }
    button("Magnet", "/", magnet = true)
})
web.run()
```

Move the mouse over each one. A phone has no mouse, so there the cards just stay still.

## 3. A moving background

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    over(backdrop("silk", ["#f59e0b", "#c2410c"])) {
        column(padding = "28vh 6vw", gap = 16, color = "#ffffff") {
            title("Bread and Butter", size = fluid(44, 120), weight = 800, write = "words")
            text("We bake at five in the morning.", size = 22)
        }
    }
})
web.run()
```

`over(background) { … }` puts parts on top of a background. The backgrounds are: `"silk"`, `"aurora"`, `"stars"`, `"particles"`, `"orb"`, `"grid"`. After the name come the colors, up to three.

`write = "words"` shows the title word by word. `28vh` is 28 percent of the height of the screen.

## 4. Numbers and a running line

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    marquee(seconds = 20, size = 28, padding = "20px 0") {
        for word in ["Rye", "Wheat", "Walnut", "Oat"] { span(word) }
    }
    section("In numbers") {
        count_up(1200, after = " loaves", size = fluid(48, 96), weight = 800)
        text("last month")
    }
})
web.run()
```

`marquee` moves without stopping. `count_up` counts up from zero when it can be seen.

## Less is better

If everything moves, you see nothing. The rule: one big movement at the start, `appear` on cards and `hover` on things people press. A person who asked for less motion in their phone settings will see a still page: YumiScript takes care of this by itself.

## Task

Take the page from day four. Add a moving background at the start, cards that appear one after another, and `hover` on the cards.

**Check yourself:** open the page in a narrow window: the text on the background can be read. If it cannot, make the background colors darker or make the background weaker: `backdrop("silk", ["#f59e0b"], 0.5)`.

One possible answer:

```yumiscript native
let goods = [["Rye", 4], ["Wheat", 3], ["Walnut", 5]]

web.get("/", fn() => page("Bread and Butter", theme = {"background": "#1c1210", "surface": "#2a1c18", "text": "#fff7ed", "accent": "#f59e0b", "on_accent": "#1c1210", "line": "#40302a"}) {
    over(backdrop("silk", ["#f59e0b", "#c2410c"], 0.6)) {
        column(padding = "28vh 6vw", gap = 18) {
            title("Bread and Butter", size = fluid(44, 120), weight = 800, write = "words")
            button("See the bread", "#bread", hover = "lift")
        }
    }
    section("Bread") {
        grid(columns = 220, gap = 16, appear = {"stagger": 0.12}) {
            for (name, price) in goods {
                card(padding = 26, radius = 18, hover = "lift") {
                    heading(name)
                    text(f"$price €", size = 28)
                }
            }
        }
    }
})
web.run()
```

## If it did not work

| What you see | What to do |
|---|---|
| nothing moves | check whether "reduce motion" is turned on on your computer |
| `unknown kind` | use a word from the list: `"up"`, `"left"`, `"zoom"`, `"blur"`, `"fade"` |
| the text cannot be read | darker background colors or a weaker background, the third number in `backdrop` |

## From memory

1. How do you make a card appear when you scroll?
2. How do you put a title on a moving background?
3. Where is motion not needed?

<details><summary>Answers</summary>

1. `card(appear = "up") { … }`.
2. `over(backdrop("silk", ["#f59e0b"])) { title("…") }`.
3. Where a person is reading.

</details>

[Day 6: form and database](day6.md)

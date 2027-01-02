# Day 2. Make it pretty

Yesterday your page worked. Today it will become a page you want to show.

## 1. Looks are written in round brackets

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    title("Bread and Butter", size = 64, color = "#7c2d12")
    text("We bake at five in the morning.", size = 20)
})
web.run()
```

After the text comes a comma, a word and a value: `size = 64`. There are many words, but these are the ones you need most often:

| Word | What it changes |
|---|---|
| `size`, `weight` | the size and thickness of letters (`weight = 800` is bold) |
| `color`, `background` | the color of the letters and the color under them |
| `padding` | the empty space inside |
| `gap` | the distance between parts |
| `radius` | how round the corners are |
| `width`, `max_width` | the width |

A color is written like `"#7c2d12"`. Where to get one: type "color picker" into a search and copy the number that starts with `#`.

**Try it:** change `size` to 120, then to 20. Find a size you like.

## 2. Cards and grid

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    title("Our bread", size = 56)
    grid(columns = 220, gap = 16) {
        card(padding = 24, radius = 18) {
            heading("Rye")
            text("Dark and sour. 4 €")
        }
        card(padding = 24, radius = 18) {
            heading("Wheat")
            text("Light, with a crust. 3 €")
        }
        card(padding = 24, radius = 18) {
            heading("Walnut")
            text("For cheese. 5 €")
        }
    }
})
web.run()
```

`card` is a card. It has its own curly braces with its own parts. `grid` puts the cards side by side: `columns = 220` means "columns no narrower than 220 dots, as many as fit".

**Try it:** make the browser window narrow. The cards move under each other by themselves: this is how the website looks on a phone.

`row { … }` puts things side by side in one line, `column { … }` puts them under each other.

## 3. Colors for the whole website

```yumiscript native
let warm = {"background": "#fff7ed", "surface": "#ffffff", "text": "#431407", "muted": "#9a6b4f", "accent": "#c2410c"}

web.get("/", fn() => page("Bread and Butter", theme = warm) {
    title("Bread and Butter", size = 64)
    text("We bake at five in the morning.")
    button("See the bread", "/bread")
})
web.run()
```

`theme` sets the colors for everything at once: `background` is the background, `surface` the cards, `text` the letters, `muted` the pale letters, `accent` the buttons. Change one number, and the whole website changes.

## 4. A size that suits everyone

`size = fluid(40, 96)`: 40 on a phone, 96 on a big screen, and smooth in between. Always write titles this way.

## Task

Build a page: a title with `fluid`, a text, and a grid of four cards with your own `theme`. Pick the colors yourself: one for the background, one for the letters, one bright one for the buttons.

**Check yourself:** open the page in a narrow window. Everything can be read, nothing sticks out past the edge.

One possible answer:

```yumiscript native
let sea = {"background": "#f0f9ff", "text": "#0c2d48", "accent": "#0369a1"}

web.get("/", fn() => page("Bread and Butter", theme = sea) {
    title("Bread and Butter", size = fluid(40, 96), weight = 800)
    text("Four kinds a day, and nothing is left at noon.", size = 20)
    grid(columns = 200, gap = 14) {
        card(padding = 22, radius = 20) { heading("Rye") }
        card(padding = 22, radius = 20) { heading("Wheat") }
        card(padding = 22, radius = 20) { heading("Walnut") }
        card(padding = 22, radius = 20) { heading("Oat") }
    }
})
web.run()
```

## If it did not work

| What you see | What to do |
|---|---|
| `unknown argument paddin` | a typing mistake in the word; YumiScript will suggest a similar one |
| the color does not change | a color is written in quotes and with `#`: `"#c2410c"` |
| `in these braces stand parts` | looks are written in round brackets, not in curly braces |

## From memory

1. Where do you write looks: in round brackets or in curly braces?
2. How do you put cards side by side so that on a phone they move under each other?
3. How do you change the color of all buttons at once?

<details><summary>Answers</summary>

1. In round brackets: `card(padding = 24) { … }`.
2. `grid(columns = 220) { … }`.
3. `page("…", theme = {"accent": "#c2410c"})`.

</details>

[Day 3: lists](day3.md)

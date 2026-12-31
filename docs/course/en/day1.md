# Day 1. Your first page

Today you will write a program and see it in the browser.

## 1. A program is text

Make a folder called `bakery`, and in it a file called `main.yus`. Write this in the file:

```yumiscript
print("Hello!")
```

Open a terminal in this folder and run:

```sh
yumiscript run main.yus
```

`Hello!` appears. `print` shows what stands in the round brackets. Text is always in quotes.

**Try it:** write your name in the quotes and run it again.

## 2. A name for a value

```yumiscript
let name = "Bread and Butter"
let year = 2019
print(name)
print(f"$name opened in $year")
```

`let` gives a value a name. After that you write the name, and the value takes its place. A number is written without quotes.

The letter `f` before the quotes lets you put values into the text: `$name`.

**Try it:** add `let city = "…"` and show a line with the name, the city and the year.

## 3. A page

Delete everything in `main.yus` and write:

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    title("Bread and Butter")
    text("We bake at five in the morning.")
})

web.run()
```

Now run it like this, once for the whole day:

```sh
yumiscript dev main.yus
```

Open http://localhost:8000 in your browser. This is your page. While the command is running, change the file and save it: the page updates by itself. To stop: Ctrl+C.

What is written here:

- `web.get("/", …)`: what to show when a person opens the website. `"/"` is the main page.
- `page("Bread and Butter") { … }`: the page. The round brackets hold its name, which you see on the browser tab. The curly braces hold its parts.
- `title` and `text`: parts of the page, **each on its own line**.
- `fn() =>` just remember it as it is: "build the page again for each guest". Why this is so will become clear on day six.
- `web.run()`: the website is working.

## 4. More parts

```yumiscript native
let name = "Bread and Butter"

web.get("/", fn() => page(name) {
    title(name)
    text("We bake at five in the morning.")
    heading("Where we are")
    text("Mill Street 4, beside the old bridge.")
    button("Our bread", "/bread")
})

web.get("/bread", fn() => page("Our bread") {
    title("Our bread")
    text("Rye, wheat and one with walnuts.")
    link("Back", "/")
})

web.run()
```

`heading` is a smaller title. `button("Our bread", "/bread")` is a button that takes you to another page; `link` takes you to the same place but looks like a link. The second `web.get` says what to show at the address `/bread`.

## Task

Make a third page, `/about`: a title, two texts about yourself and a link back. Put a button to it on the main page.

**Check yourself:** the button opens the new page, and the link brings you back.

## If it did not work

| What you see | What to do |
|---|---|
| `a } is missing` | each `{` needs its own `}`; count them starting from the line that is named |
| `each part stands on a line of its own` | two parts are on one line: move the second one down |
| `unknown name: Hello` | text without quotes |
| "500" in the browser | the reason is written under it: the line of the program and a hint. The same is in the terminal |
| the browser says there is no website | the command `yumiscript dev main.yus` must be running in the terminal |

## From memory

1. What shows text on a page, and what shows it in the terminal?
2. What stands in the curly braces after `page(…)`?
3. How do you make a button to the page `/prices`?

<details><summary>Answers</summary>

1. On a page `text("…")`, in the terminal `print("…")`.
2. The parts of the page, each on its own line.
3. `button("Prices", "/prices")` and also `web.get("/prices", fn() => page("Prices") { … })`.

</details>

[Day 2: looks](day2.md)

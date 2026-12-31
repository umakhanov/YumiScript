# Day 6. The website listens

Today guests will be able to write to you, and the website will remember it.

## 1. A form

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    title("Order bread")
    form("/order") {
        field("Your name", name = "who")
        field("What to bake", name = "what")
        submit("Send")
    }
})

web.post("/order", fn(who, what) => page("Thank you") {
    title(f"Thank you, $who!")
    text(f"We will bake: $what")
    link("Back", "/")
})

web.run()
```

`form("/order")` is a form: what people write in it goes to the address `/order`. `field` is a box to type in: a person sees the first text, the program needs `name`.

`web.post` receives what was sent. `fn(who, what)`: the round brackets hold the same names as the boxes have.

`web.get` shows, `web.post` receives. That is the only difference.

## 2. A value that changes

```yumiscript native
var orders = []

web.get("/", fn() => page("Bread and Butter") {
    title(f"Orders: ${len(orders)}")
    form("/order") {
        field("What to bake", name = "what")
        submit("Send")
    }
    for one in orders { card(padding = 16) { text(one) } }
})

web.post("/order", fn(what) {
    orders.add(what)
    return web.redirect("/")
})

web.run()
```

`let` is forever, `var` can be changed. `orders.add(…)` adds to the list. `web.redirect("/")` sends the person back to the main page.

Now you can see why `fn() =>` stands before the page: there are more orders now, and the page has to be built again.

A longer value inside a text is written in curly braces: `${len(orders)}`.

**Try it:** order something, then stop the program and start it again. The orders are gone: they lived only in memory.

## 3. A database

A database is a file where your data stays.

```yumiscript native
let db = database.open("bakery.db")
database.model(db, "orders", {"who": "text", "what": "text"})

web.get("/", fn() => page("Bread and Butter") {
    title("Order bread")
    form("/order") {
        field("Your name", name = "who", rules = {"required": true})
        field("What to bake", name = "what", rules = {"required": true})
        submit("Send")
    }
    heading("Orders")
    for one in database.find(db, "orders") {
        card(padding = 16) { text(f"${one["who"]}: ${one["what"]}") }
    }
})

web.post("/order", fn(who: str, what: str) {
    if who.trim() == "" or len(what) > 200 { return web.redirect("/") }
    database.insert(db, "orders", {"who": who, "what": what})
    return web.redirect("/")
})

web.run()
```

- `database.open("bakery.db")` opens the database file. If there is none, it makes one.
- `database.model(db, "orders", {…})`: the database has a table called `orders`, and each row in it has `who` and `what`.
- `database.insert` adds a row, `database.find` gives you all of them.
- `one["who"]`: a value by its name.
- `rules` asks the browser not to send empty boxes. But you must also check this yourself, in `web.post`: data can be sent to a website without a browser too.

## Task

Make a page `/letters` with a form "name and message". Keep the messages in a database and show them under the form. Do not save empty ones.

**Check yourself:** stop the program and start it again: the messages are still there. Write `<b>hi</b>` in a message: the `<` and `>` signs themselves must be visible on the page, and nothing breaks.

One possible answer:

```yumiscript native
let db = database.open("letters.db")
database.model(db, "letters", {"who": "text", "words": "text"})

web.get("/letters", fn() => page("Letters") {
    title("Write to us")
    form("/letters") {
        field("Your name", name = "who", rules = {"required": true})
        area("Your letter", name = "words", rules = {"required": true, "max": 500})
        submit("Send")
    }
    for one in database.find(db, "letters") {
        card(padding = 18, gap = 4) {
            heading(one["who"], size = 20)
            text(one["words"])
        }
    }
})

web.post("/letters", fn(who: str, words: str) {
    if who.trim() != "" and words.trim() != "" and len(words) <= 500 {
        database.insert(db, "letters", {"who": who, "words": words})
    }
    return web.redirect("/letters")
})
web.run()
```

## If it did not work

| What you see | What to do |
|---|---|
| `orders is immutable; declare with var` | a list that grows must start with `var` |
| page 422 | a name in `fn(who, what)` does not match the `name` of a box |
| the order did not appear | are you reading from and writing to the same table? |

## From memory

1. How is `web.post` different from `web.get`?
2. Why do orders kept in a `var` disappear?
3. Why check what the browser has already checked?

<details><summary>Answers</summary>

1. `web.get` shows, `web.post` receives what was sent.
2. They are in the program's memory, not in the database file.
3. Data can be sent to a website without a browser too.

</details>

[Day 7: the whole website](day7.md)

# A website in YumiScript: a page the way it looks

You do not need to know HTML, CSS or JavaScript. Each program here is complete: save it as `main.yus`, run `yumiscript run main.yus` and open http://localhost:8000. With `yumiscript dev main.yus` the page updates by itself after each save, and with `yumiscript dev --phone main.yus` you can also open it on a phone on the same Wi-Fi.

## The first page

```yumiscript native
web.get("/", fn() => page("Tea") {
    title("Tea for the evening")
    text("Warm, quiet, without sugar.")
    button("See the prices", "/prices")
})

web.get("/prices", fn() => page("Prices") {
    title("Prices")
    for (name, price) in [["Green", 3], ["Black", 2]] { card { text(f"$name, $price €") } }
})

web.run()
```

- `web.get("/", …)` says what to show at the address `/`.
- `page("Name") { … }` is a page. The curly braces hold its parts, each on its own line.
- Inside it, everything you know works: `if`, `for`, `let`.
- `fn() =>` before the page is needed so that the page is built again for each visitor.

## Parts

| What | How |
|---|---|
| Title, smaller heading, text | `title("…")`, `heading("…")`, `text("…")` |
| A button that goes to an address; a link | `button("Buy", "/buy")`, `link("About us", "/about")` |
| A picture: the file and what is on it | `picture("/files/tea.jpg", "A cup of tea")` |
| Under each other, side by side, in a grid, on a card | `column { … }`, `row { … }`, `grid(columns = 260) { … }`, `card { … }` |
| A section from edge to edge with a heading | `section("Prices") { … }`, a link to it is `#prices` |
| A form and its boxes | `form("/send") { field("Name", name = "who") submit("Send") }`, each part on its own line |

A page without sections is one column that is easy to read. With `section` it takes the screen from edge to edge, and `section(width = 1400) { … }` sets the width of the parts inside.
Any part can have a name for links: `card(id = "hours") { … }` and `link("Hours", "#hours")`.

`grid(columns = 260)`: as many columns at least 260 dots wide as fit. On a phone, one.

## Looks

Looks are written in round brackets, by name:

```yumiscript native
web.get("/", fn() => page("Look", theme = {"accent": "#c2410c", "background": "#fff7ed"}) {
    card(padding = 28, radius = 20, gap = 10, hover = {"background": "#ffedd5"}) {
        title("Bread", size = fluid(32, 64), weight = 800)
        text("Baked at five in the morning.", color = "#7c2d12")
    }
})
web.run()
```

You will often need: `padding` (empty space inside), `gap` (between parts), `background`, `color`, `size`, `weight`, `radius`, `shadow`, `width`, `max_width`, `align`, `text_align`. `fluid(32, 64)`: 32 on a phone, 64 on a big screen.
`phone = {…}` is only for a phone, `dark = {…}` only in the dark theme, `hover = {…}` under the mouse. `theme` sets the colors of the whole page: `background`, `surface` (cards), `text`, `muted` (pale text), `accent` (buttons), `on_accent`, `line`, `radius`, `font`.

All the words for looks: sizes `width` `height` `min_width` `max_width` `min_height` `max_height` `aspect`; empty space `padding` `margin` `gap`; color `background` `color` `opacity`; letters `size` `weight` `font` `italic` `line_height` `spacing` `case` `decoration` `text_align` `text_wrap` `text_shadow`; frame `border` `border_top` `border_bottom` `radius` `shadow` `outline`; place `align` `justify` `self` `grow` `order` `columns` `rows` `span` `position` `top` `left` `right` `bottom` `layer` `overflow`; pictures `fit` `fit_at` `background_size` `background_at` `filter` `blend` `mask` `clip`; `move` `scale` `rotate` `cursor`. When: `hover` `focus` `active` `phone` `tablet` `wide` `desktop` `dark` `still`.
Letters with colors that flow into each other: `fill = gradient(["#7aa2ff", "#ff7ad9"])`, this is for text, not for icons. To push one part to the side inside a column: `self = "start"`.

If you use the same looks in several places, keep them under a name: `let calm = {"padding": 20, "color": "#555"}`, then `card(style = calm) { … }`.

## Motion

Also by name:

```yumiscript native
web.get("/", fn() => page("Motion") {
    over(backdrop("aurora", ["#5b7cff", "#35d6c0"])) {
        title("It moves", size = fluid(48, 110), padding = "20vh 20px", write = "words")
    }
    section("Three cards") {
        grid(columns = 240, gap = 16, appear = {"stagger": 0.1}) {
            for word in ["Fast", "Quiet", "Light"] { card(tilt = 8, hover = "lift") { heading(word) } }
        }
    }
})
web.run()
```

`appear = "up"` (appear when you scroll; also `"blur"`, `"zoom"`, `"left"`), `hover = "lift"` (`"grow"`, `"press"`, `"shine"`), `tilt = 8`, `glow = "#7aa2ff"`, `write = "words"`, `parallax = 0.3`, `magnet = true`. Everything else: [MOTION_EN](MOTION_EN.md).
A person who asked their system for less motion sees the page without motion.

## Your own part

```yumiscript native
fn price(name, sum, children) {
    return card(padding = 24, gap = 8) {
        heading(name)
        text(f"$sum €", size = 36, weight = 800)
        children
    }
}

web.get("/", fn() => page("Plans") {
    row(gap = 16, wrap = "wrap") {
        price("Start", 0) { text("One site") }
        price("Studio", 12) {
            text("Ten sites")
            button("Choose", "/buy")
        }
    }
})
web.run()
```

What you put in curly braces when you use the part arrives in the parameter `children`.

## Form and database

```yumiscript native
let db = database.open("book.db")
database.model(db, "notes", {"words": "text"})

web.get("/", fn() => page("Guest book") {
    title("Guest book")
    form("/add") {
        field("Your words", name = "words", rules = {"required": true, "max": 200})
        submit("Add")
    }
    for note in database.find(db, "notes") { card { text(note["words"]) } }
})

web.post("/add", fn(words: str) {
    database.insert(db, "notes", {"words": words})
    return web.redirect("/")
})
web.run()
```

A function parameter has the same name as the box. What a visitor wrote shows on the page as text: it cannot turn into a program.

**`rules` help the visitor, but they do not protect the website.** The browser checks them, and data can be sent without a browser. Check what matters once more in the function: `if len(words) > 200 { return web.redirect("/") }`.

## Addresses, the visitor, signing in

```yumiscript native
let db = database.open("shop.db")
let goods = database.model(db, "goods", {"name": "text", "price": "int"})
if database.count(db, "goods") == 0 { database.insert(db, "goods", [{"name": "Tea", "price": 3}, {"name": "Milk", "price": 1}]) }

web.get("/", fn(req, q: str = "") => page("Shop") {
    text(f"In the basket: ${web.session_get(req, "count", 0)}")
    form("/", method = "get") {
        field("Search", name = "q", value = q)
        submit("Find")
    }
    for one in database.find(db, "goods") {
        if q.lower() in one["name"].lower() { link(one["name"], f"/thing/${one["id"]}") }
    }
})

web.get("/thing/:id", fn(id: int) {
    let one = web.found(database.get(db, "goods", {"id": id}), "There is no such thing.")
    return page(one["name"]) {
        title(one["name"])
        form("/basket") { submit(f"Take it for ${one["price"]} €") }
    }
})

web.post("/basket", fn(req) {
    web.session_set(req, "count", web.session_get(req, "count", 0) + 1)
    return web.redirect("/")
})
web.run()
```

- `/thing/:id`: the piece of the address with a colon arrives in the parameter with the same name. `id: int` lets in only whole numbers.
- `?q=tea` at the end of the address arrives in the parameter `q`. `= ""` means it may be missing.
- `req` is the request itself. You need it to remember a visitor: `web.session_get(req, name, if_missing)`, `web.session_set(req, name, value)`.
- `web.found(value, text)`: if there is nothing in the database, the visitor sees a 404 page with this text. For your own answer code: `web.page(page("Gone") { … }, 410)`.

Signing in, signing up and roles are ready in `std.accounts`:

```yumiscript native
let db = database.open("site.db")
let app = web.app()
accounts.start(app, db)                 // /register, /login, /account

web.get("/", fn(req) => page("Club") {
    let me = accounts.who(req)
    if me == null { button("Sign in", "/login") } else { text(f"Hello, ${me["name"]}!") }
})
web.run()
```

`web.app()` is needed here because signing in adds its own pages to the website. Closed sections, roles and the owner's page: [OVERVIEW_EN](OVERVIEW_EN.md). Your own looks for the sign in pages: `accounts.start(app, db, page = fn(req, name, parts, status) => web.page(page(name) { parts }, status))`.

In the database, `unique = ["email"]` means that an email cannot repeat, and `unique = [["habit", "day"]]` means that a pair cannot repeat.
Dates, choice lists and the other parts: [GUIDE_STD_RU](GUIDE_STD_RU.md).

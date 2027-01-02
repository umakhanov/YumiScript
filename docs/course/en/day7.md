# Day 7. The whole website

Today you will put everything together into one website. There is almost nothing new.

## 1. A plan on paper

Draw the sections from top to bottom. For the bakery: the start, the bread, the numbers, the order. For each one, write one sentence: what a person should understand or do.

## 2. The whole website

Type it section by section, and after each one look in the browser.

```yumiscript native
let look = {"background": "#1a100c", "surface": "#271913", "text": "#fff4e6", "muted": "#c9a78c", "accent": "#f6a531", "on_accent": "#1a100c", "line": "#3d2a21", "radius": 20}

let bread = [
    ["Rye", 4, "Dark, sour, good for five days"],
    ["Wheat", 3, "A thin crust that sings when it cools"],
    ["Walnut", 5, "For cheese and for long talks"],
    ["Oat", 4, "Soft, for the morning"],
]

let db = database.open("bakery.db")
database.model(db, "orders", {"who": "text", "what": "text"})

fn bread_card(name, price, words) {
    return card(padding = 28, gap = 8, hover = "lift") {
        heading(name, size = 26)
        text(words, color = "var(--muted)")
        text(f"$price €", size = 34, weight = 800, color = "var(--accent)")
    }
}

web.get("/", fn() => page("Bread and Butter", theme = look, language = "en", description = "A bakery on Mill Street") {
    over(backdrop("silk", ["#f6a531", "#b4451b"], 0.6)) {
        column(padding = "26vh 6vw 20vh", gap = 20) {
            title("Bread and Butter", size = fluid(48, 150), weight = 800, line_height = 0.95, write = "words")
            text("We bake at five in the morning, so you do not have to.", size = fluid(18, 26), max_width = 560)
            button("Order bread", "#order", radius = 99, padding = "14px 28px")
        }
    }

    section("Today in the oven", id = "bread") {
        grid(columns = 230, gap = 18, appear = {"stagger": 0.1}) {
            for (name, price, words) in bread { bread_card(name, price, words) }
        }
    }

    section(background = "var(--surface)") {
        grid(columns = 200, gap = 30, text_align = "center") {
            for (number, words) in [[4, "kinds of bread"], [1200, "loaves a month"], [5, "o'clock, every day"]] {
                column(gap = 4) {
                    count_up(number, size = fluid(44, 80), weight = 800)
                    text(words, color = "var(--muted)")
                }
            }
        }
    }

    section("Order", id = "order") {
        form("/order", max_width = 460, gap = 14) {
            field("Your name", name = "who", rules = {"required": true, "max": 60})
            field("What to bake", name = "what", rules = {"required": true, "max": 200})
            submit("Send the order")
        }
    }
})

web.post("/order", fn(who: str, what: str) {
    if who.trim() == "" or what.trim() == "" or len(who) > 60 or len(what) > 200 { return web.redirect("/#order") }
    database.insert(db, "orders", {"who": who, "what": what})
    return page("Thank you", theme = look, language = "en") {
        column(padding = "30vh 6vw", gap = 14) {
            title(f"Thank you, $who!", size = fluid(40, 90))
            text("Come after seven, it will be warm.")
            link("Back", "/")
        }
    }
})

web.run()
```

`"var(--muted)"` takes a color from `theme` by its name. `language` is needed by programs that read the page aloud, `description` is shown by search engines.

## 3. Check before you show it

- [ ] A narrow window: nothing sticks out, everything can be read.
- [ ] A real phone on the same Wi-Fi: stop the program and run `yumiscript dev --phone main.yus`. It will tell you an address like `http://192.168.1.5:8000`, type it into your phone. While it runs this way, everyone on your network can see the website.
- [ ] The Tab key: you can see which button or box is selected.
- [ ] The form: an empty one is not sent, an order is saved, and it is still there after a restart.
- [ ] Read all the texts out loud.
- [ ] Show it to one person and silently watch where they press.

## 4. Show it to others

The program can be built into one file that works on a server without YumiScript:

```sh
yumiscript build main.yus -o bakery
```

How to put it on your own server: [DEPLOYMENT](../../../DEPLOYMENT.md). That is a separate job for an evening, and a server costs money. To start with, it is enough to show the website on your own computer.

## The last task

Make this website your own: a different business, different colors, different words, and one section of your own that is not here.

## Where to go next

- Signing in and roles for visitors: [OVERVIEW_EN](../../OVERVIEW_EN.md).
- All about pages: [SITES_EN](../../SITES_EN.md), about motion: [MOTION_EN](../../MOTION_EN.md).
- Finished websites you can take apart: [examples/sites](../../../examples/sites/README.md).
- A Telegram bot: [TUTORIAL_BOT_RU](../../TUTORIAL_BOT_RU.md).

## After a day and after a week

Close everything and write, from memory, a page with a title, three cards from a list and a button. If it does not work the first time, that is normal, look at days 1–3. Do it again in a week.

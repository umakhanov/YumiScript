# An overview of YumiScript

Every program is whole: save it as `main.yus` and start it with `yumiscript run main.yus`. All names with their arguments: [PUBLIC_NAMES](PUBLIC_NAMES.txt). По-русски: [OVERVIEW_RU](OVERVIEW_RU.md).

## A page out of ready sections: std.site

```yumiscript native
web.get("/", fn() => web.page(site.page("Comet", [
    site.hero("Say it in one line", "One more sentence.", ["Try it", "#prices"]),
    site.reasons("Why", [["Fast", "Ready before your tea."], ["Alive", "It moves."], ["Yours", "One file."]]),
    site.prices("Prices", [{"name": "Small", "price": "$5", "points": ["One page"], "link": "/buy"}], menu = "Prices"),
    site.call("Shall we begin?", "It takes an evening.", ["Begin", "#prices"])
], site.look("night"))))
web.run()
```

One line is one section. The words are yours; type, distances, movement and the phone are taken care of. Sections: `hero`, `strip`, `reasons`, `story`, `steps`, `numbers`, `gallery`, `prices`, `voices`, `questions`, `call`, `footer`, `free` (for any parts of `std.ui`). Looks: `night`, `paper`, `sea`, `garden`, `clay`, `code`, `plain`; your own colour: `site.look("night", accent = "#ff5d8f")`. `menu = "Prices"` puts a section into the bar at the top.

## Sign-in, roles and the page of the owner: std.accounts

```yumiscript native
let db = database.open("shop.db")
let goods = database.model(db, "goods", {"name": "text", "price": "int"})
let app = web.app()
accounts.start(app, db)                      // /register, /login, /logout, /account
accounts.admin(app, "/admin", db, ["goods"]) // the tables, for the role "admin"
let mine = web.group(app, "/my")
accounts.only(mine)                          // who has not signed in goes to /login and comes back
web.get(mine, "/", fn(req) => "Hello, " + accounts.who(req)["name"])
web.run(app)
```

At the first start the terminal shows the link of the owner: `/register?owner=...`. Who registers with it has the role `admin`; the link works once. Coming first is not enough: a stranger who is quicker is a visitor like others. The password is kept as a slow hash; guessing is stopped; the time of an answer does not tell whether a name exists; a new password ends the other sessions. There is no letter for a forgotten password: use `accounts.set_password` in a program of yours.

## A bot: buttons with a value, pages, reminders

```yumiscript native
let db = database.open("bot.db")
let goods = database.model(db, "goods", {"name": "text", "price": "int"})
let bot = telegram.bot(system.getenv("TELEGRAM_BOT_TOKEN", ""))

telegram.pages(bot, "goods", "Choose:", fn(ctx, page) => database.page(goods, page = page, size = 5),
    fn(item) => telegram.button(item["name"], "buy", item["id"]))
telegram.command(bot, "start", fn(ctx) { telegram.show(ctx, "goods") })
telegram.pressed(bot, "buy", fn(ctx, id) {
    let item = database.load(goods, id)
    telegram.reply(ctx, item["name"] + ": " + str(item["price"]))
    telegram.remind(ctx, 3600, "Still thinking?")
})
telegram.run(bot)
```

Also: polls (`vote`, `on_vote`, `end_vote`), `@bot words` in any chat (`on_inline`), groups (`on_join`, `mute`, `ban`, `kick`), a mailing at the right speed that remembers who has had it (`broadcast`), the answer of a language model that grows (`telegram.stream(ctx, ai.stream(brain, ctx["text"]))`), the list of commands (`set_commands`). Why Telegram has refused, in one word: `telegram.why(problem)` gives `"blocked"`, `"no_voice"`, `"no_right"` and others.

## Databases: search, pages, sums

```yumiscript native
let db = database.open("shop.db")
let goods = database.model(db, "goods", {"name": "text", "about": "text", "stock": "int", "kind": "text"})
database.save(goods, {"name": "Green Tea", "about": "from the hills", "stock": 10, "kind": "tea"})
print(database.page(db, "goods", 1, 20, where = database.search("green hills", ["name", "about"])))
print(database.find(db, "goods", {"name": database.has("tea")}))
database.add(db, "goods", {"stock": -2}, {"id": 1})            // two at once do not take each other's
print(database.totals(db, "goods", by = "kind", of = "stock"))
```

`has` and `same` do not care about capital letters, in Russian too. `either` is "one of these conditions", `linked` puts the rows in the place of their numbers. `add` adds inside of the database.

## An API for other programs: keys and limits

```yumiscript native
let db = database.open("shop.db")
let app = web.app()
let api = web.api(app, "/api", keys = db, limit = 100)        // 100 requests a minute for a key
web.get(api, "/hello", fn(req) => {"hello": web.key(req)["owner"]})
print("a new key:", web.new_key(api, "ann", "her program"))
web.run(app)
```

The other program sends `Authorization: Bearer KEY`. A key is shown once, the database has only its SHA-256 sum. Errors come as JSON. `web.run(app, workers = 4)` starts four processes; each of them runs the lines outside of functions, so do not make a key there then.

## Charts and things in 3D on a page

```yumiscript native
let body = [
    ui.chart("line", ["Mon", "Tue", "Wed"], {"Moscow": [3, 5, 4], "Kazan": [2, 4, 6]}, "Orders"),
    ui.chart("ring", ["Tea", "Coffee"], [70, 30], "Sold", unit = "%"),
    ui.model([draw.ball(0, 0, 0, 1, "#ff8f6b"), draw.ring(0, 0, 0, 1.5, 0.1, "#ffd34d")], "A planet with a ring")
]
web.get("/", fn() => page("Numbers") { body })
web.run()
```

The charts `line`, `area`, `bar`, `ring` and `spark` move and answer to the pointer. `ui.model("/files/shoe.glb", "A running shoe")` shows a model from Blender with light, a shadow and reflections; the hand, the scrolling or time turns it. Also for pages: `ui.shared` (a picture flies to the next page), `ui.sideways`, `ui.trace`, `ui.magnet`.

## Games: a level out of rows of text

```yumiscript native
let rows = ["..........", "...o..o...", ".P..###...", "##########"]
let look = {"#": ["#6fbf5a", "#7a5030"], "o": fn(x, y) => draw.circle(x + 20, y + 20, 9, "#ffd34d")}
var level = draw.level(rows, 40, look)
let start = level.find("P")
var hero = draw.rect(start[0], start[1], 28, 36, "#ff5d8f")
var body = draw.mover(hero, level, gravity = 1500)
print(level.all("o"), body.ground)
```

`body.vx = 200`, `body.jump(600)` and `body.step(event.dt)` move the hero, and walls stop him; in 3D too. There are a camera (`follow`), sparks (`burst`), sounds without files (`effect`, `music`), buttons for fingers (`pad`) and gamepads. `draw.scene(…, shadows = true)` draws soft shadows and reflections.

## Jobs by the clock, and time zones

```yumiscript native
tasks.at("09:00", fn() { print("good morning") }, "Europe/Moscow", days = ["Monday", "Friday"])
print(datetime.moment("2027-01-05 09:00", "Europe/Moscow"))    // 2027-01-05T09:00:00+03:00
print(datetime.now("Asia/Tokyo"))
```

With `memory = "jobs.json"` a run that was missed comes at the next start, once. A line of cron does as well.

## Faster

Measured beside Python, with what is still slower: [PERFORMANCE](PERFORMANCE.md#сайты-и-маленькие-задачи).

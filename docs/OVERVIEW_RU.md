# Обзор YumiScript: самое заметное

Каждая программа целая: её можно сохранить в `main.yus` и запустить `yumiscript run main.yus`. Все имена с аргументами: [PUBLIC_NAMES](PUBLIC_NAMES.txt). In English: [OVERVIEW_EN](OVERVIEW_EN.md).

## Страница из готовых частей: std.site

```yumiscript native
web.get("/", fn() => web.page(site.page("Comet", [
    site.hero("Say it in one line", "One more sentence.", ["Try it", "#prices"]),
    site.reasons("Why", [["Fast", "Ready before your tea."], ["Alive", "It moves."], ["Yours", "One file."]]),
    site.prices("Prices", [{"name": "Small", "price": "$5", "points": ["One page"], "link": "/buy"}], menu = "Prices"),
    site.call("Shall we begin?", "It takes an evening.", ["Begin", "#prices"])
], site.look("night"))))
web.run()
```

Одна строка это одна часть страницы. Ваши только слова, а шрифт, отступы, движение и вид на телефоне уже сделаны. Части: `hero`, `strip`, `reasons`, `story`, `steps`, `numbers`, `gallery`, `prices`, `voices`, `questions`, `call`, `footer`, `free` (туда идут любые части `std.ui`). Вид: `night`, `paper`, `sea`, `garden`, `clay`, `code`, `plain`; свой цвет: `site.look("night", accent = "#ff5d8f")`. С `menu = "Цены"` часть появляется в меню наверху. Кавычки у отзывов ставятся по языку.

## Вход, роли и страница владельца: std.accounts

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

При первом запуске терминал показывает ссылку владельца: `/register?owner=…`. Кто зарегистрируется по ней, получает роль `admin`; ссылка срабатывает один раз. Просто прийти первым мало: чужой, который успел раньше, будет обычным посетителем. Пароль хранится как медленный хеш; подбор останавливается; по времени ответа не узнать, есть ли такое имя; новый пароль закрывает остальные входы. Писем «забыли пароль» нет: `accounts.set_password` из своей программы.

## Бот: кнопки со значением, страницы, напоминания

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

Ещё: опросы (`vote`, `on_vote`, `end_vote`), `@бот слова` в любом чате (`on_inline`), группы (`on_join`, `mute`, `ban`, `kick`), рассылка с нужной скоростью, которая помнит, кто уже получил (`broadcast`), ответ нейросети, который растёт на глазах (`telegram.stream(ctx, ai.stream(brain, ctx["text"]))`), список команд (`set_commands`). Почему Telegram отказал, одним словом: `telegram.why(problem)` даёт `"blocked"`, `"no_voice"`, `"no_right"` и другие.

## База: поиск, страницы, итоги

```yumiscript native
let db = database.open("shop.db")
let goods = database.model(db, "goods", {"name": "text", "about": "text", "stock": "int", "kind": "text"})
database.save(goods, {"name": "Green Tea", "about": "from the hills", "stock": 10, "kind": "tea"})
print(database.page(db, "goods", 1, 20, where = database.search("green hills", ["name", "about"])))
print(database.find(db, "goods", {"name": database.has("tea")}))
database.add(db, "goods", {"stock": -2}, {"id": 1})            // two at once do not take each other's
print(database.totals(db, "goods", by = "kind", of = "stock"))
```

`has` и `same` не смотрят на большие и маленькие буквы, русские тоже. `either` это «одно из условий», `linked` ставит на место номеров сами строки. `add` складывает в самой базе.

## API для чужих программ: ключи и пределы

```yumiscript native
let db = database.open("shop.db")
let app = web.app()
let api = web.api(app, "/api", keys = db, limit = 100)        // 100 requests a minute for a key
web.get(api, "/hello", fn(req) => {"hello": web.key(req)["owner"]})
print("a new key:", web.new_key(api, "ann", "her program"))
web.run(app)
```

Чужая программа посылает `Authorization: Bearer КЛЮЧ`. Ключ виден один раз, в базе лежит только его сумма SHA-256. Ошибки приходят как JSON. `web.run(app, workers = 4)` запускает четыре процесса; строки программы вне функций выполняет каждый из них, поэтому ключ там не создавайте.

## Диаграммы и вещи в 3D на странице

```yumiscript native
let body = [
    ui.chart("line", ["Mon", "Tue", "Wed"], {"Moscow": [3, 5, 4], "Kazan": [2, 4, 6]}, "Orders"),
    ui.chart("ring", ["Tea", "Coffee"], [70, 30], "Sold", unit = "%"),
    ui.model([draw.ball(0, 0, 0, 1, "#ff8f6b"), draw.ring(0, 0, 0, 1.5, 0.1, "#ffd34d")], "A planet with a ring")
]
web.get("/", fn() => page("Numbers") { body })
web.run()
```

Диаграммы `line`, `area`, `bar`, `ring`, `spark` двигаются и отвечают на мышь. `ui.model("/files/shoe.glb", "Кроссовок")` показывает модель из Blender со светом, тенью и отражением; её вращает рука, прокрутка или время. Ещё для страниц: `ui.shared` (картинка перелетает на другую страницу), `ui.sideways`, `ui.trace`, `ui.magnet`.

## Игры: уровень из строчек текста

```yumiscript native
let rows = ["..........", "...o..o...", ".P..###...", "##########"]
let look = {"#": ["#6fbf5a", "#7a5030"], "o": fn(x, y) => draw.circle(x + 20, y + 20, 9, "#ffd34d")}
var level = draw.level(rows, 40, look)
let start = level.find("P")
var hero = draw.rect(start[0], start[1], 28, 36, "#ff5d8f")
var body = draw.mover(hero, level, gravity = 1500)
print(level.all("o"), body.ground)
```

`body.vx = 200`, `body.jump(600)`, `body.step(event.dt)` двигают героя, у стен он остановится сам; то же в 3D. Есть камера (`follow`), искры (`burst`), звуки без файлов (`effect`, `music`), кнопки для пальцев (`pad`), джойстик. `draw.scene(…, shadows = true)` рисует мягкие тени и отражения.

## Дело по часам и пояса

```yumiscript native
tasks.at("09:00", fn() { print("good morning") }, "Europe/Moscow", days = ["Monday", "Friday"])
print(datetime.moment("2027-01-05 09:00", "Europe/Moscow"))    // 2027-01-05T09:00:00+03:00
print(datetime.now("Asia/Tokyo"))
```

С `memory = "jobs.json"` пропущенный запуск выполнится при следующем старте, один раз. Вместо часов годится строка cron.

## Быстрее

Замеры рядом с Python, вместе с проигрышами: [PERFORMANCE](PERFORMANCE.md#сайты-и-маленькие-задачи).

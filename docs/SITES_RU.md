# Сайт на YumiScript: страница так, как она выглядит

HTML, CSS и JavaScript знать не нужно. Каждая программа здесь целая: сохраните её как `main.yus`, выполните `yumiscript run main.yus` и откройте http://localhost:8000. С `yumiscript dev main.yus` страница обновляется сама после каждого сохранения, с `yumiscript dev --phone main.yus` её можно открыть и на телефоне в том же Wi-Fi.

## Первая страница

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

- `web.get("/", …)` говорит, что показать по адресу `/`.
- `page("Имя") { … }` это страница. В фигурных скобках стоят её части, каждая на своей строке.
- Внутри работает всё, что вы знаете: `if`, `for`, `let`.
- `fn() =>` перед страницей нужно, чтобы она составлялась заново для каждого посетителя.

## Части

| Что | Как |
|---|---|
| Заголовок, подзаголовок, текст | `title("…")`, `heading("…")`, `text("…")` |
| Кнопка, которая ведёт по адресу; ссылка | `button("Купить", "/buy")`, `link("О нас", "/about")` |
| Картинка: файл и что на ней | `picture("/files/tea.jpg", "Чашка чая")` |
| Друг под другом, рядом, сеткой, на карточке | `column { … }`, `row { … }`, `grid(columns = 260) { … }`, `card { … }` |
| Раздел от края до края с заголовком | `section("Цены") { … }`, ссылка на него `#цены` |
| Форма и её поля | `form("/send") { field("Имя", name = "who") submit("Отправить") }`, каждая часть на своей строке |

Страница без разделов это одна колонка, удобная для чтения. С `section` она занимает экран от края до края, а ширину частей внутри задаёт `section(width = 1400) { … }`.
Имя для ссылки есть у любой части: `card(id = "hours") { … }` и `link("Часы", "#hours")`.

`grid(columns = 260)`: столько столбцов шириной от 260 точек, сколько помещается. На телефоне один.

## Вид

Вид пишут в круглых скобках по имени:

```yumiscript native
web.get("/", fn() => page("Look", theme = {"accent": "#c2410c", "background": "#fff7ed"}) {
    card(padding = 28, radius = 20, gap = 10, hover = {"background": "#ffedd5"}) {
        title("Bread", size = fluid(32, 64), weight = 800)
        text("Baked at five in the morning.", color = "#7c2d12")
    }
})
web.run()
```

Часто нужны: `padding` (воздух внутри), `gap` (между частями), `background`, `color`, `size`, `weight`, `radius`, `shadow`, `width`, `max_width`, `align`, `text_align`. `fluid(32, 64)`: на телефоне 32, на большом экране 64.
`phone = {…}` только для телефона, `dark = {…}` только в тёмной теме, `hover = {…}` под мышью. `theme` задаёт цвета всей страницы: `background`, `surface` (карточки), `text`, `muted` (бледный текст), `accent` (кнопки), `on_accent`, `line`, `radius`, `font`.

Все слова вида: размеры `width` `height` `min_width` `max_width` `min_height` `max_height` `aspect`; воздух `padding` `margin` `gap`; цвет `background` `color` `opacity`; буквы `size` `weight` `font` `italic` `line_height` `spacing` `case` `decoration` `text_align` `text_wrap` `text_shadow`; рамка `border` `border_top` `border_bottom` `radius` `shadow` `outline`; место `align` `justify` `self` `grow` `order` `columns` `rows` `span` `position` `top` `left` `right` `bottom` `layer` `overflow`; картинки `fit` `fit_at` `background_size` `background_at` `filter` `blend` `mask` `clip`; `move` `scale` `rotate` `cursor`. Когда: `hover` `focus` `active` `phone` `tablet` `wide` `desktop` `dark` `still`.
Цвет букв переливом: `fill = gradient(["#7aa2ff", "#ff7ad9"])`, это для текста, а не для значков. Прижать одну часть внутри столбца: `self = "start"`.

Одинаковый вид в нескольких местах держат под именем: `let calm = {"padding": 20, "color": "#555"}`, потом `card(style = calm) { … }`.

## Движение

Тоже по имени:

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

`appear = "up"` (появиться при прокрутке; также `"blur"`, `"zoom"`, `"left"`), `hover = "lift"` (`"grow"`, `"press"`, `"shine"`), `tilt = 8`, `glow = "#7aa2ff"`, `write = "words"`, `parallax = 0.3`, `magnet = true`. Всё остальное: [MOTION_RU](MOTION_RU.md).
Кто просил систему двигать меньше, видит страницу без движения.

## Своя часть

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

То, что при вызове стоит в скобках, приходит в параметр `children`.

## Форма и база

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

Параметр функции называется так же, как поле. Что написал посетитель, выходит на страницу как текст: программой оно стать не может.

**`rules` помогают посетителю, но не защищают сайт.** Их проверяет браузер, а запрос можно послать и без него. Что важно, проверьте в функции ещё раз: `if len(words) > 200 { return web.redirect("/") }`.

## Адреса, посетитель, вход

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

- `/thing/:id`: часть адреса с двоеточием приходит в параметр с тем же именем. `id: int` пропускает только целые числа.
- `?q=tea` в конце адреса приходит в параметр `q`. `= ""` значит, что его может не быть.
- `req` это сам запрос. Он нужен, чтобы помнить посетителя: `web.session_get(req, имя, если_нет)`, `web.session_set(req, имя, значение)`.
- `web.found(значение, текст)`: если в базе пусто, посетитель видит страницу 404 с этим текстом. Свой код ответа: `web.page(page("Gone") { … }, 410)`.

Вход, регистрация и роли готовы в `std.accounts`:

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

`web.app()` здесь нужно, потому что вход добавляет к сайту свои страницы. Закрытые разделы, роли и страница владельца: [OVERVIEW_RU](OVERVIEW_RU.md). Свой вид страниц входа: `accounts.start(app, db, page = fn(req, name, parts, status) => web.page(page(name) { parts }, status))`.

В базе `unique = ["email"]` значит, что почта не повторяется, а `unique = [["habit", "day"]]`: не повторяется пара.
Даты, списки выбора и остальные части: [GUIDE_STD_RU](GUIDE_STD_RU.md).

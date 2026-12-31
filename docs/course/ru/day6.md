# День 6. Сайт слушает

Сегодня гости смогут вам написать, а сайт это запомнит.

## 1. Форма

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

`form("/order")` это форма: то, что в ней написали, уйдёт по адресу `/order`. `field` это поле: первый текст видит человек, `name` нужно программе.

`web.post` принимает отправленное. `fn(who, what)`: в скобках те же имена, что у полей.

`web.get` показывает, `web.post` принимает. Больше разницы нет.

## 2. Значение, которое меняется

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

`let` это навсегда, `var` можно менять. `orders.add(…)` добавляет в список. `web.redirect("/")` возвращает человека на главную.

Теперь видно, зачем `fn() =>` перед страницей: заказов стало больше, и страницу нужно составить заново.

Длинное значение в тексте пишут в скобках: `${len(orders)}`.

**Попробуйте:** закажите что-нибудь, потом остановите программу и запустите снова. Заказы пропали: они жили только в памяти.

## 3. База

База это файл, в котором данные остаются.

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

- `database.open("bakery.db")` открывает файл базы. Нет его, создаст.
- `database.model(db, "orders", {…})`: в базе есть таблица `orders`, у каждой строки есть `who` и `what`.
- `database.insert` добавляет строку, `database.find` отдаёт все.
- `one["who"]`: значение по имени.
- `rules` просит браузер не отправлять пустое. Но проверить нужно и самим, в `web.post`: письмо на сайт можно послать и без браузера.

## Задание

Сделайте страницу `/letters` с формой «имя и сообщение». Сообщения храните в базе и показывайте ниже формы. Пустые не сохраняйте.

**Проверьте себя:** остановите программу, запустите снова: сообщения на месте. Напишите в сообщении `<b>hi</b>`: на странице должны быть видны сами скобки, ничего не ломается.

Один из возможных ответов:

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

## Если не получилось

| Что видите | Что сделать |
|---|---|
| `orders is immutable; declare with var` | список, который растёт, начинают с `var` |
| страница 422 | имя в `fn(who, what)` не совпадает с `name` поля |
| заказ не появился | вы читаете и пишете в одну и ту же таблицу? |

## По памяти

1. Чем `web.post` отличается от `web.get`?
2. Почему заказы из `var` пропадают?
3. Зачем проверять то, что уже проверил браузер?

<details><summary>Ответы</summary>

1. `web.get` показывает, `web.post` принимает отправленное.
2. Они в памяти программы, а не в файле базы.
3. Послать данные на сайт можно и без браузера.

</details>

[День 7: весь сайт](day7.md)

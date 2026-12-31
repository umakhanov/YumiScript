# День 7. Весь сайт

Сегодня вы соберёте всё в один сайт. Нового почти нет.

## 1. План на бумаге

Нарисуйте разделы сверху вниз. Для пекарни: начало, хлеб, числа, заказ. Для каждого одно предложение: что человек должен понять или сделать.

## 2. Сайт целиком

Напечатайте его по разделам и после каждого смотрите в браузер.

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

`"var(--muted)"` берёт цвет из `theme` по имени. `language` нужен программам, которые читают страницу вслух, `description` показывают поисковики.

## 3. Проверка перед показом

- [ ] Узкое окно: ничего не вылезает, всё читается.
- [ ] Настоящий телефон в том же Wi-Fi: остановите программу и запустите `yumiscript dev --phone main.yus`. Она назовёт адрес вида `http://192.168.1.5:8000`, наберите его в телефоне. Пока так запущено, сайт видят все в вашей сети.
- [ ] Клавиша Tab: видно, какая кнопка или поле выбраны.
- [ ] Форма: пустая не уходит, заказ сохраняется, после перезапуска он на месте.
- [ ] Прочитайте все тексты вслух.
- [ ] Покажите одному человеку и молча посмотрите, куда он нажмёт.

## 4. Показать другим

Программа собирается в один файл, который работает на сервере без YumiScript:

```sh
yumiscript build main.yus -o bakery
```

Как поставить его на свой сервер: [DEPLOYMENT](../../../DEPLOYMENT.md). Это отдельное дело на вечер, и сервер стоит денег. Для начала хватит показать сайт на своём компьютере.

## Задание, последнее

Сделайте этот сайт своим: другое дело, другие цвета, другие слова, один свой раздел, которого здесь нет.

## Куда дальше

- Вход и роли для посетителей: [OVERVIEW_RU](../../OVERVIEW_RU.md).
- Всё о страницах: [SITES_RU](../../SITES_RU.md), о движении: [MOTION_RU](../../MOTION_RU.md).
- Готовые сайты, которые можно разобрать: [examples/sites](../../../examples/sites/README.md).
- Telegram-бот: [TUTORIAL_BOT_RU](../../TUTORIAL_BOT_RU.md).

## Через день и через неделю

Закройте всё и напишите по памяти страницу с заголовком, тремя карточками из списка и кнопкой. Не вышло с первого раза: это нормально, загляните в дни 1–3. Повторите через неделю.

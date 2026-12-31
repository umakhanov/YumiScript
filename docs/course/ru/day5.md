# День 5. Движение

Движение тоже пишут словами в круглых скобках. Сегодня лёгкий день: пробуйте и смотрите.

## 1. Появиться

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    section { title("Scroll down", size = fluid(40, 90)) }
    section("Bread") {
        card(padding = 30, appear = "up") { heading("Rye") }
        card(padding = 30, appear = "left") { heading("Wheat") }
        card(padding = 30, appear = "zoom") { heading("Walnut") }
        card(padding = 30, appear = "blur") { heading("Oat") }
    }
})
web.run()
```

`appear` показывает часть, когда до неё докрутили. Обновите страницу и медленно прокрутите вниз.

Чтобы карточки появлялись по очереди, скажите это сетке: `grid(columns = 220, appear = {"stagger": 0.1}) { … }`. Число это пауза между ними в секундах.

## 2. Ответить мыши

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    grid(columns = 220, gap = 18) {
        card(padding = 30, hover = "lift") { heading("lift") }
        card(padding = 30, hover = "grow") { heading("grow") }
        card(padding = 30, tilt = 8) { heading("tilt") }
        card(padding = 30, glow = "#f59e0b") { heading("glow") }
    }
    button("Magnet", "/", magnet = true)
})
web.run()
```

Проведите мышью над каждой. На телефоне мыши нет, и карточки просто стоят спокойно.

## 3. Живой фон

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    over(backdrop("silk", ["#f59e0b", "#c2410c"])) {
        column(padding = "28vh 6vw", gap = 16, color = "#ffffff") {
            title("Bread and Butter", size = fluid(44, 120), weight = 800, write = "words")
            text("We bake at five in the morning.", size = 22)
        }
    }
})
web.run()
```

`over(фон) { … }` кладёт части поверх фона. Фоны: `"silk"`, `"aurora"`, `"stars"`, `"particles"`, `"orb"`, `"grid"`. После имени цвета, до трёх.

`write = "words"` выводит заголовок по словам. `28vh` это 28 процентов высоты экрана.

## 4. Числа и строка

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    marquee(seconds = 20, size = 28, padding = "20px 0") {
        for word in ["Rye", "Wheat", "Walnut", "Oat"] { span(word) }
    }
    section("In numbers") {
        count_up(1200, after = " loaves", size = fluid(48, 96), weight = 800)
        text("last month")
    }
})
web.run()
```

`marquee` едет без остановки. `count_up` считает от нуля, когда его видно.

## Меньше значит лучше

Если движется всё, не видно ничего. Правило: одно большое движение в начале, `appear` у карточек и `hover` у того, что нажимают. Кто в настройках телефона попросил меньше движения, увидит спокойную страницу: об этом YumiScript заботится сам.

## Задание

Возьмите страницу из четвёртого дня. Добавьте живой фон в начало, появление карточек по очереди и `hover` карточкам.

**Проверьте себя:** откройте страницу в узком окне: текст на фоне читается. Если нет, сделайте цвета фона темнее или уменьшите силу: `backdrop("silk", ["#f59e0b"], 0.5)`.

Один из возможных ответов:

```yumiscript native
let goods = [["Rye", 4], ["Wheat", 3], ["Walnut", 5]]

web.get("/", fn() => page("Bread and Butter", theme = {"background": "#1c1210", "surface": "#2a1c18", "text": "#fff7ed", "accent": "#f59e0b", "on_accent": "#1c1210", "line": "#40302a"}) {
    over(backdrop("silk", ["#f59e0b", "#c2410c"], 0.6)) {
        column(padding = "28vh 6vw", gap = 18) {
            title("Bread and Butter", size = fluid(44, 120), weight = 800, write = "words")
            button("See the bread", "#bread", hover = "lift")
        }
    }
    section("Bread") {
        grid(columns = 220, gap = 16, appear = {"stagger": 0.12}) {
            for (name, price) in goods {
                card(padding = 26, radius = 18, hover = "lift") {
                    heading(name)
                    text(f"$price €", size = 28)
                }
            }
        }
    }
})
web.run()
```

## Если не получилось

| Что видите | Что сделать |
|---|---|
| ничего не движется | проверьте, не включено ли на компьютере «уменьшить движение» |
| `unknown kind` | слово из списка: `"up"`, `"left"`, `"zoom"`, `"blur"`, `"fade"` |
| текст не читается | темнее цвета фона или меньше сила, третье число в `backdrop` |

## По памяти

1. Как сделать, чтобы карточка появилась при прокрутке?
2. Как положить заголовок на живой фон?
3. Где движение лишнее?

<details><summary>Ответы</summary>

1. `card(appear = "up") { … }`.
2. `over(backdrop("silk", ["#f59e0b"])) { title("…") }`.
3. Там, где человек читает.

</details>

[День 6: форма и база](day6.md)

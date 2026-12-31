# День 2. Красиво

Вчера страница работала. Сегодня она станет такой, какую хочется показать.

## 1. Вид пишут в круглых скобках

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    title("Bread and Butter", size = 64, color = "#7c2d12")
    text("We bake at five in the morning.", size = 20)
})
web.run()
```

После текста идут запятая, слово и значение: `size = 64`. Слов много, но нужны чаще всего эти:

| Слово | Что меняет |
|---|---|
| `size`, `weight` | размер и толщина букв (`weight = 800` жирные) |
| `color`, `background` | цвет букв и цвет под ними |
| `padding` | воздух внутри |
| `gap` | расстояние между частями |
| `radius` | скругление углов |
| `width`, `max_width` | ширина |

Цвет пишут как `"#7c2d12"`. Где взять: наберите в поиске «color picker» и скопируйте число с решёткой.

**Попробуйте:** поменяйте `size` на 120, потом на 20. Найдите размер, который нравится.

## 2. Карточки и сетка

```yumiscript native
web.get("/", fn() => page("Bread and Butter") {
    title("Our bread", size = 56)
    grid(columns = 220, gap = 16) {
        card(padding = 24, radius = 18) {
            heading("Rye")
            text("Dark and sour. 4 €")
        }
        card(padding = 24, radius = 18) {
            heading("Wheat")
            text("Light, with a crust. 3 €")
        }
        card(padding = 24, radius = 18) {
            heading("Walnut")
            text("For cheese. 5 €")
        }
    }
})
web.run()
```

`card` это карточка. У неё свои фигурные скобки со своими частями. `grid` раскладывает карточки рядом: `columns = 220` значит «столбцы не уже 220 точек, сколько поместится».

**Попробуйте:** сделайте окно браузера узким. Карточки сами встанут друг под другом: так сайт выглядит на телефоне.

Рядом в одну строку ставит `row { … }`, друг под другом `column { … }`.

## 3. Цвета всего сайта

```yumiscript native
let warm = {"background": "#fff7ed", "surface": "#ffffff", "text": "#431407", "muted": "#9a6b4f", "accent": "#c2410c"}

web.get("/", fn() => page("Bread and Butter", theme = warm) {
    title("Bread and Butter", size = 64)
    text("We bake at five in the morning.")
    button("See the bread", "/bread")
})
web.run()
```

`theme` это цвета сразу для всего: `background` фон, `surface` карточки, `text` буквы, `muted` бледные буквы, `accent` кнопки. Поменяли одно число, и изменился весь сайт.

## 4. Размер, который подходит всем

`size = fluid(40, 96)`: на телефоне 40, на большом экране 96, между ними плавно. Для заголовков пишите так всегда.

## Задание

Соберите страницу: заголовок с `fluid`, текст, сетка из четырёх карточек со своим `theme`. Цвета выберите сами: один фон, один цвет букв, один яркий для кнопок.

**Проверьте себя:** откройте страницу в узком окне. Всё читается, ничего не вылезает за край.

Один из возможных ответов:

```yumiscript native
let sea = {"background": "#f0f9ff", "text": "#0c2d48", "accent": "#0369a1"}

web.get("/", fn() => page("Bread and Butter", theme = sea) {
    title("Bread and Butter", size = fluid(40, 96), weight = 800)
    text("Four kinds a day, and nothing is left at noon.", size = 20)
    grid(columns = 200, gap = 14) {
        card(padding = 22, radius = 20) { heading("Rye") }
        card(padding = 22, radius = 20) { heading("Wheat") }
        card(padding = 22, radius = 20) { heading("Walnut") }
        card(padding = 22, radius = 20) { heading("Oat") }
    }
})
web.run()
```

## Если не получилось

| Что видите | Что сделать |
|---|---|
| `unknown argument paddin` | опечатка в слове; YumiScript подскажет похожее |
| цвет не меняется | цвет пишут в кавычках и с решёткой: `"#c2410c"` |
| `in these braces stand parts` | вид пишут в круглых скобках, а не в фигурных |

## По памяти

1. Где пишут вид: в круглых или в фигурных скобках?
2. Чем поставить карточки рядом так, чтобы на телефоне они встали друг под другом?
3. Как поменять цвет всех кнопок сразу?

<details><summary>Ответы</summary>

1. В круглых: `card(padding = 24) { … }`.
2. `grid(columns = 220) { … }`.
3. `page("…", theme = {"accent": "#c2410c"})`.

</details>

[День 3: списки](day3.md)

# День 3. Список вместо повторения

Вчера вы три раза написали почти одно и то же. Сегодня это сделает программа.

## 1. Список

```yumiscript
let bread = ["Rye", "Wheat", "Walnut"]
print(bread[0])
print(len(bread))
for one in bread {
    print(one)
}
```

Список пишут в квадратных скобках через запятую. `bread[0]` это первый: счёт идёт с нуля. `len` говорит, сколько их.

`for one in bread { … }` значит: возьми по очереди каждый, назови его `one` и сделай то, что в скобках.

**Попробуйте:** добавьте в список ещё два хлеба. Менять остальное не нужно.

## 2. Список на странице

`for` работает и внутри страницы:

```yumiscript native
let bread = ["Rye", "Wheat", "Walnut"]

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    grid(columns = 200, gap = 16) {
        for one in bread {
            card(padding = 24, radius = 18) { heading(one) }
        }
    }
})
web.run()
```

Одна карточка в программе, три на странице.

## 3. Название и цена вместе

```yumiscript native
let bread = [
    ["Rye", 4, "Dark and sour"],
    ["Wheat", 3, "Light, with a crust"],
    ["Walnut", 5, "For cheese"],
]

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    grid(columns = 220, gap = 16) {
        for (name, price, words) in bread {
            card(padding = 24, radius = 18, gap = 6) {
                heading(name)
                text(words)
                text(f"$price €", size = 28, weight = 800)
            }
        }
    }
})
web.run()
```

Каждый хлеб это маленький список из трёх значений. `for (name, price, words) in bread` даёт им имена.

## 4. Если

```yumiscript
let price = 5
if price > 4 {
    print("the dear one")
} else {
    print("the cheap one")
}
```

`if` спрашивает. Верно: выполняется то, что в первых скобках. Неверно: то, что после `else`. Сравнивают так: `>` больше, `<` меньше, `==` равно, `!=` не равно.

На странице так показывают не всегда:

```yumiscript native
let bread = [["Rye", 4, 12], ["Wheat", 3, 0], ["Walnut", 5, 2]]

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    for (name, price, left) in bread {
        card(padding = 20, gap = 4) {
            heading(name)
            if left == 0 {
                text("Sold out", color = "#b91c1c")
            } else {
                text(f"$price €, $left left")
            }
        }
    }
})
web.run()
```

## Задание

Сделайте список из пяти своих товаров: название, цена и сколько осталось. Покажите их сеткой. Если осталось меньше трёх, добавьте текст `Hurry up!`.

**Проверьте себя:** поменяйте в списке количество, и надпись появится или исчезнет.

Один из возможных ответов:

```yumiscript native
let goods = [["Rye", 4, 12], ["Wheat", 3, 2], ["Walnut", 5, 1], ["Oat", 4, 9], ["Corn", 3, 7]]

web.get("/", fn() => page("Bread and Butter") {
    title("Today")
    grid(columns = 200, gap = 14) {
        for (name, price, left) in goods {
            card(padding = 20, radius = 16, gap = 4) {
                heading(name)
                text(f"$price €")
                if left < 3 { text("Hurry up!", color = "#c2410c", weight = 700) }
            }
        }
    }
})
web.run()
```

## Если не получилось

| Что видите | Что сделать |
|---|---|
| `3 names, but the value has 2 items` | в одной строке списка не хватает значения |
| вместо названия число | нужны скобки: `for (name, price) in bread` |
| `=` stores a value | сравнивают двумя знаками: `if left == 0` |

## По памяти

1. Как показать каждый товар из списка `goods`?
2. Что такое `goods[1]`?
3. Как показать текст, только если `left` равно нулю?

<details><summary>Ответы</summary>

1. `for one in goods { … }`.
2. Второй товар: счёт с нуля.
3. `if left == 0 { text("…") }`.

</details>

[День 4: свои части](day4.md)

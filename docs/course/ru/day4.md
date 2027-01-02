# День 4. Свои части

Большой сайт складывают из своих деталей. Сегодня вы научитесь их делать.

## 1. Функция

```yumiscript
fn hello(name) {
    print(f"Hello, $name!")
}
hello("Ann")
hello("Boris")

fn double(x) => x * 2
print(double(21))
```

`fn` делает новую команду. В скобках стоит то, что ей дают. Первая команда что-то делает, вторая считает: `=>` значит «ответ такой».

## 2. Своя часть страницы

```yumiscript native
fn bread_card(name, price) {
    return card(padding = 24, radius = 18, gap = 6) {
        heading(name)
        text(f"$price €", size = 28, weight = 800)
    }
}

web.get("/", fn() => page("Bread and Butter") {
    title("Our bread")
    row(gap = 16) {
        bread_card("Rye", 4)
        bread_card("Walnut", 5)
    }
})
web.run()
```

`return` отдаёт готовую часть туда, где её попросили. Хотите другой вид карточек, меняете в одном месте.

## 3. Часть, в которую можно положить другие

```yumiscript native
fn note(title_, children) {
    return card(padding = 24, radius = 18, background = "#fef3c7", gap = 8) {
        heading(title_)
        children
    }
}

web.get("/", fn() => page("Bread and Butter") {
    note("Closed on Monday") {
        text("We sleep.")
        link("When we are open", "/hours")
    }
})
web.run()
```

Всё, что при вызове стоит в фигурных скобках, приходит под именем `children`. Имя именно такое.

## 4. Разделы

Большая страница делится на разделы. `section` занимает всю ширину экрана, а части внутри держит посередине:

```yumiscript native
let warm = {"background": "#fff7ed", "text": "#431407", "accent": "#c2410c"}

web.get("/", fn() => page("Bread and Butter", theme = warm) {
    section(background = "#431407", color = "#fff7ed") {
        title("Bread and Butter", size = fluid(44, 110), weight = 800)
        text("We bake at five in the morning.", size = 22)
        button("See the bread", "#bread")
    }
    section("Bread") {
        text("Rye, wheat, walnut.")
    }
    section("Where we are", background = "#ffedd5") {
        text("Mill Street 4, beside the old bridge.")
    }
})
web.run()
```

`section("Bread")` сам делает заголовок и имя для ссылок: `"#bread"` прокручивает страницу к этому разделу.

## Задание

Сделайте страницу из трёх разделов: большой заголовок, товары своей частью `bread_card` из списка, адрес. В первом разделе кнопка ведёт ко второму.

**Проверьте себя:** кнопка прокручивает к товарам; карточки сделаны одной функцией.

Один из возможных ответов:

```yumiscript native
let goods = [["Rye", 4], ["Wheat", 3], ["Walnut", 5]]

fn bread_card(name, price) {
    return card(padding = 24, radius = 18) {
        heading(name)
        text(f"$price €", size = 28, weight = 800)
    }
}

web.get("/", fn() => page("Bread and Butter") {
    section(background = "#1c1917", color = "#ffffff") {
        title("Bread and Butter", size = fluid(44, 110))
        button("See the bread", "#bread")
    }
    section("Bread") {
        grid(columns = 220, gap = 16) {
            for (name, price) in goods { bread_card(name, price) }
        }
    }
    section("Where we are") { text("Mill Street 4") }
})
web.run()
```

## Если не получилось

| Что видите | Что сделать |
|---|---|
| `takes no parts in braces` | назовите последнее имя в скобках функции `children` |
| часть не видна | в функции забыто `return` |
| `needs a value in its brackets` | при вызове дали меньше значений, чем просит функция |

## По памяти

1. Каким словом делают свою часть и каким отдают готовое?
2. Как называется то, что пришло в фигурных скобках?
3. Чем раздел `section` отличается от `card`?

<details><summary>Ответы</summary>

1. `fn` и `return`.
2. `children`.
3. Раздел идёт от края до края экрана и даёт имя для ссылки, карточка стоит внутри.

</details>

[День 5: движение](day5.md)

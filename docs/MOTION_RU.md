# Движение на странице

Эффект берёт часть страницы и возвращает её же. Поэтому эффекты вкладываются друг в друга: `ui.hover(ui.appear(card), "lift")`. Одно и то же работает на странице сервера (`ui.html`), в программе в браузере, в окне и на Android. JavaScript и CSS писать не нужно.

Страница для начала: `yumiscript init mypage --template landing`. Большой пример: [examples/reference_apps/landing](../examples/reference_apps/landing/README.md).

## Эффекты

**Появление**

```yumiscript native
ui.appear(ui.card { text("Hello") }, "blur", delay = 0.2)
```

Виды: `up`, `down`, `left`, `right`, `zoom`, `blur`, `fade`, `flip`. `again = true`: каждый раз.

**Список по очереди**

```yumiscript native
ui.appear(ui.grid {
    text("one")
    text("two")
    text("three")
}, stagger = 0.1)
```

`stagger`: пауза между частями в секундах.

**Под мышью и пальцем**

```yumiscript native
ui.hover(ui.link("Buy", "/buy"), "shine")
```

Виды: `lift`, `grow`, `press`, `shine`.

**Наклон к мыши**

```yumiscript native
ui.tilt(ui.card { text("Card") }, 8)
```

Число в градусах.

**Свет под мышью**

```yumiscript native
ui.glow(ui.card { text("Card") }, "#7aa2ff")
```

**Своё движение**

```yumiscript native
ui.animate(ui.icon("M5 12l4 4L19 7"), [{"scale": 1}, {"scale": 1.2}], seconds = 2, repeat = true, back = true)
```

Шаг это стиль. `ease`: `smooth`, `linear`, `in`, `out`, `in_out`, `spring`, `steps`. `repeat = true`: без конца; `back`: туда и обратно.

**Шаги в своих местах**

```yumiscript native
ui.animate(ui.text("Jump"), {0: {"move": [0, 0]}, 40: {"move": [0, -30]}, 100: {"move": [0, 0]}}, ease = "spring")
```

Числа это проценты времени.

**Вместе с прокруткой**

```yumiscript native
ui.on_scroll(ui.heading("Read me"), [{"opacity": 0.1}, {"opacity": 1}, {"opacity": 0.1}])
```

Первый стиль у нижнего края экрана, последний у верхнего.

**Медленнее страницы**

```yumiscript native
ui.parallax(ui.picture("/files/hill.jpg", "A hill"), 0.3)
```

Отрицательное число: быстрее страницы.

**Сколько прочитано**

```yumiscript native
ui.reading_bar()
```

**Страница стоит на месте**

```yumiscript native
ui.pinned(screens = 3) {
    on_scroll(ui.title("Big"), [{"scale": 0.4}, {"scale": 1.5}])
}
```

Три экрана прокрутки. `on_scroll` внутри идёт всё это время.

**Сцены по очереди**

```yumiscript native
ui.scenes {
    title("Morning")
    title("Day")
    title("Night")
}
```

**Текст по частям**

```yumiscript native
ui.write(ui.title("Made with light"), "words")
```

`words`, `letters` или `typing`. Программа чтения с экрана получает текст целиком.

**Цвета в буквах**

```yumiscript native
ui.flow(ui.title("Aurora"), ["#7dffd0", "#7aa2ff", "#d58bff"])
```

**Растущее число**

```yumiscript native
ui.count_up(12500, after = "+")
```

`digits`: знаков после точки; `split`: что стоит между тысячами.

**Бегущая строка**

```yumiscript native
ui.marquee(seconds = 30) { ["Fast", "Quiet", "Light"].map(fn(word) => span(word)) }
```

Под мышью останавливается.

**Карусель**

```yumiscript native
ui.carousel(label = "Reviews", seconds = 5) {
    card { text("One") }
    card { text("Two") }
}
```

Без `seconds` листается только рукой.

**Живой фон**

```yumiscript native
ui.over(ui.backdrop("silk", ["#13d39a", "#4a62ff"])) { title("On light") }
```

Виды: `aurora`, `silk`, `orb`, `stars`, `particles`, `grid`, `grain`. `ui.over` ставит части поверх любого фона: картинки, видео, 3D-сцены.

**Стекло**

```yumiscript native
ui.glass(ui.card { text("Clear") })
```

`ui.glass(item, tint = "#0b0f17", cover = 0.95)`: тёмное стекло для полосы поверх текста.

**Картинка ближе**

```yumiscript native
ui.zoom(ui.picture("/files/hill.jpg", "A hill", aspect = "16 / 9", fit = "cover"))
```

`fit` обрезает картинку по рамке.

**Видео**

```yumiscript native
ui.video("/files/sea.mp4", "The sea")
```

Без звука идёт само; `sound = true` даёт кнопки. MP4 играет во всех браузерах. `web.static` отдаёт файлы до 16 МБ.

**Программа на странице**

```yumiscript native
ui.embed("/lamp", "A lamp in 3D", height = 400)
```

На сервере: `web.program(app, "/lamp", "lamp.yus", {"inside": true})`. Так 3D-сцена `std.draw` попадает на страницу.

**Картинка, которая открывается крупно**

```yumiscript native
ui.lightbox(ui.picture("/small.jpg", "The sea"), name = "sea", label = "The sea") {
    picture("/large.jpg", "The sea")
}
```

Стрелки и смахивание ведут к следующей, Escape закрывает. У каждого окна своё имя.

**До и после**

```yumiscript native
ui.compare(ui.picture("/before.jpg", "Before"), ui.picture("/after.jpg", "After"), "How much of the first is seen")
```

**Картинки разной высоты без дыр**

```yumiscript native
ui.masonry(width = 260, gap = 12) {
    picture("/a.jpg", "One")
    picture("/b.jpg", "Two")
}
```

**Слова поверх картинки, под мышью**

```yumiscript native
ui.column(position = "relative") {
    picture("/a.jpg", "One")
    reveal(ui.text("One"))
}
```

**Свой живой свет**

```yumiscript native
ui.over(ui.paint([["fog", "#ff8f6b", {"size": 1.4, "speed": 0.5}], ["rays", "#ffd9a0", {"amount": 0.6}]])) {
    title("Morning")
}
```

Слои: `fog`, `waves`, `rays`, `rings`, `lights`, `dots`. Видеокарта складывает их для каждой точки.

**Картинка, которая гнётся под мышью**

```yumiscript native
ui.bend(ui.picture("/sea.jpg", "The sea"), 1)
```

На телефоне она стоит как есть.

**Одна фигура перетекает в другую**

```yumiscript native
ui.morph(
    ["M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z", "M4 4h16v16H4z", "M12 3l9 18H3z"],
    6,
    "#ffb86b",
    width = 200,
    height = 200
)
```

**Меню для клавиатуры**

```yumiscript native
ui.commands([["New chat", "/chat"], ["Prices", "/prices", "what it costs"]], "Where to?")
```

Открывается по Ctrl+K или кнопкой `ui.popup_button("Search", "commands")`.

**Пока что-то загружается**

```yumiscript native
ui.skeleton(3)
```

**Звук полосками**

```yumiscript native
ui.wave([0.2, 0.7, 1, 0.5, 0.3], share = 0.4, color = "#7aa2ff")
```

## Стили

**Градиент**

```yumiscript native
ui.card(background = ui.gradient(["#7aa2ff", ["#ff7ad9", 80]], 135)) { }
```

**Буквы с градиентом**

```yumiscript native
ui.title("Dawn", fill = ui.gradient(["#4aa8ff", "#ffc9a3"], 90))
```

**Размер для любого экрана**

```yumiscript native
ui.title("Large", size = ui.fluid(40, 120))
```

**Телефон, планшет, компьютер**

```yumiscript native
ui.grid(columns = [2, 1], tablet = {"columns": [1]}, phone = {"gap": 8}, desktop = {"gap": 40}) {
    text("a")
}
```

**Мышь, палец, клавиатура**

```yumiscript native
ui.link("Go", "/", hover = {"color": "#7aa2ff"}, active = {"scale": 0.97}, focus = {"outline": "2px solid"})
```

**Сетка с именами**

```yumiscript native
ui.grid(areas = ["menu page"], columns = [1, 3]) {
    text("menu", area = "menu")
    text("page", area = "page")
}
```

**Растворение**

```yumiscript native
ui.picture("/files/hill.jpg", "A hill", mask = ui.fade_out("bottom"))
```

**Смешение с фоном**

```yumiscript native
ui.title("Light", blend = "screen")
```

**Свой шрифт**

```yumiscript native
ui.title("Mine", font = ui.font("Mine", "/files/mine.woff2"))
```

**Вид без движения**

```yumiscript native
ui.card(rotate = 4, still = {"rotate": 0}) { }
```

## Переход между страницами

`ui.html("Title", page, {"page_change": "fade"})` на сервере, `ui.page_change("fade")` в программе. Есть `fade`, `slide`, `zoom`. Браузер, который этого не умеет (нужен Chrome 126 или Safari 18.2, в программе Chrome 111 или Safari 18), сменит страницу сразу.

## Что происходит само

- Кто попросил систему о меньшем движении, видит страницу без него.
- Без JavaScript и на бумаге видно всё.
- Живые фоны рисуются, только пока они на экране, и на слабом телефоне берут меньше точек.
- Значения стилей проверяются до появления страницы: текст посетителя в стиль не пройдёт.
- Страница без эффектов не получает ни строки скрипта.
- На старом телефоне (Chrome до 104, Safari до 14.1) появление остаётся, но без сдвига.

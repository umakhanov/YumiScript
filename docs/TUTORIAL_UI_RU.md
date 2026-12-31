# Приложение с окном, кнопками и картинками

За полчаса вы напишете три программы: окно с кнопкой, список покупок, который помнит свои строки, и маленькую игру. Один и тот же файл работает в окне на компьютере, в браузере и на телефоне с Android. Вы пишете только на YumiScript: без HTML, CSS, JavaScript и Kotlin.

Всё на этой странице выполняет тест (`tests/docs/test_tutorial_ui.py`): он создаёт файлы, запускает программы и нажимает кнопки в настоящем браузере. Пакет для Android тест собирает, но на телефоне не запускает. Окно проверено на Linux; для Windows и macOS оно пробовалось только с заменителями, не на настоящих компьютерах.

## Что понадобится

- YumiScript с командами из [GETTING_STARTED.md](GETTING_STARTED.md) (по-английски): команда `yumiscript version` отвечает.
- Для окна на Linux: пакет `libwebkit2gtk-4.1-0` или браузер Chrome, Chromium либо Edge.
- Вы знаете переменные, `if`, `for` и `fn`. Если нет, начните с [TUTORIAL_RU.md](../TUTORIAL_RU.md).

```sh
mkdir -p ~/my-app
cd ~/my-app
```

## 1. Окно с кнопкой

Создайте файл `hello.yus`:

```yumiscript native file=hello.yus
var count = 0

fn view() {
    return ui.column([
        ui.title("Hello"),
        ui.text("Pressed: " + str(count)),
        ui.button("Press me", fn() { count += 1 })
    ], {"padding": 24})
}

ui.run("Hello", view)
```

```sh window
yumiscript run hello.yus
```

Откроется окно. Нажмите кнопку: число растёт. Закройте окно, и программа закончится.

Как это работает:

- `view()` описывает весь экран: столбец, в нём заголовок, текст и кнопка.
- После каждого нажатия YumiScript снова вызывает `view()` и меняет на экране только то, что стало другим. Вы меняете переменную, экран следует за ней.
- `fn() { count += 1 }` это функция без имени. Кнопка вызывает её при нажатии.
- `{"padding": 24}` это стиль: свободное место вокруг содержимого.

## 2. Список покупок, который всё помнит

Создайте `shopping.yus`:

```yumiscript native file=shopping.yus
var items = ui.kept("items", [])
var typed = ""

fn save(changed) {
    items = changed
    ui.keep("items", items)
}

fn add() {
    if typed == "" { return null }
    save(items + [{"name": typed, "bought": false}])
    typed = ""
}

fn turn(place, bought) {
    var changed = items
    changed[place]["bought"] = bought
    save(changed)
}

fn view() {
    var lines = []
    for i in range(len(items)) {
        lines.add(ui.toggle(items[i]["name"], items[i]["bought"], fn(on) { turn(i, on) }))
    }
    return ui.column([
        ui.title("Shopping"),
        ui.card([
            ui.field("What to buy", typed, fn(value) { typed = value }, add),
            ui.button("Add", add, enabled = typed != "")
        ]),
        ui.card(lines),
        ui.button("Clear the list", fn() { save([]) }, {"background": "#b42318"})
    ], {"max_width": 480, "margin": "0 auto", "padding": 24})
}

ui.run("Shopping", view, {"accent": "#0f7b6c", "background": "#f3f7f5"})
```

```sh window
yumiscript run shopping.yus
```

Наберите «Bread» и нажмите Enter или кнопку. Закройте программу и запустите её снова: список на месте.

- `ui.field` показывает то, что лежит в `typed`, и вызывает функцию с каждым новым текстом. Последний аргумент, `add`, вызывается по Enter.
- `ui.keep("items", items)` сохраняет значение, `ui.kept("items", [])` читает его при следующем запуске. `[]` будет ответом, если ничего не сохранено.
- `enabled = typed != ""` выключает кнопку, пока поле пустое.
- Словарь в конце `ui.run` задаёт цвета всей программы. `accent` это цвет кнопок.

## 3. Если что-то не так

Сделайте ошибку нарочно: `colour` вместо `color`.

```yumiscript native file=broken.yus
fn view() { return ui.title("Hi", {"colour": "red"}) }

ui.run("Broken", view)
```

```sh window
yumiscript run broken.yus
```

В окне будет текст ошибки с незнакомым именем `colour`, больше ничего не произойдёт. Исправьте слово и запустите снова.

## 4. Игра

Движущаяся картинка это `draw.canvas` с фигурами. Функцию `frame` YumiScript вызывает для каждого кадра, примерно 60 раз в секунду. Создайте `game.yus`:

```yumiscript native file=game.yus
let player = draw.rect(180, 270, 60, 16, "#38bdf8", 8)
let ball = draw.circle(200, 0, 10, "#fbbf24")
var score = 0
var over = false

fn again() {
    score = 0
    over = false
    ball.y = 0
}

fn frame(event) {
    if over { return null }
    if event.held("Left") and player.x > 0 { player.x -= 320 * event.dt }
    if event.held("Right") and player.x < 340 { player.x += 320 * event.dt }
    if event.down { player.x = event.x - 30 }
    ball.y += (160 + score * 15) * event.dt
    if draw.hit(player, ball) {
        score += 1
        draw.sound(660, 0.1)
        ball.y = 0
        ball.x = random.integer(20, 380)
    }
    if ball.y > 320 {
        over = true
        draw.sound(180, 0.4)
    }
}

fn view() {
    var parts = [ui.title("Catch the ball"), ui.text("Score: " + str(score)), draw.canvas(400, 300, [player, ball])]
    if over { parts.add(ui.button("Play again", again)) }
    return ui.column(parts, {"max_width": 440, "margin": "0 auto", "padding": 20})
}

ui.run("Catch the ball", view, {"background": "#0b1020", "text": "#e5e9f0"}, frame)
```

```sh window
yumiscript run game.yus
```

Двигайтесь стрелками или пальцем.

- `event.dt` это время с прошлого кадра в секундах. Скорость, умноженная на `event.dt`, одинакова на быстром и на медленном компьютере.
- `event.held("Left")` истинно, пока клавиша нажата; `event.down`, `event.x` и `event.y` относятся к мыши или пальцу.
- `draw.hit` говорит, касаются ли фигуры друг друга. `draw.sound(660, 0.1)` играет звук 660 герц 0,1 секунды.

## 5. Отдать другим

Страница для браузера это один файл. Отправьте его или положите на любой веб-сервер:

```sh
yumiscript build shopping.yus --web -o shopping.html
```

```text
shopping.html
```

Программа для этого компьютера:

```sh
yumiscript build shopping.yus --desktop -o shopping
```

```text
shopping
```

Если программа пользуется базой или https, рядом появится папка `helpers`: отдавайте её вместе с программой.

Пакет для телефона с Android:

```sh
yumiscript build shopping.yus --android -o shopping.apk --id=com.example.shopping --name=Shopping
```

```text
note: new signing key [ANY]android.key: keep it safe and secret, an update must be signed with the same key
shopping.apk
```

Скопируйте `shopping.apk` на телефон и откройте там. Телефон спросит, можно ли ставить приложение из этого источника. Сохраните файл `android.key`: без него нельзя выпустить обновление вашего приложения.

Браузеру и телефону нужен Chrome или Edge 95, Safari 15.2 (iOS 15.2), Firefox 100 или новее. На старом телефоне приложение само скажет, что обновить: «Android System WebView» и Chrome в Google Play.

## 6. Начать с готового

Пять заготовок можно сразу менять; у каждой правила лежат в отдельном файле, и для них есть тест:

| Команда | Что это |
|---|---|
| `yumiscript init ИМЯ --template ui` | список книг для браузера |
| `yumiscript init ИМЯ --template desktop` | заметки для компьютера |
| `yumiscript init ИМЯ --template mobile` | привычки для телефона |
| `yumiscript init ИМЯ --template game2d` | 2D-игра со сложностью и звуком |
| `yumiscript init ИМЯ --template game3d` | 3D-игра |

```sh
yumiscript init river --template game2d > /dev/null
cd river
yumiscript test
```

```text
...
1/1 passed
```

```sh window
yumiscript run
```

Перетаскивание, камера, карта, запись голоса и другое, для чего обычно берут JavaScript: [WITHOUT_JAVASCRIPT.md](WITHOUT_JAVASCRIPT.md).

Все функции перечислены в [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md), разделы `std.ui` и `std.draw`.

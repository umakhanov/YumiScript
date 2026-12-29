# Без JavaScript, CSS и HTML / Without JavaScript, CSS and HTML

Всё ниже пишут только на YumiScript. Каждая строка проверена в Chromium: `tests/apps/test_without_javascript.py`. Готовые программы: [site.yus](../examples/without_javascript/site.yus) (страница сервера) и [device.yus](../examples/without_javascript/device.yus) (программа). / Everything below is written in YumiScript only, and every line is used in Chromium by that test.

**С** страница сервера (`ui.html`), **П** программа (`ui.run`). / **С** a page of a server, **П** a program.

## Есть / It is there

| Что / What | Как / How | Где |
|---|---|---|
| Поиск по мере набора / search as you type | `ui.form(..., into = "out", live = true)`; `ui.field("Search", q, change)` | С П |
| Подсказки в поле / suggestions | `ui.field("City", rules = {"options": ["Moscow", "Minsk"]})` | С П |
| Дата, время, цвет / date, time, colour | `ui.date(...)`, `rules = {"kind": "time"}`, `"color"` | С П |
| Вкладки / tabs | `ui.tabs([["One", ui.text("...")], ["Two", ...]])` | С П |
| Вопросы и ответы / folds | `ui.fold("Why?", ui.text("Because"))` | С П |
| Окно поверх страницы / a window over the page | `ui.popup_button("Open", "more")`, `ui.popup("more", [...])`; в программе ещё `ui.dialog` | С П |
| Таблица с сортировкой / a table that sorts | `ui.sortable(ui.table(heads, rows))` | С П |
| Бесконечный список / an endless list | `ui.slot("m", [], "/more?n=30", how = "seen")`; `ui.when_seen(ui.text("..."), load)` | С П |
| Порядок перетаскиванием / order by dragging | `ui.movable(ui.list(xs), moved)`; в форме страницы `ui.movable(ui.list(items), send = true)` | С П |
| Перенести в другое место / drag and drop | `ui.drag(part, "value")`, `ui.drop(part, got)` | П |
| Файлы с рабочего стола, из буфера / dropped and pasted files | `ui.drop_files(part, opened)`, `ui.when_pasted(opened)` | П |
| Копировать / copy | `ui.copy_button("Copy", text)`, `ui.copy(text)` | С П |
| Обратный отсчёт / countdown | `ui.countdown(moment, "Over")` | С П |
| Сообщение, тёмная тема, график / toast, dark theme, chart | `ui.notice`, `ui.theme_button`, `ui.picture(chart.line(...))` | С П |
| Загрузка с просмотром и ходом / upload with preview and progress | `ui.file("Photo", "photo", "image/*")` в `ui.form`; `ui.upload("/up", file, done, progress)` | С П |
| Снимок камерой, запись голоса / photo, voice | `ui.camera("Photo", got)`, `ui.record("Record", got)`; в форме `name = "photo"` | С П |
| Рисунок и подпись файлом / drawing, signature | `ui.sketch(300, 120, got)` | С П |
| Обрезать, уменьшить / crop, make smaller | `ui.crop(bytes, got, ratio = 1)`, `ui.shrink(bytes, 1200, got)` | П |
| Картинка камеры для чтения кодов / camera for a reader | `ui.viewfinder(seen)` | П |
| Звук / a sound player | `ui.audio("/song.mp3", "Song")` | С П |
| Карта / a map | `ui.map(55.75, 37.62, marks = [[55.75, 37.62, "Shop"]])` | С П |
| Место, поделиться, печать / place, share, print | `ui.position(got)`, `ui.share(title, text, address)`, `ui.print_page()` | П |
| Клавиши, размер окна, вопрос перед уходом / keys, screen, unsaved | `ui.shortcut("Ctrl+K", action)`, `ui.screen()`, `ui.unsaved(true)` | П |
| Редактор, где сразу видно готовый вид / an editor that shows the result | `ui.editor("Text", value, change)`: жирный, курсив, заголовок, список, цитата, ссылка; значение: Markdown. `signs = true`: видны сами знаки / the value is Markdown; `signs = true` shows its signs | С П |
| Чужая страница, оплата, YouTube / a foreign frame | `ui.frame("https://...", "Payment")`, `ui.youtube("id", "Film")` | С П |
| Свой счётчик посещений / own counter | `web.count_visits(app, "visits.db")`, `web.visits(30)` | С |
| Чужой счётчик / a foreign counter | `ui.html(..., {"scripts": ["https://..."]})` | С |
| Уведомления, когда сайт закрыт / messages when the site is closed | `web.notices(app, db, "me@example.com")`, `ui.notices_button(...)`, `web.notice(user, "Ready")` | С |
| Скрипт чужой службы: чат, оплата / the script of another service | `ui.widget("https://...", start = [...])`, отдельно: `web.alone(...)` и `ui.frame("/pay", ...)` | С |
| Полоса о cookies / cookies | `ui.consent("We count visits", "Yes", "No")` | С П |
| Без сети и на экран телефона / offline, installed | `web.installable(app, "Shop")`, `{"app": "/app.webmanifest"}` | С |
| Живые обновления, данные в браузере, уведомления / live, kept, notify | `ui.slot(how = "socket")`, `ui.connect`, `ui.keep`, `ui.notify` | С П |

## Что важно знать / Good to know

- Страница несёт только те кусочки, которые использует. Без нового она почти не растёт. / A page carries only the pieces it uses.
- Камеру, микрофон, место и уведомления браузер спрашивает только после нажатия, и только на `https://` или на этом же компьютере. / Asked after a press only, and only over https or on this machine.
- Чужой сайт разрешён только на той странице, где он назван: `web.page` добавляет к правилам один его адрес. Для программы сайты называют в `web.program(app, "/", "client.yus", {"allow": ["https://tile.openstreetmap.org"]})`. / Another site is allowed only on the page that names it.
- Картинки карты по умолчанию берутся у **OpenStreetMap**. Это бесплатный сервер добровольцев, для обычных нагрузок, с [правилами](https://operations.osmfoundation.org/policies/tiles/). Большой сайт называет свой: `tiles = "https://.../{z}/{x}/{y}.png"`, `whose = "..."`. / The pictures of the map come from the volunteers of OpenStreetMap; a busy site names its own server.
- YouTube не узнаёт о посетителе, пока он не нажал. / YouTube hears nothing before the press.
- Свой счётчик не хранит ничего о человеке: кто пришёл дважды, посчитан дважды. / The own counter keeps nothing about a person.

- Анимации Lottie и Rive не проигрываются: это форматы чужих программ, каждому нужен свой большой скрипт. Вместо них `ui.animate`, `ui.morph` или короткое видео через `ui.video`. / Lottie and Rive are not played: they are formats of other programs and each needs a large script of its own. Use `ui.animate`, `ui.morph` or a short film with `ui.video`.

## Уведомления, когда сайт закрыт / Messages when the site is closed

```text
web.installable(app, "Tea shop")
web.notices(app, db, "me@example.com", who = fn(req) => user_of(req))     // один раз при запуске / once at the start
ui.notices_button("Tell me about my order", "No more notices")            // на странице / in a page
web.notice(user, "Your order is ready", "Come until 20:00", "/orders/7")  // когда нужно / whenever you want
web.notice_all("We are open again")                                      // всем, кто разрешил / everybody who agreed
```

- Браузер спрашивает разрешение только после нажатия. Регистрироваться нигде не нужно: ключи сайта делает YumiScript и хранит в вашей базе. Потеряете базу, и всем придётся соглашаться снова. / Asked after the press only; YumiScript makes the keys and keeps them in your database.
- На iPhone Apple разрешает это только сайту, который добавлен на экран «Домой»; кнопка сама говорит, как это сделать. Для этого нужен `web.installable`. / On an iPhone only a site on the home screen may do it; the button says how.
- Сообщение несёт Google, Apple, Mozilla или Microsoft, кому принадлежит браузер. Они видят, что сообщение было, но не могут его прочесть. / They carry the message and cannot read it.
- `web.notice` ждёт ответа служб. Когда людей много: `tasks.spawn(fn() => web.notice_all("News"))`. / For many people send it in a task.

## Скрипт чужой службы / The script of another service

Чат поддержки, форма оплаты, календарь. Такой скрипт может всё, что может страница, поэтому ему дают отдельную: там он не достаёт ни до ваших страниц, ни до cookie. / Such a script can do whatever a page can, so it gets a page of its own.

```text
web.get(app, "/pay", fn() => web.alone(ui.html("Pay", ui.widget("https://pay.example.com/v1.js",
    start = [["new Checkout", {"token": token}], [".render", "form"]], place = "form", sites = ["https://*.example.com"]))))
ui.frame("/pay", "Payment", height = 600)      // на странице, которую видит человек / in the page that people see
```

- `start` это то, что служба просит написать на JavaScript, по шагам: имя и значения. `new Checkout({token: "..."}).render("form")` записано выше. / What the service asks you to write in JavaScript, as names and values.
- Служба, которая должна помнить посетителя, в отдельной странице не заработает: у неё там нет памяти. Тогда поставьте `ui.widget(...)` прямо на страницу. `web.page` откроет её для названных адресов и ни для каких других, но скрипт увидит всё, что на ней есть. Делайте так только с теми, кому доверяете. / A service that must remember its visitor stands in the page itself; then it sees everything there, so only for those you trust.
- Что оплата прошла, говорит вашему серверу сама служба (webhook), а не страница. / That the money has come is said by the service to your server, not by the page.

## Где проверено / Where it was tried

Каждая строка таблицы выше запускается настоящим браузером: Chromium, Firefox и движок Safari (WebKit из Playwright, на Linux). Тест: `tests/apps/test_without_javascript.py`; другой движок: `python3 tests/apps/engines.py webkit test_without_javascript`. / Every row above runs in a real browser: Chromium, Firefox and the engine of Safari (Playwright's WebKit on Linux).

Не измерено / Not measured:

- уведомления при закрытом сайте: службы Google, Apple и Mozilla заменял имитатор, настоящий iPhone не проверялся; они и `ui.widget` проверены только в Chromium, скрипт службы тоже был имитатором / messages when the site is closed: an imitator stood for the services, no real iPhone; they and `ui.widget` were tried in Chromium only;
- сам Safari на Mac и на iPhone: движок тот же, но сборка другая / Safari itself on a Mac and an iPhone;
- запись голоса и настоящая камера в WebKit: в этой сборке их нет / recording and a real camera in WebKit;
- 3D и звук в Firefox: на проверочном сервере нет видеокарты и звука. Без WebGL страница пишет об этом на месте картинки / 3D and sound in Firefox; without WebGL the page says so in place of the picture;
- Firefox меняет страницы сервера сразу, без движения (`page_change`): он этого пока не умеет / Firefox opens the next page of a server at once, without the movement;
- прокрутка пальцем самого браузера вне Chromium / the browser's own scrolling by finger outside Chromium.

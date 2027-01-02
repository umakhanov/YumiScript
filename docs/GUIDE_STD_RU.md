# Стандартная библиотека: частые задачи

Каждый пример этой страницы собирается и запускается тестом документации, а строка «печатает» сверяется с настоящим выводом. Полный список имён: [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md).

## Файлы папки вместе с вложенными

`files.walk(папка, окончание = "")` возвращает отсортированный список путей. Ссылка на папку не раскрывается, потому что она может вести по кругу.

```yumiscript expect="2 trip/a.txt"
files.mkdir("trip/photos")
files.write_text("trip/a.txt", "one")
files.write_text("trip/photos/b.txt", "two")
let all = files.walk("trip", ".txt")
print(len(all), all[0])
```

## Удалить папку со всем, что в ней

`files.remove(имя)` удаляет файл, `files.remove_tree(папка)` папку вместе с содержимым. Вернуть удалённое нельзя.

```yumiscript expect="false"
files.mkdir("old/photos")
files.write_text("old/photos/a.txt", "one")
files.remove_tree("old")
print(files.exists("old"))
```

Ошибкой заканчивается просьба удалить весь диск, домашнюю папку, папку, в которой работает программа, и любую папку, где они лежат. Ссылка внутри папки удаляется, а файлы, на которые она указывает, остаются. Не удаляйте так папку, в которую во время удаления может писать чужая программа (например, чужую папку в `/tmp`): подменив папку ссылкой, она уведёт удаление в другое место.

## CSV с заголовком

`csv.records(текст)`: первая строка даёт имена, каждая следующая становится картой. Все значения текстовые. Строка с другим числом полей и повторённое имя считаются ошибкой.

```yumiscript expect="Чай 3"
for row in csv.records("name,price\nЧай,3\n") { print(row["name"], int(row["price"])) }
```

## Большой файл по строкам

```yumiscript expect="2"
files.write_text("журнал.txt", "вход\nошибка: нет связи\nвыход\nошибка: диск\n")
var errors = 0
for line in files.lines("журнал.txt") { if line.starts("ошибка") { errors += 1 } }
print(errors)
```

- В памяти лежит только кусок файла, поэтому размер не важен. `files.read_text` и `json.load` берут файлы до 256 МиБ; другой предел: `files.read_text(имя, limit = 1000000000)`, число в байтах.
- Строки те же, что у `files.read_text(имя).lines()`: без знака конца строки, `\r\n` тоже понимается.
- Файл стал короче, пока его читали: ошибка. Подменять файл другим во время чтения нельзя.

## Файл JSON

```yumiscript expect="[{дело: купить чай}]"
json.save("дела.json", [{"дело": "купить чай"}])
print(json.load("дела.json"))
```

- `json.save` сначала готовит весь текст, потом пишет новый файл и даёт ему имя старого. Если значение нельзя записать или программа остановится посреди записи, старый файл цел.
- Ошибки `json.load` называют файл: `std.json.load: дела.json: Expecting value: line 1 column 1 (char 0)`. Файла нет: `e.kind` равно `"file"`; в нём не JSON: `"data"`.

## JSON в несколько строк

Второй аргумент `json.encode` задаёт отступ, от 1 до 8 пробелов.

```yumiscript expect="4"
print(len(json.encode({"a": 1, "b": 2}, 2).split("\n")))
```

## Части текста по образцу

`regex.groups(образец, текст)` даёт для каждого совпадения карту именованных групп или список, если имён нет. Группа, которая не участвовала, равна `null`.

```yumiscript expect="12 2026"
let found = regex.groups("(?P<year>\\d{4})-(?P<month>\\d\\d)", "on 2026-12-23")[0]
print(found["month"], found["year"])
```

Есть ли образец в тексте, отвечает `regex.has`, весь ли текст ему подходит, `regex.whole`, все совпадения даёт `regex.all`.

```yumiscript expect="true false [12, 34]"
print(regex.has("\\d+", "заказ 12"), regex.whole("\\d+", "заказ 12"), regex.all("\\d+", "12 и 34"))
```

## Даты

День записывается как `"2026-12-23"`, момент как `"2026-12-23T14:05:09+08:00"`. `datetime.today()` и `datetime.now()` дают местное время.

```yumiscript expect="2026-03-02 60 Monday 02.03.2026"
let day = datetime.add("2026-02-28", 2)
print(day, datetime.days("2026-01-01", day), datetime.weekday(day), datetime.format(day, "DD.MM.YYYY"))
```

`datetime.weekday` даёт английское имя дня. `add(день, дни, месяцы, годы)` считает и месяцы; `date(год, месяц, день)` собирает день, `parts` разбирает, `local` переводит момент в местное время.

## Командная строка

`cli.options({имя: значение по умолчанию}, "СЛОВА")`: значение по умолчанию задаёт и тип. `--help` печатает справку, ошибка завершает программу с кодом 2.

```yumiscript expect="3 false null"
let o = cli.options({"top": 3, "loud": false}, "[FILE]")
print(o["top"], o["loud"], o["file"])
```

`"FILE"` — обязательное слово, `"[FILE]"` может отсутствовать, `"FILES..."` принимает одно или больше.

Когда продолжать нельзя, `system.exit("текст")` пишет текст в стандартную ошибку и заканчивает программу с кодом 1.

## Целое деление

`7 div 2` точно для целых любой величины и округляет вниз. `//` в YumiScript начинает комментарий.

```yumiscript expect="3 1 -4"
print(7 div 2, 7 % 2, -7 div 2)
```

## Углы, расстояния, степени

Углы считают в радианах; `math.radians(90)` переводит из градусов, `math.degrees` обратно. `math.atan2(y, x)` даёт угол на точку, `math.hypot(a, b)` расстояние до неё: так в игре поворачивают к цели.

```yumiscript expect="5.0 53.13 3.0 3.0 2.72"
print(math.hypot(3, 4), round(math.degrees(math.atan2(4, 3)), 2), math.log2(8), math.log10(1000), round(math.exp(1), 2))
```

Ещё есть `math.tan`, `math.asin`, `math.acos`, `math.atan`. Большое число удобно писать с чертой: `1_000_000`, очень большое или маленькое со степенью: `3e8`, `2.5e-3`.

## Биты целого числа

Права, флаги, цвета и двоичные форматы. Отрицательное число ведёт себя как в Python.

```yumiscript expect="8 14 6 -13 48 3"
print(math.bit_and(12, 10), math.bit_or(12, 10), math.bit_xor(12, 10), math.bit_not(12), math.shift_left(3, 4), math.shift_right(48, 4))
```

## Адреса ссылок

```yumiscript expect="https://site.test/a/c.html"
print(http.join("https://site.test/a/b.html", "c.html"))
```

**Слово человека внутри адреса** (имя, поиск, название) всегда пропускайте через `http.quote`. Иначе `?`, `#` или `/` в имени поведут ссылку в другое место. Обработчик получит слово таким, каким оно было.

```yumiscript expect="/guest/a%2Fb%3Fc/visits?for=%D0%90%D0%BD%D1%8F"
let guest = "a/b?c"
print("/guest/" + http.quote(guest) + "/visits?for=" + http.quote("Аня"))
```

`ui.link` и `ui.form` ведут на страницу своего сайта (`/page`), на `https://`, `http://`, `mailto:` и `tel:`. `web.redirect` ведёт только на свой сайт. `javascript:`, `data:`, `//host` и похожее это ошибка.

## HTML

Только в нативных программах, как и остальные разделы ниже; `yumiscript run` собирает такую программу сам. `html.parse(текст)` разбирает и страницу с ошибками. `find(селектор)` возвращает список, `first` — первый элемент или `null`. Селекторы: имя, `#id`, `.класс`, `[атрибут]`, `[атрибут=значение]`, пробел, `>`, запятая.

```yumiscript native expect="Книги /b"
let page = html.parse("<h1>Книги</h1><a href='/b'>B</a>")
print(page.first("h1").text(), page.find("a[href]")[0].attributes["href"])
```

`html.escape(текст)` делает текст безопасным для страницы.

Не путайте: `std.html` **читает** чужую страницу, а свою страницу **пишет** `ui.html(заголовок, части)` из `std.ui`.

## Тёмная тема сайта

`"dark": true` делает к вашим цветам ночные: фон, карточки, текст и кнопки. Посетитель видит их, если у него в системе включена тёмная тема. Без этого слова страница у всех такая, какой вы её сделали.

```yumiscript native expect="true"
let page = ui.html("Торты", [ui.title("Торты")], {"theme": {"accent": "#a8452a"}, "dark": true})
print("prefers-color-scheme:dark" in page)
```

Меняются только цвета темы. Цвет, записанный прямо в части (`{"color": "#222222"}`), и картинка останутся прежними, поэтому посмотрите на страницу и ночью или пишите цвета темы: `{"color": "var(--muted)"}`. Свои ночные цвета: `"dark": {"background": "#101010"}`.

## Диаграммы

`chart.bar`, `chart.line` и `chart.pie` принимают имена, числа и заголовок и возвращают текст SVG; цвета подобраны для светлой и тёмной темы. Для нескольких рядов вместо списка чисел дают карту `{имя ряда: числа}`. В окне ту же картинку показывает `ui.picture`.

```yumiscript native expect="true"
let picture = chart.bar(["Янв", "Фев"], [120, 90], "Продажи")
files.write_text("sales.svg", picture)
print(picture.starts("<svg "))
```

## Markdown

`ui.markdown(текст)` превращает текст со знаками Markdown в часть страницы или окна: `#` заголовок, `**жирно**`, `*курсив*`, списки, `[слова](адрес)`, картинки, таблицы, цитаты и код. Текст может прислать кто угодно: HTML и скрипты в нём остаются буквами, а ссылка ведёт только на сайт, почту или место этого же сайта.

```yumiscript check
let story = files.read_text("story.md")
let page = ui.html("История", ui.markdown(story))
let comment = ui.markdown("**Спасибо!** <script>", pictures = false)
```

`pictures = false` подходит для чужих сообщений: вместо картинки с другого сайта стоит ссылка на неё.

## QR-код

`qr.svg(текст)` рисует код для страницы, `qr.png(текст)` даёт байты файла, `qr.terminal(текст)` показывает код прямо в терминале, чтобы навести на него телефон. `qr.read` читает код из файла PNG или из пикселей: повёрнутый, снятый сбоку, с тенью. Кода нет: ответ `null`.

```yumiscript check
let address = "https://example.com/table/7"
let part = ui.picture(qr.svg(address), "адрес этого стола")
files.write_bytes("table.png", qr.png(address))
print(qr.read(files.read_bytes("table.png")))
```

`level = "H"` оставляет код читаемым, когда закрыта почти треть, например знаком посередине.

Камера в окне или на странице приложения: `ui.scanner` показывает её картинку и зовёт функцию, когда видит код.

```yumiscript check
var last = ""
fn view() { return [ui.scanner(fn(text) { last = text }), ui.text(last)] }
ui.run("Билеты", view)
```

## Сайт для поиска, мессенджеров и нескольких языков

Одна строка `web.about` даёт каждой странице описание, постоянный адрес и картинку для ссылки в мессенджере. `web.sitemap` отвечает на `/sitemap.xml` и `/robots.txt`. Своё описание и картинку страница называет в настройках `ui.html`: `{"description": "…", "picture": "/cake.png"}`.

```yumiscript check
let app = web.app()
web.about(app, "https://cakes.example", name = "Торты", description = "Торты на заказ", picture = "/cover.png")
web.sitemap(app, ["/", "/prices"], hide = ["/admin"])
let TEXTS = {
    "ru": {"hello": "Привет, {name}!", "cakes": {"one": "{n} торт", "few": "{n} торта", "many": "{n} тортов"}},
    "en": {"hello": "Hello, {name}!", "cakes": {"one": "{n} cake", "other": "{n} cakes"}}
}
web.get(app, "/", fn(req) {
    let say = web.texts(req, TEXTS)
    return page(say("hello", {"name": "Аня"}), language = web.language(req, ["ru", "en"])) {
        text(say("cakes", {"n": 3}))
    }
})
```

Язык берётся из браузера. Ссылка `?lang=en` меняет его, и сайт помнит выбор.

## Вход через Google, Apple и Telegram

`web.login_with` делает вход целиком: кнопка на странице это обычная ссылка на `/login/google`. Функция `done` получает человека, которого подтвердил сервис. После входа сессия новая.

```yumiscript check
let app = web.app()
web.about(app, "https://cakes.example")
fn enter(req, person) { web.session_set(req, "user", person["service"] + ":" + person["id"]) }
web.login_with(app, "google", id = secrets.env("GOOGLE_ID"), secret = secrets.env("GOOGLE_SECRET"), done = enter)
web.login_with(app, "telegram", id = secrets.env("TELEGRAM_ID"), secret = secrets.env("TELEGRAM_SECRET"), done = enter)
web.login_with(app, "apple", id = "com.cakes.site", secret = web.apple_secret("TEAM123456", "KEY1234567", secrets.env("APPLE_KEY")), done = enter)
web.get(app, "/", fn(req) => page("Вход") {
    link("Войти через Google", "/login/google?to=/orders")
    link("Войти через Telegram", "/login/telegram")
    link("Войти через Apple", "/login/apple")
})
```

В `person` есть `service`, `id`, `name`, `email`, `picture`, у Telegram ещё `username` и `phone`. Почта стоит там, только если сервис её подтвердил, иначе текст пустой. Запоминайте `service` и `id`: почта и имя могут смениться.

Где взять `id` и `secret`:

- **Google:** в настройках клиента OAuth. Там же впишите адрес возврата `https://cakes.example/login/google/back`.
- **Telegram:** @BotFather, ваш бот, раздел Login Widget. `id` это номер бота, `secret` показан рядом (это не токен бота). В Allowed URLs впишите `https://cakes.example` и `https://cakes.example/login/telegram/back`. Алгоритм подписи оставьте RS256, другие YumiScript не принимает.
- **Apple:** нужен платный аккаунт разработчика. Services ID это `id`; к нему впишите домен `cakes.example` и адрес возврата `https://cakes.example/login/apple/back`. Ключ с галочкой Sign in with Apple скачивается один раз (`AuthKey_….p8`), рядом показан его номер, номер команды стоит в профиле. `web.apple_secret(команда, номер_ключа, файл или текст ключа)` подписывает им секрет на пять минут при каждом входе. Имя Apple присылает только при самом первом входе человека, сохраните его сразу; имя это слова из браузера, а не проверенный факт.

`person["id"]` у Telegram это номер человека, тот же видит бот. Телефон приходит, если попросить его: `options = {"scope": "openid profile phone"}`; Telegram спросит человека. С `telegram:bot_access` в `scope` бот сможет написать первым.

Другой сервис с OpenID Connect: своё имя и `options = {"issuer": "https://id.example"}`.

Проверено на подражателях, которые врут десятками способов. С настоящими Google и Telegram вход не пробовали. Код написан по стандартам OAuth 2.0, PKCE и OpenID Connect. Адреса и поля Telegram сверены со страницей https://core.telegram.org/bots/telegram-login от 27 декабря 2026 года. `nonce` она называет только для своей библиотеки на JavaScript, а для входа через сервер нет, поэтому токен Telegram без него принимается: код входа и так привязан к браузеру через PKCE и `state`. Страницу Google не сверяли. Вход Apple написан по тем же стандартам и по тому, что известно авторам о его ответе (форма `form_post`, секрет ES256); страницы Apple не открывались, с настоящим Apple вход не пробовали.

## Архивы ZIP

`archive.zip(папка, файл)` и `archive.unzip(файл, папка)`; `archive.list(файл)` показывает содержимое. Пути наружу отклоняются, распакованный размер ограничен 256 МиБ.

```yumiscript native expect="hello"
files.mkdir("notes")
files.write_text("notes/a.txt", "hello")
archive.zip("notes", "notes.zip")
archive.unzip("notes.zip", "copy")
print(files.read_text("copy/a.txt"))
```

## Пароли и шифрование

`crypto.hash_password` хранит пароль как PBKDF2-HMAC-SHA-256 с 600000 раундов и новой солью, `crypto.check_password` проверяет. `crypto.seal(данные, пароль)` шифрует текст или байты, `crypto.open` возвращает их обратно.

```yumiscript native expect="true false secret"
let kept = crypto.hash_password("correct horse")
let sealed = crypto.seal("secret", "key words")
print(crypto.check_password("correct horse", kept), crypto.check_password("wrong", kept), crypto.open(sealed, "key words"))
```

- Шифр: ChaCha20-Poly1305 по RFC 8439. Проверен всеми векторами RFC и сравнением с двумя независимыми реализациями. Аудит только внутренний, внешнего не было.
- Неверный пароль и любое изменение данных дают одну и ту же ошибку.
- Рабочие копии ключа затираются. Не затираются: сам пароль в тексте программы, ключ в списке до сборки мусора, регистры и страницы памяти, выгруженные системой на диск.
- Каждый вызов считает 600000 раундов: на проверочном сервере, занятом другой работой, это заняло около двух секунд процессорного времени. Сервер `std.web` в это время продолжает отвечать другим, но занятое ядро замедляет ответы; ограничьте частоту входов через `web.rate_limit`.

## Веб: параметры обработчика

`web.get`, `web.post`, `web.put`, `web.patch`, `web.delete` берут параметры запроса из параметров функции. Имя из пути (`:id`) берётся из пути, остальные — из адреса (`get`, `delete`) или из тела JSON либо формы (`post`, `put`, `patch`). Параметр `req` — весь запрос.

```yumiscript native
web.get("/hello/:name", fn(name, times: int = 1) => {"text": "Hello, $name", "times": times})
web.post("/sum", fn(a: int, b: int = a) => a + b)
var books = {1: {"title": "Dune"}}
web.get("/books/:id", fn(id: int) => books[id])
web.delete("/books/:id", fn(id: int) { books.remove(id) })
web.run(8000)
```

- Книги с таким `id` нет: ответ 404. Так отвечает `books[id]`, когда ключ взят из пути; другой ненайденный ключ это ошибка программы, ответ 500 ([YEP-0022](yep/YEP-0022-the-address-names-nothing.md)).
- `web.found(значение, текст)` нужен там, где вместо ошибки приходит `null`, например из базы данных: отдаёт значение, а для `null` отвечает 404 с этим текстом.
- Карта и список становятся JSON, текст отправляется как `text/plain`, `null` как 204, страница — `web.page(ui.html("Привет", [ui.title("Привет")]))`.
- Неверный тип — ответ 422 (404 для части пути). Значение JSON не переводится: `"3"` не подходит для `int`.
- Изменить только то, что прислали: `req["valid"]["body"]` это словарь проверенных полей, которые есть в запросе, и только тех, что названы в параметрах. Сложите его со старым значением:

```yumiscript native
var toys = {1: {"title": "car", "price": 5}}
let store = web.app()
web.patch(store, "/toys/:id", fn(req, id: int, title: str = "", price: int = 0) {
    toys[id] += req["valid"]["body"]
    return toys[id]
})
```

- Полей много: опишите их классом. Параметр с классом это всё тело запроса, JSON или форма.

```yumiscript native
class NewBook(title: str, pages: int = 1, tags: list[str] = []) {}
let shop = web.app()
web.post(shop, "/books", fn(book: NewBook) => {"title": book.title, "pages": book.pages})
```

- Лишнее, пропущенное или неверное поле даёт 422. Программе, которая просит `Accept: application/json`, ответ называет поля и что с ними не так; остальные видят только `Invalid body`, а имена полей пишутся в терминал, где работает `yumiscript run`. Значение не попадает никуда: это может быть пароль.
- Прислать можно только то, что класс берёт в скобках. Поле из тела класса (`var admin = false`) посетитель поставить не может. Поэтому пишите для запроса отдельный класс, где есть только то, что посетителю разрешено.
- Обработчику нужен весь запрос: назовите параметр `req`. Запись `web.route(app, "GET", путь, f)` работает как раньше, `yumiscript fix` заменяет её на `web.get(app, путь, f)`.

## Ключи и пароли

`secrets.env(имя)` читает ключ из окружения и отдаёт объект, который не печатает своё значение. `secrets.reveal` достаёт текст там, где он нужен.

```yumiscript native expect="<Secret> ключ ***"
let key = secrets.secret("sk-live-12345")
print(key, secrets.redact("ключ " + secrets.reveal(key), [key]))
```

- `secrets.redact(текст, [key])` закрывает значение звёздочками, `secrets.guard(f, [key])` делает это с ошибками функции `f`.
- `api.bearer(key)`, `ai.client(..., key)` и `email.server(..., key)` берут такой ключ как есть.

## Старые программы

`yumiscript check` говорит, где программа пользуется старым именем. `yumiscript fix` показывает замены, `yumiscript fix --write` записывает их.

```text
$ yumiscript fix
app.yus:3: - print(string.upper(name))
app.yus:3: + print(name.upper())

1 place in 1 file; nothing is written yet: yumiscript fix --write
```

Меняется только то, что после замены значит то же самое. Остальное команда называет списком. Все замены: [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md).

## Письма

```text
let mail = email.server("smtp.example.com", "shop@example.com", system.getenv("MAIL_PASSWORD"))
email.send(mail, "ann@example.com", "Ваш заказ", "Спасибо, заказ принят.")
email.send(mail, ["Аня <ann@example.com>", "bob@example.com"], "Отчёт", "Файл внутри.", html = "<p>Файл внутри.</p>", files = ["report.pdf"])
```

- Адрес сервера, имя и пароль даёт почтовая служба. Многие требуют особый пароль для программ, обычный не подойдёт. Держите его в переменной окружения.
- Порт 465 (по умолчанию) или 587: `port = 587`. Соединение всегда зашифровано, сертификат сервера проверяется; без шифрования можно писать только серверу на этом же компьютере.
- Сервер отказался принять письмо хотя бы для одного адреса: письмо не уходит никому, ошибка называет адрес и ответ сервера.
- Ошибки нет: сервер принял письмо. Дошло ли оно, видно только в почтовом ящике: проверьте и папку «Спам».
- Повторять письмо надо самому: библиотека не повторяет, чтобы оно не пришло дважды.
- Переменная `email` в вашей функции закрывает модуль. Тогда напишите `import std.email as mail`.
- Нет: чтения почты, входа через OAuth2, адресов не латиницей.

## Тесты

`yumiscript test` запускает файлы `tests/test_*.yus` и в них каждую функцию `test_...`.

```text
import "../src/shop.yus" as shop

var cart = null
fn before_each() { cart = shop.empty() }
fn after_each() { shop.forget(cart) }

fn test_total() { testing.equal(shop.total(cart), 0) }
```

- Строки самого файла выполняются один раз, до всех тестов. `before_each` выполняется перед каждым тестом, `after_each` после каждого, даже если он не прошёл, `after_all` один раз в конце.
- Тест с базой берёт свой файл: `before_each` открывает его, `after_each` вызывает `database.close(db)` и только потом `files.remove`. Если удалить файл открытой базы, следующий запрос может ответить `disk I/O error`.
- Один тест: `yumiscript test test_total`. Один тест из одного файла: `yumiscript test ФАЙЛ.yus test_total`.

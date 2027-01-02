# Стандартная библиотека

Подключать модули не надо: `print(math.sqrt(81))` печатает 9.0. Другое имя для модуля: `import std.math as m`. Для текстов, списков и словарей модули не нужны, у них есть действия: [TEXT_LISTS_MAPS_RU.md](docs/TEXT_LISTS_MAPS_RU.md). По одной короткой программе на каждый вид работы: [examples/kinds](examples/kinds/README.md). Таблица называет главное, а не всё.

| Модуль | Экспорты |
|---|---|
| std.math | acos, asin, atan, atan2, bit_and, bit_not, bit_or, bit_xor, ceil, cos, degrees, e, exp, floor, gcd, hypot, is_finite, log, log10, log2, pi, radians, shift_left, shift_right, sin, sqrt, tan |
| std.string | chars, is_alnum, is_digit, is_identifier, is_letter, is_space |
| std.collections | set_intersection, set_union, unique |
| std.files | append_bytes, append_text, exists, lines, list, mkdir, read_text, remove, remove_tree, walk, write_text |
| std.path | join, name, normalize, parent, suffix |
| std.json | encode, load, parse, save |
| std.csv | encode, parse, records |
| std.xml | parse |
| std.time | monotonic, sleep, unix |
| std.datetime | add, date, days, format, local, now, parts, timestamp, today, utc, weekday |
| std.random | choice, integer, real, sample, shuffle |
| std.regex | all, escape, groups, has, replace, whole |
| std.http | join, quote, unquote |
| std.network | contains, ip |
| std.crypto | equal, hmac_sha256, sha256, token_hex |
| std.encoding | base64, text, unbase64, utf8 |
| std.compression | gunzip, gzip |
| std.database | atomic, backup, close, count, delete, execute, find, get, insert, migrate, open, query, transaction, update |
| std.system | architecture, getenv, platform |
| std.process | run |
| std.logging | write |
| std.testing | equal, require |
| std.tasks | cancel, done, drain, every, failed, gather, map, queue, shutdown, sleep, spawn, stats, stop, submit, timeout, wait |
| std.io | read_line, write, write_line |
| std.statistics | mean, median, stdev, variance |
| std.validation | identifier |
| std.cli | args, options, parse, program |
| std.config | load, parse |
| std.web | app, before, delete, get, html, json, patch, post, put, require_bearer, run, session_get, session_set, text |
| std.game | page, sprite, world |
| std.ai | chat, client, dot, image, stream, structured |

Все открытые имена с аргументами и значениями по умолчанию, по одному в строке: [docs/PUBLIC_NAMES.txt](docs/PUBLIC_NAMES.txt). Каждая 1.x сохраняет эти строки. Дальше то, что по имени не понять.

## Базы данных: std.database

`database.open("shop.db")` открывает файл SQLite, `database.open("postgresql://…")` базу PostgreSQL. Дальше всё одинаково, знак `?` на месте значения работает в обеих.

Новый файл базы читает только его владелец (права 0600, то же у `-wal` и `-shm`); у файла, который уже есть, права остаются прежними (кроме файла `web.keep_sessions`: он всегда только для владельца). Другому пользователю компьютера базу открывают так: `chgrp shop shop.db && chmod 660 shop.db`, и той же группе нужна запись в папку, где она лежит. / A new database is readable by its owner only (0600, also `-wal` and `-shm`), an existing file keeps its rights (the file of `web.keep_sessions` never does: it is always for its owner only). For another user of the computer: the two commands above, and the group needs to write into the folder.

- **Транзакции.** `database.atomic(db, fn(tx) { … })`: либо всё, либо ничего; вложенные тоже. `tx` годится только внутри этой функции и в том же зелёном потоке.
- **Таблицы без SQL.** `let people = database.model(db, "people", {"name": "text unique", "age": "int?", "state": "text in new|paid = new"}, index = ["age"])`. Таблица появляется сама, `id` в ней уже есть. Новая колонка, индекс или правило, которые вписали в программу, появляются в базе при следующем старте. Дальше `database.save(people, {…})`, `load`, `all`, `remove`.
  Виды: `text`, `int`, `float`, `bool`, `json`, `time`; `?` значит «может быть пусто». После вида: `unique`, `nocase` (большие и маленькие буквы равны), `-> users` (номер строки другой таблицы, с `delete` строка уходит вместе с ней), `in a|b|c`, `> 0`, `1..6`, в конце `= значение`. Свой ключ вместо `id`: `key = "code"`.
- **Что может стереть данные, пишут отдельной строкой** над `model`: `database.rename(db, "people.fullname", "name")`, `database.drop(db, "people.old")`, `database.change(db, "people.age", "int?", fn(old) => int(old))`. Строка может остаться навсегда: если делать нечего, она ничего не делает и отвечает `false`.
- **Шаг, который выполняется один раз:** `database.step(db, 1, "первые товары", fn(tx) { … })`. Всё или ничего, номер запоминается в базе.
- **Готовые файлы SQL** по-прежнему работают. `database.migrate(db, "migrations")` выполняет файлы `001_имя.sql` по порядку и помнит, что выполнено; `rollback` берёт `001_имя.down.sql`.
- **Без SQL.** `insert`, `get`, `find`, `count`, `update`, `delete`; `model`, `save`, `load` для записей одной таблицы.
- **Условия.** `database.find(db, "goods", {"kind": "tea", "price": database.more(100)})`. Значение значит «равно», `null` значит «пусто». Остальное: `more`, `less`, `at_least`, `at_most`, `is_not("")`, `is_not(null)`, `any_of([1, 2])`, `none_of([1, 2])`, `like("чай%")`, в PostgreSQL `ilike`. Список или словарь вместо значения это ошибка, поэтому то, что прислал посетитель, условием не станет. `null` он прислать может: ключ или код берите с типом (`fn(code: str)`).
- **Поиск, страницы, итоги.** `has("чай")` и `same("анна")` не смотрят на большие и маленькие буквы; `either([…])`: одно из условий; `search(слова, ["name", "about"])` для поля поиска. `database.page(db, "goods", 2, 10)` даёт `{"rows", "page", "pages", "total"}`, `database.totals(db, "orders", by = "state", of = "cents")` суммы, `database.add(db, "goods", {"stock": -1}, {"id": 5})` складывает в самой базе, `database.linked` ставит строки на место номеров.
- **Деньги.** Храните целыми копейками или текстом от `std.decimal`: столбец `REAL` превратит точное число в приблизительное.
- **Соединения PostgreSQL.** `database.open(url, pool = 8)`: не больше `pool` сразу (1..64). Если все заняты, вызов ждёт до 10 секунд и падает с ошибкой. Оборванное соединение заменяется само, но запрос, который шёл в этот момент, не повторяется: он мог выполниться.
- **Уведомления PostgreSQL.** `listen(db, каналы)`, `next_notification(слушатель, секунды)`, `notify(db, канал, текст)`. Внутри `atomic` уведомление уходит вместе с `COMMIT`. После обрыва слушателя открывают заново, пропущенное потеряно.
- **Много строк сразу.** `database.insert(db, "people", [{"name": "Ann"}, {"name": "Bob"}])`: список словарей с одинаковыми именами. Вставляются все или ни одна, ответ это число строк. Для SQLite это в шесть раз быстрее, чем по одной.
- **`COPY` в PostgreSQL.** `copy_from(db, "COPY t (a, b) FROM STDIN", текст)` и `copy_to(db, "COPY t TO STDOUT")`, только PostgreSQL; данные целиком в памяти, `copy_to` до 64 МиБ.

Подробно: [docs/stages/H2_REPORT.md](docs/stages/H2_REPORT.md).

## Точные числа: std.decimal

`decimal.parse("12.50")` берёт текст или целое число; дробное (`float`) это ошибка, потому что оно уже неточное. `+`, `-`, `*` и сравнения точные, вторым числом может быть целое. Делить и округлять надо с числом знаков: `decimal.div(a, b, 2)`, `decimal.round(x, 2)`. Способы округления: `half_even` (обычный), `half_up`, `half_down`, `up`, `down`, `ceiling`, `floor`. `decimal.format(x, 2, thousands = " ")` готовит текст для людей, `to_minor` и `from_minor` переводят в копейки и обратно.

## Сайты: std.web

Учебник: [docs/TUTORIAL_WEBAPP_RU.md](docs/TUTORIAL_WEBAPP_RU.md). Страницы собирают из частей `std.ui`: `web.page(ui.html("Заголовок", [ui.title("Привет")]))`.

- **Запуск.** `web.run(app, 8000)`. Переменная `YUMI_PORT` меняет порт. `yumiscript run --workers 4` запускает несколько процессов на одном порту ([WORKERS.md](WORKERS.md)), не на Windows.
- **Аргументы обработчика** это данные запроса: `web.get(app, "/books/:id", fn(id: int) => books[id])`. Лишний, пропущенный или неверный отвечает 422 (что именно не так, видно в терминале), ненайденный ключ из адреса 404. Класс как тип параметра разбирает тело запроса. Сам запрос: параметр `req`; `req["raw"]` это точный текст тела, он нужен для подписи вебхука.
- **Страница с формой.** `ui.form("/join", [ui.field("Имя", name = "guest", rules = {"required": true}), ui.submit("Записаться")])` отправляет поля на `/join`, а `web.post(app, "/join", fn(guest) { … })` получает их аргументами. `ui.area`, `ui.choice`, `ui.date`, `ui.toggle` тоже берут `name`, `ui.hidden(имя, значение)` не видно. `problem = "текст"` показывает ошибку под полем, `hidden = true` скрывает буквы пароля. В `rules` можно писать `required`, `min` и `max` (сколько букв), `kind` (`"email"`, `"number"`, `"tel"`, `"url"`, `"search"`), `low` и `high` (границы числа), `hint`, `note`, `complete`, `groups`, `quiet`, `id`; другое слово это ошибка. После изменения отвечайте `web.redirect("/")`.
- **Закрыть часть сайта.** `let mine = web.group(app, "/owner")`, `web.before(mine, fn(req) { … })`: если функция вернула ответ, до страницы дело не дойдёт.
- **Пределы.** `web.limits` (размер тела), `web.timeout` (30 секунд, потом ответ 504), `web.cpu_limit` (процессорное время, ответ 503), `web.rate_limit` (число запросов), `web.max_connections` (200, не больше 7680; нужен достаточный `ulimit -Hn`). Прерывание обработчика не ловится через `catch`, а `finally` выполняется.
- **HTTPS.** `web.https(app, "fullchain.pem", "privkey.pem")`, нужен OpenSSL 3.0 или новее. При запуске проверяются права на ключ, срок и пара «ключ и сертификат». TLS 1.0 и 1.1 выключены. Параметры: `host`, `max_connections` (256), `max_per_ip` (64), `handshake_timeout` (15), `idle_timeout` (120), `allow_loose_key`.
- **WebSocket.** `web.websocket(app, "/chat", fn(conn) { … }, options)`, `ws_receive`, `ws_send`, `ws_close`, комнаты через `web.hub()`, `ws_join` и `ws_broadcast`. Ключи `options`: `subprotocols`, `subprotocol_required`, `deflate` (сжатие, обычно выключено), `deflate_threshold`, `deflate_level`, `deflate_max_ratio`. Подробно: [docs/stages/H3_REPORT.md](docs/stages/H3_REPORT.md).
- **Поток ответов.** `web.stream` и `web.sse`; рассылка событий всем: `web.hub()` и `sse_publish`.
- **API с ключами.** `let api = web.api(app, "/api", keys = db, limit = 100)`, ключи: `web.new_key`, `web.keys`, `web.end_key`, чей ключ пришёл: `web.key(req)`. Несколько процессов из самой программы: `web.run(app, workers = 4)`. Байты по WebSocket: `ws_send_bytes`.
- **Вход с регистрацией и ролями** готов в `std.accounts`: `accounts.start(app, db)`, `accounts.only(mine)`, `accounts.who(req)`, `accounts.admin(app, "/admin", db, ["goods"])`. **Страница из готовых частей**: `std.site`. Примеры: [OVERVIEW_RU](docs/OVERVIEW_RU.md).
- **Вход.** `session_get`, `session_set`, `session_rotate` (вызывайте после входа), `login_guard` против перебора паролей.

## Боты: std.telegram

Учебник: [docs/TUTORIAL_BOT_RU.md](docs/TUTORIAL_BOT_RU.md). `telegram.serve({"start": start, "*": echo})` это целый бот, ключ берётся из `TELEGRAM_BOT_TOKEN`. Ответ: `telegram.reply(ctx, "текст")`, данные: `ctx["text"]`, `ctx["chat"]`, `ctx["user"]`.

- **Больше команд:** `telegram.bot`, `command`, `text`, `callback`, `message`, `run`; кнопки `inline` и `keyboard`.
- **Кнопки со значением и страницы:** `telegram.button("Купить", "buy", 5)` и `telegram.pressed(bot, "buy", fn(ctx, id) { … })`; список по страницам: `telegram.pages` и `telegram.show`.
- **Ещё:** `remind`, `broadcast`, `vote`, `on_inline`, `on_join`, `mute`, `ban`, `stream`, `set_commands`, `typing`; почему Telegram отказал: `telegram.why(problem)`. Кто открыл Mini App: `telegram.visitor(req)`.
- **Разметка:** `reply`, `send` и `edit` с `html = true`; слова человека пропускают через `html.escape`. Своё сообщение меняют `telegram.edit(ctx, "текст", message = что вернул reply)`, окно вместо подсказки: `telegram.answer(ctx, "текст", alert = true)`.
- **Разговор по шагам:** `goto(ctx, "имя шага")`, `step_handler`, `form`, `finish`.
- **Повторы.** Сообщение может прийти дважды, если программа упала на середине. То, что нельзя сделать дважды, закрывают `telegram.once(ctx, "ключ")`.
- **Mini App:** `verify_init_data` проверяет, кто открыл страницу; `session_token`, `check_session` и `revoke_session` держат вход.
- Без настоящего Telegram: `yumiscript telegram-sim`.

## Старые имена

Они работают во всех версиях 1.x, но у каждого есть одна замена. `yumiscript check` её называет, `yumiscript fix` показывает, что изменится, `yumiscript fix --write` записывает.

| Было | Стало |
|---|---|
| `string.upper(s)`, `lower`, `trim`, `split`, `replace`, `join`, `starts_with`, `ends_with`, `slice` | `s.upper()`, `s.lower()`, `s.trim()`, `s.split(",")`, `s.replace(a, b)`, `xs.join(", ")`, `s.starts(a)`, `s.ends(a)`, `s[a:b]` |
| `collections.contains(xs, v)`, `items`, `get`, `sorted`, `reversed` | `v in xs`, `m.items()`, `m.get(k, other)`, `xs.sort()`, `xs.reverse()` |
| `regex.matches`, `regex.find`, `validation.matches` | `regex.whole`, `regex.all`; есть ли внутри: `regex.has` |
| `validation.in_range(x, a, b)` | `a <= x <= b` |
| `threading.map(f, xs)`, `async.gather` | `tasks.map(xs, f)`, `tasks.gather` |
| `tasks.map(f, xs)`, `parallel.map(f, xs)` | `tasks.map(xs, f)`, `parallel.map(xs, f)` |
| `telegram.revoke_session(secret, store, token)` | `telegram.revoke_session(secret, token, store)` |
| `files.list_dir`, `files.mkdir_p` | `files.list`, `files.mkdir` |
| `web.route(app, "GET", path, f)` | `web.get(app, path, f)`; `route` остаётся для `HEAD`, `OPTIONS` и описаний OpenAPI |
| `sqlite.query(file, sql)` и другие | `let db = database.open(file)`, `database.query(db, sql)` |
| `http.request`, `http.json` | `std.api` |
| `ui.element`, `ui.page`, `ui.render` | `ui.html` с частями `std.ui` |
| `errors.fail`, `errors.make` | `throw` |
| `xs = append(xs, x)` | `xs.add(x)`; новый список: `xs + [x]` |
| `decimal.add(a, b)`, `compare` и другие | `a + b`, `a < b` |

`std.config` читает чужие файлы INI. Настройки своей программы проще держать в JSON: `json.load`, `json.save`.

У множеств пока нет действий: объединить их можно через `collections.set_union`. `add`, `remove` и другие появятся после 1.0.

## Окна, страницы и игры: std.ui, std.draw

Описание и примеры: `docs/yep/YEP-0001-ui.md`; что обычно делают на JavaScript: [WITHOUT_JAVASCRIPT](docs/WITHOUT_JAVASCRIPT.md). Python-эталон и виртуальные машины этих имён не знают; `yumiscript run` собирает такую программу сам.

- native **std.ui**: run, text, title, link, button, field, area, choice, date, slider, toggle, picture, open_file, list, tap, progress, column, row, grid, card, dialog, keyed, part, every, after, stop, task, request, go, back, place, keep, kept, notice, notify, copy, save_file, today, theme, html, page_style, page_script, page_icon, alert, heading, words, span, unseen, skip, link_to, region, menu, item, icon, form, submit, hidden, trap, table, slot, piece, wants_piece, mark, appear, theme_button, said, follow, main_button, back_button, haptic, telegram, account, connect, window_title, page_address, show_address, focus, clock, tabs, fold, popup, popup_button, sortable, movable, drag, drop, drop_files, when_pasted, when_seen, copy_button, countdown, consent, file, upload, camera, record, sketch, crop, shrink, viewfinder, audio, frame, youtube, widget, notices_button, map, editor, share, position, print_page, shortcut, unsaved, scroll_to, screen
- native **std.ui**, движение ([docs/MOTION_RU.md](docs/MOTION_RU.md)): appear, hover, tilt, glow, animate, on_scroll, parallax, reading_bar, pinned, scenes, write, flow, count_up, marquee, carousel, over, backdrop, glass, zoom, video, embed, page_change; значения для стилей: gradient, fade_out, fluid, font.
- native **std.ui**, данные и 3D: chart, model, shared, sideways, trace, magnet.
- native **std.draw**, игры: level, mover, burst, effect, music, pad, behind, path, model, cylinder, cone, ring.
- native **std.draw**: canvas, rect, circle, line, label, sprite, scene, box, cube, ball, texture, image, hit, distance, sound, play

## Чужие службы: std.api, std.grpc, std.ai

Только нативные программы: в эталоне на Python модулей `std.api` и `std.grpc` нет, а `std.ai` имеет только функции из таблицы выше.

- native **std.api**: client, get, post, put, patch, delete, request, must, typed, check, bearer, basic, header, oauth2, paginate_page, paginate_cursor, paginate_link, graphql, subscribe, stream, websocket, upload, send_form, send_file, download, open
- native **std.grpc**: client, call, open, close, failure, server, handle, handle_all, before, start, stop, run, fail, method

- **std.api**: один клиент для REST, страниц, файлов, событий сервера, WebSocket и GraphQL. Руководство: [docs/GUIDE_API_RU.md](docs/GUIDE_API_RU.md). Точный список функций и пределов: начало файла `selfhost/std/api.yus`.
- **std.grpc**: клиент и сервер gRPC, четыре вида вызовов. Код для службы пишет `yumiscript api generate служба.proto -o служба.yus`. Руководство там же, устройство: [docs/stages/U_GRPC_DESIGN.md](docs/stages/U_GRPC_DESIGN.md).
- **std.ai**: OpenAI, Anthropic, Gemini, Ollama, llama.cpp и совместимые с OpenAI службы через один интерфейс. Руководство: [docs/GUIDE_AI_RU.md](docs/GUIDE_AI_RU.md). Проверено на локальных имитаторах, не на настоящих службах.

## Частые задачи

Руководство с проверенными примерами: [docs/GUIDE_STD_RU.md](docs/GUIDE_STD_RU.md).

Есть и в эталоне: `files.walk`, `files.lines`, `files.remove_tree`, `math.bit_and` и другие биты, `math.atan2` и другие функции чисел, `csv.records`, `json.encode(value, 2)`, `json.load`, `json.save`, `regex.groups`, `http.join`, `cli.options`, дни и моменты в `std.datetime`, тоже по часам другого места (`datetime.now("Asia/Tokyo")`, `datetime.moment("2027-01-05 09:00", "Europe/Moscow")`), дела по часам `tasks.at("09:00", f, "Europe/Moscow")`. Остальное есть только в нативных программах:

- native **std.accounts**: start, only, who, admin, set_role, set_password
- native **std.site**: page, body, look, hero, strip, reasons, story, steps, numbers, gallery, prices, voices, questions, call, footer, free
- native **std.html**: parse, escape
- native **std.chart**: bar, line, pie
- native **std.qr**: cells, png, read, svg, terminal
- native **std.video**: info, convert, cut, join, from_pictures, resize, sound, mute, caption, poster, frames, limits
- native **std.image**: open, info, blank, font, beside
- native **std.email**: send, server
- native **std.archive**: zip, unzip, list
- native **std.crypto**: hash_password, check_password, seal, open, chacha20_poly1305_seal, chacha20_poly1305_open, pbkdf2_hmac_sha256, random_bytes
- native **std.clib**: open, buffer, read, write, copy
- native **std.secrets**: secret, env, from_file, reveal, redact, contains, assert_clean, guard, is_secret
- native **std.parallel**: map, cores
- native **std.web**: get, post, put, patch, delete, page, piece, asset, data, program, found, installable, count_visits, visits, notices, notice, notice_all, alone, login_with, apple_secret

`std.html` читает чужую страницу (`html.parse`), `ui.html` из `std.ui` пишет свою; отвечает ею сервер через `web.page`.

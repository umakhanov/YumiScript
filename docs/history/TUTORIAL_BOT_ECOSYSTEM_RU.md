# Учебник: от «Привет, мир» до сервиса поддержки в Telegram

> Старая страница: она учит модулям `ecosystem/`, которых нет в архиве и которые не входят в обещание 1.0. Бота пишут по странице [TUTORIAL_BOT_RU](../TUTORIAL_BOT_RU.md).

Этот учебник ведёт по шагам от одной строки до структуры настоящего сервиса `examples/apps/support_bot`: эхо-бот, база SQLite, webhook, проверка Mini App, запуск одним статическим файлом (ELF) на сервере. Код написан простыми словами и сразу рабочий: каждый блок кода проверяется тестами (`tests/docs` для блоков, `tests/apps/test_tutorial.py` для программ с библиотеками). Если вы поменяете код в учебнике и сломаете его, тесты упадут.

Что будет НЕ проверено, и вы должны это знать: настоящий Telegram, настоящий токен, сеть и деньги тесты не трогают. Всё работает на `127.0.0.1` и с поддельным Bot API. Первый запуск с настоящим токеном делайте сами и осторожно.

Что нужно: компьютер или сервер с Linux (для готового ELF), папка проекта YumiScript (в ней лежит папка `ecosystem`), программа `yumiscript` (для запуска примеров) и компилятор `bootstrap/yumic-seed` (для сборки ELF).

## Шаг 1. Первая программа

```yumiscript expect="Привет, мир"
print("Привет, мир")
```

Запуск: `yumiscript run hello.yus`. Слово `print` печатает строку.

## Шаг 2. Данные: значения, словари, JSON

Telegram присылает каждое сообщение как JSON. В YumiScript JSON превращается в словари (`{"ключ": значение}`) и списки (`[1, 2, 3]`). Разберём настоящий по форме «апдейт»:

```yumiscript expect="чат 42 написал: привет"
let text = "{\"update_id\": 7, \"message\": {\"chat\": {\"id\": 42}, \"text\": \"привет\"}}"
let update = json.parse(text)
let message = update["message"]
print("чат " + str(message["chat"]["id"]) + " написал: " + message["text"])
```

`let` создаёт значение, которое нельзя менять, `var` создаёт значение, которое можно менять. `str(...)` превращает число в текст.

## Шаг 3. Бот это функция

Вся «умность» простого бота это функция: получила сообщение, вернула ответ. Её можно проверять без сети и без Telegram, прямо здесь:

```yumiscript expect="Привет! Напиши что угодно, я повторю. | pong | привет | (пусто)"
fn answer(message) {
    if "text" not in message { return "Я понимаю только текст." }
    let t = message["text"]
    if t == "/start" or t.starts("/start ") { return "Привет! Напиши что угодно, я повторю." }
    if t == "/ping" { return "pong" }
    if t == "" { return "(пусто)" }
    return t
}

let replies = [
    answer({"text": "/start"}),
    answer({"text": "/ping"}),
    answer({"text": "привет"}),
    answer({"text": ""})
]
print(replies.join(" | "))
```

Правило: сначала пишите и проверяйте такие функции, потом подключайте сеть. Сеть ломается чаще, чем логика.

## Шаг 4. Эхо-бот: сервер для webhook

Telegram умеет сам присылать каждое сообщение на ваш адрес (это webhook) и принимать ответ прямо в ответе на запрос: достаточно вернуть JSON `{"method": "sendMessage", "chat_id": ..., "text": ...}`. Тогда боту не нужно звонить в Telegram самому.

Сервер в YumiScript это цикл: ждём событие, отвечаем. Один поток обслуживает много соединений (`ecosystem/http`).

```yumiscript file=echo_bot.yus fragment
import "ecosystem/http/http.yus" as http

let args = cli.args()
var port = 8080
if len(args) >= 1 { port = int(args[0]) }
var secret = ""
if len(args) >= 2 { secret = args[1] }

fn answer(message) {
    if "text" not in message { return "Я понимаю только текст." }
    let t = message["text"]
    if t == "/start" or t.starts("/start ") { return "Привет! Напиши что угодно, я повторю." }
    if t == "/ping" { return "pong" }
    if t == "" { return "(пусто)" }
    return t
}

fn secret_ok(req) {
    if secret == "" { return true }
    if "x-telegram-bot-api-secret-token" not in req["headers"] { return false }
    return crypto.equal(req["headers"]["x-telegram-bot-api-secret-token"], secret)
}

fn route(req) {
    if req["path"] == "/health" { return http.json_response(200, {"ok": true}) }
    if req["path"] != "/webhook" { return http.text(404, "не найдено\n") }
    if req["method"] != "POST" { return http.text(405, "только POST\n") }
    if not secret_ok(req) { return http.json_response(401, {"ok": false, "error": "неверный секрет"}) }
    var update = null
    try {
        update = json.parse(req["body"])
        let check: map[any, any] = update
    } catch e {
        return http.json_response(400, {"ok": false, "error": "это не апдейт"})
    }
    if "message" not in update { return http.json_response(200, {}) }
    let message = update["message"]
    return http.json_response(200, {"method": "sendMessage", "chat_id": message["chat"]["id"], "text": answer(message)})
}

let srv = http.server_new("127.0.0.1", port, http.default_limits())
print("PORT " + str(srv["port"]))
while true {
    let ev = http.next_event(srv, 1000)
    if ev["type"] == "request" {
        var resp = null
        try {
            resp = route(ev["req"])
        } catch e {
            resp = http.text(500, "ошибка сервера\n")
        }
        http.reply(ev, resp)
    }
}
```

Что здесь важно:

- `http.next_event` ждёт событие не дольше секунды и возвращает его; `http.reply` отправляет ответ. Пока вы в обработчике, цикл стоит: не делайте в нём долгих вычислений и не вызывайте блокирующие функции.
- Секретный токен (`X-Telegram-Bot-Api-Secret-Token`) сравнивается функцией `crypto.equal`: она сравнивает всё целиком, не останавливаясь на первом отличии (так нельзя подобрать секрет по времени ответа).
- Всё неожиданное (не JSON, не тот метод, нет секрета) получает аккуратный ответ с кодом, а не падение.

Запуск и проверка (в другом окне терминала):

```sh
bootstrap/yumic-seed build echo_bot.yus -o echo_bot --profile=v3
./echo_bot 8080 мой-секрет &
curl -s -X POST localhost:8080/webhook -H 'X-Telegram-Bot-Api-Secret-Token: мой-секрет' \
     -d '{"update_id": 1, "message": {"chat": {"id": 42}, "text": "привет"}}'
```

Должен прийти JSON с `"text": "привет"`. Чтобы Telegram слал сообщения на ваш адрес, нужен HTTPS (его даёт обратный прокси, см. шаг 9) и вызов `setWebhook` с вашим адресом и секретом. Этот вызов в учебнике не автоматизирован и в тестах не проверялся.

## Шаг 5. Память: SQLite

Чтобы бот помнил, нужна база. SQLite в YumiScript работает через процесс-помощник `yhp-sqlite`, который запускает сама библиотека, а главный цикл не блокируется: вы отправляете запрос и позже получаете ответ событием. Помощник собирается один раз (`experiments/syslib/helpers/build.sh`, нужны gcc и go), его папку укажите в `YUMI_HELPER_DIR`.

Идея: пришёл апдейт, отправили запрос в базу, «припарковали» ожидающий ответ (`parked`), когда база ответила, достаём припаркованный ответ и отправляем его.

```yumiscript file=counter_bot.yus fragment
import "ecosystem/http/http.yus" as http
import "ecosystem/sqlite/sqlite_async.yus" as adb

let args = cli.args()
var port = 8080
if len(args) >= 1 { port = int(args[0]) }
var db_file = "counter.db"
if len(args) >= 2 { db_file = args[1] }

let srv = http.server_new("127.0.0.1", port, http.default_limits())
let db = adb.open(srv, db_file, {"timeout_ms": 15000})
var parked = {}
var next_key = 0
var ready = false

fn park(ex) {
    next_key += 1
    let key = "k" + str(next_key)
    parked[key] = ex
    return key
}

fn take(key) {
    return parked.remove(key)
}

fn reply_text(chat, text) {
    return http.json_response(200, {"method": "sendMessage", "chat_id": chat, "text": text})
}

// шаг 1: считаем сообщение в базе; ответ будет позже
fn webhook(ex) {
    var update = null
    try {
        update = json.parse(ex["req"]["body"])
        let check: map[any, any] = update
    } catch e {
        return http.json_response(400, {"ok": false})
    }
    if "message" not in update { return http.json_response(200, {}) }
    let chat = update["message"]["chat"]["id"]
    adb.exec(srv, db, "insert into chats (id, n) values (?, 1) on conflict (id) do update set n = n + 1", [chat], {"step": "count", "chat": chat, "key": park(ex)})
    return null
}

// шаг 2: достаём число и отвечаем
fn on_db(ev) {
    let tag = ev["tag"]
    let r = adb.decode(ev)
    if "step" not in tag { return null }
    if not r["ok"] {
        http.reply(take(tag["key"]), http.json_response(500, {"ok": false, "error": "база недоступна"}))
        return null
    }
    if tag["step"] == "count" {
        adb.query(srv, db, "select n from chats where id = ?", [tag["chat"]], {"step": "read", "chat": tag["chat"], "key": tag["key"]})
    } else if tag["step"] == "read" {
        let n = r["rows"][0][0]
        http.reply(take(tag["key"]), reply_text(tag["chat"], "Это ваше сообщение номер " + str(n)))
    }
    return null
}

adb.script(srv, db, "create table if not exists chats (id integer primary key, n integer not null)", {"step": "init"})
while true {
    let ev = http.next_event(srv, 1000)
    if ev["type"] == "request" {
        if ev["req"]["path"] == "/webhook" and ev["req"]["method"] == "POST" {
            let resp = webhook(ev)
            if resp != null { http.reply(ev, resp) }
        } else if ev["req"]["path"] == "/health" {
            http.reply(ev, http.json_response(200, {"ok": true}))
        } else {
            http.reply(ev, http.text(404, "не найдено\n"))
        }
    } else if ev["type"] == "pipe_reply" {
        // ответ на «открыть базу» приходит с меткой "open" (текст), остальные с вашими словарями-метками
        if ev["tag"] == "open" {
            // база открыта, ждём создания таблицы
        } else if not ready and ev["tag"]["step"] == "init" {
            ready = true
            print("PORT " + str(srv["port"]))
        } else {
            on_db(ev)
        }
    } else if ev["type"] == "pipe_closed" {
        print("база закрылась: " + str(ev["error"]))
        break
    }
}
```

Запомните шаблон «запрос, парковка, ответ»: на нём построен весь `support_bot`. Параметры в запросах (`?`) подставляет библиотека, поэтому SQL-инъекции через текст сообщения не получится: никогда не склеивайте SQL из пользовательского текста.

## Шаг 6. Проверка Mini App

Mini App это страница внутри Telegram. Она присылает вам строку `initData`, подписанную токеном бота. Сервер обязан проверить подпись: иначе любой может притвориться любым пользователем. Библиотека делает это по документированному способу (HMAC-SHA256 с ключом из токена), проверяет, что данные свежие, и отдаёт пользователя:

```yumiscript file=miniapp_check.yus fragment
import "ecosystem/telegram/webapp.yus" as webapp

// аргументы: initData токен текущее_время_unix
let args = cli.args()
let r = webapp.validate(args[0], args[1], int(args[2]), 86400)
if r["ok"] {
    print("ok " + str(r["user"]["id"]))
} else {
    print("отказ: " + r["error"])
}
```

Что проверяется: подпись (подделка или чужой токен дают «hash mismatch»), свежесть (`auth_date` не старше суток и не из будущего), повторяющиеся поля, формат. Подписанная строка это «пропуск», который можно украсть, поэтому она живёт недолго, а после проверки сервер выдаёт собственную сессию (подписанная cookie, см. `ecosystem/session`).

## Шаг 7. Пароли и сессии

Для админки нужен вход по паролю. Правила, которые уже выполнены в `ecosystem/session`:

- пароль не хранится: хранится запись `pbkdf2-sha256$итерации$соль$хэш` (у каждого пользователя своя случайная соль);
- проверка идёт в отдельных процессах-воркерах (`ecosystem/session/kdf.yus`), потому что честный расчёт занимает около секунды и не должен останавливать остальных;
- вход можно отозвать на сервере: строка сессии в SQLite помечается отозванной (выход, «отозвать все сессии пользователя»).

Создать запись пароля для `--admin` можно так (итерации 600000 это рекомендация OWASP; расчёт займёт около секунды):

```yumiscript file=make_record.yus fragment
import "ecosystem/session/session.yus" as session

// аргументы: пароль [итерации]
let args = cli.args()
var iterations = 600000
if len(args) >= 2 { iterations = int(args[1]) }
print(session.hash_password(args[0], iterations))
```

## Шаг 8. Собираем всё: структура support_bot

`examples/apps/support_bot/support_bot.yus` это те же приёмы в одном файле, около шестисот строк:

| Что | Где в файле | Шаг учебника |
|---|---|---|
| настройки из аргументов и переменных окружения | `SPEC`, `parse_args` | шаг 9 |
| webhook Telegram: секрет, `/start`, `/status`, тикеты | `tg_webhook` | шаги 4 и 5 |
| Mini App: `/api/session`, проверка `initData`, cookie | `app_session` | шаг 6 |
| админка: форма входа, страница, закрытие тикета, отзыв сессий | `admin_*`, страницы в `views.yus` | шаг 7 |
| вебхук платежей с подписью HMAC | `pay_webhook` | то же, что секрет в шаге 4 |
| «запрос, парковка, ответ» | `park`, `on_db` | шаг 5 |
| остановка без потери запросов | `begin_shutdown`, `drain_step` | шаг 9 |

Платежи в тестах это ИМИТАЦИЯ: формат уведомления свой, не какого-либо настоящего провайдера. Подключение настоящего провайдера не проверялось.

## Шаг 9. Выкладываем на сервер одним файлом

Сборка (на любой машине с Linux; результат это статический ELF без Python):

```sh
bootstrap/yumic-seed build examples/apps/support_bot/support_bot.yus -o support_bot --profile=v3
```

Секреты кладите в переменные окружения, а не в командную строку: командную строку видно всем пользователям сервера командой `ps`. Все настройки можно задать так: `SUPPORT_BOT_<ИМЯ>` (`--session-secret` это `SUPPORT_BOT_SESSION_SECRET`). `./support_bot --help` печатает весь список, `--print-config` показывает итоговые настройки (секреты скрыты звёздочками). Неверные значения программа сообщает все сразу и не стартует (код 2).

Пример службы systemd (`/etc/systemd/system/support-bot.service`):

```ini
[Unit]
Description=Support bot (YumiScript)
After=network.target

[Service]
User=bot
WorkingDirectory=/srv/support-bot
EnvironmentFile=/etc/support-bot.env
Environment=YUMI_HELPER_DIR=/srv/support-bot/helpers
ExecStart=/srv/support-bot/support_bot --db /srv/support-bot/data/support.db --port 8080 --ip-header x-forwarded-for --rate-per-sec 20 --stop-file /run/support-bot.stop
ExecStop=/usr/bin/touch /run/support-bot.stop
Restart=on-failure
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
```

Файл `/etc/support-bot.env` (права `600`, владелец root) содержит строки вида `SUPPORT_BOT_TOKEN=...`, `SUPPORT_BOT_SESSION_SECRET=...`, `SUPPORT_BOT_TG_SECRET=...`, `SUPPORT_BOT_PAYMENT_SECRET=...`, `SUPPORT_BOT_ADMIN=имя=запись`. Его нельзя класть в репозиторий.

Про остановку. Программа на YumiScript не может перехватить сигнал `SIGTERM`: он просто завершает процесс сразу (проверено тестом: процесс умирает мгновенно, помощники закрываются вместе с ним, база остаётся целой, но запросы «в полёте» теряются). Поэтому корректная остановка сделана иначе: появление файла `--stop-file` (или запрос `POST /control/shutdown` с заголовком `X-Control-Token`, если задан `--control-token`) запускает «слив»: новые соединения не принимаются, идущие запросы доводятся до ответа (не дольше `--drain-ms`), помощники закрываются, код выхода 0. Для systemd это строка `ExecStop` выше.

Перед обратным прокси (nginx или Caddy) программа слушает только `127.0.0.1`. HTTPS, домен и сертификат на стороне прокси; прокси должен записывать адрес клиента в заголовок `X-Forwarded-For` (программа берёт ПОСЛЕДНИЙ адрес списка: его дописал ваш прокси). Фрагмент для nginx:

```text
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header Host $host;
}
```

Здесь `X-Forwarded-For` ПЕРЕЗАПИСЫВАЕТСЯ значением `$remote_addr`, а не дополняется: так клиент не подсунет чужой адрес. Без прокси не включайте `--ip-header`: заголовок подделывается.

Проверка работы:

- `GET /health` отвечает 200, пока процесс жив;
- `GET /ready` отвечает 200, когда база готова, и 503, когда сервис сливается: его опрашивает балансировщик;
- в стандартном выводе по строке JSON на запрос: `{"ts": ..., "level": "info", "msg": "request", "id": "...", "method": "POST", "path": "/pay/webhook", "status": 200, "ms": 3, ...}`. Строка запроса (после `?`), заголовки, cookie и тела в журнал не попадают. Тот же `id` приходит клиенту в заголовке `X-Request-Id`: по нему ищут запрос в журнале.

## Шаг 10. Что дальше и чего тут нет

- Один процесс и один цикл: измеренные пределы и почему так, см. раздел «Раунд 6» в `docs/stages/h.md`.
- Нет TLS на стороне сервера, нет `setWebhook`-клиента, настоящий Telegram и настоящие платежи не проверялись.
- Полный список «сделано, частично, не сделано» лежит в `docs/stages/h.md`.
- Читайте `examples/apps/support_bot/support_bot.yus` сверху вниз: после этого учебника там нет незнакомых приёмов.

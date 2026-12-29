# Бот в Telegram

Сделаем бота, который помнит, что купить: у каждого чата свой список, купленное убирают кнопкой, а утром бот сам присылает список. Нужны Linux и распакованный YumiScript ([QUICKSTART.md](../QUICKSTART.md), шаг 1). Telegram и ключ понадобятся только в шаге 5: до него бот говорит с имитатором на вашем компьютере.

Команды и программы этой страницы выполняет проверка `tests/docs/test_clean_system.py`. Настоящий Telegram она не трогает.

## 1. Бот из трёх строк

```sh
mkdir -p ~/work && cd ~/work
yumiscript init buy
cd buy
rm tests/test_main.yus
```

Файл `src/main.yus`:

```yumiscript file=src/main.yus check
fn echo(ctx) { telegram.reply(ctx, "Вы написали: " + ctx["text"]) }

telegram.serve({"start": "Привет! Напишите что угодно.", "*": echo})
```

Слева команда без `/`, справа ответ: готовый текст или функция. `"*"` получает всё, что не команда. `ctx` рассказывает о сообщении:

| Запись | Что это |
|---|---|
| `ctx["text"]` | текст сообщения |
| `ctx["args"]` | слова после команды: у `/add чай лимон` это `["чай", "лимон"]` |
| `ctx["chat"]` | номер чата, туда отвечают; по нему хранят данные |
| `ctx["user"]` | номер человека, `ctx["sender"]["first_name"]` его имя |
| `ctx["data"]` | что было в нажатой кнопке |

## 2. Проверить без Telegram

`yumiscript telegram-sim` это имитатор: он пишет боту сообщения из файла и сравнивает ответы. Файл `tests/hello.json`:

```json file=tests/hello.json
{
  "updates": [{"text": "/start", "chat": 5}, {"text": "молоко", "chat": 5}],
  "expect": [{"reply_contains": "Привет", "chat": 5}, {"reply_contains": "Вы написали: молоко", "chat": 5}]
}
```

```sh
yumiscript telegram-sim tests/hello.json --run
```

```text
simulator on [ANY]
  bot -> sendMessage chat=5 'Привет! Напишите что угодно.'
  bot -> sendMessage chat=5 'Вы написали: молоко'

PASS  a reply contains 'Привет' (chat 5)
PASS  a reply contains 'Вы написали: молоко' (chat 5)

all 2 checks passed
```

## 3. Память и кнопки

Список живёт в базе SQLite, это один файл. Всё о базе в `src/store.yus`:

```yumiscript file=src/store.yus check
var db = null
var mornings = null

fn start(path) {
    db = database.open(path)
    database.model(db, "items", {"chat": "int", "name": "text"})
    mornings = database.model(db, "mornings", {"chat": "int", "sent": "text ="}, key = "chat")
}

fn add(chat, name) { database.insert(db, "items", {"chat": chat, "name": name}) }
fn items(chat) { return database.find(db, "items", {"chat": chat}, "id", 50) }
fn bought(chat, id) { return database.delete(db, "items", {"id": id, "chat": chat}) }

// who asked for a message in the morning, and the day of the last one
fn wants_mornings(chat) { database.save(mornings, {"chat": chat}) }
fn waiting(today) { return database.find(db, "mornings", {"sent": database.is_not(today)}).map(fn(row) => row["chat"]) }
fn sent(chat, today) { database.update(db, "mornings", {"sent": today}, {"chat": chat}) }
```

`chat` стоит в каждом запросе: чужой список не увидеть и не изменить. Сам бот, `src/main.yus`:

```yumiscript file=src/main.yus check
import "store.yus" as store

store.start(system.getenv("BUY_DB", "buy.sqlite"))
let bot = telegram.bot()

// the list with a button for every item; the button carries the number of the item
fn show(chat) {
    let items = store.items(chat)
    if items == [] { return telegram.send(bot, chat, "Список пуст") }
    let buttons = items.map(fn(item) => [{"text": "Куплено: " + item["name"], "callback_data": str(item["id"])}])
    telegram.send(bot, chat, f"Купить: ${len(items)}", telegram.inline(buttons))
}

fn start(ctx) {
    let word = ctx["args"].get(0, "")
    telegram.reply(ctx, if word != "" { "Вы пришли по ссылке со словом " + word } else { "Пишите, что купить. /list покажет список, /morning напомнит утром." })
}

fn add(ctx) {
    let name = ctx["text"].trim()
    if len(name) > 100 { return telegram.reply(ctx, "Покороче, пожалуйста") }
    store.add(ctx["chat"], name)
    telegram.reply(ctx, "Записал: " + name)
}

fn bought(ctx) {
    store.bought(ctx["chat"], int(ctx["data"]))
    telegram.answer(ctx, "Готово")
    show(ctx["chat"])
}

fn morning(ctx) {
    store.wants_mornings(ctx["chat"])
    telegram.reply(ctx, "Буду присылать список каждое утро")
}

// the bot writes first: every minute it looks who has not had the list today
fn remind() {
    if datetime.now()[11:16] < system.getenv("BUY_MORNING", "09:00") { return }
    for chat in store.waiting(datetime.today()) {
        store.sent(chat, datetime.today())
        show(chat)
    }
}

telegram.command(bot, "start", start)
telegram.command(bot, "list", fn(ctx) => show(ctx["chat"]))
telegram.command(bot, "morning", morning)
telegram.callback(bot, null, bought)
telegram.text(bot, add)
tasks.every(60, remind, immediately = true)
telegram.run(bot)
```

- `telegram.bot()` и `telegram.command` это то же, что `serve`, но по частям: появляются кнопки и бот, который пишет первым. `telegram.run(bot)` стоит последним и не возвращается.
- **Кнопки.** `telegram.inline` берёт ряды кнопок. `callback_data` это до 64 байт, они вернутся в `ctx["data"]`. На нажатие всегда отвечайте `telegram.answer`, иначе кнопка у человека долго мигает. `null` в `telegram.callback(bot, null, …)` значит «любая кнопка».
- **Ссылка на бота.** Адрес `https://t.me/ИМЯ_БОТА?start=sale` открывает бота, и он получает `/start sale`. Так связывают бота с сайтом: слово в ссылке это код заказа.
- **Бот пишет первым.** `telegram.send(bot, чат, текст)` не ждёт сообщения. Telegram разрешает писать только тем, кто уже начал разговор. `tasks.every(60, …)` вызывает функцию раз в минуту, пока бот работает.

## 4. Проверить весь разговор

```json file=tests/talk.json
{
  "updates": [
    {"text": "/start", "chat": 5},
    {"text": "молоко", "chat": 5},
    {"text": "/list", "chat": 6},
    {"text": "/list", "chat": 5},
    {"callback": "1", "chat": 5},
    {"text": "/start sale", "chat": 7},
    {"text": "/morning", "chat": 5}
  ],
  "failures": {"sendMessage": [429]},
  "expect": [
    {"reply_contains": "/list покажет", "chat": 5},
    {"reply_contains": "Записал: молоко", "chat": 5},
    {"reply_contains": "Список пуст", "chat": 6},
    {"reply_contains": "Купить: 1", "chat": 5},
    {"reply_contains": "Список пуст", "chat": 5},
    {"reply_contains": "со словом sale", "chat": 7},
    {"reply_contains": "каждое утро", "chat": 5}
  ]
}
```

`failures` заставляет имитатор один раз ответить «слишком часто» (429), как это делает Telegram. `--redeliver` присылает все сообщения второй раз: бот не должен ответить дважды.

```sh
BUY_DB=test.sqlite BUY_MORNING=00:00 yumiscript telegram-sim tests/talk.json --run --redeliver
```

```text
...
PASS  idempotency: redelivered updates produce no new replies
...
all 8 checks passed
```

Наступило утро: бот запущен снова, а база та же. Чат 5 ничего не пишет, но список получит.

```json file=tests/morning.json
{
  "updates": [{"text": "/list", "chat": 6}],
  "expect": [{"reply_contains": "Список пуст", "chat": 5}]
}
```

```sh
BUY_DB=test.sqlite BUY_MORNING=00:00 yumiscript telegram-sim tests/morning.json --run
rm test.sqlite
```

```text
...
all 1 checks passed
```

## 5. Настоящий Telegram

1. Напишите в Telegram боту `@BotFather` команду `/newbot`. Он даст ключ вида `123456:AbC…`. Кто знает ключ, тот управляет ботом: не показывайте его и не пишите в программу.
2. В терминале: `export TELEGRAM_BOT_TOKEN=ключ`, потом `yumiscript run`.
3. Откройте своего бота и напишите `/start`. Ctrl+C останавливает его.

На один ключ запускайте одну программу: две будут отнимать сообщения друг у друга. Чтобы бот работал всегда, выложите его так же, как сайт: [DEPLOYMENT.md](../DEPLOYMENT.md), только `curl` в шаге 3 боту не нужен.

Этот шаг проверкой не выполнялся: ей нужен ваш ключ. Имитатор строго проверяет то, на что пожалуется Telegram (пустой текст, больше 4096 символов, длинная `callback_data`), но это не сам Telegram.

## 6. Частые задачи

**Жирный текст и ссылки.** `html = true` включает разметку. Всё, что написал человек, пропускают через `html.escape`, иначе его `<` сломает сообщение, а его ссылка станет ссылкой вашего бота:

```yumiscript fragment
telegram.reply(ctx, "<b>Заказ принят</b>\nВы написали: " + html.escape(ctx["text"]), html = true)
```

Есть `<b>`, `<i>`, `<u>`, `<s>`, `<code>`, `<pre>`, `<blockquote>` и `<a href="...">`.

**Напоминание.** Не ждите в функции бота через `time.sleep`: перезапуск её забудет, а другие чаты будут ждать. Запишите время в базу, и пусть `tasks.every` смотрит, кому пора:

```yumiscript fragment
telegram.command(bot, "remind", fn(ctx) {
    database.insert(db, "reminders", {"chat": ctx["chat"], "at": time.unix() + 60 * int(ctx["args"][0])})
    telegram.reply(ctx, "Напомню")
})
tasks.every(10, fn() {
    for one in database.find(db, "reminders", {"at": database.at_most(time.unix())}) {
        database.delete(db, "reminders", {"id": one["id"]})
        telegram.send(bot, one["chat"], "Пора!")
    }
})
```

**Ответ, который растёт** (ИИ пишет понемногу). `telegram.reply` возвращает сообщение, `telegram.edit` меняет его. Не чаще раза в секунду:

```yumiscript fragment
let place = telegram.reply(ctx, "…")
telegram.edit(ctx, "Первая половина", message = place)
telegram.edit(ctx, "Первая половина и вторая", message = place)
```

В одно сообщение входит 4096 знаков. Ответ длиннее отправьте в конце через `telegram.reply`: он сам разделит его на несколько. Если что-то сломалось посередине, человек об этом не узнает, пока вы не скажете: `telegram.on_error(bot, fn(ctx, words) => telegram.reply(ctx, "Не получилось, попробуйте ещё раз"))`.

**Рассылка.** Кто остановил бота, тому отправить нельзя: это ошибка со словами Telegram, её ловят. Бот сам держится ниже 30 сообщений в секунду, а `limit = 16` отправляет сразу несколько, чтобы не ждать ответа на каждое. 10 000 человек это около семи минут (измерено на имитаторе с ответом за 0,15 секунды):

```yumiscript fragment
tasks.map(people, fn(person) {
    try { telegram.send(bot, person, "Новости") } catch problem {
        if "blocked" in str(problem) { gone.add(person) }
    }
}, limit = 16)
```

**Группа.** `telegram.is_group` пропускает только группы. Кто вошёл, стоит в `ctx["message"]["new_chat_members"]`. Чего нет в `std.telegram`, вызывают по имени из Bot API: `telegram.call(bot, "banChatMember", {"chat_id": ctx["chat"], "user_id": 5})`. Боту нужны права администратора. Чтобы он видел все сообщения, а не только команды, выключите Privacy Mode у @BotFather.

- **Длинный текст.** Больше 4096 знаков уйдёт несколькими сообщениями, кнопки встанут под последним. С `html = true` текст не режется: разделите его сами.
- **Подпись под фото** это `ctx["message"].get("caption")`, а не `ctx["text"]`.
- **Канал:** `telegram.send(bot, "@имя_канала", "текст")`, бот там администратор.
- **Исправленное сообщение:** `telegram.on(bot, "edited_message", fn(ctx) { ... })`, новый текст в `ctx["text"]`.
- **Разговор по шагам и команды.** Работает то, что записано раньше. Поставьте `telegram.command(bot, "cancel", ...)` выше `telegram.step_handler`, иначе «/cancel» станет ответом на вопрос.
- **Разговор по шагам после перезапуска** продолжится, если у бота есть файл: `telegram.bot(database = "bot.db")`.
- **Webhook.** `web.post(app, "/hook", telegram.webhook(bot, "секрет"))`. Событие, которое Telegram прислал дважды, функция увидит один раз. Ошибка в функции записана в журнал и не повторяется, а платёж Telegram пришлёт снова. Если потом запускаете `telegram.run`, сначала `telegram.call(bot, "deleteWebhook")`.

## 7. Что дальше

- Разговор по шагам и анкета: `yumiscript init bot --template telegram`.
- Продавать за звёзды, прислать несколько фото одним сообщением, собрать видео: [STARS_AND_FILMS.md](STARS_AND_FILMS.md).
- Бот отвечает шестнадцати чатам сразу, а внутри одного чата по порядку: пока один человек ждёт ответа ИИ, остальные не ждут. Больше: `telegram.limits(bot, workers = 64)`. Общие для всех чатов числа меняйте, как сказано в [CONCURRENCY.md](../CONCURRENCY.md), «База и боты».
- Страница внутри Telegram (Mini App): `yumiscript init app --template miniapp`. Подпись `initData` проверяет `telegram.verify_init_data`.
- Сайт и бот с одной базой: [examples/reference_apps/booking](../examples/reference_apps/booking/README.md). Это две программы, каждая запускается сама.
- Ограничить частоту ответов: `telegram.limits`. Сообщение об ошибке в функции бота: `telegram.on_error`. Все имена: [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md), «Боты».

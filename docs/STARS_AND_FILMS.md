# Telegram Stars, albums, films

*English first, русская версия ниже.*

Tried with an imitator of Telegram and with ffmpeg 8. No real payment has been made: before you open your shop, pay one star in the [test environment](#before-real-money).

## Sell for stars

The whole bot: [examples/recipes/stars.yus](../examples/recipes/stars.yus). Digital goods inside Telegram are sold for stars only (`XTR`); no payment provider and no contract is needed.

```text
telegram.command(bot, "buy", fn(ctx) => telegram.sell(ctx, "100 credits", 50, "credits:100"))

telegram.on_paid(bot, db, fn(payment) {
    database.execute(db, "UPDATE people SET credits = credits + 100 WHERE id = ?", [payment["user"]])
    return "Thank you! 100 credits are yours"
})
```

* `telegram.sell(ctx, title, stars, order)` sends the bill. `order` is your own text that says what is bought. `text = "..."`, `picture = "https://..."`, `monthly = true` (a subscription of 30 days).
* `telegram.sell_link(bot, title, stars, order)` gives an address: for a button, or for `openInvoice` of a Mini App. A site can call it too.
* `telegram.on_paid(bot, db, f)`: `payment["user"]`, `["stars"]`, `["order"]`, `["id"]`, `["until"]` (the end of a subscription), `["renewal"]`. **Give the goods here only**, never after the word "paid" that a Mini App hears: anybody can say that word.
* `telegram.on_order(bot, f)`, if you want it: a last question before the money. Return a text and the person reads it instead of paying: `if left == 0 { return "Sold out" }`.
* `telegram.refund(bot, payment_id)` gives the stars back; `telegram.on_refund(bot, f)` takes the goods away. `telegram.payments(bot, user)`, `telegram.cancel_subscription(bot, payment_id)`.
* `telegram.pay_support(bot, "Write to @me")` answers `/paysupport`, which Telegram demands of every shop; it wants `/terms` as well.

**A payment is counted once.** It is written into your database before Telegram is told that it has come, and your function runs in the same transaction as the mark "done". So nothing is given twice and nothing is lost when Telegram repeats an update, when the program dies in the middle or when two programs run. When your function fails, it is called again. At every start the bot asks Telegram for the payments that came while it was away. That is why the function should only write into the database; the text that it returns is sent afterwards.

**Telegram waits ten seconds** for the answer before a payment. The bot gives it by itself, also while another chat waits for a long answer. Sixteen chats are answered at the same time; `telegram.limits(bot, workers = 64)` when that is not enough. When more than a hundred messages wait, the bot keeps them in the table `telegram_waiting` and goes on with them after a stop.

### Before real money

1. Make a bot in the test environment of Telegram (the account of the test server has its own @BotFather), start your program with `TELEGRAM_TEST=1` and its key, buy and refund.
2. `/paysupport` and `/terms` answer. 3. The database is in your backup: the payments are in the table `telegram_payments`.

## Several pictures in one message

```text
telegram.album(bot, chat, ["https://example.com/a.jpg", telegram.disk_file("out/b.jpg"), {"video": telegram.disk_file("c.mp4"), "caption": "The film"}], caption = "All of it")
```

An https address, a file ID or `telegram.disk_file(name)`. A plain text is never read as a file of your computer, so a visitor cannot ask for one. Ten go into one message, more are split. A photo up to 10 MB, a film up to 50. Any other kind of update: `telegram.on(bot, "my_chat_member", fn(ctx) { ... })`.

## Films

`import std.video as video`. It needs the program ffmpeg: `sudo apt install ffmpeg`, `brew install ffmpeg` or `winget install ffmpeg`. An example: [examples/recipes/film.yus](../examples/recipes/film.yus).

| What | How |
|---|---|
| what is it? | `video.info("a.mov")`: width, height, seconds, sound |
| a film that every phone plays | `video.convert("a.mov", "b.mp4")` |
| a piece | `video.cut("a.mp4", "b.mp4", 5, 12.5)` |
| one after the other | `video.join(["a.mp4", "b.mp4"], "c.mp4")` |
| from pictures | `video.from_pictures(["1.jpg", "2.jpg"], "c.mp4", seconds = 3, audio = "s.mp3")` |
| another size | `video.resize("a.mp4", "b.mp4", 1080, 1920, fill = true)` |
| sound | `video.sound("a.mp4", "s.mp3", "b.mp4", keep = true)`, `video.mute("a.mp4", "b.mp4")` |
| words | `video.caption("a.mp4", "b.mp4", "Hello", place = "top", start = 0, end = 3)` |
| pictures of a film | `video.poster("a.mp4", "cover.jpg", at = 1)`, `video.frames("a.mp4", "frames", every = 1)` |

* `progress = fn(share) { ... }` hears 0.0 to 1.0; return `false` and the work stops. `limit = 600`: seconds until it is given up.
* A site or a bot answers the others meanwhile. Two films are made at once, the rest wait: `video.limits(at_once = 4, megabytes = 500, seconds = 600)`.
* Films of visitors: names and words never become commands, playlists that could name other files of the server are refused, and the place where a phone filmed is left out.

---

# Звёзды Telegram, альбомы, видео

Проверено на имитаторе Telegram и с ffmpeg 8. Настоящих платежей не было: до открытия магазина заплатите одну звезду в [тестовой среде](#до-настоящих-денег).

## Продавать за звёзды

Весь бот: [examples/recipes/stars.yus](../examples/recipes/stars.yus). Цифровые товары внутри Telegram продают только за звёзды (`XTR`); платёжная служба и договор не нужны.

```text
telegram.command(bot, "buy", fn(ctx) => telegram.sell(ctx, "100 кредитов", 50, "credits:100"))

telegram.on_paid(bot, db, fn(payment) {
    database.execute(db, "UPDATE people SET credits = credits + 100 WHERE id = ?", [payment["user"]])
    return "Спасибо! 100 кредитов ваши"
})
```

* `telegram.sell(ctx, название, звёзды, заказ)` присылает счёт. `заказ` это ваш текст о том, что куплено. Ещё есть `text = "..."`, `picture = "https://..."`, `monthly = true` (подписка на 30 дней).
* `telegram.sell_link(bot, название, звёзды, заказ)` даёт адрес: для кнопки или для `openInvoice` в Mini App. Его может вызвать и сайт.
* `telegram.on_paid(bot, db, f)`: `payment["user"]`, `["stars"]`, `["order"]`, `["id"]`, `["until"]` (конец подписки), `["renewal"]` (продление). **Товар выдавайте только здесь**, а не по слову «paid», которое слышит Mini App: его может сказать кто угодно.
* `telegram.on_order(bot, f)`, если нужно: последний вопрос до оплаты. Верните текст, и человек прочтёт его вместо оплаты: `if left == 0 { return "Всё продано" }`.
* `telegram.refund(bot, payment_id)` возвращает звёзды; `telegram.on_refund(bot, f)` забирает товар. Ещё `telegram.payments(bot, user)` и `telegram.cancel_subscription(bot, payment_id)`.
* `telegram.pay_support(bot, "Пишите @me")` отвечает на `/paysupport`: Telegram требует этого от каждого магазина. Нужна и команда `/terms`.

**Платёж считается один раз.** Он записан в вашу базу раньше, чем Telegram узнаёт, что платёж дошёл, а ваша функция идёт в одной транзакции с отметкой «готово». Поэтому ничего не выдаётся дважды и не теряется, если Telegram повторил событие, программа умерла посередине или работают две программы. Если ваша функция не удалась, её вызовут снова. При каждом запуске бот спрашивает у Telegram платежи, которые пришли без него. Поэтому функция должна только писать в базу, а текст, который она вернула, уйдёт потом.

**Telegram ждёт десять секунд** ответа перед оплатой. Бот отвечает сам, даже когда другой чат ждёт долгого ответа. Шестнадцать чатов получают ответы одновременно; если этого мало: `telegram.limits(bot, workers = 64)`. Когда ждёт больше сотни сообщений, бот хранит их в таблице `telegram_waiting` и после остановки продолжает с них.

### До настоящих денег

1. Сделайте бота в тестовой среде Telegram (у тестового сервера свой @BotFather), запустите программу с `TELEGRAM_TEST=1` и ключом этого бота, купите и верните.
2. `/paysupport` и `/terms` отвечают. 3. База входит в резервную копию: платежи лежат в таблице `telegram_payments`.

## Несколько картинок одним сообщением

```text
telegram.album(bot, chat, ["https://example.com/a.jpg", telegram.disk_file("out/b.jpg"), {"video": telegram.disk_file("c.mp4"), "caption": "Фильм"}], caption = "Всё вместе")
```

Адрес https, file ID или `telegram.disk_file(имя)`. Простой текст никогда не станет файлом вашего компьютера, поэтому посетитель не попросит чужой файл. В одно сообщение входит десять, остальное уйдёт следующим. Фото до 10 МБ, видео до 50. Любой другой вид событий: `telegram.on(bot, "my_chat_member", fn(ctx) { ... })`.

## Видео

`import std.video as video`. Нужна программа ffmpeg: `sudo apt install ffmpeg`, `brew install ffmpeg` или `winget install ffmpeg`. Пример: [examples/recipes/film.yus](../examples/recipes/film.yus).

| Что | Как |
|---|---|
| что это? | `video.info("a.mov")`: ширина, высота, секунды, есть ли звук |
| видео, которое играет любой телефон | `video.convert("a.mov", "b.mp4")` |
| кусок | `video.cut("a.mp4", "b.mp4", 5, 12.5)` |
| одно за другим | `video.join(["a.mp4", "b.mp4"], "c.mp4")` |
| из картинок | `video.from_pictures(["1.jpg", "2.jpg"], "c.mp4", seconds = 3, audio = "s.mp3")` |
| другой размер | `video.resize("a.mp4", "b.mp4", 1080, 1920, fill = true)` |
| звук | `video.sound("a.mp4", "s.mp3", "b.mp4", keep = true)`, `video.mute("a.mp4", "b.mp4")` |
| надпись | `video.caption("a.mp4", "b.mp4", "Привет", place = "top", start = 0, end = 3)` |
| кадры | `video.poster("a.mp4", "cover.jpg", at = 1)`, `video.frames("a.mp4", "frames", every = 1)` |

* `progress = fn(share) { ... }` слышит от 0.0 до 1.0; верните `false`, и работа остановится. `limit = 600`: через столько секунд она прекращается.
* Сайт или бот тем временем отвечает остальным. Одновременно делаются два видео, другие ждут: `video.limits(at_once = 4, megabytes = 500, seconds = 600)`.
* Видео посетителей: имена и надписи не становятся командами, списки воспроизведения, которые могли бы назвать другие файлы сервера, не принимаются, место съёмки из видео убирается.

# booking: запись к мастеру / Visits to a studio

[Русский](#русский) | [English](#english)

## Русский

Сайт парикмахера: гость выбирает услугу, день и свободное время, оставляет имя и телефон, получает свою страницу, где можно отменить. У мастера вход по паролю, список визитов и выходные дни. Бот напоминает за день. Семь файлов на YumiScript, около 280 строк, база SQLite; написано только по [документам](../../../docs/README_DOCS.md), как сделал бы человек после недели с языком.

```sh
yumiscript run src/password.yus      # пароль мастера, один раз
yumiscript run                        # http://127.0.0.1:8000, страница мастера: /owner
yumiscript test
```

Бот это вторая программа рядом с сайтом, с той же базой. Имя бота для ссылки на странице визита задаёт `BOOKING_BOT`:

```sh
TELEGRAM_BOT_TOKEN=... yumiscript run src/bot.yus
```

| Файл | Что в нём |
|---|---|
| `src/rules.yus` | услуги, часы, какие времена свободны; ни сайта, ни базы |
| `src/store.yus` | всё, что помнится |
| `src/pages.yus` | страницы из частей `std.ui` |
| `src/app.yus` | ответы сайта: проверка записи, вход, страница мастера |
| `src/bot.yus` | `/start КОД` со страницы визита и напоминания |

Двое не займут одно время: проверка и запись идут одной транзакцией. Адрес страницы визита это случайные 16 знаков, кто его знает, тот может отменить. Как выложить: [DEPLOYMENT.md](../../../DEPLOYMENT.md).

Проверка: `tests/apps/test_ref_booking.py`. Бот проверен **только на имитаторе Telegram**, сайт по HTTP и в Chromium.

## English

The site of a hairdresser: a guest picks a service, a day and a free time, leaves a name and a phone number and gets a page where the visit can be cancelled. The owner signs in with a password, sees the visits and sets days off. A bot reminds the day before. Seven files in YumiScript, about 280 lines, SQLite; written from the [documents](../../../docs/README_DOCS.md) alone, the way somebody would after a week with the language.

```sh
yumiscript run src/password.yus      # the password of the owner, once
yumiscript run                        # http://127.0.0.1:8000, the owner's page: /owner
yumiscript test
TELEGRAM_BOT_TOKEN=... yumiscript run src/bot.yus      # a second program with the same database
```

Two guests cannot take one time: the check and the entry are one transaction. The address of a visit holds 16 random signs; who knows it can cancel. The bot was tried **with a simulator of Telegram only**, the site over HTTP and in Chromium.

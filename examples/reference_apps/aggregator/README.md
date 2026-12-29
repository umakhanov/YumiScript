# Pleiada: several models in one window

*English first, русская версия ниже.*

An invented service in the browser and in Telegram: a chat whose answer comes while the model thinks, three models with three prices, pictures and films as jobs, a gallery, credits, payment, a page for the owner. Everything is written in `.yus` files; there is no HTML, CSS, JavaScript or SQL to write for the pages.

Try it without a key and without money:

```sh
cd examples/reference_apps/aggregator
yumiscript run demo/services.yus                                     # an imitator of the AI services, port 8091
AI_URL=http://127.0.0.1:8091/v1 AI_KEY=fake-key-0123456789 TEST_DESK=1 yumiscript run src/main.yus      # http://127.0.0.1:8080
```

| Variable | What it is |
|---|---|
| `AI_SWIFT`, `AI_WISE`, `AI_CODE` | the service and the model behind each name: `openai MODEL`, `anthropic MODEL`, `gemini MODEL`. The keys are those of `std.ai` |
| `AI_URL`, `AI_KEY` | everything to one address instead |
| `FILM_URL`, `FILM_KEY` | the service of films |
| `TEST_DESK=1` | a cash desk that takes no money. Never where people pay |
| `PAY_KEY` | the key with which a payment service signs its notice to `/paid` |
| `PUBLIC_URL`, `GOOGLE_ID`, `GOOGLE_SECRET`, `TELEGRAM_ID`, `TELEGRAM_SECRET` | sign in with Google and Telegram |
| `JOINS_AN_HOUR` | how many new accounts one address may make in an hour (20): each brings credits |
| `BOT_NAME` | the name of the bot, for the buttons of the site |
| `DATA_DIR` | the database, the sessions and the files (default `data`) |

The first admin: sign in on the site, take a code on the page of the credits, then on the server `yumiscript run src/main.yus admin CODE`. An address in a form gives nobody the rights.

The bot is a second program with the same database: `TELEGRAM_BOT_TOKEN=... yumiscript run src/bot.yus`. It answers words and photos and sells credits for Telegram Stars. To tie it to an account of the site, take a code on the page of the credits and send it to the bot; the bot names the account and asks before it does it. Pictures and films are made by the site, so both have to run.

* `src/store.yus`: credits. They are taken in the same step as the question is written down, once for one press; what did not succeed is paid back.
* `src/brains.yus`: models, prices, the services.
* `src/app.yus`: the site. `src/room.yus` is the chat, `src/views.yus` the other pages, `src/look.yus` the colours.
* `src/bot.yus`: Telegram.

The test `tests/apps/test_ref_aggregator.py` goes the whole way with imitators. With real services, a real bot and real payments it has not been run.

## По-русски

Придуманный сервис в браузере и в Telegram: чат, где ответ появляется, пока модель думает, три модели с разной ценой, картинки и видео заданиями, галерея, кредиты, оплата и страница владельца. Всё написано в файлах `.yus`.

Попробовать без ключей и денег: запустите имитатор и сайт двумя командами выше и откройте `http://127.0.0.1:8080`. Таблица выше перечисляет настройки: какая модель стоит за каким именем, ключи, вход через Google и Telegram, оплата. `TEST_DESK=1` включает учебную кассу, она денег не берёт; там, где платят люди, её не включайте. Права владельца даёт только команда на сервере: войдите на сайте, возьмите код на странице кредитов, потом `yumiscript run src/main.yus admin КОД`.

Бот: `TELEGRAM_BOT_TOKEN=... yumiscript run src/bot.yus`, база та же, он отвечает на слова и фото, кредиты продаются за звёзды. Чтобы привязать бота к счёту сайта, возьмите код на странице кредитов и отправьте боту: он назовёт счёт и спросит. Картинки и видео делает сайт, поэтому нужны обе программы.

Кредиты списываются в том же шаге, в котором записан вопрос, один раз за одно нажатие. Что не получилось, возвращается. С настоящими сервисами, ботом и платежами пример не запускался.

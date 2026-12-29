# One short program of every kind / По одной короткой программе каждого вида

*English first, русская версия ниже.*

## English

Each file is a whole program of 7 to 34 lines. `yumiscript run FILE` starts it; the first line of the file says what it needs. The test `tests/apps/test_kinds.py` builds all of them and uses them as you would.

| Program | Kind | What it does | Where it was tried |
|---|---|---|---|
| [`site.yus`](site.yus) | site | the menu of a cafe, a page for every dish, an order with a form | Linux, over HTTP |
| [`api.yus`](api.yus) | API | tasks: list, filter, add with a check of the fields, finish, remove, a description for OpenAPI | Linux, over HTTP |
| [`bot.yus`](bot.yus) | Telegram bot | a shopping list for every chat | **a simulator of Telegram only**, not the real service |
| [`window.yus`](window.yus) | program with a window | spendings and their sum, still there at the next start | Linux; the interface in Chromium, without the window |
| [`command.yus`](command.yus) | command line | the biggest files of a folder | Linux |
| [`base.yus`](base.yus) | database | books and who has borrowed them (SQLite) | Linux |
| [`game.yus`](game.yus) | game | catch the falling stars | Chromium, played by a program to the end and started again |
| [`ai.yus`](ai.yus) | language model | letters of customers: what about, urgent or not | **an imitator of the service only**: that the program asks and reads rightly, not what a model answers |
| [`data.yus`](data.yus) | data | a CSV file, the lowest, highest and average number, a picture | Linux |
| [`background.yus`](background.yus) | background work | a folder whose files are worked through by three workers | Linux |
| [`phone.yus`](phone.yus) | phone | glasses of water today | the Android package is made and read, the interface runs in Chromium with the size of a phone; **not on a telephone** |
| [`browser.yus`](browser.yus) | browser | who pays how much, one page without a server | Chromium |

Larger programs: [`../reference_apps`](../reference_apps/README.md) (site, accounts, shop, API, bot, Mini App, chat), [`../large`](../large/README.md) (the office of a trading company), and the beginnings of projects: `yumiscript init --help`.

## Русский

Каждый файл это целая программа в 7–34 строки. `yumiscript run ФАЙЛ` запускает её; первая строка файла говорит, что ей нужно. Проверка `tests/apps/test_kinds.py` собирает их все и пользуется ими так, как пользовались бы вы.

| Программа | Вид | Что делает | Где проверена |
|---|---|---|---|
| [`site.yus`](site.yus) | сайт | меню кафе, страница каждого блюда, заказ через форму | Linux, по HTTP |
| [`api.yus`](api.yus) | API | дела: список, отбор, добавление с проверкой полей, отметка, удаление, описание для OpenAPI | Linux, по HTTP |
| [`bot.yus`](bot.yus) | бот Telegram | список покупок для каждого чата | **только имитатор Telegram**, не настоящая служба |
| [`window.yus`](window.yus) | программа с окном | траты и их сумма, сохраняются до следующего запуска | Linux; интерфейс в Chromium, без самого окна |
| [`command.yus`](command.yus) | командная строка | самые большие файлы папки | Linux |
| [`base.yus`](base.yus) | база данных | книги и кто их взял (SQLite) | Linux |
| [`game.yus`](game.yus) | игра | ловить падающие звёзды | Chromium: программа сыграла до конца и начала заново |
| [`ai.yus`](ai.yus) | ИИ | письма покупателей: о чём и срочно ли | **только имитатор службы**: программа верно спрашивает и читает ответ, а что ответит модель, не проверялось |
| [`data.yus`](data.yus) | данные | файл CSV, наименьшее, наибольшее и среднее, картинка | Linux |
| [`background.yus`](background.yus) | фоновая работа | папка, файлы которой обрабатывают трое работников | Linux |
| [`phone.yus`](phone.yus) | телефон | сколько стаканов воды выпито сегодня | пакет для Android собран и прочитан, интерфейс работает в Chromium размером с телефон; **на телефоне не проверялась** |
| [`browser.yus`](browser.yus) | браузер | кто сколько платит, одна страница без сервера | Chromium |

Программы побольше: [`../reference_apps`](../reference_apps/README.md) (сайт, вход и учётные записи, магазин, API, бот, Mini App, чат), [`../large`](../large/README.md) (учёт торговой фирмы) и заготовки проектов: `yumiscript init --help`.

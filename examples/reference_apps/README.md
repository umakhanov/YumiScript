# YumiScript reference applications / Эталонные приложения YumiScript

*English first, русская версия ниже.*

## English

Complete programs in YumiScript: the program, its pages or its window, its data and its tests. Each one builds to native executables; those that keep data use SQLite (std.database), and every page and
window is made by YumiScript itself (std.ui).

| App | What it is | Tests (`tests/apps/`) |
|---|---|---|
| [`site/`](site/README.md) | responsive public website with a contact form | `test_ref_site.py` |
| [`aggregator/`](aggregator/README.md) | several AI models in one window: chat, pictures, films, credits, payment, a bot with the same database | `test_ref_aggregator.py` |
| [`landing/`](landing/README.md) | a landing page with movement, a 3D program inside and an order form | `test_motion.py` |
| [`webapp/`](webapp/README.md) | accounts, sessions and a task list (CRUD) | `test_ref_webapp.py` |
| [`shop/`](shop/README.md) | catalogue, cart, checkout with a local payment simulator, admin | `test_ref_shop.py` |
| [`booking/`](booking/README.md) | booking a visit: free times, a form, the page of the owner, a bot that reminds | `test_ref_booking.py` |
| [`bot_shop/`](bot_shop/README.md) | a shop in Telegram: goods, cart, payment by an imitator, the owner's page | `test_ref_bot_shop.py` |
| [`bricks/`](bricks/README.md) | a game with levels for the browser, a window and Android | `test_ref_programs.py` |
| [`expenses/`](expenses/README.md) | a program with a window: database, chart, CSV | `test_ref_programs.py` |
| [`sales_report/`](sales_report/README.md) | a command: a report from a big CSV file, with the same program in Python beside it | `test_ref_programs.py` |
| [`api/`](api/README.md) | REST API with OpenAPI, bearer tokens, validation | `test_ref_api.py` |

`common/` holds the two modules that four of the apps share; `booking/` is the one to read first: it needs nothing but itself. Soak test of the four older ones: `python3 tests/load/ref_soak.py --app all --minutes 10 --clients 50` (see `docs/stages/H8A_REPORT.md` for what was measured).

## Русский

Законченные программы на YumiScript: сама программа, её страницы или окно, данные и тесты. Каждая собирается в программы для системы; кто хранит данные, хранит их в SQLite (std.database), а страницы и
окна делает сам YumiScript (std.ui).

Таблица выше; в `common/` лежат два модуля, общих для четырёх приложений; `booking/` стоит прочесть первым, ему не нужно ничего, кроме себя. Длительный тест четырёх прежних: `python3 tests/load/ref_soak.py --app all --minutes 10 --clients 50` (что измерено - в `docs/stages/H8A_REPORT.md`).

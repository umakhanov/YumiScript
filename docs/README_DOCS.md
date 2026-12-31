# Какой документ открыть / Which document to open

Страница в двух частях: сначала по-русски, затем по-английски. Ссылки проверяет тест `tests/docs/test_links.py`: он падает, если ссылка ведёт в никуда или если учебник из папки не назван здесь.

## По-русски

### Выберите свой путь

| Я хочу | Откройте по порядку |
|---|---|
| **первый день**: понять, что такое программа | [FIRST_DAY_RU.md](FIRST_DAY_RU.md): 15 идей и пять программ; потом [EXERCISES.md](EXERCISES.md) |
| **первый сайт** | [Сайт за семь дней](course/ru/README.md), с нуля; правила коротко: [SITES_RU.md](SITES_RU.md); восемь готовых: [examples/sites](../examples/sites/README.md); потом [TUTORIAL_WEBAPP_RU.md](TUTORIAL_WEBAPP_RU.md): база, вход, API |
| **первый бот** | [TUTORIAL_RU.md](../TUTORIAL_RU.md), шаг 6 (проверка без токена), потом [TUTORIAL_BOT_RU.md](TUTORIAL_BOT_RU.md) |
| **первая игра** или окно | [TUTORIAL_UI_RU.md](TUTORIAL_UI_RU.md), потом готовые игры: `yumiscript init river --template game2d`, `--template game3d` |
| **перейти с** другого языка | [Python](LEARN_VS_PYTHON_RU.md), [JavaScript](FROM_JAVASCRIPT.md), [C#](FROM_CSHARP.md), [C++](FROM_CPP.md) |
| **редактор** с подсказками и отладкой | [GETTING_STARTED.md](GETTING_STARTED.md), «VS Code» |

### Что ещё есть для начала

| Что нужно | Откройте |
|---|---|
| Установить YumiScript на Linux (x86-64): две команды | [QUICKSTART.md](../QUICKSTART.md), подробно [GETTING_STARTED.md](GETTING_STARTED.md) (по-английски) |
| Программа каждого вида: сайт, API, бот, окно, команда, база, игра, ИИ, данные, фоновая работа, телефон, браузер | [examples/kinds](../examples/kinds/README.md) |
| Несколько дел сразу | [CONCURRENCY.md](../CONCURRENCY.md), сайт на нескольких ядрах: [WORKERS.md](../WORKERS.md) |
| Продавать в Telegram за звёзды, альбомы, видео | [STARS_AND_FILMS.md](STARS_AND_FILMS.md) |
| Фото: другой размер, текст на картинке, WebP | [PICTURES_RU.md](PICTURES_RU.md) |
| Вы хотите сделать на странице то, для чего берут JavaScript | [WITHOUT_JAVASCRIPT.md](WITHOUT_JAVASCRIPT.md) |
| Вы хотите знать, чего YumiScript не хватает против Python, C++, C# и JavaScript | [FEATURES_VS_RU.md](FEATURES_VS_RU.md); что дальше: [PROPOSALS_2_0.md](PROPOSALS_2_0.md), быстрый запуск |
| Вы хотите знать, что 1.0 обещает сохранить и как перейти с 0.6 | [COMPATIBILITY_1_0.md](COMPATIBILITY_1_0.md) |
| **Обзор с программами**: страница из готовых частей, вход и роли, бот с кнопками, 3D, игры | [OVERVIEW_RU.md](OVERVIEW_RU.md) |
| Написать и запустить первую программу | [QUICKSTART.md](../QUICKSTART.md) |
| Пошаговый учебник по языку | [TUTORIAL_RU.md](../TUTORIAL_RU.md) |
| Тексты, списки и словари: всё нужное на одной странице | [TEXT_LISTS_MAPS_RU.md](TEXT_LISTS_MAPS_RU.md) |
| Веб-приложение за час: база данных, вход с паролем, JSON API, тесты, HTTPS | [TUTORIAL_WEBAPP_RU.md](TUTORIAL_WEBAPP_RU.md) |
| Приложение с окном, кнопками и игрой: компьютер, браузер, Android | [TUTORIAL_UI_RU.md](TUTORIAL_UI_RU.md) |
| Красивая страница с анимацией | [MOTION_RU.md](MOTION_RU.md), `yumiscript init mypage --template landing` |
| Telegram-бот от «Привет, мир» до сервиса | [TUTORIAL_BOT_RU.md](TUTORIAL_BOT_RU.md) |
| Файлы, даты, CSV, HTML, диаграммы, архивы, шифрование, командная строка | [GUIDE_STD_RU.md](GUIDE_STD_RU.md) |
| Работать с чужими API: REST, файлы, события, WebSocket, GraphQL, gRPC | [GUIDE_API_RU.md](GUIDE_API_RU.md) |
| Программа с нейросетью: OpenAI, Anthropic, Gemini, Ollama, llama.cpp | [GUIDE_AI_RU.md](GUIDE_AI_RU.md) |
| Десять задач с проверенными решениями | [EXERCISES.md](EXERCISES.md) |
| Весь синтаксис на одной странице | [SYNTAX_REFERENCE.md](SYNTAX_REFERENCE.md) |

### Все учебники

- [FIRST_DAY_RU.md](FIRST_DAY_RU.md) и [FIRST_DAY_EN.md](FIRST_DAY_EN.md): язык первого дня. Каждый пример проверяет тест `tests/beginner/test_first_day.py`.
- [TUTORIAL_RU.md](../TUTORIAL_RU.md): обзор языка, 10 шагов, по-русски.
- [TUTORIAL_EN.md](TUTORIAL_EN.md): то же по-английски.
- [TEXT_LISTS_MAPS_RU.md](TEXT_LISTS_MAPS_RU.md) и [TEXT_LISTS_MAPS_EN.md](TEXT_LISTS_MAPS_EN.md): тексты, списки и словари.
- [TUTORIAL_WEBAPP_RU.md](TUTORIAL_WEBAPP_RU.md) и [TUTORIAL_WEBAPP_EN.md](TUTORIAL_WEBAPP_EN.md): веб-приложение за час. Каждую команду и каждый файл страницы проверяет тест `tests/docs/test_tutorial_webapp.py`.
- [TUTORIAL_UI_RU.md](TUTORIAL_UI_RU.md) и [TUTORIAL_UI_EN.md](TUTORIAL_UI_EN.md): приложение с интерфейсом и игра. Страницу проверяет тест `tests/docs/test_tutorial_ui.py`.
- [MOTION_RU.md](MOTION_RU.md) и [MOTION_EN.md](MOTION_EN.md): движение на странице, по одному примеру на эффект. Примеры собирает тест `tests/apps/test_motion.py`.
- [TUTORIAL_BOT_RU.md](TUTORIAL_BOT_RU.md): Telegram-бот.

### Готовые заготовки проектов

`yumiscript init ИМЯ --template ШАБЛОН` создаёт проект с тестами. В начале README каждого шаблона пять строк о том, как его запустить: [notes](../yumiscript_core/templates/notes/README.md) (заметки, SQLite), [website](../yumiscript_core/templates/website/README.md) (сайт), [api](../yumiscript_core/templates/api/README.md) (JSON API с токеном), [ui](../yumiscript_core/templates/ui/README.md) (приложение в браузере), [desktop](../yumiscript_core/templates/desktop/README.md) (программа с окном), [mobile](../yumiscript_core/templates/mobile/README.md) (приложение для Android), [game2d](../yumiscript_core/templates/game2d/README.md) (2D-игра), [game3d](../yumiscript_core/templates/game3d/README.md) (3D-игра), [landing](../yumiscript_core/templates/landing/README.md) (страница с анимацией), [game](../yumiscript_core/templates/game/README.md) (игра в браузере), [automation](../yumiscript_core/templates/automation/README.md) (разовое задание), [ai](../yumiscript_core/templates/ai/README.md) (чат-клиент), [telegram](../yumiscript_core/templates/telegram/README.md), [fullstack](../yumiscript_core/templates/fullstack/README.md), [miniapp](../yumiscript_core/templates/miniapp/README.md), [platform](../yumiscript_core/templates/platform/README.md).

### Если что-то не работает

- Сообщение об ошибке называет файл и строку. В терминале под ним может стоять строка `Подсказка:` (`Hint:`) с вероятной причиной; язык берётся из `YUMI_LANG` (`ru` или `en`), без неё из системы. `YUMI_HINTS=0` отключает подсказки. Подробности: [GETTING_STARTED.md](GETTING_STARTED.md), раздел 5.
- Хотите помочь? Набор для тех, кто пробует YumiScript впервые: [kits/beginners](../kits/beginners/README_RU.md).
- `yumiscript doctor` показывает, что найдено: помощники и системные программы `sqlite3` и `openssl`.
- Известные ограничения: [KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md).

### Справочники

| Что нужно | Откройте |
|---|---|
| Функции стандартной библиотеки | [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md) |
| Точные правила языка | [LANGUAGE_SPEC.md](../LANGUAGE_SPEC.md) |
| Пакеты и `yumiscript.toml` | [PACKAGE_MANAGER.md](../PACKAGE_MANAGER.md) |
| Команды: что есть в Python-версии и в нативных инструментах | [CLI_PARITY.md](CLI_PARITY.md) |
| Запуск в фоне и выкладка | [DEPLOYMENT.md](../DEPLOYMENT.md) |
| Безопасность | [SECURITY.md](../SECURITY.md) |
| Как запускать тесты проекта | [TESTING.md](TESTING.md) |
| На чём работает YumiScript | [PLATFORMS.md](PLATFORMS.md) |
| Что изменилось | [CHANGELOG.md](../CHANGELOG.md), [RELEASE_NOTES_1.0.0.md](../RELEASE_NOTES_1.0.0.md) |
| Как устроены компилятор и виртуальная машина | [ARCHITECTURE.md](../ARCHITECTURE.md), [COMPILER.md](../COMPILER.md), [VIRTUAL_MACHINE.md](../VIRTUAL_MACHINE.md), [BUILD_ON_YUMISCRIPT.md](BUILD_ON_YUMISCRIPT.md) |
| Участие в разработке | [CONTRIBUTING.md](../CONTRIBUTING.md) |

### Страницы старых версий

Они остались в рабочих заметках проекта и описывают то, чего сейчас так не делают. [IPHONE_SSH_RU.md](IPHONE_SSH_RU.md): iPhone как окно к Mac или серверу, не проверялось на настоящем телефоне.

## In English

### Choose your way

| I want | Open in this order |
|---|---|
| **the first day**: what a program is | [FIRST_DAY_EN.md](FIRST_DAY_EN.md): 15 ideas and five programs; then [EXERCISES.md](EXERCISES.md) |
| **the first site** | [A site in seven days](course/en/README.md), from nothing; the rules in short: [SITES_EN.md](SITES_EN.md); eight that are ready: [examples/sites](../examples/sites/README.md); then [TUTORIAL_WEBAPP_EN.md](TUTORIAL_WEBAPP_EN.md) |
| **the first bot** | [the template](../yumiscript_core/templates/telegram/README.md), tried without a token; more in [TUTORIAL_BOT_RU.md](TUTORIAL_BOT_RU.md) (Russian) |
| **the first game** or a window | [TUTORIAL_UI_EN.md](TUTORIAL_UI_EN.md), then the finished games: `yumiscript init river --template game2d`, `--template game3d` |
| **to come from** another language | [Python](LEARN_VS_PYTHON_RU.md) (Russian), [JavaScript](FROM_JAVASCRIPT.md), [C#](FROM_CSHARP.md), [C++](FROM_CPP.md) |
| **an editor** with hints and a debugger | [GETTING_STARTED.md](GETTING_STARTED.md), "VS Code" |

### What else there is to begin with

| What you need | Open |
|---|---|
| Install YumiScript on Linux (x86-64, no Python) | [GETTING_STARTED.md](GETTING_STARTED.md) |
| One program of every kind: site, API, bot, window, command, database, game, AI, data, background work, phone, browser | [examples/kinds](../examples/kinds/README.md) |
| Sell for Telegram Stars, albums, films | [STARS_AND_FILMS.md](STARS_AND_FILMS.md) |
| What people take JavaScript for, in YumiScript | [WITHOUT_JAVASCRIPT.md](WITHOUT_JAVASCRIPT.md) |
| What YumiScript lacks beside Python, C++, C# and JavaScript | [FEATURES_VS_RU.md](FEATURES_VS_RU.md) (Russian) |
| Try YumiScript for the first time and help with it | [kits/beginners](../kits/beginners/README_EN.md) |
| A first program | [QUICKSTART.md](../QUICKSTART.md) (Russian) or [TUTORIAL_EN.md](TUTORIAL_EN.md), step 2 |
| A step-by-step tutorial of the language | [TUTORIAL_EN.md](TUTORIAL_EN.md) |
| Texts, lists and maps: everything on one page | [TEXT_LISTS_MAPS_EN.md](TEXT_LISTS_MAPS_EN.md) |
| A web application in an hour: database, password login, JSON API, tests, HTTPS | [TUTORIAL_WEBAPP_EN.md](TUTORIAL_WEBAPP_EN.md) |
| An application with a window, buttons and a game: computer, browser, Android | [TUTORIAL_UI_EN.md](TUTORIAL_UI_EN.md) |
| Photographs: another size, words on a picture, WebP | [PICTURES_EN.md](PICTURES_EN.md) |
| Login with Google, Apple, Telegram | [LOGIN_EN.md](LOGIN_EN.md) |
| A beautiful page with movement | [MOTION_EN.md](MOTION_EN.md), `yumiscript init mypage --template landing` |
| A Telegram bot, from "Hello, world" to a service | [TUTORIAL_BOT_RU.md](TUTORIAL_BOT_RU.md) (Russian) |
| Files, dates, CSV, HTML, charts, archives, encryption, command line (in Russian) | [GUIDE_STD_RU.md](GUIDE_STD_RU.md) |
| Use other people's APIs: REST, files, events, WebSocket, GraphQL, gRPC | [GUIDE_API_EN.md](GUIDE_API_EN.md) |
| A program with a language model: OpenAI, Anthropic, Gemini, Ollama, llama.cpp | [GUIDE_AI_EN.md](GUIDE_AI_EN.md) |
| Ten exercises with checked solutions | [EXERCISES.md](EXERCISES.md) |
| The whole syntax on one page | [SYNTAX_REFERENCE.md](SYNTAX_REFERENCE.md) |

### All tutorials

- [TUTORIAL_EN.md](TUTORIAL_EN.md): a tour of the language in 7 steps (Russian: [TUTORIAL_RU.md](../TUTORIAL_RU.md)).
- [TEXT_LISTS_MAPS_EN.md](TEXT_LISTS_MAPS_EN.md) (Russian: [TEXT_LISTS_MAPS_RU.md](TEXT_LISTS_MAPS_RU.md)): texts, lists and maps.
- [TUTORIAL_WEBAPP_EN.md](TUTORIAL_WEBAPP_EN.md) (Russian: [TUTORIAL_WEBAPP_RU.md](TUTORIAL_WEBAPP_RU.md)): a web application in an hour. Every command and every file of the page is run by the test `tests/docs/test_tutorial_webapp.py`.
- [TUTORIAL_UI_EN.md](TUTORIAL_UI_EN.md) (Russian: [TUTORIAL_UI_RU.md](TUTORIAL_UI_RU.md)): an application with an interface and a game. The page is run by the test `tests/docs/test_tutorial_ui.py`.
- [TUTORIAL_BOT_RU.md](TUTORIAL_BOT_RU.md): a Telegram bot (Russian only).

### Project templates

`yumiscript init NAME --template TEMPLATE` creates a project with tests. Every template README opens with five lines on how to run it: [notes](../yumiscript_core/templates/notes/README.md), [website](../yumiscript_core/templates/website/README.md), [api](../yumiscript_core/templates/api/README.md), [ui](../yumiscript_core/templates/ui/README.md), [desktop](../yumiscript_core/templates/desktop/README.md), [mobile](../yumiscript_core/templates/mobile/README.md), [game2d](../yumiscript_core/templates/game2d/README.md), [game3d](../yumiscript_core/templates/game3d/README.md), [landing](../yumiscript_core/templates/landing/README.md), [game](../yumiscript_core/templates/game/README.md), [automation](../yumiscript_core/templates/automation/README.md), [ai](../yumiscript_core/templates/ai/README.md), [telegram](../yumiscript_core/templates/telegram/README.md), [fullstack](../yumiscript_core/templates/fullstack/README.md), [miniapp](../yumiscript_core/templates/miniapp/README.md), [platform](../yumiscript_core/templates/platform/README.md).

### When something does not work

- An error message names the file and the line. In a terminal a `Hint:` line under it may name the likely cause; the language comes from `YUMI_LANG` (`ru` or `en`), without it from the system. `YUMI_HINTS=0` switches the hints off. Details: [GETTING_STARTED.md](GETTING_STARTED.md), section 5.
- `yumiscript doctor` shows what was found: the helpers and the system programs `sqlite3` and `openssl`.
- Known limits: [KNOWN_LIMITATIONS.md](../KNOWN_LIMITATIONS.md) (Russian).

### Reference

| What you need | Open |
|---|---|
| The functions of the standard library | [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md) |
| The exact rules of the language | [LANGUAGE_SPEC.md](../LANGUAGE_SPEC.md) |
| Packages and `yumiscript.toml` | [PACKAGE_MANAGER.md](../PACKAGE_MANAGER.md) |
| Commands: the Python version against the native tools | [CLI_PARITY.md](CLI_PARITY.md) |
| Running in the background, deployment | [DEPLOYMENT.md](../DEPLOYMENT.md) |
| Security | [SECURITY.md](../SECURITY.md) |
| Running the tests of the project | [TESTING.md](TESTING.md) |
| What YumiScript runs on | [PLATFORMS.md](PLATFORMS.md) |
| **An overview with programs**: a page out of ready sections, sign-in and roles, bots with buttons, 3D, games | [OVERVIEW_EN.md](OVERVIEW_EN.md) |
| What changed | [CHANGELOG.md](../CHANGELOG.md), [RELEASE_NOTES_1.0.0.md](../RELEASE_NOTES_1.0.0.md) |
| How the compiler and the virtual machine work | [ARCHITECTURE.md](../ARCHITECTURE.md), [COMPILER.md](../COMPILER.md), [VIRTUAL_MACHINE.md](../VIRTUAL_MACHINE.md), [BUILD_ON_YUMISCRIPT.md](BUILD_ON_YUMISCRIPT.md) |
| Taking part in the development | [CONTRIBUTING.md](../CONTRIBUTING.md) |

### Pages of older versions

They stayed in the project notes and describe what is not done this way any more. [IPHONE_SSH_RU.md](IPHONE_SSH_RU.md): an iPhone as a window to a Mac or a server; not tried on a real phone.

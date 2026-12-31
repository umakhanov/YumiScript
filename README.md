# YumiScript

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg"><img src="docs/images/logo-light.svg" alt="YumiScript" width="360"></picture>

**[Learn, try it in the browser, read the documentation](https://umkh7.com/YumiScript/)**: the official site, in English and [Russian](https://umkh7.com/YumiScript/ru/).

A programming language for sites, bots, games, windows and scripts. Short to write, checked before it starts, and what
such programs need is already inside. Files end in `.yus`. *По-русски: [ниже](#yumiscript-по-русски).*

![A guest book, a 2D game and a 3D game, each written in YumiScript](docs/images/first.webp)

The guest book on the left, whole:

```yumiscript native
var notes = []

web.get("/", fn() => page("Guest book") {
    title("Guest book")
    form("/add") {
        field("Your words", name = "words")
        submit("Add")
    }
    list(notes)
})

web.post("/add", fn(words) {
    if words != "" { notes.add(words) }
    return web.redirect("/")
})

web.run(8000)
```

No HTML, no JavaScript, no packages to install. A course of seven days for people who never programmed: [in Russian](docs/course/ru/README.md).
A hundred small tasks beside Python, counted: [docs/TASKS_100.md](docs/TASKS_100.md).

![Two sites written in YumiScript: the page of an invented lamp and a chat with several models](docs/images/sites.webp)

Pages with movement need no other language either: living light behind the words, texts that write themselves, 3D, galleries ([how](docs/MOTION_EN.md)).
Both sites are in this repository, whole: a [landing page](examples/reference_apps/landing/README.md) and an
[AI chat](examples/reference_apps/aggregator/README.md) with credits, pictures, films and a Telegram bot, tried with imitations of the paid services.

The games in the first picture: `yumiscript init river --template game2d`, `cd river`, `yumiscript run`
(on Linux a window needs Chrome, Chromium, Edge or the package `libwebkit2gtk-4.1-0`).

> **Status: 1.0.0, stable.** A program that runs with 1.0 runs with every 1.x ([what is promised](docs/COMPATIBILITY_1_0.md), in Russian).
> Tested on Linux x86-64, on macOS 26 (Apple processors, 102 checks; earlier files also on macOS 15.8 and 27.2) and on Windows Server 2025 (88 checks). Tell us how it went: [Issues](https://github.com/umakhanov/YumiScript/issues).

## Start

Download the archive for your system from the [release page](https://github.com/umakhanov/YumiScript/releases).

**Linux x86-64**

```sh
tar xzf yumiscript-1.0.0-linux-x86_64.tar.gz
./yumiscript-1.0.0/yumiscript run yumiscript-1.0.0/examples/first_day/4_site.yus
```

After a few seconds the address appears; http://127.0.0.1:8000 shows the guest book.

**macOS, Apple processor.** In the Terminal, not with a double click:

```sh
cd ~/Downloads; xattr -c yumiscript-1.0.0-macos-arm64.tar.gz; tar xzf yumiscript-1.0.0-macos-arm64.tar.gz
./yumiscript-1.0.0/yumiscript run yumiscript-1.0.0/first.yus
```

**Windows 10 and 11, x86-64.** Right button on the ZIP, "Extract All", open the folder, double click `start.cmd`, write
`yumiscript run first.yus`.

Nothing is installed: to remove YumiScript, delete the folder. Databases need the program `sqlite3`, addresses with `https://`
and bots need `openssl` 3; `yumiscript doctor` says what is missing. Every release is signed: [how to check](RELEASE_VERIFICATION.md).

## What you get

- **Mistakes are found before the start.** `yumiscript check` names a misspelled field, a missing argument, a forgotten `return`,
  a value that may be `null`. Types are optional. Hints come in English and Russian.
- **Short programs.** In 31 pairs of programs with the same behaviour the median YumiScript program has 38 % fewer lines and 13 %
  fewer words and signs than the Python one. One author wrote both sides ([results](benchmarks/pairs/RESULTS.md), in Russian).
- **A program of its own.** `yumiscript build site.yus -o site` makes one executable; `--target=x86_64-windows` makes it for
  another system. The same source can run in a browser and as an Android package.
- **Speed of built programs.** 30 small tasks: from level with Python 3.13 (adding very long integers) to 70 times faster;
  beside C++ (g++ -O2) from half of the time to 3 times as long ([numbers](docs/PERFORMANCE.md)). `yumiscript run`
  builds the program too before it starts: a small one begins after about 0.01 s, a small site after 1.2 s.
- **The library.** Whole pages out of ready sections, sign-in and roles, sites and HTTPS, WebSocket, REST, GraphQL and gRPC, SQLite and PostgreSQL, Telegram bots, AI services,
  charts, 2D and 3D drawing, archives, passwords, work on all cores ([all of it](STANDARD_LIBRARY.md)).
- **One command.** `run`, `build`, `check`, `test`, `fmt`, `debug`, `profile`, a package manager, 15 project templates, an
  extension for VS Code.

**What it does not have.** Few people have used it, and there is no public store of packages yet. No build for the iPhone. Whether it is easier
for beginners has not been measured with people yet. More: [known limits](KNOWN_LIMITATIONS.md) and
[108 features beside Python, C++, C# and JavaScript](docs/FEATURES_VS_RU.md), 20 of them missing (both in Russian).

## Where to go

| You want | Open |
|---|---|
| Your first day | [FIRST_DAY_EN](docs/FIRST_DAY_EN.md) |
| One short program of every kind | [examples/kinds](examples/kinds/README.md) |
| You know JavaScript, C# or C++ | [JavaScript](docs/FROM_JAVASCRIPT.md), [C#](docs/FROM_CSHARP.md), [C++](docs/FROM_CPP.md) |
| A web application in an hour | [TUTORIAL_WEBAPP_EN](docs/TUTORIAL_WEBAPP_EN.md) |
| Windows and games | [TUTORIAL_UI_EN](docs/TUTORIAL_UI_EN.md) |
| All documents | [README_DOCS](docs/README_DOCS.md) |
| An overview, with programs | [OVERVIEW_EN](docs/OVERVIEW_EN.md) |
| What changed | [RELEASE_NOTES_1.0.0](RELEASE_NOTES_1.0.0.md) |

## How it is made

The compiler, the virtual machine, the library and the tools are written in YumiScript ([selfhost](selfhost/README.md)). The compiler builds itself
to the same bytes and needs no Python, Rust, C compiler or linker. GitHub does not know `.yus` yet, so its language bar shows
the first implementation in Python (`yumiscript_core/`), a virtual machine in Rust and the tests, which check YumiScript against them.

[Contributing](CONTRIBUTING.md) (Developer Certificate of Origin) · [Governance](GOVERNANCE.md) ·
[Security reports](SECURITY.md): **Security** → **Report a vulnerability**, not an issue

## Author and license

**YumiScript Programming Language** — Founder & Project Lead: **Alzhanbek Umakhanov** · Established 2026 ·
[Authors](AUTHORS) · [The name "YumiScript"](TRADEMARK_POLICY.md) · Official repository: https://github.com/umakhanov/YumiScript

Programs you write in YumiScript can be distributed under any terms: runtime, standard library, templates and examples are under
the Apache License 2.0. The compiler and the tools are under the GNU GPL v3 with attribution terms. Details:
[LICENSING](LICENSING.md), `LICENSE`, `LICENSE-APACHE-2.0`, `governance/ADDITIONAL_TERMS.md`, `NOTICE`, `THIRD_PARTY_NOTICES.md`.

---

# YumiScript (по-русски)

**[Учиться, попробовать прямо в браузере, прочитать документацию](https://umkh7.com/YumiScript/ru/)**: официальный сайт.

Язык программирования для сайтов, ботов, игр, окон и скриптов. Коротко пишется, проверяется до запуска, а всё, что нужно
таким программам, уже внутри. Файлы — `.yus`. Гостевая книга с картинки написана целиком вверху страницы: без HTML,
JavaScript и установки пакетов. Страницы с движением и 3D тоже пишутся только на YumiScript ([как](docs/MOTION_RU.md)): оба сайта
со второй картинки лежат в этом репозитории целиком, это [страница лампы](examples/reference_apps/landing/README.md) и [чат с ИИ](examples/reference_apps/aggregator/README.md)
с кредитами, картинками, видео и ботом. Платные службы в нём проверены на имитаторах.

Никогда не программировали? [Сайт за семь дней](docs/course/ru/README.md): курс с нуля.

> **Статус: 1.0.0, стабильный выпуск.** Программа, которая работает в 1.0, работает во всех 1.x ([что обещано](docs/COMPATIBILITY_1_0.md)). Проверено на Linux
> x86-64, на macOS 26 (процессоры Apple, 102 проверки; прежние файлы и на macOS 15.8 и 27.2) и на Windows Server 2025 (88 проверок).
> Расскажите, как прошло: [Issues](https://github.com/umakhanov/YumiScript/issues), можно по-русски.

**Начать.** Скачайте архив для своей системы со [страницы выпусков](https://github.com/umakhanov/YumiScript/releases).

- **Linux:** `tar xzf yumiscript-1.0.0-linux-x86_64.tar.gz`, потом `./yumiscript-1.0.0/yumiscript run yumiscript-1.0.0/examples/first_day/4_site.yus` и откройте http://127.0.0.1:8000.
- **Mac с процессором Apple**, в Терминале: `cd ~/Downloads; xattr -c yumiscript-1.0.0-macos-arm64.tar.gz; tar xzf yumiscript-1.0.0-macos-arm64.tar.gz`, потом `./yumiscript-1.0.0/yumiscript run yumiscript-1.0.0/first.yus`.
- **Windows 10 и 11:** правой кнопкой по ZIP, «Извлечь все», в папке двойное нажатие на `start.cmd`, потом `yumiscript run first.yus`.

Ничего не устанавливается: чтобы удалить YumiScript, удалите папку. В архиве лежит `README.txt` на русском.

**Что вы получаете**

- `yumiscript check` находит ошибки до запуска: опечатку в поле, забытый `return`, возможный `null`. Подсказки по-русски.
- На 31 паре одинаковых программ медиана: на 38 % меньше строк и на 13 % меньше слов и знаков, чем на Python. Обе стороны писал один автор ([результаты](benchmarks/pairs/RESULTS.md)).
- `yumiscript build` делает отдельную программу для Linux, Windows или macOS. Тот же код может работать в браузере и на Android.
- Собранные программы на 30 маленьких задачах: от равной скорости с Python 3.13 до 70 раз быстрее, рядом с C++ (g++ -O2) от вдвое быстрее до втрое медленнее ([числа](docs/PERFORMANCE.md)). `yumiscript run` тоже сначала собирает программу: маленькая начинает работать примерно через 0,01 с, небольшой сайт через 1,2 с.
- Сайты и HTTPS, SQLite и PostgreSQL, Telegram-боты, ИИ-сервисы, графики, 2D и 3D, работа на всех ядрах, 15 шаблонов проектов.

**Чего нет.** Языком пока пользовались немногие, общего хранилища пакетов ещё нет, для iPhone сборки нет, проще ли он новичкам, на людях
ещё не измерено. Подробно: [ограничения](KNOWN_LIMITATIONS.md) и [108 возможностей рядом с Python, C++, C# и JavaScript](docs/FEATURES_VS_RU.md), из них 20 нет (3 намеренно).

**Куда дальше:** [первый день](docs/FIRST_DAY_RU.md) · [по программе каждого вида](examples/kinds/README.md) ·
[сравнение с Python](docs/LEARN_VS_PYTHON_RU.md) · [веб-приложение за час](docs/TUTORIAL_WEBAPP_RU.md) ·
[бот](docs/TUTORIAL_BOT_RU.md) · [окна и игры](docs/TUTORIAL_UI_RU.md) · [все документы](docs/README_DOCS.md)

**Автор и лицензия.** Основатель и руководитель проекта — **Alzhanbek Umakhanov**, 2026. Программы на YumiScript можно
распространять на любых условиях: runtime, библиотека, шаблоны и примеры — Apache 2.0; компилятор и инструменты — GNU GPL v3 с
условиями об атрибуции ([LICENSING](LICENSING.md)). Уязвимости — через **Security** → **Report a vulnerability**.

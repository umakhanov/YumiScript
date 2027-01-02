# YumiScript 1.0.0 — the first official release

*YumiScript Programming Language — founded by Alzhanbek Umakhanov (2026). Official release of the YumiScript project.*

**Learn it and try it in the browser:** [the official site](https://umkh7.com/YumiScript/), in English and Russian.

**Status: stable.** Archives for Linux x86-64, macOS on Apple processors and Windows x86-64. Tested on Linux x86-64 with the whole set of tests and two hours of load, on macOS 26 with 102 checks, on Windows Server 2025 with 88, on Ubuntu 22.04 and 24.04 with 36; programs for Linux on ARM64 on a real processor, for Android in an emulator (14 and 15). What was not tested: [report](reports/RELEASE_READINESS_1.0.0.md).

## The promise

A program that runs with 1.0 runs with every 1.x and does the same. What that covers, what it does not and how something is replaced: [COMPATIBILITY_1_0](docs/COMPATIBILITY_1_0.md) (in Russian).
The list of public names with their arguments: [PUBLIC_NAMES](docs/PUBLIC_NAMES.txt); a test fails when one disappears.

## These files take the place of the first ones

The first files with the number 1.0.0 were on this page for less than two days (from 30 December 2026). They are gone: this is the only 1.0.0. The language is simpler now, and faults are repaired. **Whoever has the old files: load these, and build sites with a database anew**, because a request that ran out of time inside of `database.atomic` could make later visitors lose what they had saved (SEC-57). `SHA256SUMS` tells the files apart.

While the language was made it was called Mantos; `migrate-name` changes a project from that time. 0.4 to 0.9 were internal: [CHANGELOG](CHANGELOG.md), and faults of security one by one in the [SECURITY_AUDIT_REPORT](docs/security/SECURITY_AUDIT_REPORT.md). The search was done by the authors; nobody from outside has looked at the language yet.

## A site is written the way it looks

```yumiscript check
web.get("/", fn() => page("Tea") {
    title("Tea")
    card(padding = 24, hover = "lift", appear = "up") {
        text("Hot and strong.")
        button("The menu", "/menu")
    }
})
web.run()
```

- **Parts in braces**, one on each line, without commas, brackets in brackets or `ui.` ([0035](docs/yep/YEP-0035-parts-in-braces.md)).
- **Looks and movement by name**: `card(padding = 24, tilt = 8, hover = "lift")` ([0038](docs/yep/YEP-0038-looks-by-name.md)).
- **A site without ceremony**: `web.get("/", …)` and `web.run()`; `web.app()` only for several sites.
- **`yumiscript dev main.yus`**: the page renews itself when the file is saved; `--phone` opens it on a phone in the same Wi-Fi.
- **[A site in seven days](docs/course/en/README.md)**, a course for people who never programmed, and [eight sites](examples/sites/README.md) to begin with. Whether seven days are enough is not known yet: nobody outside the project has gone through it.

## What is in it

### The newest

- A new list by a loop: `[for x in xs { x * 2 }]`, with `if` and everything else inside ([0036](docs/yep/YEP-0036-lists-by-loops.md)).
- A function that is one value: `fn area(a, b) => a * b` ([0037](docs/yep/YEP-0037-short-functions.md)).
- Pairs: `for (name, price) in goods`, `let (a, b) = point` ([0039](docs/yep/YEP-0039-pairs-in-loops.md)).
- `text.reverse()`, `text.count("a")`, `xs.count(1)`.
- Large and small numbers: `1_000_000`, `3e8` ([0040](docs/yep/YEP-0040-large-and-small-numbers.md)); angles, distances and powers in `std.math`.
- While you work on a site, an error of a page shows the line and an advice in the terminal, and with `yumiscript dev` in the browser too. A visitor of a built site never sees it.
- Advice for all new forms, in English and Russian; sixteen more for pages.
- **A page out of ready sections, `std.site`**: a title, reasons, steps, prices, voices, questions, one line each. Seven looks; the phone and the movement are taken care of.
- **Sign-in, roles and the page of the owner, `std.accounts`**: registration, sign-in, closed parts of a site, a page where the owner changes the tables of the database.
- **Telegram**: buttons with a value, lists by pages, polls, `@bot words` in any chat, groups, mailings that remember who has had them, reminders, answers that grow, one word for every refusal.
- **Databases**: search without regard to capital letters, pages, sums, adding in place, rows in the place of numbers.
- **An API for other programs**: keys, limits, errors as JSON; several processes with `web.run(app, workers = 4)`; bytes over WebSocket.
- **3D on pages and in games**: models from Blender (`.glb`), soft shadows, reflections, cylinders, cones and rings.
- **Pages that move**: charts, pictures that fly to the next page, a row that passes sideways, lines that draw themselves.
- **Games**: a level out of rows of text, movement that stops at walls, a camera, sparks, sounds without files, buttons for fingers, gamepads.
- **Time zones by name and jobs by the clock.**

### Shorter

- The library needs no `import`. Texts, lists and maps have methods: `s.upper()`, `xs.add(x)`, `m.get(k, 0)`. `f"${price * 2:.2f}"`, `for i, x in xs`, `x in xs`, `+=`, `xs[1:3]`, `if` as a value, `a, b = b, a`, `0 < x < 10`, `7 div 2`.
- `user?.name`, `value ?? other`, `a + b` for maps, `for color in Color`.
- `web.get(app, "/books/:id", fn(id: int) => books[id])`: the data of a request are the parameters of the function; a class can be the body.

### Classes and `match`

- `case Circle` fits an object of the class; several values and a condition: `case 1, 2 { }`, `case int if n > 10 { }`. `v is User`, `super.hello()`, fields in the body of a class; a `struct` is a value.
- A text over several lines: `f"""…"""` with values inside, for HTML, SQL and letters; the indentation of the program is no part of it. Bits: `math.bit_and` and five more. `files.remove_tree(folder)`.
- Objects in JSON: `json.encode(user)`, `json.parse(text, User)`. Types of other files.

### Mistakes are found before the start

- `yumiscript check` looks at the whole project: a misspelled field, a forgotten `return`, `null` without a question, a wrong type. Hints for the usual mistakes, in English and Russian. On 50 new beginner mistakes the first look gave good advice for 19; the advice for the others was written after that.
- An error names the chain of calls. `yumiscript debug` takes sites and databases too, `yumiscript fix` rewrites older ways, `yumiscript test` finds the tests. An extension for VS Code.

### One language for more

- Windows, pages and games without JavaScript: `std.ui`, `std.draw`; the same program in a window, in a browser and as an Android package.
- **Beautiful pages without another language**: blocks that appear while scrolling, texts by letters, living backgrounds, 3D behind the text, galleries, tilt, page changes: [MOTION_EN](docs/MOTION_EN.md). A whole landing page: `yumiscript init mypage --template landing`.
- **What people take JavaScript for**: tabs, sorting, dragging, upload with progress, camera, voice, maps, an editor, offline use, messages when the site is closed; what does not go yet stands there too: [WITHOUT_JAVASCRIPT](docs/WITHOUT_JAVASCRIPT.md). Tables of a database without `.sql` files.
- **Telegram Stars** counted exactly once, albums, films with ffmpeg ([STARS_AND_FILMS](docs/STARS_AND_FILMS.md)); photographs on the server ([PICTURES_EN](docs/PICTURES_EN.md)); login with Google, Telegram and Apple ([LOGIN_EN](docs/LOGIN_EN.md)); QR codes.
- **A bot answers sixteen chats at once**, a long answer goes in parts, `html = true` for marks, errors in the words of Telegram. `database.backup` copies a database while the site writes. `"dark": true` gives a site a dark look.
- An AI chat with credits, payment, pictures, films and a bot, all in YumiScript: `examples/reference_apps/aggregator`.
- `std.api`, `std.grpc`, `std.email`, `std.html`, `std.chart`, `std.archive`, `std.secrets`, `std.clib`, `parallel.map`; `std.ai` for OpenAI, Anthropic, Gemini, Ollama and llama.cpp. HTTPS, up to 7680 connections, a pool for PostgreSQL.
- One short program of every kind, each one built and used by a test: [examples/kinds](examples/kinds/README.md).

### Speed

- **Sites**: `GET /health` 21,924 answers a second from one process (FastAPI 9,216, Flask 3,821). A row by its key 7,968 (FastAPI 7,200), twenty rows 5,293 (4,609), a new row 4,945 (FastAPI is a little ahead with 5,080).
- **61 small tasks** beside Python 3.13: 51 take less time, 8 at most about a tenth longer. Python is still faster with a file written and read as bytes (2.7 times) and a single Base64 (2.3 times), both under about a millisecond. Every task stands in [PERFORMANCE](docs/PERFORMANCE.md).
- **30 small tasks** on a quiet Linux x86-64 machine: a built program is as fast as Python 3.13 in the worst one (sums of very long whole numbers) and up to 70 times faster in the best. Beside C++ (`g++ -O2`, 24 of the tasks) it takes from half of the time to 3 times as long, in half of them at most 1.7 times.
- **Everyday work with data**, processor time beside Python 3.13:

  | Work | YumiScript, s | Python, s |
  |---|---|---|
  | CSV: 200,000 rows, sums, a page | 0.30 | 0.55 |
  | JSON: read 21 MB, add up, write | 1.33 | 2.23 |
  | a log of a million lines with `regex` | 0.95 | 0.97 |
  | sort and group a million objects | 0.57 | 3.36 |
  | replace, search and split 50 MB of text | 0.83 | 1.46 |
  | SQLite, by the clock: 100,000 rows as one list | 0.83 | 0.29 |
  | SQLite, by the clock: 100,000 inserts one by one, 20,000 reads | 1.68 | 0.40 |
  | SQLite, by the clock: read 100,000 rows of three values | 0.18 | 0.12 |

- **`https://` addresses and bots work on a new Mac and a new Windows** without installing anything: the archives for them bring the program `openssl` 3.5.10, built from the source of OpenSSL.
- **`yumiscript run` builds the program and starts it**: `print(1)` takes about 0.01 s in all, as Python does, and a loop of a million rounds 0.015 s (Python 0.1 s). A small site starts after 1.2 s.
- These are small tasks by the authors of the language; your program may behave differently. Tables, conditions and how to repeat them: [PERFORMANCE](docs/PERFORMANCE.md).

## Programs of 0.6

All 221 examples, templates and libraries of the internal 0.6.2 were built and run with both versions: 212 do the same, 1 prints one more line in its error (who called), 5 were left out (they use up the memory or the stack), 3 were refused by 0.6.2 too. After `yumiscript fix --write` 213 do the same.

| Written before | Now | What to do |
|---|---|---|
| `a == b == c`, `a < b < c` compared `true` or `false` with `c` | asks for both comparisons | brackets when the old meaning was wanted: `(a == b) == c` |
| `f"${price}"` printed the signs | puts the value in | write `$$` for a `$` |
| `Point(1, 2) == Point(1, 2)` of a `struct` was false, it printed `<Point>` | compares the fields, prints `Point(1, 2)` | use a `class` when every object must be its own |
| `case Circle` never fitted | fits the objects of the class | look at the branches that never ran |
| `half(5)` for a parameter `float` was an error | taken as `5.0` | `v is float` asks for the kind |
| a wrong value in an item of `var xs: list[int]` passed in a built program | is an error | correct the value or the type |
| `try { v.get(0) } catch` told a builder from a list | lists and maps have `get` | ask for `v.len()` |
| a client read `message` of an answer 500 | it is not there | read `request_id` and look into the log |
| `database.find(db, "goods", {"price": [">", 5]})` | an error with advice | `database.more(5)`, `yumiscript fix --write` writes it |
| `return {"web_response": …}` or a part of a page as a plain map | is only data | use `web.page`, `web.text`, `ui.…` |
| a missing key from the address answered 500 | 404 | nothing |
| a function `test_...` that nobody calls did nothing | `yumiscript test` runs it | rename a helper that is no test |
| `string.upper(s)`, `web.route`, `sqlite.query` and other old names | work in every 1.x | `yumiscript check` names the new one, `yumiscript fix --write` writes it |

## Known issues (full list: `KNOWN_LIMITATIONS.md`)

- **SQLite, one row at a time, is 4 times slower than in Python** (about 14 microseconds for a query), because the database runs in a process of its own. Give many rows as one list: `database.insert(db, "people", rows)`. Without the library of SQLite in the system YumiScript uses the program `sqlite3`, and that is 30 times slower than Python; `yumiscript doctor` says which way works.
- **A site is built whole every time**, also by the first `yumiscript run`: 1.2 s for a small one, 2 to 4 s for the reference applications. A program without a site or a database takes a few hundredths of a second.
- No YAML in `yumiscript api generate`, no HTTP/2, no MySQL, MongoDB or Redis, no public package registry.
- Messengers, payments, sign-in with Google, Telegram and Apple, AI services, push services and mail were tested against imitations, not with real accounts. The cryptography for push messages and Apple is written in YumiScript and was checked by us only.

---

# YumiScript 1.0.0 (кратко по-русски)

**Обещание:** программа, которая работает в 1.0, будет работать во всех 1.x ([что именно обещано](docs/COMPATIBILITY_1_0.md)).
**Файлы заменены.** Первые файлы 1.0.0 лежали здесь меньше двух дней, вместо них вышли эти. У кого старые: скачайте снова и соберите сайты с базой заново (SEC-57).
**Сайт пишется так, как выглядит:** `page("Чай") { title("Чай") … }`. Курс [«Сайт за семь дней»](docs/course/ru/README.md) для тех, кто никогда не программировал; с настоящими новичками он ещё не проверен.
**Это первый официальный выпуск.** Пока язык делали, он назывался Mantos. Версии 0.4–0.9 были внутренними; все найденные в них ошибки безопасности исправлены, список открыт: [SECURITY_AUDIT_REPORT](docs/security/SECURITY_AUDIT_REPORT.md). Посторонние YumiScript не проверяли.
**Что внутри:** библиотека без `import`, действия у текстов и списков, `${…}` в тексте, `match` по классам, `user?.name`, `value ?? other`, объекты в JSON, проверка до запуска с подсказками по-русски, отладчик, сайты с анимацией и 3D без JavaScript, базы без SQL-файлов, оплата Telegram Stars, фото и видео, окна и игры, чужие API и ИИ, HTTPS. Полный список: [CHANGELOG](CHANGELOG.md).
**Скорость:** на 30 маленьких задачах собранная программа идёт от вровень с Python до 70 раз быстрее, рядом с C++ в худшей втрое дольше. CSV, JSON и сортировка быстрее Python.
**Что мешает:** SQLite по одной строке в 4 раза медленнее Python (вставляйте списком), сайт каждый раз собирается целиком: 1–4 секунды.
**Программы 0.6** работают: из 221 проверенной 212 дают то же самое, у одной в ошибке новая строка, остальные 8 сравнить нельзя. Что изменилось, показано в таблице выше.

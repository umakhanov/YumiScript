# YumiScript: пошаговый учебник для новичка

Всё ниже выполняется в Терминале (на Mac: Cmd+Пробел, слово «Терминал»). Права администратора не нужны. Пароли и токены в чат и в код не вставляйте: их задают переменными окружения.

## Шаг 1. Установка (2 минуты)
Скачайте архив для своей системы со страницы выпуска: `yumiscript-ВЕРСИЯ-linux-x86_64.tar.gz` или, для Mac с процессором Apple, `yumiscript-ВЕРСИЯ-macos-arm64.tar.gz` (подставьте его имя в первую строку, а перед ней выполните `xattr -c yumiscript-ВЕРСИЯ-macos-arm64.tar.gz`: это снимает пометку «скачано из интернета», с которой Mac останавливает программы). В Windows распакуйте `yumiscript-ВЕРСИЯ-windows-x86_64.zip`, запустите `start.cmd` и продолжайте с шага 2 в его окне.

```sh
tar xzf yumiscript-*-linux-x86_64.tar.gz
cd yumiscript-*/ && export PATH="$PWD:$PATH" && cd ..
yumiscript version
```

```text
YumiScript [VERSION] (self-hosted: YumiScript command line, compiler and VM)
```

Вторая строка говорит терминалу, где лежит `yumiscript`, пока открыто это окно. Чтобы так было всегда: [QUICKSTART.md](QUICKSTART.md), шаг 1. Больше ничего ставить не надо. Для баз SQLite нужна системная программа `sqlite3` (3.35 или новее), для `https://` и ботов `openssl` (3.0 или новее): `yumiscript doctor` скажет, чего не хватает. Собрать инструменты самому и настроить редактор VS Code: `docs/GETTING_STARTED.md`.

## Шаг 2. Первая программа
Все проекты этого учебника лежат рядом, в папке `work`. Каждый шаг начинается с неё, поэтому шаги можно делать в любом порядке.

```sh
mkdir -p ~/work && cd ~/work
yumiscript init hello
cd hello
yumiscript run
yumiscript test
```

```text
/home/you/work/hello
Hello, YumiScript!
PASS /home/you/work/hello/tests/test_main.yus
1/1 passed
```

`init` создаёт проект, `run` запускает `src/main.yus`, `test` запускает файлы из `tests/`.

## Шаг 3. Что умеет язык (читайте и пробуйте в `src/main.yus`, потом `yumiscript run`)
```yumiscript expect="Привет, мир, сумма 12"
let name = "мир"
var total = 0
for n in [1, 2, 3] { total += n }
fn double(x: int) -> int { return x * 2 }
print(f"Привет, $name, сумма ${double(total)}")
```

Перебор списка с номером и словаря с ключом:
```yumiscript
for i, word in ["раз", "два"] { print(i, word) }
for city, people in {"Рим": 3, "Осло": 1} { print(city, people) }
```

В тексте с `f` впереди `$name` это переменная, а `${...}` любое выражение. `for a, b in E` даёт ГДЕ и ЧТО: номер с нуля и элемент, а для словаря ключ и значение; список внутри списка не разбирается на части (`for a, b in [[1, 2]]` даёт `0` и `[1, 2]`, а Python даёт 1 и 2).
`let` — значение, которое нельзя менять; `var` — можно. Комментарий начинается с `#` или `//`. Деление `/` даёт дробное число. Остаток — `%`. Целая часть: `7 div 2`. Часть списка или текста: `xs[1:3]`. Добавить в конец: `xs.add(x)`, прибавить: `n += 1`. Подробнее: `docs/TEXT_LISTS_MAPS_RU.md`. Короткая функция без имени: `fn(x) => x + 1`. Готовые модули (`math`, `files`, `random` и другие) подключать не надо: `math.sqrt(81)`.

## Шаг 4. Сайт
```sh
cd ~/work
yumiscript init site --template website
cd site
```

```sh server
yumiscript dev
```

Откройте адрес из вывода в браузере. Файл изменили — страница обновится сама. Остановка: Ctrl+C. Как запустить сайт навсегда: [DEPLOYMENT.md](DEPLOYMENT.md).

<!-- test: stop -->

## Шаг 5. REST API
Токен это пароль для программ. Пусть его придумает `openssl`:

```sh
cd ~/work
yumiscript init api --template api
cd api
export YUMI_API_TOKEN=$(openssl rand -hex 24)
echo "$YUMI_API_TOKEN" > token.txt && chmod 600 token.txt
```

```sh server
yumiscript run
```

Сервер занял это окно. Откройте второе окно терминала. `GET /health` отвечает всем, а `/items` только тому, кто назвал токен:

```sh
cd ~/work/api
curl -s http://127.0.0.1:8123/health; echo
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8123/items
curl -s -H "Authorization: Bearer $(cat token.txt)" http://127.0.0.1:8123/items; echo
```

```text
{"status": "ok"}
401
[]
```

Остановите сервер: Ctrl+C в первом окне.

<!-- test: stop -->

## Шаг 6. Telegram-бот
1. В Telegram откройте @BotFather, создайте бота, получите токен.
2. Создайте бота и проверьте его без токена:

```sh
cd ~/work
yumiscript init bot --template telegram
cd bot
yumiscript test
```

3. Токен храните только у себя. Скажите его терминалу, `export TELEGRAM_BOT_TOKEN=ваш-токен`, и запустите `yumiscript run`.

Напишите боту `/start`. Запускайте **один** экземпляр на токен. Остановка — Ctrl+C. Бот отвечает на повторную доставку одного и того же сообщения один раз, а сообщения одного чата обрабатывает по порядку.

**Проверка без настоящего Telegram и без токена** — команда `yumiscript telegram-sim`. Она поднимает у вас на компьютере поддельный Telegram (только 127.0.0.1), запускает вашего бота с поддельным токеном, «пишет» ему сообщения из файла и показывает, что бот ответил.

1. Создайте `tests/scenario.json`:
```json file=tests/scenario.json
{
  "updates": [
    {"text": "/start", "chat": 5},
    {"callback": "name", "chat": 5},
    {"text": "Аня", "chat": 5}
  ],
  "failures": {"sendMessage": [429]},
  "expect": [{"reply_contains": "Привет", "chat": 5}]
}
```
`chat` — любой номер чата; `callback` — нажатие кнопки; `failures` — заставить поддельный Telegram один раз ответить ошибкой 429 (слишком часто) или 502, либо `"drop"` — оборвать соединение; так видно, переживает ли бот сбои.
2. Запустите проверку:

```sh
yumiscript telegram-sim tests/scenario.json --run --redeliver
```

   Вы увидите переписку (`bot -> sendMessage ...`), затем строки `PASS` / `FAIL`. `--redeliver` повторно присылает все сообщения (так делает Telegram после сбоя) и проверяет, что бот не отвечает дважды. Код выхода 0 — всё хорошо, 1 — есть ошибка.
3. Режим ручной игры: `yumiscript telegram-sim` без `--run` просто держит поддельный Telegram на порту 8081 (`--port` меняет порт). В другом окне запустите бота: `TELEGRAM_API_URL=http://127.0.0.1:8081 TELEGRAM_BOT_TOKEN=123456:SIMULATOR_TOKEN_NOT_REAL yumiscript run`, и отправляйте сообщения: `curl -s http://127.0.0.1:8081/_sim/updates -d '{"text": "/start", "chat": 5}'`. Всё, что делает бот, печатается сразу; полный список — `curl -s http://127.0.0.1:8081/_sim/history`.

Симулятор строго проверяет то, на что пожалуется настоящий Telegram: пустой текст, текст длиннее 4096 символов, подпись к фото длиннее 1024, пустой или слишком большой файл, `callback_data` длиннее 64 байт. Чего он **не** делает: не проверяет настоящий токен, не ограничивает частоту сам по себе (только сбои из сценария), не хранит файлы (скачивание отдаёт заглушку). Проверка на настоящем боте всё равно нужна один раз перед запуском.

## Шаг 7. Мини-приложение Telegram
```sh
cd ~/work
yumiscript init app --template miniapp
cd app
yumiscript test
```
Прочтите `README.md` внутри. Мини-приложение проверяет подпись `initData` (подделать нельзя, срок жизни 1 час), хранит данные по пользователям, работает на SQLite или PostgreSQL. Открыть его можно только из Telegram по https-адресу.

## Шаг 8. Готовый коммерческий пример
```sh
cd ~/work
yumiscript init shop --template platform
cd shop
yumiscript test
```
Это бот, мини-приложение, сайт, API, админ-панель, роли, платежи через **локальный симулятор**, согласие на уведомления, бэкапы и тесты. Инструкция запуска — `README.md` внутри. Настоящие деньги не двигаются. Для боевых платежей надо подключать настоящего провайдера и проверять формат его подписи — этого в проекте нет.

## Шаг 9. База данных
Программа говорит, как выглядит таблица. При первом старте таблица создаётся; колонка, которую вы добавите потом, появится в базе при следующем.

```sh
mkdir -p ~/work/base && cd ~/work/base
```

Файл `base.yus`:

```yumiscript check file=base.yus
let db = database.open("app.sqlite")
let notes = database.model(db, "notes", {"title": "text"})
database.save(notes, {"title": "первая"})
print(database.all(notes))
```

```sh
yumiscript run base.yus
```

```text
[{id: 1, title: первая}]
```

При втором запуске записей станет две: база помнит.

PostgreSQL: `database.open("postgresql://...")`. Те же команды работают для обеих баз.

## Шаг 10. Если что-то не работает
- `yumiscript doctor` — проверка окружения.
- Сообщение об ошибке показывает файл и строку. Начните с неё. В терминале под сообщением может стоять строка `Подсказка:` (на английской системе `Hint:`) с вероятной причиной (опечатка в имени, `//` вместо деления, неверная команда). `YUMI_HINTS=0` отключает подсказки.
- Порт занят — задайте другой: `export YUMI_PORT=8200`.
- Мини-приложение просит «открыть из Telegram» — это нормально при открытии из обычного браузера.

## Что дальше
- `docs/TEXT_LISTS_MAPS_RU.md`: тексты, списки и словари на одной странице.
- `docs/TUTORIAL_WEBAPP_RU.md`: веб-приложение за час (база данных, вход с паролем, JSON API, тесты, HTTPS).
- `docs/TUTORIAL_UI_RU.md`: окно, кнопки и маленькая игра для компьютера, браузера и Android.
- `docs/README_DOCS.md`: какой документ открыть для чего.

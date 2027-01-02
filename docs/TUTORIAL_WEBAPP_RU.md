# Веб-приложение за час

Мы напишем с нуля приложение «Задачи»: пользователи регистрируются и входят с паролем, у каждого свой список дел, данные лежат в базе SQLite, страницы работают в любом браузере и на телефоне, есть адрес с JSON для других программ и есть тесты. В конце мы запустим его по HTTPS и сделаем резервную копию базы. Всё, что вы увидите ниже (каждая команда, каждый файл и каждый ответ программы), проверяется автоматическим тестом `tests/docs/test_tutorial_webapp.py`: страница запускается как сценарий, с первой команды, и расхождение с ответами на странице считается ошибкой.

## Что понадобится

- Компьютер с Linux на процессоре x86-64. На macOS и Windows эта страница не проверялась: архивы для них есть ([GETTING_STARTED.md](GETTING_STARTED.md)), но этот урок там не запускали.
- Программы `curl`, `sqlite3` (версии 3.35 и новее) и `openssl` (версии 3.0 и новее). Проверить: `curl --version`, `sqlite3 --version`, `openssl version`. На Mac и Windows YumiScript приносит свой `openssl`; тот, который можно вызвать самому, нужен только в шаге, где делают сертификат. Права администратора нужны, только чтобы поставить их, если их нет.
- Браузер, чтобы открыть готовую страницу (по желанию).
- Архив `yumiscript-ВЕРСИЯ-linux-x86_64.tar.gz` со страницы выпуска, сохранённый в `~/Downloads`.

## 1. Распаковать (1 минута)

```sh
cd ~/Downloads
tar xzf yumiscript-*-linux-x86_64.tar.gz
cd yumiscript-*/ && export PATH="$PWD:$PATH" && cd ..
yumiscript version
```

```text
YumiScript [VERSION] (self-hosted: YumiScript command line, compiler and VM)
```

Вторая строка говорит терминалу, где лежит команда `yumiscript`. Когда вы откроете новое окно, её надо повторить; как сделать это навсегда, сказано в [QUICKSTART.md](../QUICKSTART.md), шаг 1. Проверим, что всё на месте:

```sh
yumiscript doctor
```

```text
YumiScript [VERSION]
Toolchain directory: [ANY]
  yumic: ok ([ANY]/yumic)
  yumiscript-vm: ok ([ANY]/yumiscript-vm)
  yumiscript-ypm: ok ([ANY]/yumiscript-ypm)
  yumiscript-edit: ok ([ANY]/yumiscript-edit)
  yumiscript-sim: ok ([ANY]/yumiscript-sim)
Helpers: [ANY]/helpers
SQLite: the library of the system, [ANY]
System programs: sqlite3 [ANY]; openssl [ANY]
...
```

`yumiscript doctor` показывает, что найдено. Строки `Helpers` и `System programs` важны для этого урока: без помощников и без `sqlite3` и `openssl` программа не сможет работать с SQLite и HTTPS.

## 2. Проект и первый сервер

Создадим проект. `yumiscript init` делает папку с программой и одним тестом; тест «Hello» нам не нужен, мы напишем свои.

```sh
mkdir -p ~/work
cd ~/work
yumiscript init tasks
cd tasks
rm tests/test_main.yus
ls
```

```text
/home/you/work/tasks
src
tests
yumiscript.toml
```

Первая версия программы: сервер с одним адресом `/health`. Файл `src/main.yus`:

```yumiscript file=src/main.yus check
web.get("/health", fn() => "ok")
web.run(8123)
```

Адрес и функция: то, что функция вернула, получит тот, кто открыл адрес. Запустите. Команда не возвращается: сервер работает, пока вы не нажмёте Ctrl+C. Для команд ниже откройте второй терминал.

```sh server
yumiscript run
```

```text
http://127.0.0.1:8123
...
```

В другом терминале:

```sh
curl -s -w '\n' http://127.0.0.1:8123/health
```

```text
ok
```

Сервер отвечает только вашему компьютеру (`127.0.0.1`). В Windows пишите в адресе своего сервера `127.0.0.1`, а не `localhost`: с именем каждое новое соединение может длиться на 2 секунды дольше. Остановите его: Ctrl+C в первом терминале.

<!-- test: stop -->

Если вы ошиблись в имени, YumiScript подскажет. Сохраните файл с опечаткой (`cout` вместо `count`):

```yumiscript file=broken.yus error
let count = 1
print(cout)
```

```sh fails
yumiscript run broken.yus
```

```text
YumiScript error: /home/you/work/tasks/broken.yus:2:7: unknown name: cout
  print(cout)
        ^
  Hint: did you mean `count`?
```

Файл больше не нужен:

```sh
rm broken.yus
```

## 3. База данных и пароли

Данные хранит SQLite: один файл, отдельный сервер не нужен. Всё, что касается базы, лежит в `src/db.yus`.

```yumiscript file=src/db.yus check
var db = null

fn start(path) {
    db = database.open(path)
    database.model(db, "users", {"name": "text unique", "password": "text"})
    database.model(db, "tasks", {"user": "int", "title": "text", "done": "int = 0"})
}
fn stop() { database.close(db) }

fn add_user(name, password) {
    return database.insert(db, "users", {"name": name, "password": crypto.hash_password(password)})
}
fn find_user(name) { return database.get(db, "users", {"name": name}) }

fn add_task(user, title) { return database.insert(db, "tasks", {"user": user, "title": title}) }
fn tasks(user) { return database.find(db, "tasks", {"user": user}, "id", 200) }
fn mark(user, id, done) { return database.update(db, "tasks", {"done": if done { 1 } else { 0 }}, {"id": id, "user": user}) }
fn remove_task(user, id) { return database.delete(db, "tasks", {"id": id, "user": user}) }
```

- `insert` отдаёт номер новой строки, `get` одну строку или `null`, `find` список строк, `update` и `delete` число изменённых.
- Каждая функция с задачами спрашивает и `user`: чужую задачу не изменить, даже угадав её номер.
- Сам пароль не хранится. `crypto.hash_password` превращает его в запись, из которой пароль не достать, а `crypto.check_password` сравнивает. Одна проверка нарочно занимает заметную долю секунды: так пароли дольше подбирать.

Сразу напишем тест. `before_each` выполняется перед каждой функцией `test_…`, `after_each` после неё. Базу сначала закрывают, потом удаляют файл.

```yumiscript file=tests/test_db.yus check
import "../src/db.yus" as db

fn before_each() { db.start("test.sqlite") }
fn after_each() {
    db.stop()
    files.remove("test.sqlite")
}

fn test_a_password_is_never_kept() {
    db.add_user("ann", "correct horse")
    let kept = db.find_user("ann")["password"]
    testing.equal("correct horse" in kept, false)
    testing.equal(crypto.check_password("correct horse", kept), true)
    testing.equal(crypto.check_password("wrong horse", kept), false)
    testing.equal(db.find_user("bob"), null)
}

fn test_everybody_has_their_own_tasks() {
    let ann = 1
    let bob = 2
    let id = db.add_task(ann, "buy milk")
    testing.equal(db.tasks(bob), [])
    testing.equal(db.mark(bob, id, true), 0)
    testing.equal(db.mark(ann, id, true), 1)
    testing.equal(db.tasks(ann)[0]["done"], 1)
    testing.equal(db.remove_task(ann, id), 1)
    testing.equal(db.tasks(ann), [])
}
```

```sh
yumiscript test
```

```text
  ok   test_a_password_is_never_kept
  ok   test_everybody_has_their_own_tasks
PASS /home/you/work/tasks/tests/test_db.yus
1/1 passed
```

## 4. Страницы

Страницу собирают из частей `std.ui`, HTML и JavaScript писать не нужно. Файл `src/pages.yus`:

```yumiscript file=src/pages.yus check
fn page(title, parts, status = 200) {
    let body = ui.column(gap = 16, max_width = 480, margin = "0 auto", padding = 24) {
        ui.title(title)
        parts
    }
    return web.page(ui.page(title) { region("main") { body } }, status)
}

// the pages /login and /register differ in one word
fn enter(title, address, problem = "", name = "") {
    return page(title, [
        ui.form(address) {
            column {
                field("Name", name, name = "name", rules = {"required": true})
                field("Password", hidden = true, name = "password", rules = {"required": true}, problem = problem)
                submit(title)
            }
        },
        if address == "/login" { ui.link("I am new here", "/register") } else { ui.link("I have been here before", "/login") }
    ], if problem == "" { 200 } else { 422 })
}

fn board(tasks) {
    let cards = tasks.map(fn(task) => ui.card {
        text(if task["done"] == 1 { "✓ " + task["title"] } else { task["title"] })
        row {
            form(f"/tasks/${task["id"]}/mark") {
                hidden("done", task["done"] == 0)
                submit(if task["done"] == 1 { "Not done" } else { "Done" })
            }
            form(f"/tasks/${task["id"]}/remove") { submit("Delete") }
        }
    })
    return page("Tasks", [
        ui.form("/tasks") {
            column {
                field("New task", name = "title", rules = {"required": true})
                submit("Add")
            }
        },
        if tasks == [] { ui.text("Nothing to do") } else { ui.column { cards } },
        ui.form("/logout") { submit("Log out") }
    ])
}
```

- `ui.form(адрес, части)` отправляет поля на этот адрес. Имя поля `name` это имя аргумента, который получит функция сайта.
- `problem` показывает ошибку под полем. Страница с ошибкой отвечает кодом 422, а то, что человек уже написал, возвращается в поле.
- Что бы ни написал посетитель, на странице это останется текстом: задача `<b>x</b>` не станет разметкой.
- У кнопки «Done» своя маленькая форма, `ui.hidden` кладёт в неё значение, которого не видно.

## 5. Что делает сайт

Функция сайта получает поля формы и части адреса аргументами. `id: int` и `done: bool` проверяются сами: другое значение получит ответ 422. Аргумент `req` это весь запрос, он нужен, чтобы узнать, кто пришёл. Файл `src/site.yus`:

```yumiscript file=src/site.yus check
import "db.yus" as db
import "pages.yus" as pages

let guard = web.login_guard(5, 300, 900)

fn user(req) { return web.session_get(req, "user") }

fn let_in(req, id) {
    web.session_rotate(req)
    web.session_set(req, "user", id)
    return web.redirect("/tasks")
}

fn register(req, name, password) {
    if name.trim() == "" or len(name) > 40 { return pages.enter("Register", "/register", "The name is 1 to 40 letters", name) }
    if len(password) < 8 { return pages.enter("Register", "/register", "At least 8 characters, please", name) }
    if db.find_user(name) != null { return pages.enter("Register", "/register", "This name is taken") }
    return let_in(req, db.add_user(name, password))
}

fn login(req, name, password) {
    let wait = web.login_blocked(guard, name)
    if wait > 0 { return pages.enter("Log in", "/login", f"Too many wrong passwords, try again in $wait seconds", name) }
    let found = db.find_user(name)
    if found == null or not crypto.check_password(password, found["password"]) {
        web.login_failed(guard, name)
        return pages.enter("Log in", "/login", "Wrong name or password", name)
    }
    web.login_succeeded(guard, name)
    return let_in(req, found["id"])
}

fn logout(req) {
    web.session_destroy(req)
    return web.redirect("/login")
}

// runs before every address that begins with /tasks
fn only_known(req) {
    if user(req) == null { return web.redirect("/login") }
}

fn add(req, title) {
    if title.trim() != "" and len(title) <= 200 { db.add_task(user(req), title.trim()) }
    return web.redirect("/tasks")
}
fn mark(req, id: int, done: bool) {
    if db.mark(user(req), id, done) == 0 { web.abort(404, "no such task") }
    return web.redirect("/tasks")
}
fn remove(req, id: int) {
    if db.remove_task(user(req), id) == 0 { web.abort(404, "no such task") }
    return web.redirect("/tasks")
}

fn api_tasks(req) {
    if user(req) == null { return web.json({"error": "log in first"}, 401) }
    return db.tasks(user(req)).map(fn(task) => {"id": task["id"], "title": task["title"], "done": task["done"] == 1})
}

fn make() {
    let app = web.app()
    web.get(app, "/", fn() => web.redirect("/tasks"))
    web.get(app, "/health", fn() => "ok")
    web.get(app, "/register", fn() => pages.enter("Register", "/register"))
    web.post(app, "/register", register)
    web.get(app, "/login", fn() => pages.enter("Log in", "/login"))
    web.post(app, "/login", login)
    web.post(app, "/logout", logout)
    web.get(app, "/api/tasks", api_tasks)

    let mine = web.group(app, "/tasks")
    web.before(mine, only_known)
    web.get(mine, "/", fn(req) => pages.board(db.tasks(user(req))))
    web.post(mine, "/", add)
    web.post(mine, "/:id/mark", mark)
    web.post(mine, "/:id/remove", remove)
    return app
}
```

1. **Сессия** помнит, кто вошёл. `web.session_rotate` меняет её номер при входе, чтобы старый, возможно подсунутый, перестал работать.
2. **`web.group` и `web.before`** закрывают всё, что начинается с `/tasks`: кто не вошёл, попадёт на `/login`. Новый адрес в группе уже закрыт, забыть проверку нельзя.
3. **`web.login_guard`** считает ошибки: пять неверных паролей за 5 минут закрывают имя на 15 минут.
4. **После каждого изменения** ответ `web.redirect`: тогда обновление страницы не отправит форму второй раз.
5. **`/api/tasks`** отдаёт те же задачи другим программам: словарь или список становятся JSON.

Итоговый `src/main.yus`. Базу открываем по пути из `TASKS_DB` (без неё это файл `tasks.sqlite` рядом). Если задана `TASKS_CERT`, включается HTTPS (раздел 9).

```yumiscript file=src/main.yus check
import "db.yus" as db
import "site.yus" as site

db.start(system.getenv("TASKS_DB", "tasks.sqlite"))
let app = site.make()
let cert = system.getenv("TASKS_CERT", "")
if cert != "" {
    web.https(app, cert, system.getenv("TASKS_KEY", ""), {"host": system.getenv("TASKS_HOST", "127.0.0.1")})
}
web.run(app, 8123)
```

## 6. Проверяем и запускаем

`yumiscript check` читает все файлы и называет опечатки до запуска:

```sh
yumiscript check
```

```text
[ANY]: no errors, no warnings
```

```sh server
yumiscript run
```

```text
http://127.0.0.1:8123
...
```

## 7. Пробуем без браузера

`curl` отправит те же формы. Файл `jar.txt` это «банка с печеньем»: в ней cookie сессии, как в браузере. Регистрируемся, добавляем задачу, отмечаем её и смотрим список:

```sh
curl -s -o /dev/null -w '%{http_code}\n' -c jar.txt -d 'name=ann' -d 'password=correct horse' http://127.0.0.1:8123/register
curl -s -o /dev/null -w '%{http_code}\n' -b jar.txt -d 'title=buy milk' http://127.0.0.1:8123/tasks
curl -s -o /dev/null -w '%{http_code}\n' -b jar.txt -d 'done=true' http://127.0.0.1:8123/tasks/1/mark
curl -s -b jar.txt -w '\n' http://127.0.0.1:8123/api/tasks
```

```text
303
303
303
[{"id": 1, "title": "buy milk", "done": true}]
```

Код 303 значит «сделано, смотри другую страницу». Чужой, неверное значение и задача, которой нет:

```sh
curl -s -w '\n' http://127.0.0.1:8123/api/tasks
curl -s -o /dev/null -w '%{http_code}\n' -b jar.txt -d 'done=maybe' http://127.0.0.1:8123/tasks/1/mark
curl -s -o /dev/null -w '%{http_code}\n' -b jar.txt -d 'done=true' http://127.0.0.1:8123/tasks/99/mark
```

```text
{"error": "log in first"}
422
404
```

## 8. Открываем в браузере

Откройте <http://127.0.0.1:8123/>: зарегистрируйтесь (пароль от 8 символов), добавьте задачи, отметьте одну, обновите страницу (вы остались внутри), выйдите и войдите снова. Попробуйте задачу `<b>молоко</b>`: она покажется как текст. В тесте этот путь проходит настоящий браузер (Chromium), если он есть на машине; если его нет, тест пишет «NOT MEASURED» и не считает этот шаг пройденным.

<!-- test: browser -->

Сессии хранятся в памяти сервера, а задачи в базе. Остановим сервер и запустим снова: войти придётся заново, но задачи на месте.

<!-- test: stop -->

```sh server
yumiscript run
```

```text
http://127.0.0.1:8123
...
```

```sh
curl -s -b jar.txt -w '\n' http://127.0.0.1:8123/api/tasks
curl -s -o /dev/null -w '%{http_code}\n' -c jar.txt -d 'name=ann' -d 'password=correct horse' http://127.0.0.1:8123/login
curl -s -b jar.txt -w '\n' http://127.0.0.1:8123/api/tasks
```

```text
{"error": "log in first"}
303
[{"id": 1, "title": "buy milk", "done": true}]
```

<!-- test: stop -->

## 9. HTTPS на своём компьютере

Пароль и cookie по обычному HTTP идут открытым текстом, поэтому в интернет такое приложение выпускают только по HTTPS. В YumiScript это `web.https(app, сертификат, ключ, настройки)`; мы уже вызываем её в `main.yus`, когда задана переменная `TASKS_CERT`. Для проверки на своём компьютере сделаем самоподписанный сертификат на 30 дней (браузер предупредит, что ему нельзя доверять, а curl мы скажем, какому сертификату верить):

```sh
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -keyout key.pem -out cert.pem -subj "/CN=localhost" -days 30 -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" 2> /dev/null
chmod 600 key.pem
```

```sh server
TASKS_CERT=cert.pem TASKS_KEY=key.pem yumiscript run
```

```text
https://127.0.0.1:8123
...
```

```sh
curl -s -w '\n' --cacert cert.pem https://localhost:8123/health
```

```text
ok
```

<!-- test: stop -->

Закрытый ключ `key.pem` — секрет: `chmod 600` оставляет доступ только вам, и в git его класть нельзя.

## 10. Резервная копия

Копировать файл базы, пока сервер пишет в него, нельзя: копия может оказаться битой. `database.backup` делает целую копию на ходу:

```sh
echo 'database.backup("tasks.sqlite", "backup.sqlite")' > copy.yus
yumiscript run copy.yus
sqlite3 backup.sqlite "select name from users where name = 'ann'"
```

```text
ann
```

Запускайте её по расписанию (например, `cron`), а копии храните на другом компьютере. Файла с таким именем быть не должно, поэтому пишите в имя день: `f"backup-${datetime.today()}.sqlite"`. Вернуть копию при остановленном сервере: `database.restore("tasks.sqlite", "backup.sqlite", replace = true)`. Просто положить файл на место нельзя: рядом может лежать `tasks.sqlite-wal`, и SQLite допишет из него в копию то, что было после неё.

## 11. Что дальше: выкладка в интернет

Здесь мы не запускаем ничего, что нельзя проверить на одном компьютере, поэтому дальше только заметки; настоящая выкладка проверена вами, а не этим уроком.

- **Настройки через переменные.** `TASKS_DB` (путь к базе, лучше абсолютный), `YUMI_PORT`, `TASKS_CERT`, `TASKS_KEY`, `TASKS_HOST`. В коде нет ни одного пароля или адреса.
- **Настоящий сертификат.** Получите его у удостоверяющего центра (например, бесплатный Let's Encrypt) и передайте в `web.https` те же `TASKS_CERT` и `TASKS_KEY`; чтобы принимать подключения снаружи, задайте `TASKS_HOST=0.0.0.0`. Обновлённые файлы сертификата подхватывают новые подключения. Порты ниже 1024 (443 для HTTPS) требуют особых прав, поэтому часто пользуются портом выше и перенаправлением. Этот шаг `std.web` с настоящим сертификатом в уроке НЕ ПРОВЕРЯЛСЯ.
- **Большая нагрузка.** Встроенный HTTPS подходит для небольших сайтов: на каждое TLS-подключение помощник запускает отдельный процесс `openssl`, это сотни одновременных подключений, а не тысячи. Для большой нагрузки поставьте перед программой обратный прокси (nginx, Caddy или HAProxy), пусть он держит HTTPS, а к YumiScript ходит по обычному HTTP внутри машины. Примеры настроек прокси здесь не приводятся, потому что урок их не запускает; см. `DEPLOYMENT.md` и `KNOWN_LIMITATIONS.md`.
- **Тяжёлые вычисления.** Пока обработчик считает сам (большой отчёт, картинка, перебор), остальные посетители ждут. Если такие места есть, а сайт открыт всем, поставьте `web.cpu_limit(app, 2)`: обработчик, который занял процессор дольше двух секунд, заканчивается ответом 503. По умолчанию предела нет. Ожидание базы, сети и файлов сюда не считается.
- **Размер запроса.** По умолчанию тело запроса не больше 256 КиБ.
- **Ограничения.** Сессии живут в памяти одного процесса: при нескольких копиях сервера нужна общая база для сессий (в этом уроке её нет). Файл SQLite рассчитан на один сервер.

## Что дальше

- `docs/README_DOCS.md`: какой документ открыть для какой задачи.
- `TUTORIAL_RU.md` и `docs/TUTORIAL_EN.md`: обзор языка.
- `STANDARD_LIBRARY.md`: все функции `std.web`, `std.database`, `std.crypto`.
- [examples/reference_apps/booking](../examples/reference_apps/booking/README.md): сайт побольше из тех же частей, запись к мастеру с ботом.
- `yumiscript init NAME --template api` (или `website`, `fullstack`): готовые заготовки с тестами.
- [WITHOUT_JAVASCRIPT.md](WITHOUT_JAVASCRIPT.md): вкладки, загрузка с просмотром, карта и другое, для чего берут JavaScript.

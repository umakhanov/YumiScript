# A web application in an hour

We will write a small "Tasks" application from scratch: people register and log in with a password, each has a private to-do list, the data lives in a SQLite database, the pages work in any browser and on a phone, there is a JSON address for other programs, and there are tests. At the end we run it over HTTPS and back up the database. Everything below (every command, every file and every answer of the programs) is checked by an automatic test, `tests/docs/test_tutorial_webapp.py`: the page is run as a script from the first command, and a difference from the answers printed here is a failure.

## What you need

- A Linux computer with an x86-64 processor. This page was not checked on macOS or Windows: there are archives for them ([GETTING_STARTED.md](GETTING_STARTED.md)), but this lesson was not run there.
- The programs `curl`, `sqlite3` (3.35 or newer) and `openssl` (3.0 or newer). To check: `curl --version`, `sqlite3 --version`, `openssl version`. On a Mac and on Windows YumiScript brings its own `openssl`; only the step that makes a certificate below needs one that you can call yourself. Administrator rights are needed only to install them if they are missing.
- A browser to open the finished page (if you like).
- The archive `yumiscript-VERSION-linux-x86_64.tar.gz` from the release page, saved in `~/Downloads`.

## 1. Unpack (1 minute)

```sh
cd ~/Downloads
tar xzf yumiscript-*-linux-x86_64.tar.gz
cd yumiscript-*/ && export PATH="$PWD:$PATH" && cd ..
yumiscript version
```

```text
YumiScript [VERSION] (self-hosted: YumiScript command line, compiler and VM)
```

The second line tells the terminal where the command `yumiscript` is. In a new window it has to be said again; how to keep it is in [GETTING_STARTED.md](GETTING_STARTED.md), section 1. Let us see that everything is there:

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

`yumiscript doctor` shows what was found. The lines `Helpers` and `System programs` matter for this lesson: without the helpers, `sqlite3` and `openssl` a program cannot use SQLite or HTTPS.

## 2. The project and the first server

Create the project. `yumiscript init` makes a folder with a program and one test; we do not need the "Hello" test, we will write our own.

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

The first version of the program: a server with a single address, `/health`. The file `src/main.yus`:

```yumiscript file=src/main.yus check
web.get("/health", fn() => "ok")
web.run(8123)
```

An address and a function: what the function returns goes to whoever opened the address. Start it. The command does not return: the server runs until you press Ctrl+C. Open a second terminal for the commands below.

```sh server
yumiscript run
```

```text
http://127.0.0.1:8123
...
```

In the other terminal:

```sh
curl -s -w '\n' http://127.0.0.1:8123/health
```

```text
ok
```

The server answers your own computer only (`127.0.0.1`). On Windows write `127.0.0.1` and not `localhost` in addresses of your own server: with the name each new connection can take 2 seconds longer. Stop it: Ctrl+C in the first terminal.

<!-- test: stop -->

If you mistype a name, YumiScript will help. Save a file with a typo (`cout` instead of `count`):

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

The file is not needed any more:

```sh
rm broken.yus
```

## 3. The database and the passwords

SQLite keeps the data: one file, no separate server. Everything about the database lives in `src/db.yus`.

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

- `insert` gives the number of the new row, `get` one row or `null`, `find` a list of rows, `update` and `delete` how many rows changed.
- Every function about tasks asks for `user` too: nobody can change a task of somebody else, even by guessing its number.
- The password itself is not kept. `crypto.hash_password` turns it into a record that the password cannot be read from, and `crypto.check_password` compares. One check takes a noticeable part of a second on purpose: that makes guessing slow.

Write a test at once. `before_each` runs before every `test_…` function and `after_each` after it. Close the database first, then remove its file.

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

## 4. The pages

A page is made of the parts of `std.ui`; you write no HTML and no JavaScript. The file `src/pages.yus`:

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

- `ui.form(address, parts)` sends its fields to that address. The `name` of a field is the name of the argument that the function of the site receives.
- `problem` shows a mistake under the field. A page with a mistake answers with the code 422, and what the person has already written comes back in the field.
- Whatever a visitor writes stays text on the page: the task `<b>x</b>` does not become markup.
- The button "Done" has a small form of its own; `ui.hidden` puts a value into it that nobody sees.

## 5. What the site does

A function of the site receives the fields of the form and the parts of the address as arguments. `id: int` and `done: bool` are checked for you: another value gets the answer 422. The argument `req` is the whole request; we need it to know who came. The file `src/site.yus`:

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

1. **The session** remembers who logged in. `web.session_rotate` changes its number at the login, so that an old one, perhaps planted by somebody, stops working.
2. **`web.group` and `web.before`** close everything that begins with `/tasks`: whoever is not logged in lands on `/login`. A new address in the group is closed already, so the check cannot be forgotten.
3. **`web.login_guard`** counts mistakes: five wrong passwords in 5 minutes close the name for 15 minutes.
4. **After every change** the answer is `web.redirect`: then reloading the page does not send the form again.
5. **`/api/tasks`** gives the same tasks to other programs: a map or a list becomes JSON.

The final `src/main.yus`. The database is opened at the path in `TASKS_DB` (without it, the file `tasks.sqlite` right here). When `TASKS_CERT` is set, HTTPS is on (section 9).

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

## 6. Check it and start it

`yumiscript check` reads all the files and names typing mistakes before the start:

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

## 7. Trying it without a browser

`curl` sends the same forms. The file `jar.txt` is a cookie jar: it holds the cookie of the session, as a browser does. Register, add a task, mark it and look at the list:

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

The code 303 means "done, look at another page". A stranger, a wrong value and a task that does not exist:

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

## 8. Opening it in the browser

Open <http://127.0.0.1:8123/>: register (a password of 8 or more characters), add tasks, mark one, reload the page (you stay logged in), log out and log in again. Try the task `<b>milk</b>`: it is shown as text. In the test a real browser (Chromium) walks this path when the machine has one; if not, the test prints "NOT MEASURED" and does not count this step as passed.

<!-- test: browser -->

Sessions are kept in the memory of the server and the tasks in the database. Stop the server and start it again: you must log in again, but the tasks are still there.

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

## 9. HTTPS on your own computer

A password and a cookie travel in plain text over ordinary HTTP, so such an application goes onto the internet only over HTTPS. In YumiScript this is `web.https(app, certificate, key, options)`; we already call it in `main.yus` when the variable `TASKS_CERT` is set. To try it on your computer, make a self-signed certificate for 30 days (a browser will warn that it cannot be trusted, and to curl we say which certificate to believe):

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

The private key `key.pem` is a secret: `chmod 600` leaves access to you alone, and it must never go into git.

## 10. A backup

Do not copy the database file while the server writes to it: the copy may be broken. `database.backup` makes a whole copy on the fly:

```sh
echo 'database.backup("tasks.sqlite", "backup.sqlite")' > copy.yus
yumiscript run copy.yus
sqlite3 backup.sqlite "select name from users where name = 'ann'"
```

```text
ann
```

Run it on a schedule (for example with `cron`) and keep the copies on another computer. A file of that name must not exist yet, so put the day into the name: `f"backup-${datetime.today()}.sqlite"`. To bring a copy back, stop the server and call `database.restore("tasks.sqlite", "backup.sqlite", replace = true)`. Do not simply put the file in its place: a `tasks.sqlite-wal` may lie beside it, and SQLite would write what came after the copy back into it.

## 11. Next: putting it on the internet

We run nothing here that cannot be checked on a single computer, so what follows are notes only; the real deployment is checked by you, not by this lesson.

- **Settings through variables.** `TASKS_DB` (the database path, preferably absolute), `YUMI_PORT`, `TASKS_CERT`, `TASKS_KEY`, `TASKS_HOST`. The code holds no password or address.
- **A real certificate.** Get one from a certificate authority (for example the free Let's Encrypt) and pass the same `TASKS_CERT` and `TASKS_KEY` to `web.https`; to accept connections from outside, set `TASKS_HOST=0.0.0.0`. New connections pick up renewed certificate files. Ports below 1024 (443 for HTTPS) need special permission, so people often use a higher port and a redirect. This lesson did NOT check `std.web` with a real certificate.
- **Heavy load.** The built-in HTTPS suits small sites: for every TLS connection the helper starts a separate `openssl` process, which means hundreds of simultaneous connections, not thousands. For a heavy load put a reverse proxy in front of the program (nginx, Caddy or HAProxy), let it hold the HTTPS, and let it talk to YumiScript over plain HTTP inside the machine. Proxy configuration examples are not given here because the lesson does not run them; see `DEPLOYMENT.md` and `KNOWN_LIMITATIONS.md`.
- **Heavy calculations.** While a handler calculates (a big report, a picture, a search through everything) the other visitors wait. If your site has such places and is open to everybody, say `web.cpu_limit(app, 2)`: a handler that keeps the processor for more than two seconds ends with the answer 503. There is no limit by default. Waiting for the database, the network and files does not count.
- **Request size.** By default a request body is at most 256 KiB.
- **Limits.** Sessions live in the memory of one process: with several copies of the server you need a shared store for sessions (this lesson has none). A SQLite file suits a single server.

## Where to go from here

- `docs/README_DOCS.md`: which document to open for which task.
- `TUTORIAL_RU.md` (Russian) and `docs/TUTORIAL_EN.md`: a tour of the language.
- `STANDARD_LIBRARY.md`: every function of `std.web`, `std.database`, `std.crypto`.
- [examples/reference_apps/booking](../examples/reference_apps/booking/README.md): a larger site of the same parts, booking a visit, with a bot.
- `yumiscript init NAME --template api` (or `website`, `fullstack`): ready-made starting points with tests.
- [WITHOUT_JAVASCRIPT.md](WITHOUT_JAVASCRIPT.md): tabs, uploads with a preview, a map and other things people take JavaScript for.

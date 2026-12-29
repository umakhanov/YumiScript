# YumiScript: a step-by-step tutorial

Everything below runs in a terminal (no administrator rights). Never paste passwords or tokens into code or chat: pass them as environment variables.

## Step 1. Install (2 minutes)

Download the archive for your system from the release page: `yumiscript-VERSION-linux-x86_64.tar.gz`, or `yumiscript-VERSION-macos-arm64.tar.gz` for a Mac with an Apple processor (put its name in the first line, and before it write `xattr -c yumiscript-VERSION-macos-arm64.tar.gz`: that takes off the mark "downloaded from the internet", with which the Mac stops programs). On Windows unpack `yumiscript-VERSION-windows-x86_64.zip`, start `start.cmd` and go on with step 2 in its window.

```sh
tar xzf yumiscript-*-linux-x86_64.tar.gz
cd yumiscript-*/ && export PATH="$PWD:$PATH" && cd ..
yumiscript version
```

```text
YumiScript [VERSION] (self-hosted: YumiScript command line, compiler and VM)
```

The second line tells the terminal where `yumiscript` is, until this window is closed; how to keep it: [GETTING_STARTED.md](GETTING_STARTED.md), section 1.

Nothing else is to be installed; `yumiscript doctor` says whether databases (`sqlite3`) and `https://` (`openssl`, a part of the archives for the Mac and Windows) have what they need. Building the tools from the source, and VS Code: `docs/GETTING_STARTED.md`.

## Step 2. The first program

All projects of this tutorial lie side by side in the folder `work`, and every step begins there.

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

`init` creates a project, `run` runs `src/main.yus`, `test` runs the files under `tests/`.

## Step 3. What the language can do

```yumiscript
let name = "world"
var total = 0
for n in [1, 2, 3] {
    total += n
}
fn double(x: int) -> int {
    return x * 2
}
print(f"Hello, $name, sum ${double(total)}")
for i, word in ["one", "two"] { print(i, word) }
for city, people in {"Rome": 3, "Oslo": 1} { print(city, people) }
```

In a text with `f` in front, `$name` is a variable and `${...}` any expression. `for a, b in E` gives WHERE and WHAT: the number from 0 and the item, or the key and the value of a map; it does not take a list inside the list apart (`for a, b in [[1, 2]]` gives `0` and `[1, 2]`, Python gives 1 and 2).

`let` is a value that cannot change; `var` can. A comment starts with `#` or `//`. `/` gives a fraction, `7 div 2` the whole part, `%` the remainder. `xs[1:3]` is a part of a list, `xs.add(x)` puts an item at the end: [Texts, lists and maps](TEXT_LISTS_MAPS_EN.md). A short function without a name is `fn(x) => x + 1`. The ready modules (`math`, `files`, `random` ...) need no import: `math.sqrt(81)`. The whole syntax is on one page: `docs/SYNTAX_REFERENCE.md`; practice: `docs/EXERCISES.md`.

## Step 4. Split a program into files

In a new folder:

```sh
mkdir -p ~/work/files && cd ~/work/files
```

`lib.yus`:

```yumiscript file=lib.yus check
fn greet(name) {
    return "Hello, " + name
}
```

`main.yus`:

```yumiscript check file=main.yus
import "lib.yus" as lib
print(lib.greet("YumiScript"))
```

```sh
yumiscript run main.yus
```

```text
Hello, YumiScript
```

`import "file.yus" as alias` loads a file next to the current one; names that start with `_` stay private.

## Step 5. A website, an API, a bot

```sh
cd ~/work
yumiscript init site --template website
yumiscript init api --template api
yumiscript init bot --template telegram
cd site
```

```sh server
yumiscript dev
```

Open the address that it prints; a changed file starts the site again by itself. Ctrl+C ends it.

<!-- test: stop -->

Each template has a `README.md` with the run instructions. The REST API needs `YUMI_API_TOKEN` (a long random string you invent): `GET /health` is open, `/items` needs the header `Authorization: Bearer <token>`. For the bot, get a token from @BotFather and keep it in `TELEGRAM_BOT_TOKEN`; run one instance per token. `yumiscript telegram-sim` is a fake Telegram on 127.0.0.1 that lets you test a bot without a token (see `TUTORIAL_RU.md`, step 6, for the scenario file).

## Step 6. A database

The program says what a table looks like. The table is made at the first start; a column that you add later is there at the next one.

```sh
mkdir -p ~/work/base && cd ~/work/base
```

`base.yus`:

```yumiscript check file=base.yus
let db = database.open("app.sqlite")
let notes = database.model(db, "notes", {"title": "text"})
database.save(notes, {"title": "first"})
print(database.all(notes))
```

```sh
yumiscript run base.yus
```

```text
[{id: 1, title: first}]
```

SQLite needs the system program `sqlite3` (3.35 or newer). PostgreSQL uses a `postgresql://...` address and the same calls.

## Step 7. If something does not work

- `yumiscript doctor` checks the installation.
- An error message names the file and the line: start there. In a terminal a `Hint:` line under the message may name the likely cause (a mistyped name, `//` used for division, a wrong command). `YUMI_HINTS=0` switches the hints off.
- A port is taken: `export YUMI_PORT=8200`.
- `KNOWN_LIMITATIONS.md` lists what is known not to work.

## Where to go next

- `docs/TEXT_LISTS_MAPS_EN.md`: texts, lists and maps on one page.
- `docs/TUTORIAL_WEBAPP_EN.md`: a web application in an hour (database, login with a password, JSON API, tests, HTTPS).
- `docs/TUTORIAL_UI_EN.md`: a window, buttons and a small game for the computer, the browser and Android.
- `docs/README_DOCS.md`: which document to open for what.

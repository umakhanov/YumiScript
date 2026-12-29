# Getting started with YumiScript

YumiScript is a small programming language (files end in `.yus`) with its own compiler, virtual machine, command line and standard library, all written in YumiScript. This page takes you from the download to a running program. It needs no administrator rights, and nothing is installed. The commands are written for Linux x86-64; the archives for a Mac with an Apple processor and for Windows hold the same tool.

## 1. Unpack

Download the archive for your system from the release page.

**Linux x86-64.** Open a terminal in the folder with the archive:

```sh
tar xzf yumiscript-*-linux-x86_64.tar.gz
cd yumiscript-*/ && export PATH="$PWD:$PATH" && cd ..
yumiscript version
```

```text
YumiScript [VERSION] (self-hosted: YumiScript command line, compiler and VM)
```

The second line tells the terminal where the command `yumiscript` is, until the window is closed. To keep it for good, once:

```sh
echo "export PATH=\"$(dirname "$(command -v yumiscript)"):\$PATH\"" >> ~/.bashrc
```

**Mac with an Apple processor:** the same with `yumiscript-*-macos-arm64.tar.gz`, in the Terminal; the last file is `~/.zshrc`. Before `tar` write `xattr -c yumiscript-*-macos-arm64.tar.gz`, and do not unpack with a double click: the programs have no paid signature of Apple, and macOS stops them when they carry the mark "downloaded from the internet". This command takes it off the one file; no security setting is to be changed. **Windows 10 and 11:** `yumiscript-VERSION-windows-x86_64.zip`, *Extract All*, then a double click on `start.cmd`: a window in which `yumiscript` works. It changes nothing in Windows; the page `README.txt` in the folder says how to add the folder to PATH yourself. The archives were tested on macOS 15.8 and 27.2 and on Windows Server 2025.

The folder holds the tools, the helpers, the templates, the pages and the examples. It can be moved, and to remove YumiScript you delete it. Two things may come from your system. Databases use its SQLite library, which macOS, Windows 10 and 11 and most kinds of Linux have; without it they use the program `sqlite3` (3.35 or newer). `https://` addresses and bots need the program `openssl` (3.0 or newer): the archives for the Mac and for Windows bring it, on Linux it is a part of nearly every system. `yumiscript doctor` names what is missing and how to get it.

**VS Code.** The archive holds `yumiscript.vsix`: in the editor open Extensions, the three dots, *Install from VSIX* (or run `code --install-extension yumiscript-*/yumiscript.vsix`). Nothing is set up: the extension finds the unpacked folder `yumiscript-VERSION` in the home folder, in the downloads or beside the project, and says so when there is none. It gives colours, errors with their hints while you type (in Russian too), the list behind a dot, F12 and F2 over all files of the folder, order on saving, a run button and a debugger with breakpoints and values. Any other editor with language servers: the command is `yumiscript lsp`; the debugger is `yumiscript debug --dap`.

## 2. Your first program

Write a file `first.yus` with any text editor, in the folder where the terminal is:

```yumiscript file=first.yus
let name = "world"
var total = 0
for n in [1, 2, 3] {
    total += n
}
print(f"Hello, $name, sum $total")
```

```sh
yumiscript run first.yus
```

```text
Hello, world, sum 6
```

`let` makes a value that cannot change, `var` one that can. A program of its own, one file that runs without YumiScript:

```sh
yumiscript build first.yus -o first
./first
```

```text
first
Hello, world, sum 6
```

`yumiscript build` makes a program for the system it runs on; `--target=x86_64-linux`, `aarch64-linux`, `x86_64-windows` or `aarch64-macos` makes one for another system, `--web` a page.

## 3. A project

```sh
yumiscript init hello
cd hello
yumiscript run
yumiscript test
```

```text
[ANY]/hello
Hello, YumiScript!
PASS [ANY]/hello/tests/test_main.yus
1/1 passed
```

`init` creates a program (`src` folder) and one test (`tests` folder), `run` runs the program, `test` runs the files under `tests/`.

## 4. Commands you will use

| Command | What it does |
|---|---|
| `yumiscript run FILE.yus` | compile to bytecode and run it on the YumiScript VM |
| `yumiscript build FILE.yus -o PROGRAM` | a native static executable (with `std.clib` a dynamic one: the loader of the system opens the C library) |
| `yumiscript check FILE.yus` | find errors without running |
| `yumiscript test [DIR]` | run the `test_*.yus` files |
| `yumiscript fmt`, `yumiscript lint` | format and lint |
| `yumiscript fix` | show where a program uses an older way and what replaces it; `--write` changes the files |
| `yumiscript init NAME --template T` | a project: `notes`, `api`, `website`, `ui`, `desktop`, `mobile`, `game2d`, `game3d`, `automation`, `game`, `ai`, `telegram`, `fullstack`, `miniapp`, `platform` |
| `yumiscript doctor` | what the installation can and cannot do |

## 5. When something goes wrong

In a terminal an error message ends with a `Hint:` line that says what to do. A `note:` stands before the output of a program that runs but does something else than it seems to (a `$name` in a text without `f`, `xs.sort()` whose answer nobody keeps, `//` read as a comment). Hints and notes are Russian on a system set to Russian (`LC_ALL`, `LC_MESSAGES`, `LANG`), `YUMI_LANG=ru` or `en` chooses the language; the message itself is always English, programs read it. A program on Windows finds the region setting of the user in `LANG` when nobody has set it. `YUMI_HINTS=0` switches the hints off, `YUMI_HINTS=1` forces them when the output goes to a file. `yumiscript doctor` shows whether the helpers and the system programs `sqlite3` and `openssl` were found.

## 6. Where to go next

- `docs/FIRST_DAY_EN.md` – the language of the first day: fifteen ideas and five programs (Russian: `docs/FIRST_DAY_RU.md`).
- `docs/TUTORIAL_WEBAPP_EN.md` – a web application in an hour: database, login, JSON API, tests, HTTPS (Russian: `docs/TUTORIAL_WEBAPP_RU.md`).
- `docs/TUTORIAL_UI_EN.md` – a window, buttons and a small game for the computer, the browser and Android (Russian: `docs/TUTORIAL_UI_RU.md`).
- `docs/MOTION_EN.md` – a page with movement: one short example for every effect (Russian: `docs/MOTION_RU.md`).
- `docs/README_DOCS.md` – which document to open for what.
- `docs/TUTORIAL_EN.md` – the guided tour (Russian: `TUTORIAL_RU.md`).
- `docs/EXERCISES.md` – ten exercises with checked solutions in `examples/exercises/`.
- `docs/SYNTAX_REFERENCE.md` – the whole syntax on one page.
- `STANDARD_LIBRARY.md`, `LANGUAGE_SPEC.md`, `KNOWN_LIMITATIONS.md`.

If something fails, `KNOWN_LIMITATIONS.md` lists what is known; the error message always names a file and a line.

## 7. Building the tools from the source

Only for those who want to change YumiScript itself. From the release page take `YumiScript-VERSION.zip` (the source), `yumiscript-linux-x86_64` (the command line) and `yumic-linux-x86_64` (the compiler) into one empty folder. They can be checked against `SHA256SUMS`: `sha256sum -c SHA256SUMS --ignore-missing`.

```sh source
chmod +x yumiscript-linux-x86_64 yumic-linux-x86_64
unzip -q YumiScript-*.zip
YUMI_YUMIC=$PWD/yumic-linux-x86_64 ./yumiscript-linux-x86_64 dist yumiscript -o "$HOME/yumiscript/bin"
"$HOME/yumiscript/bin/yumiscript" version
```

`dist` builds the other tools and the helpers in about 15 seconds and copies the project templates next to them. No `unzip`? `python3 -m zipfile -e YumiScript-*.zip .` unpacks the same archive.

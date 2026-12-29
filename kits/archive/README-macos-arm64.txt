YUMISCRIPT для Mac с процессором Apple (M1 и новее): всё готово, ничего собирать не надо
====================================================================================

1. Откройте программу «Терминал» и вставьте (файл лежит в «Загрузках»):

    cd ~/Downloads; xattr -c yumiscript-VERSION-macos-arm64.tar.gz; tar xzf yumiscript-VERSION-macos-arm64.tar.gz

2. Первая программа. Она уже лежит в папке, это файл first.yus с одной строкой:

    ./yumiscript-VERSION/yumiscript run yumiscript-VERSION/first.yus

Распаковывайте именно этой строкой, а не двойным нажатием: у программ YumiScript нет платной подписи Apple, и Mac остановит их, если на них осталась пометка «скачано из интернета». Команда xattr снимает её с этого одного файла.
Если это уже случилось, удалите папку yumiscript-VERSION и повторите строку 1. Настройки защиты Mac менять не нужно.

Дальше:

    ./yumiscript-VERSION/yumiscript run yumiscript-VERSION/examples/first_day/4_site.yus     свой сайт: откройте http://127.0.0.1:8000 (остановить: Ctrl+C)
    ./yumiscript-VERSION/yumiscript build yumiscript-VERSION/first.yus -o first              отдельная программа для Mac; для Windows добавьте --target=x86_64-windows, для Linux --target=x86_64-linux
    ./yumiscript-VERSION/yumiscript doctor                                                чего не хватает системе

Редактор VS Code:  Extensions, три точки, Install from VSIX, файл yumiscript-VERSION/yumiscript.vsix
Чтобы писать просто yumiscript в этом окне Терминала:  export PATH="$PWD/yumiscript-VERSION:$PATH"
С чего учиться:  docs/FIRST_DAY_RU.md
Для баз данных, адресов https:// и ботов ставить ничего не нужно: SQLite есть в macOS, OpenSSL лежит в папке helpers.
Программу, которая ходит на https:// или к боту, отдавайте вместе с папкой helpers: yumiscript build кладёт её рядом.
Папку можно перенести куда угодно. Чтобы удалить YumiScript, удалите папку.
Проверено на MacBook Air с M2, macOS 27.2 (кандидат 1.0.0-rc.3, 89 проверок) и под моделью macOS на Linux.


YUMISCRIPT for a Mac with an Apple processor (M1 and newer): ready to use, nothing to build
========================================================================================

1. Open the program Terminal and paste (the file is in Downloads):

    cd ~/Downloads; xattr -c yumiscript-VERSION-macos-arm64.tar.gz; tar xzf yumiscript-VERSION-macos-arm64.tar.gz

2. Your first program. It is in the folder already, the file first.yus with one line:

    ./yumiscript-VERSION/yumiscript run yumiscript-VERSION/first.yus

Unpack it with this line and not with a double click: the programs of YumiScript have no paid signature of Apple, and the Mac stops them when they carry the mark "downloaded from the internet". The command xattr takes it off this one file.
If that has happened, delete the folder yumiscript-VERSION and repeat line 1. The security settings of the Mac need no change.

Then:

    ./yumiscript-VERSION/yumiscript run yumiscript-VERSION/examples/first_day/4_site.yus     a site: open http://127.0.0.1:8000 (to stop: Ctrl+C)
    ./yumiscript-VERSION/yumiscript build yumiscript-VERSION/first.yus -o first              a program of its own for the Mac; for Windows add --target=x86_64-windows, for Linux --target=x86_64-linux
    ./yumiscript-VERSION/yumiscript doctor                                                what your system lacks

The editor VS Code:  Extensions, three dots, Install from VSIX, the file yumiscript-VERSION/yumiscript.vsix
To write just yumiscript in this window of the Terminal:  export PATH="$PWD/yumiscript-VERSION:$PATH"
Where to begin:  docs/FIRST_DAY_EN.md
Databases, https:// addresses and bots need nothing to be installed: macOS has SQLite, OpenSSL lies in the folder helpers.
Give a program that asks https:// addresses or is a bot away together with the folder helpers: yumiscript build puts it beside the program.
The folder can be moved. To remove YumiScript, delete it.
Tested on a MacBook Air with an M2, macOS 27.2 (the candidate 1.0.0-rc.3, 89 checks), and under a model of macOS on Linux.

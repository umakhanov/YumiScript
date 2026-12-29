YUMISCRIPT для Linux x86-64: всё готово, ничего собирать не надо
============================================================

Первая программа. Создайте файл first.yus с одной строкой:

    print("Привет!")

и запустите его из папки, в которой он лежит (путь к yumiscript у вас может быть другим):

    ./yumiscript-VERSION/yumiscript run first.yus

Дальше:

    ./yumiscript-VERSION/yumiscript run yumiscript-VERSION/examples/first_day/4_site.yus     свой сайт: откройте http://127.0.0.1:8000
    ./yumiscript-VERSION/yumiscript build first.yus -o first                             отдельная программа, её можно отдать другому
    ./yumiscript-VERSION/yumiscript doctor                                                чего не хватает системе

Редактор VS Code:  Extensions, три точки, Install from VSIX, файл yumiscript-VERSION/yumiscript.vsix (или: code --install-extension yumiscript-VERSION/yumiscript.vsix)
Чтобы писать просто yumiscript из любой папки:  export PATH="$PWD/yumiscript-VERSION:$PATH"
С чего учиться:  docs/FIRST_DAY_RU.md
Папку можно перенести куда угодно. Чтобы удалить YumiScript, удалите папку.
sqlite3 нужен только базам данных, openssl только адресам https:// и ботам; остальному не нужно ничего.


YUMISCRIPT for Linux x86-64: ready to use, nothing to build
=======================================================

Your first program. Make a file first.yus with one line:

    print("Hello!")

and start it from its folder (your path to yumiscript may be another one):

    ./yumiscript-VERSION/yumiscript run first.yus

Then:

    ./yumiscript-VERSION/yumiscript run yumiscript-VERSION/examples/first_day/4_site.yus     a site: open http://127.0.0.1:8000
    ./yumiscript-VERSION/yumiscript build first.yus -o first                             a program of its own, to give to others
    ./yumiscript-VERSION/yumiscript doctor                                                what your system lacks

The editor VS Code:  Extensions, three dots, Install from VSIX, the file yumiscript-VERSION/yumiscript.vsix (or: code --install-extension yumiscript-VERSION/yumiscript.vsix)
To write just yumiscript in every folder:  export PATH="$PWD/yumiscript-VERSION:$PATH"
Where to begin:  docs/FIRST_DAY_EN.md
The folder can be moved. To remove YumiScript, delete it.
sqlite3 is needed only for databases, openssl only for https:// addresses and bots; everything else needs nothing.

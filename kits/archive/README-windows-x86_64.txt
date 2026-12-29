YUMISCRIPT для Windows 10 и 11 (x86-64): всё готово, ничего собирать не надо
========================================================================

1. Нажмите на файл yumiscript-VERSION-windows-x86_64.zip правой кнопкой, выберите «Извлечь все» и откройте папку yumiscript-VERSION.
2. Дважды нажмите start.cmd. Откроется окно, в котором уже можно писать команды. Первая программа лежит рядом, это файл first.yus с одной строкой:

    yumiscript run first.yus

Windows может один раз спросить, запускать ли start.cmd: у программ YumiScript нет платной подписи. Это обычный вопрос о файле из интернета, ответ «Выполнить» действует
только на этот файл. Если Windows не разрешает запуск совсем, защиту не отключайте: на таком компьютере эта версия не подходит.

Дальше, в том же окне:

    yumiscript run examples/first_day/4_site.yus     свой сайт: откройте http://127.0.0.1:8000 (остановить: Ctrl+C)
    yumiscript build first.yus                       отдельная программа first.exe, её можно отдать другому
    yumiscript doctor                                 чего не хватает системе

Свои программы можно писать в Блокноте и сохранять в эту папку с именем вроде my.yus (в окне сохранения выберите «Все файлы»).
start.cmd ничего не устанавливает и ничего не меняет в Windows: слово yumiscript работает только в его окне. Если хотите, чтобы оно работало везде, добавьте папку сами:
меню «Пуск», наберите «переменные среды», «Изменение переменных среды текущего пользователя», Path, «Изменить», «Создать», путь к папке yumiscript-VERSION.
Редактор VS Code:  Extensions, три точки, Install from VSIX, файл yumiscript.vsix. Папку yumiscript-VERSION он найдёт сам в «Загрузках» и в домашней папке; другое место укажите в настройке yumiscript.path.
С чего учиться:  docs\FIRST_DAY_RU.md
Чтобы удалить YumiScript, удалите папку.
Для баз данных, адресов https:// и ботов ставить ничего не нужно: SQLite есть в Windows, OpenSSL лежит в папке helpers. Проверить: yumiscript doctor.
Программу, которая ходит на https:// или к боту, отдавайте вместе с папкой helpers: yumiscript build кладёт её рядом.
Проверено на Windows Server 2025 (76 проверок) и под Wine на Linux.


YUMISCRIPT for Windows 10 and 11 (x86-64): ready to use, nothing to build
======================================================================

1. Click the file yumiscript-VERSION-windows-x86_64.zip with the right button, choose "Extract All" and open the folder yumiscript-VERSION.
2. Double click start.cmd. A window opens where you can write commands. The first program is there already, the file first.yus with one line:

    yumiscript run first.yus

Windows may ask once whether to run start.cmd: the programs of YumiScript have no paid signature. It is the usual question about a file from the internet; the answer "Run" is
for this file only. If Windows does not allow it at all, do not switch its protection off: this version is not for that computer.

Then, in the same window:

    yumiscript run examples/first_day/4_site.yus     a site: open http://127.0.0.1:8000 (to stop: Ctrl+C)
    yumiscript build first.yus                       a program of its own, first.exe, to give to others
    yumiscript doctor                                 what your system lacks

You can write programs in Notepad and save them in this folder with a name like my.yus (choose "All files" when you save).
start.cmd installs nothing and changes nothing in Windows: the word yumiscript works in its window only. If you want it everywhere, add the folder yourself:
the Start menu, type "environment variables", "Edit environment variables for your account", Path, "Edit", "New", the path of the folder yumiscript-VERSION.
The editor VS Code:  Extensions, three dots, Install from VSIX, the file yumiscript.vsix. It finds the folder yumiscript-VERSION in Downloads and in your home folder; name another place in the setting yumiscript.path.
Where to begin:  docs\FIRST_DAY_EN.md
To remove YumiScript, delete the folder.
Databases, https:// addresses and bots need nothing to be installed: Windows has SQLite, OpenSSL lies in the folder helpers. To check: yumiscript doctor.
Give a program that asks https:// addresses or is a bot away together with the folder helpers: yumiscript build puts it beside the program.
Tested on Windows Server 2025 (76 checks) and under Wine on Linux.

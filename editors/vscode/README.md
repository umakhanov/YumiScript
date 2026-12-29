# YumiScript for VS Code

**По-русски**

1. Скачайте архив `yumiscript-VERSION` для своей системы (macOS, Windows или Linux) со страницы выпуска и распакуйте его в домашнюю папку или в «Загрузки»: `tar xzf yumiscript-*.tar.gz` (в Windows «Извлечь все»). Больше ничего настраивать не надо: расширение само найдёт программу.
2. Откройте папку, создайте файл `first.yus`, напишите `print("Привет!")`.
3. Нажмите треугольник справа вверху. Стрелка рядом с ним предлагает отладку: щёлкните слева от номера строки, появится красная точка, программа остановится на ней и покажет значения.

Ошибка подчёркивается, пока вы пишете; наведите мышь, и появится подсказка. После точки (`xs.`) появляется список того, что можно сделать. F2 переименовывает имя во всех файлах папки, F12 переходит туда, где оно создано. При сохранении файл выравнивается.
Если YumiScript лежит в другом месте, укажите его в настройке `yumiscript.path`. Язык подсказок: `yumiscript.language`.

Сайты и программы с базой тоже останавливаются на красных точках; программы с окном запускаются, но не останавливаются. Проверено в редакторе на Linux; на настоящих Windows и macOS ещё нет.

**In English**

1. Download the archive `yumiscript-VERSION` for your system (macOS, Windows or Linux) from the release page and unpack it in your home folder or in Downloads: `tar xzf yumiscript-*.tar.gz` (on Windows Extract All). Nothing else is to be set up: the extension finds the program.
2. Open a folder, make a file `first.yus`, write `print("Hello!")`.
3. Press the triangle at the upper right. The arrow beside it offers debugging: click left of a line number, a red dot appears, the program stops there and shows its values.

A mistake is underlined while you type; point at it to read the hint. Behind a dot (`xs.`) stands the list of what can be done. F2 renames in all files of the folder, F12 goes to where a name was made. Saving puts the lines in order.
If YumiScript is somewhere else, name it in the setting `yumiscript.path`. The language of the hints: `yumiscript.language`.

Sites and programs with a database stop at red dots too; programs with a window run, but do not stop. Tested in the editor on Linux; not yet on real Windows and macOS.

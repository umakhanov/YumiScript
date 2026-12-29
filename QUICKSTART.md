# Первая программа

Нужен архив для вашей системы со страницы выпуска. Устанавливать ничего не надо.

## 1. Распаковать

**Linux.** Откройте терминал в папке, куда скачан архив, и выполните:

```sh
tar xzf yumiscript-*-linux-x86_64.tar.gz
cd yumiscript-*/ && export PATH="$PWD:$PATH" && cd ..
yumiscript version
```

```text
YumiScript [VERSION] (self-hosted: YumiScript command line, compiler and VM)
```

Вместо `[VERSION]` у вас будет номер версии. Вторая строка говорит терминалу, где лежит команда `yumiscript`. Он помнит это, пока окно открыто. Чтобы помнил всегда, выполните один раз:

```sh
echo "export PATH=\"$(dirname "$(command -v yumiscript)"):\$PATH\"" >> ~/.bashrc
```

**Mac с процессором Apple.** То же самое с архивом `yumiscript-*-macos-arm64.tar.gz`, только вместо `~/.bashrc` файл называется `~/.zshrc`. Перед `tar` напишите `xattr -c yumiscript-*-macos-arm64.tar.gz`: команда снимает с файла пометку «скачано из интернета», иначе Mac остановит программы. Двойным нажатием не распаковывайте. **Windows.** `yumiscript-…-windows-x86_64.zip`: «Извлечь все», потом `start.cmd`, и в его окне работает команда `yumiscript`. Архивы проверены на macOS 15.8 и 27.2 и на Windows Server 2025.

## 2. Написать и запустить

В любом текстовом редакторе создайте файл `first.yus` и сохраните его как обычный текст, в той папке, где открыт терминал:

```yumiscript file=first.yus
let name = "Аня"
print(f"Привет, $name")
```

```sh
yumiscript run first.yus
```

```text
Привет, Аня
```

`let` запоминает значение под именем, `print` показывает, а `f` перед кавычками ставит значение на место `$name`. Измените имя и запустите ещё раз. Для письма или страницы в несколько строк есть `f"""` … `"""`: [язык первого дня](docs/FIRST_DAY_RU.md), часть 4.

## 3. Попробовать готовое

В архиве лежат примеры. Калькулятор считает то, что вы напишете, например `2 + 3` с пробелами, и заканчивается, когда нажать Enter в пустой строке:

```sh answers=2_+_3|10_/_4|
yumiscript run yumiscript-*/examples/first_day/1_calculator.yus
```

Ещё двенадцать коротких программ, по одной каждого вида: сайт, API, бот, окно, команда, база, игра, ИИ, данные, фоновая работа, телефон, браузер. Их список: [examples/kinds](examples/kinds/README.md).

Дальше: [язык первого дня](docs/FIRST_DAY_RU.md), 15 идей и пять программ.

## 4. Проект

Когда файлов становится несколько, удобнее проект. Заготовка «заметки» это маленький сайт с базой данных, ей нужен SQLite: он уже есть в macOS, Windows 10 и 11 и почти в каждом Linux (если нет, `yumiscript doctor` скажет, как поставить):

```sh
yumiscript init notes --template notes
cd notes
yumiscript test
```

```text
[ANY]/notes
PASS [ANY]/notes/tests/test_notes.yus
1/1 passed
```

```sh server
yumiscript dev
```

```text
http://127.0.0.1:8123
...
```

Откройте <http://127.0.0.1:8123> и создайте заметку. Потом измените заголовок в `src/notes.yus` (строка `let heading`) и сохраните: программа перезапустится сама, обновите страницу, заметка на месте. Остановить: Ctrl+C.

<!-- test: stop -->

Что лежит в проекте: `src/main.yus` запускает сайт, `src/notes.yus` строит страницу, в `src/validate.yus` правило для заголовка, в `tests` проверка.

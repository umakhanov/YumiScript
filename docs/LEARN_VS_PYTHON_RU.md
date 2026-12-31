# YumiScript и Python: что встречает новичок в первые недели

Честное сравнение для того, кто выбирает первый язык. Каждый пример на этой странице запускает тест, и под ним стоит то, что он печатает.

**Как считали.** Для каждой темы выписано, что новому человеку надо узнать, чтобы написать пример и не попасть в ловушку. Меньше пунктов у YumiScript значит «проще», поровну «одинаково», больше «сложнее». Списки составил автор языка, их видно в таблице, и с ними можно спорить. **Это счёт признаков, а не опыт: проще ли YumiScript для людей, пока не проверено.** Для проверки есть набор [kits/beginners](../kits/beginners/README_RU.md).

**Итог: из 35 тем проще 18, одинаково 12, сложнее 5.** Темы 32–35 добавлены 2026-12-24, когда появились `json.save`, новый `find` и равенство `struct`. Потом тема 18 перешла из «сложнее» в «одинаково»: список собирает обычный `for`. Сто задач, решённых на обоих языках и посчитанных: [TASKS_100.md](TASKS_100.md).

| № | Тема | Python: что узнать | YumiScript: что узнать | YumiScript |
|---|---|---|---|---|
| 1 | Показать на экране | 1: `print(...)` | 1: `print(...)` | одинаково |
| 2 | Что относится к `if`: отступы и скобки | 2: двоеточие; одинаковые отступы | 2: `{`; `}` | одинаково |
| 3 | Переменные | 1: `x = 1` | 2: `let x = 1`; `var x = 1` | сложнее |
| 4 | Значение внутри текста | 1: `f"{x}"` | 1: `f"${x}"` | одинаково |
| 5 | Ввод и число из текста | 2: `input`; `int` | 2: `input`; `int` | одинаково |
| 6 | Деление | 3: `/`; `//`; `%` | 4: `/`; `div`; `%`; `//` это заметка | сложнее |
| 7 | Ничего: `None` и `null` | 2: `None`; `is None` | 1: `null` | проще |
| 8 | Равно и то же самое | 2: `==`; `is` | 1: `==` | проще |
| 9 | Второе имя для списка | 3: `b = a` это тот же список; `a.copy()`; `deepcopy` для списка в списке | 1: `b = a` это копия | проще |
| 10 | Список как значение по умолчанию | 2: он общий для всех вызовов; приём `xs=None` | 0: ничего | проще |
| 11 | Функция получает список | 1: функция меняет чужой список | 1: функция отдаёт новый | одинаково |
| 12 | Изменить внешнюю переменную из функции | 2: `global`; `nonlocal` | 0: ничего | проще |
| 13 | Где живёт имя | 1: внутри функции | 2: внутри `{ }`; объявить выше, если нужно после | сложнее |
| 14 | Перебор с номером | 3: `range`; `enumerate`; два имени | 2: `range`; два имени | проще |
| 15 | Между двумя числами | 1: `0 < x < 10` | 1: `0 < x < 10` | одинаково |
| 16 | Добавить в список | 1: `append` | 2: `add`; список через `var` | сложнее |
| 17 | Отсортировать | 2: `xs.sort()` меняет и отдаёт `None`; `sorted(xs)` | 1: `xs.sort()` даёт новый | проще |
| 18 | Новый список из старого | 2: `[f(x) for x in xs]`; `if` в конце | 2: `[for x in xs { f(x) }]`; `if` внутри | одинаково |
| 19 | Часть списка или текста | 1: `xs[a:b]` | 1: `xs[a:b]` | одинаково |
| 20 | Словарь | 4: `d[key]`; `get`; `in`; `items()` | 4: `d[key]`; `get`; `in`; два имени в `for` | одинаково |
| 21 | Своя функция | 2: `def`; `return` | 2: `fn`; `return` | одинаково |
| 22 | Свой класс | 4: `class`; `__init__`; `self` в каждой функции; `self.name` | 2: `class Имя(поля)`; `self.name` | проще |
| 23 | Главная часть программы | 1: `if __name__ == "__main__":` | 0: ничего | проще |
| 24 | Готовые модули | 3: `import math`; `from math import sqrt`; `import ... as ...` | 1: `math.sqrt` | проще |
| 25 | Поймать ошибку | 3: `try`; `except`; вид ошибки: `ValueError` | 2: `try`; `catch имя` | проще |
| 26 | Файл | 4: `open`; `with`; `encoding="utf-8"`; `read` и `write` | 2: `files.read_text`; `files.write_text` | проще |
| 27 | Типы | 2: `x: int` ничего не проверяет; отдельная программа для проверки | 1: `x: int` проверяется | проще |
| 28 | Несколько дел сразу | 4: `async def`; `await`; `asyncio.run`; `gather` | 1: `tasks.map` | проще |
| 29 | Библиотеки для бота, сайта, окна | 4: `venv`; включить его; `pip install`; `requirements.txt` | 1: уже внутри | проще |
| 30 | Отдать программу другому человеку | 2: `pip install pyinstaller`; `pyinstaller app.py` | 1: `yumiscript build app.yus` | проще |
| 31 | Найти ответ в интернете | 1: поиск | 3: документация YumiScript; спросить некого; старых ответов нет | сложнее |
| 32 | Данные в файле JSON | 4: `import json`; `open` с `with`; `encoding`; `dump` и `load` | 2: `json.save`; `json.load` | проще |
| 33 | На каком месте стоит | 2: `index`; ошибка, если нет | 2: `find`; `null`, если нет | одинаково |
| 34 | Простая запись с полями | 3: `from dataclasses import dataclass`; `@dataclass`; тип у каждого поля | 2: `struct`; `==` у `class` другое | проще |
| 35 | Целое число там, где объявлено дробное | 1: `area(5)` | 1: `area(5)` | одинаково |

## Примеры

### 1. Показать на экране: одинаково

Совпадает буква в букву.

Python:

```python
print("Привет", 3)
```

```text
Привет 3
```

YumiScript:

```yumiscript
print("Привет", 3)
```

```text
Привет 3
```

### 2. Что относится к `if`: отступы и скобки: одинаково

В Python границу показывает отступ, и невидимый лишний пробел меняет смысл или ломает программу. В YumiScript границу видно, но скобку легко забыть закрыть. Число правил одно и то же.

Python:

```python
age = 10
if age < 18:
    print("ученик")
print("конец")
```

```text
ученик
конец
```

YumiScript:

```yumiscript
let age = 10
if age < 18 {
    print("ученик")
}
print("конец")
```

```text
ученик
конец
```

### 3. Переменные: сложнее

В YumiScript надо выбрать одно из двух слов, это лишний шаг в первый же день. Взамен опечатка не создаёт новую переменную: в Python пример молча печатает 0, а в YumiScript `pionts = 10` это ошибка с подсказкой.

Python:

```python
points = 0
pionts = 10
print(points)
```

```text
0
```

YumiScript:

```yumiscript
var points = 0
points = 10
print(points)
```

```text
10
```

### 4. Значение внутри текста: одинаково

Одинаково. Для простого имени есть короткая запись `$x`.

Python:

```python
name = "Аня"
print(f"{name}, {2 + 3}")
```

```text
Аня, 5
```

YumiScript:

```yumiscript
let name = "Аня"
print(f"${name}, ${2 + 3}")
```

```text
Аня, 5
```

### 5. Ввод и число из текста: одинаково

Одинаково: ответ человека всегда текст.

Python:

```python
print(int("12") + 1)
```

```text
13
```

YumiScript:

```yumiscript
print(int("12") + 1)
```

```text
13
```

### 6. Деление: сложнее

Здесь YumiScript хуже. `//` начинает заметку, и `7 // 2` молча даёт 7 (в терминале YumiScript предупреждает). Целое деление пишется словом: `7 div 2`, оно точно для чисел любой величины.

Python:

```python
print(7 / 2, 7 // 2, 7 % 2)
```

```text
3.5 3 1
```

YumiScript:

```yumiscript
print(7 / 2, 7 div 2, 7 % 2)
```

```text
3.5 3 1
```

### 7. Ничего: `None` и `null`: проще

В Python пустоту принято сравнивать особым словом `is`.

Python:

```python
user = None
print(user is None)
```

```text
True
```

YumiScript:

```yumiscript
let user = null
print(user == null)
```

```text
true
```

### 8. Равно и то же самое: проще

В YumiScript нет `is`, поэтому нельзя перепутать.

Python:

```python
a = [1, 2]
b = [1, 2]
print(a == b, a is b)
```

```text
True False
```

YumiScript:

```yumiscript
let a = [1, 2]
let b = [1, 2]
print(a == b)
```

```text
true
```

### 9. Второе имя для списка: проще

Частая ловушка первых недель в Python. В YumiScript копия это копия.

Python:

```python
a = [1, 2]
b = a
b.append(3)
print(a)
```

```text
[1, 2, 3]
```

YumiScript:

```yumiscript
var a = [1, 2]
var b = a
b.add(3)
print(a)
```

```text
[1, 2]
```

### 10. Список как значение по умолчанию: проще

В YumiScript ловушки нет, поэтому и учить нечего.

Python:

```python
def add(x, xs=[]):
    xs.append(x)
    return xs

add(1)
print(add(2))
```

```text
[1, 2]
```

YumiScript:

```yumiscript
fn add(x, xs = []) {
    var all = xs
    all.add(x)
    return all
}
add(1)
print(add(2))
```

```text
[2]
```

### 11. Функция получает список: одинаково

Правило одно, но разное. В YumiScript функция не может испортить чужой список, зато изменённый надо вернуть.

Python:

```python
def clean(xs):
    xs.clear()

mine = [1, 2]
clean(mine)
print(mine)
```

```text
[]
```

YumiScript:

```yumiscript
fn clean(xs) { return [] }
var mine = [1, 2]
mine = clean(mine)
print(mine)
```

```text
[]
```

### 12. Изменить внешнюю переменную из функции: проще

В YumiScript слово не нужно.

Python:

```python
n = 0

def up():
    global n
    n += 1

up()
print(n)
```

```text
1
```

YumiScript:

```yumiscript
var n = 0
fn up() { n += 1 }
up()
print(n)
```

```text
1
```

### 13. Где живёт имя: сложнее

Здесь Python проще: имя из `if` видно и после него. В YumiScript его надо объявить выше. Подсказка об этом есть, но правило лишнее. Помогает `if`, который сам даёт значение.

Python:

```python
age = 10
if age < 18:
    ticket = "детский"
else:
    ticket = "взрослый"
print(ticket)
```

```text
детский
```

YumiScript:

```yumiscript
let age = 10
let ticket = if age < 18 { "детский" } else { "взрослый" }
print(ticket)
```

```text
детский
```

### 14. Перебор с номером: проще

Но есть и обратная ловушка: `for a, b in [[1, 2]]` в Python даёт 1 и 2, а в YumiScript номер 0 и весь список `[1, 2]`.

Python:

```python
for i, name in enumerate(["Аня", "Боря"]):
    print(i, name)
```

```text
0 Аня
1 Боря
```

YumiScript:

```yumiscript
for i, name in ["Аня", "Боря"] { print(i, name) }
```

```text
0 Аня
1 Боря
```

### 15. Между двумя числами: одинаково

Как в школе, в обоих языках.

Python:

```python
x = 50
print(0 < x < 10)
```

```text
False
```

YumiScript:

```yumiscript
let x = 50
print(0 < x < 10)
```

```text
false
```

### 16. Добавить в список: сложнее

В YumiScript список, который растёт, надо объявить через `var`. Python меняет любой.

Python:

```python
xs = [1]
xs.append(2)
print(xs)
```

```text
[1, 2]
```

YumiScript:

```yumiscript
var xs = [1]
xs.add(2)
print(xs)
```

```text
[1, 2]
```

### 17. Отсортировать: проще

В Python два похожих способа с разным смыслом.

Python:

```python
xs = [3, 1, 2]
print(xs.sort())
print(sorted([3, 1, 2]))
```

```text
None
[1, 2, 3]
```

YumiScript:

```yumiscript
let xs = [3, 1, 2]
print(xs.sort())
```

```text
[1, 2, 3]
```

### 18. Новый список из старого: одинаково

В YumiScript это обычный `for` со скобками списка вокруг: порядок слов тот же, что в любом цикле. В Python запись короче, но читается с конца.

Python:

```python
xs = [1, 2, 3, 4]
print([x * x for x in xs if x > 2])
```

```text
[9, 16]
```

YumiScript:

```yumiscript
let xs = [1, 2, 3, 4]
print([for x in xs { if x > 2 { x * x } }])
```

```text
[9, 16]
```

### 19. Часть списка или текста: одинаково

Одинаково. Шага `xs[::2]` в YumiScript нет, перевернуть список можно словом `reverse`.

Python:

```python
print("привет"[0:3], [1, 2, 3][1:])
```

```text
при [2, 3]
```

YumiScript:

```yumiscript
print("привет"[0:3], [1, 2, 3][1:])
```

```text
при [2, 3]
```

### 20. Словарь: одинаково

Почти одинаково.

Python:

```python
ages = {"Аня": 31}
print(ages["Аня"], ages.get("Боря", 0))
for name, age in ages.items():
    print(name, age)
```

```text
31 0
Аня 31
```

YumiScript:

```yumiscript
let ages = {"Аня": 31}
print(ages["Аня"], ages.get("Боря", 0))
for name, age in ages { print(name, age) }
```

```text
31 0
Аня 31
```

### 21. Своя функция: одинаково

Одинаково.

Python:

```python
def area(a, b):
    return a * b

print(area(2, 3))
```

```text
6
```

YumiScript:

```yumiscript
fn area(a, b) { return a * b }
print(area(2, 3))
```

```text
6
```

### 22. Свой класс: проще

Половина слов уходит.

Python:

```python
class Dog:
    def __init__(self, name):
        self.name = name

    def say(self):
        return self.name + ": гав"

print(Dog("Рекс").say())
```

```text
Рекс: гав
```

YumiScript:

```yumiscript
class Dog(name) {
    fn say() { return self.name + ": гав" }
}
print(Dog("Рекс").say())
```

```text
Рекс: гав
```

### 23. Главная часть программы: проще

Программа это просто строки сверху вниз. Но и в YumiScript строки файла выполнятся, если его подключить из другого, а отличить эти случаи нельзя.

Python:

```python
def main():
    print("работаю")


if __name__ == "__main__":
    main()
```

```text
работаю
```

YumiScript:

```yumiscript
print("работаю")
```

```text
работаю
```

### 24. Готовые модули: проще

В YumiScript модуль языка доступен сразу по имени.

Python:

```python
import math
print(math.sqrt(16))
```

```text
4.0
```

YumiScript:

```yumiscript
print(math.sqrt(16))
```

```text
4.0
```

### 25. Поймать ошибку: проще

Начать проще, но выбрать только один вид ошибки в `catch` нельзя: надо смотреть на текст.

Python:

```python
try:
    print(int("два"))
except ValueError:
    print("не число")
```

```text
не число
```

YumiScript:

```yumiscript
try { print(int("два")) } catch problem { print("не число") }
```

```text
не число
```

### 26. Файл: проще

В YumiScript файл закрывается сам, и кодировка всегда UTF-8.

Python:

```python
with open("a.txt", "w", encoding="utf-8") as f:
    f.write("привет")
with open("a.txt", encoding="utf-8") as f:
    print(f.read())
```

```text
привет
```

YumiScript:

```yumiscript
files.write_text("a.txt", "привет")
print(files.read_text("a.txt"))
```

```text
привет
```

### 27. Типы: проще

В Python пометка это заметка для людей. В YumiScript неверное значение сразу ошибка.

Python:

```python
age: int = "десять"
print(age)
```

```text
десять
```

YumiScript:

```yumiscript
let age: int = 10
print(age)
```

```text
10
```

### 28. Несколько дел сразу: проще

В YumiScript обычная функция может ждать, пока идут другие.

Python:

```python
import asyncio


async def slow(n):
    await asyncio.sleep(0.1)
    return n * 10


async def main():
    print(await asyncio.gather(*[slow(n) for n in [1, 2, 3]]))


asyncio.run(main())
```

```text
[10, 20, 30]
```

YumiScript:

```yumiscript native
fn slow(n) {
    time.sleep(0.1)
    return n * 10
}
print(tasks.map([1, 2, 3], slow))
```

```text
[10, 20, 30]
```

### 32. Данные в файле JSON: проще
Python:

```python
import json

with open("todo.json", "w", encoding="utf-8") as file:
    json.dump(["чай"], file, ensure_ascii=False)
with open("todo.json", encoding="utf-8") as file:
    print(json.load(file)[0])
```

```text
чай
```

YumiScript:

```yumiscript native
json.save("todo.json", ["чай"])
print(json.load("todo.json")[0])
```

```text
чай
```

### 33. На каком месте стоит: одинаково
Python:

```python
xs = ["a", "b"]
print(xs.index("b"))
try:
    print(xs.index("c"))
except ValueError:
    print("нет")
```

```text
1
нет
```

YumiScript:

```yumiscript native
let xs = ["a", "b"]
print(xs.find("b"))
let at = xs.find("c")
print(if at == null { "нет" } else { at })
```

```text
1
нет
```

`if xs.find("a")` ловушка: место 0 считается ложью. О ней говорит `yumiscript check`.

### 34. Простая запись с полями: проще
Python:

```python
from dataclasses import dataclass


@dataclass
class Point:
    x: int
    y: int


print(Point(1, 2) == Point(1, 2), Point(1, 2))
```

```text
True Point(x=1, y=2)
```

YumiScript:

```yumiscript native
struct Point(x, y)
print(Point(1, 2) == Point(1, 2), Point(1, 2))
```

```text
true Point(1, 2)
```

Но поля `struct` менять нельзя, для этого есть `class`, а у него `==` сравнивает не поля.

### 35. Целое число там, где объявлено дробное: одинаково
Python:

```python
def area(r: float) -> float:
    return 3.14 * r * r


print(area(5))
```

```text
78.5
```

YumiScript:

```yumiscript native
fn area(r: float) -> float { return 3.14 * r * r }
print(area(5))
```

```text
78.5
```

Внутри `area` это уже `5.0`. Python оставляет `5`, поэтому `print(r)` покажет разное. Число, которое в дробное точно не помещается (`9007199254740993`), это ошибка, а Python промолчит ([YEP-0027](yep/YEP-0027-whole-number-for-a-float.md)).

## Без примеров

**29. Библиотеки для бота, сайта, окна: проще.** Telegram, сайт, SQLite, окна и игры в YumiScript встроены. Но всего остального в Python в тысячи раз больше: на PyPI сотни тысяч пакетов, у YumiScript такого каталога нет.

**30. Отдать программу другому человеку: проще.** Получается один файл. Проверено для Linux x86-64; Windows проверен только под Wine, macOS только на модели.

**31. Найти ответ в интернете: сложнее.** Здесь Python несравнимо сильнее: книги, курсы, ответы на любой вопрос. У YumiScript есть только свои страницы и подсказки в ошибках.

## От пустого компьютера до программы и сайта

Считаются команды в терминале, Linux x86-64. Скачать файл и написать программу нужно в обоих случаях.

До первой программы, Python (в большинстве систем Linux он уже есть):

```sh
python3 first.py
```

До первой программы, YumiScript (скачать один архив, см. [GETTING_STARTED.md](GETTING_STARTED.md)):

```sh
tar xzf yumiscript-1.0.0-linux-x86_64.tar.gz
./yumiscript-1.0.0/yumiscript run first.yus
```

Раньше здесь было пять команд: архив с готовыми программами появился после этого сравнения. Его проверяет `tests/beginner/test_archive.py`.

Дальше до своего сайта, Python (Flask):

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install flask
python site.py
```

Дальше до своего сайта, YumiScript ([программа](../examples/first_day/4_site.yus)):

```sh
./yumiscript-1.0.0/yumiscript run site.yus
```

| Путь | Python | YumiScript | YumiScript |
|---|---|---|---|
| до первой программы | 1 | 2 | сложнее |
| от неё до сайта | 4 | 1 | проще |
| всего | 5 | 3 | проще |

## Что изменено после этого сравнения

- **Установка.** Один архив: распаковать и запустить, две команды вместо пяти.
- **Подсказки по-русски.** Язык берётся из `YUMI_LANG` (`ru` или `en`), без неё из системы. Само сообщение остаётся английским: его читают программы.
- **Одна подсказка о скобке.** Когда известна точная, общей больше нет.
- **`tasks.map(список, функция)`** работает в том же порядке, что `xs.map(функция)`; прежний порядок тоже работает.
- **`random.shuffle(xs)`** даёт новый список в случайном порядке, **`random.sample(xs, 2)`** несколько разных элементов.

- **Целое деление** словом: `7 div 2`. О `//` предупреждает замечание перед запуском.
- **`0 < x < 10`** значит «между», как в школе.

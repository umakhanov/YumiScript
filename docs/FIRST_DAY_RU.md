# Язык первого дня

Пятнадцати идей хватает на калькулятор, список дел, бота, сайт и простую игру. Читайте по одной, запускайте пример, меняйте его. In English: [FIRST_DAY_EN.md](FIRST_DAY_EN.md).

Сначала распакуйте YumiScript и скажите терминалу, где он лежит: [QUICKSTART.md](../QUICKSTART.md), шаг 1, одна минута. Потом запишите пример в файл `first.yus` и скажите `yumiscript run first.yus`. Каждый пример здесь запускает тест, и под примером стоит то, что он печатает.

## 1. Сказать: `print`

`print` показывает то, что стоит в скобках. Текст пишут в двойных кавычках. Всё после `//` компьютер пропускает: это заметка для людей.

```yumiscript
print("Hello!")   // my first program
print("I can count to", 3)
```

```text
Hello!
I can count to 3
```

## 2. Запомнить: `let` и `var`

Дайте значению имя, и им можно пользоваться дальше. `let` значит «это не меняется», `var` значит «это будет меняться». Не знаете, что выбрать, пишите `let`: если понадобится `var`, YumiScript скажет.

```yumiscript
let name = "Ann"
var points = 0
points = 10
print(name, points)
```

```text
Ann 10
```

## 3. Посчитать: числа

`+ - * /` работают как в школе, скобки тоже. Деление всегда даёт число с точкой. `div` даёт целую часть, а `%` остаток: 7 div 2 это 3, и 1 в остатке. `points += 5` значит «прибавь пять к points».

```yumiscript
print(2 + 3 * 4, (2 + 3) * 4)
print(7 / 2, 7 div 2, 7 % 2)
var points = 10
points += 5
print(points)
```

```text
14 20
3.5 3 1
15
```

## 4. Собрать текст: `$`

Поставьте `f` перед кавычками, и `$name` станет значением. Для счёта внутри текста есть `${...}`. У текста есть умения, их зовут через точку.

```yumiscript
let name = "Ann"
let price = 3
print(f"$name pays ${price * 2} euros")
print(name.upper(), "red, green".replace("red", "blue"))
```

```text
Ann pays 6 euros
ANN blue, green
```

Текст в несколько строк стоит в тройных кавычках. Отступ программы в него не попадает.

```yumiscript
let name = "Ann"
let letter = f"""
    Hello, $name!
    Four apples cost ${3 * 4}.
    """
print(letter)
```

```text
Hello, Ann!
Four apples cost 12.
```

## 5. Спросить: `input`

`input` ждёт, пока человек напишет строку и нажмёт Enter. Ответ всегда текст. Чтобы с ним считать, сделайте из него число: `int` для целых, `float` для чисел с точкой. Обратно в текст превращает `str`.

```yumiscript check
let name = input("Your name: ")
let age = int(input("Your age: "))
print(f"$name, in ten years you will be ${age + 10}")
```

```text
Your name: Your age: Ann, in ten years you will be 41
```

Здесь ответили `Ann` и `31`.

## 6. Выбрать: `if`

То, что в фигурных скобках, случится, только если условие верно. Сравнивают так: `==` равно, `!=` не равно, `<`, `>`, `<=`, `>=`. «Между» пишут как в школе: `7 <= age < 18`. Условия соединяют словами `and`, `or`, `not`. Один знак `=` запоминает, два `==` сравнивают.

```yumiscript
let age = 15
if age < 7 {
    print("free")
} else if 7 <= age < 18 and age != 16 {
    print("half price")
} else {
    print("full price")
}
let sign = if age < 18 { "junior" } else { "senior" }
print(sign)
```

```text
half price
junior
```

Последние строки показывают, что `if` может и дать значение.

## 7. Повторять, пока: `while`

`while` повторяет, пока условие верно. `break` выходит из повтора сразу.

```yumiscript
var left = 3
while left > 0 {
    print(left)
    left -= 1
}
print("Go!")
```

```text
3
2
1
Go!
```

Повтор без конца можно остановить клавишами Ctrl+C.

## 8. Много вещей: список

Список держит вещи по порядку. Места считаются с нуля: первая вещь `[0]`, последняя `[-1]`. `len` говорит, сколько их. Список, который меняется, объявляют через `var`.

```yumiscript
var fruit = ["apple", "pear"]
fruit.add("plum")
fruit[0] = "red apple"
print(fruit[0], fruit[-1], len(fruit))
print("pear" in fruit, fruit.join(" and "))
let words = "one two three".split(" ")
print(words)
```

```text
red apple plum 3
true red apple and pear and plum
[one, two, three]
```

## 9. Для каждой: `for`

`for` берёт вещи по одной. С двумя именами он ещё и считает, с нуля. `range(1, 4)` даёт 1, 2, 3: правый край не входит.

```yumiscript
for i, name in ["Ann", "Bo"] { print(i + 1, name) }
var total = 0
for n in range(1, 4) { total += n }
print(total)
```

```text
1 Ann
2 Bo
6
```

## 10. Найти по имени: словарь

Словарь хранит пары «имя и значение», как телефонная книга. `get` даёт запасное значение, если такого имени нет.

```yumiscript
var phones = {"Ann": 112, "Bo": 911}
phones["Eve"] = 103
print(phones["Ann"], phones.get("Tom", 0), "Bo" in phones)
for name, phone in phones { print(name, phone) }
```

```text
112 0 true
Ann 112
Bo 911
Eve 103
```

## 11. Своё действие: `fn`

`fn` даёт имя нескольким строкам. В скобках стоит то, что действию нужно. `return` отдаёт ответ. Функцию пишут выше места, где её зовут.

```yumiscript
fn price(count, one) {
    let sum = count * one
    if count >= 10 { return sum / 2 }
    return sum
}
print(price(2, 30), price(10, 30))
```

```text
60 150.0
```

## 12. Готовые модули

YumiScript уже умеет многое: файлы, случайные числа, даты, сайты, окна. Умения сложены в модули. Назовите модуль, поставьте точку и назовите умение. Устанавливать и подключать ничего не нужно.

```yumiscript
files.write_text("note.txt", "Buy milk")
print(files.read_text("note.txt"))
let dice = random.integer(1, 6)
print(dice >= 1 and dice <= 6)
print(math.sqrt(16))
```

```text
Buy milk
true
4.0
```

Список модулей: [STANDARD_LIBRARY.md](../STANDARD_LIBRARY.md).

## 13. Если не вышло: `try`

Иногда что-то идёт не так: человек написал буквы вместо числа, файла нет. Тогда программа переходит в `catch` и живёт дальше.

```yumiscript
for answer in ["12", "twelve"] {
    try {
        print(int(answer) * 2)
    } catch problem {
        print(f"$answer is not a number")
    }
}
```

```text
24
twelve is not a number
```

## 14. Отдать действие другому

Имя функции без скобок значит «вот действие, позови его сам, когда понадобится». Так кнопке говорят, что делать, а сайту, чем отвечать. Короткое действие можно написать прямо на месте: `fn(n) => ...`.

```yumiscript
fn big(n) { return n > 10 }
let numbers = [4, 25, 12]
print(numbers.keep(big))
print(numbers.map(fn(n) => n * 2))
```

```text
[25, 12]
[8, 50, 24]
```

## 15. Значение по имени

Если у действия много настроек, нужную называют по имени: `имя = значение`. Остальные остаются обычными.

```yumiscript
print("a", "b", end = "!\n")
print([3, 1, 2].sort(reverse = true))
```

```text
a b!
[3, 2, 1]
```

## Пять программ

В них нет ничего, кроме пятнадцати идей: это считает тест.

- [Калькулятор](../examples/first_day/1_calculator.yus): пишете `2 + 3`, получаете ответ.
- [Список дел](../examples/first_day/2_todo.yus): помнит дела до завтра, в файле.
- [Бот в Telegram](../examples/first_day/3_bot.yus): отвечает и считает ваши сообщения.
- [Сайт](../examples/first_day/4_site.yus): гостевая книга с формой, без HTML.
- [Игра](../examples/first_day/5_game.yus): ловите падающие звёзды.

Они лежат в архиве. Запуск из папки, где вы его распаковали: `yumiscript run yumiscript-*/examples/first_day/1_calculator.yus` (в Windows напишите имя папки целиком).

## Если появилась ошибка

Это нормально, ошибки видят все. Сообщение называет файл, строку и место в строке, а под ним стоит `Подсказка:` с советом (на английской системе `Hint:`; язык выбирает и настройка `YUMI_LANG=ru`). Начните с самой верхней строки сообщения.

Одно сообщение удивляет почти всех. Функция ждёт дробное число (`float`), и `half(5)` работает: внутри это `5.0`. А очень большое целое число может дать такой ответ:

```text
n: 9007199254740993 does not fit exactly into a float; float(...) rounds it
```

Дробное число хранит около 16 цифр, и это превратилось бы в соседнее. YumiScript не меняет числа молча. Если соседнее вам подходит, напишите `half(float(9007199254740993))`.

## Остальное потом

- точные правила и весь синтаксис: [SYNTAX_REFERENCE.md](SYNTAX_REFERENCE.md)
- тексты, списки и словари подробнее: кусок `[1:3]`, сортировка, `let a, b = 1, 2`: [TEXT_LISTS_MAPS_RU.md](TEXT_LISTS_MAPS_RU.md)
- окна, кнопки, телефон, игры: [TUTORIAL_UI_RU.md](TUTORIAL_UI_RU.md)
- сайт с базой данных и входом: [TUTORIAL_WEBAPP_RU.md](TUTORIAL_WEBAPP_RU.md)
- классы, `match`, типы `int` и `str`, свои ошибки `throw`: [TUTORIAL_EN.md](TUTORIAL_EN.md)
- задачи с проверкой: [EXERCISES.md](EXERCISES.md)

# Тексты, списки и словари

Повседневная работа на одной странице. In English: [TEXT_LISTS_MAPS_EN.md](TEXT_LISTS_MAPS_EN.md). Каждый пример запускается; импортировать ничего не нужно.

## Тексты

Действие с текстом пишется после него через точку. Сам текст не меняется: вы получаете новый. `split()` делит на слова, `split(", ")` по своему разделителю. `in` спрашивает, есть ли в тексте часть, `[от:до]` берёт кусок, отрицательное место считается с конца.

```yumiscript
let name = "  Ann Lee "
print(name.trim().upper())
let words = "red green blue".split()
print(words, len(words), words[0], words[-1])
print("green" in words, "ree" in "green", "green".find("n"), "green".count("e"))
print("a-b".replace("-", "+"), "photo.png".ends(".png"), "one\ntwo".lines())
print("hello"[0:2], "hello"[2:], "hello"[:-1])
```

## Значения внутри текста

Поставьте перед текстом `f`. `$name` вставляет переменную, `${...}` любое выражение. После двоеточия можно сказать, как показать: `.2f` две цифры после точки, `,` разделить тысячи, `03` дополнить нулями, `>6` и `<6` прижать к краю, `%` проценты.

```yumiscript
let price = 1234.5
let item = "tea"
print(f"$item costs ${price * 2}")
print(f"[${price:.2f}] [${price:,.2f}] [${7:03}] [${item:>6}] [${item:<6}] [${0.256:.1%}]")
```

Длинный текст стоит между тройными кавычками. Пишите его с отступом, как всю программу: этот отступ в текст не попадёт. Мерка здесь закрывающие кавычки.

```yumiscript
let guest = "Аня"
let letter = f"""
    Здравствуйте, $guest!

      Ваш торт готов.
    """
print(letter)
```

Пустая строка остаётся пустой. Строка левее закрывающих кавычек ничего не теряет: тогда общий отступ меньше. Табуляция в одних строках и пробелы в других это ошибка с номером строки. Тройные кавычки внутри текста пишут `\"""`.

## Списки, которые меняются

Объявите список через `var`. `add` добавляет, `insert` вставляет, `remove` убирает элемент по месту и отдаёт его вам. Места считаются с 0. Цикл с двумя именами считает сам.

```yumiscript
var tasks = ["wash", "cook"]
tasks.add("sleep")
tasks.insert(0, "wake up")
let done = tasks.remove(0)
tasks += ["read", "run"]
tasks[0] = "wash up"
print(done, tasks)
for i, task in tasks { print(i + 1, task) }
```

## Новые списки из старых

Эти действия не трогают список, а дают новый. `sort` можно сказать, что сравнивать; `keep` оставляет те элементы, для которых функция отвечает true.

```yumiscript
let numbers = [5, 2, 8, 1]
print(numbers.sort(), numbers.sort(reverse = true), numbers.reverse())
print(numbers.map(fn(n) => n * n), numbers.keep(fn(n) => n > 3))
print(numbers.first(), numbers.last(), numbers[1:3], sum(numbers), numbers.join(", "))
print(numbers.get(1, 0), numbers.get(9, 0))          // 2 0: места 9 нет, поэтому второе
let people = [{"name": "Bo", "age": 27}, {"name": "Ann", "age": 31}]
for p in people.sort(key = fn(p) => p["name"]) { print(p["name"], p["age"]) }
```

## Словари

Словарь находит значение по ключу. `m[key]` для ключа, которого нет, это ошибка, а `m.get(key, 0)` даст 0. `if` может давать значение.

```yumiscript
var stock = {"tea": 4, "milk": 0}
stock["bread"] = 2
stock["tea"] -= 1
print(stock["tea"], stock.get("salt", 0), "salt" in stock)
print(stock.remove("milk"), stock.keys(), stock.values())
for name, count in stock { print(name, if count > 2 { "enough" } else { "buy" }) }
```

Когда ключа или места может не быть, `m?[key]` и `xs?[2]` дают `null`, а `??` подставляет другое значение: `data?["user"]?["name"] ?? "гость"`.

Два словаря складывают знаком `+`. Для ключа, который есть в обоих, берётся правое значение; сами словари не меняются:

```yumiscript
let usual = {"color": "red", "size": 1}
print(usual + {"size": 2})
```

## Копия это копия

Список или словарь во второй переменной живёт сам по себе: изменение одного не видно в другом. Несколько имён могут получить несколько значений сразу.

```yumiscript
var a = [1, 2]
var b = a
b.add(3)
print(a, b)
let low, high = [1, 9]
var x, y = 1, 2
x, y = y, x
print(low, high, x, y)
```

## Считать и упорядочивать

`m.add(key)` прибавляет к числу под ключом 1, `m.add(key, n)` прибавляет n; нового ключа ждать не нужно, он начинается с 0. `top(n)` даёт n самых больших, `sort()` весь словарь по возрастанию значений. Это снова словари, поэтому цикл сразу получает имя и значение.

```yumiscript
var seen = {}
for word in "to be or not to be".split() { seen.add(word) }
for word, times in seen.top(2) { print(word, times) }
print(seen.sort(), seen.sort(key = fn(word, times) => word))
var spent = {"tea": 3}
spent.add("tea", 4.5)
spent.add("bus", 2)
print(spent)
```

## Если что-то не так

| Сообщение | Что сделать |
|---|---|
| `xs is immutable; declare with var to reassign` | напишите `var xs = ...` вместо `let` |
| `a list has no method 'append', it has add, ...` | подсказка под сообщением назовёт нужное: `xs.add(x)` |
| `'first' is a method, call it: .first()` | забыты скобки |
| `words.sort()` стоит отдельной строкой и ничего не меняет | это новый список: `words = words.sort()` |
| `list index out of range` | список короче, чем кажется: посмотрите `len(xs)` |

Точные правила каждого метода: [YEP-0014](yep/YEP-0014-methods-of-values.md). Весь синтаксис: [SYNTAX_REFERENCE.md](SYNTAX_REFERENCE.md).

# Exercises / Задачи

Ten exercises, easiest first. Try each one yourself, then compare with the solution; every solution is also a file in `examples/exercises/` and is run by the documentation tests (the reference and the native compiler must print the same text).
Десять задач от простых к сложным. Сначала решайте сами, потом сравнивайте; каждое решение лежит в `examples/exercises/` и проверяется тестами документации.

## 1. Sum / Сумма
Print the sum of the numbers 1 to 100. Hint: `range(1, 101)` stops before 101. Expected: `5050`.

```yumiscript
var total = 0
for n in range(1, 101) {
    total += n
}
print(total)
```

## 2. Even numbers / Чётные числа
Print the even numbers below 20. Hint: `n % 2` is the remainder.

```yumiscript
for n in range(20) {
    if n % 2 == 0 {
        print(n)
    }
}
```

## 3. A function with a contract / Функция с контрактом
Write `square(x)` that takes an `int` and returns an `int`; print `square(7)` and `square(12)`. Then call `square("a")` and read the error.

```yumiscript
fn square(x: int) -> int {
    return x * x
}
print(square(7))
print(square(12))
```

## 4. The largest number / Наибольшее число
Find the largest element of a list without `max()`.

```yumiscript
fn largest(xs: list[int]) -> int {
    var best = xs[0]
    for x in xs {
        if x > best {
            best = x
        }
    }
    return best
}
print(largest([3, 41, 7, 19]))
```

## 5. FizzBuzz
For 1 to 15 print `Fizz` for multiples of 3, `Buzz` for multiples of 5, `FizzBuzz` for both, the number otherwise.

```yumiscript
for n in range(1, 16) {
    if n % 15 == 0 {
        print("FizzBuzz")
    } else if n % 3 == 0 {
        print("Fizz")
    } else if n % 5 == 0 {
        print("Buzz")
    } else {
        print(n)
    }
}
```

## 6. Counting words / Подсчёт слов
Count how often each word of a list occurs. Hint: a dictionary and `in`.

```yumiscript
let words = ["red", "blue", "red", "green", "blue", "red"]
var counts = {}
for w in words {
    if w not in counts { counts[w] = 0 }
    counts[w] += 1
}
print(counts["red"])
print(counts["blue"])
print(counts["green"])
```

## 7. Reverse a list / Развернуть список
Reverse a list without a library function. Hint: `out.add(x)` puts an item at the end.

```yumiscript
fn reversed_copy(xs) {
    var out = []
    var i = len(xs) - 1
    while i >= 0 {
        out.add(xs[i])
        i -= 1
    }
    return out
}
print(reversed_copy([1, 2, 3, 4]))
```

## 8. A class / Класс
A `Counter` that starts at a number and has `add(n)`, which returns the new value.

```yumiscript
class Counter(count) {
    fn add(n) {
        self.count += n
        return self.count
    }
}
let c = Counter(10)
print(c.add(5))
print(c.add(1))
```

## 9. Errors / Ошибки
`parse(text)` returns the number in the text, or `-1` when the text is not a number.

```yumiscript
fn parse(text) {
    try {
        return int(text)
    } catch e {
        return -1
    }
}
print(parse("42"))
print(parse("forty-two"))
```

## 10. Files / Файлы
Write two lines to a file in the temporary folder, read them back and print how many characters there are (the library has no delete function yet, so the file stays).

```yumiscript
let name = system.getenv("TMPDIR", "/tmp") + "/yumiscript_exercise_10.txt"
files.write_text(name, "first line\nsecond line\n")
let text = files.read_text(name)
print(len(text))
print(files.exists(name))
```

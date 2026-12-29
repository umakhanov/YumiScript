# С JavaScript на YumiScript / From JavaScript to YumiScript

Пары делают одно и то же и печатают одно и то же, это проверяет тест. / Both programs of a pair do the same and print the same, a test runs them.

| JavaScript | YumiScript |
|---|---|
| `const`, `let` | `let`, `var` |
| `===`, `!==`, `&&`, `\|\|`, `!` | `==`, `!=`, `and`, `or`, `not` |
| `null`, `undefined` | `null` |
| `user?.name`, `m?.["key"]`, `n ?? 0` | `user?.name`, `m?["key"]`, `n ?? 0`; `??` сильнее сравнения / binds stronger than a comparison |
| `{...a, ...b}` | `a + b` |
| `x ? a : b` | `if x { a } else { b }` |
| `xs.push(x)`, `xs.length`, `xs.filter(f)` | `xs.add(x)`, `len(xs)`, `xs.keep(f)` |
| `` `Hi ${name}` ``, на нескольких строках / over several lines | `f"Hi $name"`, `f"""` … `"""` без отступа программы / without the indentation of the program |
| `a & b`, `a \| b`, `a << 2` | `math.bit_and(a, b)`, `math.bit_or(a, b)`, `math.shift_left(a, 2)` |
| `i++` | `i += 1` |
| `JSON.parse`, `JSON.stringify` | `json.parse`, `json.encode` |
| `throw`, `try/catch` | `throw`, `try/catch` |
| `async`, `await`, `Promise.all` | обычная функция, `tasks.map` / an ordinary function, `tasks.map` |
| `npm install`, `package.json` | сайт, база и бот уже внутри / sites, databases and bots are inside |

## 1. Значение в тексте / A value in a text

Точка с запятой не нужна. / No semicolons.

```javascript
const name = "Ann";
let count = 2;
count++;
console.log(`${name} has ${count} apples`);
```

```yumiscript
let name = "Ann"
var count = 2
count += 1
print(f"$name has $count apples")
```

```text
Ann has 3 apples
```

## 2. Условие / A condition

Ноль и пустой текст в условии тоже «нет». Скобок вокруг условия нет, фигурные обязательны. / No brackets around the condition, braces always.

```javascript
const age = 15;
if (age >= 13 && age < 20) console.log("teen");
const price = age < 18 ? "half" : "full";
console.log(price);
```

```yumiscript
let age = 15
if 13 <= age < 20 { print("teen") }
let price = if age < 18 { "half" } else { "full" }
print(price)
```

```text
teen
half
```

## 3. Список / A list

`sort` даёт новый список и сортирует числа как числа. / `sort` gives a new list and puts numbers in order as numbers.

```javascript
const xs = [10, 9, 1];
xs.push(5);
const sorted = [...xs].sort((a, b) => a - b);
console.log(sorted.join(" "), xs.length);
console.log(xs.filter(x => x > 5).map(x => x * 2).join(" "));
```

```yumiscript
var xs = [10, 9, 1]
xs.add(5)
print(xs.sort().join(" "), len(xs))
print(xs.keep(fn(x) => x > 5).map(fn(x) => x * 2).join(" "))
```

```text
1 5 9 10 4
20 18
```

## 4. Второе имя: ЛОВУШКА / A second name: A TRAP

В JavaScript это тот же список, в YumiScript другой. / The same list in JavaScript, another one in YumiScript.

```javascript
const a = [1, 2];
const b = [...a];
b.push(3);
console.log(a.length, b.length);
```

```yumiscript
let a = [1, 2]
var b = a
b.add(3)
print(len(a), len(b))
```

```text
2 3
```

## 5. Перебор / A loop

`for i, x in xs` даёт номер и элемент, у словаря имя и значение. / The number and the item, of a map the key and the value.

```javascript
for (const [i, x] of ["tea", "milk"].entries()) console.log(i, x);
const ages = { Ann: 12, Bo: 9 };
for (const [name, age] of Object.entries(ages)) console.log(name, age);
```

```yumiscript
for i, x in ["tea", "milk"] { print(i, x) }
let ages = {"Ann": 12, "Bo": 9}
for name, age in ages { print(name, age) }
```

```text
0 tea
1 milk
Ann 12
Bo 9
```

## 6. Словарь: точки нет / A map: no dot

`ages.Ann` не работает, имя пишут в скобках и кавычках. / The key stands in brackets and quotes.

```javascript
const ages = { Ann: 12 };
ages.Bo = 9;
console.log(ages.Ann, ages.Eve ?? 0, "Bo" in ages);
```

```yumiscript
var ages = {"Ann": 12}
ages["Bo"] = 9
print(ages["Ann"], ages.get("Eve", 0), "Bo" in ages)
```

```text
12 0 true
```

## 7. Класс / A class

Поля стоят в первой строке, `new` нет, `self` вместо `this`. / The fields stand in the first line, no `new`, `self` for `this`.

```javascript
class Dog {
  constructor(name) { this.name = name; }
  say() { console.log(this.name + " barks"); }
}
new Dog("Rex").say();
```

```yumiscript
class Dog(name) {
    fn say() { print(self.name + " barks") }
}
let rex = Dog("Rex")
rex.say()
```

```text
Rex barks
```

## 8. Ошибка / A mistake

Текст и число не складываются молча: `"5" + 1` это ошибка, а не `"51"`. / A text and a number are not joined in silence.

```javascript
try {
  const n = Number("five");
  if (Number.isNaN(n)) throw new Error("not a number");
  console.log(n + 1);
} catch (e) { console.log("write a number"); }
```

```yumiscript
try {
    let n = int("five")
    print(n + 1)
} catch problem { print("write a number") }
```

```text
write a number
```

## 9. Деление / Division

`//` заметка в обоих языках. / `//` is a comment in both.

```javascript
console.log(7 / 2, Math.floor(7 / 2), 7 % 2);
```

```yumiscript
print(7 / 2, 7 div 2, 7 % 2)
```

```text
3.5 3 1
```

Дальше / Next: [FIRST_DAY_RU.md](FIRST_DAY_RU.md), [FIRST_DAY_EN.md](FIRST_DAY_EN.md), сайт / a site: [TUTORIAL_WEBAPP_RU.md](TUTORIAL_WEBAPP_RU.md), [TUTORIAL_WEBAPP_EN.md](TUTORIAL_WEBAPP_EN.md).

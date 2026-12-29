# С C# на YumiScript / From C# to YumiScript

Пары делают одно и то же и печатают одно и то же, это проверяет тест. / Both programs of a pair do the same and print the same, a test runs them.

| C# | YumiScript |
|---|---|
| `int x = 1;` `var x = 1;` `const` | `var x = 1`, а если не меняется / and when it stays: `let x = 1` |
| `string`, `List<int>`, `Dictionary<string, int>` | `str`, `list[int]`, `map[str, int]`, писать не обязательно / optional |
| `&&`, `\|\|`, `!` | `and`, `or`, `not` |
| `$"{name}"` | `f"$name"`, `f"${a + b}"` |
| `$"""` … `"""` | `f"""` … `"""` |
| `a & b`, `a \| b`, `a << 2` | `math.bit_and(a, b)`, `math.bit_or(a, b)`, `math.shift_left(a, 2)` |
| `xs.Where(f)`, `Select`, `OrderBy` | `xs.keep(f)`, `map`, `sort(key = f)` |
| `foreach (var x in xs)` | `for x in xs` |
| `public`, `private`, `namespace`, `static void Main` | не нужны / not needed; `_name` закрыто / is private |
| `catch (Exception e)` | `catch e` |
| `user?.Name`, `n ?? 0` | `user?.name`, `m?["key"]` (`null` also for a missing key), `n ?? 0`; `??` сильнее сравнения / binds stronger than a comparison |
| `case 1 or 2:`, `when x > 3` | `case 1, 2 { }`, `case int if x > 3 { }` |
| `Task.WhenAll` | `tasks.map(xs, f)` |
| NuGet, `.csproj` | сайт, база и бот уже внутри / sites, databases and bots are inside |

## 1. Программа без обёртки / A program without a wrapper

```csharp
var name = "Ann";
int count = 2;
count++;
Console.WriteLine($"{name} has {count} apples");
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

```csharp
int age = 15;
if (age >= 13 && age < 20) { Console.WriteLine("teen"); }
string price = age < 18 ? "half" : "full";
Console.WriteLine(price);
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

`keep`, `map` и `sort` сразу дают новый список, `ToList` не нужен. / They give a new list at once, no `ToList`.

```csharp
var xs = new List<int> { 10, 9, 1 };
xs.Add(5);
Console.WriteLine(string.Join(" ", xs.OrderBy(x => x)) + " " + xs.Count);
Console.WriteLine(string.Join(" ", xs.Where(x => x > 5).Select(x => x * 2)));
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

## 4. Список это значение: ЛОВУШКА / A list is a value: A TRAP

Присваивание и передача в функцию дают копию, как у `struct`. Объекты классов остаются общими. / Like a `struct`; objects of classes are shared.

```csharp
var a = new List<int> { 1, 2 };
var b = new List<int>(a);
b.Add(3);
Console.WriteLine($"{a.Count} {b.Count}");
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

## 5. Словарь / A map

`add` считает сам: нового имени ещё нет, значит с нуля. / `add` counts: a new key starts at 0.

```csharp
var seen = new Dictionary<string, int>();
foreach (var word in "a b a".Split(' ')) { seen[word] = seen.GetValueOrDefault(word) + 1; }
foreach (var (word, n) in seen) { Console.WriteLine($"{word} {n}"); }
```

```yumiscript
var seen = {}
for word in "a b a".split(" ") { seen.add(word) }
for word, n in seen { print(word, n) }
```

```text
a 2
b 1
```

## 6. Функция и типы / A function and types

Тип можно написать, тогда его проверяют. / A type is optional; when it is written it is checked.

```csharp
int Area(int width, int height = 2) => width * height;
Console.WriteLine(Area(3));
Console.WriteLine(Area(height: 5, width: 3));
```

```yumiscript
fn area(width: int, height: int = 2) -> int { return width * height }
print(area(3))
print(area(height = 5, width = 3))
```

```text
6
15
```

## 7. Класс / A class

```csharp
var rex = new Dog("Rex");
rex.Say();
class Dog(string name) {
    public void Say() { Console.WriteLine(name + " barks"); }
}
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

```csharp
try { Console.WriteLine(int.Parse("five") + 1); }
catch (FormatException) { Console.WriteLine("write a number"); }
```

```yumiscript
try { print(int("five") + 1) } catch problem { print("write a number") }
```

```text
write a number
```

## 9. Деление: ЛОВУШКА / Division: A TRAP

`/` всегда даёт дробь, для целой части есть `div`. / `/` always gives a fraction, `div` the whole part.

```csharp
Console.WriteLine($"{7 / 2.0} {7 / 2} {7 % 2}");
```

```yumiscript
print(7 / 2, 7 div 2, 7 % 2)
```

```text
3.5 3 1
```

Дальше / Next: [FIRST_DAY_RU.md](FIRST_DAY_RU.md), [FIRST_DAY_EN.md](FIRST_DAY_EN.md), окно и игра / a window and a game: [TUTORIAL_UI_RU.md](TUTORIAL_UI_RU.md), [TUTORIAL_UI_EN.md](TUTORIAL_UI_EN.md).

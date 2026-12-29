# С C++ на YumiScript / From C++ to YumiScript

Пары делают одно и то же и печатают одно и то же, это проверяет тест. / Both programs of a pair do the same and print the same, a test runs them.

| C++ | YumiScript |
|---|---|
| `int x = 1;` `const auto x = 1;` | `var x = 1`, `let x = 1` |
| `std::string`, `std::vector<int>`, `std::map` | `str`, `list[int]`, `map[str, int]`, писать не обязательно / optional |
| `&&`, `\|\|`, `!` | `and`, `or`, `not` |
| указатели, `new`, `delete` / pointers | нет, память освобождается сама / none, memory is freed by itself |
| `#include`, `.h` | `import "util.yus" as util`, готовые модули без импорта / ready modules need none |
| `for (int i = 0; i < 3; i++)` | `for i in range(3)` |
| `xs.push_back(x)`, `xs.size()` | `xs.add(x)`, `len(xs)` |
| `template<class T>` | не нужно / not needed |
| `g++ a.cpp -o a && ./a` | `yumiscript run a.yus`; программа / a program: `yumiscript build a.yus -o a` |
| `std::thread` | `parallel.map(xs, f)` на всех ядрах / on all cores |

Целые числа не переполняются. `yumiscript build` даёт машинный код без библиотек рядом, но **C++ быстрее** в тяжёлых расчётах: [PERFORMANCE.md](PERFORMANCE.md). / Whole numbers do not overflow; C++ is faster in heavy calculations.

## 1. Без `main` / Without `main`

```cpp
#include <iostream>
#include <string>
int main() {
    const std::string name = "Ann";
    int count = 2;
    count++;
    std::cout << name << " has " << count << " apples\n";
}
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

```cpp
#include <iostream>
int main() {
    int age = 15;
    if (age >= 13 && age < 20) std::cout << "teen\n";
    std::cout << (age < 18 ? "half" : "full") << "\n";
}
```

```yumiscript
let age = 15
if 13 <= age < 20 { print("teen") }
print(if age < 18 { "half" } else { "full" })
```

```text
teen
half
```

## 3. Список / A list

Выход за край это ошибка с номером строки, а не чужая память. / Past the end is an error with its line, not foreign memory.

```cpp
#include <algorithm>
#include <iostream>
#include <vector>
int main() {
    std::vector<int> xs = {10, 9, 1};
    xs.push_back(5);
    std::sort(xs.begin(), xs.end());
    for (int x : xs) std::cout << x << " ";
    std::cout << xs.size() << "\n";
}
```

```yumiscript
var xs = [10, 9, 1]
xs.add(5)
print(xs.sort().join(" "), len(xs))
```

```text
1 5 9 10 4
```

## 4. Копии / Copies

Как у `std::vector`: другое имя это другой список. Копия делается только при изменении. Объекты классов общие, как по указателю. / As with `std::vector`; the copy is made only when one of them changes. Objects of classes are shared.

```cpp
#include <iostream>
#include <vector>
int main() {
    std::vector<int> a = {1, 2};
    auto b = a;
    b.push_back(3);
    std::cout << a.size() << " " << b.size() << "\n";
}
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

Порядок как при добавлении. / The order is that of adding.

```cpp
#include <iostream>
#include <map>
#include <string>
int main() {
    std::map<std::string, int> seen;
    for (std::string word : {"a", "b", "a"}) seen[word]++;
    for (auto& [word, n] : seen) std::cout << word << " " << n << "\n";
}
```

```yumiscript
var seen = {}
for word in ["a", "b", "a"] { seen.add(word) }
for word, n in seen { print(word, n) }
```

```text
a 2
b 1
```

## 6. Функция меняет список: ЛОВУШКА / A function changes a list: A TRAP

Ссылок `&` нет: функция отдаёт новое значение. / There are no references: a function hands back a new value.

```cpp
#include <iostream>
#include <vector>
void grow(std::vector<int>& xs) { xs.push_back(9); }
int main() {
    std::vector<int> xs = {1};
    grow(xs);
    std::cout << xs.size() << "\n";
}
```

```yumiscript
fn grown(xs) { return xs + [9] }
var xs = [1]
xs = grown(xs)
print(len(xs))
```

```text
2
```

## 7. Класс / A class

```cpp
#include <iostream>
#include <string>
class Dog {
    std::string name;
public:
    explicit Dog(std::string n) : name(std::move(n)) {}
    void say() const { std::cout << name << " barks\n"; }
};
int main() { Dog("Rex").say(); }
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

## 8. Большие числа / Large numbers

```cpp
#include <iostream>
int main() {
    unsigned __int128 x = 1;
    for (int i = 0; i < 100; i++) x *= 2;
    std::string s;
    while (x > 0) { s.insert(s.begin(), char('0' + int(x % 10))); x /= 10; }
    std::cout << s << "\n";
}
```

```yumiscript
print(2 ** 100)
```

```text
1267650600228229401496703205376
```

## 9. Деление: ЛОВУШКА / Division: A TRAP

`/` всегда даёт дробь. `div` округляет вниз, а C++ к нулю: -7 div 2 это -4. / `/` always gives a fraction. `div` rounds down, C++ towards zero.

```cpp
#include <iostream>
int main() { std::cout << 7 / 2.0 << " " << 7 / 2 << " " << 7 % 2 << "\n"; }
```

```yumiscript
print(7 / 2, 7 div 2, 7 % 2)
```

```text
3.5 3 1
```

Дальше / Next: [FIRST_DAY_RU.md](FIRST_DAY_RU.md), [FIRST_DAY_EN.md](FIRST_DAY_EN.md), игра 3D / a 3D game: [TUTORIAL_UI_RU.md](TUTORIAL_UI_RU.md), [TUTORIAL_UI_EN.md](TUTORIAL_UI_EN.md).

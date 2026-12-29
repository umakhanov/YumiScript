# API для встраивания

execute(source, env=None) выполняет текст и возвращает Env; env.get(name) читает значение. execute_file(path) исполняет файл и привязывает относительные импорты к его каталогу. Оба доступны через модуль yumiscript. Ошибки языка имеют тип YumiScriptError.

Модуль yumiscript_core.bytecode экспортирует compile_source(source, filename), dumps(program), loads(bytes), run_program(program, env=None, *, max_steps, max_frames), disassemble(program). Для списка экспортов прикладных и стандартных модулей см. STANDARD_LIBRARY.md.

## Python interoperability

API для доверенного Python-хоста. Регистрируйте конкретные операции:

```python
import statistics
from yumiscript import execute, root
from yumiscript_core.runtime import Loader

env = root(loader=Loader(allowed_std=["python"],
                         python_capabilities={"median": statistics.median}))
execute('import std.python as py; print(py.call("median", [1, 2, 9]))', env)
```

Адаптер передаёт копии значений null, bool, int, строки, конечные float, списки и словари со строковыми ключами с лимитами глубины и числа элементов. Неподдерживаемые значения отклоняются. Ошибка Python преобразуется в YumiScriptError с типом исключения без его аргументов. По умолчанию модуль std.python отсутствует. При ограничении allowed_std хост должен разрешить имя python отдельно. Внешний код исполняется с полномочиями процесса Python. Передача файловых или сетевых функций снимает соответствующие ограничения приложения, поэтому выдавайте только узкие проверенные возможности. Независимые JS-компоненты, C FFI и Swift остаются отдельными backend-задачами.

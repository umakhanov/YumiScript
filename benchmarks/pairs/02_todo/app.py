# A to-do list kept in todo.json: add "TEXT", done NUMBER, list.
import json
import sys
from pathlib import Path

file = Path("todo.json")
tasks = json.loads(file.read_text(encoding="utf-8")) if file.exists() else []
match sys.argv[1:]:
    case ["add", text]:
        tasks.append({"text": text, "done": False})
    case ["done", number]:
        tasks[int(number) - 1]["done"] = True
file.write_text(json.dumps(tasks), encoding="utf-8")
for number, task in enumerate(tasks, 1):
    mark = "x" if task["done"] else " "
    print(f"{number}. [{mark}] {task['text']}")

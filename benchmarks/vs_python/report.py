"""Turn results.json into reports/VS_PYTHON_BENCHMARK.md (tables only; the verdict is written by hand in that file's header)."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
data = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
machine = data["machine"]
out = ["## Данные последнего прогона", "",
       f"Машина: {machine['cpu_count']} ядра, Python {machine['python']}, {machine['platform']}. {machine['yumiscript']}. "
       f"FastAPI/uvicorn/aiogram/pydantic: {' / '.join(machine['fastapi/uvicorn/aiogram/pydantic'])}. "
       f"{machine['connections']} соединений, {machine['seconds_per_test']} с на каждый замер.", "",
       "### HTTP API (одинаковые маршруты, SQLite, один процесс)", "",
       "| Вариант | Строк | Зависимостей | Старт, мс | RAM простой / под нагрузкой, МБ | GET /health, запр/с (p50 / p99 мс) | GET /items/3 | GET /items | POST /items |",
       "|---|---|---|---|---|---|---|---|---|"]
cell = lambda r: f"{r['rps']} ({r['p50_ms']} / {r['p99_ms']})"
for r in data["http"]:
    out.append(f"| {r['label']} | {r['lines']} | {r['deps']} | {r['startup_ms']} | {r['idle_mb']} / {r['loaded_mb']} | {cell(r['GET /health'])} | "
               f"{cell(r['GET /items/3'])} | {cell(r['GET /items (20 rows)'])} | {cell(r['POST /items'])} |")
out += ["", "Ошибок ответа во всех замерах: " + str(sum(r[k]["errors"] for r in data["http"] for k in r if isinstance(r[k], dict))) + ".", "",
        "### Telegram-бот (одинаковые /start и /profile, SQLite, локальный фейковый Telegram)", "",
        "| Вариант | Строк | Зависимостей | Старт, мс | RAM простой / под нагрузкой, МБ | Обновлений/с (1000 за N с) | Все ответы пришли | /profile раньше /start |",
        "|---|---|---|---|---|---|---|---|"]
for r in data["bot"]:
    out.append(f"| {r['label']} | {r['lines']} | {r['deps']} | {r['startup_ms']} | {r['idle_mb']} / {r['loaded_mb']} | {r['updates_per_s']} ({r['seconds']} с) | "
               f"{'да' if r['all_replied'] else 'нет'} | {r['profile_before_start']} |")
Path(HERE.parents[1] / "reports" / "VS_PYTHON_BENCHMARK_DATA.md").write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(out))

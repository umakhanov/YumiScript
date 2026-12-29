"""results_repeat.json -> reports/VS_PYTHON_BENCHMARK_0.4.6_DATA.md (tables only; the written verdict lives in
reports/VS_PYTHON_BENCHMARK.md). Every number is the median over the repeats, with [min-max] where it helps."""
import json
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
src = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results_repeat.json"
data = json.loads(src.read_text(encoding="utf-8"))
meta = data["meta"]
http, bot = data["http_runs"], data["bot_runs"]
ENDPOINTS = ["GET /health", "GET /items/3", "GET /items (20 rows)", "POST /items"]


def med(runs, label, *path):
    values = []
    for run in runs:
        item = run[label]
        for key in path:
            item = item[key]
        values.append(item)
    return statistics.median(values), min(values), max(values)


def fmt(triple, digits=0, spread=True):
    m, lo, hi = triple
    text = f"{m:.{digits}f}"
    return f"{text} [{lo:.{digits}f}–{hi:.{digits}f}]" if spread else text


out = [f"# Данные повторяемого бенчмарка (YumiScript {meta['yumiscript_version_tested'].split()[-1]})", "",
       f"- Версия YumiScript в замерах: **{meta['yumiscript_version_tested']}**; версия кода в каталоге: **{meta['yumiscript_code_version']}** (скрипт останавливается, если они различаются).",
       f"- Машина: {meta['cpu_count']} ядра, Python {meta['python']}, {meta['platform']}.",
       f"- FastAPI / Uvicorn / aiogram / pydantic: {' / '.join(meta['fastapi/uvicorn/aiogram/pydantic'])}.",
       f"- Генератор нагрузки: {meta['load_generator']}; {meta['connections']} соединений, {meta['seconds_per_measurement']} с на замер, прогрев 1 с.",
       f"- Повторов: **{meta['repeats']}** (выполнено: HTTP {len(http)}, бот {len(bot)}); порядок вариантов в каждом повторе перемешан. Ячейка = медиана [мин–макс].",
       "- Генератор нагрузки и сервер делят одни и те же 2 ядра, поэтому абсолютные значения — нижняя граница; 4 процесса на 2 ядрах — перегруженный режим.",
       "- RAM — PSS (общие страницы между процессами считаются один раз), в МБ. CPU — процессорное время всего дерева процессов: % одного ядра во время замера и мс на запрос.", ""]
if http:
    labels = list(http[0])
    out += ["## HTTP API: размер кода, старт, память", "",
            "| Вариант | Строк кода | Процессов | Старт (порт открыт), мс | Все воркеры готовы, мс | RAM простой, МБ | RAM под нагрузкой, МБ |",
            "|---|---|---|---|---|---|---|"]
    for label in labels:
        r0 = http[0][label]
        out.append(f"| {label} | {r0['lines']} | {r0['processes']} | {fmt(med(http, label, 'startup_ms'))} | {fmt(med(http, label, 'ready_all_workers_ms'))} | "
                   f"{fmt(med(http, label, 'idle_pss_mb'), 1)} | {fmt(med(http, label, 'loaded_pss_mb'), 1)} |")
    for endpoint in ENDPOINTS:
        out += ["", f"## {endpoint}", "",
                "| Вариант | запр/с | p50, мс | p95, мс | p99, мс | CPU, % ядра | CPU, мс/запрос | Ошибок |", "|---|---|---|---|---|---|---|---|"]
        for label in labels:
            errors = sum(run[label][endpoint]["errors"] for run in http)
            out.append(f"| {label} | {fmt(med(http, label, endpoint, 'rps'))} | {fmt(med(http, label, endpoint, 'p50_ms'), 2, False)} | "
                       f"{fmt(med(http, label, endpoint, 'p95_ms'), 2, False)} | {fmt(med(http, label, endpoint, 'p99_ms'), 1, False)} | "
                       f"{fmt(med(http, label, endpoint, 'cpu_pct_of_one_core'), 0, False)} | {fmt(med(http, label, endpoint, 'cpu_ms_per_request'), 3, False)} | {errors} |")
    out += ["", "## Масштабирование по воркерам (запр/с, медиана; в скобках — во сколько раз к 1 воркеру)", "",
            "| Эндпоинт | " + " | ".join(l for l in labels if "production" in l or "FastAPI" in l) + " |",
            "|---|" + "---|" * len([l for l in labels if "production" in l or "FastAPI" in l])]
    for endpoint in ENDPOINTS:
        cells = []
        for family in ("YumiScript production", "FastAPI + Uvicorn"):
            base = med(http, f"{family}, 1 worker", endpoint, "rps")[0]
            for n in (1, 2, 4):
                label = f"{family}, {n} worker{'s' if n > 1 else ''}"
                m = med(http, label, endpoint, "rps")[0]
                cells.append(f"{m:.0f} (×{m / base:.2f})")
        order = [l for l in labels if "production" in l or "FastAPI" in l]
        shown = {}
        i = 0
        for family in ("YumiScript production", "FastAPI + Uvicorn"):
            for n in (1, 2, 4):
                shown[f"{family}, {n} worker{'s' if n > 1 else ''}"] = cells[i]
                i += 1
        out.append(f"| {endpoint} | " + " | ".join(shown[l] for l in order) + " |")
if bot:
    labels = list(bot[0])
    out += ["", "## Telegram-бот (одинаковые /start и /profile, 1000 обновлений, локальный фейковый Telegram)", "",
            "| Вариант | Строк кода | Старт, мс | RAM простой, МБ | RAM под нагрузкой, МБ | Обновлений/с | CPU, с на 1000 обновлений | Все ответы пришли |", "|---|---|---|---|---|---|---|---|"]
    for label in labels:
        ok = all(run[label]["all_replied"] for run in bot)
        cpu = fmt(med(bot, label, "cpu_s"), 2) if "cpu_s" in bot[0][label] else "—"
        out.append(f"| {label} | {bot[0][label]['lines']} | {fmt(med(bot, label, 'startup_ms'))} | {fmt(med(bot, label, 'idle_mb'), 1)} | "
                   f"{fmt(med(bot, label, 'loaded_mb'), 1)} | {fmt(med(bot, label, 'updates_per_s'))} | {cpu} | {'да, во всех повторах' if ok else 'НЕТ'} |")
    out.append("")
    out.append("Примечание: бот-бенчмарк измеряет RSS (как в 0.4.4), HTTP-бенчмарк — PSS; значения RAM из разных таблиц напрямую не сравнивать.")
target = HERE.parents[1] / "reports" / "VS_PYTHON_BENCHMARK_0.4.6_DATA.md"
target.write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(out))

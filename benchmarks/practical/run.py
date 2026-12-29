"""Measure identical loopback bot jobs, including runtime process startup."""
from pathlib import Path
import os
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0,str(PROJECT/"tests"))
sys.path.insert(0,str(PROJECT))
from test_practical import simulator, TOKEN, update


def measure(path, command):
    timings, rss = [], []
    for _ in range(5):
        with simulator([update(1,"/start"),update(2,"/start")]) as (url,server):
            env=dict(os.environ,TELEGRAM_BOT_TOKEN=TOKEN,TELEGRAM_API_URL=url)
            process = [sys.executable,"-c",
                       "import resource,subprocess,sys; subprocess.run(sys.argv[1:],check=True); "
                       "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)", *command]
            start = time.perf_counter()
            result = subprocess.run(process,check=True, text=True, capture_output=True,env=env)
            timings.append((time.perf_counter()-start)*1000)
            rss.append(int(result.stdout))
            assert [p["offset"] for m,p in server.calls if m=="getUpdates"] == [0,3]
            assert [p["text"] for m,p in server.calls if m=="sendMessage"] == ["Hello","Hello"]
    lines=sum(1 for line in path.read_text().splitlines() if line.strip())
    return f"| {path.suffix[1:]} | {lines} | 1 | 0 | 1 | {statistics.median(timings):.1f} | {statistics.median(rss):.0f} |"


if __name__ == "__main__":
    if not sys.platform.startswith("linux"):
        raise SystemExit("RSS units in this benchmark are defined for Linux")
    print("# Bot /start: YumiScript и Python\n")
    print("Один сценарий: два ответа и два опроса локального HTTP. Python использует urllib. "
          "Зависимости — внешние библиотеки приложения после установки runtime. "
          "Строки непустые. Медиана пяти процессов с запуском, HTTP и общим вспомогательным Python-процессом.")
    print("\n| Язык | Строк | Файлов | Внешних зависимостей | Команд запуска | Время, мс | Peak RSS, KiB |\n|---|---:|---:|---:|---:|---:|---:|")
    print(measure(HERE/"bot.yus", [sys.executable,str(PROJECT/"yumiscript.py"),str(HERE/"bot.yus")]))
    print(measure(HERE/"bot.py", [sys.executable,str(HERE/"bot.py")]))

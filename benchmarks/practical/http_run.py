"""Loopback HTTP, real CRUD health route, sequential and concurrent clients."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
import tempfile
from time import perf_counter
import sys
import os

DIR = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(DIR/"tests"),str(DIR)]
from test_workflow import cli, serve
from test_practical import request
from unittest.mock import patch


def measure(url, count, clients):
    def health(_):
        start = perf_counter()
        status, content, _ = request(url + "/health")
        assert status == 200 and '"ok"' in content
        return (perf_counter()-start)*1000
    start = perf_counter()
    with ThreadPoolExecutor(clients) as pool:
        timings = list(pool.map(health, range(count)))
    return count/(perf_counter()-start), median(timings)


if __name__ == "__main__":
    print("# HTTP loopback: 100 GET /health на вариант\n")
    print("| Сервер | Клиенты | Запросов/с | Медиана, мс |\n|---|---:|---:|---:|")
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        cli("init","api","--template","api",cwd=base)
        for transport in ("dev","production"):
            if transport == "production":
                import importlib.util
                if importlib.util.find_spec("uvicorn") is None:
                    continue
            with patch.dict(os.environ,YUMI_WEB_MODE=transport,YUMI_DB=str(base/"api.db")):
                with serve(base/"api",base/"unused.db","run") as (url,_):
                    import time
                    time.sleep(.15)
                    for clients in (1,4):
                        rate, latency=measure(url,100,clients)
                        print(f"| {transport} | {clients} | {rate:.0f} | {latency:.2f} |")

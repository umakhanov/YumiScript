from concurrent.futures import ThreadPoolExecutor
from time import perf_counter, sleep

start = perf_counter()
with ThreadPoolExecutor() as pool:
    for _ in range(3):
        pool.submit(sleep, 0.2)
print("done")
if perf_counter() - start < 0.5:
    print("ok")

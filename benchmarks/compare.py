"""Measure checked JSON parsing and explicit summation in fresh processes."""
import json
import platform
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parents[1]
CLI = [sys.executable, str(BASE/'yumiscript.py')]


def measure(label, path, command, cwd):
    process, kernel = [], []
    expected = 49995000
    for _ in range(5):
        start = time.perf_counter()
        data = subprocess.run(command, cwd=cwd, text=True, capture_output=True, check=True).stdout.split()
        process.append((time.perf_counter()-start)*1000)
        if int(data[0]) != expected:
            raise RuntimeError(f'{label} gave {data[0]}, expected {expected}')
        kernel.append(float(data[1])*1000)
    return (len(path.read_text().splitlines()), statistics.median(process), statistics.median(kernel))


if __name__ == '__main__':
    print('# JSON: parse and sum\n')
    print(f'{platform.platform()}, Python {platform.python_version()}')
    node = shutil.which('node')
    if node:
        print('Node',subprocess.check_output([node,'--version'],text=True).strip())
    print('\n10 000 целых чисел из общего файла. Медиана пяти запусков. Внутренний замер охватывает чтение, разбор и цикл.\n')
    print('| Режим | Строк кода с замером | Процесс, мс | Чтение + разбор + цикл, мс |')
    print('|---|---:|---:|---:|')
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp/'values.json').write_text(json.dumps(list(range(10000))))
        p = BASE/'benchmarks/comparison'
        yumiscript = p/'total.yus'
        bytecode = tmp/'total.ybc'
        subprocess.run(CLI+['compile',str(yumiscript),'-o',str(bytecode)],capture_output=True,check=True)
        cases = [('YumiScript AST', yumiscript, CLI+[str(yumiscript)]),
                 ('YumiScript VM', yumiscript, CLI+['run',str(bytecode)]),
                 ('Python', p/'total.py', [sys.executable,str(p/'total.py')])]
        if node:
            cases.append(('JavaScript',p/'total.js',[node,str(p/'total.js')]))
        for label, path, command in cases:
            lines, process, kernel = measure(label,path,command,tmp)
            print(f'| {label} | {lines} | {process:.2f} | {kernel:.2f} |')

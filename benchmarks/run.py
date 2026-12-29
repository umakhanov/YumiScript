"""Fresh-process wall time; includes startup and validates every result."""
import platform
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
cli = [sys.executable, str(ROOT/'yumiscript.py')]
source = ROOT/'examples/native/squares.yus'


def measure(name, args):
    times = []
    for _ in range(5):
        start = time.perf_counter()
        result = subprocess.run(args, check=True, capture_output=True, text=True)
        times.append((time.perf_counter()-start)*1000)
        assert result.stdout.strip() == '333283335000', result.stdout
    print(f'| {name} | {statistics.median(times):.2f} | {min(times):.2f} |')


if __name__ == '__main__':
    print('# Benchmark · 10 000 квадратов\n')
    print(platform.platform(), '· Python', platform.python_version())
    print('\nМиллисекунды на запуск и вычисление, 5 новых процессов на реализацию. Сборка исключена.')
    print('Проверяется одинаковый результат 333283335000. Оптимизаторы могут упростить этот цикл.\n')
    print('| Реализация | Медиана, мс | Минимум, мс |\n|---|---:|---:|')
    with tempfile.TemporaryDirectory() as tmp:
        ybc = Path(tmp)/'squares.ybc'
        subprocess.run(cli+['compile',str(source),'-o',str(ybc)],check=True,stdout=subprocess.DEVNULL)
        measure('YumiScript AST',cli+[str(source)])
        measure('YumiScript VM (.ybc)',cli+['run',str(ybc)])
        measure('Python', [sys.executable,'-c','i=0;s=0\nwhile i<10000:s+=i*i;i+=1\nprint(s)'])
        if shutil.which('node'):
            measure('JavaScript / Node',[shutil.which('node'),'-e','let s=0;for(let i=0;i<10000;i++)s+=i*i;console.log(s)'])
        if any(shutil.which(x) for x in ('cc','gcc','clang')):
            native = Path(tmp)/'squares.exe'
            subprocess.run(cli+['build','--native',str(source),'-o',str(native)],check=True,stdout=subprocess.DEVNULL)
            measure('YumiScript native', [str(native)])

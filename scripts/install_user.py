"""Install the bundled wheel in a new, per-release virtual environment."""
import argparse
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from yumiscript_core.version import VERSION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, default=Path.home()/'.local/share'/f'yumiscript-{VERSION}')
    args = parser.parse_args()
    wheel = ROOT/'dist'/f'yumiscript_language-{VERSION}-py3-none-any.whl'
    target = args.prefix.expanduser().absolute()/'venv'
    if not wheel.is_file():
        parser.error('the release wheel is missing. See INSTALLATION.md')
    if target.exists() or target.is_symlink():
        parser.error(f'environment already exists: {target}; choose a fresh --prefix')
    venv.create(target, with_pip=True)
    windows = sys.platform == 'win32'
    folder = target / ('Scripts' if windows else 'bin')
    python = folder / ('python.exe' if windows else 'python')
    cli = folder / ('yumiscript.exe' if windows else 'yumiscript')
    subprocess.run([python, '-m', 'pip', '--disable-pip-version-check', 'install',
                    '--no-index', '--no-deps', wheel], check=True)
    subprocess.run([cli, 'version'], check=True)
    print(f'Add this directory to PATH or activate the venv: {folder}')


if __name__ == '__main__':
    main()

"""Build the portable source ZIP from an explicit inventory."""
from pathlib import Path
import argparse
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from yumiscript_core.version import VERSION

# internal process files (hand-over, task lists, agent coordination, the stage report, old copies of those): not part of the public archive.
# A name ending in "/" is a directory. selfhost/build/inventory.yus has the same list (EXCLUDED); keep them identical.
EXCLUDED = ('AGENTS.md', 'COORDINATION.md', 'HANDOFF.md', 'STAGE_G_FINAL_REPORT.md', 'TASKS.md', 'docs/history/', 'scripts/export_public.py')


def excluded(relative):
    return any(relative == e or (e.endswith('/') and relative.startswith(e)) for e in EXCLUDED)


def build(output, wheel=None):
    files = set()
    for pattern in ('*.md','LICENSE','LICENSE-APACHE-2.0','NOTICE','AUTHORS','yumiscript.py','pyproject.toml','.github/workflows/*.yml',
                    'yumiscript_core/*.py','yumiscript_core/templates/**/*.yus','yumiscript_core/templates/**/*.md','yumiscript_core/templates/*/env.example','yumiscript_core/templates/*/public/*','yumiscript_core/templates/*/migrations/*/*.sql','tests/*.py','tests/*.yus','examples/**/*.yus',
                    'benchmarks/*.py','benchmarks/comparison/*','benchmarks/practical/*.py','benchmarks/practical/*.yus','benchmarks/vs_python/*.py','benchmarks/vs_python/results.json','benchmarks/vs_python/*/*.py','benchmarks/vs_python/*/*.toml','benchmarks/vs_python/*/src/*.yus','editors/vscode/*.js','editors/vscode/**/*.json',
                    'scripts/*.py','deploy/*.service','reports/*.txt','reports/*.md','reports/*.json',
                    'tests/fixtures/**/*','native_runtime/Cargo.toml','native_runtime/Cargo.lock','native_runtime/*.md','native_runtime/src/*.rs','native_runtime/src/bin/*.rs','selfhost/*.yus','selfhost/*.md','selfhost/native/*.yus','selfhost/native/*.md','selfhost/native/*.py','selfhost/native/rt/*.yus','selfhost/native/drivers/*.yus','selfhost/native/targets/**/*.yus','selfhost/native/targets/**/*.md','selfhost/build/*.yus','selfhost/vm/*.yus','experiments/**/*','docs/*.md','bootstrap/*','CONTRIBUTORS.md','DECISIONS.md','GIT_WORKFLOW.md','benchmarks/cross050/*','selfhost/native/tools/*.py','tools/*.py','examples/native/**/*.yus','selfhost/std/*.yus','selfhost/std/*.md','selfhost/std/*.py','selfhost/std/tools/*.py','native_runtime/.cargo/config.toml','native_runtime/vendor/**/*',
                    'benchmarks/vs_python/loadgen/*','benchmarks/vs_python/results_repeat.json',
                    'selfhost/cli/*.yus','selfhost/ypm/*.yus','editors/lsp/*.yus','editors/dap/*.yus','ecosystem/**/*',
                    'tests/**/*','platform/**/*','docs/**/*','selfhost/**/*','examples/**/*','kits/**/*','benchmarks/**/*','scripts/*','reports/*','deploy/*','.gitignore','.github/**/*'):
        files.update(path for path in ROOT.glob(pattern) if path.is_file() and '__pycache__' not in path.parts and not excluded(path.relative_to(ROOT).as_posix()))
    if wheel is not None:
        files.add(wheel)
    with ZipFile(output,'w') as archive:
        for path in sorted(files):
            relative = 'dist/' + path.name if path == wheel else path.relative_to(ROOT).as_posix()
            name = 'yumiscript/' + relative
            header = ZipInfo(name, (2026,1,1,0,0,0))
            header.create_system = 3
            header.external_attr = (0o100755 if relative == 'bootstrap/yumic-seed' else 0o100644) << 16
            archive.writestr(header,path.read_bytes(),compress_type=ZIP_DEFLATED,compresslevel=9)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', nargs='?', default=f'YumiScript-{VERSION}.zip')
    parser.add_argument('--wheel', type=Path)
    args = parser.parse_args()
    wheel_version = VERSION.replace('-dev.', '.dev').replace('-rc.', 'rc')  # PEP 440 spelling, as release.yus
    expected = f'yumiscript_language-{wheel_version}-py3-none-any.whl'
    if args.wheel and (not args.wheel.is_file() or args.wheel.name != expected):
        parser.error(f'expected wheel {expected}')
    build(args.output, args.wheel)

"""CLI acceptance using separate processes and loopback HTTP."""
from contextlib import contextmanager
import os
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# the page of the template is made of the parts of std.ui, which the reference does not have; here its program of the time before 1.0 is worked on
OLDER_NOTES = Path(__file__).resolve().parent / 'fixtures' / 'older_ways' / 'notes_template.yus'


CLI = ([os.environ['YUMI_TEST_EXE']] if 'YUMI_TEST_EXE' in os.environ else
       [sys.executable, str(Path(__file__).resolve().parents[1] / 'yumiscript.py')])


def cli(*args, cwd, ok=True, command=None, timeout=15, **kwargs):
    result = subprocess.run([*(command or CLI), *map(str, args)], cwd=cwd,
                            capture_output=True, text=True, timeout=timeout, **kwargs)
    if ok and result.returncode:
        raise AssertionError(result.stderr)
    return result


@contextmanager
def serve(cwd, database, *args, command=None, wait=8):
    with subprocess.Popen([*(command or CLI), *map(str, args)], cwd=cwd, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding='utf-8',
                          env={**os.environ, 'PYTHONIOENCODING': 'utf-8',
                               'YUMI_PORT': '0', 'YUMI_NOTES_DB': str(database)}) as child:
        try:
            lines = Queue()
            def read_lines():
                for line in child.stdout:
                    lines.put(line.strip())
                lines.put("child exited")
            Thread(target=read_lines, daemon=True).start()
            address = lines.get(timeout=wait)
            assert address.startswith('http://127.0.0.1:'), address
            yield address, lines
        finally:
            child.terminate()
            try:
                child.wait(7)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def fetch(url, title=None):
    data = None if title is None else urlencode({'title': title}).encode()
    with urlopen(url, data, timeout=4) as response:
        return response.read().decode()


class WorkflowTests(unittest.TestCase):
    def test_device_sessions_deploy_restart_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cli('init', 'notes', '--template', 'notes', cwd=base)
            project = base / 'notes'
            (project/'src/notes.yus').write_text(OLDER_NOTES.read_text(encoding='utf-8'),encoding='utf-8')
            database = base / 'data.sqlite'
            releases = base / 'live'
            self.assertIn('1/1 passed', cli('test', cwd=project).stdout)
            key = 'hello <world>'
            # Session A works in the project, and creates a note.
            with serve(project, database, 'run') as (url, _):
                self.assertEqual(fetch(url+'/health'), 'ok')
                self.assertIn('hello &lt;world&gt;', fetch(url+'/notes', key))
                with self.assertRaises(HTTPError) as error:
                    fetch(url+'/notes', '')
                self.assertEqual(error.exception.code, 400)
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(url+'/notes', b'{"title":5}', {'Content-Type':'application/json'}), timeout=3)
                self.assertEqual(error.exception.code, 415)
            cli('deploy','--to', releases,cwd=project)
            # Session B edits the very same source files and runs tests independently.
            routes = project/'src/notes.yus'
            routes.write_text(routes.read_text(encoding='utf-8').replace('Заметки','Shared Notes v2'),encoding='utf-8')
            self.assertIn('1/1 passed', cli('test', cwd=project/'src').stdout)
            cli('deploy','--to', releases,cwd=project)
            with serve(base, database, 'run','--release',releases) as (url, _):
                self.assertIn('Shared Notes v2',fetch(url))
                self.assertIn('hello &lt;world&gt;',fetch(url))
            cli('rollback','--to',releases,cwd=base)
            with serve(base, database, 'run','--release',releases) as (url, _):
                self.assertIn('Заметки',fetch(url))
                self.assertIn('hello &lt;world&gt;',fetch(url))
            self.assertEqual(len(list(releases.rglob('*.sqlite'))), 0)

    @unittest.skipIf(os.name == 'nt', 'SIGTERM watcher teardown requires POSIX')
    def test_dev_reloads_after_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'notes'
            cli('init',project,'--template','notes',cwd=tmp)
            (project/'src/notes.yus').write_text(OLDER_NOTES.read_text(encoding='utf-8'),encoding='utf-8')
            with serve(project,Path(tmp)/'db.sqlite','dev') as (url, lines):
                fetch(url+'/notes','first note')
                routes = project/'src/notes.yus'
                routes.write_text(routes.read_text(encoding='utf-8').replace('Заметки','Reloaded notes'),encoding='utf-8')
                self.assertIn('restarting',lines.get(timeout=8))
                url = lines.get(timeout=8)
                self.assertIn('Reloaded notes', fetch(url))
                self.assertIn('first note', fetch(url))

    def scaffold(self, tmp, name, run):
        with self.subTest(name=name):
            run('init',name,'--template',name,cwd=tmp)
            project = Path(tmp)/name
            self.assertIn('1/1 passed',run('test',cwd=project).stdout)
            self.assertTrue((project/'README.md').is_file())

    def test_scaffold_with_a_page_of_std_ui(self):
        # only the native tools have it; apart from the others, whose runs of the reference are recorded
        from native_cli import cli as native_cli
        with tempfile.TemporaryDirectory() as tmp:
            self.scaffold(tmp, 'website', native_cli)
            self.scaffold(tmp, 'notes', native_cli)

    def test_scaffolds(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('api','automation','game','ai','telegram'):
                self.scaffold(tmp, name, cli)
            cli('init','first',cwd=tmp)
            project = Path(tmp)/'first'
            self.assertIn('Hello, YumiScript!',cli('run',cwd=project).stdout)
            self.assertIn('1/1 passed',cli('test',cwd=project).stdout)

    def test_deployment_pins_ypm_dependencies_through_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cli('init','app',cwd=base)
            cli('init','lib',cwd=base)
            app, lib, target = base/'app', base/'lib', base/'releases'
            (app/'src/main.yus').write_text('import pkg.lib as lib; print(lib.value)')
            item = lib/'src/main.yus'
            item.write_text('let value = 10')
            cli('add','lib','--path','../lib',cwd=app)
            cli('deploy','--to',target,cwd=app)
            item.write_text('let value = 20')
            cli('update',cwd=app)
            cli('deploy','--to',target,cwd=app)
            item.unlink()
            self.assertEqual(cli('run','--release',target,cwd=base).stdout.strip(), '20')
            cli('rollback','--to',target,cwd=base)
            self.assertEqual(cli('run','--vm','--release',target,cwd=base).stdout.strip(), '10')

    def test_vm_runs_installed_api_callbacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)/'api'
            cli('init',project,'--template','api',cwd=tmp)
            with serve(project,Path(tmp)/'unused.db','run','--vm') as (url, _):
                self.assertIn('"YumiScript"',fetch(url+'/hello/YumiScript'))

    def test_check_validates_imported_function_signatures_without_executing(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project/'lib.yus').write_text('throw "must not run"; fn convert(n: int) -> str { return str(n) }')
            source = project/'main.yus'
            source.write_text('import "lib.yus" as lib; let n: int = lib.convert("bad")')
            result = cli('check',source,cwd=project,ok=False)
            self.assertEqual(result.returncode,1)
            self.assertIn('expected int, found str',result.stdout)
            self.assertNotIn('must not run',result.stdout)
            source.write_text('import "lib.yus" as lib; let n: str = lib.convert(4)')
            cli('check',source,cwd=project)

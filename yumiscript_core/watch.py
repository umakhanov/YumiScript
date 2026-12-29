"""Restart a development child when project .yus/.yumiscript files are saved."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from .ypm import project_entry, root_of


def inventory(base):
    snapshot = {}
    for folder in (base / 'src', base / 'tests'):
        for path in folder.rglob('*.yus'):
            try:
                info = path.stat()
            except FileNotFoundError:
                continue
            snapshot[path] = (info.st_ino, info.st_size, info.st_mtime_ns)
    return snapshot


def stop(child):
    if child.poll() is not None:
        return
    child.terminate()
    try:
        child.wait(4)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def watch(cwd):
    base = root_of(cwd)
    path = project_entry(base)
    snapshot = inventory(base)
    cli = Path(__file__).resolve().parents[1] / 'yumiscript.py'
    command = [sys.executable, str(cli), 'run', str(path)]
    env = {**os.environ, "YUMI_DEV_RELOAD":"1"}
    child = subprocess.Popen(command, cwd=base, env=env, start_new_session=(os.name != 'nt'))
    previous = signal.getsignal(signal.SIGTERM)

    def interrupted(*args):
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGTERM, interrupted)
        while True:
            time.sleep(0.25)
            updated = inventory(base)
            if updated != snapshot:
                snapshot = updated
                print('YumiScript dev: restarting', flush=True)
                stop(child)
                child = subprocess.Popen(command, cwd=base, env=env, start_new_session=(os.name != 'nt'))
    finally:
        signal.signal(signal.SIGTERM, previous)
        stop(child)

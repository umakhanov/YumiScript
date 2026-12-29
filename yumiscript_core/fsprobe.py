"""File-system probes with the behaviour of CPython 3.10-3.13 `pathlib` on every CPython version.

`Path.exists()`, `is_file()`, `is_dir()` and `is_symlink()` answer False only for ENOENT, ENOTDIR, EBADF, ELOOP and ValueError
(embedded NUL); any other OSError (for example ENAMETOOLONG for a name longer than 255 bytes, EACCES) is raised.  CPython 3.14
changed pathlib to `os.path.*`, which turns every OSError into False, so the same YumiScript program answered differently on 3.14
(`std.files.exists`, `make_executable`, package manager, web file serving).  These helpers keep the 3.13 rule everywhere; the
native runtime follows the same rule (tests/test_native_system.py).
"""
import errno
import os
import stat
from pathlib import Path

IGNORED = frozenset({errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP})


def _mode(path, follow=True):
    try:
        return (os.stat if follow else os.lstat)(path).st_mode
    except OSError as exc:
        if exc.errno in IGNORED:
            return None
        raise
    except ValueError:
        return None


def exists(path):
    return _mode(path) is not None


def is_file(path):
    mode = _mode(path)
    return mode is not None and stat.S_ISREG(mode)


def is_dir(path):
    mode = _mode(path)
    return mode is not None and stat.S_ISDIR(mode)


def is_symlink(path):
    mode = _mode(path, follow=False)
    return mode is not None and stat.S_ISLNK(mode)


def of_project(folder):
    """a folder of the project (migrations, public): beside the program that runs, else in the snapshot that `yumiscript run --release` started"""
    folder = Path(folder)
    snapshot = os.environ.get("YUMI_APP_FILES")
    if snapshot and not folder.is_absolute() and not folder.exists() and (Path(snapshot) / folder).exists():
        return Path(snapshot) / folder
    return folder

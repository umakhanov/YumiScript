"""Start a throw-away PostgreSQL server for integration tests (no external services).

Needs the PostgreSQL server binaries (initdb, pg_ctl). When running as root the
server is started as the `postgres` OS user, because PostgreSQL refuses root.
`available()` returns a reason string when a server cannot be started."""
import glob
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile


def bindir():
    explicit = os.environ.get("YUMI_PG_BINDIR")      # test tools installed outside the system (the dev server keeps them in a private directory)
    if explicit and (Path(explicit) / "initdb").exists():
        return explicit
    candidates = sorted(glob.glob("/usr/lib/postgresql/*/bin"), reverse=True)
    for folder in candidates:
        if (Path(folder) / "initdb").exists():
            return folder
    found = shutil.which("initdb")
    return str(Path(found).parent) if found else None


def os_user():
    """the OS user the server runs as when the tests run as root (PostgreSQL refuses root): YUMI_PG_USER, default `postgres`"""
    return os.environ.get("YUMI_PG_USER", "postgres")


def available():
    if bindir() is None:
        return "PostgreSQL server binaries (initdb, pg_ctl) are not installed"
    try:
        import psycopg  # noqa: F401
    except ImportError:
        return "psycopg is not installed"
    if os.geteuid() == 0:
        import pwd
        try:
            pwd.getpwnam(os_user())
        except KeyError:
            return "running as root and no %s OS user exists" % os_user()
    return None


class TempPostgres:
    def __init__(self):
        self.tmp = None

    def run(self, *args, check=True):
        command = [str(Path(bindir()) / args[0]), *args[1:]]
        if os.geteuid() == 0:
            command = ["runuser", "-u", os_user(), "--", "env", "LC_ALL=C.UTF-8", *command]
        return subprocess.run(command, capture_output=True, text=True, check=check, cwd="/tmp")

    def __enter__(self):
        self.tmp = tempfile.mkdtemp(prefix="yumi-pg-")
        if os.geteuid() == 0:
            import pwd
            os.chown(self.tmp, pwd.getpwnam(os_user()).pw_uid, pwd.getpwnam(os_user()).pw_gid)
        os.chmod(self.tmp, 0o700)
        data = Path(self.tmp) / "data"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.run("initdb", "-D", str(data), "-A", "trust", "-U", "postgres", "--no-sync", "-E", "UTF8")
        options = (f"-p {self.port} -c listen_addresses=127.0.0.1 -c unix_socket_directories={self.tmp} "
                   "-c fsync=off -c max_connections=60")
        self.run("pg_ctl", "-D", str(data), "-o", options, "-w", "-l", str(Path(self.tmp) / "log"), "start")
        return self

    def url(self, database="postgres"):
        return f"postgresql://postgres@127.0.0.1:{self.port}/{database}"

    def create_database(self, name):
        import psycopg
        with psycopg.connect(self.url(), autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}"')
            conn.execute(f'CREATE DATABASE "{name}"')
        return self.url(name)

    def __exit__(self, *exc):
        try:
            self.run("pg_ctl", "-D", str(Path(self.tmp) / "data"), "-m", "immediate", "-w", "stop", check=False)
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)

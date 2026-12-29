"""A clean Linux for the tests of the pages: a folder with the usual commands of a small system (bash, tar, curl, sqlite3, openssl ...) and nothing of a developer: no Python, no compiler,
no YumiScript.  Commands run there as an ordinary user `you` with the home folder /home/you, processes, a loopback network and a /tmp of their own.  Needs root and `unshare`, `nsenter`, `chroot`;
nothing outside of the folder is written.  UserSystemd adds the real `systemd --user` of this machine, for the pages about services: it is a process of that system only, no service of this
machine sees it; the one thing outside of the folder is a control group of its own, which is removed at the end."""
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

COMMANDS = ("bash sh env ls cat cp mv rm mkdir rmdir chmod ln touch head tail sort uniq wc cut tr sed grep find date sleep kill printf echo true false test id uname dirname basename mktemp "
            "tar gzip gunzip unzip curl openssl sqlite3 sha256sum install ps stty timeout seq diff nano").split()
UID = 1000


def missing():
    """why it cannot run here, or None"""
    if os.name != "posix" or sys.platform != "linux" or os.geteuid() != 0:
        return "needs root on Linux"
    lost = [c for c in ("unshare", "nsenter", "chroot", "ldd", "tar", "curl", "openssl", "sqlite3") if not shutil.which(c)]
    return "not installed: " + ", ".join(lost) if lost else None


def libraries(program):
    said = subprocess.run(["ldd", str(program)], capture_output=True, text=True).stdout
    return [word for line in said.splitlines() for word in line.split() if word.startswith("/")]


class CleanSystem:
    def __init__(self, folder, without=()):
        self.root = Path(folder)
        self.without = set(without)
        self.make()
        self.start()

    def make(self):
        r = self.root
        for d in ("usr/bin", "usr/lib", "usr/lib64", "etc/ssl", "proc", "dev", "tmp", "run", "home/you/Downloads"):
            (r / d).mkdir(parents=True, exist_ok=True)
        for short in ("bin", "lib", "lib64"):
            os.symlink("usr/" + short, r / short)
        # YUMI_CLEAN_TOOLS: another folder with programs, for what this machine itself does not have (unzip)
        places = "/usr/bin:/bin:/usr/sbin:/sbin:" + os.environ.get("YUMI_CLEAN_TOOLS", "/nonexistent")
        wanted = [shutil.which(c, path=places) for c in COMMANDS if c not in self.without]
        copied = set()
        for found in filter(None, wanted):
            shutil.copy2(os.path.realpath(found), r / "usr/bin" / Path(found).name)
            for lib in libraries(found):
                if lib not in copied:
                    copied.add(lib)
                    # a library of /usr/local/lib is found there only with an ld.so.cache, which this system does not have: it goes to the usual ones
                    to = r / (lib.lstrip("/") if lib.startswith(("/lib", "/usr/lib")) else "usr/lib/" + Path(lib).name)
                    to.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(os.path.realpath(lib), to)
        # what every Linux has beside its libc.so.6 (one package), whether one of the commands above asks for it or not
        for libc in [lib for lib in copied if Path(lib).name == "libc.so.6"]:
            for name in ("libdl.so.2", "libpthread.so.0", "libm.so.6", "librt.so.1"):
                if Path(libc).with_name(name).exists():
                    shutil.copy2(Path(libc).with_name(name), r / Path(libc).with_name(name).relative_to("/"))
        for name in ("etc/ssl/openssl.cnf", "etc/os-release"):
            if Path("/" + name).exists():
                shutil.copy2("/" + name, r / name)
        # openssl reads the configuration of its own folder
        conf = subprocess.run(["openssl", "version", "-d"], capture_output=True, text=True).stdout.partition('"')[2].rstrip('"\n')
        if conf and Path(conf, "openssl.cnf").exists():
            (r / conf.lstrip("/")).mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(conf, "openssl.cnf"), r / conf.lstrip("/") / "openssl.cnf")
        (r / "etc/passwd").write_text(f"root:x:0:0:root:/root:/bin/bash\nyou:x:{UID}:{UID}:you:/home/you:/bin/bash\n")
        (r / "etc/group").write_text(f"root:x:0:\nyou:x:{UID}:\n")
        (r / "etc/hosts").write_text("127.0.0.1 localhost\n")
        os.chmod(r / "tmp", 0o1777)
        for name, major, minor in (("null", 1, 3), ("zero", 1, 5), ("random", 1, 8), ("urandom", 1, 9), ("tty", 5, 0)):
            os.mknod(r / "dev" / name, 0o020666, os.makedev(major, minor))
            os.chmod(r / "dev" / name, 0o666)
        for name, to in (("fd", "/proc/self/fd"), ("stdin", "/proc/self/fd/0"), ("stdout", "/proc/self/fd/1"), ("stderr", "/proc/self/fd/2")):
            os.symlink(to, r / "dev" / name)
        self.own(r / "home/you")

    def own(self, path):
        for p in [path, *Path(path).rglob("*")]:
            os.lchown(p, UID, UID)

    def start(self):
        inside = ("import fcntl, os, socket, struct, subprocess, sys\n"
                  "s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)\n"
                  "fcntl.ioctl(s, 0x8914, struct.pack('16sh', b'lo', 0x1 | 0x40))\n"
                  "subprocess.run(['mount', '-t', 'proc', 'proc', sys.argv[1] + '/proc'], check=True)\n"
                  "print('ready', flush=True)\n"
                  "import signal; signal.pause()\n")
        self.holder = subprocess.Popen(["unshare", "--mount", "--pid", "--net", "--ipc", "--uts", "--fork", "--kill-child", "--propagation", "private", sys.executable, "-I", "-c", inside, str(self.root)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if self.holder.stdout.readline().strip() != "ready":
            raise RuntimeError("no namespaces: " + self.holder.stderr.read())
        self.pid = int(Path(f"/proc/{self.holder.pid}/task/{self.holder.pid}/children").read_text().split()[0])

    def command(self, *words):
        return ["nsenter", "-t", str(self.pid), "-m", "-p", "-n", "-i", "-u", shutil.which("chroot"), f"--userspec={UID}:{UID}", "--groups=", str(self.root), *words]

    def run(self, *words, env=None, **more):
        return subprocess.run(self.command(*words), env=env or self.environment(), **more)

    def environment(self, **more):
        return {"PATH": "/usr/bin:/bin", "HOME": "/home/you", "LANG": "C.UTF-8", "TERM": "xterm", **more}

    def answers(self, port):
        return self.run("bash", "-c", f"exec 3<>/dev/tcp/127.0.0.1/{port}", capture_output=True).returncode == 0

    def close(self):
        os.kill(self.holder.pid, signal.SIGKILL)
        self.holder.wait()
        self.holder.stdout.close()
        self.holder.stderr.close()
        time.sleep(0.1)


class UserSystemd:
    """the manager of the services of `you`; stop() and start() are what a shutdown and a start of the computer are for it once lingering is on (the systemd of the system, which starts it then,
    is not here, and neither are `loginctl` and the journal)"""
    PROGRAMS = ("/usr/lib/systemd/systemd", "/usr/lib/systemd/systemd-executor", "/usr/bin/systemctl")
    RUNTIME = f"/run/user/{UID}"

    @staticmethod
    def missing():
        if not all(Path(p).exists() for p in UserSystemd.PROGRAMS):
            return "no systemd on this machine"
        if not Path("/sys/fs/cgroup/cgroup.procs").exists() or not os.access("/sys/fs/cgroup", os.W_OK):
            return "no control groups (version 2) that can be written"
        return None

    def __init__(self, system):
        self.system, self.manager = system, None
        root = system.root
        for program in self.PROGRAMS:
            for file in [program, *libraries(program)]:
                to = root / file.lstrip("/")
                to.parent.mkdir(parents=True, exist_ok=True)
                if not to.exists():
                    shutil.copy2(os.path.realpath(file), to)
        shutil.copytree("/usr/lib/systemd/user", root / "usr/lib/systemd/user", symlinks=True)
        for folder in ("run/systemd/system", "sys/fs/cgroup", self.RUNTIME.lstrip("/")):          # the first one is how programs ask whether systemd runs here
            (root / folder).mkdir(parents=True, exist_ok=True)
        os.chown(root / self.RUNTIME.lstrip("/"), UID, UID)
        os.chmod(root / self.RUNTIME.lstrip("/"), 0o700)
        os.chmod(root, 0o755)
        self.group = Path("/sys/fs/cgroup") / ("yumiscript-clean-%d" % system.holder.pid)

    def start(self):
        self.group.mkdir()
        for file in (self.group, *(self.group / name for name in ("cgroup.procs", "cgroup.threads", "cgroup.subtree_control"))):
            os.chown(file, UID, UID)
        inside = ("import ctypes, os, subprocess, sys\n"
                  "group, root, user, runtime = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]\n"
                  "open(group + '/cgroup.procs', 'w').write('0')\n"
                  "if ctypes.CDLL(None, use_errno=True).unshare(0x02000000): raise OSError(ctypes.get_errno(), 'no namespace for control groups')\n"
                  "subprocess.run(['mount', '-t', 'cgroup2', 'cgroup2', root + '/sys/fs/cgroup'], check=True)\n"
                  "os.chroot(root); os.chdir('/'); os.setgroups([]); os.setgid(user); os.setuid(user)\n"
                  "os.execve('/usr/lib/systemd/systemd', ['systemd', '--user'], {'HOME': '/home/you', 'USER': 'you', 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'XDG_RUNTIME_DIR': runtime,\n"
                  "           'SYSTEMD_LOG_TARGET': 'console'})\n")
        with open(self.system.root / "tmp/systemd.log", "ab") as log:
            self.manager = subprocess.Popen(["nsenter", "-t", str(self.system.pid), "-m", "-p", "-n", "-i", "-u", sys.executable, "-I", "-c", inside, str(self.group), str(self.system.root), str(UID), self.RUNTIME],
                                            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        end = time.time() + 30
        while self.control("is-system-running").stdout.strip() != "running":
            if time.time() > end or self.manager.poll() is not None:
                raise RuntimeError("systemd --user did not start: " + (self.system.root / "tmp/systemd.log").read_text(errors="replace")[-1500:])
            time.sleep(0.1)

    def control(self, *words):
        return self.system.run("systemctl", "--user", *words, env=self.system.environment(XDG_RUNTIME_DIR=self.RUNTIME), capture_output=True, text=True)

    def stop(self):
        if self.manager is None:
            return
        if self.manager.poll() is None:
            self.control("exit")
            try:
                self.manager.wait(30)
            except subprocess.TimeoutExpired:
                self.manager.kill()
                self.manager.wait()
        self.manager = None
        subprocess.run(["nsenter", "-t", str(self.system.pid), "-m", "umount", str(self.system.root / "sys/fs/cgroup")], capture_output=True)
        for _ in range(50):
            try:
                for folder, _, _ in os.walk(self.group, topdown=False):
                    os.rmdir(folder)
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("the control group is still in use: " + str(self.group))

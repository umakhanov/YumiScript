#!/usr/bin/env python3
"""Reference data and generated tables for the Darwin (macOS) arm64 layer (selfhost/native/targets/macho/darwin_layer.yus).

  python3 platform/gen_darwin_tables.py --fetch      download the reference sources (needs network) and write platform/data/darwin_reference.txt
  python3 platform/gen_darwin_tables.py              write selfhost/native/targets/macho/darwin_tables.yus from platform/data/darwin_reference.txt
  python3 platform/gen_darwin_tables.py --check      exit 1 when darwin_tables.yus differs from what the reference data gives

Nothing here is read from memory: the three tables are derived by NAME from two independent public sources.
  * Darwin numbers, errno values and flag values: the Go standard library (go1.12, syscall/zsysnum_darwin_arm64.go and zerrors_darwin_arm64.go, which Go
    generates from the macOS SDK headers /usr/include/sys/syscall.h and errno.h, fcntl.h, mman.h) and, as a cross-check of the numbers, Apple's xnu
    bsd/kern/syscalls.master (apple-oss-distributions/xnu tag xnu-8792.81.2);
  * Linux values: syscall/zsysnum_linux_amd64.go and zerrors_linux_arm64.go of the same Go release.
The reference file keeps only the lines the layer needs.  The DARWIN side has never been executed here: see docs/PLATFORMS.md section 6.1."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "platform" / "data" / "darwin_reference.txt"
OUT = ROOT / "selfhost" / "native" / "targets" / "macho" / "darwin_tables.yus"
GO = "https://raw.githubusercontent.com/golang/go/go1.12/src/syscall/"
XNU = "https://raw.githubusercontent.com/apple-oss-distributions/xnu/xnu-8792.81.2/bsd/kern/syscalls.master"
FILES = {"zsysnum_darwin_arm64.go": GO, "zsysnum_linux_amd64.go": GO, "zerrors_darwin_arm64.go": GO, "zerrors_linux_arm64.go": GO}

# the Linux x86-64 system calls the YumiScript runtime makes (rt/*.yus) and what the layer does for each
#   direct: renumber + translate the error; flags: renumber with flag translation in a shim; shim: emulated; unsupported: refused at compile time
LAYER = [
    # (linux name, darwin name, class)
    ("read", "read", "direct"), ("write", "write", "direct"), ("close", "close", "direct"), ("munmap", "munmap", "direct"), ("mprotect", "mprotect", "direct"), ("getsockopt", "getsockopt", "direct"),
    ("pread64", "pread", "direct"), ("dup2", "dup2", "direct"), ("getpid", "getpid", "direct"), ("execve", "execve", "direct"),
    ("wait4", "wait4", "direct"), ("kill", "kill", "direct"), ("chdir", "chdir", "direct"), ("rename", "rename", "direct"),
    ("mkdir", "mkdir", "direct"), ("rmdir", "rmdir", "direct"), ("unlink", "unlink", "direct"), ("readlink", "readlink", "direct"),
    ("chmod", "chmod", "direct"), ("getppid", "getppid", "direct"), ("setsid", "setsid", "direct"), ("getpgid", "getpgid", "direct"), ("poll", "poll", "direct"),
    ("exit", "exit", "direct"), ("exit_group", "exit", "direct"),
    ("open", "open", "flags"), ("mmap", "mmap", "flags"), ("fcntl", "fcntl", "flags"),
    ("fork", "fork", "shim"), ("pipe2", "pipe", "shim"), ("nanosleep", "select", "shim"), ("clock_gettime", "gettimeofday", "shim"),
    ("getrandom", "getentropy", "shim"),
    ("stat", "stat64", "unsupported"), ("lstat", "lstat64", "unsupported"), ("getdents64", "getdirentries64", "unsupported"),
    ("rt_sigaction", "sigaction", "unsupported"), ("rt_sigprocmask", "sigprocmask", "unsupported"), ("prctl", None, "unsupported"),
    ("signalfd4", None, "unsupported"), ("memfd_create", None, "unsupported"), ("getcwd", None, "unsupported"), ("socket", "socket", "unsupported"), ("connect", "connect", "unsupported"),
    ("sendto", "sendto", "unsupported"), ("recvfrom", "recvfrom", "unsupported"), ("shutdown", "shutdown", "unsupported"),
    ("bind", "bind", "unsupported"), ("listen", "listen", "unsupported"), ("getsockname", "getsockname", "unsupported"),
    ("getpeername", "getpeername", "unsupported"), ("setsockopt", "setsockopt", "unsupported"), ("accept4", "accept", "unsupported"),
    ("getrlimit", "getrlimit", "unsupported"), ("setitimer", "setitimer", "unsupported"), ("setrlimit", "setrlimit", "unsupported"),
]
FLAG_NAMES = ["O_CREAT", "O_EXCL", "O_TRUNC", "O_APPEND", "O_NONBLOCK", "O_CLOEXEC", "O_DIRECTORY", "O_NOFOLLOW", "O_NOCTTY", "MAP_ANON", "MAP_ANONYMOUS",
              "MAP_PRIVATE", "MAP_SHARED", "MAP_FIXED", "F_DUPFD", "F_GETFD", "F_SETFD", "F_GETFL", "F_SETFL", "F_DUPFD_CLOEXEC", "FD_CLOEXEC"]


def fetch():
    work = Path("/tmp/yumiscript-darwin-ref")
    work.mkdir(exist_ok=True)
    for name, base in FILES.items():
        subprocess.run(["curl", "-sSf", "-m", "120", "-o", str(work / name), base + name], check=True)
    subprocess.run(["curl", "-sSf", "-m", "120", "-o", str(work / "syscalls.master"), XNU], check=True)
    sysnum = lambda f: {m.group(1): int(m.group(2)) for m in re.finditer(r"^\s*SYS_(\w+)\s*=\s*(\d+)", (work / f).read_text(), re.M)}
    errno = lambda f: {m.group(1): int(m.group(2), 16) for m in re.finditer(r"^\s*(E[A-Z0-9]+)\s*=\s*Errno\(0x([0-9a-f]+)\)", (work / f).read_text(), re.M)}
    consts = lambda f: {m.group(1): int(m.group(2), 16) for m in re.finditer(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(0x[0-9a-f]+)\s*$", (work / f).read_text(), re.M) if m.group(1) in FLAG_NAMES} if False else None
    def flag(f):
        out = {}
        for m in re.finditer(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*0x([0-9a-f]+)\s*$", (work / f).read_text(), re.M):
            if m.group(1) in FLAG_NAMES:
                out[m.group(1)] = int(m.group(2), 16)
        return out
    xnu = {}
    for line in (work / "syscalls.master").read_text().splitlines():
        m = re.match(r"^(\d+)\s+\S+\s+\S+\s+\{\s*\S+(?:\s+\*)?\s*(\w+)\(", line)
        if m:
            xnu.setdefault(re.sub(r"^sys_", "", m.group(2)), int(m.group(1)))
    dn, ln = sysnum("zsysnum_darwin_arm64.go"), sysnum("zsysnum_linux_amd64.go")
    lines = ["# reference data for platform/gen_darwin_tables.py (see its docstring for the sources); regenerate with --fetch",
             "# sysnum linux NAME NUMBER | sysnum darwin NAME NUMBER | xnu NAME NUMBER | errno NAME DARWIN LINUX | flag NAME DARWIN LINUX"]
    for lname, dname, _ in LAYER:
        key = lname.upper()
        if key in ln:
            lines.append("sysnum linux %s %d" % (lname, ln[key]))
    lines.append("sysnum linux memfd_create 319")
    lines.append("sysnum linux getrandom 318")   # newer than the Go table (Linux 3.17, x86-64 number 318: the runtime uses it)
    for lname, dname, _ in LAYER:
        if dname:
            key = dname.upper()
            if key in dn:
                lines.append("sysnum darwin %s %d" % (dname, dn[key]))
            elif dname in xnu:
                lines.append("sysnum darwin %s %d" % (dname, xnu[dname]))      # newer than the Go table (getentropy, macOS 10.12)
            if dname in xnu:
                lines.append("xnu %s %d" % (dname, xnu[dname]))
    de, le = errno("zerrors_darwin_arm64.go"), errno("zerrors_linux_arm64.go")
    for name in sorted(set(de) & set(le), key=lambda n: de[n]):
        lines.append("errno %s %d %d" % (name, de[name], le[name]))
    df, lf = flag("zerrors_darwin_arm64.go"), flag("zerrors_linux_arm64.go")
    for name in FLAG_NAMES:
        if name in df and name in lf:
            lines.append("flag %s %d %d" % (name, df[name], lf[name]))
    DATA.write_text("\n".join(lines) + "\n")
    print("wrote", DATA, len(lines), "lines")


def load():
    sysnum = {"linux": {}, "darwin": {}}
    xnu, errno, flags = {}, [], {}
    for line in DATA.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        f = line.split()
        if f[0] == "sysnum":
            sysnum[f[1]][f[2]] = int(f[3])
        elif f[0] == "xnu":
            xnu[f[1]] = int(f[2])
        elif f[0] == "errno":
            errno.append((f[1], int(f[2]), int(f[3])))
        elif f[0] == "flag":
            flags[f[1]] = (int(f[2]), int(f[3]))
    return sysnum, xnu, errno, flags


def tables():
    sysnum, xnu, errno, flags = load()
    numbers = {}      # linux number -> [darwin number, class, linux name]
    for lname, dname, cls in LAYER:
        ln = sysnum["linux"][lname]
        dn = sysnum["darwin"].get(dname) if dname else None
        numbers[ln] = [dn, cls, lname]
    errmap = {}
    for name, d, l in errno:
        if d == l:
            continue
        if d in errmap and errmap[d] != l:
            raise SystemExit("errno %d maps to two Linux values (%s)" % (d, name))
        errmap[d] = l
    top = max(max(d for _, d, _ in errno), 106)
    table = [errmap.get(i, 0) for i in range(top + 1)]
    return sysnum, xnu, errno, flags, numbers, table


def render():
    sysnum, xnu, errno, flags, numbers, table = tables()
    single = lambda v: v != 0 and v & (v - 1) == 0
    open_flags = [(n, *flags[n]) for n in ["O_CREAT", "O_EXCL", "O_TRUNC", "O_APPEND", "O_NONBLOCK", "O_CLOEXEC", "O_DIRECTORY", "O_NOFOLLOW", "O_NOCTTY"]
                  if single(flags[n][0]) and single(flags[n][1])]
    out = ["// GENERATED by platform/gen_darwin_tables.py from platform/data/darwin_reference.txt - do not edit.  Linux x86-64 -> Darwin arm64 tables for darwin_layer.yus.",
           "// Never executed on macOS (docs/PLATFORMS.md section 6.1).",
           "// NUMBERS: Linux x86-64 system call number -> [Darwin BSD number or -1, class, Linux name]; class direct | flags | shim | unsupported",
           "let NUMBERS = {" + ", ".join("%d: [%d, \"%s\", \"%s\"]" % (k, -1 if v[0] is None else v[0], v[1], v[2]) for k, v in sorted(numbers.items())) + "}",
           "// ERRNO_TABLE[darwin errno] = the Linux errno that differs from it (0: the same number, or no Linux counterpart by name); length %d" % len(table),
           "let ERRNO_TABLE = [" + ", ".join(str(x) for x in table) + "]",
           "// OPEN_FLAGS: [Linux bit, Darwin bit] of the single-bit open(2) flags whose values differ; access modes (0, 1, 2) are equal on both",
           "let OPEN_FLAGS = [" + ", ".join("[%d, %d]" % (l, d) for _, d, l in open_flags) + "]",
           "let MAP_ANON = [%d, %d]" % (flags["MAP_ANON"][1], flags["MAP_ANON"][0]),
           "let F_DUPFD_CLOEXEC = [%d, %d]" % (flags["F_DUPFD_CLOEXEC"][1], flags["F_DUPFD_CLOEXEC"][0]),
           ""]
    return "\n".join(out)


def main(argv):
    if "--fetch" in argv:
        fetch()
        return 0
    text = render()
    if "--check" in argv:
        return 0 if OUT.read_text() == text else 1
    OUT.write_text(text)
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

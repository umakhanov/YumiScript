"""Runs a tutorial page as a script (used by test_tutorial_webapp.py): every command and every file of the page is executed with the toolchain
built from this tree, and every promised output is compared.

The page is a list of blocks (fenced) and directives (`<!-- test: stop -->`) in document order.  What a block is:

    ```sh                       commands run with bash in the working folder of the page (one shell per block; the folder and the exported
                                variables stay for the next block); the exit status must be 0; the output (standard output and error together)
                                is compared with the ```text block that follows it, when there is one
    ```sh fails                 the same, but the exit status must NOT be 0
    ```sh server                a program that keeps running (a web server): started in the background; the page goes on when its port answers;
                                the ```text block after it lists the first lines that it printed; it stops at `<!-- test: stop -->` or at the end
    ```sh answers=2_+_3|        what a person types while the command runs: lines, with | between them and _ for a space (the program of the page asks with `input`)
    ```text                     only directly after an sh block: the expected output
    ```yumiscript file=PATH [check|error]   a file of the project; written to PATH (relative to the working folder of the page) when the reader creates it
    ```html|toml|json file=PATH         the same, for files that are not YumiScript
    <!-- test: browser -->              a check of the running page in a browser (hook `runner.browser`; NOT MEASURED when the machine has none)

Any other block is an error ("unverified block"): a page may not carry code that nobody runs.

In expected output:  a line `...` stands for any number of lines (also none);  `[VERSION]` is a version number;  `[ANY]` is any text within a line;  `/home/you` is the home folder of the
runner;  the port 8123 of the page is replaced by a free port in commands, files and outputs.
"""
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FENCE = re.compile(r"^```([^\n]*)\n(.*?)^```[ \t]*$", re.S | re.M)
DIRECTIVE = re.compile(r"<!--\s*test:\s*([a-z-]+)\s*-->")


class Item:
    def __init__(self, kind, info, text, line):
        self.kind, self.info, self.text, self.line = kind, info, text, line
        words = info.split()
        self.tag = words[0] if words else ""
        self.words = words[1:]
        self.file = next((w[5:] for w in self.words if w.startswith("file=")), None)

    def __repr__(self):
        return "<%s %s line %d>" % (self.kind, self.info, self.line)


def parse(path):
    """the code blocks and directives of a Markdown page, in order"""
    text = Path(path).read_text(encoding="utf-8")
    found = []
    for m in FENCE.finditer(text):
        found.append((m.start(), Item("block", m.group(1).strip(), m.group(2), text[:m.start()].count("\n") + 2)))
    for m in DIRECTIVE.finditer(text):
        found.append((m.start(), Item("directive", m.group(1), "", text[:m.start()].count("\n") + 1)))
    return [item for _, item in sorted(found, key=lambda pair: pair[0])]


def code_blocks(path):
    """what the two languages of a page must share: (tag, words, text) of every block, directives included"""
    return [(i.kind, i.info, i.text) for i in parse(path)]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def pattern_matches(expected, actual):
    """expected lines (with `...` and [VERSION]) against the actual lines"""
    def line_ok(want, got):
        rx = re.escape(want).replace(re.escape("[VERSION]"), r"\d+\.\d+\.\d+\S*").replace(re.escape("[ANY]"), r".*")
        return re.fullmatch(rx, got) is not None

    def go(i, j):
        if i == len(expected):
            return j == len(actual)
        if expected[i] == "...":
            return any(go(i + 1, k) for k in range(j, len(actual) + 1))
        return j < len(actual) and line_ok(expected[i], actual[j]) and go(i + 1, j + 1)

    return go(0, 0)


class PageError(AssertionError):
    pass


class Runner:
    def __init__(self, workdir, home, path, port, extra_env=None, hints="1"):
        self.workdir, self.home, self.port = Path(workdir), Path(home), port
        self.cwd = self.workdir
        self.state = Path(tempfile.mkdtemp(prefix="state-", dir=str(self.workdir)))
        self.env = {"PATH": path, "HOME": str(home), "TMPDIR": str(home / "tmp"), "LANG": "C.UTF-8", "YUMI_PORT": str(port), "YUMI_HINTS": hints}
        self.env.update(extra_env or {})
        (home / "tmp").mkdir(exist_ok=True)
        self.servers = []
        self.log = []
        self.browser = lambda runner: None

    # -- text normalization ---------------------------------------------------------------------------------------------------
    def to_real(self, text):
        return text.replace("8123", str(self.port)).replace("/home/you", str(self.home))

    def to_page(self, text):
        out = text.replace(str(self.home), "/home/you").replace(str(self.port), "8123")
        return out

    # -- one shell block ------------------------------------------------------------------------------------------------------
    def shell(self, commands, timeout=240, answers=None):
        script = self.state / "block.sh"
        script.write_text(
            "trap 'rc=$?; pwd > \"%s/cwd\"; env -0 > \"%s/env\"; exit $rc' EXIT\nset -e\ncd \"%s\"\n%s\n" % (self.state, self.state, self.cwd, self.to_real(commands)),
            encoding="utf-8")
        r = subprocess.run(["bash", str(script)], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, **({"stdin": subprocess.DEVNULL} if answers is None else {"input": answers.encode()}))
        self.cwd = Path((self.state / "cwd").read_text().strip())
        raw = (self.state / "env").read_bytes().split(b"\0")
        self.env = dict(item.decode().split("=", 1) for item in raw if b"=" in item)
        return r.returncode, r.stdout.decode("utf-8", "replace")

    def start_server(self, command, timeout=120):
        script = self.state / ("server%d.sh" % len(self.servers))
        script.write_text("cd \"%s\"\n%s\n" % (self.cwd, self.to_real(command)), encoding="utf-8")
        logfile = self.state / ("server%d.log" % len(self.servers))
        log = open(logfile, "wb")
        p = subprocess.Popen(["bash", str(script)], env=self.env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        self.servers.append((p, logfile, log))
        deadline = time.time() + timeout
        while time.time() < deadline:
            if p.poll() is not None:
                raise PageError("the server stopped (status %s): %s" % (p.returncode, logfile.read_text(errors="replace")[-1500:]))
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.3)
        else:
            raise PageError("the server did not answer on port %d in %d s: %s" % (self.port, timeout, logfile.read_text(errors="replace")[-1500:]))
        for _ in range(50):  # the first line may come a moment after the port opens
            if logfile.read_text(errors="replace").strip():
                break
            time.sleep(0.1)
        time.sleep(0.2)
        return logfile.read_text(errors="replace")

    def stop_servers(self):
        while self.servers:
            p, logfile, log = self.servers.pop()
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            log.close()
            # p is the shell: the program itself may still finish what it does.  A server that begins now must not be mistaken for the old one
            deadline = time.time() + 30
            while True:
                try:
                    socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                except OSError:
                    break
                if time.time() > deadline:
                    raise PageError("the server still answers on port %d 30 s after it was stopped" % self.port)
                time.sleep(0.1)

    # -- the page -------------------------------------------------------------------------------------------------------------
    def run_page(self, items, label):
        i = 0
        try:
            while i < len(items):
                item = items[i]
                i += 1
                if item.kind == "directive":
                    if item.info == "stop":
                        self.stop_servers()
                    elif item.info == "browser":
                        self.browser(self)
                    else:
                        raise PageError("%s: unknown directive %r (line %d)" % (label, item.info, item.line))
                    continue
                expected = None
                if item.tag == "sh":
                    if i < len(items) and items[i].kind == "block" and items[i].tag == "text":
                        expected = items[i].text.rstrip("\n").split("\n")
                        i += 1
                    self.sh(item, expected, label)
                elif item.file is not None and item.tag in ("yumiscript", "yus", "html", "toml", "json", "sql", "ini"):
                    self.write(item)
                else:
                    raise PageError("%s line %d: unverified block ```%s (a block must be a command, a file of the project or the output of a command)" % (label, item.line, item.info))
        finally:
            self.stop_servers()

    def write(self, item):
        target = self.cwd / self.to_real(item.file)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_real(item.text), encoding="utf-8")

    def sh(self, item, expected, label):
        where = "%s line %d" % (label, item.line)
        if "server" in item.words:
            first = self.start_server(item.text)
            if expected is not None:
                shown = self.to_page(first).rstrip("\n").split("\n")
                if not pattern_matches(expected, shown[:max(len(expected), 1)] if "..." not in expected else shown):
                    raise PageError("%s: the first lines of the server\n--- the page\n%s\n--- the program\n%s" % (where, "\n".join(expected), "\n".join(shown)))
            return
        answers = next((w[8:] for w in item.words if w.startswith("answers=")), None)
        rc, out = self.shell(item.text) if answers is None else self.shell(item.text, answers=answers.replace("_", " ").replace("|", "\n") + "\n")
        shown = self.to_page(out).rstrip("\n")
        if os.environ.get("DOC_SCRIPT_SHOW"):
            print("=== %s (exit %d)\n%s" % (where, rc, shown), file=sys.stderr)
        shown_lines = shown.split("\n") if shown else []
        if "fails" in item.words:
            if rc == 0:
                raise PageError("%s: the commands were expected to fail but exit with 0\n%s" % (where, shown))
        elif rc != 0:
            raise PageError("%s: exit status %d\n%s\n--- commands\n%s" % (where, rc, shown, item.text))
        if expected is not None and not pattern_matches(expected, shown_lines):
            raise PageError("%s: the output differs\n--- the page\n%s\n--- the program\n%s" % (where, "\n".join(expected), "\n".join(shown_lines)))

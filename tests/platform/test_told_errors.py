"""What a built program tells the command that started it (rt_begin_told in selfhost/native/rt/core.yus; the command itself: tests/test_built_errors.py): the error with its place and the calls goes
into the file that YUMI_TOLD names, Ctrl+C in a loop and in a sleep says where the program stood.

Linux ARM64 under qemu, Windows under Wine, macOS under the model of test_macos_target.py.  Nothing here ran on a real Windows or macOS."""
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest

import test_macos_target as mac
from _support import host_is_linux_x86_64, applicable, build_native, tool
from test_pe import tool_wine

ERROR = 'import std.system as system\nfn f(x) { return 1 / x }\nprint(system.getenv("YUMI_TOLD", "taken out"))\nf(0)\n'
LOOP = 'fn spin(n) {\n    var i = 0\n    print("on")\n    while true { i = i + 1 }\n}\nspin(3)\n'
SLEEP = 'import std.time as time\nprint("on")\ntime.sleep(60)\nprint("after")\n'
OWN = 'import std.signal as signal\nimport std.time as time\nlet s = signal.watch(["INT"])\nprint("on")\nwhile signal.read(s) == null { time.sleep(0.05) }\nprint("closed")\n'
FINALLY = 'fn turn(n) {\n    try {\n        while n > 0 { let m = n }\n    } catch e { print("caught") } finally { print("inner") }\n}\nprint("on")\ntry {\n    turn(3)\n} finally { print("outer") }\nprint("after")\n'
TARGETS = ("aarch64-linux", "aarch64-macos", "x86_64-windows")


class Told(unittest.TestCase):
    def setUp(self):
        applicable(self, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
        folder = tempfile.TemporaryDirectory(prefix="told_")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.file = self.dir / "told.txt"

    def start(self, target, text):
        (self.dir / "p.yus").write_text(text)
        exe = self.dir / "p.exe"
        done = build_native(self.dir / "p.yus", exe, "--target=" + target)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.file.unlink(missing_ok=True)
        env = dict(os.environ, YUMI_TOLD=str(self.file))
        if target == "x86_64-windows":
            runner, tools = tool_wine()
            # (the runner gives Wine an environment of its own)
            (self.dir / "r.cmd").write_text('@set "YUMI_TOLD=/Z:%s"\r\n@p.exe\r\n@exit /b %%errorlevel%%\r\n' % self.file)
            command, env = ["sh", str(runner), "cmd", "/c", "r.cmd"], dict(os.environ, YUMI_PLATFORM_TOOLS=tools)
        else:
            # (the model takes the file and the name that the program sees)
            command = [str(tool("qemu-aarch64-static"))] + ([str(mac.model()), str(exe)] if target == "aarch64-macos" else []) + [str(exe)]
        return subprocess.Popen(command, cwd=self.dir, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
                                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))

    def end(self, program, target, stop):
        self.addCleanup(lambda: program.poll() is None and os.killpg(program.pid, signal.SIGKILL))
        if stop:
            self.assertEqual(program.stdout.readline().strip(), "on")
            time.sleep(0.5)
            if target != "x86_64-windows":
                program.send_signal(signal.SIGINT)
            else:
                # Wine makes Ctrl+C of the console from SIGINT of the process of the program
                for entry in Path("/proc").iterdir():
                    try:
                        words = (entry / "cmdline").read_bytes() if entry.name.isdigit() else b""
                        if b"p.exe" in words and b"wine_run" not in words and os.getsid(int(entry.name)) == program.pid:
                            os.kill(int(entry.name), signal.SIGINT)
                    except OSError:
                        pass
        out, err = program.communicate(timeout=50)
        program.stdout.close()
        program.stderr.close()
        # (Wine's own services say something at times)
        err = "\n".join(line for line in err.splitlines() if not line.startswith("wine: "))
        said = self.file.read_text().replace(str(self.dir) + "/", "").replace("/Z:", "") if self.file.exists() else None
        return program.returncode, out.replace("\r", ""), err, said

    def each(self, text, wanted, stop=True):
        for target in TARGETS:
            with self.subTest(target=target):
                self.assertEqual(self.end(self.start(target, text), target, stop), wanted)

    def test_an_error(self):
        self.each(ERROR, (1, "taken out\n", "", "YumiScript error: p.yus:2:18: division by zero\n  f called at p.yus:4:1\n"), stop=False)

    def test_stopped_in_a_loop(self):
        self.each(LOOP, (130, "", "", "YumiScript error: p.yus:4:5: stopped with Ctrl+C\n  spin called at p.yus:6:1\n"))

    def test_stopped_while_it_sleeps(self):
        self.each(SLEEP, (130, "", "", "YumiScript error: p.yus:3:1: stopped with Ctrl+C\n"))

    def test_finally_runs_after_ctrl_c(self):
        self.each(FINALLY, (130, "inner\nouter\n", "", "YumiScript error: p.yus:3:9: stopped with Ctrl+C\n  turn called at p.yus:8:5\n"))

    def test_a_program_that_watches_ctrl_c_itself(self):
        """an empty first line tells the command not to hurry it"""
        self.each(OWN, (0, "closed\n", "", "\n"))


if __name__ == "__main__":
    unittest.main()

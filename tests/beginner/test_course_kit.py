"""kits/course: the diary for people who go through "A site in seven days", used by a script in the place of a person (nobody has used it yet).

Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_course_kit"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KIT = ROOT / "kits" / "course"
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

EMPTY = 'web.get("/", fn() => page("Мой сайт") { title("Мой сайт") })\nweb.run()\n'
WHOLE = '''web.get("/", fn() => page("Мой сайт") {
    title("Мой сайт")
    grid { for name in ["Хлеб", "Чай", "Торт"] { card(appear = "up") { text(name) } } }
    form("/send") {
        field("Имя", name = "name")
        submit("Отправить")
    }
    button("Меню", "/menu")
})
web.run()
'''


class Diary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="course_kit_")
        cls.addClassCleanup(folder.cleanup)
        cls.home = Path(folder.name)
        for name in ("trial", "summary"):
            done = subprocess.run([*native_cli.native(), "build", str(KIT / f"{name}.yus"), "-o", str(cls.home / name)], capture_output=True, text=True)
            assert done.returncode == 0, done.stdout + done.stderr

    def site(self, text):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        (self.home / "site.yus").write_text(text, encoding="utf-8")
        running = subprocess.Popen([*native_cli.native(), "run", "site.yus"], cwd=self.home, env={**os.environ, "YUMI_PORT": str(port)}, stdout=subprocess.DEVNULL)
        self.addCleanup(lambda: (running.kill(), running.wait()))
        for _ in range(600):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                return port
            except OSError:
                time.sleep(0.05)
        self.fail("the site did not start")

    def say(self, *lines, port=9):
        done = subprocess.run([str(self.home / "trial")], cwd=self.home, input="\n".join(lines) + "\n", capture_output=True, text=True, env={**os.environ, "YUMI_PORT": str(port)}, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        return done.stdout

    def test_a_person_from_the_first_day_to_the_week_after(self):
        said = self.say("r", "", "1", "12", "1", "сорок", "да", "2", "скобка")
        number = re.search(r"запишите его: (\d{6})", said)[1]
        self.assertIn("Нужно число: 1, 2", said)
        self.say("r", number, "7", "90", "нет", "4", "", "", "", "сдаюсь", "карточки")                                   # no site is running
        said = self.say("e", number, "8", "", "", "give up", "", port=self.site(EMPTY))
        self.assertIn("  + a heading\n  - three cards\n  - a button with an address\n  - a form with a field and a button\n  - a movement when it appears\n", said)
        self.assertIn("Everything is there!", self.say("e", number, "14", "", "", "nothing", port=self.site(WHOLE)))
        diary = json.loads((self.home / f"course-{number}.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(diary), ["days", "number", "programmed before"])
        self.assertEqual(sorted(diary["days"]), ["1", "14", "7", "8"])
        self.assertNotIn("minutes", diary["days"]["1"])                                                                  # "сорок" is no number
        self.assertEqual([diary["days"]["7"][k] for k in ("minutes", "end", "difficulty")], [90, False, 4])
        self.assertEqual([diary["days"][d]["site"]["solved"] for d in ("7", "8", "14")], [False, False, True])
        out = subprocess.run([str(self.home / "summary")], cwd=self.home, capture_output=True, text=True)
        self.assertEqual(out.stderr, "")
        rows = [line.split() for line in out.stdout.splitlines() if re.match(r"\d", line)]
        self.assertEqual(rows[:3], [["1", "1", "1", "-", "2", "-", "-"], ["7", "1", "0", "90", "4", "0/1", "-"], ["8", "1", "-", "-", "-", "0/1", "-"]])
        self.assertEqual(rows[3][:6], ["14", "1", "-", "-", "-", "1/1"])
        self.assertIn("day 1, stuck: скобка", out.stdout)
        self.assertIn("Fewer than ten people", out.stdout)

    def test_an_unknown_number(self):
        self.assertIn("нет", self.say("r", "111111"))

    def test_only_this_computer_is_asked(self):
        text = (KIT / "trial.yus").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\b(?:api|http|net|web|telegram|ai|grpc)\.\w+\([^ ]{0,20}", text), ['api.get("http://127.0.0.1:"'])


if __name__ == "__main__":
    unittest.main()

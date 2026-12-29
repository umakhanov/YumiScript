"""kits/beginners: the kit for living testers, gone through by a script in the place of a person (what real people do with it is NOT known: nobody has used it yet).

  * a whole run in Russian with Python beside YumiScript: every task has solutions in both languages for both variants, a wrong try is counted and explained, "give up" goes on;
  * the result file holds times, checks, errors and answers, and neither the folder nor the name of the user;
  * a program that never ends is stopped; the kit opens no network connection (strace, where it is there) and names no module that could;
  * summary.yus makes a table of several results.
Run:  cd tests/beginner && PYTHONPATH=$PWD/../.. python3 -m unittest test_kit"""
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KIT = ROOT / "kits" / "beginners"
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]
import native_cli  # noqa: E402

PY_LIST = "xs = []\nwhile True:\n    x = input()\n    if x == '':\n        break\n    xs.append(x)\nfor i, x in enumerate(xs, 1):\n    print(f'{i}%s {x}')\n"
MN_LIST = "var xs = []\nwhile true {\n    let x = input()\n    if x == \"\" { break }\n    xs.add(x)\n}\nfor i, x in xs { print(f\"${i + 1}%s $x\") }\n"
PY_COUNT = "seen = {}\nfor w in input().split():\n    seen[w] = seen.get(w, 0) + 1\nfor w, n in seen.items():\n    print(w, n)\n"
MN_COUNT = "var seen = {}\nfor w in input().split(\" \") { seen[w] = seen.get(w, 0) + 1 }\nfor w, n in seen { print(w, n) }\n"
# (task, variant, language): a solution
GOOD = {
    (1, "A", "YumiScript"): 'print(f"Привет, ${input()}!")', (1, "A", "Python"): 'print(f"Привет, {input()}!")',
    (1, "B", "YumiScript"): 'print(f"${input()}, красивый город!")', (1, "B", "Python"): 'print(f"{input()}, красивый город!")',
    (2, "A", "YumiScript"): 'let n = int(input())\nif n < 7 { print("бесплатно") } else if n < 18 { print(50) } else { print(100) }', (2, "A", "Python"): 'n = int(input())\nprint("бесплатно" if n < 7 else 50 if n < 18 else 100)',
    (2, "B", "YumiScript"): 'let n = int(input())\nif n < 0 { print("мороз") } else if n < 20 { print("прохладно") } else { print("тепло") }', (2, "B", "Python"): 'n = int(input())\nprint("мороз" if n < 0 else "прохладно" if n < 20 else "тепло")',
    (3, "A", "YumiScript"): MN_LIST % ".", (3, "A", "Python"): PY_LIST % ".", (3, "B", "YumiScript"): MN_LIST % ")", (3, "B", "Python"): PY_LIST % ")",
    (5, "A", "YumiScript"): MN_COUNT, (5, "A", "Python"): PY_COUNT, (5, "B", "YumiScript"): MN_COUNT, (5, "B", "Python"): PY_COUNT,
}


class Kit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="kit_")
        cls.addClassCleanup(folder.cleanup)
        cls.home = Path(folder.name)
        for name in ("kit", "summary"):
            done = subprocess.run([*native_cli.native(), "build", str(KIT / f"{name}.yus"), "-o", str(cls.home / name)], capture_output=True, text=True)
            assert done.returncode == 0, done.stdout + done.stderr

    def person(self, folder, argv, act, both, language="r"):
        """starts the kit and plays a tester: `act(task, variant, language, text, file)` gives the lines that are typed after "ready" until the task is over"""
        folder.mkdir()
        env = {**os.environ, "KIT_YUMISCRIPT": native_cli.native()[0], "KIT_PYTHON": sys.executable, "TMPDIR": str(self.home)}
        kit = subprocess.Popen(argv, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        self.addCleanup(lambda: (kit.kill(), kit.wait(), kit.stdin.close(), kit.stdout.close(), kit.stderr.close()))
        said = ""

        def until(*ends):
            nonlocal said
            part = ""
            while not any(part.endswith(e) for e in ends):
                c = kit.stdout.read(1)
                self.assertTrue(c, "the kit ended: " + part + (kit.stderr.read() if kit.poll() is not None else ""))
                part += c
            said += part
            return part

        def type_(line):
            kit.stdin.write(line + "\n")
            kit.stdin.flush()
        until("(r/e): ")
        type_(language)
        for line in ("да", "2", "1", "да" if both else "нет"):
            until("(да/нет) ", "(1-5): ")
            type_(line)
        for _ in range(10 if both else 5):
            head = until("пойдёт время. ")
            number, tongue = re.search(r"Задача (\d) - (\w+)", head).groups()
            file = folder / "work" / re.search(r"work/(\S+)", head)[1]
            variant = "A" if re.search("поздоровайтесь|возраст|покупки|суммy|сумму|каждое слово", head) else "B"
            type_("")
            lines = act(int(number), variant, tongue, file)
            while until("дальше. ", "(1-5): ").endswith("дальше. "):       # the next line, and the next text of the program, only after the last check has ended
                type_(next(lines))
            type_("3")
        for _ in range(3):
            until("(1-5): ")
            type_("4")
        for _ in range(3):
            until("? ")
            type_("ничего")
        kit.stdin.close()
        rest = kit.stdout.read()
        self.assertEqual(kit.wait(20), 0, rest)
        return said + rest

    def solve(self, number, variant, language, file):
        if number == 4:
            text = file.read_text(encoding="utf-8")
            yield ""                                                 # as it was given: the first mistake is told
            right = {"YumiScript": [("let ", "var "), ("n\nprint", "n\n}\nprint"), ("+ totl", "+ str(total)"), ("+ reslt", "+ str(result)")], "Python": [("]\n", "]:\n"), ("+ totl", "+ str(total)"), ("+ reslt", "+ str(result)")]}
            for a, b in right[language]:
                text = text.replace(a, b)
            file.write_text(text, encoding="utf-8")
        elif number == 5:
            yield "сдаюсь"
            return
        else:
            file.write_text(GOOD[number, variant, language] + "\n", encoding="utf-8")
        yield ""

    def test_a_whole_run_with_both_languages(self):
        argv = [str(self.home / "kit")]
        trace = self.home / "trace.txt"
        if shutil.which("strace"):
            argv = ["strace", "-f", "-e", "trace=socket,connect,sendto", "-o", str(trace), *argv]
        said = self.person(self.home / "one", argv, self.solve, True)
        results = list((self.home / "one").glob("result-*.json"))
        self.assertEqual(len(results), 1)
        text = results[0].read_text(encoding="utf-8")
        result = json.loads(text)
        self.assertEqual(sorted(result["order"]), ["Python", "YumiScript"])
        self.assertEqual(len(result["tasks"]), 10)
        line = [x for x in said.splitlines() if x.startswith("YUMISCRIPT НОВИЧОК")]
        self.assertEqual(len(line), 1)
        self.assertRegex(line[0], r"^YUMISCRIPT НОВИЧОК №\d{6} \| \S+ \S+ \| опыт 2, Python 1 \| \w+ 4 из 5: (\d+ с \(\d, 3\); ){3}\d+ с \(2, 3\); нет \(0, 3\) \| \w+ 4 из 5: .* \| ответы 4 4 4$")
        for one in result["tasks"]:
            with self.subTest(task=one):
                self.assertEqual(one["solved"], one["task"] != 5)
                self.assertEqual(one["checks"], {4: 2, 5: 0}.get(one["task"], 1))
                self.assertEqual(len(one["errors"]), 1 if one["task"] == 4 else 0)
                self.assertGreaterEqual(one["seconds"], 0)
        for number in range(1, 6):      # nobody solves the same variant twice
            self.assertEqual(len({(one["variant"], one["language"]) for one in result["tasks"] if one["task"] == number}), 2)
            self.assertEqual({one["variant"] for one in result["tasks"] if one["task"] == number}, {"A", "B"})
        self.assertEqual(len(result["answers"]), 6)
        self.assertIn("task4.yus:", str([one["errors"] for one in result["tasks"]]))
        for private in (str(self.home), getpass.getuser() + "@", os.uname().nodename):
            self.assertNotIn(private, text)
        self.assertIn("Подсказка:", said)                                 # the tester saw the advice of YumiScript
        if trace.exists():
            self.assertNotRegex(trace.read_text(), r"AF_INET")

    def test_a_program_without_an_end_and_a_wrong_answer(self):
        def act(number, variant, language, file):
            if number == 1:
                file.write_text("print(1)\n")
                yield ""
                file.write_text("while true { time.sleep(1) }\n")
                yield ""
            yield "сдаюсь"
        said = self.person(self.home / "two", [str(self.home / "kit")], act, False)
        self.assertIn("А должно быть и это: ", said)
        self.assertIn("не закончилась за 30 секунд", said)
        result = json.loads(next((self.home / "two").glob("result-*.json")).read_text(encoding="utf-8"))
        self.assertEqual([one["solved"] for one in result["tasks"]], [False] * 5)
        self.assertEqual(result["order"], ["YumiScript"])

    def test_every_solution_of_the_script_is_right_in_both_variants(self):
        """both variants of every task can be solved, in both languages: the checks of tasks.yus against the solutions above"""
        probe = self.home / "probe"
        probe.mkdir()
        shutil.copy(KIT / "tasks.yus", probe)
        (probe / "list.yus").write_text('import "tasks.yus" as t\nprint(json.encode(t.all("ru")))\nprint(json.encode(t.all("en")))\n')
        done = subprocess.run([*native_cli.native(), "run", "list.yus"], cwd=probe, capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        ru, en = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([len(ru), len(en)], [5, 5])
        for number, pair in enumerate(ru, 1):
            for task in pair:
                for language, name in (("YumiScript", "a.yus"), ("Python", "a.py")):
                    if (number, task["variant"], language) in GOOD:
                        (probe / name).write_text(GOOD[number, task["variant"], language] + "\n", encoding="utf-8")
                        for check in task["checks"]:
                            with self.subTest(task=number, variant=task["variant"], language=language):
                                argv = [*native_cli.native(), "run", name] if language == "YumiScript" else [sys.executable, name]
                                out = subprocess.run(argv, cwd=probe, input=check["typed"], capture_output=True, text=True)
                                for part in check["shows"]:
                                    self.assertIn(part, out.stdout, out.stderr)

    def test_the_summary(self):
        folder = self.home / "sum"
        folder.mkdir()
        for n, seconds in enumerate((60, 100, 20), 1):
            tasks = [{"task": 1, "variant": "A", "language": lang, "solved": True, "seconds": seconds * k, "checks": n, "errors": [], "difficulty": 2} for lang, k in (("YumiScript", 1), ("Python", 2))]
            (folder / f"result-{n}.json").write_text(json.dumps({"tasks": tasks, "answers": {"Что понравилось?": f"ответ {n}"}}), encoding="utf-8")
        out = subprocess.run([str(self.home / "summary")], cwd=folder, capture_output=True, text=True)
        self.assertEqual(out.stderr, "")
        rows = [line.split() for line in out.stdout.splitlines() if line.startswith("1 ")]
        self.assertEqual(rows, [["1", "YumiScript", "3", "3", "60", "2", "2"], ["1", "Python", "3", "3", "120", "2", "2"]])
        self.assertIn("- ответ 3", out.stdout)
        self.assertIn("not which language is easier", out.stdout)

    def test_no_module_of_the_network(self):
        for file in KIT.glob("*.yus"):
            self.assertNotRegex(file.read_text(encoding="utf-8"), r"\b(http|net|network|api|web|telegram|ai|grpc)\.\w+\(", file.name)


if __name__ == "__main__":
    unittest.main()

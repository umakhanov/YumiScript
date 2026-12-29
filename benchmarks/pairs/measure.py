"""Counts the pairs and writes RESULTS.md.   PYTHON benchmarks/pairs/measure.py [--log FILE]      (FILE: the output of `python -m unittest -v test_pairs`)
PYTHON benchmarks/pairs/measure.py --stage TITLE REVISION     counts the YumiScript programs of a git revision by the rules of today and keeps the numbers in stages.json

The rules, the same for both languages:
  code lines     lines that are neither empty nor only a comment.  Texts of several lines (HTML) count with all their lines.
  lines of 88    the same, but a line longer than 88 characters counts as many lines as it fills: `ruff format` breaks Python lines at 88, `yumiscript fmt` has no limit.
  tokens         names, numbers, texts and signs, as the lexer sees them: also { } ( ) : and commas.  Not counted: comments, line ends, indentation.  A text is one token; what is
                 put into an f-text adds its own tokens, without its outer brackets or $; a format like :.2f is one token.
  without marks  tokens without { } of blocks (YumiScript) and without the colon at the end of a line that opens a block (Python).
  concepts       how many different constructions of the language a program uses, from CONCEPTS below.  A construction that only one language has counts where it is used.
  files          source files a user writes, and requirements.txt when there are packages from outside.
  dependencies   packages that must be installed besides the language itself (only the ones imported directly), and separately programs of the system.
  commands       from an empty folder with the program in it to the running program, with the tools that come with the language: `yumiscript run app.yus` is one;
                 `python app.py` is one; with packages three: python -m venv, pip install, python app.py.
Programs are formatted by `ruff format` and `yumiscript fmt` before counting.  Comments at the top and in the code are not counted on either side."""
import argparse
import ast
import io
import json
import re
import statistics
import subprocess
import tokenize
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGES = HERE / "stages.json"
TITLES = {
    "01_calculator": "Калькулятор", "02_todo": "Список дел", "03_bot": "Telegram-бот", "04_site": "Маленький сайт", "05_guess": "Игра «угадай число»", "06_folder": "Отчёт о папке",
    "07_json": "Отчёт из JSON", "08_csv": "Итоги из CSV", "09_dates": "Даты", "10_search": "Поиск по файлам", "11_cli": "Программа командной строки", "12_rest_api": "REST API",
    "13_login": "Сайт со входом", "14_sqlite": "Телефонная книга, SQLite", "15_ai_chat": "Чат с нейросетью, поток", "16_html": "Разбор HTML", "17_chart": "График в SVG", "18_window": "Окно со списком",
    "19_game": "2D-игра", "20_scheduler": "Задания по расписанию", "21_parallel": "Параллельные запросы", "22_retries": "Повторы запросов", "23_ws_chat": "Чат по WebSocket", "24_config": "Настройки",
    "25_shop": "Модель магазина, классы", "26_units": "Перевод единиц", "27_logs": "Разбор журнала", "28_backup": "Архив ZIP", "29_passwords": "Хранилище паролей", "30_pages": "Клиент REST со страницами",
    "31_tests": "Модуль и его тесты"}
BEGINNER = ("01_calculator", "02_todo", "03_bot", "04_site", "05_guess")
PACKAGES = {"aiogram": "aiogram", "apscheduler": "APScheduler", "bs4": "beautifulsoup4", "cryptography": "cryptography", "fastapi": "fastapi", "flask": "Flask", "httpx": "httpx", "matplotlib": "matplotlib",
            "nicegui": "nicegui", "openai": "openai", "pydantic": "pydantic", "pygame": "pygame-ce", "pytest": "pytest", "tenacity": "tenacity", "typer": "typer", "uvicorn": "uvicorn", "websockets": "websockets",
            "werkzeug": None}       # comes with Flask
# programs of the system that a YumiScript program needs at run time (std.sqlite works through sqlite3; https:// goes through openssl)
SYSTEM = {"14_sqlite": ["sqlite3"], "03_bot": ["openssl"], "15_ai_chat": ["openssl"], "21_parallel": ["openssl"], "22_retries": ["openssl"], "30_pages": ["openssl"]}
CONCEPTS = ["constant and variable apart", "assignment", "augmented assignment", "unpacking", "assignment in an expression", "function", "default parameter", "named argument", "function without a name",
            "decorator", "class", "inheritance", "type annotation", "if", "else if", "else", "conditional expression", "match", "pattern with parts", "for", "while", "break", "continue", "return", "yield",
            "comprehension", "try", "typed catch", "throw", "with", "async and await", "import", "from import", "null", "list", "map", "set", "tuple", "index", "slice", "member", "f-text", "format of a value",
            "text of several lines", "raw text", "and or not", "in", "special name"]
YUMISCRIPT = re.compile(r'''(?P<skip>[ \t\r\n]+|//[^\n]*|\#[^\n]*)|(?P<long>"""(?:\\.|[^\\])*?""")|(?P<text>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|(?P<name>[^\W\d]\w*)
|(?P<number>\d[\d_]*(?:\.\d+)?|0[xb]\w+)|(?P<sign>=>|->|==|!=|<=|>=|\*\*|[-+*/%]=|@\{|[-+*/%<>=(){}\[\],.:;!?|])''', re.X | re.S)
VALUE_AFTER = {"=", "+=", "(", ",", "[", "return", "=>", ":", "+", "==", "START"}      # an `if` behind one of these gives a value

def lines(text, comment):
    rows = [r for r in text.splitlines() if r.strip() and not r.strip().startswith(comment)]
    return len(rows), sum(max(1, -(-len(r) // 88)) for r in rows)


def f_text(text, at, out):
    """an f-text that begins at `at`: one token, and the tokens of what is put into it; returns the place behind it"""
    mark = '"""' if text.startswith('"""', at + 1) else text[at + 1]
    out.append(("long" if len(mark) == 3 else "text", "f-text"))
    at += 1 + len(mark)
    while not text.startswith(mark, at):
        if text[at] == "\\":
            at += 2
        elif text.startswith("${", at):
            out.append(("mark", "START"))
            at = scan(text, at + 2, out, True)
            out.append(("mark", "END"))
        elif m := re.compile(r"\$([^\W\d]\w*)").match(text, at):
            out.append(("name", m.group(1)))
            at = m.end()
        else:
            at += 1
    return at + len(mark)


def scan(text, at, out, inside=False):
    depth = 0
    while at < len(text):
        if inside and depth == 0 and text[at] == "}":
            return at + 1
        if inside and depth == 0 and text[at] == ":":
            end = text.index("}", at)
            out.append(("format", text[at:end]))
            return end + 1
        if re.compile(r"""f["']""").match(text, at) and not (at and re.match(r"\w", text[at - 1])):
            at = f_text(text, at, out)
            continue
        m = YUMISCRIPT.match(text, at)
        assert m, text[at:at + 40]
        at = m.end()
        if m.lastgroup != "skip":
            out.append((m.lastgroup, m.group(0)))
            depth += m.group(0) in ("(", "[", "{", "@{")
            depth -= m.group(0) in (")", "]", "}")
    return at


def yumiscript(text):
    out = []
    scan(text, 0, out)
    choices, loops = 0, 0       # `if` that gives a value and still has its `else` before it; `for` that still has its `in` before it
    count, blocks = sum(kind != "mark" for kind, _ in out), 0
    used = set()
    words = [t for _, t in out]
    depth = []
    for i, (kind, t) in enumerate(out):
        before, after = words[i - 1] if i else "", words[i + 1] if i + 1 < len(words) else ""
        old = out[i - 1][0] if i else ""
        if kind in ("text", "long"):
            if t == "f-text":
                used.add("f-text")
            if kind == "long":
                used.add("text of several lines")
        elif kind == "format":
            used.add("format of a value")
        elif t == "if" and before in VALUE_AFTER:
            used.add("conditional expression")
            choices += 1
        elif t == "else" and choices:
            choices -= after != "if"
        elif t == "if" and before == "else" and choices:
            pass
        elif t == "in" and not loops:
            used.add("in")
        elif kind == "name":
            loops += (t == "for") - (t == "in")
            if t in ("let", "var", "for") and words[i + 2:i + 3] == [","]:
                used.add("unpacking")
            used |= {"let": {"constant and variable apart"}, "var": {"constant and variable apart"}, "fn": {"function without a name"} if after == "(" else {"function"}, "class": {"class"}, "extends": {"inheritance"},
                     "if": {"else if"} if before == "else" else {"if"}, "else": set() if after == "if" else {"else"}, "match": {"match"}, "for": {"for"}, "while": {"while"}, "break": {"break"},
                     "continue": {"continue"}, "return": {"return"}, "try": {"try"}, "throw": {"throw"}, "import": {"import"}, "null": {"null"}, "and": {"and or not"}, "or": {"and or not"}, "not": {"and or not"},
                     "self": {"special name"}}.get(t, set())
        elif t == "@{":
            used.add("set")
        if t in "([{" or t == "@{":
            follows = old in ("name", "text", "long") and before not in ("return", "in", "and", "or", "not", "case", "if", "while", "else", "try", "finally") or before in (")", "]")
            if t == "[":
                used.add("index" if follows else "list")
            what = "index" if t == "[" and follows else "list" if t == "[" else "declare" if t == "(" and (words[i - 2] in ("fn", "class") or before == "fn") else "call" if t == "(" and follows else "group" if t == "(" else "brace"
            depth.append([what, i])
            if t == "{" and (before in ("=", "(", ",", "[", ":", "return", "=>", "+") or after in ("}",) and before in ("=", "(", ",", "return")):
                used.add("map")
                depth[-1][0] = "map"
        elif t in ")]}":
            blocks += 2 * (depth.pop()[0] == "brace")
        elif len(t) == 2 and t[1] == "=" and t[0] in "+-*/%":
            used.add("augmented assignment")
        elif t == ":" and depth and depth[-1][0] == "index":
            used.add("slice")
        elif t == "=" and depth and depth[-1][0] in ("declare", "call"):
            used.add("default parameter" if depth[-1][0] == "declare" else "named argument")
        elif t == "=":
            j = i - 1
            while j >= 0 and words[j] not in ("let", "var", "{", "}", ";") and "=" not in words[j] and j > i - 12:
                j -= 1
            if j < 0 or words[j] not in ("let", "var"):
                used.add("assignment")
        elif t == ":" and depth and depth[-1][0] == "declare" or t == "->":
            used.add("type annotation")
        elif t == "." and after not in ("",):
            used.add("member")
        elif t == "," and depth and depth[-1][0] == "group":
            used.add("tuple")
    return count, used, blocks


def python(text):
    count, inside, blocks, last = 0, [], 0, ""
    skipped = (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING)
    colon = False
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type in skipped:
            blocks += t.type == tokenize.NEWLINE and last == ":"
            continue
        last = t.string
        if t.type == tokenize.FSTRING_START:
            count += 1
            inside.append(0)
        elif t.type == tokenize.FSTRING_END:
            inside.pop()
        elif t.type == tokenize.FSTRING_MIDDLE:
            count += colon
            colon = False
        elif inside and t.string == "{":
            inside[-1] += 1
            count += inside[-1] > 1
        elif inside and t.string == "}":
            count += inside[-1] > 1
            inside[-1] -= 1
        elif inside and inside[-1] == 1 and t.string == ":":
            colon = True
        else:
            count += 1
    used = set()
    tree = ast.parse(text)
    targets = {id(t) for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.For, ast.comprehension)) for t in (n.targets if isinstance(n, ast.Assign) else [n.target])}
    chained = {id(n.orelse[0]) for n in ast.walk(tree) if isinstance(n, ast.If) and len(n.orelse) == 1 and isinstance(n.orelse[0], ast.If)}
    kinds = {ast.Assign: "assignment", ast.AugAssign: "augmented assignment", ast.NamedExpr: "assignment in an expression", ast.Lambda: "function without a name", ast.ClassDef: "class", ast.IfExp: "conditional expression",
             ast.Match: "match", ast.For: "for", ast.AsyncFor: "for", ast.While: "while", ast.Break: "break", ast.Continue: "continue", ast.Return: "return", ast.Yield: "yield", ast.YieldFrom: "yield", ast.ListComp: "comprehension",
             ast.DictComp: "comprehension", ast.SetComp: "comprehension", ast.GeneratorExp: "comprehension", ast.Try: "try", ast.Raise: "throw", ast.With: "with", ast.AsyncWith: "with", ast.Await: "async and await",
             ast.AsyncFunctionDef: "async and await", ast.Import: "import", ast.ImportFrom: "from import", ast.List: "list", ast.Dict: "map", ast.Set: "set", ast.Slice: "slice", ast.Attribute: "member",
             ast.JoinedStr: "f-text", ast.BoolOp: "and or not", ast.Not: "and or not", ast.Delete: "special name", ast.AnnAssign: "type annotation", ast.MatchSequence: "pattern with parts", ast.Starred: "unpacking"}
    for n in ast.walk(tree):
        used |= {name for kind, name in kinds.items() if isinstance(n, kind)}
        if isinstance(n, ast.Tuple):
            used.add("unpacking" if id(n) in targets else "tuple")
        if isinstance(n, ast.Subscript) and not isinstance(n.slice, ast.Slice):
            used.add("index")
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            used.add("function")
            a = n.args
            used |= {"default parameter"} if a.defaults or any(a.kw_defaults) else set()
            used |= {"type annotation"} if n.returns or any(x.annotation for x in a.args + a.kwonlyargs) else set()
            used |= {"unpacking"} if a.vararg or a.kwarg else set()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.decorator_list:
            used.add("decorator")
        if isinstance(n, ast.ClassDef) and n.bases:
            used.add("inheritance")
        if isinstance(n, ast.Call):
            for k in n.keywords:
                used.add("named argument" if k.arg else "unpacking")
        if isinstance(n, ast.If):
            used.add("else if" if id(n) in chained else "if")
            if n.orelse and id(n.orelse[0]) not in chained:
                used.add("else")
        if isinstance(n, ast.ExceptHandler) and n.type:
            used.add("typed catch")
        if isinstance(n, ast.Constant) and n.value is None:
            used.add("null")
        if isinstance(n, ast.Compare) and any(isinstance(o, (ast.In, ast.NotIn)) for o in n.ops):
            used.add("in")
        if isinstance(n, ast.FormattedValue) and n.format_spec:
            used.add("format of a value")
        if isinstance(n, ast.Name) and n.id == "self" or isinstance(n, ast.Name) and n.id.startswith("__"):
            used.add("special name")
    if '"""' in text:
        used.add("text of several lines")
    if re.search(r'\br"', text):
        used.add("raw text")
    return count, used, blocks


def packages(texts):
    found = set()
    for text in texts:
        for n in ast.walk(ast.parse(text)):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) else []
            found |= {PACKAGES[name.split(".")[0]] for name in names if name.split(".")[0] in PACKAGES}
    if "fastapi" in found and any("WebSocket" in t for t in texts):
        found.add("websockets")     # uvicorn needs it for WebSocket
    return sorted(found - {None})


def count_stage(title, revision):
    """the YumiScript programs of an older revision, counted by the rules of today"""
    rows = {}
    for pair in TITLES:
        names = subprocess.run(["git", "ls-tree", "--name-only", revision, "./%s/" % pair], cwd=HERE, capture_output=True, text=True, check=True).stdout.split()
        texts = [subprocess.run(["git", "show", "%s:./%s" % (revision, n)], cwd=HERE, capture_output=True, text=True, check=True).stdout for n in names if n.endswith(".yus")]
        counted = [yumiscript(t) for t in texts]
        rows[pair] = {"lines": sum(lines(t, "//")[0] for t in texts), "tokens": sum(c[0] for c in counted), "concepts": len(set().union(*[c[1] for c in counted]))}
    kept = json.loads(STAGES.read_text(encoding="utf-8")) if STAGES.exists() else []
    kept = [k for k in kept if k["title"] != title] + [{"title": title, "revision": revision, "rows": rows}]
    STAGES.write_text(json.dumps(kept, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def measure(pair):
    row = {}
    for language, suffix, comment, look in (("yumiscript", ".yus", "//", yumiscript), ("python", ".py", "#", python)):
        texts = [p.read_text(encoding="utf-8") for p in sorted((HERE / pair).glob("*" + suffix))]
        counted = [look(t) for t in texts]
        sizes = [lines(t, comment) for t in texts]
        used = set().union(*[c[1] for c in counted])
        assert used <= set(CONCEPTS), used - set(CONCEPTS)
        needs = packages(texts) if language == "python" else []
        row[language] = {"lines": sum(a for a, _ in sizes), "wide": sum(b for _, b in sizes), "tokens": sum(c[0] for c in counted), "bare": sum(c[0] - c[2] for c in counted), "concepts": len(used), "used": used, "files": len(texts) + bool(needs), "needs": needs,
                         "commands": 3 if needs else 1}
    return row


def share(a, b):
    return "%+d %%" % round(100 * (a - b) / b)


WORDS = {"unpack": "разбор на имена", "cut": "кусок `[a:b]`", "record": "класс", "a type": "тип параметра", "fn_defaults": "значение параметра по умолчанию", "null": "`null`", "member_assign": "запись в поле", "match": "`match`"}


def first_day(rows):
    """({pair: number of ideas}, {pair: the first thing in it that no idea of the first day covers})"""
    import sys
    sys.path[:0] = [str(HERE.parents[1] / "tests" / "beginner"), str(HERE.parents[1])]
    import concepts
    fits, later = {}, {}
    for pair in rows:
        try:
            fits[pair] = len([k for k in concepts.ideas_of("\n".join(f.read_text(encoding="utf-8") for f in sorted((HERE / pair).glob("*.yus")))) if k])
        except concepts.Later as e:
            what = str(e).split(": ", 1)[1].replace(" is not in the language of the first day", "").replace("the short form ", "")
            later[pair] = WORDS.get(what, "`%s`" % what)
    return fits, later


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log")
    parser.add_argument("--stage", nargs=2, metavar=("TITLE", "REVISION"))
    options = parser.parse_args()
    if options.stage:
        return count_stage(*options.stage)
    passed = None
    if options.log:         # a helper of the test may write to the log before "ok", which then stands on a line of its own
        parts = re.split(r"^test_(\w+) \(", Path(options.log).read_text(), flags=re.M)
        passed = {name for name, rest in zip(parts[1::2], parts[2::2]) if re.search(r"^(?:.*\.\.\. )?ok$", rest, re.M)}
    rows = {pair: measure(pair) for pair in TITLES}
    out = ["# YumiScript и Python: %d пара программ с одинаковым поведением" % len(rows), "",
           "Файл пишет `benchmarks/pairs/measure.py`; правила счёта стоят в его начале. Равенство поведения проверяет `benchmarks/pairs/test_pairs.py`: одни и те же шаги и ожидания для обеих программ.", "",
           "В каждой клетке «YumiScript / Python». Отрицательная разница: программа на YumiScript короче. Скорость и память здесь не измерялись.", ""]
    if passed is not None:
        out += ["Общий тест прошёл у **%d из %d** пар." % (len(passed & set(rows)), len(rows)), ""]
    out += ["## Все пары", "", "| Пара | Тест | Строки | Разница | Строки по 88 знаков | Лексемы | Разница | Понятия | Файлы | Пакеты | Команды |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for pair, title in TITLES.items():
        m, p = rows[pair]["yumiscript"], rows[pair]["python"]
        state = "не запускался" if passed is None else "да" if pair in passed else "НЕТ"
        out.append("| `%s` %s | %s | %d / %d | %s | %d / %d | %d / %d | %s | %d / %d | %d / %d | 0 / %d | %d / %d |" % (pair, title, state, m["lines"], p["lines"], share(m["lines"], p["lines"]), m["wide"], p["wide"], m["tokens"],
                   p["tokens"], share(m["tokens"], p["tokens"]), m["concepts"], p["concepts"], m["files"], p["files"], len(p["needs"]), m["commands"], p["commands"]))
    out += ["", "## Итог", "", "| Показатель | Среднее YumiScript | Среднее Python | Средняя разница | Медиана разницы | YumiScript меньше | Поровну | YumiScript больше |", "|---|---|---|---|---|---|---|---|"]

    def total(title, key, pairs=rows):
        a, b = [rows[r]["yumiscript"][key] for r in pairs], [rows[r]["python"][key] for r in pairs]
        d = [100 * (x - y) / y for x, y in zip(a, b)]
        out.append("| %s | %.1f | %.1f | %+.0f %% | %+.0f %% | %d | %d | %d |" % (title, statistics.mean(a), statistics.mean(b), statistics.mean(d), statistics.median(d), sum(x < y for x, y in zip(a, b)), sum(x == y for x, y in zip(a, b)),
                                                                                    sum(x > y for x, y in zip(a, b))))
    for title, key in (("Строки", "lines"), ("Строки по 88 знаков", "wide"), ("Лексемы", "tokens"), ("Лексемы без знаков блока", "bare"), ("Понятия языка", "concepts"), ("Файлы", "files"), ("Команды", "commands")):
        total(title, key)
    out += ["", "Разница считается для каждой пары, затем берётся среднее и медиана.", "", "## Пять задач новичка", "", "| Показатель | Среднее YumiScript | Среднее Python | Средняя разница | Медиана разницы | YumiScript меньше | Поровну | YumiScript больше |", "|---|---|---|---|---|---|---|---|"]
    for title, key in (("Строки", "lines"), ("Лексемы", "tokens"), ("Понятия языка", "concepts")):
        total(title, key, BEGINNER)
    small = {k: rows[k]["yumiscript"]["lines"] for k in ("03_bot", "12_rest_api")}

    def verdict(n, top):
        return "цель выполнена" if n <= top else "**цель не выполнена**"
    fits, later = first_day(rows)
    out += ["", "Хватает ли пятнадцати идей [первого дня](../../docs/FIRST_DAY_RU.md) (считает `tests/beginner/concepts.py`): %d из пяти задач новичка, %d из всех %d программ." % (sum(k in fits for k in BEGINNER), len(fits), len(rows)),
            "Остальным нужно ещё хотя бы одно: " + ", ".join("`%s` %s" % (k, w) for k, w in later.items()) + ".", "",
            "С этого этапа `04_site` написан так, как учат руководства: страница собирается из частей `std.ui`, а не из HTML-шаблона. Лексем стало больше (раньше 85), зато не нужны HTML и шаблоны, а текст посетителя не может стать разметкой."]
    stages = json.loads(STAGES.read_text(encoding="utf-8")) if STAGES.exists() else []
    if stages:
        now = [*[(k["title"], k["rows"]) for k in stages], ("сейчас", {r: rows[r]["yumiscript"] for r in rows})]
        out += ["", "## Как менялось", "", "Старые версии программ посчитаны заново сегодняшними правилами (`stages.json`), поэтому числа немного отличаются от прежних отчётов: раньше выражение внутри `${...}` не считалось.", "",
                "| Этап | Строки, среднее | Лексемы, среднее | Разница лексем с Python, медиана | По лексемам короче / поровну / длиннее | Понятия, среднее |", "|---|---|---|---|---|---|"]
        for title, r in now:
            pair = [(r[k]["tokens"], rows[k]["python"]["tokens"]) for k in rows]
            out.append("| %s | %.1f | %.0f | %+.0f %% | %d / %d / %d | %.1f |" % (title, statistics.mean(r[k]["lines"] for k in rows), statistics.mean(a for a, _ in pair), statistics.median(100 * (a - b) / b for a, b in pair),
                       sum(a < b for a, b in pair), sum(a == b for a, b in pair), sum(a > b for a, b in pair), statistics.mean(r[k]["concepts"] for k in rows)))
        out.append("| Python | %.1f | %.0f | | | %.1f |" % tuple(statistics.mean(rows[k]["python"][key] for k in rows) for key in ("lines", "tokens", "concepts")))
        out += ["", "Лексемы каждой пары:", "", "| Пара | " + " | ".join(t for t, _ in now) + " | Python |", "|---" * (len(now) + 2) + "|"]
        out += ["| `%s` | %s | %d |" % (k, " | ".join(str(r[k]["tokens"]) for _, r in now), rows[k]["python"]["tokens"]) for k in rows]
    out += ["", "## Цели владельца", "", "| Программа | Цель | YumiScript | Python | |", "|---|---|---|---|---|",
            "| Бот (`03_bot`) | 5–10 строк | %d | %d | %s |" % (small["03_bot"], rows["03_bot"]["python"]["lines"], verdict(small["03_bot"], 10)),
            "| REST API (`12_rest_api`: список с отбором, добавление с проверкой, чтение, удаление) | 5–15 строк | %d | %d | %s |" % (small["12_rest_api"], rows["12_rest_api"]["python"]["lines"], verdict(small["12_rest_api"], 15))]
    out += ["", "## Где YumiScript проигрывает по лексемам", ""]
    worse = sorted(((rows[r]["yumiscript"]["tokens"] / rows[r]["python"]["tokens"], r) for r in rows), reverse=True)
    out += ["- `%s` %s: %d против %d (%s)" % (r, TITLES[r], rows[r]["yumiscript"]["tokens"], rows[r]["python"]["tokens"], share(rows[r]["yumiscript"]["tokens"], rows[r]["python"]["tokens"])) for k, r in worse if k > 1]
    out += ["", "Причины по каждому случаю: `docs/stages/s_friction.md`.", "", "## Понятия, которые нужны только одной стороне", "", "Сколько из %d пар используют понятие:" % len(rows), "", "| Понятие | YumiScript | Python |", "|---|---|---|"]
    for c in CONCEPTS:
        a, b = (sum(c in rows[r][k]["used"] for r in rows) for k in ("yumiscript", "python"))
        if a or b:
            out.append("| %s | %d | %d |" % (c, a, b))
    out += ["", "## Пакеты и системные программы", "", "| Пара | Пакеты Python | Системные программы для YumiScript |", "|---|---|---|"]
    for pair in rows:
        if rows[pair]["python"]["needs"] or pair in SYSTEM:
            out.append("| `%s` | %s | %s |" % (pair, ", ".join(rows[pair]["python"]["needs"]) or "нет", ", ".join(SYSTEM.get(pair, [])) or "нет"))
    out += ["", "`openssl` нужен программе на YumiScript для адресов `https://`. `sqlite3` нужен для `std.sqlite`.", "",
            "## Как читать эти числа", "",
            "- `yumiscript fmt` не ограничивает длину строки, а `ruff format` переносит строки после 88 знаков. Поэтому одни строки сравнивать нечестно: рядом стоят строки, приведённые к 88 знакам, и лексемы. Главный показатель: лексемы.",
            "- `yumiscript run app.yus` запускался для всех программ, кроме `18_window` и `19_game` (нужен экран) и `14_sqlite` (нужен помощник `yhp-sqlite` рядом с командой).",
            "- Команды считаются средствами самого языка. С отдельной программой `uv` программа на Python с пакетами тоже запускается одной командой: `uv run --with ПАКЕТ app.py`.",
            "- Программы на Python написаны с библиотеками, которые обычно берут для этой задачи. Их размер и объём установки не измерялись.",
            "- Код писал один автор на обоих языках. Другой автор получил бы немного другие числа.",
            "- «Легче учить» этими числами не доказано: это покажет только проверка на людях."]
    (HERE / "RESULTS.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()

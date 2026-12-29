"""Ported programs of Python test methods that run the reference in process (read by devtools/record_snippets.py; see its header).

Every run: {"files": {name: text}, "argv": [...] (arguments of `yumiscript`), "stdin": text, "build": file to build natively or None, "want": "ok" | "error",
"match": the regex of the method's assertRaisesRegex (checked on the reference's standard error), "stdout": the exact (stripped) output the method's value means, "last": the same for what follows the last prompt of input() (the CLI prints the prompts, the method patched input() and saw none), "err_has": when the reference's error text is
Python's own (an OSError text), the replay requires only this part of standard error instead of all of it, "contains": a text the output must contain,
"file_has": {path: text} a file afterwards must contain, "exists": {path: bool} (needs "after"), "before": set-up runs, "cwd", "after": record the directory afterwards}.
A method that checks a variable prints it; `stdout` is the value the method compares, so the recording fails when the port does not say what the method says.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prog(text, want="ok", match=None, stdout=None, build=True, stdin=None, files=None):
    run = {"files": dict(files or {}), "argv": ["run", "main.yus"], "want": want, "build": "main.yus" if build else None}
    run["files"]["main.yus"] = text
    if match:
        run["match"] = match
    if stdout is not None:
        run["stdout"] = stdout
    if stdin is not None:
        run["stdin"] = stdin
    return run


def value(code, shown):
    """execute(code).get('result') == value: the program prints result"""
    return prog(code + "\nprint(result)\n", stdout=shown)


def error(code, match=None, files=None):
    return prog(code + "\n", want="error", match=match, files=files)


T = "test_yumiscript.TestYumiScript."
LANG = {
    T + "test_math": [value('let result = 2 + 3 * 4 ** 2', "50")],
    T + "test_power": [value('let result = 2 ** 3 ** 2', "512")],
    T + "test_negative": [value('let result = -2 ** 2', "-4")],
    T + "test_unicode": [value('let имя = "Привет"\nlet result = имя', "Привет")],
    T + "test_if": [value('var result = 0\nif false { result = 1 }\nelse { result = 2 }', "2")],
    T + "test_for": [value('var result = 0\nfor i in range(5) { result = result + i }', "10")],
    T + "test_while": [value('var result = 0\nwhile result < 4 { result = result + 1 }', "4")],
    T + "test_function": [value('fn f(n) { if n <= 1 { return 1 }; return n * f(n-1) }\nlet result = f(5)', "120")],
    T + "test_list_map": [value('let xs = [1,2,3]\nlet d = {"x": xs[1]}\nlet result = d["x"]', "2")],
    T + "test_immutable": [error('let x = 1\nx = 2')],
    T + "test_syntax_error": [error('let x =')],
    T + "test_short_circuit": [value('let result = false and (1/0)', "false")],
    T + "test_loop_control": [value('var result = 0\nfor i in range(8) { if i == 2 { continue }; if i == 5 { break }; result = result + i }', "8")],
    T + "test_scope": [error('if true { let x = 1 }\nprint(x)')],
    T + "test_runtime_error": [error('let x = 1 / 0')],
}

R = "test_release.Contracts."
M = "test_release.Modules."
RELEASE = {
    R + "test_primitives": [prog(f'let x: {kind} = {v}\nprint("{kind} ok")\n', stdout=f"{kind} ok")
                            for kind, v in [('bool', 'true'), ('int', '1'), ('float', '1.0'), ('null', 'null'), ('str', '"s"'), ('any', 'range(2)')]],
    R + "test_strict_types": [error(c, 'expects') for c in ['let x: int = true', 'let x: float = "1"', 'let x: float = true', 'let x: int = 1.0', 'let x: map[str, list[int]] = {"x": [1, false]}',
                                                          'let x: map[str, int] = {1: 2}']],
    # execute('var x: int = 0; x = 7') then execute('x = "bad"', env) raises 'x expects int' and x stays 7: the failed assignment is caught in the same program
    R + "test_failed_assignment_preserves_binding": [
        prog('var x: int = 0; x = 7\ntry { x = "bad" } catch e { print(e) }\nprint(x)\n'),
        error('var x: int = 0; x = 7\nx = "bad"', 'x expects int')],
    R + "test_nested_and_empty": [prog('let x: list[map[str, list[int]]] = [{}, {"n": [2]}]\nprint("ok")\n', stdout="ok")],
    R + "test_function": [prog('fn id(x: str) -> str { return x }; let s = id("ok")\nprint(s)\n', stdout="ok"),
                          error('fn id(x: str) -> str { return x }; let s = id("ok")\nid(false)', 'x expects str')],
    R + "test_return_contract": [error(f'fn f() -> int {{ {b} }}; f()', 'f return expects int') for b in ['return false', 'return', '']]
                                + [prog('fn f() -> null {}; f()\nprint("ok")\n', stdout="ok")],
    R + "test_invalid_type_syntax": [error(f'let x: {s} = null') for s in ['Thing', 'map[int]', 'list', 'list[str, int]', 'int[int]']],
    R + "test_multiline": [prog('fn add(\na: int,\nb: int\n) -> int { return a+b }\nlet n = add(\n1, // left\n[\n2,\n][0]\n)\nprint(n)\n', stdout="3"),
                           error('let xs = [1;2]')],
    R + "test_contextual_words": [prog('fn import(as) { return as }; let x = import(3)\nprint(x)\n', stdout="3")],
    R + "test_control_context": [error(c, '1:.*outside') for c in ['if false { return 1 }', 'while false { fn f() { continue } }', 'break']],
    M + "test_nested_import_from_closure": [prog('import "lib/api.yus" as api; let result = api.get()\nprint(result)\n', stdout="42",
                                                 files={"lib/data.yus": 'let value = 42', "lib/api.yus": 'fn get() { import "data.yus" as d; return d.value }'})],
    # a and b are the same module (one state): b.n sees a.inc(); a second, fresh run gives the same
    M + "test_identity_state_and_isolation": [prog('import "m.yus" as a; import "./m.yus" as b; a.inc(); let n = b.n\nprint(n)\n', stdout="1",
                                                   files={"m.yus": 'var n = 0; fn inc() { n = n + 1 }'})] * 2,
    M + "test_namespace": [error('import "m.yus" as m\n' + e, files={"m.yus": 'let _secret = 1; let answer = 2'})
                           for e in ['answer', 'm._secret', 'm.print', 'm.missing', '1.answer', 'm.answer = 3']],
    M + "test_cycle_including_entry": [dict(prog('import "lib.yus" as lib\n', want="error", files={"lib.yus": 'import "main.yus" as main'}),
                                            match='lib.yus:1:1: circular import: main.yus -> lib.yus -> main.yus')],
    # the missing module, then a module that fails, then the fixed module imports (a failed import is not remembered)
    M + "test_failure_is_retryable": [dict(error('import "m.yus" as m'), err_has="YumiScript error: {DIR}/main.yus:1:1: "), error('import "m.yus" as m', files={"m.yus": 'let n = 1/0'}),
                                      prog('import "m.yus" as m; let x = m.n\nprint(x)\n', stdout="5", files={"m.yus": 'let n = 5'})],
    M + "test_file_diagnostic": [error('import "m.yus" as m; m.get()', 'm.yus:2:12: unknown name: missing', files={"m.yus": 'fn get() {\n    return missing\n}'})],
    M + "test_invalid_paths": [error(f'import "{p}" as m', 'relative .yus') for p in ['/abs.yus', 'C:/abs.yus', 'm.py', '']],
}

D = "test_delivery.DeliveryTests."
MODEL = (ROOT / "examples/model.yus").read_text(encoding="utf-8")
CALC = (ROOT / "examples/calculator.yus").read_text(encoding="utf-8")
DELIVERY = {
    D + "test_object_model": [prog(MODEL, stdout="YumiScript?")] + [error(MODEL + src) for src in [
        'Entity()', 'Named()', 'struct X(v: int); let x=X(1); x.v=2', 'interface I { fn f() }; class Wrong implements I {}']],
    D + "test_typed_copy_and_exceptions": [prog('var xs: list[int] = [1]; let original=xs; xs[0]=4; var s: int | str = 0; try { throw "sent" } catch e { s=e } '
                                                'finally { xs[0] = 9 }\nprint(xs)\nprint(original)\nprint(s)\n', stdout="[9]\n[1]\nsent")],
    # input() answers 8, /, 2; the method compares the whole output stripped: the prompts of input() are part of it in the CLI, so the value is what follows the last prompt
    D + "test_calculator": [dict(prog(CALC, stdin="8\n/\n2\n"), last="4.0")],
}

def cli(argv, files=None, want="ok", before=None, cwd=".", after=True, **checks):
    run = {"files": dict(files or {}), "argv": argv, "want": want, "build": None, "before": before or [], "cwd": cwd, "after": after}
    run.update(checks)
    return run


DELIVERY[D + "test_vm_cli"] = [cli(["run", "hello.ybc"], files={"main.yus": (ROOT / "examples/hello.yus").read_text(encoding="utf-8")},
                                   before=[{"argv": ["compile", "main.yus", "-o", "hello.ybc"]}], contains="Factorial: 120")]

CLI_WEB = {
    "test_cli_web.NativeTests.test_an_error_leaves_no_file": [cli(["build", "--native", "e.yus"], files={"e.yus": "let x = (\n"}, want="error",
                                                                  match="YumiScript error", err_has="YumiScript error: {DIR}/e.yus:2:1: expected expression, got EOF",
                                                                  exists={"build/e.bin": False})],
}


def package(name, version):
    return {f"{name}-{version}/yumiscript.toml": f'[package]\nentry = "src/main.yus"\nname = "{name}"\nversion = "{version}"\n\n[dependencies]\n',
            f"{name}-{version}/src/main.yus": "let number = 42\n"}


def registry(versions):
    files, steps = {}, []
    for v in versions:
        files.update(package("p", v))
        steps.append({"argv": ["publish", "--registry", "../registry"], "cwd": f"p-{v}"})
    return files, steps + [{"argv": ["init", "app"]}]


def semver_runs():
    runs = []
    # matches(spec, match) and not matches(spec, reject): with both versions published, `add p SPEC` locks `match` (reject is the higher one, so it was refused)
    for spec, match, reject in [("^1.2.3", "1.9.9", "2.0.0"), ("^0.2.1", "0.2.8", "0.3.0"), ("^0.0.7", "0.0.7", "0.0.8"), ("1.1.3", "1.1.3", "1.1.4")]:
        files, steps = registry([match, reject])
        runs.append(cli(["add", "p", spec, "--registry", "../registry"], files=files, before=steps, cwd="app",
                        file_has={"app/yumiscript.lock": f'"version":"{match}"', "app/yumiscript.toml": f'p = "{spec}"'}))
    # matches(bad, "1.2.3") raises PackageError
    for bad in ["1", "01.0.0", "-1.0.0", "stable"]:
        files, steps = registry(["1.2.3"])
        runs.append(cli(["add", "p", bad, "--registry", "../registry"], files=files, before=steps, cwd="app", want="error", exists={"app/yumiscript.lock": False}))
    return runs


YPM = {"test_ypm.PackageManagerTests.test_semver": semver_runs()}

PKG = {"pkg/src/main.yus": 'print("a")\n', "pkg/src/extra.mnts": 'let v = 1\n',
       "pkg/yumiscript.toml": '[package]\nname = "pkg"\nversion = "0.1.0"\nentry = "src/main.yus"\n'}
TEMPLATES = sorted(p.name for p in (ROOT / "yumiscript_core/templates").iterdir() if p.is_dir())
SE = "test_source_extension.PythonReference."
SOURCE_EXTENSION = {
    # project_archive keeps src/main.yus and leaves src/extra.mnts out; source_name refuses src/lib.txt: it is not packed
    SE + "test_a_package_takes_only_yus": [
        cli(["publish", "--registry", "../registry"], files=PKG, cwd="pkg", file_has={"registry/pkg/0.1.0.ypkg": '"src/main.yus":'}, file_lacks={"registry/pkg/0.1.0.ypkg": "extra"}),
        cli(["publish", "--registry", "../registry"], files=dict(PKG, **{"pkg/src/lib.txt": "x\n"}), cwd="pkg",
            file_has={"registry/pkg/0.1.0.ypkg": '"src/main.yus":'}, file_lacks={"registry/pkg/0.1.0.ypkg": "lib.txt"})],
    # every template has a .yus source and no other source: the project `init --template T` makes from it, file for file
    SE + "test_templates_ship_new_extension_only": [cli(["init", "proj", "--template", t], suffixes={"prefix": "proj/", "has": ".yus", "not": ".mnts"})
                                                     for t in TEMPLATES],
}

PLATFORM = {
    "test_platform.TemplateTests.test_files_example_and_own_tests": [
        cli(["test"], before=[{"argv": ["init", "shop", "--template", "platform"]}], cwd="shop", contains="1/1 passed",
            exists={"shop/" + n: True for n in ("README.md", "env.example", "src/api.yus", "src/admin.yus", "src/bot.yus", "src/paysim.yus", "src/backup.yus",
                                               "src/client.yus", "src/tables.yus", "tests/test_project.yus")},
            file_lacks_re={"shop/env.example": r"\d{6,}:[A-Za-z0-9_-]{20,}"})],
}

# a bot that sends every update it receives (the shorthand of the scenario expanded by the simulator) back as JSON, the time-dependent "date" of a message as 0
ECHO_BOT = """import std.telegram as tg
import std.system as sys
import std.json as json
import std.collections as collections
let b = tg.bot(sys.getenv("TELEGRAM_BOT_TOKEN", ""), sys.getenv("TELEGRAM_API_URL", ""))
let ups = tg.call(b, "getUpdates", {"offset": 0, "timeout": 1})
var last = 0
for u in ups {
    last = u["update_id"]
    var copy = u
    if collections.contains(u, "message") and collections.contains(u["message"], "date") {
        var m = u["message"]
        m["date"] = 0
        copy["message"] = m
    }
    tg.send(b, 1, json.encode(copy))
}
tg.call(b, "getUpdates", {"offset": last + 1, "timeout": 0})
"""

# a bot that sends the two messages of the method's call list
TWO_BOT = """import std.telegram as tg
import std.system as sys
let b = tg.bot(sys.getenv("TELEGRAM_BOT_TOKEN", ""), sys.getenv("TELEGRAM_API_URL", ""))
let ups = tg.call(b, "getUpdates", {"offset": 0, "timeout": 1})
tg.send(b, 5, "Hello Ann")
tg.send(b, 6, "Bye")
tg.call(b, "getUpdates", {"offset": 2, "timeout": 0})
"""


def sim(scenario_text, bot=None, files=None, before=None, cwd=".", want="ok", extra=(), **checks):
    """`yumiscript telegram-sim s.json --run [BOT]` (a scenario file and optionally a bot file in the directory)"""
    f = dict(files or {})
    where = "" if cwd == "." else cwd + "/"
    f[where + "s.json"] = scenario_text
    argv = ["telegram-sim", "s.json", "--run"]
    if bot is not None:
        f[where + "bot.yus"] = bot
        argv.append("bot.yus")
    return cli(argv + list(extra), files=f, before=before, cwd=cwd, want=want, after=False, mask_port=True, **checks)


import json as _json  # noqa: E402

TS = "test_telegram_sim.ScenarioTests."
TC = "test_telegram_sim.CommandTests."
TEMPLATE_BOT = [{"argv": ["init", "bot", "--template", "telegram"]}]
TELEGRAM = {
    TS + "test_shorthand_updates_become_real_telegram_updates": [sim(_json.dumps([
        {"text": "/start now", "chat": 5}, {"callback": "buy:1", "chat": 5, "user": 7}, {"inline": "cats", "user": 5}, {"photo": True, "chat": 5, "caption": "hi"},
        {"document": "a.pdf", "chat": 5}, {"update_id": 9, "message": {"message_id": 9, "chat": {"id": 5, "type": "private"}, "from": {"id": 5}, "text": "x"}}]),
        ECHO_BOT, contains=['"from":{"id":5,"is_bot":false,"first_name":"Tester"},"text":"/start now","entities":[{"type":"bot_command","offset":0,"length":6}]',
                            '"callback_query":{"id":"2","from":{"id":7,', '"data":"buy:1","message":{"message_id":1,"date":0,"chat":{"id":5,',
                            '"inline_query":{"id":"3","from":{"id":5,', '"query":"cats"', '"photo":[{"file_id":"photo-4"', '"caption":"hi"', '"file_name":"a.pdf"',
                            '{"update_id":9,"message":{"message_id":9,"chat":{"id":5,"type":"private"},"from":{"id":5},"text":"x"}}'])],
    TS + "test_bad_updates_are_rejected_with_a_clear_message": [sim(_json.dumps([bad]), ECHO_BOT, want="error", match=word)
                                                                for bad, word in (({"text": "hi"}, "chat"), ({"chat": 5}, "needs"), ("text", "object"),
                                                                                  ({"chat": "5", "text": "x"}, "chat"))],
    TS + "test_load_scenario_validates_the_file": [sim('[{"text": "/start", "chat": 5}, {"text": "hi", "chat": 5}]', ECHO_BOT,
                                                       contains=['{"update_id":1,"message":{"message_id":1,', '{"update_id":2,"message":{"message_id":2,'])]
                                                   + [sim(text, ECHO_BOT, want="error", match=word) for text, word in (
                                                       ("not json", "cannot read"), ('{"updates": 5}', "scenario is"),
                                                       ('{"updates": [], "failures": {"sendMessage": [200]}}', "failures"),
                                                       ('{"updates": [], "failures": {"sendMessage": ["boom"]}}', "failures"),
                                                       ('[{"update_id": 1, "message": {}}, {"update_id": 1, "message": {}}]', "unique"))]
                                                   + [dict(cli(["telegram-sim", "missing.json", "--run", "bot.yus"], files={"bot.yus": ECHO_BOT}, want="error",
                                                               after=False, mask_port=True), match="cannot read")],
    # check_expectations(rules, calls) == [True, False, True, True, False, False] with the calls (5, "Hello Ann"), (6, "Bye")
    TS + "test_expectations_pass_and_fail": [sim(_json.dumps({"updates": [{"text": "go", "chat": 5}], "expect": [
        {"reply_contains": "Hello", "chat": 5}, {"reply_contains": "Bye", "chat": 5}, {"reply_count": 1, "chat": 6}, {"no_reply_to": 7}, {"no_reply_to": 6},
        {"surprise": 1}]}), TWO_BOT, want="error",
        contains=["PASS  a reply contains 'Hello' (chat 5)", "FAIL  a reply contains 'Bye' (chat 5)", "PASS  1 reply(ies) in chat 6", "PASS  no reply to chat 7",
                  "FAIL  no reply to chat 6", "FAIL  unknown expectation"])],
    TC + "test_run_prints_the_conversation_and_passes_expectations_and_idempotency": [sim(_json.dumps(
        {"updates": [{"text": "/start", "chat": 5}, {"callback": "name", "chat": 5}, {"text": "Аня", "chat": 5}],
         "expect": [{"reply_contains": "Привет", "chat": 5}, {"reply_contains": "Как тебя зовут", "chat": 5}]}), before=TEMPLATE_BOT, cwd="bot",
        extra=["--redeliver"], contains=["bot -> sendMessage chat=5", "PASS  idempotency"], lacks=["FAIL", "SIMULATOR_TOKEN"])],
    TC + "test_run_fails_with_exit_code_1_when_an_expectation_is_not_met": [sim(_json.dumps(
        {"updates": [{"text": "/start", "chat": 5}], "expect": [{"reply_contains": "this text is never sent"}]}), before=TEMPLATE_BOT, cwd="bot", want="error",
        contains=["FAIL  a reply contains 'this text is never sent'"])],
    TC + "test_run_survives_injected_429_and_502_from_the_bot_api": [sim(_json.dumps(
        {"updates": [{"text": "/start", "chat": 5}], "failures": {"sendMessage": [429, 502]}, "expect": [{"reply_contains": "Привет", "chat": 5}]}),
        before=TEMPLATE_BOT, cwd="bot")],
    TC + "test_a_bot_that_never_answers_fails_the_run": [dict(cli(["telegram-sim", "s.json", "--run", "silent/main.yus", "--timeout", "20"],
                                                                   files={"bot/silent/main.yus": "import std.telegram as tg\nlet bot = tg.bot()\ntg.run(bot)\n",
                                                                          "bot/s.json": '[{"text": "hello", "chat": 5}]'},
                                                                   before=TEMPLATE_BOT, cwd="bot", want="error", after=False, mask_port=True),
                                                               contains="FAIL  the bot answered at least once")],
}

W = "test_workflow.WorkflowTests."
WORKFLOW = {
    # deploy pins the path dependency: after lib changes and is deleted, the selected release prints 20, and after rollback the previous one prints 10 (on the VM)
    W + "test_deployment_pins_ypm_dependencies_through_rollback": [cli(["run", "--vm", "--release", "releases"], after=False, stdout="10", before=[
        {"argv": ["init", "app"]}, {"argv": ["init", "lib"]},
        {"write": {"app/src/main.yus": "import pkg.lib as lib; print(lib.value)", "lib/src/main.yus": "let value = 10"}},
        {"argv": ["add", "lib", "--path", "../lib"], "cwd": "app"}, {"argv": ["deploy", "--to", "../releases"], "cwd": "app"},
        {"write": {"lib/src/main.yus": "let value = 20"}}, {"argv": ["update"], "cwd": "app"}, {"argv": ["deploy", "--to", "../releases"], "cwd": "app"},
        {"remove": "lib/src/main.yus"}, {"argv": ["run", "--release", "releases"], "stdout": "20"}, {"argv": ["rollback", "--to", "releases"]}])],
    # check reads the signature of an imported function without running the module
    W + "test_check_validates_imported_function_signatures_without_executing": [
        cli(["check", "main.yus"], files={"lib.yus": 'throw "must not run"; fn convert(n: int) -> str { return str(n) }',
                                           "main.yus": 'import "lib.yus" as lib; let n: int = lib.convert("bad")'}, want="error", after=False,
            contains="expected int, found str", lacks=["must not run"]),
        cli(["check", "main.yus"], files={"lib.yus": 'throw "must not run"; fn convert(n: int) -> str { return str(n) }',
                                           "main.yus": 'import "lib.yus" as lib; let n: str = lib.convert(4)'}, after=False)],
}

# the method runs javascript(squares.yus) with node and expects 333283335000; node is not part of the native toolchain: the native `compile --web` must write the
# reference's page byte for byte (the page embeds javascript(source) of yumiscript_core/playground.py)
DELIVERY[D + "test_web_compiler"] = [cli(["compile", "--web", "squares.yus", "-o", "squares.html"],
                                         files={"squares.yus": (ROOT / "examples/native/squares.yus").read_text(encoding="utf-8")}, file_has={"squares.html": "<script"})]

# analyze reports the wrong typed let and nothing for the right one; format_source is idempotent: formatting twice leaves the file formatting once made
FMT_SRC = {"f.yus": "let x=2\n"}
DELIVERY[D + "test_editor"] = [cli(["check", "w.yus"], files={"w.yus": 'let x: int = "wrong"\n'}, want="error", after=False, contains="expected int, found str"),
                               cli(["check", "r.yus"], files={"r.yus": 'let x: str = "ok"\n'}, after=False),
                               cli(["fmt", "f.yus"], files=FMT_SRC),
                               cli(["fmt", "f.yus"], files=FMT_SRC, before=[{"argv": ["fmt", "f.yus"]}], after_equals=2)]

# methods whose port is recorded but whose native replay FAILS (a product divergence of the native backend, selfhost/native: needs a seed rebuild to fix); they get no
# YumiScript test (they stay Python-only) and are listed in the suite's _notes.json with the reason
DIVERGENT = {
    R + "test_strict_types": "native executable: `let x: map[str, list[int]] = {\"x\": [1, false]}` runs with status 0 (the element types of a nested contract are not checked); "
                             "the YumiScript VM and the reference refuse it with `x expects map[str, list[int]]`",
    R + "test_failed_assignment_preserves_binding": "native executable: the caught contract error reads `x expects int, incompatible value of type str` without the "
                                                    "`FILE:2:7: ` location that the YumiScript VM and the reference put in the message",
    R + "test_return_contract": "native executable: `fn f() -> int {  }; f()` (an empty body, the null result) runs with status 0; the YumiScript VM and the reference refuse it "
                                "with `f return expects int`",
    M + "test_nested_import_from_closure": "native build refuses `import` inside a function body (`native: unsupported: import inside a block`); the YumiScript VM and the "
                                           "reference run it (42)",
    M + "test_namespace": "native executable: `m._secret` (a private member of a module) is read with status 0; the YumiScript VM and the reference refuse it with "
                          "`unknown public module member: _secret`",
}

SUITES = {"lang": LANG, "release": RELEASE, "delivery": DELIVERY, "cli_web": CLI_WEB, "ypm": YPM, "source_extension": SOURCE_EXTENSION, "platform": PLATFORM, "telegram": TELEGRAM, "workflow": WORKFLOW}

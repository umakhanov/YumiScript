#!/usr/bin/env python3
"""Record the Python reference's answer for the PORTED programs of Python test methods that call the reference in process (devtools: needed only to TAKE a recording). G.3.

usage: record_snippets.py SUITE [SUITE ...]      (suites: devtools/snippet_cases.py SUITES; writes tests/manifests/snippets/SUITE/ and tests/g2_programs/test_snippets_SUITE.yus)

Some Python methods give a program text to the reference in process (`execute(code)`, `execute_file(path)`, `execute(code, env)`) and check a variable, an error, or the printed
output.  devtools/snippet_cases.py holds, per method, the same programs written as files whose observable answer (printed values, exit status, error text) carries every
assertion of the method (a variable checked by the method is printed; an assertRaises(Regex) is an error run whose diagnostic must match the regex).  Here every run is given
to the PYTHON CLI (`python3 yumiscript.py ARGS`, the oracle) in a fresh temporary directory, TWICE; the run is kept only when both passes agree AND the answer satisfies the
method's own assertion (`want`: ok / error, `match`: the regex of assertRaisesRegex on standard error, `stdout`: the exact text a method compares).  A failure of that check
stops the recording: the port would not say what the method says.

Replay (tests/g2_programs/snippets_lib.yus): the NATIVE `yumiscript` (built from this tree with its siblings) runs the same arguments in a directory with the same files and
must give the recorded exit status, standard output and standard error (the directory masked as {DIR} on both sides); when a run names `build`, the program is also built
with the native `yumiscript build` and run: a run that wants ok must build and give the recorded status and output; a run that wants an error must be refused by the build or
end with a non-zero status (and then print the recorded output before it).

Methods listed in snippet_cases.DIVERGENT (the native replay fails: a product divergence) are recorded but get no YumiScript test; SUITE/_notes.json names them with the reason.

Manifest: SUITE/<method id>.json = {"schema": 1, "method": id, "runs": [{"files": {name: text}, "argv": [...], "stdin": text | null, "build": name | null, "want": "ok" |
"error", "code": n, "stdout": text, "stderr": text, "err_has": text | null (then only this part of standard error is required), "cwd": the directory of the run below
the scratch directory, "mask_port": the port of 127.0.0.1:PORT is written {PORT} on both sides, "before": [{"argv", "cwd", "stdout"} | {"write": {path: text}} | {"remove": path}]
set-up runs of the same CLI made first (each recorded in "before_results" and compared too; "stdout" is the method's value it must print) and file changes between them, "after": null | {relative path:
"dir" | "link" | sha-256 of the file with the directory masked} of the whole directory after the run}, ...]}
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devtools"))
from snippet_cases import DIVERGENT, SUITES  # noqa: E402


def manifest_name(method):
    if len(method) <= 90:
        return method
    return method[:70] + "." + hashlib.sha256(method.encode("utf-8")).hexdigest()[:12]


def state(base, mask):
    """{relative path: "dir" | sha-256 of the file with the directory masked} of everything below the directory"""
    out = {}
    for p in sorted(base.rglob("*")):
        rel = str(p.relative_to(base))
        if p.is_symlink():
            out[rel] = "link"
        elif p.is_dir():
            out[rel] = "dir"
        else:
            data = p.read_bytes()
            try:
                data = mask(data.decode("utf-8")).encode("utf-8")
            except UnicodeDecodeError:
                pass
            out[rel] = hashlib.sha256(data).hexdigest()
    return out


def run_once(run):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        for name, text in run["files"].items():
            p = base / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        env = {"PATH": "/usr/bin:/bin", "PYTHONIOENCODING": "utf-8", "TMPDIR": os.environ.get("TMPDIR", "/tmp"), "LANG": "C.UTF-8"}
        mask = lambda s: s.replace(str(base), "{DIR}")
        if run.get("mask_port"):
            plain = mask
            mask = lambda s: re.sub(r"127\.0\.0\.1:[0-9]+", "127.0.0.1:{PORT}", plain(s))
        before = []
        for step in run.get("before", []):
            if "write" in step or "remove" in step:
                for rel, text in step.get("write", {}).items():
                    (base / rel).write_text(text, encoding="utf-8")
                if "remove" in step:
                    (base / step["remove"]).unlink()
                before.append({"code": 0, "stdout": "", "stderr": ""})
                continue
            (base / step.get("cwd", ".")).mkdir(parents=True, exist_ok=True)
            proc = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *step["argv"]], cwd=base / step.get("cwd", "."), text=True, input="",
                                  capture_output=True, env=env, timeout=120)
            if proc.returncode != 0:
                raise SystemExit(f"a set-up step failed in the reference: {step} {proc.stderr!r}")
            if "stdout" in step and proc.stdout.strip() != step["stdout"]:
                raise SystemExit(f"a set-up step did not print the method's value {step['stdout']!r}: {proc.stdout!r}")
            before.append({"code": proc.returncode, "stdout": mask(proc.stdout), "stderr": mask(proc.stderr)})
        proc = subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), *run["argv"]], cwd=base / run.get("cwd", "."), input=run.get("stdin") or "", text=True,
                              capture_output=True, env=env, timeout=120)
        after = state(base, mask) if run.get("after") else None
        wanted = [*run.get("file_has", {}), *run.get("file_lacks", {}), *run.get("file_lacks_re", {})]
        seen = {rel: (base / rel).read_text(encoding="utf-8") if (base / rel).is_file() else None for rel in wanted}
        return proc.returncode, mask(proc.stdout), mask(proc.stderr), json.dumps(before), json.dumps(after), json.dumps(seen, sort_keys=True)


def check(method, run, got):
    code, out, err = got[:3]
    want = run.get("want", "ok")
    if want == "ok" and code != 0:
        raise SystemExit(f"{method}: the reference failed a run the method expects to pass: {code} {err!r}")
    if want == "error":
        if code == 0:
            raise SystemExit(f"{method}: the reference passed a run the method expects to fail: {out!r}")
        if "Traceback" in err:
            raise SystemExit(f"{method}: a traceback, not a YumiScript error: {err!r}")
        if run.get("match") and not re.search(run["match"], err):
            raise SystemExit(f"{method}: the error does not match {run['match']!r}: {err!r}")
    if "last" in run and not out.strip().endswith(": " + run["last"]):
        raise SystemExit(f"{method}: the output after the last prompt is not the method's value {run['last']!r}: {out!r}")
    if "err_has" in run and run["err_has"] not in err:
        raise SystemExit(f"{method}: the error does not contain {run['err_has']!r}: {err!r}")
    for part in ([run["contains"]] if isinstance(run.get("contains"), str) else run.get("contains", [])):
        if part not in out:
            raise SystemExit(f"{method}: the output lacks {part!r}: {out!r}")
    for part in run.get("lacks", []):
        if part in out or part in err:
            raise SystemExit(f"{method}: the output holds {part!r}: {out!r} {err!r}")
    seen = json.loads(got[5])
    for rel, text in run.get("file_has", {}).items():
        if seen[rel] is None or text not in seen[rel]:
            raise SystemExit(f"{method}: {rel} lacks {text!r}: {seen[rel]!r}")
    for rel, text in run.get("file_lacks", {}).items():
        if seen[rel] is None or text in seen[rel]:
            raise SystemExit(f"{method}: {rel} is missing or holds {text!r}")
    for rel, pattern in run.get("file_lacks_re", {}).items():
        if seen[rel] is None or re.search(pattern, seen[rel]):
            raise SystemExit(f"{method}: {rel} is missing or matches {pattern!r}")
    if "suffixes" in run:
        rule, after = run["suffixes"], json.loads(got[4])
        names = [k for k, v in after.items() if k.startswith(rule["prefix"]) and v not in ("dir", "link")]
        if not any(n.endswith(rule["has"]) for n in names) or any(n.endswith(rule["not"]) for n in names):
            raise SystemExit(f"{method}: the files {names} break the suffix rule {rule}")
    for rel, present in run.get("exists", {}).items():
        if (rel in (json.loads(got[4]) or {})) != present:
            raise SystemExit(f"{method}: {rel} should {'' if present else 'not '}exist afterwards")
    if "stdout" in run and out.strip() != run["stdout"]:
        raise SystemExit(f"{method}: the output is not the method's value {run['stdout']!r}: {out!r}")


YUS_HEAD = """// GENERATED by devtools/record_snippets.py (do not edit): one YumiScript test per Python method.  The programs of the method (ported in devtools/snippet_cases.py) run with
// the NATIVE `yumiscript run` (YumiScript VM) and, where named, built with the native `yumiscript build`; answers are compared with the Python reference's recorded ones.
// Recording directory: {dir}
import "../../selfhost/build/mtest.yus" as mt
import "snippets_lib.yus" as lib
import std.system as system

"""


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    for suite in argv:
        cases = SUITES[suite]
        out_dir = ROOT / "tests/manifests/snippets" / suite
        out_dir.mkdir(parents=True, exist_ok=True)
        names, made = [], {}         # the old recording goes when the new one is whole: a recorder that stopped in the middle had left the folder empty
        notes = {}
        for method, runs in cases.items():
            rows = []
            for run in runs:
                first, second = run_once(run), run_once(run)
                if first != second:
                    raise SystemExit(f"{method}: the reference answered differently twice: {first!r} {second!r}")
                check(method, run, first)
                if "after_equals" in run and json.loads(first[4]) != rows[run["after_equals"]]["after"]:
                    raise SystemExit(f"{method}: the directory afterwards differs from run {run['after_equals']}")
                rows.append({"files": run["files"], "argv": run["argv"], "stdin": run.get("stdin"), "build": run.get("build"), "want": run.get("want", "ok"),
                             "code": first[0], "stdout": first[1], "stderr": first[2], "err_has": run.get("err_has"),
                             "before": run.get("before", []), "before_results": json.loads(first[3]), "cwd": run.get("cwd", "."), "after": json.loads(first[4]),
                             "mask_port": bool(run.get("mask_port"))})
            data = {"schema": 1, "method": method, "runs": rows}
            made[manifest_name(method) + ".json"] = (json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
            if method in DIVERGENT:
                notes[method] = [DIVERGENT[method]]
            else:
                names.append(method)
            print("recorded", method, len(rows), "(divergent: no YumiScript test)" if method in DIVERGENT else "")
        made["_notes.json"] = json.dumps({"not_replayable": notes}, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        for old in out_dir.glob("*.json"):
            old.unlink()
        for name, text in made.items():
            (out_dir / name).write_text(text, encoding="utf-8")
        rel = f"tests/manifests/snippets/{suite}"
        lines = [YUS_HEAD.replace("{dir}", rel)]
        cases_out = []
        for m in names:
            case = m.split(".")[-1]
            lines.append(f'fn {case}() {{ lib.replay("{rel}", "{m}") }}\n')
            cases_out.append(f'mt.test("{case}", {case})\n')
        text = "".join(lines) + "\n" + "".join(cases_out) + "system.exit(mt.run())\n"
        (ROOT / f"tests/g2_programs/test_snippets_{suite}.yus").write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

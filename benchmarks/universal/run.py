"""Pairs of programs with the same behaviour, one in YumiScript, one in Python with the libraries people use for the job: code size, time, memory.

    python3 benchmarks/universal/run.py --python VENV/bin/python --yumiscript-edit YUMI_EDIT [--runs 11] [--out results.json]

VENV has requests, openai, fastapi, uvicorn, grpcio, grpcio-tools, openapi-python-client.  Everything runs on the loopback interface against programs written in YumiScript (the server of
tests/apps, the imitator of examples/ai_imitators); no real service is called.  A pair whose two outputs differ is reported as DIFFERENT and gets no numbers.
Code size: lines that are neither empty nor comments, and the characters of those lines without indentation, because lines may be long or short.
Time: the whole run of the program, start of the process included (median).  Memory: the largest resident set of the process.  Generated files are not counted on either side."""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
KEY = "fake-key-0123456789"
BASE_ENV = {"PATH": "/usr/bin:/bin", "OPENAI_API_KEY": KEY, "SERVICE_TOKEN": "service-token-1", "PYTHONDONTWRITEBYTECODE": "1"}


def size(path):
    mark = "//" if path.suffix == ".yus" else "#"
    rows = [r.strip() for r in path.read_text(encoding="utf-8").splitlines()]
    rows = [r for r in rows if r and not r.startswith(mark)]
    return {"lines": len(rows), "characters": sum(map(len, rows))}


def run(command, env, cwd):
    """-> (output, seconds, MiB)"""
    begin = time.perf_counter()
    with open(cwd / "run.out", "w+b") as out, open(cwd / "run.err", "w+b") as err:
        p = subprocess.Popen(list(map(str, command)), stdout=out, stderr=err, env=env, cwd=cwd)
        _, status, usage = os.wait4(p.pid, 0)
        took = time.perf_counter() - begin
        p.returncode = os.waitstatus_to_exitcode(status)
        out.seek(0)
        err.seek(0)
        if p.returncode:
            raise SystemExit("%s failed: %s" % (command, err.read().decode()[-1500:]))
        return out.read().decode(), took, usage.ru_maxrss / 1024


class Server:
    def __init__(self, command, env, cwd, port=None):
        self.log = open(cwd / "server.log", "w+b")
        self.process = subprocess.Popen(list(map(str, command)), stdout=self.log, stderr=subprocess.STDOUT, env=env, cwd=cwd)
        self.address = "http://127.0.0.1:%d" % port if port else None
        end = time.time() + 30
        while time.time() < end:
            text = Path(self.log.name).read_text(errors="replace")
            if self.process.poll() is not None:
                raise SystemExit("%s ended: %s" % (command, text[-1500:]))
            if port:
                try:
                    urllib.request.urlopen(self.address, timeout=1)
                    return
                except urllib.error.HTTPError:
                    return
                except OSError:
                    pass
            else:
                found = re.search(r"http://127\.0\.0\.1:\d+", text)
                if found:
                    self.address = found.group(0)
                    return
            time.sleep(0.02)
        raise SystemExit("%s does not answer" % command)

    def peak(self):
        return int(re.search(r"VmHWM:\s+(\d+)", Path("/proc/%d/status" % self.process.pid).read_text()).group(1)) / 1024

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log.close()


def ask(address, token, question):
    body = json.dumps({"question": question}).encode()
    request = urllib.request.Request(address + "/ask", body, {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as problem:
        return problem.code, ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", required=True)
    parser.add_argument("--yumiscript-edit", required=True)
    parser.add_argument("--compiler", default=str(ROOT / "bootstrap" / "yumic-seed"))
    parser.add_argument("--runs", type=int, default=11)
    parser.add_argument("--out")
    options = parser.parse_args()
    python = Path(options.python).absolute()
    work = Path(tempfile.mkdtemp(prefix="universal_"))
    results = {}

    def build(source, name):
        done = subprocess.run([options.compiler, "build", str(source), "-o", str(work / name), "--profile=v3"], capture_output=True, text=True, cwd=ROOT)
        if done.returncode:
            raise SystemExit("build of %s failed: %s" % (source, done.stdout + done.stderr))
        return work / name

    def generate(*args):
        subprocess.run([options.yumiscript_edit, "api", "generate", *map(str, args)], check=True, capture_output=True, cwd=work)

    def pair(name, arguments, fresh=None):
        """fresh() -> arguments: for programs that change the server, a new server for every run"""
        row = {"yumiscript": size(HERE / (name + ".yus")), "python": size(HERE / (name + ".py"))}
        outputs = {}
        for language, command in (("yumiscript", [work / name]), ("python", [python, work / (name + ".py")])):
            seconds, memory = [], []
            for _ in range(options.runs):
                given, close = fresh() if fresh else (arguments, None)
                text, took, mib = run(command + given, BASE_ENV, work)
                if close:
                    close()
                seconds.append(took)
                memory.append(mib)
                outputs.setdefault(language, set()).add(text)
            row[language].update(seconds=round(statistics.median(seconds), 4), mib=round(max(memory), 1))
        if outputs["yumiscript"] != outputs["python"] or len(outputs["yumiscript"]) != 1:
            row = {"DIFFERENT": {k: sorted(v) for k, v in outputs.items()}}
        results[name] = row

    try:
        for source in list(HERE.glob("*.yus")) + list(HERE.glob("*.py")) + [HERE / "notes.proto"]:
            if source.name != "run.py":
                shutil.copy(source, work)
        generate("notes.proto", "-o", "notes.yus")
        subprocess.run([str(python), "-m", "grpc_tools.protoc", "-I.", "--python_out=.", "--grpc_python_out=.", "notes.proto"], check=True, cwd=work)
        api = Server([build(ROOT / "tests/apps/yus/api_server.yus", "api_server")], BASE_ENV, work)
        (work / "report.bin").write_bytes(bytes(range(256)) * 4096)
        # the server answers every third call of /flaky with 200: both programs need the same number of tries only if a run starts where the last one ended, and it does
        build(work / "rest.yus", "rest")
        pair("rest", [api.address, work / "report.bin", work / "copy.bin"])
        api.close()

        model = Server([build(ROOT / "examples/ai_imitators/openai.yus", "imitator")], dict(BASE_ENV, IMITATOR_KEY=KEY, IMITATOR_PORT="0"), work)
        build(work / "chat.yus", "chat")
        pair("chat", [model.address + "/v1", KEY])

        build(work / "service.yus", "service")
        row = {"yumiscript": size(HERE / "service.yus"), "python": size(HERE / "service.py")}
        answers = {}
        for number, (language, command) in enumerate((("yumiscript", [work / "service"]), ("python", [python, work / "service.py"]))):
            port = 18600 + os.getpid() % 1000 + number
            service = Server(command, dict(BASE_ENV, OPENAI_BASE_URL=model.address + "/v1", PORT=str(port)), work, port)
            seen = [ask(service.address, "service-token-1", "Hello there"), ask(service.address, "wrong", "Hello"), ask(service.address, "service-token-1", "")[0] // 100]
            seconds = []
            for _ in range(200):
                begin = time.perf_counter()
                ask(service.address, "service-token-1", "Hello there")
                seconds.append(time.perf_counter() - begin)
            with concurrent.futures.ThreadPoolExecutor(20) as pool:
                together = [x[0] for x in pool.map(lambda _: ask(service.address, "service-token-1", "Hello there"), range(100))]
            row[language].update(milliseconds=round(statistics.median(seconds) * 1000, 2), mib=round(service.peak(), 1), answered_of_100_when_20_ask_at_once=together.count(200))
            answers[language] = seen
            service.close()
        results["service"] = row if answers["yumiscript"] == answers["python"] else {"DIFFERENT": answers}
        model.close()

        for name in ("notes_server", "notes_client"):
            build(work / (name + ".yus"), name)
        # each client against the server of its own language, a new one for every run; the cross pairs are the business of tests/apps/test_grpc.py
        def notes():
            server = Server([work / "notes_server"], BASE_ENV, work)
            return [server.address], server.close
        pair("notes_client", None, notes)
        row = {"yumiscript": size(HERE / "notes_server.yus"), "python": size(HERE / "notes_server.py")}
        texts = {}
        for language, command in (("yumiscript", [work / "notes_server"]), ("python", [python, work / "notes_server.py"])):
            server = Server(command, BASE_ENV, work)
            texts[language] = run([work / "notes_client", server.address], BASE_ENV, work)[0]
            row[language].update(mib=round(server.peak(), 1))
            server.close()
        results["notes_server"] = row if texts["yumiscript"] == texts["python"] else {"DIFFERENT": texts}

        build(ROOT / "tests/apps/yus/openapi_server.yus", "toy_server")
        def toys():
            server = Server([work / "toy_server"], BASE_ENV, work)
            return [server.address], server.close
        arguments, close = toys()
        generate(arguments[0] + "/openapi.json", "-o", "toys.yus")
        subprocess.run([str(python.parent / "openapi-python-client"), "generate", "--url", arguments[0] + "/openapi.json", "--meta", "none", "--output-path", "toy_shop_client"], check=True,
                       cwd=work, capture_output=True)
        close()
        build(work / "toys_client.yus", "toys_client")
        pair("toys_client", None, toys)
    finally:
        shutil.rmtree(work, True)
    text = json.dumps(results, indent=1, ensure_ascii=False)
    print(text)
    if options.out:
        Path(options.out).write_text(text + "\n", encoding="utf-8")
    return int(any("DIFFERENT" in row for row in results.values()))


if __name__ == "__main__":
    sys.exit(main())

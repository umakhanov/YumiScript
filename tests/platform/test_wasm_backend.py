"""The WebAssembly target of the YumiScript native compiler (selfhost/native/targets/wasm/codegen_wasm.yus, driver main_wasm.yus, hosts in wasm/host/), profile v3.

A real program is compiled WITH the YumiScript runtime (tagged values, strings, lists, maps, collector, exceptions) into one wasm module and run by node's WebAssembly engine
(and by headless Chrome for the page example).  What is compared with what:
  * every program in CORPUS is built twice from the same source, natively (x86-64 seed compiler) and to wasm; the native binary runs natively, the module under
    node (host/run_node.js); standard output, standard error and exit status must be equal;
  * the host contract: arguments, standard input, the environment, exit status, stderr, uncaught errors, deep recursion in a worker with a large stack, the heap limit;
  * documented limits stay as documented: files / processes / sockets answer -ENOSYS (the program sees `[Errno 38] Function not implemented`);
  * the modules are valid (WebAssembly.validate; a truncated module is rejected: the check is not vacuous) and are read by llvm-objdump when present;
  * the browser page (index.html + yumiscript_host.js + page_demo.wasm) runs in headless Chrome and shows the output the native program prints.
The full-corpus run is platform/wasm_corpus.py (numbers in docs/PLATFORMS.md).  Needs bootstrap/yumic-seed (Linux x86-64), node 22 (YUMI_NODE or /opt/node22/bin/node
or PATH); Chrome only for the page test.  A skip is not a pass: YUMI_PLATFORM_STRICT=1 turns a missing tool into a failure."""
import atexit
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial

from _support import ROOT, applicable, build_native, compiler, host_is_linux_x86_64, llvm_tool, require
import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from call_sites import strip_checked  # noqa: E402

TARGET = ROOT / "selfhost" / "native" / "targets" / "wasm"
PROGRAMS = Path(__file__).resolve().parent / "programs"
RUN_NODE = TARGET / "host" / "run_node.js"
CORPUS = [
    "tests/platform/programs/a64_scalars.yus", "tests/platform/programs/a64_numeric.yus", "tests/platform/programs/a64_strings.yus",
    "tests/platform/programs/a64_collections.yus", "tests/platform/programs/a64_closures.yus", "tests/platform/programs/a64_exceptions.yus",
    "tests/platform/programs/a64_gc.yus", "selfhost/native/targets/wasm/browser/page_demo.yus", "examples/independent_runtime/bigint.yus",
    "benchmarks/cross050/float.yus", "examples/native/trap_recursion.yus", "examples/native/many_args.yus", "examples/native/prime_count.yus",
]
_work = []
_built = {}


def work():
    if not _work:
        d = Path(tempfile.mkdtemp(prefix="yumiscript-wasm-"))
        atexit.register(shutil.rmtree, str(d), True)
        _work.append(d)
    return _work[0]


def node():
    for candidate in (os.environ.get("YUMI_NODE"), "/opt/node22/bin/node", shutil.which("node")):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def wasm_compiler():
    if "c" not in _built:
        out = work() / "yumic-wasm"
        done = build_native(TARGET / "main_wasm.yus", out)
        if done.returncode != 0:
            raise AssertionError("building main_wasm.yus failed:\n" + done.stdout + done.stderr)
        _built["c"] = out
    return _built["c"]


def compile_wasm(source, name, *extra):
    out = work() / (name + ".wasm")
    done = subprocess.run([str(wasm_compiler()), "build", str(source), "-o", str(out), *extra], capture_output=True, text=True, timeout=600, cwd=ROOT)
    return done, out


def run_wasm(module, *args, stdin=b"", env=None, timeout=600):
    return subprocess.run([node(), str(RUN_NODE), str(module), *args], input=stdin, capture_output=True, timeout=timeout, cwd=work(),
                          env=dict(PATH="/nonexistent", **(env or {})))


def run_native(source, name, *args, stdin=b"", extra=()):
    exe = work() / (name + ".x86")
    done = build_native(source, exe, *extra)
    if done.returncode != 0:
        raise AssertionError("native build of %s failed: %s%s" % (source, done.stdout, done.stderr))
    return subprocess.run([str(exe), *args], input=stdin, capture_output=True, timeout=600, cwd=work(), env={"PATH": "/nonexistent"})


def prepared(test):
    applicable(test, host_is_linux_x86_64(), "the native compiler is a Linux x86-64 ELF")
    require(test, compiler() is not None, "bootstrap/yumic-seed not found")
    require(test, node() is not None, "node is needed (YUMI_NODE, /opt/node22/bin/node or PATH)")


def probe(name, text):
    path = work() / (name + ".yus")
    path.write_text(text)
    return path


FULL_STACK = b"YumiScript error: maximum nesting or recursion depth exceeded\n"


class Corpus(unittest.TestCase):
    def setUp(self):
        prepared(self)

    def test_programs_behave_like_the_native_build(self):
        for rel in CORPUS:
            with self.subTest(program=rel):
                name = Path(rel).stem
                native = run_native(ROOT / rel, name)
                done, module = compile_wasm(ROOT / rel, name)
                self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
                wasm = run_wasm(module)
                said = native.stderr
                if said.startswith(FULL_STACK):
                    # here the engine stops the recursion, not the program: nobody can walk its frames, so the lines about the calls (YEP-0024) are missing
                    self.assertRegex(said, rb"^[^\n]*\n(  \w+ called at [^\n]*\n)+$")
                    said = FULL_STACK
                self.assertEqual((wasm.returncode, wasm.stdout, wasm.stderr), (native.returncode, native.stdout, said), rel)


class HostContract(unittest.TestCase):
    def setUp(self):
        prepared(self)

    def test_arguments_standard_input_exit_status_and_the_environment(self):
        src = probe("host_io", 'import std.cli as cli\nimport std.system as system\nprint(cli.args())\nprint(input("name? "))\nprint(system.getenv("YUMI_PROBE"))\n'
                    'print(system.getenv("NOT_PASSED"))\nsystem.exit(3)\n')
        native = run_native(src, "host_io", "a", "b c", stdin=b"bob\n")
        done, module = compile_wasm(src, "host_io")
        self.assertEqual(done.returncode, 0, done.stderr)
        wasm = run_wasm(module, "a", "b c", stdin=b"bob\n")
        self.assertEqual(wasm.returncode, 3)
        self.assertEqual(wasm.stdout.decode().splitlines()[:2], ["[a, b c]", "name? bob"])
        self.assertEqual(wasm.stdout, native.stdout.replace(b"null\nnull\n", b"null\nnull\n"))
        passed = run_wasm(module, stdin=b"x\n", env={"YUMI_PROBE": "seen", "NOT_PASSED": "hidden"})
        self.assertEqual(passed.stdout.decode().splitlines()[2:4], ["seen", "null"])

    def test_standard_error_and_an_uncaught_error(self):
        src = probe("host_err", 'print("out")\nvar xs = [1, 2]\nprint(xs[5])\n')
        native = run_native(src, "host_err")
        done, module = compile_wasm(src, "host_err")
        wasm = run_wasm(module)
        self.assertEqual((wasm.returncode, wasm.stdout, wasm.stderr), (native.returncode, native.stdout, native.stderr))
        self.assertEqual(wasm.returncode, 1)
        self.assertEqual(wasm.stdout, b"out\n")
        self.assertTrue(wasm.stderr.startswith(b"YumiScript error: "), wasm.stderr)

    def test_deep_recursion_needs_the_worker_stack_and_is_refused_cleanly_without_it(self):
        src = probe("deep", "fn depth(n) {\n    if n == 0 { return 0 }\n    return 1 + depth(n - 1)\n}\nprint(depth(100000))\n")
        done, module = compile_wasm(src, "deep")
        self.assertEqual(done.returncode, 0, done.stderr)
        deep = run_wasm(module)
        self.assertEqual((deep.returncode, deep.stdout), (0, b"100000\n"))
        tiny = subprocess.run([node(), str(RUN_NODE), str(module)], capture_output=True, cwd=work(), env={"PATH": "/nonexistent", "YUMI_WASM_STACK_MB": "1"}, timeout=120)
        self.assertEqual(tiny.returncode, 1)
        self.assertEqual(tiny.stderr, b"YumiScript error: maximum nesting or recursion depth exceeded\n")

    def test_the_heap_limit_ends_a_runaway_program_like_the_native_one(self):
        src = probe("oom", 'var s = "x"\nwhile true {\n    s = s + s\n}\n')
        native = run_native(src, "oom", extra=("--heap-limit=67108864",))
        done, module = compile_wasm(src, "oom", "--heap-limit=67108864")
        self.assertEqual(done.returncode, 0, done.stderr)
        wasm = run_wasm(module)
        self.assertEqual((wasm.returncode, wasm.stderr), (native.returncode, native.stderr))
        # 0.6.1 (SEC-02): the catchable "out of memory" error, uncaught, carries its position like every runtime error (0.6.0: the bare text)
        self.assertRegex(wasm.stderr, rb"\AYumiScript error: \S+:\d+:\d+: out of memory\n\Z")

    def test_the_collector_runs_and_memory_is_reused(self):
        # 400 MB of short-lived strings in a loop with a 64 MB limit: only works when unreachable memory is reclaimed and mmap'ed regions are recycled
        src = probe("churn", 'var total = 0\nfor i in range(200000) {\n    let s = "item-" + str(i) + "-" + str(i * i)\n    let l = [i, s, [i, i]]\n    total = total + len(s) + len(l)\n}\nprint(total)\n'
                    'native_gc()\nlet st = native_mem_stats()\nprint(st["gc_cycles"] > 0, st["freed_bytes"] > 0)\n')
        native = run_native(src, "churn", extra=("--heap-limit=67108864",))
        done, module = compile_wasm(src, "churn", "--heap-limit=67108864")
        wasm = run_wasm(module)
        self.assertEqual((wasm.returncode, wasm.stdout, wasm.stderr), (native.returncode, native.stdout, native.stderr))
        self.assertEqual(wasm.stdout.decode().splitlines()[-1], "true true")

    def test_files_processes_and_sockets_answer_enosys(self):
        src = probe("nofiles", 'import std.files as files\nimport std.process as process\nimport std.net as net\ntry {\n    files.write_text("x.txt", "a")\n    print("wrote")\n} catch problem {\n    print(str(problem))\n}\n'
                    'try {\n    process.run(["true"])\n    print("ran")\n} catch problem {\n    print(str(problem))\n}\ntry {\n    net.listen("127.0.0.1", 0)\n    print("listening")\n} catch problem {\n    print(str(problem))\n}\n')
        done, module = compile_wasm(src, "nofiles")
        self.assertEqual(done.returncode, 0, done.stderr)
        wasm = run_wasm(module)
        self.assertEqual(wasm.returncode, 0, wasm.stderr)
        # each failure carries the call site (checked against the probe by tests/call_sites.py, then removed)
        lines = strip_checked(wasm.stdout.decode(), {"nofiles.yus": Path(src).read_text(encoding="utf-8")}).splitlines()
        self.assertEqual(len(lines), 3)
        # files and sockets name the error; process.run reports only its own class (the runtime's fork failure carries no number): all three fail, none pretends
        self.assertIn("[Errno 38] Function not implemented", lines[0])
        self.assertTrue(lines[1].startswith("std.process.run:"), lines[1])
        self.assertIn("[Errno 38] Function not implemented", lines[2])

    def test_float_to_integer_conversion_edge_cases(self):
        # x86-64 cvttsd2si answers INT64_MIN for everything out of range: the runtime turns that into an error; wasm's saturating truncation is fixed up to the same
        src = probe("f2i", 'let big = 1000000.0 * 1000000.0 * 1000000.0 * 1000000.0\nfor v in [1.5, -1.5, 2.99, -2.99, 0.0, 4611686018427387904.0, big, 0.0 - big] {\n    try {\n        print(int(v), round(v))\n    } catch problem {\n        print("error", str(problem))\n    }\n}\n'
                    'print(1.0 < 2.0, 2.0 < 1.0, 1.5 == 1.5, 7.5 % 2.0, 2.0 ** 0.5)\n')
        native = run_native(src, "f2i")
        done, module = compile_wasm(src, "f2i")
        self.assertEqual(done.returncode, 0, done.stderr)
        wasm = run_wasm(module)
        self.assertEqual((wasm.returncode, wasm.stdout, wasm.stderr), (native.returncode, native.stdout, native.stderr))


class Modules(unittest.TestCase):
    def setUp(self):
        prepared(self)

    def test_modules_validate_and_a_truncated_one_does_not(self):
        done, module = compile_wasm(PROGRAMS / "a64_collections.yus", "validate")
        self.assertEqual(done.returncode, 0, done.stderr)
        script = "const fs=require('fs');const b=fs.readFileSync(process.argv[1]);console.log(WebAssembly.validate(b))"
        ok = subprocess.run([node(), "-e", script, str(module)], capture_output=True, text=True)
        self.assertEqual(ok.stdout.strip(), "true")
        bad = work() / "truncated.wasm"
        bad.write_bytes(module.read_bytes()[:-100])
        broken = subprocess.run([node(), "-e", script, str(bad)], capture_output=True, text=True)
        self.assertEqual(broken.stdout.strip(), "false")

    def test_llvm_objdump_reads_the_module(self):
        objdump = llvm_tool("llvm-objdump")
        require(self, objdump, "llvm-objdump is needed")
        done, module = compile_wasm(PROGRAMS / "a64_scalars.yus", "objdump")
        out = subprocess.run([objdump, "-h", str(module)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        for section in ("TYPE", "IMPORT", "FUNCTION", "TABLE", "MEMORY", "TAG", "GLOBAL", "EXPORT", "CODE", "DATA"):
            self.assertIn(section, out.stdout)
        # the element section exists only when a function address is taken (closures): then it must be there and readable
        done, module = compile_wasm(PROGRAMS / "a64_closures.yus", "objdump_closures")
        self.assertEqual(done.returncode, 0, done.stderr)
        out = subprocess.run([objdump, "-h", str(module)], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("ELEM", out.stdout)

    def test_a_program_for_another_profile_and_unknown_options_are_refused(self):
        src = probe("v2prog", 'print("x")\n')
        done = subprocess.run([str(wasm_compiler()), "build", str(src), "-o", str(work() / "v2.wasm"), "--profile=v2"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 1)
        self.assertIn("implements profile v3 only", done.stdout)
        done = subprocess.run([str(wasm_compiler()), "build", str(src), "-o", str(work() / "x.wasm"), "--bogus"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 2)
        done = subprocess.run([str(wasm_compiler()), "build", str(work() / "missing.yus"), "-o", str(work() / "x.wasm")], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 3)

    def test_the_compiler_is_deterministic(self):
        src = PROGRAMS / "a64_strings.yus"
        a, ma = compile_wasm(src, "det1")
        b, mb = compile_wasm(src, "det2")
        self.assertEqual(ma.read_bytes(), mb.read_bytes())

    def test_a_wasm_compiler_built_by_the_wasm_compiler_is_not_claimed(self):
        # honesty check kept as a test: the compiler itself is NOT compiled to wasm here (it needs files); the doc says so
        text = (ROOT / "docs" / "PLATFORMS.md").read_text()
        self.assertIn("not self-hosted on wasm", text)


class BrowserPage(unittest.TestCase):
    def test_the_page_runs_in_headless_chrome(self):
        prepared(self)
        chrome = next((c for c in (os.environ.get("YUMI_CHROME"), shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")) if c), None)
        require(self, chrome, "a headless Chrome / Chromium is needed (YUMI_CHROME)")
        site = work() / "page"
        site.mkdir(exist_ok=True)
        done, module = compile_wasm(TARGET / "browser" / "page_demo.yus", "page_demo")
        self.assertEqual(done.returncode, 0, done.stderr)
        shutil.copy(module, site / "page_demo.wasm")
        shutil.copy(TARGET / "browser" / "index.html", site / "index.html")
        shutil.copy(TARGET / "host" / "yumiscript_host.js", site / "yumiscript_host.js")
        expected = run_native(TARGET / "browser" / "page_demo.yus", "page_demo_native").stdout.decode()

        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = ThreadingHTTPServer(("127.0.0.1", port), partial(Quiet, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        import html
        import re
        # the page fetches and instantiates the module asynchronously: on a loaded host headless Chrome can dump the DOM before the program ran (an empty
        # <pre id="out">, seen once in a full run, never alone).  An empty output is looked at again in a fresh profile, at most 3 times; any other text (a
        # wrong one included) is judged at once, and three empty dumps still fail below
        try:
            for attempt in range(3):
                profile = work() / ("chrome-profile%d" % attempt)
                dom = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--user-data-dir=" + str(profile),
                                      "--virtual-time-budget=30000", "--dump-dom", "http://127.0.0.1:%d/index.html" % port], capture_output=True, text=True, timeout=180)
                match = re.search(r'<pre id="out"[^>]*>(.*?)</pre>', dom.stdout, re.S)
                if dom.returncode != 0 or match is None or match.group(1) != "":
                    break
        finally:
            server.shutdown()
        self.assertEqual(dom.returncode, 0, dom.stderr[-500:])
        self.assertIsNotNone(match, dom.stdout[-800:])
        self.assertEqual(html.unescape(match.group(1)), expected)
        self.assertIn('data-exit="0"', dom.stdout)
        self.assertIn("finished with status 0", dom.stdout)


if __name__ == "__main__":
    unittest.main()

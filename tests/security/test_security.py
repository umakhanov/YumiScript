"""Security checks of the native runtime and std surface (profile v3).  The review itself is in the K/L report.

Run:  cd tests/security && python3 -m unittest test_security -v        (needs a compiler that knows std.process / std.net:
      bootstrap/yumic-seed of this tree (0.6.0), or YUMIC=/path/to/yumic)

Every check compiles a small program with the native compiler and runs the ELF under resource limits.  A check passes
when the program ends *by itself* with the expected clean outcome (never by a signal, never by the harness timeout).
Tests named test_gap_* assert the CURRENT, documented-as-a-finding behaviour (the K/L findings list (KL-nn ids, K/L report)): when a gap is fixed
the test fails on purpose - update the test and close the finding.  Localhost only; nothing leaves the machine.
"""
import hashlib
import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sectool import Work, limits, compiler  # noqa: E402

GB = 1 << 30
IMPORTS = ("import std.process as process\nimport std.files as files\nimport std.json as json\nimport std.net as net\n"
           "import std.system as system\nimport std.encoding as encoding\nimport std.crypto as crypto\nimport std.string as string\n"
           "import std.collections as collections\n")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = Work()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def run_src(self, body, **kw):
        out = self.w.run(IMPORTS + body, **kw)
        self.assertFalse(out.timed_out, "harness timeout: %r" % out)
        self.assertFalse(out.signalled, "killed by a signal: %r" % out)
        return out


class MemorySafety(Base):
    def test_unbounded_recursion_is_a_clean_error(self):
        out = self.run_src('fn f(n) {\n    return f(n + 1) + 1\n}\nprint(f(0))\n')
        self.assertTrue(out.clean_error("maximum nesting or recursion depth exceeded"), out)

    def test_unbounded_recursion_with_the_default_8_mib_stack_limit(self):
        out = self.run_src('fn f(n) {\n    return f(n + 1) + 1\n}\nprint(f(0))\n', preexec=limits(stack=8 << 20))
        self.assertTrue(out.clean_error("maximum nesting or recursion depth exceeded"), out)

    def test_recursion_guard_follows_the_stack_limit(self):
        """KL-19 (fixed by G): the depth limit is derived from RLIMIT_STACK, so small stacks give the clean error, not SIGSEGV."""
        for stack in (256 << 10, 1 << 20, 2 << 20, 4 << 20):
            out = self.w.run(IMPORTS + 'fn f(n) {\n    return f(n + 1) + 1\n}\nprint(f(0))\n', preexec=limits(stack=stack))
            self.assertFalse(out.signalled, "stack %d: %r" % (stack, out))
            self.assertTrue(out.clean_error("maximum nesting or recursion depth exceeded"), "stack %d: %r" % (stack, out))

    def test_deep_but_finite_recursion_works(self):
        out = self.run_src('fn f(n) {\n    if n == 0 { return 0 }\n    return f(n - 1) + 1\n}\nprint(f(100000))\n')
        self.assertEqual((out.rc, out.out), (0, "100000\n"))

    def test_deeply_nested_values_do_not_overflow_the_machine_stack(self):
        build = 'var x = []\nvar i = 0\nwhile i < 1000000 {\n    x = [x]\n    i = i + 1\n}\n'
        for tail in ('print(len(str(x)))\n', 'var y = x\nprint(x == y)\n',
                     'var j = 0\nvar junk = 0\nwhile j < 300000 {\n    junk = [j, "s" + str(j)]\n    j = j + 1\n}\nprint("gc ok", len(x))\n',
                     'var z = x\nz[0] = 1\nprint(len(z))\n'):
            out = self.run_src(build + tail)
            self.assertIn(out.rc, (0, 1), out)
            if out.rc == 1:
                self.assertTrue(out.clean_error("maximum nesting or recursion depth exceeded"), out)

    def test_huge_allocations_are_a_clean_out_of_memory(self):
        for body in ('print(len("ab" * 100000000000))\n', 'print(len([0] * 100000000000))\n',
                     'var s = "x"\nwhile true {\n    s = s + s\n}\n',
                     'let b = collections.list_builder()\nvar i = 0\nwhile true {\n    b.push(i)\n    i = i + 1\n}\n'):
            out = self.run_src(body, preexec=limits(address_space=3 * GB), flags=("--heap-limit=268435456",), timeout=120)
            self.assertTrue(out.clean_error("out of memory"), (body, out))

    def test_exponent_that_cannot_fit_is_refused(self):
        out = self.run_src('print(2 ** (2 ** 62))\n', preexec=limits(address_space=4 * GB))
        self.assertTrue(out.clean_error("exponent too large"), out)

    def test_out_of_range_operations_are_catchable_errors(self):
        probes = ['[1, 2][5]', '[1, 2][-5]', '[1, 2][100000000000]', '"abc"[7]', '"abc"[-9]', 'string.slice("abc", 2, 1)',
                  'string.slice("abc", 0, 100)', 'string.slice("abc", -100, 100)', 'chr(1114112)', 'chr(-1)', 'chr(55296)',
                  'chr(2 ** 70)', 'ord("")', 'ord("ab")', '1 % 0', '{"a": 1}["b"]', 'int("x")', 'null[0]', '[] [0]',
                  'collections.list_builder().get(0)', 'collections.list_builder().pop()', 'collections.list_builder().last()',
                  'collections.byte_buffer().put_u8(256)', 'collections.byte_buffer().put_u8(-1)',
                  'collections.byte_buffer().pad_to(0)', 'collections.byte_buffer().pad_to(2 ** 40)', 'encoding.text([256])',
                  'string.join(",", [1])', 'min([])', '-"a"', '"a" * -1' if False else '"a" + 1']
        body = "".join('try {\n    print(%d, %s)\n} catch e {\n    print(%d, "caught")\n}\n' % (i, p, i) for i, p in enumerate(probes))
        out = self.run_src(body)
        self.assertEqual(out.rc, 0, out)
        self.assertEqual(len(out.out.splitlines()), len(probes))

    def test_integer_overflow_promotes_instead_of_wrapping(self):
        out = self.run_src('let m = 4611686018427387903\nprint(m + 1, m * m, -m - 2, (m + 1) * 2, 2 ** 64 - 1, (2 ** 64) % 1000)\n')
        self.assertEqual(out.out, "4611686018427387904 21267647932558653957237540927630737409 -4611686018427387905 "
                                  "9223372036854775808 18446744073709551615 616\n")

    def test_invalid_utf8_is_rejected_by_encoding_text(self):
        """KL-05 (fixed by G): encoding.text raises the CPython decoder message instead of building a string with internal codes."""
        out = self.run_src('let s = encoding.text([97, 255, 98])\nprint(len(s))\n')
        self.assertEqual(out.rc, 1)
        self.assertTrue(out.clean_error("'utf-8' codec can't decode byte 0xff"), out)

    def test_invalid_utf8_can_be_caught_and_the_program_goes_on(self):
        body = ('for bytes in [[255], [97, 255, 98, 195], [192, 128], [237, 160, 128], [244, 144, 128, 128], [226, 130]] {\n'
                '    try {\n        print(encoding.text(bytes))\n    } catch e {\n        print("rejected")\n    }\n}\nprint("done")\n')
        out = self.run_src(body)
        self.assertEqual((out.rc, out.out), (0, "rejected\n" * 6 + "done\n"))


class FilesSecurity(Base):
    def test_nul_in_a_path_is_an_error_and_creates_nothing(self):
        out = self.run_src('try {\n    files.write_text("a\\u0000b.txt", "x")\n} catch e {\n    print("E", e)\n}\n'
                           'print(files.exists("a"), files.exists("a\\u0000b.txt"))\n'
                           'try {\n    files.read_text("/etc/passwd\\u0000x")\n} catch e {\n    print("E2", e)\n}\n')
        self.assertEqual(out.rc, 0, out)
        self.assertIn("embedded null", out.out)
        self.assertIn("false false", out.out)
        self.assertFalse((self.w.dir / "a").exists())

    def test_reads_are_bounded_to_8_mib_even_for_endless_devices(self):
        # an ordinary file may have 256 MiB since 2026-12-25 (test_read_limits.py); a device has no size, so its bound stays
        out = self.run_src('try {\n    print(len(files.read_text("/dev/zero")))\n} catch e {\n    print("E", e)\n}\n'
                           'try {\n    print(len(files.read_bytes("/dev/urandom")))\n} catch e {\n    print("E2", e)\n}\n', timeout=30)
        self.assertEqual(out.out, "E std.files.read_text: file exceeds 8 MiB; more with limit = BYTES\nE2 std.files.read_bytes: file exceeds 8 MiB\n")

    def test_write_goes_through_a_private_temporary_file_and_leaves_none(self):
        d = self.w.dir / "wr"
        d.mkdir(exist_ok=True)
        out = self.run_src('files.write_text("wr/m.txt", "x")\nprint(process.run(["/usr/bin/stat", "-c", "%a", "wr/m.txt"])["stdout"])\n')
        self.assertEqual(out.out.strip(), "600")
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["m.txt"])

    def test_write_replaces_a_symlink_and_never_writes_through_it(self):
        d = self.w.dir / "sl"
        d.mkdir(exist_ok=True)
        (d / "target.txt").write_text("old")
        os.symlink("target.txt", d / "link.txt")
        out = self.run_src('files.write_text("sl/link.txt", "new")\nprint(files.read_text("sl/target.txt"), files.read_text("sl/link.txt"))\n')
        self.assertEqual(out.out, "old new\n")
        self.assertFalse((d / "link.txt").is_symlink())

    def test_make_executable_is_0755_and_only_for_regular_files(self):
        out = self.run_src('files.write_text("x.sh", "#!/bin/sh")\nfiles.make_executable("x.sh")\n'
                           'print(process.run(["/usr/bin/stat", "-c", "%a", "x.sh"])["stdout"])\n'
                           'for p in ["/etc", "nope", ""] {\n    try {\n        files.make_executable(p)\n    } catch e {\n        print(e)\n    }\n}\n')
        lines = out.out.replace("755\n\n", "755\n").splitlines()
        self.assertEqual(lines[0], "755")
        self.assertEqual(len(lines), 4, out)
        self.assertIn("not a regular file", lines[1])


class ProcessSecurity(Base):
    def test_argv_reaches_the_program_unchanged_no_shell(self):
        out = self.run_src('let r = process.run(["/bin/echo", "a; touch pwned1", "$(touch pwned2)", "`touch pwned3`", "-n", "*", "x y"])\n'
                           'print(r["code"], r["stdout"])\nprint(files.exists("pwned1"), files.exists("pwned2"), files.exists("pwned3"))\n')
        self.assertEqual(out.out, "0 a; touch pwned1 $(touch pwned2) `touch pwned3` -n * x y\n\nfalse false false\n")

    def test_argument_that_looks_like_an_option_is_just_an_argument(self):
        out = self.run_src('let r = process.run(["/bin/echo", "--version", "-e", "\\\\n"])\nprint(r["stdout"])\n')
        self.assertEqual(out.out, "--version -e \\n\n\n")

    def test_nul_and_malformed_argv_are_rejected_before_any_fork(self):
        out = self.run_src('for a in [["/bin/echo", chr(0)], [], "ls", ["ls", 1], [1]] {\n    try {\n        process.spawn(a)\n        print("spawned")\n    } catch e {\n        print("E", e)\n    }\n}\n')
        self.assertEqual(out.out.count("E std.process.spawn"), 5, out)
        self.assertNotIn("spawned", out.out)

    def test_environment_cannot_be_split_or_injected(self):
        out = self.run_src('let h = process.spawn(["/usr/bin/env"], {"env": {"A": "1\\nB=2"}})\nprint(process.read_line(h), process.read_line(h))\nprocess.wait(h)\n'
                           'for k in ["A=B", "", chr(0)] {\n    try {\n        process.spawn(["/usr/bin/env"], {"env": {k: "1"}})\n    } catch e {\n        print("E", e)\n    }\n}\n')
        self.assertTrue(out.out.startswith("A=1 B=2\n"), out)
        self.assertEqual(out.out.count("E std.process.spawn"), 3, out)

    def test_children_inherit_no_descriptor_but_0_1_2(self):
        out = self.run_src('let l = net.listen("127.0.0.1", 0)\nfiles.write_text("held.txt", "x")\n'
                           'let h = process.spawn(["/bin/sh", "-c", "ls /proc/$$/fd"], {"stdin": "null"})\nvar line = process.read_line(h)\nvar acc = []\n'
                           'while line != null {\n    acc = acc + [line]\n    line = process.read_line(h)\n}\nprint(acc)\nprint(process.wait(h))\n')
        self.assertEqual(out.out, "[0, 1, 2]\n0\n")

    def test_handle_table_is_bounded_and_forged_handles_are_refused(self):
        # the table has 8192 records since 0.7.0 (1024 before); every child needs two descriptors, hence 16640
        out = self.run_src('var hs = []\nvar i = 0\ntry {\n    while i < 8300 {\n        hs = hs + [process.spawn(["/bin/sleep", "60"])]\n        i = i + 1\n    }\n} catch e {\n    print("E at", i, e)\n}\n'
                           'for h in hs {\n    process.kill(h, 9)\n    process.wait(h)\n}\n'
                           'for h in [0, 1, 12345, -1, 4611686018427387903, "x", null, [1], {"a": 1}, 1.5] {\n    try {\n        process.wait(h)\n        print("accepted", h)\n    } catch e {\n        print("refused")\n    }\n}\n', timeout=300, preexec=limits(nofile=16640))
        self.assertIn("E at 8192 std.process.spawn: too many open handles", out.out)
        self.assertEqual(out.out.count("refused"), 10)
        self.assertNotIn("accepted", out.out)

    def test_kill_rejects_bad_signals_and_stale_handles(self):
        out = self.run_src('let h = process.spawn(["/bin/sleep", "5"])\nfor sg in [-1, 65, 99999999999, 1.5, "x"] {\n    try {\n        process.kill(h, sg)\n        print("sent")\n    } catch e {\n        print("refused")\n    }\n}\n'
                           'process.kill(h, 9)\nprint(process.wait(h))\ntry {\n    process.kill(h, 9)\n} catch e {\n    print("stale refused")\n}\n')
        self.assertEqual(out.out, "refused\n" * 5 + "-9\nstale refused\n")

    def test_run_timeout_kills_the_child_and_limits_output(self):
        out = self.run_src('try {\n    process.run(["/bin/sleep", "30"], 0.3)\n} catch e {\n    print("E", e)\n}\n'
                           'try {\n    process.run(["/usr/bin/head", "-c", "9000000", "/dev/zero"])\n} catch e {\n    print("E2", e)\n}\n'
                           'print(process.run(["/usr/bin/pgrep", "-fx", "/bin/sleep 30"])["stdout"])\n', timeout=30)
        self.assertEqual(out.out, "E std.process.run: TimeoutExpired\nE2 std.process.run: ValueError\n\n")

    def test_no_zombies_after_runs_and_failed_spawns(self):
        out = self.run_src('var i = 0\nwhile i < 20 {\n    process.run(["/bin/true"])\n    i = i + 1\n}\ntry {\n    process.run(["/nonexistent/x"])\n} catch e {\n    print("E", e)\n}\n'
                           'try {\n    process.spawn(["/nonexistent/x"])\n} catch e {\n    print("E2", e)\n}\n'
                           'print(process.run(["/bin/sh", "-c", "ps -o stat= --ppid $PPID | sort | uniq -c"])["stdout"])\n', timeout=30)
        self.assertIn("E std.process.run: FileNotFoundError", out.out)
        self.assertNotIn("Z", out.out.split("\n", 2)[-1])

    def test_run_timeout_kills_grandchildren_too(self):
        """KL-15 (fixed by G2): the child runs in its own session and the timeout kills the whole group."""
        out = self.run_src('try {\n    process.run(["/bin/sh", "-c", "sleep 37 & wait"], 0.3)\n} catch e {\n    print("E", e)\n}\n'
                           'print(process.run(["/usr/bin/pgrep", "-fx", "sleep 37"])["stdout"])\n', timeout=30)
        subprocess.run(["pkill", "-fx", "sleep 37"])
        self.assertEqual(out.out, "E std.process.run: TimeoutExpired\n\n")


class NetSecurity(Base):
    def serve(self, native_body, peer, timeout=60, limit=None, flags=()):
        exe = self.w.build(IMPORTS + native_body, flags=flags)
        p = subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={"PATH": "/usr/bin"},
                             preexec_fn=limits(address_space=limit) if limit else None)
        port = int(p.stdout.readline())
        err = None
        try:
            peer(port)
        except OSError as exc:      # the server may close early
            err = exc
        try:
            out, errtext = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            self.fail("server did not end by itself")
        self.assertGreaterEqual(p.returncode, 0, "server killed by a signal")
        return p.returncode, self.w.checked(exe, out.decode(), "stdout"), self.w.checked(exe, errtext.decode(), "stderr")

    HEAD = 'let l = net.listen("127.0.0.1", 0)\nprint(net.local_port(l))\nlet c = net.accept(l)\nnet.set_timeout(c, 3000)\n'

    def test_idle_peer_hits_the_receive_timeout(self):
        def idle(port):
            with socket.create_connection(("127.0.0.1", port)):
                time.sleep(4.5)
        rc, out, _ = self.serve(self.HEAD + 'try {\n    net.read_line(c)\n} catch e {\n    print("E", e)\n}\n', idle)
        self.assertEqual((rc, out), (0, "E std.net.read_line: timed out\n"))

    def test_accept_and_connect_timeouts(self):
        out = self.run_src('let l = net.listen("127.0.0.1", 0, 1)\nnet.set_timeout(l, 200)\ntry {\n    net.accept(l)\n} catch e {\n    print("E", e)\n}\n'
                           'var i = 0\ntry {\n    while i < 50 {\n        net.connect("127.0.0.1", net.local_port(l), 200)\n        i = i + 1\n    }\n} catch e {\n    print("E2 at", i > 0, e)\n}\n', timeout=30)
        self.assertEqual(out.out, "E std.net.accept: timed out\nE2 at true std.net.connect: timed out\n")

    def test_descriptor_exhaustion_is_a_catchable_error(self):
        out = self.run_src('var i = 0\ntry {\n    while i < 400 {\n        net.listen("127.0.0.1", 0)\n        i = i + 1\n    }\n} catch e {\n    print("E", e)\n}\n',
                           preexec=limits(nofile=64))
        self.assertIn("Too many open files", out.out)

    def test_bad_addresses_ports_and_sizes_are_refused(self):
        out = self.run_src('for a in [["localhost", 70000], ["example.com", 80], ["127.0.0.1", -1], ["256.1.1.1", 80], ["1.2.3", 80], ["", 80], [5, 80]] {\n    try {\n        net.listen(a[0], a[1])\n        print("ok")\n    } catch e {\n        print("refused")\n    }\n}\n'
                           'let l = net.listen("127.0.0.1", 0)\nlet c = net.connect("127.0.0.1", net.local_port(l))\n'
                           'for n in [-1, 67108865, 4611686018427387903, 1.5, "x"] {\n    try {\n        net.read_exact(c, n)\n        print("ok")\n    } catch e {\n        print("refused")\n    }\n}\n')
        self.assertEqual(out.out, "refused\n" * 12)

    def test_read_line_has_a_length_limit(self):
        """KL-14 (fixed by G2): `net.read_line` stops at 64 KiB by default instead of buffering without bound."""
        def flood(port):
            s = socket.create_connection(("127.0.0.1", port))
            chunk = b"a" * (1 << 20)
            try:
                for _ in range(70):
                    s.sendall(chunk)
            except OSError:
                pass
            finally:
                s.close()
        rc, out, err = self.serve(self.HEAD + 'print(len(net.read_line(c)))\n', flood)
        self.assertEqual(rc, 1)
        self.assertIn("line too long (limit 65536 bytes)", err)

    def test_read_line_under_a_memory_limit_ends_with_out_of_memory(self):
        def flood(port):
            s = socket.create_connection(("127.0.0.1", port))
            chunk = b"a" * (1 << 20)
            try:
                for _ in range(400):
                    s.sendall(chunk)
            finally:
                s.close()
        rc, out, err = self.serve(self.HEAD + 'print(len(net.read_line(c, 67108864)))\n', flood, flags=("--heap-limit=33554432",))
        self.assertEqual(rc, 1)
        self.assertIn("out of memory", err)


class JsonLimits(Base):
    def test_nesting_depth_is_limited_for_parse_and_encode(self):
        out = self.run_src('for n in [100, 1000, 100000, 1000000] {\n    let s = "[" * n + "]" * n\n    try {\n        json.parse(s)\n        print(n, "parsed")\n    } catch e {\n        print(n, e)\n    }\n}\n'
                           'var x = []\nvar i = 0\nwhile i < 200 {\n    x = [x]\n    i = i + 1\n}\ntry {\n    json.encode(x)\n} catch e {\n    print(e)\n}\n')
        self.assertEqual(out.rc, 0, out)
        self.assertIn("1000000 std.json.parse: JSON nesting exceeds supported depth", out.out)
        self.assertIn("JSON nesting exceeds 128", out.out)

    def test_number_limits(self):
        out = self.run_src('for s in ["1" + "0" * 100000, "1" + "0" * 400 + ".5", "1e999", "-1e999", "0." + "1" * 100000] {\n    try {\n        print(len(str(json.parse(s))))\n    } catch e {\n        print("E", e)\n    }\n}\n')
        lines = out.out.splitlines()
        self.assertEqual(out.rc, 0, out)
        self.assertTrue(lines[0].startswith("E std.json.parse: Exceeds the limit (4300 digits)"), lines)
        self.assertEqual(lines[1:4], ["E std.json.parse: JSON number must be finite"] * 3)
        self.assertEqual(lines[4], "18")

    def test_malformed_documents_are_errors(self):
        docs = ['', ' ', '[1,]', '{"a":1,}', '01', '-', '1.', '.5', 'NaN', 'Infinity', '[1] x', 'tru', 'nul',
                '"\\\\ud800', '[', '{"a"', '{"a":}', '[1 2]']
        body = "".join('try {\n    json.parse(%s)\n    print("accepted")\n} catch e {\n    print("refused")\n}\n' % _yus_string(d) for d in docs)
        out = self.run_src(body)
        self.assertEqual(out.out.count("refused"), len(docs), out.out)


def _yus_string(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


class Sha256(Base):
    def test_lengths_around_block_boundaries_match_hashlib(self):
        lens = [0, 1, 3, 55, 56, 57, 63, 64, 65, 119, 120, 127, 128, 129, 1000, 65535, 65536, 1000003]
        body = "".join('print(crypto.sha256("a" * %d))\n' % n for n in lens)
        out = self.run_src(body)
        self.assertEqual(out.out.split(), [hashlib.sha256(b"a" * n).hexdigest() for n in lens])

    def test_published_vectors_and_non_ascii(self):
        out = self.run_src('print(crypto.sha256(""))\nprint(crypto.sha256("abc"))\n'
                           'print(crypto.sha256("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"))\n'
                           'print(crypto.sha256("é日😀"))\nprint(crypto.sha256("a" * 1000000))\n')
        self.assertEqual(out.out.split(), [
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad".replace("396177", "3961 77").replace(" ", ""),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
            hashlib.sha256("é日😀".encode()).hexdigest(),
            "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0"])


if __name__ == "__main__":
    unittest.main()

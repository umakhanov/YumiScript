"""Production hardening of ecosystem/http and examples/apps/support_bot: request ids, structured access log, per-client rate limit (behind a trusted proxy header), configuration from
environment and arguments with validation, /ready, graceful shutdown (stop file, control endpoint) with requests in flight, and what SIGTERM does (no handler is possible in the native
runtime: the process dies at once, helpers follow, the database stays consistent).  All on 127.0.0.1.
Run: python3 -m unittest discover -s tests/apps -p test_hardening.py -v"""
import json
import os
import re
import signal
import sqlite3
import subprocess
import threading
import time
import unittest
import urllib.parse

import appsupport as A
from test_support_bot import (ADMIN_PASSWORD, FORM, PAY_SECRET, SESSION_SECRET, TOKEN_SECRET, Client, SupportCase, form, record)


def log_lines(lines):
    out = []
    for l in lines:
        if l.startswith("{"):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    return out


class TestRequestIdAndAccessLog(SupportCase):
    def test_request_ids(self):
        st, h, _ = Client(self.port).call("GET", "/health")
        self.assertRegex(h["X-Request-Id"], r"^[0-9a-f]{16}$")
        _, h2, _ = Client(self.port).call("GET", "/health")
        self.assertNotEqual(h["X-Request-Id"], h2["X-Request-Id"])
        _, h3, _ = Client(self.port).call("GET", "/health", headers={"X-Request-Id": "trace-42.a_b"})
        self.assertEqual(h3["X-Request-Id"], "trace-42.a_b")
        for bad in ("has space", "x" * 65, "semi;colon", "ünï"):
            try:
                _, h4, _ = Client(self.port).call("GET", "/health", headers={"X-Request-Id": bad})
            except UnicodeEncodeError:
                continue
            self.assertRegex(h4["X-Request-Id"], r"^[0-9a-f]{16}$", bad)

    def test_access_log_is_structured_and_leaks_nothing(self):
        c = Client(self.port)
        c.call("GET", "/health?token=SECRET-IN-QUERY", headers={"X-Request-Id": "log-1", "Authorization": "Bearer SECRET-HEADER", "Cookie": "sid=SECRET-COOKIE"})
        c.call("POST", "/api/session", b"SECRET-BODY", {"Authorization": "tma garbage"})
        c.call("GET", "/nope")
        self.wait_for(lambda: len([l for l in log_lines(self.out) if l.get("msg") == "request"]) >= 3)
        lines = [l for l in log_lines(self.out) if l.get("msg") == "request"]
        first = [l for l in lines if l["id"] == "log-1"][0]
        self.assertEqual((first["method"], first["path"], first["status"], first["level"]), ("GET", "/health", 200, "info"))
        self.assertIsInstance(first["ts"], int)
        self.assertGreaterEqual(first["ms"], 0)
        self.assertGreater(first["bytes"], 0)
        self.assertEqual(sorted(l["status"] for l in lines)[:3], [200, 401, 404])
        blob = "\n".join(self.out)
        for secret in ("SECRET-IN-QUERY", "SECRET-HEADER", "SECRET-COOKIE", "SECRET-BODY", SESSION_SECRET, PAY_SECRET, TOKEN_SECRET):
            self.assertNotIn(secret, blob)

    def test_access_log_can_be_switched_off(self):
        self.proc.terminate()
        self.proc.wait(10)
        self.out.clear()
        self.start(extra=["--access-log", "0"])
        Client(self.port).call("GET", "/health")
        time.sleep(0.3)
        self.assertEqual([l for l in log_lines(self.out) if l.get("msg") == "request"], [])


class TestRateLimit(SupportCase):
    def restart(self, *extra):
        self.proc.terminate()
        self.proc.wait(10)
        self.start(extra=list(extra))

    def hit(self, ip, n):
        codes = []
        for _ in range(n):
            st, h, _ = Client(self.port).call("GET", "/health", headers={"X-Forwarded-For": ip})
            codes.append((st, h.get("Retry-After")))
        return codes

    def test_burst_then_429_per_client_and_recovery(self):
        self.restart("--rate-per-sec", "5", "--rate-burst", "5", "--ip-header", "x-forwarded-for")
        a = self.hit("10.0.0.1", 12)
        self.assertEqual([c for c, _ in a[:5]], [200] * 5)
        self.assertGreaterEqual([c for c, _ in a].count(429), 4, a)
        self.assertTrue(all(r is not None and int(r) >= 1 for c, r in a if c == 429))
        b = self.hit("10.0.0.2", 3)                      # another client has its own bucket
        self.assertEqual([c for c, _ in b], [200] * 3)
        time.sleep(1.3)
        self.assertEqual(self.hit("10.0.0.1", 1)[0][0], 200)

    def test_only_the_last_forwarded_entry_counts(self):
        self.restart("--rate-per-sec", "2", "--rate-burst", "2", "--ip-header", "x-forwarded-for")
        for _ in range(2):
            self.assertEqual(Client(self.port).call("GET", "/health", headers={"X-Forwarded-For": "192.0.2.%d, 198.51.100.250" % _})[0], 200)
        # the client forged the first entries; the proxy's own (last) entry is the same: the third request is limited
        self.assertEqual(Client(self.port).call("GET", "/health", headers={"X-Forwarded-For": "198.51.100.5, 198.51.100.250"})[0], 429)
        self.assertEqual(Client(self.port).call("GET", "/health", headers={"X-Forwarded-For": "198.51.100.5, 198.51.100.251"})[0], 200)

    def test_without_an_ip_header_everybody_shares_one_bucket(self):
        self.restart("--rate-per-sec", "3", "--rate-burst", "3")
        codes = [Client(self.port).call("GET", "/health")[0] for _ in range(8)]
        self.assertEqual(codes[:3], [200] * 3)
        self.assertIn(429, codes)

    def test_limit_is_not_applied_when_off(self):
        codes = [Client(self.port).call("GET", "/health")[0] for _ in range(60)]
        self.assertEqual(set(codes), {200})


class TestReadyAndConfig(SupportCase):
    def test_ready_reports_state(self):
        st, h, d = Client(self.port).call("GET", "/ready")
        j = json.loads(d)
        self.assertEqual(st, 200)
        self.assertEqual((j["ok"], j["database"], j["draining"]), (True, True, False))
        self.assertGreaterEqual(j["uptime_s"], 0)

    def run_cfg(self, args, env=None, timeout=30):
        e = {"PATH": "/usr/bin:/bin"}
        e.update(env or {})
        return subprocess.run([str(self.elf), *map(str, args)], capture_output=True, text=True, timeout=timeout, env=e)

    def test_everything_from_the_environment_and_secrets_stay_out_of_argv(self):
        env = {"SUPPORT_BOT_DB": str(self.tmp / "env.db"), "SUPPORT_BOT_TOKEN": "123:ENV-TOKEN", "SUPPORT_BOT_SESSION_SECRET": SESSION_SECRET, "SUPPORT_BOT_TG_SECRET": TOKEN_SECRET,
               "SUPPORT_BOT_PAYMENT_SECRET": PAY_SECRET, "SUPPORT_BOT_ADMIN": "root=" + record("pw") + ";ann=" + record("pw2"), "SUPPORT_BOT_PORT": "0", "SUPPORT_BOT_INSECURE_COOKIE": "yes",
               "SUPPORT_BOT_YUMI_HELPER": "x"}
        env["YUMI_HELPER_DIR"] = str(self.helpers)
        r = self.run_cfg(["--print-config"], env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cfg = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((cfg["port"], cfg["insecure-cookie"], cfg["ttl"], cfg["token"], cfg["admin"]), (0, True, 3600, "***", ["***", "***"]))
        for secret in ("ENV-TOKEN", SESSION_SECRET, PAY_SECRET, TOKEN_SECRET, record("pw")):
            self.assertNotIn(secret, r.stdout)
        # and it really starts from the environment alone, with nothing secret on its command line
        p = subprocess.Popen([str(self.elf)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={"PATH": "/usr/bin:/bin", **env})
        try:
            line = p.stdout.readline()
            self.assertTrue(line.startswith("PORT "), line)
            with open("/proc/%d/cmdline" % p.pid, "rb") as f:
                cmd = f.read()
            self.assertEqual(cmd.count(b"\0"), 1, cmd)
            self.assertNotIn(b"ENV-TOKEN", cmd)
        finally:
            p.kill()
            p.wait()
            p.stdout.close()
            p.stderr.close()

    def test_arguments_beat_the_environment(self):
        r = self.run_cfg(["--print-config", "--port", "7", "--ttl=120"], {"SUPPORT_BOT_PORT": "9", "SUPPORT_BOT_DB": "x", "SUPPORT_BOT_TOKEN": "t", "SUPPORT_BOT_SESSION_SECRET": SESSION_SECRET,
                                                                     "SUPPORT_BOT_TG_SECRET": TOKEN_SECRET, "SUPPORT_BOT_PAYMENT_SECRET": PAY_SECRET})
        cfg = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((cfg["port"], cfg["ttl"]), (7, 120))

    def test_invalid_configuration_reports_every_problem_and_exits_2(self):
        r = self.run_cfg(["--db", "x", "--token", "t", "--session-secret", "short", "--tg-secret", "x", "--port", "99999", "--ttl", "5", "--price", "abc", "--bogus", "--kdf-workers", "99",
                          "--admin", "root=plain", "--rate-per-sec", "-1", "--ttl", "6"])
        self.assertEqual(r.returncode, 2)
        for fragment in ("at least 16 characters", "at least 8 characters", "--payment-secret", "above the maximum 65535", "below the minimum 60", "not an integer: abc", "unknown option --bogus",
                         "above the maximum 16", "below the minimum 0", "given twice"):
            self.assertIn(fragment, r.stdout)
        self.assertIsNone(re.search(r"^PORT \d", r.stdout, re.M))

    def test_help_lists_options_with_environment_names(self):
        r = self.run_cfg(["--help"])
        self.assertEqual(r.returncode, 0)
        for name in ("--session-secret", "SUPPORT_BOT_SESSION_SECRET", "--stop-file", "--rate-per-sec", "--control-token"):
            self.assertIn(name, r.stdout)

    def test_a_malformed_environment_value_is_named(self):
        r = self.run_cfg([], {"SUPPORT_BOT_PORT": "http"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("SUPPORT_BOT_PORT", r.stdout)


class ShutdownCase(SupportCase):
    def children(self):
        return subprocess.run(["pgrep", "-P", str(self.proc.pid)], capture_output=True, text=True).stdout.split()

    def running(self, pid):
        try:
            with open("/proc/%s/stat" % pid) as f:
                return f.read().rsplit(")", 1)[1].split()[0] != "Z"
        except OSError:
            return False

    def slow_logins(self, n):
        out = []

        def one():
            c = Client(self.port)
            try:
                st, h, d = c.call("POST", "/admin/login", form(username="root", password=ADMIN_PASSWORD), FORM)
                out.append(st)
            except Exception as e:      # noqa: BLE001
                out.append(repr(e))
        ts = [threading.Thread(target=one) for _ in range(n)]
        for t in ts:
            t.start()
        return ts, out


class TestGracefulShutdown(ShutdownCase):
    def test_stop_file_lets_running_logins_finish_then_exits_0(self):
        stop = self.tmp / "stop"
        self.proc.terminate()
        self.proc.wait(10)
        self.out.clear()
        self.start(extra=["--stop-file", str(stop)], admin_iters=self.turns(0.45))       # 2 workers
        idle = Client(self.port)
        idle.call("GET", "/health")                         # an idle keep-alive-capable connection exists
        ts, out = self.slow_logins(3)
        time.sleep(0.2)
        kids = self.children()
        self.assertGreaterEqual(len(kids), 2, kids)
        stop.write_text("")
        t0 = time.time()
        for t in ts:
            t.join(30)
        self.assertEqual(out, [303, 303, 303], out)         # every login that was in flight was answered normally
        self.assertEqual(self.proc.wait(timeout=20), 0)
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(len(self.rows("select count(*) from sessions where kind = 'admin'")), 1)
        self.assertEqual(self.rows("select count(*) from sessions where kind = 'admin'")[0][0], 3)      # and their sessions were stored
        for k in kids:
            self.wait_for(lambda k=k: not self.running(k), 10)
        self.reader.join(10)                                # the program has ended; its last lines may still be on the way to self.out
        msgs = [l["msg"] for l in log_lines(self.out)]
        self.assertIn("shutdown requested", msgs)
        drained = [l for l in log_lines(self.out) if l["msg"] == "drained"][0]
        self.assertTrue(drained["clean"], drained)
        self.assertEqual(log_lines(self.out)[-1]["msg"], "stopped")
        # nothing listens any more
        with self.assertRaises(OSError):
            Client(self.port).call("GET", "/health")

    def test_new_connections_are_refused_and_ready_turns_503_while_draining(self):
        stop = self.tmp / "stop2"
        self.proc.terminate()
        self.proc.wait(10)
        self.start(extra=["--stop-file", str(stop)], admin_iters=self.turns(1.6))       # this login keeps the drain open
        ts, out = self.slow_logins(1)
        time.sleep(0.3)
        keep = Client(self.port)
        keep.call("GET", "/health")
        stop.write_text("")
        time.sleep(0.5)
        with self.assertRaises(OSError):
            Client(self.port).call("GET", "/ready")
        for t in ts:
            t.join(30)
        self.assertEqual(out, [303])
        self.assertEqual(self.proc.wait(timeout=20), 0)

    def test_control_endpoint(self):
        token = "control-token-0123456789"
        self.proc.terminate()
        self.proc.wait(10)
        self.start(extra=["--control-token", token])
        c = Client(self.port)
        self.assertEqual(c.call("POST", "/control/shutdown")[0], 403)
        self.assertEqual(c.call("POST", "/control/shutdown", headers={"X-Control-Token": "wrong" * 5})[0], 403)
        self.assertEqual(c.call("GET", "/control/shutdown", headers={"X-Control-Token": token})[0], 405)
        self.assertEqual(Client(self.port).call("GET", "/health")[0], 200)
        st, h, d = Client(self.port).call("POST", "/control/shutdown", headers={"X-Control-Token": token})
        self.assertEqual((st, json.loads(d)), (202, {"ok": True, "draining": True}))
        self.assertEqual(self.proc.wait(timeout=20), 0)

    def test_control_endpoint_does_not_exist_without_a_token(self):
        self.assertEqual(Client(self.port).call("POST", "/control/shutdown", headers={"X-Control-Token": "anything-anything-1"})[0], 404)
        self.assertTrue(self.proc.poll() is None)

    def test_drain_deadline_ends_a_stuck_request(self):
        stop = self.tmp / "stop3"
        self.proc.terminate()
        self.proc.wait(10)
        self.start(extra=["--stop-file", str(stop), "--drain-ms", "300", "--kdf-workers", "1"], admin_iters=self.turns(5))     # 0.3 s patience
        ts, out = self.slow_logins(1)
        time.sleep(0.3)
        stop.write_text("")
        t0 = time.time()
        self.assertEqual(self.proc.wait(timeout=20), 0)
        self.assertLess(time.time() - t0, 4)
        for t in ts:
            t.join(10)
        self.assertNotEqual(out, [303])                     # that login was cut off
        self.reader.join(10)
        drained = [l for l in log_lines(self.out) if l["msg"] == "drained"][0]
        self.assertFalse(drained["clean"])


class TestSigtermDuringLoad(ShutdownCase):
    def test_sigterm_kills_at_once_helpers_follow_and_the_database_is_consistent(self):
        """The native runtime offers no signal handler: SIGTERM is the default action (the process ends), so a deployment uses the stop file / control endpoint for a graceful stop."""
        results = []
        stop = threading.Event()
        counter = [0]

        def load():
            while not stop.is_set():
                counter[0] += 1
                i = counter[0]
                try:
                    st, d = self.pay("sig-%d" % i, 1000 + i % 50, 500)
                    results.append((i, st))
                except Exception:       # noqa: BLE001
                    results.append((i, None))
                    return
        ts = [threading.Thread(target=load) for _ in range(6)]
        for t in ts:
            t.start()
        time.sleep(1.0)
        self.wait_for(lambda: sum(1 for _, st in list(results) if st == 200) > 20, 30)      # the signal comes in the middle of real work, however slow the machine is
        kids = self.children()
        self.assertGreaterEqual(len(kids), 1)
        t0 = time.time()
        self.proc.send_signal(signal.SIGTERM)
        rc = self.proc.wait(timeout=10)
        took = time.time() - t0
        stop.set()
        for t in ts:
            t.join(20)
        self.assertEqual(rc, -signal.SIGTERM)
        self.assertLess(took, 2)
        for k in kids:
            self.wait_for(lambda k=k: not self.running(k), 10)          # the database helper ended with its parent (EOF on its stdin)
        con = sqlite3.connect(str(self.db), timeout=30)
        try:
            self.assertEqual(con.execute("pragma integrity_check").fetchall(), [("ok",)])
            stored = {r[0] for r in con.execute("select id from payments")}
        finally:
            con.close()
        acknowledged = {"sig-%d" % i for i, st in results if st == 200}
        self.assertGreater(len(acknowledged), 20, "the load must have made progress")
        self.assertEqual(acknowledged - stored, set(), "a payment answered 200 is in the database")


if __name__ == "__main__":
    unittest.main()

"""Several processes of one native program on ONE port (ecosystem/http server_new with limits["reuse_port"] = true -> SO_REUSEPORT before bind, via std.net.listen's
options map): the kernel spreads new connections over the listeners.  This is the building block `yumiscript run --workers N` needs (std.web, G, binds its port itself and does
not pass the option yet: docs/stages/h.md, round 9, request to G).  Loopback only.  Without the option the second process must NOT start (EADDRINUSE): checked too.
Run: python3 -m unittest discover -s tests/apps -p test_reuse_port.py -v"""
import http.client
import subprocess
import time
import unittest

import appsupport as A

SRC = "tests/apps/yus/http_loop_server.yus"


def who(port):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        c.request("GET", "/who", headers={"Connection": "close"})
        r = c.getresponse()
        return r.status, r.read().decode()
    finally:
        c.close()


class TestReusePort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = A.build(SRC)

    def test_second_process_without_the_option_cannot_bind(self):
        with A.Server(self.elf, [0, "name=first"]) as first:
            r = subprocess.run([str(self.elf), str(first.port), "name=second"], capture_output=True, text=True, timeout=30, env={"PATH": "/nonexistent"})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Address already in use", r.stdout + r.stderr)
            self.assertEqual(who(first.port), (200, "first"))

    def test_option_on_only_one_of_two_still_fails(self):
        with A.Server(self.elf, [0, "name=a", "reuse_port=1"]) as first:
            r = subprocess.run([str(self.elf), str(first.port), "name=b"], capture_output=True, text=True, timeout=30, env={"PATH": "/nonexistent"})
            self.assertNotEqual(r.returncode, 0)                                # SO_REUSEPORT must be set by every process on the port

    def test_three_processes_share_the_port_and_one_dying_does_not_stop_the_others(self):
        s1 = A.Server(self.elf, [0, "name=p1", "reuse_port=1"])
        port = s1.port
        s2 = A.Server(self.elf, [port, "name=p2", "reuse_port=1"])
        s3 = A.Server(self.elf, [port, "name=p3", "reuse_port=1"])
        try:
            seen = {}
            for _ in range(240):
                st, name = who(port)
                self.assertEqual(st, 200)
                seen[name] = seen.get(name, 0) + 1
            self.assertEqual(set(seen), {"p1", "p2", "p3"}, seen)               # every process got connections (hash of the 4-tuple: not an exact split)
            self.assertEqual(sum(seen.values()), 240)
            self.assertTrue(all(v >= 10 for v in seen.values()), seen)
            s2.close()                                                          # kill one listener: connections still succeed (those queued on it are lost, new ones go elsewhere)
            time.sleep(0.3)
            after = {}
            failures = 0
            for _ in range(120):
                try:
                    st, name = who(port)
                    after[name] = after.get(name, 0) + 1
                except Exception:
                    failures += 1
            self.assertNotIn("p2", after)
            self.assertEqual(set(after), {"p1", "p3"}, (after, failures))
            self.assertEqual(failures, 0, after)
        finally:
            for s in (s1, s2, s3):
                s.close()


if __name__ == "__main__":
    unittest.main()

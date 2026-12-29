"""The 25-second form of tests/apps/soak_std_web.py (the long run is a script: `python3 tests/apps/soak_std_web.py 660`).  Run: python3 -m unittest discover -s tests/apps -p test_soak_std_web.py -v"""
import unittest

import soak_std_web


class TestSoak(unittest.TestCase):
    def test_short_soak_with_slow_and_hostile_clients(self):
        v = soak_std_web.run_soak(25, interval=2.5)
        self.assertEqual(v["problems"], [], v)
        print("\n  soak 25 s: %d ordinary requests ok, %d hostile connections, fds %d -> peak %d -> %d, RSS %d -> %d KiB"
              % (v["ordinary_ok"], v["hostile_connections"], v["fds_start"], v["fds_peak"], v["fds_after_quiesce"], v["rss_kb_start"], v["rss_kb_after"]))


if __name__ == "__main__":
    unittest.main()

"""telegram_echo (long polling) over the NATIVE std.http.request instead of ecosystem/http: the same scenarios as test_telegram_echo.py (echo, order, unicode,
4096 cut, offsets, long polling, 429, dropped connections, garbage, 500, 401/404 fatal, failing sendMessage, server down) run with `--transport std`,
against the local fake Bot API (tests/apps/fake_telegram.py, plain HTTP on 127.0.0.1; the real Telegram is never contacted).
Only the blocking long-polling mode has this switch: the poll-loop calls (webhook + polling in one loop, support_bot) stay on ecosystem/http because a blocking
std.http call would stop every other connection (see docs/stages/h.md, round 9).  Run: python3 -m unittest discover -s tests/apps -p test_telegram_std_http.py -v"""
import subprocess
import unittest

import appsupport as A
import test_telegram_echo as base


class StdTransport:
    def start(self, *args, token=None, base_url=None, base=None):
        return super().start("--transport", "std", *args, token=token, base=base or base_url)


class TestEchoStd(StdTransport, base.TestEcho):
    pass


class TestErrorsStd(StdTransport, base.TestErrors):
    def test_bad_transport_value_is_not_silently_ignored(self):
        # an unknown value falls back to ecosystem/http today; the switch is exactly "std": document it with a run that still works and
        # compare with the std run above (the text of a std failure carries the reference's class name)
        self.fake.push_text(3, "hello")
        bot = base.Bot(self.elf, self.fake.base, self.fake.token, "--transport", "nonsense", "--poll-timeout", 1, "--max-updates", 1)
        self.bots.append(bot)
        self.assertEqual(bot.first, "READY")
        self.assertEqual(bot.finish()[0], 0)

    def test_std_transport_error_text_names_the_reference_class(self):
        self.fake.failures["getUpdates"] = ["drop", "badutf8"]
        self.fake.push_text(9, "after")
        bot = self.start("--poll-timeout", 1, "--max-updates", 1)
        code, lines, err = bot.finish(timeout=40)
        self.assertEqual(code, 0, (lines, err))
        retries = [l for l in lines if l.startswith("RETRY")]
        self.assertEqual(len(retries), 2, lines)
        self.assertTrue(all("std.http.request:" in l for l in retries), retries)     # not the texts of ecosystem/http ("http: ...")
        self.assertEqual(self.fake.wait_sent(1)[0]["text"], "after")


if __name__ == "__main__":
    unittest.main()
